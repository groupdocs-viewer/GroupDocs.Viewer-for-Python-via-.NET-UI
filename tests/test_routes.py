"""Integration tests for the 9 viewer API endpoints, driven by FakeViewer."""
from __future__ import annotations

import io
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from groupdocs_viewer_ui import Config, create_app
from groupdocs_viewer_ui.api import url_download
from groupdocs_viewer_ui.api.routes import _is_password_error
from groupdocs_viewer_ui.cache.local import LocalFileCache
from groupdocs_viewer_ui.storage.local import LocalFileStorage
from groupdocs_viewer_ui.viewer.entities import DocumentInfo, FileCredentials, Page
from tests.conftest import FakeViewer
from tests.fake_network import PUBLIC_IP, CannedBackend, FakeDns, http_response


def _client(tmp_path: Path, viewer, **config_overrides):
    cfg = Config(**config_overrides)
    storage = LocalFileStorage(tmp_path)
    return TestClient(create_app(cfg, storage=storage, viewer=viewer))


def test_list_dir_returns_files_camel_case(tmp_path: Path, fake_viewer):
    (tmp_path / "a.docx").write_bytes(b"x" * 4)
    (tmp_path / "sub").mkdir()
    with _client(tmp_path, fake_viewer) as client:
        response = client.post("/viewer-api/list-dir", json={"path": ""})
        assert response.status_code == 200
        items = response.json()
        assert items == [
            {"path": "sub", "name": "sub", "isDir": True, "size": 0},
            {"path": "a.docx", "name": "a.docx", "isDir": False, "size": 4},
        ]


def test_list_dir_returns_500_when_disabled(tmp_path: Path, fake_viewer):
    with _client(tmp_path, fake_viewer, enable_file_browser=False) as client:
        response = client.post("/viewer-api/list-dir", json={"path": ""})
        assert response.status_code == 500


def test_upload_file_saves_to_storage(tmp_path: Path, fake_viewer):
    with _client(tmp_path, fake_viewer) as client:
        response = client.post(
            "/viewer-api/upload-file",
            files={"file": ("upload.txt", io.BytesIO(b"hi"), "text/plain")},
        )
        assert response.status_code == 200
        assert response.json() == {"file": "upload.txt"}
        assert (tmp_path / "upload.txt").read_bytes() == b"hi"


def test_view_data_returns_pages_with_urls(tmp_path: Path, fake_viewer):
    (tmp_path / "a.docx").write_bytes(b"x")
    with _client(tmp_path, fake_viewer, preload_pages=2) as client:
        response = client.post(
            "/viewer-api/view-data", json={"file": "a.docx"}
        )
        assert response.status_code == 200
        body = response.json()
        assert body["file"] == "a.docx"
        assert body["fileType"] == "docx"
        assert body["fileName"] == "a.docx"
        assert body["canPrint"] is True
        # 3 pages total (FakeViewer default), preload=2 → first two have URLs
        assert len(body["pages"]) == 3
        assert body["pages"][0]["pageUrl"] == "/get-page?file=a.docx&page=1"
        assert body["pages"][0]["thumbUrl"] == "/get-thumb?file=a.docx&page=1"
        assert body["pages"][1]["pageUrl"] == "/get-page?file=a.docx&page=2"
        assert body["pages"][2]["pageUrl"] is None
        assert body["pages"][2]["thumbUrl"] is None


def test_view_data_returns_403_on_password_error(tmp_path: Path):
    from tests.conftest import FakeViewer

    viewer = FakeViewer(password_required=True)
    with _client(tmp_path, viewer) as client:
        response = client.post("/viewer-api/view-data", json={"file": "a.docx"})
        assert response.status_code == 403
        assert response.json() == {"error": "Password Required"}

        response2 = client.post(
            "/viewer-api/view-data",
            json={"file": "a.docx", "password": "wrong"},
        )
        assert response2.status_code == 403
        assert response2.json() == {"error": "Incorrect Password"}


def test_create_pages_returns_only_requested(tmp_path: Path, fake_viewer):
    with _client(tmp_path, fake_viewer) as client:
        response = client.post(
            "/viewer-api/create-pages",
            json={"file": "a.docx", "pages": [2]},
        )
        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        assert body[0]["number"] == 2
        assert body[0]["pageUrl"] == "/get-page?file=a.docx&page=2"


def test_create_pdf_returns_pdf_url(tmp_path: Path, fake_viewer):
    with _client(tmp_path, fake_viewer) as client:
        response = client.post("/viewer-api/create-pdf", json={"file": "a.docx"})
        assert response.status_code == 200
        assert response.json() == {"pdfUrl": "/get-pdf?file=a.docx"}


def test_get_page_returns_html_bytes(tmp_path: Path, fake_viewer):
    with _client(tmp_path, fake_viewer) as client:
        response = client.get("/viewer-api/get-page?file=a.docx&page=2")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/html")
        assert response.content == b"<html>page 2</html>"


def test_get_thumb_returns_png_bytes(tmp_path: Path, fake_viewer):
    with _client(tmp_path, fake_viewer) as client:
        response = client.get("/viewer-api/get-thumb?file=a.docx&page=1")
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"
        assert response.content == b"\x89PNG-fake"


def test_get_pdf_sets_attachment_disposition(tmp_path: Path, fake_viewer):
    with _client(tmp_path, fake_viewer) as client:
        response = client.get("/viewer-api/get-pdf?file=a.docx")
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/pdf"
        assert "attachment" in response.headers["content-disposition"]
        assert "a.pdf" in response.headers["content-disposition"]


def test_get_resource_returns_bytes_with_inferred_content_type(
    tmp_path: Path, fake_viewer
):
    with _client(tmp_path, fake_viewer) as client:
        response = client.get(
            "/viewer-api/get-resource?file=a.docx&page=1&resource=styles.css"
        )
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/css")
        assert response.content == b"/* styles.css */"


def test_get_resource_404_when_image_mode(tmp_path: Path, fake_viewer):
    with _client(tmp_path, fake_viewer, rendering_mode="image") as client:
        response = client.get(
            "/viewer-api/get-resource?file=a.docx&page=1&resource=img.png"
        )
        assert response.status_code == 500


def test_get_resource_404_for_names_that_are_paths(tmp_path: Path, fake_viewer):
    with _client(tmp_path, fake_viewer) as client:
        for resource in (
            "x%2F..%2F..%2F..%2Fsecret.txt",
            "..%5C..%5Csecret.txt",
            "sub%2Fstyles.css",
            "",
        ):
            response = client.get(
                f"/viewer-api/get-resource?file=a.docx&page=1&resource={resource}"
            )
            assert response.status_code == 404
            assert response.text == "Resource was not found"
    assert not [call for call in fake_viewer.calls if call[0] == "get_page_resource"]


def test_get_resource_with_local_cache_stays_inside_the_cache(
    tmp_path: Path, fake_viewer
):
    # Resource names that climb out of the cache folder, against LocalFileCache:
    # a file outside the cache folder is neither returned nor truncated.
    secret = tmp_path / "secret.txt"
    secret.write_bytes(b"secret")
    writable = tmp_path / "outside.txt"
    writable.write_bytes(b"keep me")
    app = create_app(
        Config(),
        storage=LocalFileStorage(tmp_path / "docs"),
        cache=LocalFileCache(tmp_path / "cache"),
        viewer=fake_viewer,
    )
    deep = "x%2F" + "..%2F" * 12 + "etc%2Fhostname"
    with TestClient(app) as client:
        for resource in (
            "x%2F..%2F..%2F..%2Fsecret.txt",
            deep,
            "x%2F..%2F..%2F..%2Foutside.txt",
        ):
            response = client.get(
                f"/viewer-api/get-resource?file=test.png&page=1&resource={resource}"
            )
            assert response.status_code == 404
            assert b"secret" not in response.content
    assert secret.read_bytes() == b"secret"
    assert writable.read_bytes() == b"keep me"


def test_upload_file_passes_only_the_file_name_to_storage(tmp_path: Path, fake_viewer):
    names: list[str] = []

    class RecordingStorage(LocalFileStorage):
        async def write_file(self, file_name, data, *, rewrite=False):
            names.append(file_name)
            return await super().write_file(file_name, data, rewrite=rewrite)

    app = create_app(Config(), storage=RecordingStorage(tmp_path), viewer=fake_viewer)
    with TestClient(app) as client:
        response = client.post(
            "/viewer-api/upload-file",
            files={"file": ("../../evil.txt", io.BytesIO(b"hi"), "text/plain")},
        )
        assert response.status_code == 200
        assert response.json() == {"file": "evil.txt"}
    assert names == ["evil.txt"]
    assert (tmp_path / "evil.txt").read_bytes() == b"hi"


# --- malformed requests: 400 before the viewer is called ----------------------


@pytest.mark.parametrize(
    "path",
    [
        "/viewer-api/list-dir",
        "/viewer-api/view-data",
        "/viewer-api/create-pages",
        "/viewer-api/create-pdf",
    ],
)
@pytest.mark.parametrize("body", [b"", b"not json", b'{"file": ', b"[1, 2]", b'"a.docx"'])
def test_request_without_a_valid_json_body_returns_400(
    tmp_path: Path, fake_viewer, path: str, body: bytes
):
    with _client(tmp_path, fake_viewer) as client:
        response = client.post(
            path, content=body, headers={"Content-Type": "application/json"}
        )
    assert response.status_code == 400
    assert response.text == "Request body is missing or is not valid JSON."
    assert fake_viewer.calls == []


def test_view_data_with_a_password_that_is_not_a_string_returns_400(
    tmp_path: Path, fake_viewer
):
    # The validation error mentions the "password" field; it isn't a password error.
    with _client(tmp_path, fake_viewer) as client:
        response = client.post(
            "/viewer-api/view-data", json={"file": "a.docx", "password": 123}
        )
    assert response.status_code == 400
    assert response.text == "Request body is missing or is not valid JSON."


@pytest.mark.parametrize(
    ("method", "url", "body"),
    [
        ("POST", "/viewer-api/view-data", {}),
        ("POST", "/viewer-api/view-data", {"file": ""}),
        ("POST", "/viewer-api/create-pages", {"pages": [1]}),
        ("POST", "/viewer-api/create-pdf", {"fileType": "docx"}),
        ("GET", "/viewer-api/get-page?page=1", None),
        ("GET", "/viewer-api/get-page?file=&page=1", None),
        ("GET", "/viewer-api/get-thumb?page=1", None),
        ("GET", "/viewer-api/get-pdf", None),
        ("GET", "/viewer-api/get-resource?page=1&resource=styles.css", None),
    ],
)
def test_request_without_file_returns_400_without_calling_the_viewer(
    tmp_path: Path, fake_viewer, method: str, url: str, body
):
    with _client(tmp_path, fake_viewer) as client:
        response = client.request(method, url, json=body)
    assert response.status_code == 400
    assert response.text == "File is required."
    assert fake_viewer.calls == []


def test_disabled_endpoints_answer_before_reading_the_request(
    tmp_path: Path, fake_viewer
):
    with _client(
        tmp_path,
        fake_viewer,
        enable_file_browser=False,
        enable_download_pdf=False,
        enable_print=False,
        rendering_mode="image",
    ) as client:
        list_dir = client.post("/viewer-api/list-dir", content=b"not json")
        create_pdf = client.post("/viewer-api/create-pdf", content=b"not json")
        get_pdf = client.get("/viewer-api/get-pdf")
        get_resource = client.get("/viewer-api/get-resource?page=1&resource=a.css")
    assert (list_dir.status_code, list_dir.text) == (500, "Browsing files is disabled.")
    assert (create_pdf.status_code, create_pdf.text) == (500, "Creating PDF files is disabled.")
    assert (get_pdf.status_code, get_pdf.text) == (500, "Creating PDF files is disabled.")
    assert (get_resource.status_code, get_resource.text) == (
        500,
        "Loading page resources is disabled in image mode.",
    )


def test_list_dir_with_a_null_path_lists_the_storage_folder(tmp_path: Path, fake_viewer):
    (tmp_path / "a.docx").write_bytes(b"x")
    with _client(tmp_path, fake_viewer) as client:
        response = client.post("/viewer-api/list-dir", json={"path": None})
    assert response.status_code == 200
    assert [item["path"] for item in response.json()] == ["a.docx"]


# --- error texts: no server paths ---------------------------------------------


class _FailingViewer(FakeViewer):
    def __init__(self, error: BaseException):
        super().__init__()
        self.error = error

    async def get_document_info(self, creds: FileCredentials) -> DocumentInfo:
        raise self.error

    async def get_page(self, creds: FileCredentials, page_number: int) -> Page:
        raise self.error


def test_view_data_when_file_is_not_found_returns_the_file_name_only(tmp_path: Path):
    server_path = str(Path("srv", "Files", "password-report.docx").resolve())
    viewer = _FailingViewer(FileNotFoundError(2, "No such file or directory", server_path))
    with _client(tmp_path, viewer) as client:
        response = client.post(
            "/viewer-api/view-data", json={"file": "password-report.docx"}
        )
    # A missing file whose name mentions a password is not a password-protected file
    assert response.status_code == 500
    assert response.text == "File 'password-report.docx' was not found."


def test_get_page_when_access_is_denied_does_not_expose_the_server_path(tmp_path: Path):
    server_path = str(Path("srv", "Files").resolve())
    viewer = _FailingViewer(PermissionError(13, "Permission denied", server_path))
    with _client(tmp_path, viewer) as client:
        response = client.get("/viewer-api/get-page?file=sub&page=1")
    assert response.status_code == 500
    assert response.text == "Access to the file or folder is denied."


def test_other_file_system_errors_get_a_generic_text(tmp_path: Path):
    viewer = _FailingViewer(IsADirectoryError(21, "Is a directory", str(tmp_path)))
    with _client(tmp_path, viewer) as client:
        response = client.get("/viewer-api/get-page?file=sub&page=1")
    assert response.status_code == 500
    assert response.text == "File could not be accessed."


def test_other_errors_keep_the_text_of_the_endpoint(tmp_path: Path):
    viewer = _FailingViewer(RuntimeError(f"The engine failed in {tmp_path}"))
    with _client(tmp_path, viewer) as client:
        response = client.post("/viewer-api/view-data", json={"file": "a.docx"})
    assert response.status_code == 500
    assert response.text == "Failed to read document description."


def test_view_data_with_a_path_outside_the_storage_is_not_a_password_error(tmp_path: Path):
    (tmp_path / "password.txt").write_bytes(b"secret")
    storage = LocalFileStorage(tmp_path / "docs")

    class StorageReadingViewer(FakeViewer):
        async def get_document_info(self, creds: FileCredentials) -> DocumentInfo:
            await storage.read_file(creds.file_path)
            return await super().get_document_info(creds)

    app = create_app(Config(), storage=storage, viewer=StorageReadingViewer())
    with TestClient(app) as client:
        response = client.post("/viewer-api/view-data", json={"file": "../password.txt"})
    assert response.status_code == 500
    assert response.text == "Access to the file or folder is denied."


class _EngineError(Exception):
    """Like a groupdocs.viewer error: ``message`` without the .NET stack trace."""

    def __init__(self, message: str, stack_trace: str):
        super().__init__(f"{message}\n[.NET GroupDocs.Viewer.Exceptions.X]\n{stack_trace}")
        self.message = message


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (RuntimeError("Password is required to open the document."), True),
        (_EngineError("Incorrect password.", "   at Viewer.Open()"), True),
        (_EngineError("The file is corrupted.", "   at PasswordChecker.Check()"), False),
        (FileNotFoundError(2, "No such file or directory", "/srv/password.docx"), False),
        (PermissionError("Access to /srv/passwords/a.docx is denied"), False),
    ],
)
def test_password_errors_are_told_by_the_engine_message(error: BaseException, expected: bool):
    assert _is_password_error(error) is expected


def test_get_resource_when_the_viewer_has_no_resources_returns_a_fixed_text(tmp_path: Path):
    class NoResourcesViewer(FakeViewer):
        async def get_page_resource(
            self, creds: FileCredentials, page_number: int, resource_name: str
        ) -> bytes:
            raise NotImplementedError(
                "Not supported\n[.NET System.NotSupportedException]\n"
                "   at Engine.Render() in C:\\build\\Render.cs:line 10"
            )

    with _client(tmp_path, NoResourcesViewer()) as client:
        response = client.get(
            "/viewer-api/get-resource?file=a.docx&page=1&resource=styles.css"
        )
    assert response.status_code == 500
    assert response.text == (
        "Page resources are only available in HTML-with-external-resources mode."
    )


# --- thumbnails render when the browser requests them ---------------------------


def _thumb_calls(viewer: FakeViewer) -> list[tuple[str, tuple]]:
    return [call for call in viewer.calls if call[0] in ("get_thumb", "get_thumbs")]


def test_view_data_returns_thumb_urls_without_rendering_thumbnails(
    tmp_path: Path, fake_viewer
):
    with _client(tmp_path, fake_viewer, preload_pages=1) as client:
        response = client.post("/viewer-api/view-data", json={"file": "sample.docx"})
    pages = response.json()["pages"]
    assert pages[0]["thumbUrl"] == "/get-thumb?file=sample.docx&page=1"
    assert pages[1]["thumbUrl"] is None
    assert [call for call in fake_viewer.calls if call[0] == "get_pages"] == [
        ("get_pages", ("sample.docx", (1,)))
    ]
    assert _thumb_calls(fake_viewer) == []


def test_create_pages_returns_thumb_urls_without_rendering_thumbnails(
    tmp_path: Path, fake_viewer
):
    with _client(tmp_path, fake_viewer) as client:
        response = client.post(
            "/viewer-api/create-pages", json={"file": "sample.docx", "pages": [2, 3]}
        )
    assert [page["thumbUrl"] for page in response.json()] == [
        "/get-thumb?file=sample.docx&page=2",
        "/get-thumb?file=sample.docx&page=3",
    ]
    assert _thumb_calls(fake_viewer) == []


def test_create_pages_with_thumbnails_hidden_returns_no_thumb_urls(
    tmp_path: Path, fake_viewer
):
    with _client(tmp_path, fake_viewer, enable_thumbnails=False) as client:
        response = client.post(
            "/viewer-api/create-pages", json={"file": "sample.docx", "pages": [2]}
        )
    [page] = response.json()
    assert page["pageUrl"] == "/get-page?file=sample.docx&page=2"
    assert page["thumbUrl"] is None


# --- upload by URL and the upload size limit ----------------------------------


class _RecordingStorage(LocalFileStorage):
    def __init__(self, root: Path):
        super().__init__(root)
        self.written: list[str] = []

    async def write_file(self, file_name: str, data: bytes, *, rewrite: bool = False) -> str:
        self.written.append(file_name)
        return await super().write_file(file_name, data, rewrite=rewrite)


@pytest.fixture
def fake_network(monkeypatch: pytest.MonkeyPatch) -> tuple[FakeDns, CannedBackend]:
    """Upload-by-URL requests resolve through a fake DNS and get canned responses."""
    dns = FakeDns({"files.example.com": [PUBLIC_IP]})
    backend = CannedBackend()
    monkeypatch.setattr(url_download, "resolve_host", dns)
    monkeypatch.setattr(url_download, "_connecting_backend", lambda: backend)
    return dns, backend


def _upload_app(tmp_path: Path, viewer, **config_overrides):
    storage = _RecordingStorage(tmp_path)
    app = create_app(Config(**config_overrides), storage=storage, viewer=viewer)
    return storage, TestClient(app)


def test_upload_file_with_internal_url_does_not_save_file(
    tmp_path: Path, fake_viewer, fake_network
):
    _, backend = fake_network
    storage, client = _upload_app(tmp_path, fake_viewer)
    with client:
        response = client.post(
            "/viewer-api/upload-file",
            data={"url": "http://169.254.169.254/latest/meta-data/"},
        )
    assert response.status_code == 500
    assert "internal network addresses is not allowed" in response.text
    assert storage.written == []
    assert backend.hosts == []


def test_upload_file_by_url_saves_the_downloaded_file(
    tmp_path: Path, fake_viewer, fake_network
):
    _, backend = fake_network
    backend.responses.append(http_response("200 OK", b"hello"))
    _, client = _upload_app(tmp_path, fake_viewer)
    with client:
        response = client.post(
            "/viewer-api/upload-file",
            data={"url": "http://files.example.com/docs/report.docx"},
        )
    assert response.status_code == 200
    assert response.json() == {"file": "report.docx"}
    assert (tmp_path / "report.docx").read_bytes() == b"hello"
    assert backend.hosts == [PUBLIC_IP]


def test_upload_file_by_url_with_another_scheme_returns_500(
    tmp_path: Path, fake_viewer, fake_network
):
    storage, client = _upload_app(tmp_path, fake_viewer)
    with client:
        response = client.post("/viewer-api/upload-file", data={"url": "file:///etc/passwd"})
    assert response.status_code == 500
    assert response.text == "Only absolute HTTP and HTTPS URLs can be uploaded."
    assert storage.written == []


def test_upload_file_by_url_larger_than_the_limit_is_not_saved(
    tmp_path: Path, fake_viewer, fake_network
):
    _, backend = fake_network
    backend.responses.append(http_response("200 OK", b"hello"))
    storage, client = _upload_app(tmp_path, fake_viewer, max_upload_size_bytes=4)
    with client:
        response = client.post(
            "/viewer-api/upload-file",
            data={"url": "http://files.example.com/docs/report.docx"},
        )
    assert response.status_code == 500
    assert response.text == "The file is larger than the maximum upload size."
    assert storage.written == []


def test_upload_file_larger_than_the_limit_is_not_saved(tmp_path: Path, fake_viewer):
    storage, client = _upload_app(tmp_path, fake_viewer, max_upload_size_bytes=4)
    with client:
        response = client.post(
            "/viewer-api/upload-file",
            files={"file": ("big.txt", io.BytesIO(b"hello"), "text/plain")},
        )
    assert response.status_code == 500
    assert response.text == "The file is larger than the maximum upload size."
    assert storage.written == []


def test_upload_file_at_the_limit_is_saved(tmp_path: Path, fake_viewer):
    _, client = _upload_app(tmp_path, fake_viewer, max_upload_size_bytes=4)
    with client:
        response = client.post(
            "/viewer-api/upload-file",
            files={"file": ("ok.txt", io.BytesIO(b"hell"), "text/plain")},
        )
    assert response.status_code == 200
    assert (tmp_path / "ok.txt").read_bytes() == b"hell"


def test_upload_file_without_a_limit_accepts_large_files(tmp_path: Path, fake_viewer):
    data = bytes(64 * 1024)
    _, client = _upload_app(tmp_path, fake_viewer, max_upload_size_bytes=None)
    with client:
        response = client.post(
            "/viewer-api/upload-file",
            files={"file": ("large.bin", io.BytesIO(data), "application/octet-stream")},
        )
    assert response.status_code == 200
    assert (tmp_path / "large.bin").read_bytes() == data
