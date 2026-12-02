"""台帳の認定済み指標を、セマンティックレイヤーの定義に書き出す (`catalog export`)。

最初の書き出し先は dbt の Semantic Layer (MetricFlow) の YAML
(`semantic_models` と `metrics`)。書き出した定義は、人が PR でレビューしてから
取り込む前提の雛形で、twbdoc は DWH に直接書き込まない。

Tableau の式から SQL への変換は、確実に同じ意味になる形だけに絞る:

- 単純な集計 `AGG(<行レベルの式>)` → simple 指標
  (AGG は SUM / AVG / MIN / MAX / COUNT / COUNTD / MEDIAN)
- 集計同士の割り算 `AGG(<式>) / AGG(<式>)` → ratio 指標
- 行レベルの式に使えるのは、フィールド参照・数値・四則演算・かっこだけ

それ以外 (関数・IF・LOD 表現・表計算など) は書き出さず、理由を示して人の手に委ねる。
ほかの製品 (Snowflake の semantic view など) を足すときは、同じ入力
(`exportable_metrics` の結果) から別の書き出し関数を作る。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from .catalog import KIND_METRIC, STATUS_CERTIFIED, Catalog, CatalogEntry
from .health import _BLOCK_COMMENT_PATTERN, _LINE_COMMENT_PATTERN
from .i18n import JA, Translator
from .model import CalculatedField
from .promotion import LEVEL_LOD, LEVEL_TABLE_CALC, classify_own, level_label

FORMAT_DBT = "dbt"
FORMATS = (FORMAT_DBT,)

_DBT_AGG = {
    "SUM": "sum",
    "AVG": "average",
    "MIN": "min",
    "MAX": "max",
    "COUNT": "count",
    "COUNTD": "count_distinct",
    "MEDIAN": "median",
}
_DBT_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
_PLAIN_COLUMN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_TOKEN = re.compile(r"\s*(?:(\[[^\[\]]+\](?:\.\[[^\[\]]+\])?)|(\d+(?:\.\d+)?)|([-+*/()]))")


@dataclass(frozen=True)
class Measure:
    name: str
    agg: str
    expr: str


@dataclass(frozen=True)
class Metric:
    entry: CatalogEntry
    kind: str  # "simple" / "ratio"
    measures: tuple[Measure, ...]


class Unsupported(ValueError):
    """変換できない式 (理由をメッセージに持つ)。"""


def _strip_comments(formula: str) -> str:
    return _LINE_COMMENT_PATTERN.sub(" ", _BLOCK_COMMENT_PATTERN.sub(" ", formula)).strip()


def column_sql(name: str, columns: dict[str, str]) -> str:
    """Tableau のフィールド名 → SQL の列。対応表に無ければ名前をそのまま (英数字以外は引用符付き)。"""
    if name in columns:
        return columns[name]
    if _PLAIN_COLUMN.match(name):
        return name
    return '"' + name.replace('"', '""') + '"'


def row_expression_sql(expr: str, columns: dict[str, str], t: Translator = JA) -> str:
    """フィールド参照・数値・四則演算・かっこだけの式を SQL にする。"""
    out: list[str] = []
    pos = 0
    depth = 0
    expr = expr.strip()
    while pos < len(expr):
        match = _TOKEN.match(expr, pos)
        if match is None or match.end() == pos:
            raise Unsupported(t(f"変換できない部分があります: {expr[pos:].strip()[:40]}",
                                f"cannot translate: {expr[pos:].strip()[:40]}"))
        field, number, op = match.groups()
        if field:
            last = field.rsplit("].[", 1)[-1].strip("[]")
            out.append(column_sql(last, columns))
        elif number:
            out.append(number)
        else:
            depth += {"(": 1, ")": -1}.get(op, 0)
            if depth < 0:
                raise Unsupported(t("かっこが対応していません", "unbalanced parentheses"))
            out.append(op)
        pos = match.end()
    if depth != 0 or not out:
        raise Unsupported(t("かっこが対応していません", "unbalanced parentheses"))
    sql = " ".join(out)
    return sql.replace("( ", "(").replace(" )", ")")


def _split_top_level(formula: str, op: str) -> list[str]:
    parts, depth, start = [], 0, 0
    in_field = False
    for i, ch in enumerate(formula):
        if ch == "[":
            in_field = True
        elif ch == "]":
            in_field = False
        elif in_field:
            continue
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == op and depth == 0:
            parts.append(formula[start:i])
            start = i + 1
    parts.append(formula[start:])
    return parts


def _aggregate(part: str, columns: dict[str, str], t: Translator) -> tuple[str, str]:
    """'SUM([売上])' → ('sum', '"売上"')。"""
    match = re.match(r"^\s*([A-Za-z]+)\s*\((.*)\)\s*$", part, re.DOTALL)
    if match is None:
        raise Unsupported(t(f"集計関数 1 つの形ではありません: {part.strip()[:40]}",
                            f"not a single aggregation: {part.strip()[:40]}"))
    func, inner = match.group(1).upper(), match.group(2)
    if func not in _DBT_AGG:
        raise Unsupported(t(f"対応していない関数です: {func}", f"unsupported function: {func}"))
    if len(_split_top_level(inner, ",")) != 1:
        raise Unsupported(t(f"引数が 2 つ以上あります: {func}", f"more than one argument: {func}"))
    # 外側のかっこが本当に対応しているか ('SUM([a]) + SUM([b])' のような形を除く)
    depth = 0
    for ch in _without_fields(inner):
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if depth < 0:
            raise Unsupported(t(f"集計関数 1 つの形ではありません: {part.strip()[:40]}",
                                f"not a single aggregation: {part.strip()[:40]}"))
    return _DBT_AGG[func], row_expression_sql(inner, columns, t)


def _without_fields(text: str) -> str:
    return re.sub(r"\[[^\[\]]*\]", "x", text)


def translate(entry: CatalogEntry, columns: dict[str, str], t: Translator = JA) -> Metric:
    """台帳の項目を dbt の指標に変換する。変換できなければ Unsupported。"""
    if entry.level in (LEVEL_LOD, LEVEL_TABLE_CALC):
        raise Unsupported(t(f"分類が {entry.level} のため書き出せません",
                            f"level {entry.level} cannot be exported"))
    formula = _strip_comments(entry.formula)
    if not formula:
        raise Unsupported(t("式がありません", "no formula"))
    own = classify_own(CalculatedField(name="", caption="", formula=formula, raw_formula=formula))
    if own.level in (LEVEL_LOD, LEVEL_TABLE_CALC) or own.blockers:
        reasons = "; ".join(r.message(t) for r in own.blockers)
        raise Unsupported(level_label(own.level, t) + (f": {reasons}" if reasons else ""))
    parts = _split_top_level(formula, "/")
    if len(parts) == 2 and all(re.match(r"^\s*[A-Za-z]+\s*\(", p) for p in parts):
        num = _aggregate(parts[0], columns, t)
        den = _aggregate(parts[1], columns, t)
        return Metric(entry, "ratio", (
            Measure(f"{entry.id}_numerator", *num),
            Measure(f"{entry.id}_denominator", *den),
        ))
    agg, expr = _aggregate(formula, columns, t)
    return Metric(entry, "simple", (Measure(f"{entry.id}_measure", agg, expr),))


def exportable_metrics(
    catalog: Catalog,
    columns: dict[str, str] | None = None,
    require_verified: bool = False,
    t: Translator = JA,
) -> tuple[list[Metric], list[dict]]:
    """認定済みの指標を変換する。戻り値は (変換できた指標, 書き出さなかった項目と理由)。"""
    columns = columns or {}
    metrics: list[Metric] = []
    skipped: list[dict] = []
    for entry in catalog.entries:
        if entry.kind != KIND_METRIC or entry.status != STATUS_CERTIFIED:
            continue
        if not _DBT_NAME.match(entry.id):
            skipped.append({"id": entry.id, "reason": t(
                "id が dbt の名前 (英小文字・数字・_) になっていません",
                "the id is not a valid dbt name (lowercase letters, digits, _)")})
            continue
        last = entry.last_verification
        if require_verified and (last is None or not last.matched):
            skipped.append({"id": entry.id, "reason": t(
                "数値の突き合わせで一致した記録がありません",
                "no matching value comparison has been recorded")})
            continue
        try:
            metrics.append(translate(entry, columns, t))
        except Unsupported as error:
            skipped.append({"id": entry.id, "reason": str(error)})
    return metrics, skipped


def _q(value: str) -> str:
    """YAML の文字列 (JSON の文字列は YAML としても正しい)。"""
    return json.dumps(value, ensure_ascii=False)


def to_dbt_yaml(
    metrics: list[Metric],
    model: str,
    time_dimension: str = "",
    t: Translator = JA,
) -> str:
    """dbt Semantic Layer の YAML (semantic_models + metrics) を作る。"""
    lines = [
        t("# twbdoc が twbdoc-catalog.json の認定済み指標から作成しました。",
          "# Generated by twbdoc from the certified metrics in twbdoc-catalog.json."),
        t("# PR でレビューしてから取り込んでください。twbdoc は DWH に書き込みません。",
          "# Review it in a pull request before merging. twbdoc never writes to the warehouse."),
        t("# expr の列名がモデルの列と合っているか確かめてください (--columns で対応表を渡せます)。",
          "# Check that the column names in expr match the model (use --columns for a mapping)."),
        "semantic_models:",
        f"  - name: {_q(model)}",
        f"    model: {_q(f'ref({model!r})')}",
    ]
    if time_dimension:
        lines += ["    defaults:", f"      agg_time_dimension: {_q(time_dimension)}"]
    else:
        lines.append(t("    # defaults.agg_time_dimension と entities / dimensions を足してください",
                       "    # add defaults.agg_time_dimension and entities / dimensions"))
    lines.append("    measures:" if metrics else "    measures: []")
    for metric in metrics:
        for measure in metric.measures:
            lines += [
                f"      - name: {_q(measure.name)}",
                f"        agg: {_q(measure.agg)}",
                f"        expr: {_q(measure.expr)}",
            ]
    lines.append("metrics:" if metrics else "metrics: []")
    for metric in metrics:
        entry = metric.entry
        lines += [f"  - name: {_q(entry.id)}", f"    label: {_q(entry.name)}"]
        if entry.definition:
            lines.append(f"    description: {_q(entry.definition)}")
        lines.append(f"    type: {_q(metric.kind)}")
        lines.append("    type_params:")
        if metric.kind == "ratio":
            lines += [
                f"      numerator: {_q(metric.measures[0].name)}",
                f"      denominator: {_q(metric.measures[1].name)}",
            ]
        else:
            lines.append(f"      measure: {_q(metric.measures[0].name)}")
        lines += [
            "    meta:",
            f"      twbdoc_id: {_q(entry.id)}",
            f"      tableau_formula: {_q(entry.formula)}",
        ]
        if entry.owner:
            lines.append(f"      owner: {_q(entry.owner)}")
        last = entry.last_verification
        if last is not None:
            lines += [
                f"      verified: {'true' if last.matched else 'false'}",
                f"      verified_on: {_q(last.date)}",
                f"      verified_condition: {_q(last.condition)}",
            ]
    return "\n".join(lines) + "\n"
