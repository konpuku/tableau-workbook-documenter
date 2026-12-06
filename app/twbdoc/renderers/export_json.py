"""ワークブックの構造を機械向けの JSON (dict) にまとめる (`twbdoc export`)。

Tableau Agent などが「この項目はどこで使われているか」「この計算式は何に
依存しているか」に答えるための入力。設計書 (Markdown) と違い、内部名と
表示名を併記し、使用箇所・依存関係を計算済みで持たせる。

形を変えたら SCHEMA_VERSION を上げ、tests/test_export.py を更新する。
キーは英語、値はワークブックの生の値 (表示名・式など) で、言語による違いは
フィルター対象の集計名 (例: 「売上 (合計)」) だけ。
"""

from __future__ import annotations

from ..fieldref import humanize_field_ref
from ..i18n import JA, Translator
from ..model import (
    CalculatedField,
    ColorEncoding,
    Dashboard,
    DashboardAction,
    Datasource,
    TableCalc,
    Workbook,
    WorksheetFilter,
)
from ..parsers.dashboards import description_zone, reading_order
from ..promotion import Classification, classify_workbook
from .markdown import build_caption_map

SCHEMA_VERSION = 1

KIND_CALC = "calculated_field"
KIND_PARAMETER = "parameter"
KIND_FIELD = "field"
KIND_UNKNOWN = "unknown"


def build_export(
    workbook: Workbook,
    t: Translator = JA,
    source: str = "file",
    tool_version: str = "",
) -> dict:
    """Workbook を export 用の dict に変換する (json.dumps でそのまま出せる)。"""
    index = _Index(workbook)
    classes = classify_workbook(workbook)
    caption_map = build_caption_map(workbook)
    return {
        "schema_version": SCHEMA_VERSION,
        "tool": {"name": "twbdoc", "version": tool_version},
        "workbook": {
            "source_file": workbook.meta.source_file,
            "source": source,
            "version": workbook.meta.version,
            "source_build": workbook.meta.source_build,
        },
        "summary": {
            "datasources": len(workbook.datasources),
            "calculated_fields": len(workbook.calculated_fields),
            "parameters": len(workbook.parameters),
            "worksheets": len(workbook.worksheets),
            "dashboards": len(workbook.dashboards),
            "actions": len(workbook.actions),
        },
        "datasources": [
            _datasource(ds, index, caption_map, t) for ds in workbook.datasources
        ],
        "calculated_fields": [
            _calculated_field(calc, index, classes[calc.name], t)
            for calc in workbook.calculated_fields
        ],
        "parameters": [
            {
                "name": p.name,
                "display_name": p.display_name,
                "datatype": p.datatype,
                "current_value": p.current_value,
                "domain_type": p.domain_type,
                "range": {
                    "min": p.range_min,
                    "max": p.range_max,
                    "step": p.granularity,
                },
                "members": [{"value": m.value, "alias": m.alias} for m in p.members],
                "used_in_worksheets": index.worksheets_using(p.name),
                "referenced_by": index.referenced_by(p.name),
            }
            for p in workbook.parameters
        ],
        "worksheets": [
            {
                "name": sheet.name,
                "title": sheet.title,
                "datasources": list(sheet.datasources),
                "dashboards": list(sheet.dashboards),
                "fields": [index.ref(name) for name in sheet.used_columns],
                "filters": [_filter(f, caption_map, t) for f in sheet.filters],
                "caption": sheet.caption,
                "caption_shown": sheet.caption_shown,
                # 色に置いたフィールドと色 (アクセシビリティの提案の材料。parsers/colors.py)
                "color_encodings": [
                    _color_encoding(encoding, caption_map, t)
                    for encoding in workbook.color_encodings
                    if encoding.worksheet == sheet.name
                ],
            }
            for sheet in workbook.worksheets
        ],
        "dashboards": [
            {
                "name": dash.name,
                "worksheets": [
                    s.name for s in workbook.worksheets if dash.name in s.dashboards
                ],
                "size": {
                    "mode": dash.size.sizing_mode,
                    "min_width": dash.size.minwidth,
                    "min_height": dash.size.minheight,
                    "max_width": dash.size.maxwidth,
                    "max_height": dash.size.maxheight,
                },
                # 先頭の説明のテキスト (無ければ空)。Live CI の編集で書き換える対象
                "description": _description(dash),
                # スクリーンリーダーの読み上げ順に並べたオブジェクト (アクセシビリティの説明の材料)
                "objects": _objects(dash, caption_map, t),
            }
            for dash in workbook.dashboards
        ],
        "shared_filters": [
            _filter(f, caption_map, t) for f in workbook.shared_filters
        ],
        "actions": [_action(a) for a in workbook.actions],
    }


def _description(dashboard: Dashboard) -> str:
    zone = description_zone(dashboard)
    return zone.text if zone is not None else ""


def _objects(dashboard: Dashboard, caption_map: dict[str, str], t: Translator) -> list[dict]:
    objects = []
    for zone in reading_order(dashboard):
        item: dict = {"type": zone.zone_type}
        if zone.name:
            item["name"] = zone.name
        if zone.param:
            item["field"] = humanize_field_ref(zone.param, caption_map, t)
        if zone.mode:
            item["mode"] = zone.mode
        if zone.text:
            item["text"] = zone.text
        objects.append(item)
    return objects


def _color_encoding(encoding: ColorEncoding, caption_map: dict[str, str], t: Translator) -> dict:
    def value_label(value: str) -> str:
        return humanize_field_ref(value, caption_map, t) if value.startswith("[") and value.endswith("]") else value

    return {
        "field": encoding.field,
        "display_name": humanize_field_ref(encoding.field, caption_map, t),
        "kind": encoding.kind,
        "palette": encoding.palette,
        "colors": [{"value": value_label(value), "color": color} for value, color in encoding.colors],
        "mark_types": list(encoding.mark_types),
        "also_on_shape": encoding.has_shape,
        "also_on_label": encoding.has_label,
        "also_on_rows_or_columns": encoding.on_axis,
    }


class _Index:
    """内部名 → 種類・表示名と、使用箇所の逆引き。"""

    def __init__(self, workbook: Workbook) -> None:
        self.workbook = workbook
        self.calcs = {calc.name: calc for calc in workbook.calculated_fields}
        self.kinds: dict[str, tuple[str, str]] = {}
        for ds in workbook.datasources:
            for column in ds.metadata_columns:
                self.kinds.setdefault(f"[{column.name}]", (KIND_FIELD, column.name))
            for field in ds.fields:
                self.kinds[field.name] = (KIND_FIELD, field.display_name)
        for p in workbook.parameters:
            self.kinds[p.name] = (KIND_PARAMETER, p.display_name)
        for calc in workbook.calculated_fields:
            self.kinds[calc.name] = (KIND_CALC, calc.display_name)

    def ref(self, name: str) -> dict:
        kind, display = self.kinds.get(_last_part(name), (KIND_UNKNOWN, ""))
        return {
            "name": name,
            "display_name": display or _last_part(name).strip("[]"),
            "kind": kind,
        }

    def worksheets_using(self, name: str) -> list[str]:
        return [
            sheet.name
            for sheet in self.workbook.worksheets
            if name in sheet.used_columns
        ]

    def referenced_by(self, name: str) -> list[dict]:
        return [
            self.ref(calc.name)
            for calc in self.workbook.calculated_fields
            if name in {_last_part(d) for d in calc.depends_on}
        ]

    def all_dependencies(self, calc: CalculatedField) -> list[dict]:
        """計算フィールドがたどって依存する要素すべて (深さ優先・重複なし)。"""
        seen: list[str] = []
        stack = list(reversed(calc.depends_on))
        while stack:
            name = _last_part(stack.pop())
            if name in seen or name == calc.name:
                continue
            seen.append(name)
            upstream = self.calcs.get(name)
            if upstream is not None:
                stack.extend(reversed(upstream.depends_on))
        return [self.ref(name) for name in seen]


def _last_part(name: str) -> str:
    """'[Parameters].[Parameter 1]' → '[Parameter 1]'。"""
    if "].[" in name:
        return "[" + name.rsplit("].[", 1)[1]
    return name


def _datasource(
    ds: Datasource, index: _Index, caption_map: dict[str, str], t: Translator
) -> dict:
    hidden = {change.name for change in ds.field_changes if change.hidden}
    fields: list[dict] = []
    seen: set[str] = set()
    metadata_types = {f"[{c.name}]": c.datatype for c in ds.metadata_columns}
    metadata_tables = {f"[{c.name}]": c.table for c in ds.metadata_columns}
    for field in ds.fields:
        seen.add(field.name)
        fields.append(
            {
                "name": field.name,
                "display_name": field.display_name,
                "datatype": field.datatype or metadata_types.get(field.name, ""),
                "role": field.role,
                "table": metadata_tables.get(field.name, ""),
                "calculated": field.is_calculated,
                "hidden": field.name in hidden,
                "comment": field.comment,
                "aliases": [{"key": a.key, "value": a.value} for a in field.aliases],
                "used_in_worksheets": index.worksheets_using(field.name),
                "referenced_by": index.referenced_by(field.name),
            }
        )
    for column in ds.metadata_columns:
        name = f"[{column.name}]"
        if name in seen:
            continue
        seen.add(name)
        fields.append(
            {
                "name": name,
                "display_name": column.name,
                "datatype": column.datatype,
                "role": "",
                "table": column.table,
                "calculated": False,
                "hidden": name in hidden,
                "comment": "",
                "aliases": [],
                "used_in_worksheets": index.worksheets_using(name),
                "referenced_by": index.referenced_by(name),
            }
        )
    extract = ds.extract
    return {
        "name": ds.name,
        "display_name": ds.display_name,
        "connection_class": ds.connection_class,
        "connections": [
            {"name": c.name, "caption": c.caption, "class": c.conn_class, "source": c.source}
            for c in ds.connections
        ],
        "extract": None
        if extract is None
        else {"enabled": extract.enabled, "row_limit": extract.row_limit},
        "fields": fields,
        "filters": [_filter(f, caption_map, t) for f in ds.ds_filters],
    }


def _calculated_field(
    calc: CalculatedField, index: _Index, classification: Classification, t: Translator
) -> dict:
    used_in = index.worksheets_using(calc.name)
    referenced_by = index.referenced_by(calc.name)
    return {
        "name": calc.name,
        "display_name": calc.display_name,
        "datasource": calc.datasource,
        "datatype": calc.datatype,
        "role": calc.role,
        "calc_class": calc.calc_class,
        "formula": calc.formula,
        "raw_formula": calc.raw_formula,
        "comment": calc.comment,
        "inline_comments": list(calc.inline_comments),
        "table_calc": _table_calc(calc.table_calc),
        "depends_on": [index.ref(name) for name in calc.depends_on],
        "depends_on_all": index.all_dependencies(calc),
        "referenced_by": referenced_by,
        "used_in_worksheets": used_in,
        "unused": not used_in and not referenced_by,
        "promotion": classification.to_dict(t),
    }


def _table_calc(table_calc: TableCalc | None) -> dict | None:
    if table_calc is None:
        return None
    return {
        "ordering_type": table_calc.ordering_type,
        "calc_type": table_calc.calc_type,
        "order_fields": list(table_calc.order_fields),
        "extra": dict(table_calc.extra),
    }


def _filter(
    filter_: WorksheetFilter, caption_map: dict[str, str], t: Translator
) -> dict:
    return {
        "field": humanize_field_ref(filter_.column_ref, caption_map, t),
        "column_ref": filter_.column_ref,
        "class": filter_.filter_class,
        "context": filter_.is_context,
        "excluded": filter_.excluded,
        "all_members": filter_.all_members,
        "members": list(filter_.members),
        "min": filter_.min_value,
        "max": filter_.max_value,
        "expression": filter_.expression,
        "action": filter_.action,
    }


def _action(action: DashboardAction) -> dict:
    return {
        "name": action.name,
        "caption": action.caption,
        "kind": action.kind,
        "activation": action.activation,
        "source_dashboard": action.source_dashboard,
        "source_worksheet": action.source_worksheet,
        "excluded_sheets": list(action.excluded_sheets),
        "target": action.target,
        "fields": action.fields,
    }
