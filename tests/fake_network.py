"""Fakes for upload-by-URL tests: no test reaches the network.

Hosts resolve through ``FakeDns``, and the connections to the addresses that
passed the check go to ``CannedBackend``, which answers each connection with
the next canned HTTP response.
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import httpcore

PUBLIC_IP = "93.184.216.34"


class FakeDns:
    """Resolves the hosts in ``records``; any other host resolves to itself."""

    def __init__(self, records: dict[str, list[str]] | None = None) -> None:
        self.records = records or {}
        self.lookups: list[str] = []

    async def __call__(self, host: str, port: int) -> list[str]:
        self.lookups.append(host)
        return self.records.get(host, [host])


class RecordingStream(httpcore.AsyncMockStream):
    def __init__(self, buffer: list[bytes]) -> None:
        super().__init__(buffer)
        self.written = b""

    async def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self.written += buffer


class CannedBackend(httpcore.AsyncNetworkBackend):
    """Answers each connection with the next response; records what it was asked."""

    def __init__(self, *responses: bytes) -> None:
        self.responses = list(responses)
        self.hosts: list[str] = []
        self.streams: list[RecordingStream] = []

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        self.hosts.append(host)
        if not self.responses:
            raise AssertionError(f"unexpected connection to {host}")
        stream = RecordingStream([self.responses.pop(0)])
        self.streams.append(stream)
        return stream

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise AssertionError("unexpected unix socket connection")

    async def sleep(self, seconds: float) -> None:
        pass


def http_response(
    status: str, body: bytes = b"", headers: dict[str, str] | None = None
) -> bytes:
    """An HTTP/1.1 response that closes its connection, so each request connects."""
    all_headers = {"Connection": "close", **(headers or {})}
    if "Transfer-Encoding" not in all_headers:
        all_headers.setdefault("Content-Length", str(len(body)))
    head = [f"HTTP/1.1 {status}"] + [f"{k}: {v}" for k, v in all_headers.items()]
    return ("\r\n".join(head) + "\r\n\r\n").encode("ascii") + body
