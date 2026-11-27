"""Viewer HTTP API — 9 endpoints matching the .NET ``ViewerController`` contract."""
from __future__ import annotations

import logging
import mimetypes
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel
from starlette.datastructures import UploadFile
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

from groupdocs_viewer_ui import __version__
from groupdocs_viewer_ui.api.contracts import (
    CreatePagesRequest,
    CreatePdfRequest,
    CreatePdfResponse,
    FileSystemItem,
    ListDirRequest,
    PageData,
    UploadFileResponse,
    ViewDataRequest,
    ViewDataResponse,
)
from groupdocs_viewer_ui.api.url_builder import ApiUrlBuilder
from groupdocs_viewer_ui.api.url_download import (
    FILE_TOO_LARGE_MESSAGE,
    UploadRejectedError,
    download_file,
)
from groupdocs_viewer_ui.cache.protocol import FileCache
from groupdocs_viewer_ui.config import Config
from groupdocs_viewer_ui.storage.protocol import FileStorage
from groupdocs_viewer_ui.viewer.entities import FileCredentials
from groupdocs_viewer_ui.viewer.protocol import Viewer

logger = logging.getLogger(__name__)


INVALID_BODY_MESSAGE = "Request body is missing or is not valid JSON."
FILE_REQUIRED_MESSAGE = "File is required."
# NOTE: the text is fixed: an error from the engine carries its .NET stack trace
RESOURCES_NOT_AVAILABLE_MESSAGE = (
    "Page resources are only available in HTML-with-external-resources mode."
)

_EXTENSION_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}

_ModelT = TypeVar("_ModelT", bound=BaseModel)


def _content_type_for_extension(ext: str) -> str:
    return _EXTENSION_CONTENT_TYPES.get(ext.lower(), "application/octet-stream")


def _content_type_from_filename(name: str) -> str:
    guessed, _ = mimetypes.guess_type(name)
    return guessed or "application/octet-stream"


def _is_password_error(exc: BaseException) -> bool:
    # NOTE: file system errors are skipped, their messages contain file paths, e.g. "password.docx"
    if isinstance(exc, OSError):
        return False
    # Errors from groupdocs.viewer keep the .NET message in ``message`` and add
    # the .NET stack trace to ``str()``, where a frame name could mention a password.
    message = getattr(exc, "message", None)
    text = message if isinstance(message, str) else str(exc)
    return "password" in text.lower()


def _password_response(provided: str | None) -> JSONResponse:
    msg = "Incorrect Password" if provided else "Password Required"
    return JSONResponse({"error": msg}, status_code=403)


def _error_message(exc: BaseException, default: str) -> str:
    """The text returned for a failed request.

    File system errors get generic texts, as their own messages contain
    absolute paths on the server; any other error gets the endpoint's fixed
    ``default`` text.
    """
    if isinstance(exc, FileNotFoundError):
        name = Path(exc.filename).name if isinstance(exc.filename, str) else ""
        return f"File '{name}' was not found." if name else "File was not found."
    if isinstance(exc, PermissionError):
        return "Access to the file or folder is denied."
    if isinstance(exc, OSError):
        return "File could not be accessed."
    return default


def _server_error(exc: BaseException, default: str) -> PlainTextResponse:
    return PlainTextResponse(_error_message(exc, default), status_code=500)


def _bad_request(message: str) -> PlainTextResponse:
    return PlainTextResponse(message, status_code=400)


async def _read_json(request: Request, model: type[_ModelT]) -> _ModelT | None:
    """The JSON body as ``model``, or None when it's missing, not JSON or doesn't fit."""
    try:
        return model.model_validate(await request.json())
    # NOTE: json.JSONDecodeError and pydantic.ValidationError are both ValueErrors
    except ValueError:
        return None


async def _read_upload(upload: UploadFile, max_size: int | None) -> bytes:
    if max_size is not None and upload.size is not None and upload.size > max_size:
        raise UploadRejectedError(FILE_TOO_LARGE_MESSAGE)
    data = await upload.read()
    if max_size is not None and len(data) > max_size:
        raise UploadRejectedError(FILE_TOO_LARGE_MESSAGE)
    return data


async def health(_request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok", "version": __version__})


def build_api_routes(
    config: Config,
    storage: FileStorage,
    cache: FileCache | None,
    viewer: Viewer,
    url_builder: ApiUrlBuilder,
) -> list[Route]:
    """Construct all 9 viewer API routes wired to the supplied collaborators.

    As in the .NET UI, a "disabled" check answers first (500), then a request
    without a valid JSON body (400 "Request body is missing or is not valid
    JSON.") or without ``file`` (400 "File is required.") is refused before
    the viewer or the storage is called.

    view-data and create-pages return the thumbnail URLs of the pages they
    create without rendering the thumbnails: the browser requests each URL and
    get-thumb renders the thumbnail then, so a page doesn't wait for it.
    """

    async def list_dir(request: Request) -> Response:
        if not config.enable_file_browser:
            return PlainTextResponse("Browsing files is disabled.", status_code=500)
        req = await _read_json(request, ListDirRequest)
        if req is None:
            return _bad_request(INVALID_BODY_MESSAGE)
        try:
            entries = await storage.list_dirs_and_files(req.path or "")
            items = [
                FileSystemItem(
                    path=e.file_path,
                    name=Path(e.file_path).name or e.file_path,
                    is_dir=e.is_directory,
                    size=e.size,
                ).model_dump(by_alias=True)
                for e in entries
            ]
            return JSONResponse(items)
        except Exception as exc:
            logger.exception("Failed to list directory")
            return _server_error(exc, "Failed to load file tree.")

    async def upload_file(request: Request) -> Response:
        if not config.enable_file_upload:
            return PlainTextResponse("Uploading files is disabled.", status_code=500)
        max_size = config.max_upload_size_bytes
        try:
            form = await request.form()
            rewrite_raw = form.get("rewrite", "")
            rewrite = str(rewrite_raw).strip().lower() == "true"

            url = str(form.get("url") or "").strip()
            if url:
                file_name, data = await download_file(url, max_size)
            else:
                upload = next(
                    (v for v in form.values() if isinstance(v, UploadFile)),
                    None,
                )
                if upload is None:
                    return PlainTextResponse("No file uploaded.", status_code=400)
                # NOTE: the file name comes from the client and may contain a path
                file_name = (
                    (upload.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
                    or "uploaded"
                )
                data = await _read_upload(upload, max_size)
        except UploadRejectedError as exc:
            logger.warning("Upload refused: %s", exc)
            return PlainTextResponse(str(exc), status_code=500)
        except Exception:
            # NOTE: network and HTTP errors of a download get the fixed text too
            logger.exception("Failed to upload document")
            return PlainTextResponse("Failed to upload document.", status_code=500)

        try:
            saved_path = await storage.write_file(file_name, data, rewrite=rewrite)
        except Exception as exc:
            logger.exception("Failed to upload document")
            return _server_error(exc, "Failed to upload document.")
        return JSONResponse(UploadFileResponse(file=saved_path).model_dump(by_alias=True))

    async def view_data(request: Request) -> Response:
        req = await _read_json(request, ViewDataRequest)
        if req is None:
            return _bad_request(INVALID_BODY_MESSAGE)
        if not req.file:
            return _bad_request(FILE_REQUIRED_MESSAGE)
        try:
            creds = FileCredentials(
                file_path=req.file, file_type=req.file_type, password=req.password
            )
            info = await viewer.get_document_info(creds)

            preload = _pages_to_preload(len(info.pages), config.preload_pages)
            await viewer.get_pages(creds, preload)
            wants_thumbs = _wants_thumbs(config)

            preload_set = set(preload)
            pages = [
                PageData(
                    number=p.number,
                    width=p.width,
                    height=p.height,
                    page_url=(
                        url_builder.build_page_url(req.file, p.number)
                        if p.number in preload_set
                        else None
                    ),
                    thumb_url=(
                        url_builder.build_thumb_url(req.file, p.number)
                        if p.number in preload_set and wants_thumbs
                        else None
                    ),
                )
                for p in info.pages
            ]

            response = ViewDataResponse(
                file=req.file,
                file_type=info.file_type,
                file_name=Path(req.file).name or req.file,
                can_print=info.print_allowed,
                search_term=None,
                pages=pages,
            )
            return JSONResponse(response.model_dump(by_alias=True))
        except Exception as exc:
            if _is_password_error(exc):
                return _password_response(req.password)
            logger.exception("Failed to read document description")
            return _server_error(exc, "Failed to read document description.")

    async def create_pages(request: Request) -> Response:
        req = await _read_json(request, CreatePagesRequest)
        if req is None:
            return _bad_request(INVALID_BODY_MESSAGE)
        if not req.file:
            return _bad_request(FILE_REQUIRED_MESSAGE)
        try:
            creds = FileCredentials(
                file_path=req.file, file_type=req.file_type, password=req.password
            )
            info = await viewer.get_document_info(creds)

            await viewer.get_pages(creds, req.pages)
            wants_thumbs = _wants_thumbs(config)

            wanted = set(req.pages)
            page_data = [
                PageData(
                    number=p.number,
                    width=p.width,
                    height=p.height,
                    page_url=url_builder.build_page_url(req.file, p.number),
                    thumb_url=(
                        url_builder.build_thumb_url(req.file, p.number)
                        if wants_thumbs
                        else None
                    ),
                ).model_dump(by_alias=True)
                for p in info.pages
                if p.number in wanted
            ]
            return JSONResponse(page_data)
        except Exception as exc:
            if _is_password_error(exc):
                return _password_response(req.password)
            logger.exception("Failed to retrieve document pages")
            return _server_error(exc, "Failed to retrieve document pages.")

    async def create_pdf(request: Request) -> Response:
        if not (config.enable_download_pdf or config.enable_print):
            return PlainTextResponse(
                "Creating PDF files is disabled.", status_code=500
            )
        req = await _read_json(request, CreatePdfRequest)
        if req is None:
            return _bad_request(INVALID_BODY_MESSAGE)
        if not req.file:
            return _bad_request(FILE_REQUIRED_MESSAGE)
        try:
            creds = FileCredentials(
                file_path=req.file, file_type=req.file_type, password=req.password
            )
            await viewer.get_pdf(creds)
            return JSONResponse(
                CreatePdfResponse(
                    pdf_url=url_builder.build_pdf_url(req.file)
                ).model_dump(by_alias=True)
            )
        except Exception as exc:
            if _is_password_error(exc):
                return _password_response(req.password)
            logger.exception("Failed to create PDF file")
            return _server_error(exc, "Failed to create PDF file.")

    async def get_page(request: Request) -> Response:
        file_path = request.query_params.get("file", "")
        if not file_path:
            return _bad_request(FILE_REQUIRED_MESSAGE)
        try:
            page_number = int(request.query_params.get("page", "0"))
            page = await viewer.get_page(FileCredentials(file_path=file_path), page_number)
            return Response(
                page.data,
                media_type=_content_type_for_extension(viewer.page_extension),
                headers=_cache_headers(config),
            )
        except Exception as exc:
            logger.exception("Failed to retrieve document page")
            return _server_error(exc, "Failed to retrieve document page.")

    async def get_thumb(request: Request) -> Response:
        file_path = request.query_params.get("file", "")
        if not file_path:
            return _bad_request(FILE_REQUIRED_MESSAGE)
        try:
            page_number = int(request.query_params.get("page", "0"))
            thumb = await viewer.get_thumb(
                FileCredentials(file_path=file_path), page_number
            )
            return Response(
                thumb.data,
                media_type=_content_type_for_extension(viewer.thumb_extension),
                headers=_cache_headers(config),
            )
        except Exception as exc:
            logger.exception("Failed to retrieve document thumb")
            return _server_error(exc, "Failed to retrieve document thumb.")

    async def get_pdf(request: Request) -> Response:
        if not (config.enable_download_pdf or config.enable_print):
            return PlainTextResponse(
                "Creating PDF files is disabled.", status_code=500
            )
        file_path = request.query_params.get("file", "")
        if not file_path:
            return _bad_request(FILE_REQUIRED_MESSAGE)
        try:
            pdf_bytes = await viewer.get_pdf(FileCredentials(file_path=file_path))
            download_name = Path(file_path).stem + ".pdf"
            headers = {
                "Content-Disposition": f'attachment; filename="{download_name}"',
                **_cache_headers(config),
            }
            return Response(pdf_bytes, media_type="application/pdf", headers=headers)
        except Exception as exc:
            logger.exception("Failed to retrieve PDF file")
            return _server_error(exc, "Failed to retrieve PDF file.")

    async def get_resource(request: Request) -> Response:
        if config.rendering_mode != "html":
            return PlainTextResponse(
                "Loading page resources is disabled in image mode.", status_code=500
            )
        file_path = request.query_params.get("file", "")
        if not file_path:
            return _bad_request(FILE_REQUIRED_MESSAGE)
        resource = request.query_params.get("resource", "")
        # NOTE: resource names are plain file names, a path here is never a page resource
        if not resource or "/" in resource or "\\" in resource:
            return PlainTextResponse("Resource was not found", status_code=404)
        try:
            page_number = int(request.query_params.get("page", "0"))
            data = await viewer.get_page_resource(
                FileCredentials(file_path=file_path), page_number, resource
            )
            if not data:
                return PlainTextResponse(
                    f"Resource {resource} was not found", status_code=404
                )
            return Response(
                data,
                media_type=_content_type_from_filename(resource),
                headers=_cache_headers(config),
            )
        except NotImplementedError:
            logger.exception("Failed to load document page resource")
            return PlainTextResponse(RESOURCES_NOT_AVAILABLE_MESSAGE, status_code=500)
        except Exception as exc:
            logger.exception("Failed to load document page resource")
            return _server_error(exc, "Failed to load document page resource.")

    return [
        Route("/list-dir", list_dir, methods=["POST"]),
        Route("/upload-file", upload_file, methods=["POST"]),
        Route("/view-data", view_data, methods=["POST"]),
        Route("/create-pages", create_pages, methods=["POST"]),
        Route("/create-pdf", create_pdf, methods=["POST"]),
        Route("/get-page", get_page, methods=["GET"]),
        Route("/get-thumb", get_thumb, methods=["GET"]),
        Route("/get-pdf", get_pdf, methods=["GET"]),
        Route("/get-resource", get_resource, methods=["GET"]),
    ]


def _wants_thumbs(config: Config) -> bool:
    return config.enable_thumbnails and config.rendering_mode == "html"


def _pages_to_preload(total_pages: int, preload_pages: int) -> list[int]:
    if preload_pages == 0:
        return list(range(1, total_pages + 1))
    return list(range(1, min(total_pages, preload_pages) + 1))


def _cache_headers(config: Config) -> dict[str, str]:
    seconds = config.response_cache_duration_seconds
    if seconds <= 0:
        return {"Cache-Control": "no-cache, no-store"}
    return {"Cache-Control": f"public, max-age={seconds}"}
