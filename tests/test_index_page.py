"""The index page passes the settings to the UI as ``window.groupdocs.viewer``.

Ports ``IndexPageTests`` of the .NET UI. The UI fails to start when
``enableRotate`` or ``enableThemeSwitcher`` is not a boolean, or
``defaultTheme`` is not "auto", "light" or "dark", so ``create_app`` refuses
such settings.
"""
from __future__ import annotations

import json
import re
from typing import Any

import pytest
from starlette.testclient import TestClient

from groupdocs_viewer_ui import Config, create_app


def _index_page(config: Config) -> str:
    with TestClient(create_app(config)) as client:
        response = client.get("/viewer/")
    assert response.status_code == 200
    return response.text


def _window_config(html: str) -> dict[str, Any]:
    marker = "window.groupdocs.viewer = "
    start = html.index(marker) + len(marker)
    end = html.index("</script>", start)
    payload: dict[str, Any] = json.loads(html[start:end].strip().rstrip(";"))
    return payload


def test_index_page_with_default_config_enables_rotate_and_theme_switcher_and_uses_light_theme():
    ui_config = _window_config(_index_page(Config()))

    assert ui_config["enableRotate"] is True
    assert ui_config["enableThemeSwitcher"] is True
    assert ui_config["defaultTheme"] == "light"


def test_index_page_with_rotate_and_theme_settings_passes_settings_to_ui():
    ui_config = _window_config(
        _index_page(
            Config(enable_rotate=False, enable_theme_switcher=False, default_theme="dark")
        )
    )

    assert ui_config["enableRotate"] is False
    assert ui_config["enableThemeSwitcher"] is False
    assert ui_config["defaultTheme"] == "dark"


def test_index_page_with_auto_theme_passes_auto_theme():
    ui_config = _window_config(_index_page(Config(default_theme="auto")))

    assert ui_config["defaultTheme"] == "auto"


def test_index_page_with_none_default_theme_uses_light_theme():
    ui_config = _window_config(_index_page(Config(default_theme=None)))

    assert ui_config["defaultTheme"] == "light"


def test_index_page_with_custom_stylesheet_and_script_links_them_around_app_resources():
    html = _index_page(
        Config(
            custom_css="<link rel='stylesheet' href='css/branding.css'/>",
            custom_js="<script src='js/behavior.js'></script>",
        )
    )

    app_stylesheet = html.find('href="styles.css"')
    custom_stylesheet = html.find("href='css/branding.css'")
    custom_script = html.find("src='js/behavior.js'")
    app_script = html.find('src="main.js"')

    assert app_stylesheet >= 0
    assert custom_stylesheet > app_stylesheet, (
        "Custom stylesheets must follow the app stylesheet to override its styles."
    )
    assert custom_script >= 0
    assert app_script > custom_script, "Custom scripts must come before the app scripts."
    assert not re.search("#(uiTitle|uiPath|uiConfig|customCSS|customJS)#", html)


def test_index_page_sends_every_setting_the_app_reads():
    ui_config = _window_config(_index_page(Config()))

    assert set(ui_config) == {
        "apiEndpoint",
        "renderingMode",
        "staticContentMode",
        "initialFile",
        "preloadPages",
        "initialZoom",
        "enableHeader",
        "enableToolbar",
        "enablePageSelector",
        "enableDownloadPdf",
        "enableFileUpload",
        "enableFileBrowser",
        "enableContextMenu",
        "enableRotate",
        "enableThemeSwitcher",
        "defaultTheme",
        "enableZoom",
        "enableSearch",
        "enableFileName",
        "enableThumbnails",
        "enablePrint",
        "enablePresentation",
        "enableHyperlinks",
        "enableScrollAnimation",
        "enableLanguageSelector",
        "enableHelp",
        "defaultLanguage",
        "supportedLanguages",
        "showExitButton",
        "apiEndpointConfig",
    }
    # The app calls a thumbnails API only when one is named; this backend has none.
    assert "loadThumbnails" not in ui_config["apiEndpointConfig"]


@pytest.mark.parametrize("theme", ["Light", "DARK", "system", ""])
def test_create_app_refuses_an_unknown_default_theme(theme: str):
    with pytest.raises(ValueError, match="'auto', 'light' or 'dark'"):
        create_app(Config(default_theme=theme))  # type: ignore[arg-type]


@pytest.mark.parametrize("name", ["enable_rotate", "enable_theme_switcher"])
@pytest.mark.parametrize("value", ["false", 0, None])
def test_create_app_refuses_a_rotate_or_theme_switcher_setting_that_is_not_a_bool(
    name: str, value: object
):
    with pytest.raises(TypeError, match=f"Config.{name} must be True or False"):
        create_app(Config(**{name: value}))


@pytest.mark.parametrize("size", [-1, 1.5, True, "30MB"])
def test_create_app_refuses_an_invalid_max_upload_size(size: object):
    with pytest.raises(ValueError, match="max_upload_size_bytes"):
        create_app(Config(max_upload_size_bytes=size))  # type: ignore[arg-type]
