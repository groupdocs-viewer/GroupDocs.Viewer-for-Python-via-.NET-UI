"""Tests for ``create_app(auth_check=...)`` — applied to /viewer-api/* only."""
from pathlib import Path

import pytest
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.testclient import TestClient

from groupdocs_viewer_ui import Config, create_app
from groupdocs_viewer_ui.api.routes import build_api_routes
from groupdocs_viewer_ui.api.url_builder import ApiUrlBuilder
from groupdocs_viewer_ui.storage.local import LocalFileStorage


async def _allow_only_with_token(request: Request) -> None:
    if request.query_params.get("token") != "let-me-in":
        raise HTTPException(status_code=401, detail="Unauthorized")


def _make_app(tmp_path: Path, fake_viewer, *, auth_check=None):
    return create_app(
        Config(),
        storage=LocalFileStorage(tmp_path),
        viewer=fake_viewer,
        auth_check=auth_check,
    )


def test_auth_check_blocks_unauthorized_api_request(tmp_path, fake_viewer):
    app = _make_app(tmp_path, fake_viewer, auth_check=_allow_only_with_token)
    with TestClient(app) as client:
        response = client.post("/viewer-api/list-dir", json={"path": ""})
        assert response.status_code == 401


def test_auth_check_allows_authorized_api_request(tmp_path, fake_viewer):
    app = _make_app(tmp_path, fake_viewer, auth_check=_allow_only_with_token)
    with TestClient(app) as client:
        response = client.post(
            "/viewer-api/list-dir?token=let-me-in", json={"path": ""}
        )
        assert response.status_code == 200


def test_auth_check_does_not_guard_health(tmp_path, fake_viewer):
    app = _make_app(tmp_path, fake_viewer, auth_check=_allow_only_with_token)
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200


def test_auth_check_does_not_guard_spa_index(tmp_path, fake_viewer):
    app = _make_app(tmp_path, fake_viewer, auth_check=_allow_only_with_token)
    with TestClient(app) as client:
        response = client.get("/viewer/")
        assert response.status_code == 200


def test_auth_check_does_not_guard_spa_static_assets(tmp_path, fake_viewer):
    app = _make_app(tmp_path, fake_viewer, auth_check=_allow_only_with_token)
    with TestClient(app) as client:
        response = client.get("/viewer/main.js")
        assert response.status_code == 200


def test_no_auth_check_means_open_api(tmp_path, fake_viewer):
    app = _make_app(tmp_path, fake_viewer)  # default auth_check=None
    with TestClient(app) as client:
        response = client.post("/viewer-api/list-dir", json={"path": ""})
        assert response.status_code == 200


@pytest.mark.asyncio
async def test_auth_check_can_inspect_headers(tmp_path, fake_viewer):
    seen_headers: list[str] = []

    async def capture_auth(request: Request) -> None:
        seen_headers.append(request.headers.get("x-trace-id", ""))

    app = _make_app(tmp_path, fake_viewer, auth_check=capture_auth)
    with TestClient(app) as client:
        client.post(
            "/viewer-api/list-dir",
            json={"path": ""},
            headers={"x-trace-id": "abc123"},
        )
    assert seen_headers == ["abc123"]


# --- every API route is behind the check ------------------------------------


class _RecordingStorage(LocalFileStorage):
    def __init__(self, root: Path):
        super().__init__(root)
        self.calls: list[str] = []

    async def list_dirs_and_files(self, dir_path):
        self.calls.append("list_dirs_and_files")
        return await super().list_dirs_and_files(dir_path)

    async def read_file(self, file_path):
        self.calls.append("read_file")
        return await super().read_file(file_path)

    async def write_file(self, file_name, data, *, rewrite=False):
        self.calls.append("write_file")
        return await super().write_file(file_name, data, rewrite=rewrite)


# Every route of the viewer API, with a request it answers with 200 when allowed.
_API_REQUESTS = [
    ("POST", "/list-dir", {"json": {"path": ""}}),
    ("POST", "/upload-file", {"files": {"file": ("a.txt", b"hi", "text/plain")}}),
    ("POST", "/view-data", {"json": {"file": "a.docx"}}),
    ("POST", "/create-pages", {"json": {"file": "a.docx", "pages": [1]}}),
    ("POST", "/create-pdf", {"json": {"file": "a.docx"}}),
    ("GET", "/get-page?file=a.docx&page=1", {}),
    ("GET", "/get-thumb?file=a.docx&page=1", {}),
    ("GET", "/get-pdf?file=a.docx", {}),
    ("GET", "/get-resource?file=a.docx&page=1&resource=styles.css", {}),
]


def test_the_requests_cover_every_api_route(tmp_path, fake_viewer):
    routes = build_api_routes(
        Config(), LocalFileStorage(tmp_path), None, fake_viewer, ApiUrlBuilder()
    )
    served = {
        (method, route.path)
        for route in routes
        for method in (route.methods or set()) - {"HEAD"}
    }
    assert served == {(method, path.split("?")[0]) for method, path, _ in _API_REQUESTS}


@pytest.mark.parametrize(("method", "path", "kwargs"), _API_REQUESTS)
def test_auth_check_guards_every_api_route(tmp_path, fake_viewer, method, path, kwargs):
    storage = _RecordingStorage(tmp_path)
    app = create_app(
        Config(), storage=storage, viewer=fake_viewer, auth_check=_allow_only_with_token
    )
    with TestClient(app) as client:
        response = client.request(method, "/viewer-api" + path, **kwargs)
    assert response.status_code == 401
    assert response.json() == {"error": "Unauthorized"}
    assert storage.calls == []
    assert fake_viewer.calls == []


@pytest.mark.parametrize(("method", "path", "kwargs"), _API_REQUESTS)
def test_auth_check_lets_every_api_route_through_when_it_allows(
    tmp_path, fake_viewer, method, path, kwargs
):
    app = _make_app(tmp_path, fake_viewer, auth_check=_allow_only_with_token)
    token = ("&" if "?" in path else "?") + "token=let-me-in"
    with TestClient(app) as client:
        response = client.request(method, "/viewer-api" + path + token, **kwargs)
    assert response.status_code == 200


def test_auth_check_guards_unknown_api_paths(tmp_path, fake_viewer):
    app = _make_app(tmp_path, fake_viewer, auth_check=_allow_only_with_token)
    with TestClient(app) as client:
        response = client.get("/viewer-api/no-such-route")
    assert response.status_code == 401


def test_external_resource_urls_point_under_the_guarded_api():
    template = ApiUrlBuilder(api_path="viewer-api").build_resource_url_template("a.docx")
    assert template.startswith("/viewer-api/get-resource?")
