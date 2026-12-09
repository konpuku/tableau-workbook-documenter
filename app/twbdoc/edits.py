"""計算フィールドの編集 (Live CI から使う)。

ワークブックの XML を書き換えて返す、決定的な関数だけを置く (生成 AI・通信なし)。
Tableau への適用・検査・元に戻すは live/editor.py が External Client API で行う。

- 式の先頭の解説コメント (`//` の行) を書く・書き換える
- 同じデータソースの中で式が同じ計算フィールドを 1 つに統合する
  (もう一方への参照を残す方に付け替え、もう一方を削除する)

どちらも、データソースの定義とワークシートの datasource-dependencies にある写しの両方を直す。
"""

from __future__ import annotations

import copy
import io
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from .catalog import Catalog, name_key
from .errors import TwbDocError
from .health import _normalize_formula
from .i18n import JA, Translator

MAX_COMMENT_CHARS = 2000
PARAMETERS_DATASOURCE = "Parameters"
# 統合のあと同じ親の中で名前が重なったら、後のものを消す要素
_DEDUPE_TAGS = ("column-instance", "folder-item")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class EditError(TwbDocError):
    """編集できない (対象が見つからない、統合できない条件など)。"""


@dataclass(frozen=True)
class CalcInfo:
    """編集の候補として画面に出す計算フィールド。"""

    datasource: str  # データソースの内部名
    datasource_caption: str
    name: str  # 内部名 ([Calculation_1] など)
    caption: str
    formula: str
    header_comment: str
    datatype: str = ""
    role: str = ""
    sheets: tuple[str, ...] = ()  # 使っているワークシート
    referenced_by: tuple[str, ...] = ()  # 参照している計算フィールドの内部名
    table_calc: str = ""  # <table-calc> の XML (比較用)

    @property
    def display_name(self) -> str:
        return self.caption or self.name.strip("[]")

    @property
    def usage(self) -> int:
        return len(self.sheets) + len(self.referenced_by)

    def to_dict(self) -> dict:
        return {
            "datasource": self.datasource,
            "datasource_caption": self.datasource_caption,
            "name": self.name,
            "caption": self.display_name,
            "formula": self.formula,
            "header_comment": self.header_comment,
            "sheets": list(self.sheets),
            "referenced_by": list(self.referenced_by),
        }


@dataclass(frozen=True)
class DuplicateGroup:
    """同じデータソースの中で式が同じ計算フィールドのまとまり。"""

    datasource: str
    datasource_caption: str
    members: tuple[CalcInfo, ...]
    suggested_keep: str
    blocked: str = ""  # 統合できない理由 (空なら統合できる)

    def to_dict(self) -> dict:
        return {
            "datasource": self.datasource,
            "datasource_caption": self.datasource_caption,
            "members": [m.to_dict() for m in self.members],
            "suggested_keep": self.suggested_keep,
            "blocked": self.blocked,
        }


@dataclass(frozen=True)
class EditResult:
    """書き換えた XML と、プレビューに出す要約。"""

    xml: bytes
    summary: dict = field(default_factory=dict)


# --- 読む -------------------------------------------------------------------------------


def parse(xml_bytes: bytes) -> tuple[ET.Element, dict[str, str]]:
    """XML を解析し、ルート要素と名前空間の接頭辞 (書き戻すときに同じ接頭辞を使う) を返す。"""
    if b"<!DOCTYPE" in xml_bytes[:8192] or b"<!ENTITY" in xml_bytes[:8192]:
        raise EditError("XML with DTD or entity definitions is not supported")
    namespaces: dict[str, str] = {}
    root = None
    try:
        for event, item in ET.iterparse(io.BytesIO(xml_bytes), events=("start-ns", "start")):
            if event == "start-ns":
                prefix, uri = item
                namespaces.setdefault(prefix, uri)
            elif root is None:
                root = item
        # iterparse を最後まで読むと木ができる
    except ET.ParseError as error:
        raise EditError(f"invalid XML: {error}") from error
    if root is None:
        raise EditError("empty XML")
    return root, namespaces


def serialize(root: ET.Element, namespaces: dict[str, str]) -> bytes:
    for prefix, uri in namespaces.items():
        if prefix and not re.fullmatch(r"ns\d+", prefix):
            ET.register_namespace(prefix, uri)
    xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    # 使われていない名前空間の宣言は ElementTree が落とすため、元の宣言をルートに戻す
    missing = [
        f' xmlns:{prefix}="{uri}"'.encode("utf-8")
        for prefix, uri in namespaces.items()
        if prefix and f"xmlns:{prefix}=".encode("utf-8") not in xml
    ]
    if missing:
        tag = f"<{root.tag}".encode("utf-8")
        start = xml.index(tag) + len(tag)
        xml = xml[:start] + b"".join(missing) + xml[start:]
    return xml


def header_comment(formula: str) -> str:
    """式の先頭に続く `//` の行を、`//` を除いて返す。"""
    lines = []
    for line in formula.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if not stripped.startswith("//"):
            break
        text = stripped[2:]
        lines.append(text[1:] if text.startswith(" ") else text)
    return "\n".join(lines)


def with_header_comment(formula: str, comment: str) -> str:
    """先頭の `//` の行を comment に置き換えた式を返す (comment が空なら取り除く)。"""
    newline = "\r\n" if "\r\n" in formula or "\n" not in formula else "\n"
    body = formula.replace("\r\n", "\n").split("\n")
    while body and body[0].strip().startswith("//"):
        body.pop(0)
    head = [f"// {line}".rstrip() for line in comment.split("\n")] if comment else []
    return newline.join(head + body)


def _datasources(root: ET.Element) -> list[ET.Element]:
    holder = root.find("datasources")
    return [] if holder is None else holder.findall("datasource")


def _calc_columns(datasource: ET.Element) -> list[tuple[ET.Element, ET.Element]]:
    pairs = []
    for column in datasource.findall("column"):
        calculation = column.find("calculation")
        if (
            calculation is not None
            and calculation.get("class", "tableau") == "tableau"
            and calculation.get("formula") is not None
        ):
            pairs.append((column, calculation))
    return pairs


def _dependencies(root: ET.Element, datasource: str) -> list[tuple[str, ET.Element]]:
    """ワークシートごとの datasource-dependencies (このデータソースのもの)。"""
    found = []
    for worksheet in root.iter("worksheet"):
        for dependencies in worksheet.iter("datasource-dependencies"):
            if dependencies.get("datasource") == datasource:
                found.append((worksheet.get("name", ""), dependencies))
    return found


def _refers_to(formula: str, name: str) -> bool:
    return name in formula


def list_calcs(root: ET.Element) -> list[CalcInfo]:
    """編集できる計算フィールドの一覧 (データソースの定義にあるもの)。"""
    result = []
    for datasource in _datasources(root):
        ds_name = datasource.get("name", "")
        if not ds_name or ds_name == PARAMETERS_DATASOURCE:
            continue
        pairs = _calc_columns(datasource)
        dependencies = _dependencies(root, ds_name)
        for column, calculation in pairs:
            name = column.get("name", "")
            formula = calculation.get("formula", "")
            table_calc = calculation.find("table-calc")
            sheets = tuple(dict.fromkeys(
                sheet for sheet, deps in dependencies
                if any(c.get("name") == name for c in deps.findall("column"))
            ))
            referenced_by = tuple(
                other.get("name", "")
                for other, other_calc in pairs
                if other is not column and _refers_to(other_calc.get("formula", ""), name)
            )
            result.append(CalcInfo(
                datasource=ds_name,
                datasource_caption=datasource.get("caption") or ds_name,
                name=name,
                caption=column.get("caption", ""),
                formula=formula,
                header_comment=header_comment(formula),
                datatype=column.get("datatype", ""),
                role=column.get("role", ""),
                sheets=sheets,
                referenced_by=referenced_by,
                table_calc="" if table_calc is None else ET.tostring(table_calc, encoding="unicode"),
            ))
    return result


def _find_calc(root: ET.Element, datasource: str, name: str, t: Translator) -> CalcInfo:
    for calc in list_calcs(root):
        if calc.datasource == datasource and calc.name == name:
            return calc
    raise EditError(t(
        f"計算フィールドが見つかりません: {name}",
        f"Calculated field not found: {name}",
    ))


# --- 解説コメント -------------------------------------------------------------------------


def clean_comment(comment: str, t: Translator = JA) -> str:
    text = comment.replace("\r\n", "\n").replace("\r", "\n").strip()
    if _CONTROL.search(text):
        raise EditError(t("コメントに制御文字が含まれています。", "The comment contains control characters."))
    if len(text) > MAX_COMMENT_CHARS:
        raise EditError(t(
            f"コメントは {MAX_COMMENT_CHARS} 文字までです。",
            f"The comment must be {MAX_COMMENT_CHARS} characters or fewer.",
        ))
    return "\n".join(line.rstrip() for line in text.split("\n"))


def set_comment(
    xml_bytes: bytes, datasource: str, name: str, comment: str, t: Translator = JA
) -> EditResult:
    """計算フィールドの式の先頭の解説コメントを comment にする。"""
    comment = clean_comment(comment, t)
    root, namespaces = parse(xml_bytes)
    calc = _find_calc(root, datasource, name, t)
    after = with_header_comment(calc.formula, comment)
    if after == calc.formula:
        raise EditError(t("コメントは変わっていません。", "The comment is unchanged."))
    places = 0
    holders = [ds for ds in _datasources(root) if ds.get("name") == datasource]
    holders += [deps for _, deps in _dependencies(root, datasource)]
    for holder in holders:
        for column in holder.findall("column"):
            calculation = column.find("calculation")
            if column.get("name") == name and calculation is not None and calculation.get("formula") is not None:
                calculation.set("formula", with_header_comment(calculation.get("formula", ""), comment))
                places += 1
    return EditResult(
        xml=serialize(root, namespaces),
        summary={
            "kind": "comment",
            "datasource": calc.datasource_caption,
            "target": calc.display_name,
            "name": calc.name,
            "before": calc.formula,
            "after": after,
            "places": places,
        },
    )


# --- 重複の統合 -----------------------------------------------------------------------------


def duplicate_groups(
    root: ET.Element, catalog: Catalog | None = None, t: Translator = JA
) -> list[DuplicateGroup]:
    """同じデータソースの中で、式が同じ計算フィールドのまとまり (健康診断の「重複した計算式」と同じ基準)。"""
    calcs = list_calcs(root)
    groups: dict[tuple[str, str], list[CalcInfo]] = {}
    for calc in calcs:
        normalized = _normalize_formula(calc.formula)
        if normalized:
            groups.setdefault((calc.datasource, normalized), []).append(calc)
    certified = set()
    if catalog is not None:
        certified = {
            name_key(n) for entry in catalog.entries if entry.status == "certified" for n in entry.names()
        }
    result = []
    for (datasource, _), members in groups.items():
        if len(members) < 2:
            continue
        in_catalog = [m for m in members if name_key(m.display_name) in certified]
        keep = (in_catalog or sorted(members, key=lambda m: -m.usage))[0]
        result.append(DuplicateGroup(
            datasource=datasource,
            datasource_caption=members[0].datasource_caption,
            members=tuple(members),
            suggested_keep=keep.name,
            blocked=_merge_blocker(root, members, t),
        ))
    return result


def _inner(name: str) -> str:
    return name[1:-1] if name.startswith("[") and name.endswith("]") else name


def _merge_blocker(root: ET.Element, members: list[CalcInfo], t: Translator) -> str:
    first = members[0]
    if any(m.datatype != first.datatype or m.role != first.role for m in members):
        return t("データ型または役割 (ディメンション・メジャー) が違います。",
                 "The data type or role (dimension / measure) differs.")
    if any(m.table_calc != first.table_calc for m in members):
        return t("表計算の設定 (次を使用して計算など) が違います。",
                 "The table calculation settings (such as Compute Using) differ.")
    for i, a in enumerate(members):
        for b in members[i + 1:]:
            both = set(a.sheets) & set(b.sheets)
            if both:
                return t(
                    f"同じワークシートで両方を使っています ({', '.join(sorted(both))})。"
                    "Tableau で片方に置き換えてから統合してください。",
                    f"Both are used on the same worksheet ({', '.join(sorted(both))}). "
                    "Replace one with the other in Tableau first.",
                )
    for m in members:
        inner = _inner(m.name)
        if len(inner) < 3:
            return t(f"内部名が短すぎるため安全に付け替えられません: {m.name}",
                     f"The internal name is too short to rename safely: {m.name}")
        owners = [
            ds.get("name") for ds in _datasources(root)
            if any(c.get("name") == m.name for c in ds.findall("column"))
        ]
        if len(owners) > 1:
            return t(f"ほかのデータソースにも同じ内部名のフィールドがあります: {m.name}",
                     f"Another data source has a field with the same internal name: {m.name}")
    return ""


def _rename_token(text: str, old: str, new: str) -> tuple[str, int]:
    """[old] と [deriv:old:type] の old だけを new にする。"""
    pattern = re.compile(r"(?<=[\[:])" + re.escape(old) + r"(?=[\]:])")
    return pattern.subn(new.replace("\\", "\\\\"), text)


def merge(
    xml_bytes: bytes,
    datasource: str,
    keep: str,
    drop: str,
    catalog: Catalog | None = None,
    t: Translator = JA,
) -> EditResult:
    """drop への参照をすべて keep に付け替え、drop を削除する。"""
    if keep == drop:
        raise EditError(t("残す方と消す方が同じです。", "The field to keep and the field to remove are the same."))
    root, namespaces = parse(xml_bytes)
    group = next(
        (g for g in duplicate_groups(root, catalog, t)
         if g.datasource == datasource and {keep, drop} <= {m.name for m in g.members}),
        None,
    )
    if group is None:
        raise EditError(t(
            "式が同じ計算フィールドとして見つかりません。ワークブックが変わった可能性があります。",
            "These fields no longer have the same formula. The workbook may have changed.",
        ))
    if group.blocked:
        raise EditError(group.blocked)
    captions = {c.name: c.display_name for c in list_calcs(root)}
    keep_calc = next(m for m in group.members if m.name == keep)
    drop_calc = next(m for m in group.members if m.name == drop)
    ds_element = next(ds for ds in _datasources(root) if ds.get("name") == datasource)
    keep_column = next(c for c in ds_element.findall("column") if c.get("name") == keep)
    drop_column = next(c for c in ds_element.findall("column") if c.get("name") == drop)

    # 1. データソースの定義から drop を消す
    ds_element.remove(drop_column)
    # 2. ワークシートの写し: drop の定義を keep の定義の写しに置き換える
    for _, deps in _dependencies(root, datasource):
        children = list(deps)
        for index, child in enumerate(children):
            if child.tag == "column" and child.get("name") == drop:
                deps.remove(child)
                deps.insert(index, copy.deepcopy(keep_column))
    # 3. 残りの参照 (式・column-instance・シェルフ・フィルター・アクションなど) を付け替える
    old, new = _inner(drop), _inner(keep)
    replaced = 0
    for element in root.iter():
        for key, value in list(element.attrib.items()):
            if old in value:
                value, count = _rename_token(value, old, new)
                element.set(key, value)
                replaced += count
        if element.text and old in element.text:
            element.text, count = _rename_token(element.text, old, new)
            replaced += count
        if element.tail and old in element.tail:
            element.tail, count = _rename_token(element.tail, old, new)
            replaced += count
    # 4. 付け替えで同じ名前になった column-instance などを 1 つにする
    for parent in root.iter():
        seen: set[tuple[str, str]] = set()
        for child in list(parent):
            if child.tag in _DEDUPE_TAGS and child.get("name"):
                key = (child.tag, child.get("name", ""))
                if key in seen:
                    parent.remove(child)
                else:
                    seen.add(key)
    return EditResult(
        xml=serialize(root, namespaces),
        summary={
            "kind": "merge",
            "datasource": group.datasource_caption,
            "keep": keep_calc.display_name,
            "keep_name": keep,
            "drop": drop_calc.display_name,
            "drop_name": drop,
            "formula": keep_calc.formula,
            "sheets": list(drop_calc.sheets),
            "calcs": [captions.get(n, n) for n in drop_calc.referenced_by],
            "references": replaced,
        },
    )
