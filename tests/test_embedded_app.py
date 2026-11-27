"""Checks of the vendored Angular app in ``frontend/``.

Ports ``EmbeddedAppTests`` of the .NET UI. The app is built elsewhere and
copied in by ``scripts/sync_frontend.py``; these tests catch the mistakes that
copying is prone to.
"""
from __future__ import annotations

import re

import pytest

from groupdocs_viewer_ui.api.spa import FRONTEND_DIR

# NOTE: the .NET UI requires an app built with Angular 22.2.6 or later. Tools
# tell the Angular version by the "ng-version" string in the app.
MIN_ANGULAR_VERSION = (22, 2, 6)


def _app_scripts() -> list[str]:
    scripts = [path.read_text(encoding="utf-8") for path in FRONTEND_DIR.glob("*.js")]
    assert scripts, f"no app scripts in {FRONTEND_DIR}"
    return scripts


def test_index_page_contains_placeholders_replaced_by_ui():
    html = (FRONTEND_DIR / "index.html").read_text(encoding="utf-8")

    for placeholder in ("#uiTitle#", "#uiPath#", "#uiConfig#", "#customCSS#", "#customJS#"):
        assert placeholder in html
    assert html.index("#customCSS#") > html.index('href="styles.css"'), (
        "Custom stylesheets must follow the app stylesheet to override its styles."
    )
    assert html.index("#customJS#") < html.index('src="main.js"'), (
        "Custom scripts must come before the app scripts."
    )


def test_embedded_angular_is_not_older_than_min_version():
    versions = {
        match
        for script in _app_scripts()
        for match in re.findall(r'"ng-version","(\d+\.\d+\.\d+)"', script)
    }

    assert len(versions) == 1, versions
    [version] = versions
    assert tuple(int(part) for part in version.split(".")) >= MIN_ANGULAR_VERSION, (
        f"The app is built with Angular {version}, expected "
        f"{'.'.join(map(str, MIN_ANGULAR_VERSION))} or later."
    )


# NOTE: the logo settings replace these files, so they have no effect when the
# app doesn't load them
@pytest.mark.parametrize("logo_file", ["assets/ui/logo-image.svg", "assets/ui/logo-text.svg"])
def test_embedded_app_loads_logo_file_that_ui_can_replace(logo_file: str):
    assert any(logo_file in script for script in _app_scripts())
