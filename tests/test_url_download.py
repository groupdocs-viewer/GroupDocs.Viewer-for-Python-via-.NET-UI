"""Upload by URL: public addresses only, every redirect checked, capped size.

Ports ``UrlFileDownloaderTests`` of the .NET UI. No test reaches the network,
see ``tests/fake_network.py``.
"""
from __future__ import annotations

from collections.abc import AsyncIterator, Iterable
from typing import Any

import anyio
import httpcore
import httpx
import pytest

from groupdocs_viewer_ui.api.url_download import (
    FILE_TOO_LARGE_MESSAGE,
    INTERNAL_ADDRESS_MESSAGE,
    ONLY_HTTP_URLS_MESSAGE,
    PublicAddressBackend,
    UploadRejectedError,
    download_file,
    is_public_address,
    read_all_bytes,
)
from tests.fake_network import PUBLIC_IP, CannedBackend, FakeDns, http_response

URL = "http://files.example.com/docs/report.docx"


def _dns() -> FakeDns:
    return FakeDns({"files.example.com": [PUBLIC_IP]})


# --- address rules ------------------------------------------------------------


@pytest.mark.parametrize(
    "address",
    [
        "0.0.0.0",
        "10.0.0.1",
        "100.64.0.1",
        "127.0.0.1",
        "127.255.255.254",
        "169.254.169.254",
        "172.16.0.1",
        "172.31.255.255",
        "192.0.0.1",
        "192.0.2.1",
        "192.168.1.1",
        "198.18.0.1",
        "224.0.0.1",
        "255.255.255.255",
        "::",
        "::1",
        "fc00::1",
        "fd12:3456::1",
        "fe80::1",
        "ff02::1",
        "2001:db8::1",
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
        "64:ff9b::a00:1",  # NAT64 for 10.0.0.1
        "2002:a00:1::1",  # 6to4 for 10.0.0.1
    ],
)
def test_is_public_address_with_internal_address_returns_false(address: str):
    assert is_public_address(address) is False


@pytest.mark.parametrize(
    "address",
    [
        "8.8.8.8",
        "1.1.1.1",
        "100.128.0.1",  # next to 100.64.0.0/10
        "172.32.0.1",  # next to 172.16.0.0/12
        "192.169.0.1",
        "2001:4860:4860::8888",
        "2606:4700:4700::1111",
        "::ffff:8.8.8.8",
        "64:ff9b::808:808",  # NAT64 for 8.8.8.8
    ],
)
def test_is_public_address_with_public_address_returns_true(address: str):
    assert is_public_address(address) is True


# --- refused URLs -------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/file.docx",
        "http://localhost:5000/file.docx",
        "http://[::1]/file.docx",
        "http://169.254.169.254/latest/meta-data/",
        "https://10.0.0.1/file.docx",
        "http://0.0.0.0/file.docx",
        "http://2130706433/file.docx",  # 127.0.0.1 written as a number
    ],
)
async def test_download_with_internal_address_raises(url: str):
    dns = FakeDns({"localhost": ["127.0.0.1", "::1"], "2130706433": ["127.0.0.1"]})
    backend = CannedBackend()

    with pytest.raises(UploadRejectedError) as raised:
        await download_file(url, None, resolver=dns, network_backend=backend)

    assert str(raised.value) == INTERNAL_ADDRESS_MESSAGE
    assert backend.hosts == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "file:///C:/Windows/win.ini",
        "file:///etc/passwd",
        "ftp://example.com/file.docx",
        "/file.docx",
        "not a url",
        "http:///file.docx",
        "http://[::1/file.docx",
    ],
)
async def test_download_with_unsupported_url_raises(url: str):
    dns = FakeDns()
    backend = CannedBackend()

    with pytest.raises(UploadRejectedError) as raised:
        await download_file(url, None, resolver=dns, network_backend=backend)

    assert str(raised.value) == ONLY_HTTP_URLS_MESSAGE
    assert dns.lookups == []
    assert backend.hosts == []


# --- connections --------------------------------------------------------------


@pytest.mark.asyncio
async def test_download_connects_to_the_checked_address_and_returns_the_file():
    backend = CannedBackend(http_response("200 OK", b"hello"))

    name, data = await download_file(
        URL + "?version=2", None, resolver=_dns(), network_backend=backend
    )

    assert (name, data) == ("report.docx", b"hello")
    # The connection goes to the address that passed the check, not to the name.
    assert backend.hosts == [PUBLIC_IP]


@pytest.mark.asyncio
async def test_download_skips_the_internal_addresses_of_a_host():
    dns = FakeDns({"files.example.com": ["10.0.0.7", "::1", PUBLIC_IP]})
    backend = CannedBackend(http_response("200 OK", b"hello"))

    await download_file(URL, None, resolver=dns, network_backend=backend)

    assert backend.hosts == [PUBLIC_IP]


@pytest.mark.asyncio
async def test_download_tries_the_next_public_address_when_one_fails():
    dns = FakeDns({"files.example.com": ["93.184.216.35", PUBLIC_IP]})

    class FirstAddressDown(CannedBackend):
        async def connect_tcp(
            self,
            host: str,
            port: int,
            timeout: float | None = None,
            local_address: str | None = None,
            socket_options: Iterable[Any] | None = None,
        ) -> httpcore.AsyncNetworkStream:
            if host == "93.184.216.35":
                self.hosts.append(host)
                raise httpcore.ConnectError("connection refused")
            return await super().connect_tcp(host, port, timeout, local_address, socket_options)

    backend = FirstAddressDown(http_response("200 OK", b"hello"))

    _, data = await download_file(URL, None, resolver=dns, network_backend=backend)

    assert data == b"hello"
    assert backend.hosts == ["93.184.216.35", PUBLIC_IP]


@pytest.mark.asyncio
async def test_download_checks_the_address_of_every_redirect():
    dns = FakeDns({"files.example.com": [PUBLIC_IP], "internal.example": ["10.1.2.3"]})
    backend = CannedBackend(
        http_response("302 Found", headers={"Location": "http://internal.example/secret"})
    )

    with pytest.raises(UploadRejectedError) as raised:
        await download_file(URL, None, resolver=dns, network_backend=backend)

    assert str(raised.value) == INTERNAL_ADDRESS_MESSAGE
    assert dns.lookups == ["files.example.com", "internal.example"]
    assert backend.hosts == [PUBLIC_IP]


@pytest.mark.asyncio
async def test_download_follows_up_to_five_redirects():
    redirect = http_response("302 Found", headers={"Location": "/next.docx"})
    backend = CannedBackend(*([redirect] * 5), http_response("200 OK", b"done"))

    name, data = await download_file(URL, None, resolver=_dns(), network_backend=backend)

    # The name comes from the URL that was asked for, as in the .NET UI.
    assert (name, data) == ("report.docx", b"done")
    assert backend.hosts == [PUBLIC_IP] * 6


@pytest.mark.asyncio
async def test_download_refuses_a_sixth_redirect():
    redirect = http_response("302 Found", headers={"Location": "/next.docx"})
    backend = CannedBackend(*([redirect] * 6), http_response("200 OK", b"done"))

    with pytest.raises(httpx.TooManyRedirects):
        await download_file(URL, None, resolver=_dns(), network_backend=backend)


@pytest.mark.asyncio
async def test_download_does_not_use_proxy_settings(monkeypatch: pytest.MonkeyPatch):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://10.9.9.9:3128")
    monkeypatch.delenv("NO_PROXY", raising=False)
    dns = _dns()
    backend = CannedBackend(http_response("200 OK", b"direct"))

    _, data = await download_file(URL, None, resolver=dns, network_backend=backend)

    assert data == b"direct"
    assert dns.lookups == ["files.example.com"]
    assert backend.hosts == [PUBLIC_IP]


@pytest.mark.asyncio
async def test_download_sends_the_dotnet_user_agent_and_asks_for_unencoded_content():
    backend = CannedBackend(http_response("200 OK", b"hello"))

    await download_file(URL, None, resolver=_dns(), network_backend=backend)

    request = backend.streams[0].written.lower()
    assert b"user-agent: other\r\n" in request
    assert b"accept-encoding: identity\r\n" in request


@pytest.mark.asyncio
async def test_download_with_error_status_raises():
    backend = CannedBackend(http_response("404 Not Found", b"missing"))

    with pytest.raises(httpx.HTTPStatusError):
        await download_file(URL, None, resolver=_dns(), network_backend=backend)


@pytest.mark.asyncio
async def test_download_stops_at_the_deadline():
    class HangingBackend(CannedBackend):
        async def connect_tcp(
            self,
            host: str,
            port: int,
            timeout: float | None = None,
            local_address: str | None = None,
            socket_options: Iterable[Any] | None = None,
        ) -> httpcore.AsyncNetworkStream:
            await anyio.sleep(60)
            raise AssertionError("the deadline didn't stop the download")

    with pytest.raises(TimeoutError):
        await download_file(
            URL,
            None,
            resolver=_dns(),
            network_backend=HangingBackend(),
            deadline_seconds=0.05,
        )


@pytest.mark.asyncio
async def test_unix_socket_connections_are_refused():
    backend = PublicAddressBackend(_dns(), CannedBackend())

    with pytest.raises(UploadRejectedError):
        await backend.connect_unix_socket("/var/run/docker.sock")


# --- size cap -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_download_with_content_length_over_the_limit_raises_before_reading():
    # The body is shorter than announced: reading it would fail differently.
    backend = CannedBackend(
        http_response("200 OK", b"", headers={"Content-Length": "1000000"})
    )

    with pytest.raises(UploadRejectedError) as raised:
        await download_file(URL, 10, resolver=_dns(), network_backend=backend)

    assert str(raised.value) == FILE_TOO_LARGE_MESSAGE


@pytest.mark.asyncio
async def test_download_without_content_length_is_capped_while_reading():
    body = b"x" * 11
    chunked = f"{len(body):x}\r\n".encode("ascii") + body + b"\r\n0\r\n\r\n"
    backend = CannedBackend(
        http_response("200 OK", chunked, headers={"Transfer-Encoding": "chunked"})
    )

    with pytest.raises(UploadRejectedError) as raised:
        await download_file(URL, 10, resolver=_dns(), network_backend=backend)

    assert str(raised.value) == FILE_TOO_LARGE_MESSAGE


@pytest.mark.asyncio
async def test_download_at_the_limit_returns_the_content():
    backend = CannedBackend(http_response("200 OK", b"x" * 10))

    _, data = await download_file(URL, 10, resolver=_dns(), network_backend=backend)

    assert data == b"x" * 10


async def _chunks(data: bytes, size: int = 81920) -> AsyncIterator[bytes]:
    for start in range(0, len(data), size):
        yield data[start : start + size]


@pytest.mark.asyncio
async def test_read_all_bytes_when_stream_is_larger_than_limit_raises():
    with pytest.raises(UploadRejectedError):
        await read_all_bytes(_chunks(bytes(200_000)), 150_000)


@pytest.mark.asyncio
@pytest.mark.parametrize("max_size", [200_000, None])
async def test_read_all_bytes_when_stream_fits_limit_returns_all_bytes(max_size: int | None):
    data = bytes(i % 256 for i in range(200_000))

    assert await read_all_bytes(_chunks(data), max_size) == data
