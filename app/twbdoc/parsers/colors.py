"""ワークシートの色のエンコードの解析 (アクセシビリティの検査用)。

色に置いたフィールドは <table>/<panes>/<pane>/<encodings>/<color column=...> にある。
そのフィールドに割り当てた色は、次のどちらかの <style-rule element='mark'>/<encoding attr='color'> にある。

- ワークシート: <table>/<style> (field は '[データソース].[none:Region:nk]' 形式)
- データソース: <datasource>/<style> (field は '[none:Region:nk]' 形式。ワークブック全体の既定)

カテゴリー (type='palette') は <map to='#rrggbb'><bucket>"値"</bucket></map> の並び。
色を割り当てたり、パレットを選び直したりしたときだけ保存される (既定のままなら何もない)。
連続は type='interpolated' (palette=Tableau のパレット名) か、
type='custom-interpolated' (<color-palette> に色の並び)。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import replace

from ..model import COLOR_CATEGORICAL, COLOR_CONTINUOUS, ColorEncoding

_QUALIFIED = re.compile(r"^\[(.+?)\]\.(\[.+\])$")
_TOKEN = re.compile(r"\[[^\[\]]+\]")
_REF_SUFFIX = re.compile(r":\d+(?=\]|$)")
_ESCAPED = re.compile(r"\\(.)")
MEASURE_NAMES = ":Measure Names"
MULTIPLE_VALUES = "[Multiple Values]"


def parse_color_encodings(root: ET.Element) -> tuple[ColorEncoding, ...]:
    defaults = _datasource_encodings(root)
    result: list[ColorEncoding] = []
    for worksheet in root.findall("worksheets/worksheet"):
        result.extend(_worksheet_encodings(worksheet, defaults))
    return tuple(result)


def _datasource_encodings(root: ET.Element) -> dict[tuple[str, str], ET.Element]:
    """(データソース名, '[none:Region:nk]') → その色の <encoding>。"""
    result: dict[tuple[str, str], ET.Element] = {}
    for datasource in root.findall("datasources/datasource"):
        name = datasource.get("name", "")
        for encoding in _color_rules(datasource.find("style")):
            result.setdefault((name, encoding.get("field", "")), encoding)
    return result


def _color_rules(style: ET.Element | None) -> list[ET.Element]:
    if style is None:
        return []
    return [
        encoding
        for rule in style.findall("style-rule")
        if rule.get("element") == "mark"
        for encoding in rule.findall("encoding")
        if encoding.get("attr") == "color"
    ]


def _worksheet_encodings(
    worksheet: ET.Element, defaults: dict[tuple[str, str], ET.Element]
) -> list[ColorEncoding]:
    table = worksheet.find("table")
    if table is None:
        return []
    name = worksheet.get("name", "")
    colors: dict[str, list[str]] = {}
    shapes: set[str] = set()
    labels: set[str] = set()
    for pane in table.findall("panes/pane"):
        mark = pane.find("mark")
        mark_type = mark.get("class", "") if mark is not None else ""
        for encoding in pane.findall("encodings/*"):
            column = encoding.get("column", "")
            if not column:
                continue
            if encoding.tag == "color":
                types = colors.setdefault(column, [])
                if mark_type and mark_type not in types:
                    types.append(mark_type)
            elif encoding.tag == "shape":
                shapes.add(column)
            elif encoding.tag == "text":
                labels.add(column)
    shelves = (table.findtext("rows") or "") + " " + (table.findtext("cols") or "")
    own = {encoding.get("field", ""): encoding for encoding in _color_rules(table.find("style"))}
    result: list[ColorEncoding] = []
    for column, mark_types in colors.items():
        encoding = own.get(column)
        match = _QUALIFIED.match(column)
        if encoding is None and match is not None:
            encoding = defaults.get((match.group(1), match.group(2)))
        parsed = _encoding(name, column, encoding, tuple(mark_types),
                           has_shape=column in shapes, has_label=column in labels,
                           on_axis=_on_axis(column, shelves))
        if MEASURE_NAMES in column:
            parsed = replace(parsed, colors=_used_measures(parsed.colors, table))
        result.append(parsed)
    return result


def _used_measures(colors: tuple[tuple[str, str], ...], table: ET.Element) -> tuple[tuple[str, str], ...]:
    """メジャーネームの色のうち、このシートで使うメジャーのものだけ。

    データソースの割り当てには、ワークブックのどこかで色を付けたメジャーがすべて入っている。
    値は '[データソース].[avg:GDP:qk]' の形なので、末尾の参照がシートの中 (書式を除く) に出てくるものを残す。
    """
    used = "".join(ET.tostring(child, encoding="unicode") for child in table if child.tag != "style")
    kept = []
    for value, color in colors:
        tokens = _TOKEN.findall(value)
        # シートの中では '[sum:GDP:qk:3]' のように連番が付くことがあるので、閉じかっこの前までで探す
        if not tokens or tokens[-1][:-1] in used:
            kept.append((value, color))
    return tuple(kept)


def _on_axis(column: str, shelves: str) -> bool:
    if column in shelves:
        return True
    # メジャーネームを色に置き、複数のメジャーを行か列に並べたとき (メジャーごとに軸が分かれる)
    return MEASURE_NAMES in column and (MULTIPLE_VALUES in shelves or "+" in shelves)


def _encoding(
    worksheet: str,
    column: str,
    encoding: ET.Element | None,
    mark_types: tuple[str, ...],
    *,
    has_shape: bool,
    has_label: bool,
    on_axis: bool,
) -> ColorEncoding:
    kind_attr = encoding.get("type", "") if encoding is not None else ""
    if kind_attr == "palette":
        kind = COLOR_CATEGORICAL
    elif kind_attr in ("interpolated", "custom-interpolated"):
        kind = COLOR_CONTINUOUS
    else:
        # 色を割り当てていなければ、参照の末尾で決める (:qk は連続のメジャー)
        kind = COLOR_CONTINUOUS if column.endswith(":qk]") or column.endswith(MULTIPLE_VALUES) else COLOR_CATEGORICAL
    values: list[tuple[str, str]] = []
    if encoding is not None:
        for item in encoding.findall("map"):
            color = (item.get("to") or "").strip().lower()
            bucket = (item.findtext("bucket") or "").strip()
            if len(bucket) >= 2 and bucket[0] == bucket[-1] == '"':
                # 文字列の値は "..." で囲まれ、" や % などは \ でエスケープされている
                bucket = _ESCAPED.sub(r"\1", bucket[1:-1])
            if bucket.startswith("[") and "]" in bucket:
                # メジャーネームの値はフィールドの参照。Tableau が付ける連番 (':3]' や末尾の ':1') は外す
                bucket = _REF_SUFFIX.sub("", bucket)
            values.append((bucket, color))
        for color in encoding.findall("color-palette/color"):
            values.append(("", (color.text or "").strip().lower()))
    return ColorEncoding(
        worksheet=worksheet,
        field=column,
        kind=kind,
        palette=encoding.get("palette", "") if encoding is not None else "",
        colors=tuple(values),
        mark_types=mark_types,
        has_shape=has_shape,
        has_label=has_label,
        on_axis=on_axis,
    )
