"""キャプションとダッシュボードの説明の書き込み (Live CI から使う。アクセシビリティ)。

ワークブックの XML を書き換えて返す、決定的な関数だけを置く (生成 AI・通信なし)。
文章は notes.json (Tableau Agent が下書きし、人が承認したもの) から来る。
Tableau への適用・検査・元に戻すは live/editor.py が External Client API で行う。

- set_sheet_caption: ワークシートのキャプションを書き、[キャプションを表示] をオンにする
- set_dashboard_text: ダッシュボードの説明のテキストを書く。最初のオブジェクト (タイトルなら、その次) が
  テキストならその文章を置き換え、なければ一番上 (タイトルの次) に高さを固定したテキストを足す

Tableau の書式付きテキストは <formatted-text><run>…</run></formatted-text> で、段落の区切りは
「Æ + 改行」だけの run。
"""

from __future__ import annotations

import math
import re
import unicodedata
import xml.etree.ElementTree as ET

from .edits import EditError, EditResult, parse, serialize
from .i18n import JA, Translator

MAX_TEXT_CHARS = 2000
PARAGRAPH_BREAK = "Æ\n"
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_LAYOUT_ZONE = re.compile(r"^(layout-|empty$|unknown$|blank$)")

# 足すテキストの高さ (px): 余白 + 1 行の高さ × 行数。1 文字の幅は全角 14px、半角 7px とみなす
TEXT_PADDING_PX = 16
LINE_HEIGHT_PX = 20
WIDE_CHAR_PX = 14
NARROW_CHAR_PX = 7
MIN_LINE_PX = 280
MAX_TEXT_HEIGHT_PX = 240
DEFAULT_DASHBOARD_PX = (1000, 800)
# キャプションのカードを新しく置くときの右の帯の幅 (px)
CAPTION_STRIP_SIZE = "160"


def clean_text(text: str, t: Translator = JA) -> str:
    """改行をそろえ、前後と行末の空白を除く。制御文字と長すぎる文章は受け付けない。"""
    value = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not value:
        raise EditError(t("文章が空です。", "The text is empty."))
    if _CONTROL.search(value):
        raise EditError(t("文章に制御文字が含まれています。", "The text contains control characters."))
    if len(value) > MAX_TEXT_CHARS:
        raise EditError(t(
            f"文章は {MAX_TEXT_CHARS} 文字までです。",
            f"The text must be {MAX_TEXT_CHARS} characters or fewer.",
        ))
    return "\n".join(line.rstrip() for line in value.split("\n"))


def formatted_text(element: ET.Element | None) -> str:
    """<formatted-text> の見えている文章 (段落は改行)。パーサーと同じ読み方。"""
    if element is None:
        return ""
    text = "".join(run.text or "" for run in element.findall("run"))
    return text.replace(PARAGRAPH_BREAK, "\n").strip()


def _write_runs(element: ET.Element, text: str) -> None:
    """<formatted-text> の run を text で置き換える。最初の文字の run の書式 (色・サイズなど) は残す。"""
    runs = element.findall("run")
    style = next(
        (dict(run.attrib) for run in runs if (run.text or "").replace(PARAGRAPH_BREAK, "").strip()),
        {},
    )
    for run in runs:
        element.remove(run)
    paragraphs = text.split("\n")
    for index, paragraph in enumerate(paragraphs):
        if index:
            ET.SubElement(element, "run", dict(style)).text = PARAGRAPH_BREAK
        ET.SubElement(element, "run", dict(style)).text = paragraph


def _child(parent: ET.Element, tag: str, index: int | None = None) -> ET.Element:
    found = parent.find(tag)
    if found is not None:
        return found
    element = ET.Element(tag)
    if index is None:
        parent.append(element)
    else:
        parent.insert(index, element)
    return element


def _named(parent: ET.Element | None, path: str, name: str) -> ET.Element | None:
    if parent is None:
        return None
    return next((e for e in parent.findall(path) if e.get("name") == name), None)


# --- キャプション -------------------------------------------------------------------------


def set_sheet_caption(xml_bytes: bytes, sheet: str, text: str, t: Translator = JA) -> EditResult:
    """ワークシートのキャプションを text にし、[キャプションを表示] をオンにする。"""
    text = clean_text(text, t)
    root, namespaces = parse(xml_bytes)
    worksheet = _named(root.find("worksheets"), "worksheet", sheet)
    if worksheet is None:
        raise EditError(t(f"ワークシートが見つかりません: {sheet}", f"Worksheet not found: {sheet}"))
    layout = _child(worksheet, "layout-options", 0)
    caption = layout.find("caption")
    if caption is None:
        # タイトルがあればその次に置く
        title = layout.find("title")
        caption = ET.Element("caption")
        layout.insert(list(layout).index(title) + 1 if title is not None else len(layout), caption)
    holder = _child(caption, "formatted-text")
    before = formatted_text(holder)

    window = next(
        (
            w for w in root.findall("windows/window")
            if w.get("class") == "worksheet" and w.get("name") == sheet
        ),
        None,
    )
    shown_before = window is not None and any(c.get("type") == "caption" for c in window.iter("card"))
    if before == text and (shown_before or window is None):
        raise EditError(t("キャプションは変わっていません。", "The caption is unchanged."))
    _write_runs(holder, text)
    if window is not None and not shown_before:
        _show_caption_card(window)
    return EditResult(
        xml=serialize(root, namespaces),
        summary={
            "kind": "caption",
            "target": sheet,
            "before": before,
            "after": text,
            "shown_before": shown_before,
            # ウィンドウが無い (非表示のシートなど) と、表示の設定は変えられない
            "shown_after": window is not None,
        },
    )


def _show_caption_card(window: ET.Element) -> None:
    """ウィンドウの右の帯にキャプションのカードを置く (Tableau の [キャプションを表示] と同じ)。"""
    cards = _child(window, "cards", 0)
    edge = next((e for e in cards.findall("edge") if e.get("name") == "right"), None)
    if edge is None:
        edge = ET.SubElement(cards, "edge", {"name": "right"})
    strips = edge.findall("strip")
    strip = strips[-1] if strips else ET.SubElement(edge, "strip", {"size": CAPTION_STRIP_SIZE})
    ET.SubElement(strip, "card", {"type": "caption"})


# --- ダッシュボードの説明 ---------------------------------------------------------------------


def _zone_type(zone: ET.Element) -> str:
    kind = zone.get("type-v2") or zone.get("type")
    if kind:
        return kind
    return "worksheet" if zone.get("name") else "unknown"


def _walk(element: ET.Element, parent: ET.Element):
    for zone in element.findall("zone"):
        yield zone, parent
        yield from _walk(zone, zone)


def set_dashboard_text(xml_bytes: bytes, dashboard: str, text: str, t: Translator = JA) -> EditResult:
    """ダッシュボードの説明のテキストを text にする (無ければ一番上に足す)。"""
    text = clean_text(text, t)
    root, namespaces = parse(xml_bytes)
    element = _named(root.find("dashboards"), "dashboard", dashboard)
    if element is None:
        raise EditError(t(f"ダッシュボードが見つかりません: {dashboard}", f"Dashboard not found: {dashboard}"))
    zones = element.find("zones")
    if zones is None:
        raise EditError(t("ダッシュボードにオブジェクトがありません。", "The dashboard has no objects."))
    objects = [(z, p) for z, p in _walk(zones, zones) if not _LAYOUT_ZONE.match(_zone_type(z))]
    start = 1 if objects and _zone_type(objects[0][0]) == "title" else 0
    target = objects[start][0] if len(objects) > start and _zone_type(objects[start][0]) == "text" else None

    inserted = target is None
    if target is None:
        target = _insert_text_zone(element, zones, text, objects[0] if start else None, t)
        before = ""
    else:
        before = formatted_text(target.find("formatted-text"))
        if before == text:
            raise EditError(t("説明は変わっていません。", "The description is unchanged."))
    _write_runs(_child(target, "formatted-text", 0), text)
    return EditResult(
        xml=serialize(root, namespaces),
        summary={
            "kind": "dashboard_text",
            "target": dashboard,
            "before": before,
            "after": text,
            "inserted": inserted,
            # スマホ用などのデバイスレイアウトは別に持っているため、ここでは変えない
            "device_layouts": element.find("devicelayouts") is not None,
        },
    )


def _insert_text_zone(
    dashboard: ET.Element,
    zones: ET.Element,
    text: str,
    title: tuple[ET.Element, ET.Element] | None,
    t: Translator,
) -> ET.Element:
    """一番上の縦のコンテナーの先頭 (タイトルがあればその次) にテキストのゾーンを足す。"""
    top = zones.find("zone")
    main = None
    if top is not None:
        main = top if _zone_type(top) == "layout-flow" else top.find("zone")
    if top is None or main is None or _zone_type(main) != "layout-flow":
        raise EditError(t(
            "このダッシュボードのレイアウトには自動で置けません。テキストオブジェクトを手で一番上に置いてください。",
            "The text cannot be placed automatically in this layout. Add a text object at the top by hand.",
        ))
    next_id = _next_id(dashboard)
    if main.get("param") != "vert":
        # 一番上が横並びなら、縦のコンテナーで包んで [説明, 元のコンテナー] にする
        wrapper = ET.Element("zone", {
            key: main.get(key, "0") for key in ("h", "w", "x", "y")
        })
        wrapper.set("id", str(next_id))
        wrapper.set("param", "vert")
        wrapper.set("type-v2", "layout-flow")
        next_id += 1
        parent = top if main is not top else zones
        position = list(parent).index(main)
        parent.remove(main)
        parent.insert(position, wrapper)
        wrapper.append(main)
        main = wrapper
    position = 0
    if title is not None and title[1] is main:
        position = list(main).index(title[0]) + 1
    height_px = _text_height_px(dashboard, main, text)
    zone = ET.Element("zone", {
        "h": str(_px_to_units(dashboard, height_px)),
        "id": str(next_id),
        "is-fixed": "true",
        "fixed-size": str(height_px),
        "type-v2": "text",
        "w": main.get("w", "100000"),
        "x": main.get("x", "0"),
        "y": _y_after(main, position),
    })
    main.insert(position, zone)
    return zone


def _next_id(dashboard: ET.Element) -> int:
    ids = [int(z.get("id", "0")) for z in dashboard.iter("zone") if (z.get("id") or "").isdigit()]
    return max(ids, default=0) + 1


def _dashboard_px(dashboard: ET.Element) -> tuple[int, int]:
    size = dashboard.find("size")
    width, height = DEFAULT_DASHBOARD_PX
    if size is not None:
        for key in ("maxwidth", "minwidth"):
            if (size.get(key) or "").isdigit():
                width = int(size.get(key))
                break
        for key in ("maxheight", "minheight"):
            if (size.get(key) or "").isdigit():
                height = int(size.get(key))
                break
    return width, height


def _text_height_px(dashboard: ET.Element, container: ET.Element, text: str) -> int:
    width_px = _dashboard_px(dashboard)[0] * int(container.get("w", "100000") or 100000) / 100000
    width_px = max(MIN_LINE_PX, width_px)
    lines = sum(max(1, math.ceil(_text_width_px(line) / width_px)) for line in text.split("\n"))
    return min(MAX_TEXT_HEIGHT_PX, TEXT_PADDING_PX + LINE_HEIGHT_PX * lines)


def _text_width_px(line: str) -> int:
    """1 行の文章の幅 (px) の目安。全角 (日本語など) は半角の 2 倍。"""
    return sum(
        WIDE_CHAR_PX if unicodedata.east_asian_width(char) in ("W", "F") else NARROW_CHAR_PX
        for char in line
    )


def _px_to_units(dashboard: ET.Element, px: int) -> int:
    """高さ (px) を、ゾーンの座標 (ダッシュボード全体 = 100000) に直す (近似。Tableau が置き直す)。"""
    return max(1, round(px * 100000 / _dashboard_px(dashboard)[1]))


def _y_after(container: ET.Element, position: int) -> str:
    children = list(container)
    if position == 0 or not children:
        return container.get("y", "0")
    previous = children[position - 1]
    try:
        return str(int(previous.get("y", "0")) + int(previous.get("h", "0")))
    except ValueError:
        return container.get("y", "0")
