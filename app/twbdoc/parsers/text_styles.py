"""フォントの設定 (TextStyle) の解析。書式の一貫性チェック用。

フォントの指定は 2 か所にある。
- テキストの装飾: <formatted-text>/<run fontsize= fontname=>
  (シートタイトル・ツールヒント・ダッシュボードのテキスト等。件数はこちらが大半)
- 書式ルール: <style>/<style-rule element=>/<format attr='font-size'|'font-family'>

テキストの装飾は 1 ブロック (1 つのタイトル・1 つのツールヒント等) を 1 件にまとめ、
「基本サイズ」を 1 つ決める。タイトルは 1 行目 (見出し) のサイズ、それ以外は
文字数が最も多いサイズとする。見出しと副題のように意図してサイズを変えた部分を
ばらつきとして数えないため。
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections import Counter

from ..colors import parse_hex
from ..model import TextStyle

# テキストの装飾の役割
TEXT_ROLE_WORKSHEET_TITLE = "worksheet-title"
TEXT_ROLE_DASHBOARD_TITLE = "dashboard-title"
TEXT_ROLE_DASHBOARD_TEXT = "dashboard-text"
TEXT_ROLE_TOOLTIP = "tooltip"
TEXT_ROLE_CAPTION = "caption"
TEXT_ROLE_MARK_LABEL = "mark-label"
TEXT_ROLE_ANNOTATION = "annotation"

OWNER_WORKBOOK = "workbook"
OWNER_WORKSHEET = "worksheet"
OWNER_DASHBOARD = "dashboard"

SOURCE_TEXT = "text"
SOURCE_FORMAT = "format"

# Tableau は段落の区切りに "Æ" + 改行を使う
_PARAGRAPH_MARK = "Æ"


def parse_text_styles(root: ET.Element) -> tuple[TextStyle, ...]:
    styles: list[TextStyle] = []
    styles.extend(_format_styles(root.find("style"), OWNER_WORKBOOK, ""))
    for worksheet in root.findall("worksheets/worksheet"):
        name = worksheet.get("name", "")
        styles.extend(_worksheet_styles(worksheet, name))
    for dashboard in root.findall("dashboards/dashboard"):
        name = dashboard.get("name", "")
        styles.extend(_dashboard_styles(dashboard, name))
    return tuple(styles)


def _worksheet_styles(worksheet: ET.Element, name: str) -> list[TextStyle]:
    styles: list[TextStyle] = []
    sheet_background = _rule_background(worksheet.find("table/style"), "table")
    title_background = _rule_background(worksheet.find("table/style"), "title") or sheet_background
    title = worksheet.find("layout-options/title/formatted-text")
    if title is not None:
        styles.append(_text_style(title, TEXT_ROLE_WORKSHEET_TITLE, OWNER_WORKSHEET, name,
                                  first_line=True, background=title_background))
    caption = worksheet.find("layout-options/caption/formatted-text")
    if caption is not None:
        styles.append(_text_style(caption, TEXT_ROLE_CAPTION, OWNER_WORKSHEET, name,
                                  background=sheet_background))
    for container, role in (
        ("customized-tooltip", TEXT_ROLE_TOOLTIP),
        ("customized-label", TEXT_ROLE_MARK_LABEL),
        ("annotation", TEXT_ROLE_ANNOTATION),
    ):
        for element in worksheet.iter(container):
            text = element.find("formatted-text")
            if text is not None:
                # ツールヒントの背景は白 (指定できない)。ラベル・注釈はシートの背景に重なる
                background = "" if role == TEXT_ROLE_TOOLTIP else sheet_background
                styles.append(_text_style(text, role, OWNER_WORKSHEET, name, background=background))
    for style in worksheet.iter("style"):
        styles.extend(_format_styles(style, OWNER_WORKSHEET, name, sheet_background))
    return [s for s in styles if _has_font_info(s)]


def _dashboard_styles(dashboard: ET.Element, name: str) -> list[TextStyle]:
    styles: list[TextStyle] = []
    style = dashboard.find("style")
    dashboard_background = _rule_background(style, "table")
    title = dashboard.find("layout-options/title/formatted-text")
    if title is not None:
        styles.append(_text_style(title, TEXT_ROLE_DASHBOARD_TITLE, OWNER_DASHBOARD, name,
                                  first_line=True, background=dashboard_background))
    # デバイスレイアウト (<devicelayouts>) は既定レイアウトの複製なので数えない
    zones = dashboard.find("zones")
    if zones is not None:
        backgrounds = _zone_backgrounds(style)
        for zone, ancestors in _walk_zones(zones, ()):
            text = zone.find("formatted-text")
            if text is not None:
                # 背景は、そのゾーンか、外側のコンテナーに付いた色 (なければダッシュボードの背景)
                background = next(
                    (backgrounds[z] for z in (zone.get("id", ""), *reversed(ancestors)) if z in backgrounds),
                    dashboard_background,
                )
                styles.append(_text_style(text, TEXT_ROLE_DASHBOARD_TEXT, OWNER_DASHBOARD, name,
                                          background=background))
    styles.extend(_format_styles(style, OWNER_DASHBOARD, name, dashboard_background))
    return [s for s in styles if _has_font_info(s)]


def _has_font_info(style: TextStyle) -> bool:
    return style.font_size is not None or bool(style.font_names) or any(color for color, _, _ in style.runs)


def _walk_zones(element: ET.Element, ancestors: tuple[str, ...]):
    for zone in element.findall("zone"):
        yield zone, ancestors
        yield from _walk_zones(zone, (*ancestors, zone.get("id", "")))


def _zone_backgrounds(style: ET.Element | None) -> dict[str, str]:
    """ダッシュボードのゾーン ID → 背景色 (<style-rule element='dash-container'> の id='dash-zone_<ID>')。"""
    result: dict[str, str] = {}
    if style is None:
        return result
    for rule in style.findall("style-rule"):
        if rule.get("element") != "dash-container":
            continue
        for format_element in rule.findall("format"):
            zone_id = (format_element.get("id") or "").removeprefix("dash-zone_")
            color = _opaque(format_element.get("value"))
            if format_element.get("attr") == "background-color" and zone_id and color:
                result[zone_id] = color
    return result


def _rule_background(style: ET.Element | None, element: str) -> str:
    """書式ルール element の背景色 (不透明のときだけ)。"""
    if style is None:
        return ""
    for rule in style.findall("style-rule"):
        if rule.get("element") != element:
            continue
        for format_element in rule.findall("format"):
            if format_element.get("attr") == "background-color" and not format_element.get("id"):
                color = _opaque(format_element.get("value"))
                if color:
                    return color
    return ""


def _opaque(value: str | None) -> str:
    """不透明な色なら '#rrggbb' (小文字)、それ以外 (透明・色でない値) は空。"""
    return (value or "").strip().lower()[:7] if parse_hex(value or "") is not None else ""


def _text_style(
    formatted_text: ET.Element,
    role: str,
    owner_kind: str,
    owner: str,
    first_line: bool = False,
    background: str = "",
) -> TextStyle:
    runs = [
        (run, _visible_text(run.text or ""))
        for run in formatted_text.findall("run")
    ]
    looks: list[tuple[str, float | None, bool]] = []
    for run, text in runs:
        look = (_opaque(run.get("fontcolor")), _to_size(run.get("fontsize")), run.get("bold") == "true")
        if text and look not in looks:
            looks.append(look)
    names: list[str] = []
    for run, text in runs:
        font_name = (run.get("fontname") or "").strip()
        if text and font_name and font_name not in names:
            names.append(font_name)
    size = _first_line_size(runs) if first_line else _dominant_size(runs)
    return TextStyle(
        role=role,
        owner_kind=owner_kind,
        owner=owner,
        source=SOURCE_TEXT,
        font_size=size,
        font_names=tuple(names),
        runs=tuple(looks),
        background=background,
    )


def _visible_text(text: str) -> str:
    return text.replace(_PARAGRAPH_MARK, "").strip()


def _first_line_size(runs: list[tuple[ET.Element, str]]) -> float | None:
    """見出し (文字のある最初の run) のサイズ。副題など 2 行目以降は見ない。"""
    for run, text in runs:
        if text:
            return _to_size(run.get("fontsize"))
    return None


def _dominant_size(runs: list[tuple[ET.Element, str]]) -> float | None:
    """文字数が最も多いサイズ (同数なら先に出たもの)。"""
    weights: Counter[float] = Counter()
    order: list[float] = []
    for run, text in runs:
        size = _to_size(run.get("fontsize"))
        if size is None or not text:
            continue
        if size not in weights:
            order.append(size)
        weights[size] += len(text)
    if not weights:
        return None
    best = max(weights.values())
    return next(size for size in order if weights[size] == best)


def _format_styles(
    style: ET.Element | None, owner_kind: str, owner: str, background: str = ""
) -> list[TextStyle]:
    if style is None:
        return []
    styles: list[TextStyle] = []
    for rule in style.findall("style-rule"):
        size: float | None = None
        names: list[str] = []
        color = ""
        bold = False
        own_background = ""
        for format_element in rule.findall("format"):
            attr = format_element.get("attr", "")
            value = (format_element.get("value") or "").strip()
            if attr == "font-size" and size is None:
                size = _to_size(value)
            elif attr == "font-family" and value and value not in names:
                names.append(value)
            elif attr == "color" and not color and not format_element.get("field"):
                # 凡例のタイトルなどは attr='color' に文字列が入ることがあるので、色のときだけ
                color = _opaque(value)
            elif attr == "font-weight" and value == "bold":
                bold = True
            elif attr == "background-color" and not format_element.get("id"):
                own_background = _opaque(value)
        if size is None and not names and not color:
            continue
        styles.append(
            TextStyle(
                role=rule.get("element", ""),
                owner_kind=owner_kind,
                owner=owner,
                source=SOURCE_FORMAT,
                font_size=size,
                font_names=tuple(names),
                runs=((color, size, bold),) if color else (),
                background=own_background or background,
            )
        )
    return styles


def _to_size(value: str | None) -> float | None:
    if not value:
        return None
    try:
        size = float(value)
    except ValueError:
        return None
    return size if size > 0 else None
