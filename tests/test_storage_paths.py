"""Paths with ".." segments are refused by the blob and object storages.

Ports ``StoragePathTests`` of the .NET UI (``EscapeUrlPath`` belongs to its
cloud API, which has no counterpart here).
"""
from __future__ import annotations

import pytest

from groupdocs_viewer_ui.storage.paths import (
    PARENT_SEGMENTS_MESSAGE,
    ensure_no_parent_segments,
)


@pytest.mark.parametrize(
    "path",
    [
        "",
        "a.docx",
        "folder/a.docx",
        "folder/sub/a.docx",
        "./a.docx",
        ".hidden",
        "a..b.docx",
        "folder/..docx",
        "...",
    ],
)
def test_ensure_no_parent_segments_with_path_inside_storage_returns_path(path: str):
    assert ensure_no_parent_segments(path) == path


@pytest.mark.parametrize(
    "path",
    [
        "..",
        "../a.docx",
        "folder/..",
        "folder/../../other/a.docx",
        "..\\other\\a.docx",
        "folder\\..\\..\\a.docx",
    ],
)
def test_ensure_no_parent_segments_with_parent_segments_raises(path: str):
    with pytest.raises(PermissionError) as raised:
        ensure_no_parent_segments(path)
    # The message can reach the client: it carries no path
    assert str(raised.value) == PARENT_SEGMENTS_MESSAGE
