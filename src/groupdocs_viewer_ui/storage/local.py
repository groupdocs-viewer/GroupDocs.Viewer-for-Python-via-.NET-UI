"""Local disk file storage."""
from __future__ import annotations

import asyncio
from pathlib import Path

from groupdocs_viewer_ui.storage.protocol import FileSystemEntry

# NOTE: the message must not include the path: it can reach the client, and
# a path that mentions a password would turn into a password prompt
ACCESS_DENIED_MESSAGE = (
    "Access to the path is denied. "
    "The path must point to a file or folder inside the storage folder."
)


class LocalFileStorage:
    """File storage rooted at a local directory.

    All operations resolve paths inside ``root``. A leading ``/`` or ``\\``
    refers to ``root``, and both separate folders on every platform. A path
    that resolves outside ``root`` (e.g. ``../etc/passwd``), a drive-qualified
    path on Windows and a path with a NUL character raise ``PermissionError``
    with a fixed message. Links are resolved, so one that points outside
    ``root`` is refused too, for reading and for writing.
    """

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    async def list_dirs_and_files(self, dir_path: str) -> list[FileSystemEntry]:
        return await asyncio.to_thread(self._list_sync, dir_path)

    async def read_file(self, file_path: str) -> bytes:
        return await asyncio.to_thread(self._resolve(file_path).read_bytes)

    async def write_file(
        self, file_name: str, data: bytes, *, rewrite: bool = False
    ) -> str:
        return await asyncio.to_thread(self._write_sync, file_name, data, rewrite)

    # --- sync helpers -----------------------------------------------------

    def _list_sync(self, dir_path: str) -> list[FileSystemEntry]:
        target = self._resolve(dir_path) if dir_path else self.root
        if not target.is_dir():
            return []

        dirs: list[FileSystemEntry] = []
        files: list[FileSystemEntry] = []
        for item in target.iterdir():
            if item.name.startswith("."):
                continue
            rel = item.relative_to(self.root).as_posix()
            if item.is_dir():
                dirs.append(FileSystemEntry(file_path=rel, is_directory=True, size=0))
            else:
                files.append(
                    FileSystemEntry(
                        file_path=rel,
                        is_directory=False,
                        size=item.stat().st_size,
                    )
                )

        dirs.sort(key=lambda e: e.file_path.lower())
        files.sort(key=lambda e: e.file_path.lower())
        return dirs + files

    def _write_sync(self, file_name: str, data: bytes, rewrite: bool) -> str:
        # Strip any path separators from the incoming name — uploads land
        # flat at the root, matching the .NET LocalFileStorage contract.
        name = Path(file_name.replace("\\", "/")).name
        # NOTE: ".." survives the strip and "." becomes "", neither names a file
        if name in ("", "..") or "\0" in name:
            raise PermissionError(ACCESS_DENIED_MESSAGE)
        target = self.root / name
        if target.exists() and not rewrite:
            stem, suffix = target.stem, target.suffix
            i = 1
            while True:
                candidate = self.root / f"{stem} ({i}){suffix}"
                if not candidate.exists():
                    target = candidate
                    break
                i += 1
        # NOTE: a link inside the storage folder can point outside of it
        self._inside_root(target)
        target.write_bytes(data)
        return target.relative_to(self.root).as_posix()

    def _resolve(self, relative: str) -> Path:
        normalized = relative.replace("\\", "/").lstrip("/")
        # NOTE: Path.resolve() doesn't refuse a NUL on every Python version, and
        # a drive-qualified path such as "C:file.docx" is relative to that drive
        if "\0" in normalized or Path(normalized).drive:
            raise PermissionError(ACCESS_DENIED_MESSAGE)
        return self._inside_root(self.root / normalized)

    def _inside_root(self, path: Path) -> Path:
        """Resolve ``path``, links included, and refuse it outside ``root``."""
        try:
            resolved = path.resolve()
            resolved.relative_to(self.root)
        # NOTE: resolve() raises RuntimeError for a link loop before Python 3.13
        except (OSError, RuntimeError, ValueError):
            raise PermissionError(ACCESS_DENIED_MESSAGE) from None
        return resolved
