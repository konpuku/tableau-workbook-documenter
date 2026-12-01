"""まとめて直せる指摘を、承認 1 回で直せる単位にまとめる (`twbdoc fix-plan`)。

Tableau Agent の twbdoc-ci スキルが、コメントのない計算式・命名規則・直書きの
数値を 1 件ずつではなくまとめて直すための入力。直し方そのもの (コメント案や
新しい名前) は書かず、対象の内部名・所属データソース・式などの事実だけを返す。
"""

from __future__ import annotations

from ..model import CalculatedField, Workbook
from .config import CheckConfig
from .naming_rules import KIND_DASHBOARD, KIND_PARAMETER, KIND_WORKSHEET, named_items
from .number_rules import compared_numbers
from .rules import Finding

SCHEMA_VERSION = 1
NAMING_RULES = ("naming-convention", "naming-kind-mismatch", "naming-whitespace")


def fix_plan(workbook: Workbook, findings: tuple[Finding, ...], config: CheckConfig) -> dict:
    """findings (除外・無効化を反映済みの run_checks の結果) からまとめ直しの計画を作る。"""
    calcs_by_display: dict[str, list[CalculatedField]] = {}
    for calc in workbook.calculated_fields:
        calcs_by_display.setdefault(calc.display_name, []).append(calc)
    ds_names = {ds.display_name: ds.name for ds in workbook.datasources}

    def calc_item(calc: CalculatedField, finding: Finding) -> dict:
        return {
            "kind": "calc",
            "name": calc.name,
            "display_name": calc.display_name,
            "datasource": calc.datasource,
            "datasource_name": ds_names.get(calc.datasource, calc.datasource),
            "formula": calc.formula,
            "raw_formula": calc.raw_formula,
            "finding_id": finding.id,
        }

    # --- コメントのない計算式
    comment_items: list[dict] = []
    for finding in findings:
        if finding.rule == "uncommented-complex-calc":
            for calc in calcs_by_display.get(finding.target, []):
                comment_items.append(calc_item(calc, finding))

    # --- 命名 (シート・ダッシュボード・計算フィールド・パラメーター)
    kinds: dict[str, str] = {}
    for kind, name in named_items(workbook):
        kinds.setdefault(name, kind)
    params = {p.display_name: p for p in workbook.parameters}
    naming_items: list[dict] = []
    for finding in findings:
        if finding.rule not in NAMING_RULES:
            continue
        kind = kinds.get(finding.target, "")
        item = {
            "kind": kind,
            "rule": finding.rule,
            "display_name": finding.target,
            "message": finding.message,
            "fix_hint": finding.fix_hint,
            "finding_id": finding.id,
        }
        if kind == KIND_PARAMETER and finding.target in params:
            item.update(name=params[finding.target].name, datasource_name="Parameters")
        elif kind not in (KIND_WORKSHEET, KIND_DASHBOARD):
            calcs = calcs_by_display.get(finding.target, [])
            if calcs:
                calc = calcs[0]
                item.update(
                    name=calc.name,
                    datasource=calc.datasource,
                    datasource_name=ds_names.get(calc.datasource, calc.datasource),
                )
        naming_items.append(item)

    # --- 直書きの数値 (同じ値ごと)
    flagged = {f.target: f for f in findings if f.rule == "magic-number"}
    by_value: dict[float, dict] = {}
    for calc in workbook.calculated_fields:
        finding = flagged.get(calc.display_name)
        if finding is None:
            continue
        seen: set[float] = set()
        for text, value in compared_numbers(calc.raw_formula):
            if config.magic_numbers.allowed(value) or value in seen:
                continue
            seen.add(value)
            group = by_value.setdefault(value, {"value": text, "calcs": [], "finding_ids": []})
            group["calcs"].append(calc_item(calc, finding))
            if finding.id not in group["finding_ids"]:
                group["finding_ids"].append(finding.id)
    magic_groups = sorted(by_value.values(), key=lambda g: (-len(g["calcs"]), g["value"]))

    return {
        "schema_version": SCHEMA_VERSION,
        "batches": {
            "comments": {
                "finding_ids": sorted({i["finding_id"] for i in comment_items}),
                "items": comment_items,
            },
            "naming": {
                "finding_ids": [i["finding_id"] for i in naming_items],
                "items": naming_items,
            },
            "magic_numbers": magic_groups,
        },
    }
