"""設計書 Markdown を単一 HTML に変換する。

ビジネスユーザが VS Code なしでも閲覧できるよう、mermaid.js を
インラインで同梱し、ブラウザで図・目次ジャンプ・ツールチップが動く
HTML を生成する。変換対象は本ツールが出力する Markdown サブセットのみ:
見出し / 段落 / 入れ子リスト / テーブル / 画像 / リンク / コードフェンス。
"""

from __future__ import annotations

import html as html_module
import re
from collections.abc import Callable
from pathlib import Path

from ..i18n import JA, Translator
from ..theme import DEFAULT_SETTINGS, THEME_SCRIPT, ThemeSettings, page_css, theme_options_html
from .anchors import gfm_slug
from .brief import BRIEF_FENCE, is_connection_line

_ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets"
_MERMAID_FILENAME = "mermaid.min.js"

_LINK_PATTERN = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
# 色見本 (renderers/accessibility.py)。「■ #rrggbb」は見本とコード、「■#rrggbb」は見本だけ
_SWATCH_PATTERN = re.compile(r"■( ?)(#[0-9a-fA-F]{6})\b")
_SWATCH_RUN_PATTERN = re.compile(r"(?:■#[0-9a-fA-F]{6}\b)+")


def _swatch_html(match: re.Match[str]) -> str:
    color = match.group(2)
    if match.group(1):
        return f'<span class="swatch" style="background:{color}" aria-hidden="true"></span>{color}'
    return f'<span class="swatch" style="background:{color}" role="img" aria-label="{color}" title="{color}"></span>'
_IMAGE_PATTERN = re.compile(r"^!\[([^\]]*)\]\(([^)\s]+)\)$")
_HEADING_PATTERN = re.compile(r"^(#{1,4}) (.*)$")
_LIST_PATTERN = re.compile(r"^(\s*)- (.*)$")
_TABLE_SEPARATOR_PATTERN = re.compile(r"^\|[\s\-:|]+\|$")
_CELL_SPLIT_PATTERN = re.compile(r"(?<!\\)\|")

MERMAID_MISSING_NOTE = (
    "※ Mermaid ライブラリが見つからないため、図はコードとして表示されます。",
    "* The Mermaid library was not found, so diagrams are shown as code.",
)

# 部品の見た目は modest-ui (<body class="mdst-ui">)。ここは設計書だけの調整で、色はトークンだけを使う
_CSS = """
body { font-size: 1rem; line-height: 1.7; margin: 0; }
.topbar { display: flex; justify-content: flex-end; padding: 8px 32px 0; max-width: 1100px; margin: 0 auto; }
main { max-width: 1100px; margin: 0 auto; padding: 8px 32px 64px; }
h1 { padding-bottom: 8px; border-bottom: 2px solid var(--mdst-color-fg); }
h2 { padding-bottom: 6px; border-bottom: 1px solid var(--twb-color-line); margin-block-start: 2.5em; }
h3 { margin-block-start: 2em; }
table { display: block; max-width: 100%; overflow-x: auto; font-size: 0.9375rem; line-height: 1.6; }
th, td { vertical-align: top; }
pre { overflow-x: auto; }
pre.mermaid { background: var(--mdst-color-bg); border: 1px solid var(--twb-color-line); }
img { max-width: 100%; height: auto; }
.swatch { display: inline-block; width: 0.9em; height: 0.9em; margin-right: 0.25em;
          vertical-align: -0.1em; border: 1px solid var(--twb-color-line); }
.swatches { white-space: nowrap; }
.brief-tools { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 24px; margin-bottom: 8px; }
.brief-tools > * { margin: 0; }
.brief-tools label { cursor: pointer; display: inline-flex; align-items: center; gap: 0.4em; }
.brief-status { color: var(--mdst-color-muted); font-size: 0.875rem; }
.brief pre { white-space: pre-wrap; margin: 0; }
.brief.no-conn .conn { display: none; }
@media print { .brief-tools, .topbar { display: none; } }
.mermaidTooltip { position: absolute; background: var(--mdst-color-bg); color: var(--mdst-color-fg);
                  border: 1px solid var(--mdst-color-border); border-radius: var(--mdst-radius);
                  box-shadow: var(--mdst-shadow-sm); padding: 8px 12px; font-size: 0.875rem;
                  max-width: 480px; pointer-events: none; z-index: 100; }
"""

# Mermaid の図もテーマの色と書体で描く。var() は使えないため、描く直前に CSS のトークンを読んで渡し、
# テーマを切り替えたら描き直す
_MERMAID_INIT = r"""
(function () {
  var nodes = Array.prototype.slice.call(document.querySelectorAll("pre.mermaid"));
  nodes.forEach(function (n) { n.setAttribute("data-src", n.textContent); });
  function v(name) { return getComputedStyle(document.documentElement).getPropertyValue("--" + name).trim(); }
  function draw() {
    var dark = (getComputedStyle(document.documentElement).colorScheme || "").indexOf("dark") >= 0;
    mermaid.initialize({ startOnLoad: false, securityLevel: "loose", theme: "base", darkMode: dark,
      themeVariables: {
        fontFamily: v("mdst-font-sans"), background: v("mdst-color-bg"),
        primaryColor: v("mdst-color-subtle"), mainBkg: v("mdst-color-subtle"),
        primaryBorderColor: v("twb-color-accent"), nodeBorder: v("twb-color-accent"),
        primaryTextColor: v("mdst-color-fg"), textColor: v("mdst-color-fg"),
        secondaryColor: v("mdst-color-subtle"), tertiaryColor: v("mdst-color-bg"),
        lineColor: v("mdst-color-muted"), edgeLabelBackground: v("mdst-color-bg"),
        clusterBkg: v("mdst-color-subtle"), clusterBorder: v("mdst-color-border")
      } });
    nodes.forEach(function (n) { n.removeAttribute("data-processed"); n.textContent = n.getAttribute("data-src"); });
    mermaid.run({ nodes: nodes });
  }
  draw();
  document.addEventListener("twbdoc-theme", draw);
})();
"""

_BIND_THEME = (
    'document.querySelectorAll("select.theme-select")'
    ".forEach(function (s) { window.twbdocTheme.bind(s); });"
)


def render_html(
    markdown: str,
    title: str,
    load_image: Callable[[str], str | None] | None = None,
    t: Translator = JA,
    theme: ThemeSettings = DEFAULT_SETTINGS,
) -> str:
    """設計書 Markdown を単一 HTML 文字列に変換する。

    load_image: 画像パス -> data URI (取得できない場合 None)。
    theme: 既定のテーマとトークンの上書き (.twbdoc.json の theme)。読む人は画面で切り替えられる。
    """
    mermaid_js = _load_mermaid_js()
    body = _convert_body(markdown, load_image, t)
    if mermaid_js is None:
        body = f"<p>{_escape(t(*MERMAID_MISSING_NOTE))}</p>\n" + body
        scripts = ""
    else:
        scripts = (
            f"<script>{mermaid_js}</script>\n"
            f"<script>{_MERMAID_INIT}</script>\n"
        )
    picker = (
        f'<div class="topbar"><label class="theme-pick">{_escape(t("テーマ", "Theme"))}'
        f'<select class="theme-select">{theme_options_html(t, theme.default)}</select></label></div>\n'
    )
    return (
        "<!DOCTYPE html>\n"
        f'<html lang="{t.language}" data-theme="{theme.default}" data-theme-default="{theme.default}">\n'
        '<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_escape(title)}</title>\n"
        f"<style>{page_css(theme)}{_CSS}</style>\n"
        f"<script>{THEME_SCRIPT}</script>\n"
        '</head>\n<body class="mdst-ui">\n'
        + picker
        + "<main>\n"
        + body
        + "</main>\n"
        + f"<script>{_BIND_THEME}</script>\n"
        + scripts
        + (f"<script>{_BRIEF_SCRIPT}</script>\n" if _BRIEF_CLASS in body else "")
        + "</body>\n</html>\n"
    )


def _load_mermaid_js() -> str | None:
    path = _ASSETS_DIR / _MERMAID_FILENAME
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


def _convert_body(
    markdown: str,
    load_image: Callable[[str], str | None] | None,
    t: Translator = JA,
) -> str:
    lines = markdown.splitlines()
    out: list[str] = []
    anchor_seen: dict[str, int] = {}
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.startswith("```"):
            index = _convert_fence(lines, index, out, t)
            continue
        if _LIST_PATTERN.match(line):
            index = _convert_list(lines, index, out, load_image)
            continue
        if line.startswith("|"):
            index = _convert_table(lines, index, out)
            continue
        if line.startswith(">"):
            index = _convert_blockquote(lines, index, out, load_image)
            continue
        heading = _HEADING_PATTERN.match(line)
        if heading is not None:
            out.append(_heading_html(heading, anchor_seen))
            index += 1
            continue
        if line.strip():
            out.append(f"<p>{_inline_html(line, load_image)}</p>")
        index += 1
    return "\n".join(out) + "\n"


def _convert_blockquote(
    lines: list[str],
    index: int,
    out: list[str],
    load_image: Callable[[str], str | None] | None,
) -> int:
    """連続する '> ' 行を 1 つの引用ブロックにする (空の '>' 行は段落の区切り)。"""
    paragraphs: list[str] = []
    while index < len(lines) and lines[index].startswith(">"):
        text = lines[index][1:].strip()
        if text:
            paragraphs.append(f"<p>{_inline_html(text, load_image)}</p>")
        index += 1
    out.append("<blockquote>" + "".join(paragraphs) + "</blockquote>")
    return index


def _convert_fence(
    lines: list[str], index: int, out: list[str], t: Translator = JA
) -> int:
    language = lines[index][3:].strip()
    content: list[str] = []
    index += 1
    while index < len(lines) and not lines[index].startswith("```"):
        content.append(lines[index])
        index += 1
    escaped = _escape("\n".join(content))
    if language == "mermaid":
        out.append(f'<pre class="mermaid">{escaped}</pre>')
    elif language == BRIEF_FENCE:
        out.append(_brief_html(content, t))
    else:
        out.append(f"<pre><code>{escaped}</code></pre>")
    return index + 1  # 終了フェンスを読み飛ばす


_BRIEF_CLASS = 'class="brief"'

# 「相談・引き継ぎ用のまとめ」のコピーと接続先の表示切り替え (外部の読み込みなし)。
# 見えている行だけをコピーする (innerText は display:none の行を含めない)。
# Live CI の iframe などでクリップボードの API が使えないときは、選択して execCommand でコピーする。
_BRIEF_SCRIPT = r"""
(function () {
  function fallbackCopy(text) {
    var area = document.createElement('textarea');
    area.value = text;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.appendChild(area);
    area.select();
    var ok = false;
    try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    document.body.removeChild(area);
    return ok;
  }
  document.querySelectorAll('.brief').forEach(function (box) {
    var pre = box.querySelector('pre');
    var toggle = box.querySelector('.brief-conn');
    var button = box.querySelector('.brief-copy');
    var status = box.querySelector('.brief-status');
    toggle.addEventListener('change', function () {
      box.classList.toggle('no-conn', !toggle.checked);
      status.textContent = '';
    });
    button.addEventListener('click', function () {
      var text = pre.innerText.replace(/\s+$/, '');
      function done(ok) { status.textContent = ok ? button.dataset.copied : button.dataset.failed; }
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(
          function () { done(true); },
          function () { done(fallbackCopy(text)); });
      } else {
        done(fallbackCopy(text));
      }
    });
  });
})();
"""


def _brief_html(content: list[str], t: Translator) -> str:
    """まとめ (言語 brief のフェンス) を、コピーボタンと「接続先を含める」付きで描く。"""
    spans = "".join(
        f'<span class="conn">{_escape(line)}\n</span>'
        if is_connection_line(line)
        else f"<span>{_escape(line)}\n</span>"
        for line in content
    )
    copied = _escape(t("コピーしました。", "Copied."))
    failed = _escape(
        t(
            "コピーできませんでした。文章を選んでコピーしてください。",
            "Could not copy. Select the text and copy it.",
        )
    )
    return (
        f'<div {_BRIEF_CLASS}><div class="brief-tools">'
        f'<button type="button" class="brief-copy mdst-button--solid" data-copied="{copied}" data-failed="{failed}">'
        f"{_escape(t('コピー', 'Copy'))}</button>"
        '<label><input type="checkbox" class="brief-conn" checked>'
        f"{_escape(t('接続先を含める', 'Include connections'))}</label>"
        '<span class="brief-status" role="status" aria-live="polite"></span>'
        f"</div><pre>{spans}</pre></div>"
    )


def _convert_list(
    lines: list[str],
    index: int,
    out: list[str],
    load_image: Callable[[str], str | None] | None,
) -> int:
    out.append("<ul>")
    depth = 0
    while index < len(lines):
        match = _LIST_PATTERN.match(lines[index])
        if match is None:
            break
        item_depth = len(match.group(1)) // 2
        while depth < item_depth:
            out.append("<ul>")
            depth += 1
        while depth > item_depth:
            out.append("</ul>")
            depth -= 1
        out.append(f"<li>{_inline_html(match.group(2), load_image)}</li>")
        index += 1
    while depth > 0:
        out.append("</ul>")
        depth -= 1
    out.append("</ul>")
    return index


def _convert_table(lines: list[str], index: int, out: list[str]) -> int:
    rows: list[list[str]] = []
    while index < len(lines) and lines[index].startswith("|"):
        if not _TABLE_SEPARATOR_PATTERN.match(lines[index]):
            rows.append(_split_cells(lines[index]))
        index += 1
    if not rows:
        return index
    out.append("<table>")
    out.append("<tr>" + "".join(f"<th>{_inline_html(cell, None)}</th>" for cell in rows[0]) + "</tr>")
    for row in rows[1:]:
        out.append("<tr>" + "".join(f"<td>{_inline_html(cell, None)}</td>" for cell in row) + "</tr>")
    out.append("</table>")
    return index


def _split_cells(line: str) -> list[str]:
    cells = _CELL_SPLIT_PATTERN.split(line.strip())[1:-1]
    return [cell.strip().replace("\\|", "|") for cell in cells]


def _heading_html(match: re.Match[str], anchor_seen: dict[str, int]) -> str:
    level = len(match.group(1))
    text = match.group(2)
    if level in (2, 3):
        # 目次生成 (markdown.py) と同じ順序・アルゴリズムでアンカーを付与する
        slug = gfm_slug(text)
        count = anchor_seen.get(slug, 0)
        anchor_seen[slug] = count + 1
        anchor = slug if count == 0 else f"{slug}-{count}"
        return f'<h{level} id="{anchor}">{_escape(text)}</h{level}>'
    return f"<h{level}>{_escape(text)}</h{level}>"


def _inline_html(
    text: str, load_image: Callable[[str], str | None] | None
) -> str:
    image = _IMAGE_PATTERN.match(text.strip())
    if image is not None:
        src = image.group(2)
        if load_image is not None:
            src = load_image(src) or src
        return f'<img alt="{_escape(image.group(1))}" src="{_escape(src)}">'
    escaped = _escape(text)
    # 見本だけの並びは折り返さない (色覚の型ごとの見え方の列)
    escaped = _SWATCH_RUN_PATTERN.sub(r'<span class="swatches">\g<0></span>', escaped)
    escaped = _SWATCH_PATTERN.sub(_swatch_html, escaped)
    return _LINK_PATTERN.sub(
        lambda m: f'<a href="{m.group(2)}">{m.group(1)}</a>', escaped
    )


def _escape(text: str) -> str:
    return html_module.escape(text, quote=True)
