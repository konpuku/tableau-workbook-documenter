"""計算フィールドの分類と、セマンティックレイヤーへ昇格できるかの判定。

Tableau の計算には、データだけで決まるもの (行レベル・集計・FIXED の LOD 表現) と、
ビューの文脈 (表計算のレイアウト、INCLUDE / EXCLUDE が足し引きするビューの
ディメンション、パラメーターの入力、閲覧ユーザー) で値が変わるものがある。
後者は DWH などのセマンティックレイヤーに持っていっても同じ値にならないため、
昇格の候補から外し、理由 (blockers) を示す。

分類 (level) は次の 4 つで、ほかの計算への参照もたどって重いほうを採る:

- row: 行レベル (集計を含まない)
- aggregate: 集計 (SUM / COUNTD など)
- lod: LOD 表現 ({FIXED ...} など)
- table_calc: 表計算 (WINDOW_SUM / RANK / 表計算の設定など)
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .i18n import JA, Translator
from .model import CalculatedField, Workbook

LEVEL_ROW = "row"
LEVEL_AGGREGATE = "aggregate"
LEVEL_LOD = "lod"
LEVEL_TABLE_CALC = "table_calc"
LEVELS = (LEVEL_ROW, LEVEL_AGGREGATE, LEVEL_LOD, LEVEL_TABLE_CALC)
_RANK = {level: i for i, level in enumerate(LEVELS)}

LOD_EXPRESSION = re.compile(r"\{")
LOD_KEYWORD = re.compile(r"\{\s*(FIXED|INCLUDE|EXCLUDE)\b", re.IGNORECASE)
TABLE_FUNCTION = re.compile(
    r"\b(WINDOW_\w+|RUNNING_\w+|INDEX|RANK\w*|FIRST|LAST|LOOKUP|"
    r"PREVIOUS_VALUE|SIZE|TOTAL)\s*\(",
    re.IGNORECASE,
)
_AGGREGATE_FUNCTION = re.compile(
    r"\b(SUM|AVG|COUNT|COUNTD|MEDIAN|ATTR|STDEV|STDEVP|VAR|VARP|PERCENTILE|"
    r"COLLECT|CORR|COVAR|COVARP|MIN|MAX|RAWSQLAGG_\w+)\s*\(",
    re.IGNORECASE,
)
_USER_FUNCTION = re.compile(
    r"\b(USERNAME|FULLNAME|USERDOMAIN|ISMEMBEROF|ISUSERNAME|ISFULLNAME|"
    r"USERATTRIBUTE|USERATTRIBUTEINCLUDES)\s*\(",
    re.IGNORECASE,
)
_ANALYTICS_EXTENSION = re.compile(r"\b(SCRIPT_\w+|MODEL_\w+)\s*\(", re.IGNORECASE)
_RAWSQL = re.compile(r"\b(RAWSQL_\w+|RAWSQLAGG_\w+)\s*\(", re.IGNORECASE)

BLOCK_TABLE_CALC = "table_calc"
BLOCK_LOD_VIEW = "lod_view_dimensions"
BLOCK_PARAMETER = "parameter"
BLOCK_USER = "user_function"
BLOCK_ANALYTICS_EXTENSION = "analytics_extension"
BLOCK_RAWSQL = "rawsql"
BLOCK_UPSTREAM = "upstream"
NOTE_FIXED_FILTERS = "fixed_lod_filters"

_MESSAGES = {
    BLOCK_TABLE_CALC: (
        "表計算は、ビューのレイアウト (次を使用して計算) で値が変わる",
        "Table calculations depend on the view layout (Compute Using)",
    ),
    BLOCK_LOD_VIEW: (
        "INCLUDE / EXCLUDE の LOD 表現は、ビューのディメンションで値が変わる",
        "INCLUDE / EXCLUDE LOD expressions depend on the dimensions in the view",
    ),
    BLOCK_PARAMETER: (
        "パラメーター ({detail}) を参照しており、閲覧時の入力で値が変わる",
        "References a parameter ({detail}), so the value depends on viewer input",
    ),
    BLOCK_USER: (
        "ユーザー関数 ({detail}) を使っている。DWH 側の行レベルセキュリティとして設計する",
        "Uses a user function ({detail}); design it as row-level security in the warehouse",
    ),
    BLOCK_ANALYTICS_EXTENSION: (
        "分析の拡張機能 ({detail}) を使っている",
        "Uses an analytics extension ({detail})",
    ),
    BLOCK_RAWSQL: (
        "RAWSQL ({detail}) はデータベース固有の式のため、そのまま移せない",
        "RAWSQL ({detail}) is database-specific and cannot be moved as is",
    ),
    BLOCK_UPSTREAM: (
        "参照している計算 ({detail}) が昇格できない",
        "A referenced calculation ({detail}) cannot be promoted",
    ),
    NOTE_FIXED_FILTERS: (
        "FIXED の LOD 表現は、コンテキストフィルター以外のフィルターより先に計算される。"
        "同じ値になる条件を確かめる",
        "FIXED LOD expressions are computed before dimension filters (except context "
        "filters); confirm the conditions under which values match",
    ),
}


@dataclass(frozen=True)
class Reason:
    """昇格できない理由、または昇格するときの注意。"""

    code: str
    detail: str = ""

    def message(self, t: Translator = JA) -> str:
        ja, en = _MESSAGES.get(self.code, (self.code, self.code))
        return t(ja, en).replace("{detail}", self.detail)

    def to_dict(self, t: Translator = JA) -> dict:
        data = {"code": self.code, "message": self.message(t)}
        if self.detail:
            data["detail"] = self.detail
        return data


@dataclass(frozen=True)
class Classification:
    level: str
    blockers: tuple[Reason, ...] = ()
    notes: tuple[Reason, ...] = ()

    @property
    def promotable(self) -> bool:
        return not self.blockers

    def to_dict(self, t: Translator = JA) -> dict:
        return {
            "level": self.level,
            "promotable": self.promotable,
            "blockers": [r.to_dict(t) for r in self.blockers],
            "notes": [r.to_dict(t) for r in self.notes],
        }


def level_label(level: str, t: Translator = JA) -> str:
    labels = {
        LEVEL_ROW: ("行レベル", "Row level"),
        LEVEL_AGGREGATE: ("集計", "Aggregate"),
        LEVEL_LOD: ("LOD 表現", "LOD expression"),
        LEVEL_TABLE_CALC: ("表計算", "Table calculation"),
    }
    pair = labels.get(level)
    return t(*pair) if pair else level


def _stripped(formula: str) -> str:
    from .ci.rules import _strip_literals_and_comments

    return _strip_literals_and_comments(formula)


def _has_aggregate(formula: str) -> bool:
    """集計関数を含むか。MIN / MAX は引数が 2 つなら行レベルの比較なので除く。"""
    for match in _AGGREGATE_FUNCTION.finditer(formula):
        name = match.group(1).upper()
        if name not in ("MIN", "MAX") or not _has_top_level_comma(formula, match.end()):
            return True
    return False


def _has_top_level_comma(formula: str, start: int) -> bool:
    """formula[start:] が開きかっこの直後のとき、対応する閉じかっこまでに直下のカンマがあるか。"""
    depth = 0
    for ch in formula[start:]:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                return False
            depth -= 1
        elif ch == "," and depth == 0:
            return True
    return False


def _names(pattern: re.Pattern[str], formula: str) -> str:
    found: list[str] = []
    for match in pattern.finditer(formula):
        name = match.group(1).upper()
        if name not in found:
            found.append(name)
    return ", ".join(found)


def classify_own(calc: CalculatedField) -> Classification:
    """参照先をたどらずに、この計算の式と設定だけで分類する。"""
    formula = _stripped(calc.raw_formula or calc.formula)
    blockers: list[Reason] = []
    notes: list[Reason] = []
    if calc.table_calc is not None or TABLE_FUNCTION.search(formula):
        level = LEVEL_TABLE_CALC
        blockers.append(Reason(BLOCK_TABLE_CALC))
    elif LOD_EXPRESSION.search(formula):
        level = LEVEL_LOD
        keywords = {m.upper() for m in LOD_KEYWORD.findall(formula)}
        if keywords & {"INCLUDE", "EXCLUDE"}:
            blockers.append(Reason(BLOCK_LOD_VIEW))
        else:
            notes.append(Reason(NOTE_FIXED_FILTERS))
    elif _has_aggregate(formula):
        level = LEVEL_AGGREGATE
    else:
        level = LEVEL_ROW
    for code, pattern in (
        (BLOCK_USER, _USER_FUNCTION),
        (BLOCK_ANALYTICS_EXTENSION, _ANALYTICS_EXTENSION),
        (BLOCK_RAWSQL, _RAWSQL),
    ):
        names = _names(pattern, formula)
        if names:
            blockers.append(Reason(code, names))
    return Classification(level, tuple(blockers), tuple(notes))


def _last_part(name: str) -> str:
    """'[Parameters].[Parameter 1]' → '[Parameter 1]'。"""
    if "].[" in name:
        return "[" + name.rsplit("].[", 1)[1]
    return name


def classify_workbook(workbook: Workbook) -> dict[str, Classification]:
    """ワークブックの計算フィールドすべてを分類する (内部名 → 分類)。

    ほかの計算を参照していれば、その分類も合わせる: 分類は重いほう
    (行レベル < 集計 < LOD 表現 < 表計算) を採り、参照先が昇格できなければ
    この計算も昇格できない。
    """
    calcs = {calc.name: calc for calc in workbook.calculated_fields}
    parameters = {p.name: p.display_name for p in workbook.parameters}
    result: dict[str, Classification] = {}

    def visit(name: str, stack: tuple[str, ...]) -> Classification:
        if name in result:
            return result[name]
        calc = calcs[name]
        own = classify_own(calc)
        level = own.level
        blockers = list(own.blockers)
        notes = list(own.notes)
        for dep in calc.depends_on:
            key = _last_part(dep)
            if dep.startswith("[Parameters].") or key in parameters:
                reason = Reason(BLOCK_PARAMETER, parameters.get(key, key.strip("[]")))
                if reason not in blockers:
                    blockers.append(reason)
                continue
            if key not in calcs or key == name or key in stack:
                continue
            upstream = visit(key, stack + (name,))
            if _RANK[upstream.level] > _RANK[level]:
                level = upstream.level
            if not upstream.promotable:
                reason = Reason(BLOCK_UPSTREAM, calcs[key].display_name)
                if reason not in blockers:
                    blockers.append(reason)
            for note in upstream.notes:
                if note not in notes:
                    notes.append(note)
        classification = Classification(level, tuple(blockers), tuple(notes))
        result[name] = classification
        return classification

    for name in calcs:
        visit(name, ())
    return result
