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
from ..theme import FONT_SANS, color, theme_css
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

_CSS = """
body { font-family: var(--font-family-sans); color: var(--color-neutral-solid-gray-800);
       font-size: 1rem; line-height: 1.7; margin: 0; background: var(--color-neutral-white); }
main { max-width: 1100px; margin: 0 auto; padding: 24px 32px 64px; }
h1, h2, h3, h4 { color: var(--color-neutral-solid-gray-900); line-height: 1.5; }
h1 { font-size: 2rem; border-bottom: 2px solid var(--color-neutral-solid-gray-900);
     padding-bottom: 8px; }
h2 { font-size: 1.5rem; border-bottom: 1px solid var(--color-neutral-solid-gray-420);
     padding-bottom: 6px; margin-top: 48px; }
h3 { font-size: 1.25rem; margin-top: 32px; }
h4 { font-size: 1.125rem; }
table { border-collapse: collapse; margin: 12px 0; display: block;
        max-width: 100%; overflow-x: auto; font-size: 0.9375rem; line-height: 1.6; }
th, td { border: 1px solid var(--color-neutral-solid-gray-420); padding: 6px 12px;
         text-align: left; vertical-align: top; }
th { background: var(--color-neutral-solid-gray-50); font-weight: 700;
     color: var(--color-neutral-solid-gray-900); }
pre { background: var(--color-neutral-solid-gray-50); padding: 12px 16px; border-radius: 8px;
      overflow-x: auto; }
pre.mermaid { background: var(--color-neutral-white);
              border: 1px solid var(--color-neutral-solid-gray-100); }
img { max-width: 100%; height: auto; }
ul { padding-left: 1.6em; }
li { margin: 2px 0; }
blockquote { margin: 16px 0; padding: 8px 16px; border-left: 4px solid var(--color-key-900);
             background: var(--color-key-50); border-radius: 0 8px 8px 0; }
blockquote p { margin: 6px 0; }
.swatch { display: inline-block; width: 0.9em; height: 0.9em; margin-right: 0.25em;
          vertical-align: -0.1em; border: 1px solid var(--color-neutral-solid-gray-420); }
.swatches { white-space: nowrap; }
.brief { margin: 12px 0 24px; }
.brief-tools { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 24px; margin-bottom: 8px; }
.brief-copy { font: inherit; font-weight: 700; color: var(--color-neutral-white);
              background: var(--color-key-900); border: 1px solid var(--color-key-900);
              border-radius: 8px; padding: 4px 20px; cursor: pointer; }
.brief-copy:hover { background: var(--color-key-1000); border-color: var(--color-key-1000); }
.brief-tools label { cursor: pointer; }
.brief-tools input { width: 1.1em; height: 1.1em; vertical-align: -0.15em; margin-right: 0.4em;
                     accent-color: var(--color-key-900); }
.brief-status { color: var(--color-neutral-solid-gray-600); font-size: 0.875rem; }
.brief pre { white-space: pre-wrap; margin: 0; }
.brief.no-conn .conn { display: none; }
@media print { .brief-tools { display: none; } }
.mermaidTooltip { position: absolute; background: var(--color-neutral-white);
                  border: 1px solid var(--color-neutral-solid-gray-420); border-radius: 8px;
                  box-shadow: var(--elevation-1); padding: 8px 12px; font-size: 0.875rem;
                  max-width: 480px; pointer-events: none; z-index: 100;
                  color: var(--color-neutral-solid-gray-800); }
"""

# Mermaid の図も同じ色と書体で描く (var() は使えないため値を渡す)
# JavaScript の文字列 '...' に入れるため、書体名の引用符を外す
_MERMAID_FONT = FONT_SANS.replace('"', "")

_MERMAID_INIT = (
    "mermaid.initialize({ startOnLoad: true, securityLevel: 'loose', theme: 'base', "
    "themeVariables: { "
    f"fontFamily: '{_MERMAID_FONT}', "
    f"primaryColor: '{color('color-key-50')}', "
    f"primaryBorderColor: '{color('color-key-900')}', "
    f"primaryTextColor: '{color('color-neutral-solid-gray-900')}', "
    f"secondaryColor: '{color('color-neutral-solid-gray-50')}', "
    f"tertiaryColor: '{color('color-neutral-white')}', "
    f"lineColor: '{color('color-neutral-solid-gray-600')}', "
    f"textColor: '{color('color-neutral-solid-gray-800')}', "
    f"clusterBkg: '{color('color-neutral-solid-gray-50')}', "
    f"clusterBorder: '{color('color-neutral-solid-gray-420')}' "
    "} });"
)


def render_html(
    markdown: str,
    title: str,
    load_image: Callable[[str], str | None] | None = None,
    t: Translator = JA,
) -> str:
    """設計書 Markdown を単一 HTML 文字列に変換する。

    load_image: 画像パス -> data URI (取得できない場合 None)。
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
    return (
        "<!DOCTYPE html>\n"
        f'<html lang="{t.language}">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_escape(title)}</title>\n"
        f"<style>{theme_css()}{_CSS}</style>\n"
        "</head>\n<body>\n<main>\n"
        + body
        + "</main>\n"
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
        f'<button type="button" class="brief-copy" data-copied="{copied}" data-failed="{failed}">'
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
