"""Downloads the file of an upload by URL.

Port of the .NET ``UrlFileDownloader``. Only public internet addresses are
reached, so the server can't be used to reach internal services: every
connection, including the ones made for redirects, resolves the host and
connects only to an address that passed the check, so DNS can't return a
different, internal, address for the actual connection. Proxy settings are
not used, as through a proxy the connection goes to the proxy, and the
download is capped.
"""
from __future__ import annotations

import contextlib
import ipaddress
import socket
import urllib.parse
from collections.abc import (
    AsyncIterable,
    AsyncIterator,
    Awaitable,
    Callable,
    Iterable,
    Iterator,
    Sequence,
)
from pathlib import Path
from typing import Any

import anyio
import httpcore
import httpx

# NOTE: these messages are returned to the client, they carry no server details
ONLY_HTTP_URLS_MESSAGE = "Only absolute HTTP and HTTPS URLs can be uploaded."
INTERNAL_ADDRESS_MESSAGE = "Uploading files from internal network addresses is not allowed."
FILE_TOO_LARGE_MESSAGE = "The file is larger than the maximum upload size."

MAX_REDIRECTS = 5
# Each phase of a request: connect, read, write and waiting for a connection.
TIMEOUT_SECONDS = 30.0
# The whole download, as the default timeout of the .NET HttpClient.
DEADLINE_SECONDS = 100.0

# NAT64 64:ff9b::/96 embeds an IPv4 address in its last 4 bytes.
_NAT64_PREFIX = bytes([0x00, 0x64, 0xFF, 0x9B]) + bytes(8)
# Documentation 2001:db8::/32.
_DOCUMENTATION_PREFIX = bytes([0x20, 0x01, 0x0D, 0xB8])


class UploadRejectedError(Exception):
    """An upload that breaks an upload rule: its message is returned to the client."""


def is_public_address(
    address: str | ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> bool:
    """True for public unicast addresses.

    False for loopback, private, link-local (e.g. cloud metadata at
    169.254.169.254), multicast, documentation and other special-purpose
    ranges. IPv4-mapped, NAT64 and 6to4 addresses are judged by the IPv4
    address they embed. The rules are those of the .NET UI, not
    ``ipaddress.is_global``, whose answers differ between Python versions and
    which counts NAT64 addresses of internal IPv4 addresses as global.

    Raises ``ValueError`` for a string that isn't an IP address.
    """
    ip = ipaddress.ip_address(address) if isinstance(address, str) else address
    if isinstance(ip, ipaddress.IPv4Address):
        return _is_public_ipv4(ip.packed)
    mapped = ip.ipv4_mapped
    if mapped is not None:
        return _is_public_ipv4(mapped.packed)
    packed = ip.packed
    if packed[:12] == _NAT64_PREFIX:
        return _is_public_ipv4(packed[12:])
    # 6to4 2002::/16 embeds an IPv4 address in bytes 2 to 5
    if packed[0] == 0x20 and packed[1] == 0x02:
        return _is_public_ipv4(packed[2:6])
    if packed[:4] == _DOCUMENTATION_PREFIX:
        return False
    # Global unicast 2000::/3, this excludes ::1, ::, fc00::/7, fe80::/10, ff00::/8 and others
    return (packed[0] & 0xE0) == 0x20


def _is_public_ipv4(b: bytes) -> bool:
    return not (
        b[0] == 0  # 0.0.0.0/8 "this network"
        or b[0] == 10  # 10.0.0.0/8 private
        or (b[0] == 100 and (b[1] & 0xC0) == 64)  # 100.64.0.0/10 shared address space
        or b[0] == 127  # 127.0.0.0/8 loopback
        or (b[0] == 169 and b[1] == 254)  # 169.254.0.0/16 link-local
        or (b[0] == 172 and (b[1] & 0xF0) == 16)  # 172.16.0.0/12 private
        or (b[0] == 192 and b[1] == 0 and b[2] == 0)  # 192.0.0.0/24 protocol assignments
        or (b[0] == 192 and b[1] == 0 and b[2] == 2)  # 192.0.2.0/24 documentation
        or (b[0] == 192 and b[1] == 88 and b[2] == 99)  # 192.88.99.0/24 6to4 relay
        or (b[0] == 192 and b[1] == 168)  # 192.168.0.0/16 private
        or (b[0] == 198 and (b[1] & 0xFE) == 18)  # 198.18.0.0/15 benchmarking
        or (b[0] == 198 and b[1] == 51 and b[2] == 100)  # 198.51.100.0/24 documentation
        or (b[0] == 203 and b[1] == 0 and b[2] == 113)  # 203.0.113.0/24 documentation
        or b[0] >= 224  # 224.0.0.0/4 multicast, 240.0.0.0/4 reserved
    )


def _is_public(address: str) -> bool:
    try:
        return is_public_address(address)
    except ValueError:
        return False


async def resolve_host(host: str, port: int) -> list[str]:
    """The addresses of ``host``, as ``getaddrinfo`` returns them."""
    infos = await anyio.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


def _connecting_backend() -> httpcore.AsyncNetworkBackend:
    return httpcore.AnyIOBackend()


async def read_all_bytes(chunks: AsyncIterable[bytes], max_size: int | None) -> bytes:
    """Join ``chunks``, raising ``UploadRejectedError`` past ``max_size`` bytes.

    ``max_size`` is None for no limit.
    """
    data = bytearray()
    async for chunk in chunks:
        # NOTE: Content-Length is optional, so the limit is enforced while reading
        if max_size is not None and len(data) + len(chunk) > max_size:
            raise UploadRejectedError(FILE_TOO_LARGE_MESSAGE)
        data.extend(chunk)
    return bytes(data)


class PublicAddressBackend(httpcore.AsyncNetworkBackend):
    """Connects only to public addresses of a host.

    ``resolver`` maps a host and port to addresses (``resolve_host`` by
    default), and ``backend`` makes the connections to the addresses that
    passed the check (``httpcore.AnyIOBackend`` by default). Both are there
    for tests.
    """

    def __init__(
        self,
        resolver: Callable[[str, int], Awaitable[Sequence[str]]] | None = None,
        backend: httpcore.AsyncNetworkBackend | None = None,
    ) -> None:
        self._resolver = resolver if resolver is not None else resolve_host
        self._backend = backend if backend is not None else _connecting_backend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        try:
            addresses = await self._resolver(host, port)
        except OSError as exc:
            raise httpcore.ConnectError(str(exc)) from exc
        public = [a for a in dict.fromkeys(addresses) if _is_public(a)]
        if not public:
            raise UploadRejectedError(INTERNAL_ADDRESS_MESSAGE)
        error: Exception | None = None
        for address in public:
            try:
                return await self._backend.connect_tcp(
                    address,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                error = exc
        assert error is not None
        raise error

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise UploadRejectedError(INTERNAL_ADDRESS_MESSAGE)

    async def sleep(self, seconds: float) -> None:
        await self._backend.sleep(seconds)


# Most specific first: the first match wins.
_HTTPX_ERRORS: tuple[tuple[type[Exception], type[httpx.TransportError]], ...] = (
    (httpcore.ConnectTimeout, httpx.ConnectTimeout),
    (httpcore.ReadTimeout, httpx.ReadTimeout),
    (httpcore.WriteTimeout, httpx.WriteTimeout),
    (httpcore.PoolTimeout, httpx.PoolTimeout),
    (httpcore.TimeoutException, httpx.TimeoutException),
    (httpcore.ConnectError, httpx.ConnectError),
    (httpcore.ReadError, httpx.ReadError),
    (httpcore.WriteError, httpx.WriteError),
    (httpcore.NetworkError, httpx.NetworkError),
    (httpcore.RemoteProtocolError, httpx.RemoteProtocolError),
    (httpcore.LocalProtocolError, httpx.LocalProtocolError),
    (httpcore.ProtocolError, httpx.ProtocolError),
    (httpcore.UnsupportedProtocol, httpx.UnsupportedProtocol),
)


@contextlib.contextmanager
def _httpx_errors() -> Iterator[None]:
    """Raise httpcore errors as the httpx errors that httpx's own transport raises."""
    try:
        yield
    except Exception as exc:
        for core_error, httpx_error in _HTTPX_ERRORS:
            if isinstance(exc, core_error):
                raise httpx_error(str(exc)) from exc
        raise


class _ResponseStream(httpx.AsyncByteStream):
    def __init__(self, stream: AsyncIterable[bytes]) -> None:
        self._stream = stream

    async def __aiter__(self) -> AsyncIterator[bytes]:
        with _httpx_errors():
            async for part in self._stream:
                yield part

    async def aclose(self) -> None:
        close = getattr(self._stream, "aclose", None)
        if close is not None:
            await close()


class _PublicAddressTransport(httpx.AsyncBaseTransport):
    """An httpx transport over an httpcore connection pool with its own backend.

    httpx's ``AsyncHTTPTransport`` doesn't accept a network backend, the
    httpcore pool does, so this maps requests and responses as httpx does.
    """

    def __init__(self, network_backend: httpcore.AsyncNetworkBackend) -> None:
        self._pool = httpcore.AsyncConnectionPool(network_backend=network_backend)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        assert isinstance(request.stream, httpx.AsyncByteStream)
        core_request = httpcore.Request(
            method=request.method,
            url=httpcore.URL(
                scheme=request.url.raw_scheme,
                host=request.url.raw_host,
                port=request.url.port,
                target=request.url.raw_path,
            ),
            headers=request.headers.raw,
            content=request.stream,
            extensions=request.extensions,
        )
        with _httpx_errors():
            core_response = await self._pool.handle_async_request(core_request)
        stream = core_response.stream
        assert isinstance(stream, AsyncIterable)
        return httpx.Response(
            status_code=core_response.status,
            headers=core_response.headers,
            stream=_ResponseStream(stream),
            extensions=core_response.extensions,
        )

    async def aclose(self) -> None:
        await self._pool.aclose()


def _check_content_length(response: httpx.Response, max_size: int | None) -> None:
    declared = response.headers.get("Content-Length")
    if max_size is None or declared is None:
        return
    try:
        size = int(declared)
    except ValueError:
        return
    if size > max_size:
        raise UploadRejectedError(FILE_TOO_LARGE_MESSAGE)


async def download_file(
    url: str,
    max_size: int | None,
    *,
    resolver: Callable[[str, int], Awaitable[Sequence[str]]] | None = None,
    network_backend: httpcore.AsyncNetworkBackend | None = None,
    deadline_seconds: float = DEADLINE_SECONDS,
) -> tuple[str, bytes]:
    """Download ``url``; return the file name from its path and the content.

    Raises ``UploadRejectedError`` for a URL that isn't an absolute HTTP or
    HTTPS one, a host without a public address (on any of up to 5 redirects)
    and content larger than ``max_size`` bytes (None for no limit). Other
    failures raise the httpx error, or ``TimeoutError`` past
    ``deadline_seconds``. ``resolver`` and ``network_backend`` are passed to
    ``PublicAddressBackend``.
    """
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname
    except ValueError:
        raise UploadRejectedError(ONLY_HTTP_URLS_MESSAGE) from None
    if parts.scheme.lower() not in ("http", "https") or not host:
        raise UploadRejectedError(ONLY_HTTP_URLS_MESSAGE)
    file_name = Path(urllib.parse.urlparse(url).path).name or "downloaded"

    transport = _PublicAddressTransport(PublicAddressBackend(resolver, network_backend))
    with anyio.fail_after(deadline_seconds):
        async with httpx.AsyncClient(
            transport=transport,
            trust_env=False,
            follow_redirects=True,
            max_redirects=MAX_REDIRECTS,
            timeout=TIMEOUT_SECONDS,
            # NOTE: as the .NET HttpClient, ask for the content as it is, so that
            # Content-Length is its size; the cap applies to the decoded bytes
            headers={"User-Agent": "Other", "Accept-Encoding": "identity"},
        ) as client, client.stream("GET", url) as response:
            response.raise_for_status()
            _check_content_length(response, max_size)
            data = await read_all_bytes(response.aiter_bytes(), max_size)
    return file_name, data
