import os
from pathlib import Path

import pytest

from groupdocs_viewer_ui.storage.local import ACCESS_DENIED_MESSAGE, LocalFileStorage


@pytest.mark.asyncio
async def test_list_empty_root(tmp_path: Path):
    storage = LocalFileStorage(tmp_path)
    assert await storage.list_dirs_and_files("") == []


@pytest.mark.asyncio
async def test_list_files_and_dirs_sorted_dirs_first(tmp_path: Path):
    (tmp_path / "a.docx").write_bytes(b"aaa")
    (tmp_path / "b.pdf").write_bytes(b"bb")
    (tmp_path / "sub").mkdir()

    storage = LocalFileStorage(tmp_path)
    entries = await storage.list_dirs_and_files("")
    assert [e.file_path for e in entries] == ["sub", "a.docx", "b.pdf"]
    assert entries[0].is_directory is True
    assert entries[1].is_directory is False
    assert entries[1].size == 3


@pytest.mark.asyncio
async def test_list_skips_hidden(tmp_path: Path):
    (tmp_path / ".hidden").write_bytes(b"x")
    (tmp_path / "visible.txt").write_bytes(b"x")
    storage = LocalFileStorage(tmp_path)
    entries = await storage.list_dirs_and_files("")
    assert [e.file_path for e in entries] == ["visible.txt"]


@pytest.mark.asyncio
async def test_read_file(tmp_path: Path):
    (tmp_path / "a.txt").write_bytes(b"hello")
    storage = LocalFileStorage(tmp_path)
    assert await storage.read_file("a.txt") == b"hello"


@pytest.mark.asyncio
async def test_write_file_generates_unique_name_by_default(tmp_path: Path):
    storage = LocalFileStorage(tmp_path)
    first = await storage.write_file("doc.txt", b"1")
    second = await storage.write_file("doc.txt", b"2")
    assert first == "doc.txt"
    assert second == "doc (1).txt"
    assert (tmp_path / "doc.txt").read_bytes() == b"1"
    assert (tmp_path / "doc (1).txt").read_bytes() == b"2"


@pytest.mark.asyncio
async def test_write_file_rewrite_overwrites(tmp_path: Path):
    storage = LocalFileStorage(tmp_path)
    await storage.write_file("doc.txt", b"1")
    result = await storage.write_file("doc.txt", b"updated", rewrite=True)
    assert result == "doc.txt"
    assert (tmp_path / "doc.txt").read_bytes() == b"updated"


@pytest.mark.asyncio
async def test_write_strips_incoming_path_separators(tmp_path: Path):
    storage = LocalFileStorage(tmp_path)
    result = await storage.write_file("../escape.txt", b"x")
    # The incoming name is reduced to its basename; file lands at the root.
    assert result == "escape.txt"
    assert (tmp_path / "escape.txt").exists()


@pytest.mark.asyncio
async def test_read_blocks_path_traversal(tmp_path: Path):
    storage = LocalFileStorage(tmp_path)
    with pytest.raises(PermissionError):
        await storage.read_file("../etc/passwd")


# --- paths from the client stay inside the storage folder ---------------------
#
# Ported from the .NET UI's LocalFileStorageTests. Layout: {base}/Files is the
# storage folder, {base}/Secret and {base}/Files2 are outside of it.


@pytest.fixture
def base(tmp_path: Path) -> Path:
    files = tmp_path / "Files"
    (files / "sub").mkdir(parents=True)
    (files / "a.txt").write_text("a")
    (files / "sub" / "inner.txt").write_text("inner")
    (tmp_path / "Secret").mkdir()
    (tmp_path / "Secret" / "secret.txt").write_text("secret")
    (tmp_path / "Files2").mkdir()
    (tmp_path / "Files2" / "other.txt").write_text("other")
    return tmp_path


@pytest.fixture
def storage(base: Path) -> LocalFileStorage:
    return LocalFileStorage(base / "Files")


def _symlink_or_skip(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target)
    except OSError as exc:  # Windows without the symlink privilege
        pytest.skip(f"symbolic links are not available: {exc}")


def _link_folder(link: Path, target: Path) -> None:
    """A link to a folder: a symbolic link, or a junction where those need a privilege."""
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        import _winapi

        _winapi.CreateJunction(str(target), str(link))


@pytest.mark.asyncio
@pytest.mark.parametrize("dir_path", ["", ".", "/"])
async def test_list_dirs_and_files_with_storage_folder_lists_storage_folder(
    storage: LocalFileStorage, dir_path: str
):
    entries = await storage.list_dirs_and_files(dir_path)
    assert [e.file_path for e in entries] == ["sub", "a.txt"]


@pytest.mark.asyncio
async def test_list_dirs_and_files_with_nested_folder_returns_relative_paths(
    storage: LocalFileStorage,
):
    entries = await storage.list_dirs_and_files("sub")
    assert [e.file_path for e in entries] == ["sub/inner.txt"]


@pytest.mark.asyncio
@pytest.mark.parametrize("dir_path", ["..", "../Secret", "sub/../.."])
async def test_list_dirs_and_files_with_path_outside_storage_raises(
    storage: LocalFileStorage, dir_path: str
):
    with pytest.raises(PermissionError):
        await storage.list_dirs_and_files(dir_path)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("file_path", "expected"),
    [
        ("a.txt", b"a"),
        ("/a.txt", b"a"),
        ("sub/inner.txt", b"inner"),
        ("/sub/inner.txt", b"inner"),
        ("sub/../a.txt", b"a"),
    ],
)
async def test_read_file_with_path_inside_storage_returns_content(
    storage: LocalFileStorage, file_path: str, expected: bytes
):
    assert await storage.read_file(file_path) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "file_path",
    [
        "../Secret/secret.txt",
        "sub/../../Secret/secret.txt",
        "../Files2/other.txt",
        # Backslashes separate folders on every platform here
        "..\\Secret\\secret.txt",
        "sub\\..\\..\\Secret\\secret.txt",
    ],
)
async def test_read_file_with_path_outside_storage_raises(
    storage: LocalFileStorage, file_path: str
):
    with pytest.raises(PermissionError):
        await storage.read_file(file_path)


@pytest.mark.asyncio
async def test_read_file_with_null_char_in_path_raises(storage: LocalFileStorage):
    with pytest.raises(PermissionError):
        await storage.read_file("a\0.txt")


@pytest.mark.asyncio
async def test_read_file_with_absolute_path_does_not_read_outside_storage(
    base: Path, storage: LocalFileStorage
):
    secret_path = str(base / "Secret" / "secret.txt")
    if os.name == "nt":
        with pytest.raises(PermissionError):
            await storage.read_file(secret_path)
    else:
        # A leading "/" refers to the storage folder, so the file is looked up inside it
        with pytest.raises(FileNotFoundError):
            await storage.read_file(secret_path)


@pytest.mark.asyncio
async def test_read_file_with_root_relative_path_looks_up_file_inside_storage(
    base: Path, storage: LocalFileStorage
):
    secret_path = base / "Secret" / "secret.txt"
    root_relative = "/" + secret_path.relative_to(secret_path.anchor).as_posix()
    with pytest.raises(FileNotFoundError):
        await storage.read_file(root_relative)


@pytest.mark.asyncio
@pytest.mark.skipif(os.name != "nt", reason="drive letters are file name characters elsewhere")
async def test_read_file_with_drive_qualified_path_raises(storage: LocalFileStorage):
    with pytest.raises(PermissionError):
        await storage.read_file("C:secret.txt")


@pytest.mark.asyncio
async def test_read_file_with_unc_path_looks_up_file_inside_storage(
    base: Path, storage: LocalFileStorage
):
    (base / "Files" / "server" / "share").mkdir(parents=True)
    (base / "Files" / "server" / "share" / "doc.txt").write_text("inside")
    assert await storage.read_file("\\\\server\\share\\doc.txt") == b"inside"


@pytest.mark.asyncio
async def test_read_file_when_path_is_outside_storage_does_not_expose_path_in_message(
    storage: LocalFileStorage,
):
    with pytest.raises(PermissionError) as raised:
        await storage.read_file("../Secret/password-secret.txt")
    assert "Secret" not in str(raised.value)
    # The API answers 403 "Password Required" for errors that mention a password
    assert "password" not in str(raised.value).lower()
    assert str(raised.value) == ACCESS_DENIED_MESSAGE


@pytest.mark.asyncio
async def test_read_file_does_not_follow_a_link_out_of_the_storage_folder(
    base: Path, storage: LocalFileStorage
):
    _link_folder(base / "Files" / "linked", base / "Secret")
    with pytest.raises(PermissionError):
        await storage.read_file("linked/secret.txt")
    with pytest.raises(PermissionError):
        await storage.list_dirs_and_files("linked")


@pytest.mark.asyncio
async def test_read_file_follows_a_link_that_stays_inside_the_storage_folder(
    base: Path, storage: LocalFileStorage
):
    _link_folder(base / "Files" / "alias", base / "Files" / "sub")
    assert await storage.read_file("alias/inner.txt") == b"inner"


@pytest.mark.asyncio
@pytest.mark.parametrize("rewrite", [True, False])
async def test_write_file_with_path_outside_storage_does_not_create_file_outside(
    base: Path, storage: LocalFileStorage, rewrite: bool
):
    # The name is reduced to its basename, so the file lands in the storage folder
    assert await storage.write_file("../evil.txt", b"1", rewrite=rewrite) == "evil.txt"
    assert not (base / "evil.txt").exists()


@pytest.mark.asyncio
async def test_write_file_with_absolute_path_does_not_create_file_outside_storage(
    base: Path, storage: LocalFileStorage
):
    target = base / "Secret" / "evil.txt"
    assert await storage.write_file(str(target), b"1", rewrite=True) == "evil.txt"
    assert not target.exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("file_name", ["..", ".", "sub/..", "", "a\0.txt"])
async def test_write_file_refuses_names_that_are_not_file_names(
    base: Path, storage: LocalFileStorage, file_name: str
):
    with pytest.raises(PermissionError):
        await storage.write_file(file_name, b"1", rewrite=True)
    assert sorted(p.name for p in base.iterdir()) == ["Files", "Files2", "Secret"]


@pytest.mark.asyncio
async def test_write_file_does_not_follow_a_link_out_of_the_storage_folder(
    base: Path, storage: LocalFileStorage
):
    secret = base / "Secret" / "secret.txt"
    _symlink_or_skip(base / "Files" / "link.txt", secret)
    with pytest.raises(PermissionError):
        await storage.write_file("link.txt", b"changed", rewrite=True)
    assert secret.read_text() == "secret"
