"""画面の見た目 (modest-ui とテーマ, twbdoc/theme.py) のテスト (#62, #93)。"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from twbdoc import theme
from twbdoc.ci.config import load_config
from twbdoc.colors import contrast_ratio, parse_hex
from twbdoc.errors import InvalidFileError
from twbdoc.live.server import ASSET_PATH, dashboard_html
from twbdoc.parsers import parse_workbook
from twbdoc.renderers.html import render_html
from twbdoc.renderers.layout_svg import render_layout_svg

ROOT = Path(__file__).resolve().parents[1]
PANE_HTML = (ROOT / "app" / "studio_extension" / "io.github.konpuku.twbdoc-live-ci"
             / "content" / "ext" / "index.html")
HEX = re.compile(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b")
ALL_VALUES = {v.lower() for tokens in theme.TOKENS.values() for v in tokens.values()}


def _contrast(a: str, b: str) -> float:
    return contrast_ratio(parse_hex(a), parse_hex(b))  # type: ignore[arg-type]


class TestModestUi:
    def test_同梱した_CSS_はライセンスを持ち_ネットから何も読まない(self) -> None:
        css = theme.MODEST_UI_PATH.read_text(encoding="utf-8")
        assert css.startswith(f"/*! modest-ui v{theme.MODEST_UI_VERSION} | MIT License")
        assert "Permission is hereby granted" in css
        assert "@import" not in css and "fonts.googleapis" not in css
        assert not re.search(r"url\((?![\"']?data:)", css)  # data: 以外の url() はない

    def test_ページの_CSS_は_modest_ui_とテーマ(self) -> None:
        css = theme.page_css()
        assert "@layer mdst-ui.base" in css and ':root[data-theme="dark"]' in css


class TestTokens:
    def test_出典とライセンスを書いている(self) -> None:
        doc = theme.__doc__ or ""
        assert "modest-ui" in doc and "MIT" in doc
        assert theme.DADS_SOURCE_URL.startswith("https://github.com/digital-go-jp/")

    def test_どのテーマも同じトークンをそろえて持つ(self) -> None:
        names = set(theme.TOKENS["light"])
        assert all(set(tokens) == names for tokens in theme.TOKENS.values())
        assert set(theme.TOKENS) == set(theme.THEMES)
        assert set(theme.THEME_LABELS) == set(theme.THEME_CHOICES)

    @pytest.mark.parametrize("name", theme.THEMES)
    def test_文字に使う色は背景で_4_5_対_1_以上(self, name: str) -> None:
        tokens = theme.TOKENS[name]
        for token in theme.TEXT_COLORS:
            assert _contrast(tokens[token], tokens["mdst-color-bg"]) >= 4.5, (name, token)
        # 本文と補足の文字は淡い面 (subtle) の上でも読める
        for token in ("mdst-color-fg", "mdst-color-muted"):
            assert _contrast(tokens[token], tokens["mdst-color-subtle"]) >= 4.5, (name, token)
        # 部品の枠線は 3:1 以上
        assert _contrast(tokens["mdst-color-border"], tokens["mdst-color-bg"]) >= 3, name

    def test_テーマは_data_theme_で切り替わり_auto_は_OS_に従う(self) -> None:
        css = theme.theme_css()
        assert css.startswith(":root {\n  color-scheme: light;")
        assert ':root[data-theme="dark"] {\n  color-scheme: dark;' in css
        assert ':root[data-theme="dads"] {\n  color-scheme: light;' in css
        assert '@media (prefers-color-scheme: dark) {\n:root[data-theme="auto"]' in css
        assert "--mdst-color-bg: #1a1a1a;" in css and "--twb-color-accent: #0017c1;" in css

    def test_ネット上の書体を読み込まない(self) -> None:
        css = theme.page_css()
        assert "fonts.googleapis" not in css and "@import" not in css
        assert '"BIZ UDPGothic"' in theme.FONT_SANS

    def test_切り替えのスクリプトは選んだテーマを覚える(self) -> None:
        script = theme.THEME_SCRIPT
        assert f'"{theme.STORAGE_KEY}"' in script and "localStorage" in script
        assert '"storage"' in script  # 別の画面 (設計書の iframe) で選んでも伝わる
        assert '"twbdoc-theme"' in script  # 図を描き直すための合図


class TestSettings:
    def test_既定のテーマとトークンを上書きできる(self) -> None:
        settings = theme.parse_theme_settings({
            "default": "dark",
            "tokens": {"mdst-radius": "4px"},
            "light": {"--twb-color-accent": "#0017c1"},
        })
        assert settings.default == "dark"
        assert settings.tokens("light")["twb-color-accent"] == "#0017c1"
        assert settings.tokens("dark")["mdst-radius"] == "4px"
        assert settings.tokens("dark")["twb-color-accent"] == "#ffffff"
        css = theme.theme_css(settings)
        assert "--mdst-radius: 4px;" in css and "--twb-color-accent: #0017c1;" in css

    @pytest.mark.parametrize("data", [
        {"default": "blue"},
        {"tokens": {"color": "#000000"}},  # 知らないトークン名
        {"light": {"mdst-color-fg": "#000; } body { display: none"}},  # 宣言の差し込み
        {"light": {"mdst-color-fg": "</style><script>"}},
        {"tokens": "x"},
        {"sepia": {}},
    ])
    def test_不正な指定はエラー(self, data: dict) -> None:
        with pytest.raises(InvalidFileError):
            theme.parse_theme_settings(data)

    def test_設定ファイルの_theme_を読む(self, tmp_path: Path) -> None:
        path = tmp_path / ".twbdoc.json"
        path.write_text(json.dumps({"rules": {}, "theme": {"default": "dads"}}), encoding="utf-8")
        assert load_config(path).theme.default == "dads"
        assert theme.load_theme_settings(path).default == "dads"
        assert theme.load_theme_settings(None) == theme.DEFAULT_SETTINGS


class TestApplied:
    def test_設計書_HTML_はテーマを選べる(self) -> None:
        html = render_html("# t\n", "t")
        assert '<html lang="ja" data-theme="auto" data-theme-default="auto">' in html
        assert '<body class="mdst-ui">' in html
        assert 'class="theme-select"' in html and ">デジタル庁</option>" in html
        assert "--mdst-color-fg: #000000;" in html and "@layer mdst-ui.base" in html
        # Mermaid はトークンの値を読んで描き、テーマを変えると描き直す
        assert 'v("mdst-color-fg")' in html and 'addEventListener("twbdoc-theme", draw)' in html

    def test_設計書_HTML_は設定の既定のテーマを使う(self) -> None:
        html = render_html("# t\n", "t", theme=theme.ThemeSettings(default="dads"))
        assert 'data-theme="dads" data-theme-default="dads"' in html
        assert '<option value="dads" selected>' in html

    def test_レイアウト図はライトの色と書体(self, minimal_root: ET.Element) -> None:
        dashboard = parse_workbook(minimal_root, "test.twbx").dashboards[0]
        svg = render_layout_svg(dashboard)
        assert svg is not None
        assert "BIZ UDPGothic" in svg
        assert set(c.lower() for c in HEX.findall(svg)) <= set(theme.TOKENS["light"].values())

    def test_ライブ画面はサーバーがテーマを差し込む(self) -> None:
        raw = ASSET_PATH.read_text(encoding="utf-8")
        assert "/*twbdoc-theme*/" in raw and "/*twbdoc-theme-script*/" in raw
        assert '<body class="mdst-ui">' in raw and 'id="theme-select"' in raw
        # 色の直書きはしない (すべてトークン経由)
        assert HEX.findall(raw) == []
        assert "var(--color-" not in raw and "var(--font-family" not in raw
        html = dashboard_html().decode("utf-8")
        assert "/*twbdoc-theme" not in html and "__TWBDOC_THEME__" not in html
        assert 'data-theme="auto"' in html and "--mdst-color-fg: #000000;" in html
        assert "window.twbdocTheme" in html
        dark = dashboard_html(theme=theme.ThemeSettings(default="dark")).decode("utf-8")
        assert 'data-theme="dark" data-theme-default="dark"' in dark

    def test_パネルの色は_theme_py_の値だけ(self) -> None:
        html = PANE_HTML.read_text(encoding="utf-8")
        colors = {c.lower() for c in HEX.findall(html)}
        assert colors and colors <= ALL_VALUES
        assert "prefers-color-scheme: dark" in html
