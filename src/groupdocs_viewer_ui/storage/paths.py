"""Checks for file and folder paths received from the client.

Used by the storages that pass a path to a blob or object store rather than
to the local file system. Port of the .NET ``StoragePath``.
"""
from __future__ import annotations

# NOTE: the message must not include the path, it can reach the client
PARENT_SEGMENTS_MESSAGE = (
    "Access to the path is denied. The path must not contain '..' segments."
)


def ensure_no_parent_segments(path: str) -> str:
    """Return ``path``, or raise ``PermissionError`` when it has a ``..`` segment.

    Storage URLs resolve such segments: with Azure Blob Storage
    ``../other/file.docx`` reads ``file.docx`` from the ``other`` container of
    the same storage account, and some S3-compatible services resolve them in
    the request path. ``/`` and ``\\`` both separate segments.
    """
    if ".." in path.replace("\\", "/").split("/"):
        raise PermissionError(PARENT_SEGMENTS_MESSAGE)
    return path
