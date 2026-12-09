"""画面の見た目 (テーマとデザイントークン)。

設計書 HTML・Live CI の画面・Studio のパネル・ダッシュボードのレイアウト図は、ここで定義する
テーマのトークンを使う。部品 (ボタン・表・入力欄など) の見た目は、同梱した modest-ui の CSS
(``assets/modest-ui.css``) が ``--mdst-*`` のトークンから描く。

- modest-ui v2.1.1 (npm: mdst-ui)。MIT License, Copyright (c) 2026 Marcus Michaels
  (ライセンスの全文は ``assets/modest-ui.css`` の先頭)。
  同梱にあたり、Google Fonts を読み込む行を外した (インターネット接続なしで動かすため)。
- テーマ「デジタル庁」の値は、デジタル庁デザインシステム (DADS) の「コードスニペット (HTML 版)」の
  ``src/global.css`` (main @ bd70c65) から写したもの。MIT License, Copyright (c) 2025 デジタル庁
  (https://github.com/digital-go-jp/design-system-example-components-html)。

テーマ:

- light (ライト) / dark (ダーク): modest-ui の白黒の配色。角は四角、線は 1px
- dads (デジタル庁): デジタル庁デザインシステムの配色と角丸 (v0.11 までの見た目)
- auto (OS に合わせる): OS の設定でライトかダークを選ぶ。既定

画面では利用者がテーマを選べ、選んだものはブラウザ (localStorage) に覚える。
``.twbdoc.json`` の ``theme`` で、既定のテーマと、トークンの値を上書きできる::

    "theme": {
      "default": "dark",
      "tokens": {"mdst-radius": "4px"},
      "light": {"twb-color-accent": "#0017c1"},
      "dark": {"twb-color-accent": "#9db7f9"}
    }

方針:

- 書体はネットから読み込まない。BIZ UDPゴシック (Windows に標準で入っている) を優先し、
  無ければ OS の日本語書体で表示する。
- 文字に使う色は、どのテーマでも背景とのコントラスト比 4.5:1 以上 (tests/test_theme.py が確かめる)。
  重要度の色 (danger / warning / success / info) の文字は、色を付けない背景 (mdst-color-bg) の上にだけ置く。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .errors import InvalidFileError
from .i18n import JA, Translator

MODEST_UI_PATH = Path(__file__).resolve().parent / "assets" / "modest-ui.css"
MODEST_UI_VERSION = "2.1.1"
DADS_SOURCE_URL = "https://github.com/digital-go-jp/design-system-example-components-html"

AUTO = "auto"
THEMES = ("light", "dark", "dads")
THEME_CHOICES = (AUTO, *THEMES)
STORAGE_KEY = "twbdoc-theme"

# テーマの選択肢の表示名 (日本語, 英語)
THEME_LABELS: dict[str, tuple[str, str]] = {
    AUTO: ("OS に合わせる", "Match OS"),
    "light": ("ライト", "Light"),
    "dark": ("ダーク", "Dark"),
    "dads": ("デジタル庁", "Digital Agency"),
}

FONT_SANS = (
    '"BIZ UDPGothic", system-ui, -apple-system, "Segoe UI", "Hiragino Sans", '
    '"Hiragino Kaku Gothic ProN", "Yu Gothic UI", Meiryo, sans-serif'
)
FONT_MONO = 'ui-monospace, "SF Mono", Consolas, "Liberation Mono", Menlo, "BIZ UDGothic", monospace'
DADS_FONT_SANS = (
    '"Noto Sans JP", "BIZ UDPGothic", "Yu Gothic UI", "Meiryo UI", "Meiryo", '
    '"Hiragino Sans", sans-serif'
)
DADS_FONT_MONO = '"Noto Sans Mono", "BIZ UDGothic", Consolas, "Cascadia Mono", monospace'

# 文字に使う色 (背景 mdst-color-bg の上で 4.5:1 以上)。fg と muted は mdst-color-subtle の上でも 4.5:1 以上
TEXT_COLORS = (
    "mdst-color-fg", "mdst-color-muted", "mdst-color-danger", "mdst-color-warning",
    "mdst-color-success", "mdst-color-info", "twb-color-accent", "twb-color-new",
    "twb-color-link", "twb-color-link-visited",
)

# テーマごとのトークン (先頭の -- を除いた名前 → 値)。どのテーマも同じ名前をそろえて持つ。
# mdst-* は modest-ui のトークン、twb-* は twbdoc が足したもの:
#   twb-color-accent  選んでいるもの (タブ・チップ・依存関係の図) と主ボタン
#   twb-color-new     新しく出た検出・パラメーター
#   twb-color-link / twb-color-link-visited  リンクの文字
TOKENS: dict[str, dict[str, str]] = {
    "light": {
        "mdst-color-fg": "#000000",
        "mdst-color-bg": "#ffffff",
        "mdst-color-border": "#000000",
        "mdst-color-muted": "#666666",
        "mdst-color-subtle": "#f5f5f5",
        "mdst-color-focus": "#000000",
        "mdst-color-danger": "#dc2626",
        "mdst-color-warning": "#9d6e00",
        "mdst-color-success": "#15803d",
        "mdst-color-info": "#1d4ed8",
        "twb-color-accent": "#000000",
        "twb-color-new": "#7e22ce",
        "twb-color-link": "#000000",
        "twb-color-link-visited": "#000000",
        "mdst-radius": "0",
        "mdst-font-sans": FONT_SANS,
        "mdst-font-mono": FONT_MONO,
    },
    "dark": {
        "mdst-color-fg": "#ffffff",
        "mdst-color-bg": "#1a1a1a",
        "mdst-color-border": "#ffffff",
        "mdst-color-muted": "#999999",
        "mdst-color-subtle": "#2a2a2a",
        "mdst-color-focus": "#ffffff",
        "mdst-color-danger": "#f87171",
        "mdst-color-warning": "#db9705",
        "mdst-color-success": "#4ade80",
        "mdst-color-info": "#93c5fd",
        "twb-color-accent": "#ffffff",
        "twb-color-new": "#d8b4fe",
        "twb-color-link": "#ffffff",
        "twb-color-link-visited": "#ffffff",
        "mdst-radius": "0",
        "mdst-font-sans": FONT_SANS,
        "mdst-font-mono": FONT_MONO,
    },
    # デジタル庁デザインシステム: 本文 gray-800・補足 gray-600・枠線 gray-420・キーカラー blue-900 など
    "dads": {
        "mdst-color-fg": "#333333",
        "mdst-color-bg": "#ffffff",
        "mdst-color-border": "#949494",
        "mdst-color-muted": "#666666",
        "mdst-color-subtle": "#f2f2f2",
        "mdst-color-focus": "#000000",
        "mdst-color-danger": "#ce0000",
        "mdst-color-warning": "#c74700",
        "mdst-color-success": "#197a4b",
        "mdst-color-info": "#0017c1",
        "twb-color-accent": "#0017c1",
        "twb-color-new": "#5109ad",
        "twb-color-link": "#00118f",
        "twb-color-link-visited": "#8b008b",
        "mdst-radius": "8px",
        "mdst-font-sans": DADS_FONT_SANS,
        "mdst-font-mono": DADS_FONT_MONO,
    },
}
DARK_THEMES = frozenset({"dark"})
TOKEN_NAMES = tuple(TOKENS["light"])

# 上書きできる値: 色・長さ・書体名の並び。CSS を壊したり別の宣言を差し込めたりする文字は受け付けない
_VALUE_PATTERN = re.compile(r"^[A-Za-z0-9#%(),.\s\"'_+/-]{1,200}$")


@dataclass(frozen=True)
class ThemeSettings:
    """``.twbdoc.json`` の ``theme`` (既定のテーマと、テーマごとのトークンの上書き)。"""

    default: str = AUTO
    overrides: dict[str, dict[str, str]] = field(default_factory=dict)

    def tokens(self, theme: str) -> dict[str, str]:
        return {**TOKENS[theme], **self.overrides.get(theme, {})}


DEFAULT_SETTINGS = ThemeSettings()


def parse_theme_settings(data: object, t: Translator = JA, source: str = "") -> ThemeSettings:
    """``theme`` の値を読む。形式が違えば InvalidFileError。"""
    if data is None:
        return DEFAULT_SETTINGS
    where = f" ({source})" if source else ""
    if not isinstance(data, dict):
        raise InvalidFileError(t(f"theme の形式が不正です{where}", f"Invalid theme{where}"))
    default = str(data.get("default", AUTO)).lower()
    if default not in THEME_CHOICES:
        raise InvalidFileError(
            t(
                f"theme.default は {' / '.join(THEME_CHOICES)} のどれかです ({default}){where}",
                f"theme.default must be one of {' / '.join(THEME_CHOICES)} ({default}){where}",
            )
        )
    common = _parse_tokens(data.get("tokens"), "tokens", t, where)
    overrides = {
        theme: {**common, **_parse_tokens(data.get(theme), theme, t, where)} for theme in THEMES
    }
    unknown = sorted(set(data) - {"default", "tokens", *THEMES})
    if unknown:
        raise InvalidFileError(
            t(f"theme の項目名が不正です ({', '.join(unknown)}){where}",
              f"Unknown theme keys ({', '.join(unknown)}){where}")
        )
    return ThemeSettings(default=default, overrides={k: v for k, v in overrides.items() if v})


def _parse_tokens(data: object, key: str, t: Translator, where: str) -> dict[str, str]:
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise InvalidFileError(t(f"theme.{key} の形式が不正です{where}", f"Invalid theme.{key}{where}"))
    tokens: dict[str, str] = {}
    for name, value in data.items():
        name = str(name).removeprefix("--")
        if name not in TOKEN_NAMES:
            raise InvalidFileError(
                t(
                    f"theme.{key} のトークン名が不正です ({name})。使える名前: {', '.join(TOKEN_NAMES)}{where}",
                    f"Unknown token in theme.{key} ({name}). Available: {', '.join(TOKEN_NAMES)}{where}",
                )
            )
        text = str(value).strip()
        if not _VALUE_PATTERN.match(text):
            raise InvalidFileError(
                t(f"theme.{key} の {name} の値が不正です ({text}){where}",
                  f"Invalid value for {name} in theme.{key} ({text}){where}")
            )
        tokens[name] = text
    return tokens


def load_theme_settings(path: Path | None, t: Translator = JA) -> ThemeSettings:
    """設定ファイル (.twbdoc.json) の ``theme`` だけを読む (設計書の作成用)。"""
    if path is None:
        return DEFAULT_SETTINGS
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise InvalidFileError(
            t(f"設定ファイルを読み込めません: {path} ({error})",
              f"Cannot read the config file: {path} ({error})")
        ) from error
    if not isinstance(data, dict):
        raise InvalidFileError(t(f"設定ファイルの形式が不正です: {path}", f"Invalid config file: {path}"))
    return parse_theme_settings(data.get("theme"), t, str(path))


def color(name: str, theme: str = "light") -> str:
    """トークンの値を返す (上書きは含まない)。SVG の画像など var() を使えない場所用。"""
    return TOKENS[theme][name]


def _declarations(tokens: dict[str, str], dark: bool) -> str:
    lines = [f"  color-scheme: {'dark' if dark else 'light'};"]
    lines += [f"  --{name}: {value};" for name, value in tokens.items()]
    return "\n".join(lines)


# テーマに関係なく、トークンから作る値と共通の見た目。
# 重要度の淡い背景はトークンから混ぜて作る (文字は mdst-color-fg を置く)。
BASE_CSS = """
:root {
  --twb-color-line: color-mix(in srgb, var(--mdst-color-fg) 16%, var(--mdst-color-bg));
  --twb-color-accent-bg: color-mix(in srgb, var(--twb-color-accent) 10%, var(--mdst-color-bg));
  --twb-color-danger-bg: color-mix(in srgb, var(--mdst-color-danger) 12%, var(--mdst-color-bg));
  --twb-color-warning-bg: color-mix(in srgb, var(--mdst-color-warning) 12%, var(--mdst-color-bg));
  --twb-color-success-bg: color-mix(in srgb, var(--mdst-color-success) 12%, var(--mdst-color-bg));
  --twb-color-info-bg: color-mix(in srgb, var(--mdst-color-info) 10%, var(--mdst-color-bg));
}
html { background: var(--mdst-color-bg); color: var(--mdst-color-fg); }
a { color: var(--twb-color-link); text-decoration: underline; text-underline-offset: 3px; }
a:visited { color: var(--twb-color-link-visited); }
@media (hover: hover) { a:hover { text-decoration-thickness: 2px; } }
code, pre, kbd, samp { font-family: var(--mdst-font-mono); }
.theme-pick { display: inline-flex; align-items: center; gap: 6px; font-size: 0.8125rem; white-space: nowrap;
  flex: none; margin: 0; }
.theme-pick select { width: auto; font: inherit; color: var(--mdst-color-fg); background: var(--mdst-color-bg);
  border: var(--mdst-border-width, 1px) solid var(--mdst-color-border); border-radius: var(--mdst-radius);
  padding: 1px 6px; }
@media print { .theme-pick { display: none; } }
@media (prefers-reduced-motion: reduce) {
  * { animation: none !important; transition: none !important; scroll-behavior: auto !important; }
}
"""


def theme_css(settings: ThemeSettings = DEFAULT_SETTINGS) -> str:
    """すべてのテーマのトークンを、<html data-theme="..."> で切り替わる CSS として返す。

    data-theme が無いとき (スクリプトが動かないときなど) はライト。auto は OS の設定に従う。
    """
    light = _declarations(settings.tokens("light"), dark=False)
    dark = _declarations(settings.tokens("dark"), dark=True)
    parts = [f":root {{\n{light}\n}}"]
    for theme in THEMES[1:]:
        parts.append(
            f':root[data-theme="{theme}"] {{\n'
            f"{_declarations(settings.tokens(theme), dark=theme in DARK_THEMES)}\n}}"
        )
    parts.append(
        f'@media (prefers-color-scheme: dark) {{\n:root[data-theme="{AUTO}"] {{\n{dark}\n}}\n}}'
    )
    return "\n".join(parts) + "\n" + BASE_CSS


def page_css(settings: ThemeSettings = DEFAULT_SETTINGS) -> str:
    """modest-ui の CSS とテーマの CSS をまとめて返す (画面の <style> に入れる)。"""
    return MODEST_UI_PATH.read_text(encoding="utf-8") + "\n" + theme_css(settings)


# テーマの切り替え (<head> の中で、描く前に動かす)。外部の読み込みなし。
# 選んだテーマは localStorage に覚え、同じサーバーの別の画面 (Live CI と設計書の iframe) にも伝わる。
THEME_SCRIPT = (
    r"""
(function () {
  var KEY = "%(key)s", root = document.documentElement;
  var CHOICES = %(choices)s;
  function valid(v) { return CHOICES.indexOf(v) >= 0; }
  function stored() { try { var v = localStorage.getItem(KEY); return valid(v) ? v : null; } catch (e) { return null; } }
  function initial() { var d = root.getAttribute("data-theme-default"); return valid(d) ? d : "%(auto)s"; }
  function apply(v) {
    root.setAttribute("data-theme", v);
    var picks = document.querySelectorAll("select.theme-select");
    for (var i = 0; i < picks.length; i++) picks[i].value = v;
    try { document.dispatchEvent(new CustomEvent("twbdoc-theme", { detail: v })); } catch (e) {}
  }
  window.twbdocTheme = {
    current: function () { return root.getAttribute("data-theme") || initial(); },
    set: function (v) { if (!valid(v)) return; try { localStorage.setItem(KEY, v); } catch (e) {} apply(v); },
    bind: function (select) {
      select.value = window.twbdocTheme.current();
      select.addEventListener("change", function () { window.twbdocTheme.set(select.value); });
    }
  };
  apply(stored() || initial());
  window.addEventListener("storage", function (e) { if (e.key === KEY) apply(stored() || initial()); });
  if (window.matchMedia) {
    var mq = window.matchMedia("(prefers-color-scheme: dark)");
    var onOs = function () { if (window.twbdocTheme.current() === "%(auto)s") apply("%(auto)s"); };
    if (mq.addEventListener) mq.addEventListener("change", onOs); else if (mq.addListener) mq.addListener(onOs);
  }
})();
"""
    % {"key": STORAGE_KEY, "choices": json.dumps(list(THEME_CHOICES)), "auto": AUTO}
)


def theme_options_html(t: Translator, selected: str = AUTO) -> str:
    """テーマを選ぶ <select> の <option> 群。"""
    return "".join(
        f'<option value="{value}"{" selected" if value == selected else ""}>{t(*THEME_LABELS[value])}</option>'
        for value in THEME_CHOICES
    )
