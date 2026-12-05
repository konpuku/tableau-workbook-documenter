"""画面の見た目 (デジタル庁デザインシステムのデザイントークン)。

設計書 HTML・ダッシュボードのレイアウト図・Live CI の画面は、ここで定義する色・書体・
フォーカスの表示を使う。値はデジタル庁デザインシステム (DADS) の「コードスニペット (HTML 版)」の
``src/global.css`` (main @ bd70c65) から、twbdoc が使うものだけを写したもの。

- 出典: https://github.com/digital-go-jp/design-system-example-components-html
- ライセンス: MIT License, Copyright (c) 2025 デジタル庁

方針:

- DADS はライトテーマのみのため、ダークテーマは持たない。
- 書体は Noto Sans JP を優先するが、Google Fonts は読み込まない (インターネット接続なしで動かすため)。
  入っていない PC では Windows / macOS の日本語書体で表示する。
- 文字に使う色は白地でコントラスト比 4.5:1 以上のものだけ (DADS の注記どおり)。
"""

from __future__ import annotations

SOURCE_URL = "https://github.com/digital-go-jp/design-system-example-components-html"

FONT_SANS = (
    '"Noto Sans JP", "BIZ UDPGothic", "Yu Gothic UI", "Meiryo UI", "Meiryo", '
    '"Hiragino Sans", sans-serif'
)
FONT_MONO = '"Noto Sans Mono", "BIZ UDGothic", Consolas, "Cascadia Mono", monospace'

# DADS のトークン名 (先頭の -- を除く) → 値
COLORS: dict[str, str] = {
    # ニュートラル
    "color-neutral-white": "#ffffff",
    "color-neutral-black": "#000000",
    "color-neutral-solid-gray-50": "#f2f2f2",
    "color-neutral-solid-gray-100": "#e6e6e6",
    "color-neutral-solid-gray-200": "#cccccc",
    "color-neutral-solid-gray-420": "#949494",  # 境界線・枠線専用 (文字には使わない)
    "color-neutral-solid-gray-536": "#767676",  # 文字に使える最も淡いグレー (4.5:1)
    "color-neutral-solid-gray-600": "#666666",  # 補足の文字
    "color-neutral-solid-gray-700": "#4d4d4d",
    "color-neutral-solid-gray-800": "#333333",  # 本文
    "color-neutral-solid-gray-900": "#1a1a1a",  # 見出し
    # キーカラー (既定は Blue)
    "color-key-50": "#e8f1fe",
    "color-key-100": "#d9e6ff",
    "color-key-200": "#c5d7fb",
    "color-key-900": "#0017c1",
    "color-key-1000": "#00118f",
    "color-key-1200": "#000060",
    # セマンティックカラー (-1 は主色、-2 は文字に使える濃色)
    "color-semantic-success-1": "#259d63",
    "color-semantic-success-2": "#197a4b",
    "color-semantic-error-1": "#ec0000",
    "color-semantic-error-2": "#ce0000",
    "color-semantic-warning-yellow-1": "#b78f00",
    "color-semantic-warning-yellow-2": "#927200",
    "color-semantic-warning-orange-1": "#fb5b01",
    "color-semantic-warning-orange-2": "#c74700",
    # 面に使う淡い色 (プリミティブ)
    "color-primitive-green-50": "#e6f5ec",
    "color-primitive-red-50": "#fdeeee",
    "color-primitive-yellow-50": "#fbf5e0",
    "color-primitive-orange-50": "#ffeee2",
    "color-primitive-purple-50": "#f1eafa",
    "color-primitive-purple-900": "#5109ad",
    # リンクとフォーカス
    "color-primitive-blue-900": "#0017c1",
    "color-primitive-blue-1000": "#00118f",
    "color-primitive-orange-800": "#c74700",
    "color-primitive-magenta-900": "#8b008b",
    "color-primitive-yellow-300": "#ffd43d",
}

ELEVATION = {
    "elevation-1": "0 2px 8px 1px rgba(0, 0, 0, 0.1), 0 1px 5px 0 rgba(0, 0, 0, 0.3)",
    "elevation-3": "0 4px 16px 3px rgba(0, 0, 0, 0.1), 0 1px 6px 0 rgba(0, 0, 0, 0.3)",
}


def color(name: str) -> str:
    """トークン名 (例: ``color-key-900``) の色の値を返す。SVG など var() を使えない場所用。"""
    return COLORS[name]


def tokens_css() -> str:
    """DADS のトークンを ``:root`` のカスタムプロパティとして返す。"""
    lines = [f"  --{name}: {value};" for name, value in COLORS.items()]
    lines += [f"  --{name}: {value};" for name, value in ELEVATION.items()]
    lines.append(f"  --font-family-sans: {FONT_SANS};")
    lines.append(f"  --font-family-mono: {FONT_MONO};")
    return ":root {\n  color-scheme: light;\n" + "\n".join(lines) + "\n}\n"


# リンクは常に下線、ホバーで太く、押下はオレンジ、訪問済みはマゼンタ。
# フォーカスは黒 4px のアウトラインと黄 2px のリング (どの背景でも見える)。
BASE_CSS = """
a { color: var(--color-primitive-blue-1000); text-decoration: underline;
    text-decoration-thickness: 1px; text-underline-offset: 3px; }
a:visited { color: var(--color-primitive-magenta-900); }
@media (hover: hover) {
  a:hover { color: var(--color-primitive-blue-900); text-decoration-thickness: 3px; }
}
a:active { color: var(--color-primitive-orange-800); }
:focus-visible { outline: 4px solid var(--color-neutral-black); outline-offset: 2px;
  box-shadow: 0 0 0 2px var(--color-primitive-yellow-300); border-radius: 4px; }
code, pre, kbd { font-family: var(--font-family-mono); }
@media (prefers-reduced-motion: reduce) {
  * { animation: none !important; transition: none !important; scroll-behavior: auto !important; }
}
"""


def theme_css() -> str:
    """トークンと、リンク・フォーカスなどの共通の見た目をまとめた CSS を返す。"""
    return tokens_css() + BASE_CSS
