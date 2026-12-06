"""計算フィールドのリネージュ (依存関係)。

- render_lineage_mermaid: 設計書の Mermaid 図
- lineage_graph: Live CI の依存関係タブ用のノードとエッジ (/api/lineage。図は画面が描く)

ノード形状: 長方形 = 計算フィールド / 六角形 = パラメーター / 丸角 = データソース列
エッジ: 参照元 --> 参照先 (データの流れる方向)
"""

from __future__ import annotations

import re
from typing import Iterable

from ..i18n import JA, Translator
from ..model import Workbook

LEGEND = (
    "凡例: 長方形 = 計算フィールド / 六角形 = パラメーター / 丸角 = データソースのフィールド",
    "Legend: rectangle = calculated field / hexagon = parameter / "
    "rounded = data source field",
)


def render_lineage_mermaid(
    workbook: Workbook,
    anchors: dict[str, str] | None = None,
    t: Translator = JA,
) -> list[str]:
    """ワークブック全体の計算フィールド依存関係図の行リストを返す。

    anchors: 計算フィールド内部名 -> 詳細節のアンカー。渡された場合は
    Mermaid の click (対応ビューアのみ動作) と図直下のリンク一覧を併記する。
    """
    calc_names = {calc.name: calc.display_name for calc in workbook.calculated_fields}
    param_names = {
        parameter.name: parameter.display_name
        for parameter in workbook.parameters
    }
    field_names = {
        field.name: field.display_name
        for datasource in workbook.datasources
        for field in datasource.fields
        if not field.is_calculated
    }

    node_ids: dict[str, str] = {}
    node_lines: list[str] = []
    edge_lines: list[str] = []

    def ensure_node(internal_name: str) -> str:
        if internal_name in node_ids:
            return node_ids[internal_name]
        node_id = f"f{len(node_ids)}"
        node_ids[internal_name] = node_id
        node_lines.append(_node_line(node_id, internal_name))
        return node_id

    def _node_line(node_id: str, internal_name: str) -> str:
        if internal_name in calc_names:
            label = _escape(calc_names[internal_name])
            return f'    {node_id}["{label}"]'
        if internal_name in param_names:
            label = _escape(param_names[internal_name])
            return f'    {node_id}{{{{"{label}"}}}}'
        label = _escape(
            field_names.get(internal_name, internal_name.strip("[]"))
        )
        return f'    {node_id}(["{label}"])'

    for calc in workbook.calculated_fields:
        calc_id = ensure_node(calc.name)
        for dependency in calc.depends_on:
            dependency_id = ensure_node(dependency)
            edge_lines.append(f"    {dependency_id} --> {calc_id}")

    if not node_ids:
        return []
    formulas = {calc.name: calc.formula for calc in workbook.calculated_fields}
    click_lines: list[str] = []
    link_items: list[str] = []
    for internal_name, node_id in node_ids.items():
        anchor = (anchors or {}).get(internal_name)
        if not anchor:
            continue
        tooltip = _tooltip_text(
            calc_names.get(internal_name, internal_name),
            formulas.get(internal_name, ""),
            t,
        )
        click_lines.append(f'    click {node_id} "#{anchor}" "{tooltip}"')
        link_items.append(f"[{calc_names.get(internal_name, internal_name)}](#{anchor})")
    lines = (
        ["```mermaid", "graph LR"]
        + node_lines
        + edge_lines
        + click_lines
        + ["```", "", t(*LEGEND)]
    )
    if link_items:
        lines.extend(
            [
                "",
                t("各計算フィールドの詳細: ", "Details: ")
                + " / ".join(link_items),
                t(
                    "(対応ビューアでは図中のノードをクリックしても移動できます)",
                    "(In supported viewers you can also click a node "
                    "in the diagram.)",
                ),
            ]
        )
    return lines


KIND_CALC = "calc"
KIND_PARAMETER = "parameter"
KIND_FIELD = "field"
KIND_WORKSHEET = "worksheet"

_SEVERITY_RANK = {"error": 3, "warning": 2, "info": 1}


def lineage_graph(workbook: Workbook, findings: Iterable = ()) -> dict:
    """Live CI の依存関係タブ用に、フィールドのつながりをノードとエッジで返す。

    - ノード: 計算フィールド・パラメーター・データソースのフィールド・ワークシート
    - エッジ: [参照される側, 参照する側] (データの流れる方向)。ワークシートへのエッジは、
      そのシートが直接使うもの (使っている計算フィールドの参照先を除いたもの) から引く
    - severity: そのノードを対象にした検出のうち最も重いもの (無ければ "")

    findings は target と severity を持つもの (ci.rules.Finding) の並び。
    """
    calcs = {calc.name: calc for calc in workbook.calculated_fields}
    params = {parameter.name: parameter for parameter in workbook.parameters}
    fields = {
        field.name: field
        for datasource in workbook.datasources
        for field in datasource.fields
        if not field.is_calculated
    }
    severities = _severity_by_label(findings)

    nodes: dict[str, dict] = {}
    edges: list[list[str]] = []

    def node_id(name: str) -> str:
        if name in calcs:
            return "c:" + name
        if name in params:
            return "p:" + name
        return "f:" + name

    def ensure(name: str) -> str:
        key = node_id(name)
        if key in nodes:
            return key
        if name in calcs:
            calc = calcs[name]
            nodes[key] = _node(key, name, calc.display_name, KIND_CALC, severities,
                               formula=calc.formula, datasource=calc.datasource,
                               role=calc.role, datatype=calc.datatype)
        elif name in params:
            parameter = params[name]
            nodes[key] = _node(key, name, parameter.display_name, KIND_PARAMETER, severities,
                               datatype=parameter.datatype)
        else:
            field = fields.get(name)
            label = field.display_name if field else name.strip("[]")
            nodes[key] = _node(key, name, label, KIND_FIELD, severities,
                               role=field.role if field else "",
                               datatype=field.datatype if field else "")
        return key

    for calc in workbook.calculated_fields:
        target = ensure(calc.name)
        for dependency in calc.depends_on:
            edges.append([ensure(dependency), target])
    for parameter in workbook.parameters:
        ensure(parameter.name)

    for sheet in workbook.worksheets:
        used = [name for name in sheet.used_columns if name in calcs or name in params or name in fields]
        if not used:
            continue
        # 使っている計算フィールドの参照先は、計算フィールド経由で使われているだけなので除く
        indirect = {dep for name in used if name in calcs for dep in _all_dependencies(name, calcs)}
        direct = [name for name in used if name not in indirect]
        if not direct:
            continue
        key = "w:" + sheet.name
        nodes[key] = _node(key, sheet.name, sheet.name, KIND_WORKSHEET, severities)
        for name in direct:
            edges.append([ensure(name), key])

    unique_edges = list(dict.fromkeys(tuple(edge) for edge in edges))
    return {"nodes": list(nodes.values()), "edges": [list(edge) for edge in unique_edges]}


def _node(key: str, name: str, label: str, kind: str, severities: dict[str, str], **extra: str) -> dict:
    node = {
        "id": key, "name": name, "label": label, "kind": kind,
        "formula": "", "datasource": "", "role": "", "datatype": "",
        "severity": "" if kind == KIND_FIELD else severities.get(label, ""),
    }
    node.update(extra)
    return node


def _severity_by_label(findings: Iterable) -> dict[str, str]:
    """検出の対象名 → 最も重い重要度。「A, B」のように複数を並べた対象は分けて数える。"""
    result: dict[str, str] = {}
    for finding in findings:
        target = str(getattr(finding, "target", ""))
        severity = str(getattr(finding, "severity", ""))
        for label in {target, *(part.strip() for part in target.split(", "))}:
            if label and _SEVERITY_RANK.get(severity, 0) > _SEVERITY_RANK.get(result.get(label, ""), 0):
                result[label] = severity
    return result


def _all_dependencies(name: str, calcs: dict) -> set[str]:
    """計算フィールドがたどって参照するものすべて (循環しても止まる)。"""
    seen: set[str] = set()
    stack = list(calcs[name].depends_on)
    while stack:
        current = stack.pop()
        if current in seen or current == name:
            continue
        seen.add(current)
        if current in calcs:
            stack.extend(calcs[current].depends_on)
    return seen


def _escape(label: str) -> str:
    return label.replace('"', "#quot;")


# ツールチップに表示する計算式の最大文字数 (超過分は省略)
_TOOLTIP_FORMULA_LIMIT = 160

_BLOCK_COMMENT_PATTERN = re.compile(r"/\*.*?\*/", re.DOTALL)
_LINE_COMMENT_PATTERN = re.compile(r"//[^\r\n]*")


def _tooltip_text(
    display_name: str, formula: str, t: Translator = JA
) -> str:
    """マウスオーバー時のツールチップ文字列 (フィールド名: 計算式)。

    ツールチップは改行を表示できないため、コメントを除いて 1 行に平坦化する。
    """
    without_comments = _LINE_COMMENT_PATTERN.sub(
        " ", _BLOCK_COMMENT_PATTERN.sub(" ", formula)
    )
    flattened = " ".join(without_comments.split())
    if len(flattened) > _TOOLTIP_FORMULA_LIMIT:
        flattened = flattened[: _TOOLTIP_FORMULA_LIMIT - 1] + "…"
    if not flattened:
        return _escape(t(f"{display_name} の詳細へ", f"Go to {display_name}"))
    return _escape(f"{display_name}: {flattened}")
