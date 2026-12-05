"""画面の見た目 (デジタル庁デザインシステムのトークン, twbdoc/theme.py) のテスト (#62)。"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from twbdoc import theme
from twbdoc.live.server import ASSET_PATH, dashboard_html
from twbdoc.parsers import parse_workbook
from twbdoc.renderers.html import render_html
from twbdoc.renderers.layout_svg import render_layout_svg

ROOT = Path(__file__).resolve().parents[1]
PANE_HTML = (ROOT / "app" / "studio_extension" / "io.github.konpuku.twbdoc-live-ci"
             / "content" / "ext" / "index.html")
HEX = re.compile(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b")


def _luminance(hex_color: str) -> float:
    def channel(c: int) -> float:
        v = c / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def _contrast(a: str, b: str) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


class TestTokens:
    def test_出典とライセンスを書いている(self) -> None:
        assert theme.SOURCE_URL.startswith("https://github.com/digital-go-jp/")
        assert "MIT" in (theme.__doc__ or "")

    def test_トークンは_CSS_のカスタムプロパティになる(self) -> None:
        css = theme.tokens_css()
        assert "color-scheme: light" in css
        assert "--color-key-900: #0017c1;" in css
        assert "--color-neutral-solid-gray-800: #333333;" in css
        assert "--font-family-sans:" in css and "Noto Sans JP" in css
        assert "--elevation-1:" in css

    def test_文字に使う色は白地で_4_5_対_1_以上(self) -> None:
        white = theme.color("color-neutral-white")
        for name in (
            "color-neutral-solid-gray-536", "color-neutral-solid-gray-600",
            "color-neutral-solid-gray-800", "color-neutral-solid-gray-900",
            "color-key-900", "color-semantic-error-2", "color-semantic-success-2",
            "color-semantic-warning-orange-2", "color-semantic-warning-yellow-2",
            "color-primitive-purple-900", "color-primitive-blue-1000",
            "color-primitive-magenta-900",
        ):
            assert _contrast(theme.color(name), white) >= 4.5, name

    def test_ダークテーマとネット上の書体を持たない(self) -> None:
        css = theme.theme_css()
        assert "prefers-color-scheme" not in css
        assert "fonts.googleapis" not in css and "@import" not in css

    def test_フォーカスは黒の枠と黄のリング(self) -> None:
        css = theme.theme_css()
        assert ":focus-visible" in css
        assert "outline: 4px solid var(--color-neutral-black)" in css
        assert "var(--color-primitive-yellow-300)" in css


class TestApplied:
    def test_設計書_HTML_はトークンを使う(self) -> None:
        html = render_html("# t\n", "t")
        assert "--color-key-900: #0017c1;" in html
        assert "var(--color-neutral-solid-gray-800)" in html
        assert "theme: 'base'" in html and theme.color("color-key-900") in html

    def test_レイアウト図はトークンの色と書体(self, minimal_root: ET.Element) -> None:
        dashboard = parse_workbook(minimal_root, "test.twbx").dashboards[0]
        svg = render_layout_svg(dashboard)
        assert svg is not None
        assert "Noto Sans JP" in svg
        assert set(c.lower() for c in HEX.findall(svg)) <= set(theme.COLORS.values())

    def test_ライブ画面はサーバーがトークンを差し込む(self) -> None:
        raw = ASSET_PATH.read_text(encoding="utf-8")
        assert "/*twbdoc-theme*/" in raw
        assert "prefers-color-scheme" not in raw
        # 色の直書きはしない (すべてトークン経由)
        assert HEX.findall(raw) == []
        html = dashboard_html().decode("utf-8")
        assert "/*twbdoc-theme*/" not in html
        assert "--color-key-900: #0017c1;" in html

    def test_パネルの色は_theme_py_の値だけ(self) -> None:
        html = PANE_HTML.read_text(encoding="utf-8")
        assert "prefers-color-scheme" not in html
        colors = {c.lower() for c in HEX.findall(html)}
        assert colors and colors <= set(theme.COLORS.values())
        assert theme.FONT_SANS in html and theme.FONT_MONO in html
