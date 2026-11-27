import asyncio
from collections import defaultdict
from collections.abc import Sequence

import pytest

from groupdocs_viewer_ui.cache.memory import InMemoryCache
from groupdocs_viewer_ui.viewer.caching import CachingViewer, FileLocks
from groupdocs_viewer_ui.viewer.entities import (
    DocumentInfo,
    FileCredentials,
    Page,
    Thumb,
)
from tests.conftest import FakeViewer

CREDS = FileCredentials(file_path="/a.docx")


def _calls(viewer, name):
    return [c for c in viewer.calls if c[0] == name]


@pytest.mark.asyncio
async def test_get_document_info_caches_and_round_trips(fake_viewer):
    cv = CachingViewer(fake_viewer, InMemoryCache())

    first = await cv.get_document_info(CREDS)
    second = await cv.get_document_info(CREDS)

    assert first == second
    assert len(_calls(fake_viewer, "get_document_info")) == 1


@pytest.mark.asyncio
async def test_get_page_caches(fake_viewer):
    cv = CachingViewer(fake_viewer, InMemoryCache())

    page1 = await cv.get_page(CREDS, 1)
    page1_again = await cv.get_page(CREDS, 1)

    assert page1.data == page1_again.data
    assert len(_calls(fake_viewer, "get_page")) == 1


@pytest.mark.asyncio
async def test_get_pages_only_renders_misses(fake_viewer):
    cv = CachingViewer(fake_viewer, InMemoryCache())

    # Warm pages 1 and 2
    await cv.get_pages(CREDS, [1, 2])
    fake_viewer.calls.clear()

    # Ask for 1, 2, 3 — only 3 should be sent to the inner viewer
    pages = await cv.get_pages(CREDS, [1, 2, 3])
    assert [p.number for p in pages] == [1, 2, 3]
    batch_calls = _calls(fake_viewer, "get_pages")
    assert len(batch_calls) == 1
    assert batch_calls[0][1] == ("/a.docx", (3,))


@pytest.mark.asyncio
async def test_get_pages_skips_inner_call_when_fully_cached(fake_viewer):
    cv = CachingViewer(fake_viewer, InMemoryCache())
    await cv.get_pages(CREDS, [1, 2])
    fake_viewer.calls.clear()

    pages = await cv.get_pages(CREDS, [1, 2])
    assert [p.number for p in pages] == [1, 2]
    assert _calls(fake_viewer, "get_pages") == []


@pytest.mark.asyncio
async def test_get_pdf_caches(fake_viewer):
    cv = CachingViewer(fake_viewer, InMemoryCache())
    pdf1 = await cv.get_pdf(CREDS)
    pdf2 = await cv.get_pdf(CREDS)
    assert pdf1 == pdf2
    assert len(_calls(fake_viewer, "get_pdf")) == 1


@pytest.mark.asyncio
async def test_get_thumbs_only_renders_misses(fake_viewer):
    cv = CachingViewer(fake_viewer, InMemoryCache())
    await cv.get_thumbs(CREDS, [1])
    fake_viewer.calls.clear()
    thumbs = await cv.get_thumbs(CREDS, [1, 2])
    assert [t.number for t in thumbs] == [1, 2]
    batch = _calls(fake_viewer, "get_thumbs")
    assert len(batch) == 1
    assert batch[0][1] == ("/a.docx", (2,))


@pytest.mark.asyncio
async def test_extensions_pass_through(fake_viewer):
    cv = CachingViewer(fake_viewer, InMemoryCache())
    assert cv.page_extension == fake_viewer.page_extension
    assert cv.thumb_extension == fake_viewer.thumb_extension


@pytest.mark.asyncio
async def test_create_app_wraps_viewer_when_cache_supplied(tmp_path, fake_viewer):
    from starlette.testclient import TestClient

    from groupdocs_viewer_ui import Config, create_app
    from groupdocs_viewer_ui.storage.local import LocalFileStorage

    cache = InMemoryCache()
    app = create_app(
        Config(),
        storage=LocalFileStorage(tmp_path),
        cache=cache,
        viewer=fake_viewer,
    )
    # The state-stored viewer should be the wrapping CachingViewer, not the raw fake.
    assert isinstance(app.state.viewer, CachingViewer)

    with TestClient(app) as client:
        client.get("/viewer-api/get-page?file=a.docx&page=1")
        client.get("/viewer-api/get-page?file=a.docx&page=1")
    assert len(_calls(fake_viewer, "get_page")) == 1


# --- renders of one document run one at a time ---------------------------------


class _SlowViewer(FakeViewer):
    """Takes a moment per render and records how many renders run at once."""

    def __init__(self) -> None:
        super().__init__()
        self.running: dict[str, int] = defaultdict(int)
        self.most_at_once: dict[str, int] = defaultdict(int)
        self.most_at_once_overall = 0

    async def _render(self, file_path: str) -> None:
        self.running[file_path] += 1
        self.most_at_once[file_path] = max(
            self.most_at_once[file_path], self.running[file_path]
        )
        self.most_at_once_overall = max(
            self.most_at_once_overall, sum(self.running.values())
        )
        await asyncio.sleep(0.01)
        self.running[file_path] -= 1

    async def get_document_info(self, creds: FileCredentials) -> DocumentInfo:
        await self._render(creds.file_path)
        return await super().get_document_info(creds)

    async def get_page(self, creds: FileCredentials, page_number: int) -> Page:
        await self._render(creds.file_path)
        return await super().get_page(creds, page_number)

    async def get_pages(
        self, creds: FileCredentials, page_numbers: Sequence[int]
    ) -> list[Page]:
        await self._render(creds.file_path)
        return await super().get_pages(creds, page_numbers)

    async def get_thumb(self, creds: FileCredentials, page_number: int) -> Thumb:
        await self._render(creds.file_path)
        return await super().get_thumb(creds, page_number)

    async def get_pdf(self, creds: FileCredentials) -> bytes:
        await self._render(creds.file_path)
        return await super().get_pdf(creds)


@pytest.mark.asyncio
async def test_concurrent_requests_for_one_thumbnail_render_it_once():
    viewer = _SlowViewer()
    cv = CachingViewer(viewer, InMemoryCache())

    thumbs = await asyncio.gather(*(cv.get_thumb(CREDS, 1) for _ in range(5)))

    assert {t.data for t in thumbs} == {b"\x89PNG-fake"}
    assert len(_calls(viewer, "get_thumb")) == 1


@pytest.mark.asyncio
async def test_concurrent_requests_for_one_document_info_render_it_once():
    viewer = _SlowViewer()
    cv = CachingViewer(viewer, InMemoryCache())

    await asyncio.gather(*(cv.get_document_info(CREDS) for _ in range(3)))
    await asyncio.gather(*(cv.get_pdf(CREDS) for _ in range(3)))
    await asyncio.gather(*(cv.get_page(CREDS, 2) for _ in range(3)))

    assert len(_calls(viewer, "get_document_info")) == 1
    assert len(_calls(viewer, "get_pdf")) == 1
    assert len(_calls(viewer, "get_page")) == 1


@pytest.mark.asyncio
async def test_renders_of_one_document_run_one_at_a_time():
    viewer = _SlowViewer()
    cv = CachingViewer(viewer, InMemoryCache())

    await asyncio.gather(
        *(cv.get_thumb(CREDS, n) for n in (1, 2, 3)),
        cv.get_page(CREDS, 1),
        cv.get_pages(CREDS, [2, 3]),
    )

    assert viewer.most_at_once["/a.docx"] == 1


@pytest.mark.asyncio
async def test_renders_of_different_documents_run_in_parallel():
    viewer = _SlowViewer()
    cv = CachingViewer(viewer, InMemoryCache())

    await asyncio.gather(
        cv.get_thumb(FileCredentials(file_path="/a.docx"), 1),
        cv.get_thumb(FileCredentials(file_path="/b.docx"), 1),
    )

    assert viewer.most_at_once_overall == 2


@pytest.mark.asyncio
async def test_batch_renders_only_the_pages_another_request_did_not_render():
    viewer = _SlowViewer()
    cv = CachingViewer(viewer, InMemoryCache())

    await asyncio.gather(cv.get_pages(CREDS, [1, 2]), cv.get_pages(CREDS, [1, 2, 3]))

    rendered = [number for _, (_, numbers) in _calls(viewer, "get_pages") for number in numbers]
    assert sorted(rendered) == [1, 2, 3]


@pytest.mark.asyncio
async def test_lock_table_is_empty_once_renders_are_done():
    viewer = _SlowViewer()
    cv = CachingViewer(viewer, InMemoryCache())

    await asyncio.gather(*(cv.get_thumb(CREDS, n) for n in (1, 2, 3, 1)))

    assert len(cv._locks) == 0


@pytest.mark.asyncio
async def test_lock_entry_is_dropped_when_a_render_fails():
    class FailingViewer(FakeViewer):
        async def get_thumb(self, creds: FileCredentials, page_number: int) -> Thumb:
            raise RuntimeError("render failed")

    cv = CachingViewer(FailingViewer(), InMemoryCache())

    with pytest.raises(RuntimeError):
        await cv.get_thumb(CREDS, 1)

    assert len(cv._locks) == 0


@pytest.mark.asyncio
async def test_file_locks_keep_an_entry_while_a_request_waits():
    locks = FileLocks()
    holding = asyncio.Event()
    release = asyncio.Event()

    async def hold() -> None:
        async with locks.hold("/a.docx"):
            holding.set()
            await release.wait()

    async def wait() -> None:
        async with locks.hold("/a.docx"):
            pass

    first = asyncio.ensure_future(hold())
    await holding.wait()
    second = asyncio.ensure_future(wait())
    await asyncio.sleep(0)
    assert len(locks) == 1

    release.set()
    await asyncio.gather(first, second)
    assert len(locks) == 0
