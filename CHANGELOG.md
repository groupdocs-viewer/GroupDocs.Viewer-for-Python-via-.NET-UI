# Changelog

All notable changes to `groupdocs-viewer-net-ui` are documented here. The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project follows the GroupDocs `YY.MM.0` versioning scheme.

## [Unreleased]

## [26.11.0] — 2026-11-27

Tracks the `groupdocs-viewer-net` 26.11.0 renderer (GroupDocs.Viewer 26.10 engine, on .NET 10) and brings over what the [GroupDocs.Viewer for .NET UI](https://github.com/groupdocs-viewer/GroupDocs.Viewer-for-.NET-UI) added up to its 26.10.0 release.

### Added

- **Rotate and theme settings**, as in the .NET UI 26.10.
  - `Config.enable_rotate` and `Config.enable_theme_switcher`, both `True`, show the toolbar's rotate buttons and its light/dark button.
  - `Config.default_theme` is the theme the UI opens with: `"light"` (the default), `"dark"`, or `"auto"` to follow the operating system (the new `Theme` type).
  - A theme the user picks is kept in the browser.
  - `create_app()` raises `TypeError` or `ValueError` for a value the app could not start with.
- **`Config.max_upload_size_bytes`**, the largest file accepted by upload, directly or by URL. The default is 30,000,000 bytes, the request limit of the .NET UI's server, and `None` turns the cap off.
- **View-option hooks on `SelfHostViewer`:** `configure_html_view_options`, `configure_png_view_options` and `configure_pdf_view_options` are called on the engine's options before every render, for example to set `pdf_optimization_options` on the PDF. With a hook set, the page count and the thumbnails follow the configured settings, as in the .NET UI.

### Changed

- **Renderer floor:** `groupdocs-viewer-net>=26.11.0` (was `>=26.9.0`). pip also installs the small `groupdocs-shared-net` package it requires.
- **The vendored app is the .NET UI 26.10.0 build, on Angular 22.2.6.** It was the 26.3.0 build on Angular 19.1.7, which dependency scanners flag with six advisories fixed in Angular 22.1.0.
  - Its translations load from `assets/i18n/`.
  - `custom_css` now lands at the start of `<body>`, after the app's stylesheet. Dark-theme colors go under `:root[data-theme="dark"]`, as `examples/04_custom_branding/` shows.
- **Thumbnails render when the browser requests them,** as in the .NET UI 26.10. view-data and create-pages return each page's `thumbUrl` without rendering the thumbnails first, and get-thumb renders each one on request. The browser requests one for every page it shows, even with the thumbnail pane closed.
- **With a cache, renders of one document run one at a time.** A request that waited checks the cache again, so requests that arrive together render each page once.
- **Malformed requests get 400, before any render.**
  - list-dir, view-data, create-pages and create-pdf without a JSON body that fits answer "Request body is missing or is not valid JSON." This used to be 500, and a non-string password got 403.
  - Any endpoint without `file` answers "File is required."
- **Error texts name no server path.**
  - A file-system error answers "File '<name>' was not found.", "Access to the file or folder is denied." or "File could not be accessed."
  - A missing file, or a refused path, whose name mentions "password" no longer gets 403 "Password Required".
  - get-resource no longer returns the engine's own message.
- **Docs:**
  - Linux needs ICU (`libicu-dev`), which the README, AGENTS.md and `docs/local-development.md` now list.
  - An `auth_check` should refuse with 401: the app answers a 403 from the API by asking for the document's password. The bearer-token example in AGENTS.md now uses 401.

### Fixed

- **Upload by URL connects only to public internet addresses.** It used to fetch any URL.
  - The check runs at every connection and every redirect. It follows up to 5 redirects, which used to fail.
  - Proxy environment variables are ignored, and the download has a 100-second deadline.
  - A URL that isn't absolute http or https is refused.
- **Paths stay inside their storage:**
  - Local storage refuses a path that leaves its folder through a link, a drive-qualified path on Windows, a NUL character, and `..` as an upload name. Its message names no path.
  - S3 and Azure storage refuse `..` segments, which could leave `prefix`; Azure resolves them across containers.
  - The local cache keeps every entry inside its folder.
  - get-resource answers 404 for a resource name that contains a path.
  - An uploaded file's name loses any folder part.

### Upgrading from 26.9.0

- **New in the toolbar:** the rotate and theme buttons. Set `enable_rotate=False` or `enable_theme_switcher=False` to hide them.
- **Upload cap:** uploads above 30,000,000 bytes now get 500 "The file is larger than the maximum upload size."
- **Request bodies:** clients that send no JSON body, or no `file`, get 400 where they got 500.
- **New `SelfHostViewer` arguments** are keyword arguments with `None` defaults, so existing calls are unchanged.

## [26.9.0] — 2026-09-24

Tracks the `groupdocs-viewer-net` 26.9.0 renderer (GroupDocs.Viewer 26.8 engine).

### Changed

- Bumped the renderer floor to `groupdocs-viewer-net>=26.9.0` (was `>=26.5.0`). On Linux/macOS the renderer runs the cross-platform build of the engine, which renders every format except Photoshop (PSD, PSB), Adobe Illustrator (AI) and OneNote — those remain Windows-only. Microsoft Project (MPP, MPT, MPX) now renders on all platforms.
- The Docker image installs the Microsoft core fonts (`ttf-mscorefonts-installer`, from Debian `contrib`). MS Project files now render on Linux, and without these fonts they fail with `Cannot find fallback font 'Generic Sans Serif'`.
- Thumbnails are rendered at the configured `thumb_width` again (`PngViewOptions.width`) instead of at full page size. The workaround dated from the 26.4 renderer, whose Linux build resized through System.Drawing.Common; the resize has worked on every platform since 26.5, with or without `libgdiplus`.

### Removed

- `libgdiplus` — with the `libgdiplus.so` alias, `libc6-dev`, and the `DOTNET_SYSTEM_DRAWING_ENABLE_UNIX_SUPPORT` switch — from the Docker image, CI and the docs. The renderer does not need it.

## [26.5.0] — 2026-05-20

First `YY.MM.0` release published directly to public PyPI, tracking the `groupdocs-viewer-net` 26.5.0 renderer.

### Changed

- Bumped the underlying renderer floor to `groupdocs-viewer-net>=26.5.0` (was `>=26.4.0`). On Linux/macOS that wheel builds on `GroupDocs.Viewer.CrossPlatform`, which renders every format except the **Project Management** (MPP, MPT, MPX) and **PSD** families — those remain Windows-only. Visio renders on all platforms.

## [26.4.0.post1] — 2026-04-25

Post-release iteration of `26.4.0` shipped to TestPyPI for validation.

### Changed

- Bumped `Development Status` classifier from `4 - Beta` to `5 - Production/Stable` to reflect the 107-test suite + Docker e2e green pipeline.
- Pinned `groupdocs-viewer-net>=26.4.0` to match the most recent released wheel of the underlying renderer (was `>=25.12`).

### Notes

- Post-releases (`26.4.0.post1`, `.post2`, ...) are how we iterate on TestPyPI without burning the next monthly version slot. PyPI ordering is `26.4.0 < 26.4.0.post1 < 26.4.0.post2 < 26.4.1 < 26.5.0`, so users always get the freshest release within each YY.MM.0 window. The base `YY.MM.0` version follows `groupdocs-viewer-net`'s monthly release cadence.

## [26.4.0] — 2026-04-25

Initial public release. Feature-complete port of the [GroupDocs.Viewer for .NET UI](https://github.com/groupdocs-viewer/GroupDocs.Viewer-for-.NET-UI) to Python.

### Added

- **`create_app()` ASGI factory** — returns a Starlette app exposing the viewer UI + API. Mountable inside FastAPI/Starlette, bridgeable to Flask/Django via `a2wsgi`.
- **Vendored Angular SPA** at `src/groupdocs_viewer_ui/frontend/` — same compiled bundle as the .NET project (commit `b9a222f`, .NET tag `26.3.0-5-gb9a222f`).
- **9 viewer API endpoints** — `list-dir`, `upload-file`, `view-data`, `create-pages`, `create-pdf`, `get-page`, `get-thumb`, `get-pdf`, `get-resource`. Wire format matches the .NET `ViewerController` byte-for-byte (camelCase JSON via pydantic).
- **Pluggable storage backends** via the `FileStorage` Protocol:
  - `LocalFileStorage` (built-in)
  - `S3FileStorage` (`[s3]` extra; lazy `aioboto3`)
  - `AzureBlobFileStorage` (`[azure]` extra; lazy `azure-storage-blob`)
- **Pluggable cache backends** via the `FileCache` Protocol:
  - `InMemoryCache`, `LocalFileCache` (built-in)
  - `RedisCache` (`[redis]` extra; lazy `redis.asyncio`)
- **`CachingViewer` decorator** — auto-applied by `create_app()` when both `viewer` and `cache` are supplied. Batched `get_pages` / `get_thumbs` only re-render misses.
- **`SelfHostViewer`** — wraps `groupdocs-viewer-net`. Renders to a tempdir per call, reads bytes back, offloads sync work via `asyncio.to_thread`. Reads source bytes via the `FileStorage` Protocol so cloud storage works transparently.
- **HTML-with-external-resources rendering** — opt in via `html_external_resources=True` + `resource_url_template_factory`. Resources are rendered alongside pages and cached.
- **Custom branding** — `Config.custom_css`, `Config.custom_js`, `Config.custom_logo_image_path`, `Config.custom_logo_text_path`, plus `hide_logo_image` / `hide_logo_text` for hiding without replacing.
- **Auth hook** — `create_app(auth_check=...)` accepts an async callable applied as middleware to `/viewer-api/*` only. `/health` and the SPA itself are deliberately not guarded.
- **CLI** — `groupdocs-viewer-ui serve` boots a development server with sensible defaults. `--html-external-resources` and `--rendering-mode` flags.
- **Docker** — `Dockerfile` (Python 3.12 slim + `libgdiplus`/`libfontconfig1`/font packages) and `docker-compose.yml` for one-command deployment.
- **107 tests** — including 5 E2E tests in `tests/test_e2e.py` that exercise real `groupdocs-viewer-net` rendering through the full HTTP stack (`view-data`, HTML/PNG page rendering, PDF generation, thumb generation). Auto-skip when the lib isn't installed.
- **7 examples** in `examples/` — CLI quickstart, FastAPI mount, Flask integration, custom branding, custom storage (SQLite), custom cache (TTL wrapper), and authentication (session cookie + bearer token hybrid).

### Notes

- Python 3.9-3.14 supported.
- Optional cloud-SDK extras (`aioboto3`, `azure-storage-blob`, `redis`) are imported lazily — installing the package without extras keeps the dependency surface minimal.
- The vendored SPA's HTTP contracts mirror the .NET project, so updates flow downstream — pull a new SPA build with `python scripts/sync_frontend.py`.

[Unreleased]: https://github.com/groupdocs-viewer/GroupDocs.Viewer-for-Python-via-.NET-UI/compare/v26.11.0...HEAD
[26.11.0]: https://github.com/groupdocs-viewer/GroupDocs.Viewer-for-Python-via-.NET-UI/compare/v26.9.0...v26.11.0
[26.9.0]: https://github.com/groupdocs-viewer/GroupDocs.Viewer-for-Python-via-.NET-UI/compare/v26.5.0...v26.9.0
[26.5.0]: https://github.com/groupdocs-viewer/GroupDocs.Viewer-for-Python-via-.NET-UI/compare/v26.4.0.post1...v26.5.0
[26.4.0.post1]: https://github.com/groupdocs-viewer/GroupDocs.Viewer-for-Python-via-.NET-UI/releases/tag/v26.4.0.post1
[26.4.0]: https://github.com/groupdocs-viewer/GroupDocs.Viewer-for-Python-via-.NET-UI/releases/tag/v26.4.0
