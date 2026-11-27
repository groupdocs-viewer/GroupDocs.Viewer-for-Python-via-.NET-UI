"""The ``configure_*_view_options`` callables of ``SelfHostViewer``.

Each callable is called on the options built for every render, before the
render, so every setting it makes reaches the engine. The .NET UI copies its
configured options field by field instead, and dropped ``PdfOptimizationOptions``
until 26.10.0; its ``ViewOptionsExtensionsTests`` cover that copy.

``groupdocs.viewer`` is replaced by a fake that records what it is asked, so
these tests need neither the engine nor a licence.
"""
from __future__ import annotations

import sys
import types
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from groupdocs_viewer_ui.storage.local import LocalFileStorage
from groupdocs_viewer_ui.viewer.entities import FileCredentials
from groupdocs_viewer_ui.viewer.selfhost import SelfHostViewer

CREDS = FileCredentials(file_path="a.docx")


class _Options:
    """Fake view options: the base settings exist, as on the real BaseViewOptions."""

    render_notes = False
    render_hidden_pages = False
    default_font_name = ""
    archive_options = None
    cad_options = None
    email_options = None
    outlook_options = None
    mail_storage_options = None
    pdf_options = None
    project_management_options = None
    spreadsheet_options = None
    word_processing_options = None
    visio_rendering_options = None
    text_options = None
    presentation_options = None
    web_document_options = None

    def __init__(self, kind: str, *templates: str) -> None:
        self.kind = kind
        self.templates = templates


class _HtmlViewOptions(_Options):
    @classmethod
    def for_embedded_resources(cls, page_tpl: str) -> _HtmlViewOptions:
        return cls("embedded", page_tpl)

    @classmethod
    def for_external_resources(
        cls, page_tpl: str, resource_tpl: str, url_tpl: str
    ) -> _HtmlViewOptions:
        return cls("external", page_tpl, resource_tpl, url_tpl)


class _PngViewOptions(_Options):
    def __init__(self, page_tpl: str) -> None:
        super().__init__("png", page_tpl)


class _PdfViewOptions(_Options):
    def __init__(self, output_path: str) -> None:
        super().__init__("pdf", output_path)


class _ViewInfoOptions:
    def __init__(self, source: Any) -> None:
        self.source = source

    @classmethod
    def for_html_view(cls) -> _ViewInfoOptions:
        return cls("for_html_view")

    @classmethod
    def for_png_view(cls) -> _ViewInfoOptions:
        return cls("for_png_view")

    @classmethod
    def from_html_view_options(cls, options: _HtmlViewOptions) -> _ViewInfoOptions:
        return cls(options)

    @classmethod
    def from_png_view_options(cls, options: _PngViewOptions) -> _ViewInfoOptions:
        return cls(options)


class _Engine:
    """Records the options of every call and writes the files a render makes."""

    def __init__(self) -> None:
        self.views: list[tuple[_Options, list[int] | None]] = []
        self.info_options: list[_ViewInfoOptions] = []

    def viewer_class(self) -> type:
        engine = self

        class Viewer:
            def __init__(self, stream: Any, load_options: Any = None) -> None:
                pass

            def __enter__(self) -> Viewer:
                return self

            def __exit__(self, *exc: object) -> None:
                return None

            def get_view_info(self, options: _ViewInfoOptions) -> Any:
                engine.info_options.append(options)
                page = SimpleNamespace(number=1, width=100, height=200, name="")
                return SimpleNamespace(
                    file_type=SimpleNamespace(extension=".docx"),
                    pages=[page],
                    printing_allowed=True,
                )

            def view(self, options: _Options, pages: list[int] | None = None) -> None:
                engine.views.append((options, pages))
                if options.kind == "pdf":
                    Path(options.templates[0]).write_bytes(b"%PDF-fake")
                    return
                for number in pages or []:
                    path = options.templates[0].replace("{0}", str(number))
                    Path(path).write_bytes(f"page {number}".encode())

        return Viewer


@pytest.fixture
def engine(monkeypatch: pytest.MonkeyPatch) -> _Engine:
    recorder = _Engine()
    viewer_module = types.ModuleType("groupdocs.viewer")
    viewer_module.Viewer = recorder.viewer_class()  # type: ignore[attr-defined]
    options_module = types.ModuleType("groupdocs.viewer.options")
    options_module.HtmlViewOptions = _HtmlViewOptions  # type: ignore[attr-defined]
    options_module.PngViewOptions = _PngViewOptions  # type: ignore[attr-defined]
    options_module.PdfViewOptions = _PdfViewOptions  # type: ignore[attr-defined]
    options_module.ViewInfoOptions = _ViewInfoOptions  # type: ignore[attr-defined]
    options_module.LoadOptions = SimpleNamespace  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "groupdocs.viewer", viewer_module)
    monkeypatch.setitem(sys.modules, "groupdocs.viewer.options", options_module)
    return recorder


@pytest.fixture
def storage(tmp_path: Path) -> LocalFileStorage:
    (tmp_path / "a.docx").write_bytes(b"document")
    return LocalFileStorage(tmp_path)


@pytest.mark.asyncio
async def test_pdf_options_callable_sets_the_pdf_optimization_options_of_the_pdf(
    engine: _Engine, storage: LocalFileStorage
):
    def configure(options: Any) -> None:
        options.pdf_optimization_options = "optimize spreadsheets"

    viewer = SelfHostViewer(storage=storage, configure_pdf_view_options=configure)

    assert await viewer.get_pdf(CREDS) == b"%PDF-fake"
    [(options, _)] = engine.views
    assert options.kind == "pdf"
    assert options.pdf_optimization_options == "optimize spreadsheets"


@pytest.mark.asyncio
async def test_html_options_callable_reaches_every_page_render(
    engine: _Engine, storage: LocalFileStorage
):
    configured: list[Any] = []

    def configure(options: Any) -> None:
        options.exclude_fonts = True
        configured.append(options)

    viewer = SelfHostViewer(storage=storage, configure_html_view_options=configure)

    await viewer.get_pages(CREDS, [1, 2])
    await viewer.get_page(CREDS, 3)

    assert [(options.kind, options.exclude_fonts) for options, _ in engine.views] == [
        ("embedded", True),
        ("embedded", True),
    ]
    # A fresh options object for every render.
    assert [options for options, _ in engine.views] == configured
    assert configured[0] is not configured[1]


@pytest.mark.asyncio
async def test_html_options_callable_reaches_renders_with_external_resources(
    engine: _Engine, storage: LocalFileStorage
):
    def configure(options: Any) -> None:
        options.minify = True

    viewer = SelfHostViewer(
        storage=storage,
        html_external_resources=True,
        resource_url_template_factory=lambda file: f"/r?file={file}&page={{0}}&name={{1}}",
        configure_html_view_options=configure,
    )

    await viewer.get_page(CREDS, 1)

    [(options, _)] = engine.views
    assert options.kind == "external"
    assert options.minify is True


@pytest.mark.asyncio
async def test_png_options_callable_reaches_image_pages_and_thumbnails_keep_their_width(
    engine: _Engine, storage: LocalFileStorage
):
    def configure(options: Any) -> None:
        options.width = 2000
        options.max_width = 5000

    viewer = SelfHostViewer(
        "image", storage=storage, thumb_width=300, configure_png_view_options=configure
    )

    await viewer.get_page(CREDS, 1)
    await viewer.get_thumb(CREDS, 1)

    (page_options, _), (thumb_options, _) = engine.views
    assert (page_options.width, page_options.max_width) == (2000, 5000)
    assert (thumb_options.width, thumb_options.max_width) == (300, 5000)


@pytest.mark.asyncio
async def test_html_mode_thumbnails_take_the_document_settings_of_the_html_options(
    engine: _Engine, storage: LocalFileStorage
):
    def configure(options: Any) -> None:
        options.spreadsheet_options = "split sheets into pages of 100 rows"
        options.render_hidden_pages = True
        options.exclude_fonts = True  # an HTML setting, not a document one

    viewer = SelfHostViewer(storage=storage, configure_html_view_options=configure)

    await viewer.get_thumbs(CREDS, [1])

    [(options, _)] = engine.views
    assert options.kind == "png"
    assert options.spreadsheet_options == "split sheets into pages of 100 rows"
    assert options.render_hidden_pages is True
    assert not hasattr(options, "exclude_fonts")
    assert options.width == 300


@pytest.mark.asyncio
async def test_document_info_is_taken_from_the_configured_options_of_the_mode(
    engine: _Engine, storage: LocalFileStorage
):
    def configure(options: Any) -> None:
        options.spreadsheet_options = "split sheets into pages of 100 rows"

    html = SelfHostViewer(storage=storage, configure_html_view_options=configure)
    image = SelfHostViewer("image", storage=storage, configure_png_view_options=configure)

    await html.get_document_info(CREDS)
    await image.get_document_info(CREDS)

    html_source, image_source = (options.source for options in engine.info_options)
    assert (html_source.kind, html_source.spreadsheet_options) == (
        "embedded",
        "split sheets into pages of 100 rows",
    )
    assert (image_source.kind, image_source.spreadsheet_options) == (
        "png",
        "split sheets into pages of 100 rows",
    )


@pytest.mark.asyncio
async def test_without_callables_the_options_are_the_defaults(
    engine: _Engine, storage: LocalFileStorage
):
    viewer = SelfHostViewer(storage=storage, thumb_width=120)

    await viewer.get_document_info(CREDS)
    await viewer.get_page(CREDS, 1)
    await viewer.get_thumb(CREDS, 1)
    await viewer.get_pdf(CREDS)

    assert [options.source for options in engine.info_options] == ["for_html_view"]
    page, thumb, pdf = (options for options, _ in engine.views)
    assert (page.kind, thumb.kind, pdf.kind) == ("embedded", "png", "pdf")
    assert thumb.width == 120
    assert thumb.spreadsheet_options is None
    assert not hasattr(pdf, "pdf_optimization_options")
