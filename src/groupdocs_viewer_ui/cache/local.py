"""Disk-backed file cache.

Layout: ``<root>/<sha256(file_path)[:32]>/<cache_key>``. The hashed prefix
keeps directory names filesystem-safe; the readable suffix makes ad-hoc
debugging by hand viable (you can see ``p1.html``, ``info.json``, etc.).
"""
from __future__ import annotations

import asyncio
import hashlib
import shutil
from pathlib import Path

# NOTE: the message must not include the path, it can reach the client
_ACCESS_DENIED = (
    "Access to the path is denied. The cache entry must be inside the cache folder."
)


class LocalFileCache:
    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    async def try_get(self, cache_key: str, file_path: str) -> bytes | None:
        return await asyncio.to_thread(self._read_sync, cache_key, file_path)

    async def set(self, cache_key: str, file_path: str, data: bytes) -> None:
        await asyncio.to_thread(self._write_sync, cache_key, file_path, data)

    async def remove(self, file_path: str) -> None:
        await asyncio.to_thread(self._remove_sync, file_path)

    # --- sync helpers -----------------------------------------------------

    def _path_for(self, cache_key: str, file_path: str) -> Path:
        # Cache keys are file names: "p1.html", or "p1_styles.css" for a page
        # resource, whose name comes from the client. A key that is not a plain
        # file name, or that resolves outside its entry's folder, is refused.
        if (
            not cache_key
            or cache_key in (".", "..")
            or "/" in cache_key
            or "\\" in cache_key
        ):
            raise PermissionError(_ACCESS_DENIED)
        directory = self._dir_for(file_path).resolve()
        path = (directory / cache_key).resolve()
        if path.parent != directory:
            raise PermissionError(_ACCESS_DENIED)
        return path

    def _dir_for(self, file_path: str) -> Path:
        digest = hashlib.sha256(file_path.encode("utf-8")).hexdigest()[:32]
        return self.root / digest

    def _read_sync(self, cache_key: str, file_path: str) -> bytes | None:
        path = self._path_for(cache_key, file_path)
        if not path.is_file():
            return None
        return path.read_bytes()

    def _write_sync(self, cache_key: str, file_path: str, data: bytes) -> None:
        path = self._path_for(cache_key, file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def _remove_sync(self, file_path: str) -> None:
        directory = self._dir_for(file_path)
        if directory.is_dir():
            shutil.rmtree(directory)
