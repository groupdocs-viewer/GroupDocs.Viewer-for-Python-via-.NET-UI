from pathlib import Path

import pytest

from groupdocs_viewer_ui.cache.keys import resource_cache_key
from groupdocs_viewer_ui.cache.local import LocalFileCache


@pytest.mark.asyncio
async def test_returns_none_for_missing_key(tmp_path: Path):
    cache = LocalFileCache(tmp_path)
    assert await cache.try_get("p1.html", "/a.docx") is None


@pytest.mark.asyncio
async def test_set_then_get_round_trips(tmp_path: Path):
    cache = LocalFileCache(tmp_path)
    await cache.set("p1.html", "/a.docx", b"<html>hi</html>")
    assert await cache.try_get("p1.html", "/a.docx") == b"<html>hi</html>"


@pytest.mark.asyncio
async def test_persists_across_instances(tmp_path: Path):
    await LocalFileCache(tmp_path).set("p1.html", "/a.docx", b"persisted")
    fresh = LocalFileCache(tmp_path)
    assert await fresh.try_get("p1.html", "/a.docx") == b"persisted"


@pytest.mark.asyncio
async def test_remove_drops_all_keys_for_a_file(tmp_path: Path):
    cache = LocalFileCache(tmp_path)
    await cache.set("info.json", "/a.docx", b'{"x":1}')
    await cache.set("p1.html", "/a.docx", b"page")
    await cache.set("p1.html", "/b.docx", b"other")

    await cache.remove("/a.docx")

    assert await cache.try_get("info.json", "/a.docx") is None
    assert await cache.try_get("p1.html", "/a.docx") is None
    assert await cache.try_get("p1.html", "/b.docx") == b"other"


@pytest.mark.asyncio
async def test_files_with_problematic_chars_are_safely_hashed(tmp_path: Path):
    cache = LocalFileCache(tmp_path)
    weird = "../../etc/passwd?x=1&y=2"
    await cache.set("p1.html", weird, b"hi")
    assert await cache.try_get("p1.html", weird) == b"hi"
    # The on-disk directory is the hash, not the raw path
    assert not (tmp_path / "etc").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "key",
    [
        "",
        ".",
        "..",
        "../outside.txt",
        "p1_x/../../../outside.txt",
        r"p1_x\..\..\..\outside.txt",
        "sub/p1.html",
    ],
)
async def test_refuses_keys_that_are_not_plain_file_names(tmp_path: Path, key: str):
    cache = LocalFileCache(tmp_path / "cache")
    with pytest.raises(PermissionError):
        await cache.try_get(key, "/a.docx")
    with pytest.raises(PermissionError):
        await cache.set(key, "/a.docx", b"x")
    assert not (tmp_path / "outside.txt").exists()


@pytest.mark.asyncio
async def test_resource_key_cannot_read_or_truncate_files_outside_the_cache(
    tmp_path: Path,
):
    # A page resource's name comes from the client; one that climbs out of the
    # entry's folder must neither read nor overwrite the file it points at.
    secret = tmp_path / "secret.txt"
    secret.write_bytes(b"secret")
    cache = LocalFileCache(tmp_path / "cache")
    key = resource_cache_key(1, "x/../../../secret.txt")
    with pytest.raises(PermissionError):
        await cache.try_get(key, "test.png")
    with pytest.raises(PermissionError):
        await cache.set(key, "test.png", b"")
    assert secret.read_bytes() == b"secret"


@pytest.mark.asyncio
async def test_page_resource_keys_still_round_trip(tmp_path: Path):
    cache = LocalFileCache(tmp_path)
    key = resource_cache_key(2, "f1.woff2")
    await cache.set(key, "/a.docx", b"font")
    assert await cache.try_get(key, "/a.docx") == b"font"


# Ported from the .NET UI's LocalFileCacheTests: {base}/Cache is the cache
# folder, {base}/Outside is outside of it.


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["info.json", "file.pdf", "p1.html", "p1_t.png", "p1_f0.woff"])
async def test_viewer_cache_keys_round_trip(tmp_path: Path, key: str):
    cache = LocalFileCache(tmp_path / "Cache")
    await cache.set(key, "doc.pdf", b"\x07\x08\x09")
    assert await cache.try_get(key, "doc.pdf") == b"\x07\x08\x09"


@pytest.mark.asyncio
async def test_rooted_file_path_is_stored_inside_the_cache_folder(tmp_path: Path):
    outside = tmp_path / "Outside"
    outside.mkdir()
    cache = LocalFileCache(tmp_path / "Cache")
    file_path = str(outside / "doc.pdf")

    await cache.set("p1.html", file_path, b"\x01\x02\x03")

    assert await cache.try_get("p1.html", file_path) == b"\x01\x02\x03"
    assert list(outside.iterdir()) == []
    assert len(list((tmp_path / "Cache").rglob("p1.html"))) == 1


@pytest.mark.asyncio
async def test_remove_with_rooted_file_path_does_not_delete_outside_the_cache_folder(
    tmp_path: Path,
):
    outside = tmp_path / "Outside"
    outside.mkdir()
    keep = outside / "keep.txt"
    keep.write_text("keep")
    cache = LocalFileCache(tmp_path / "Cache")

    await cache.remove(str(outside))

    assert keep.read_text() == "keep"
