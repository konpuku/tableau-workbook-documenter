"""設計書の先頭に載せる「相談・引き継ぎ用のまとめ」(番号なしの章)。

ビジネスユーザーが、引き継ぎやアナリティクス部門への相談で最初に渡すための短いまとめ。
Teams・メール・問い合わせにそのまま貼れるプレーンテキストを、言語 `brief` のコードブロックに入れる。
HTML 版 (renderers/html.py) は、このブロックにコピーボタンと「接続先を含める」の切り替えを付ける。

- 引き継ぎ用: 目的・ダッシュボード・データ・フィルターとパラメーター・主な計算フィールド・注意点
- 相談用: 相談したいことなどを書く欄と、ワークブックの事実

接続先 (サーバー名・ファイル名) は必ず「接続先: 」で始まる独立した字下げ行にする (is_connection_line。HTML で隠すため)。
"""

from __future__ import annotations

import re
from pathlib import Path

from ..fieldref import humanize_field_ref
from ..health import SEVERITY_WARNING, HealthFinding
from ..i18n import JA, Translator
from ..model import Dashboard, Datasource, Workbook
from ..notes import SOURCE_HUMAN, Notes, is_stale
from ..parsers.dashboards import reading_order
from .datasources import connection_class_label, describe_extract

BRIEF_FENCE = "brief"
# HTML で「接続先を含める」を外したときに隠す行の書き出し (日英)
CONNECTION_LABEL = ("接続先", "Connection")

MAX_DASHBOARDS = 10
MAX_DATASOURCES = 10
MAX_NAMES = 12
MAX_CALCS = 10
MAX_WARNINGS = 5
MAX_CONSULT_WARNINGS = 3
MAX_TEXT = 120

ZONE_WORKSHEET = "worksheet"
ZONE_FILTER = "filter"
ZONE_PARAMETER = "paramctrl"

_BLOCK_COMMENT_PATTERN = re.compile(r"/\*.*?\*/", re.DOTALL)
_LINE_COMMENT_PATTERN = re.compile(r"//[^\r\n]*")


def is_connection_line(line: str) -> bool:
    """「接続先: …」の字下げ行か (HTML で「接続先を含める」を外したときに隠す行)。"""
    return line[:1] == " " and line.lstrip().startswith(tuple(f"{label}: " for label in CONNECTION_LABEL))


def render_brief(
    workbook: Workbook,
    findings: tuple[HealthFinding, ...],
    caption_map: dict[str, str],
    chapters: dict[str, int],
    t: Translator = JA,
    notes: Notes | None = None,
) -> list[str]:
    """番号なしの章「相談・引き継ぎ用のまとめ」の Markdown 行。

    chapters: あふれた項目の参照先の章番号 ("dashboards" / "datasources" / "calculations" / "health")。
    """
    lines = [
        "## " + t("相談・引き継ぎ用のまとめ", "Summary for Handover and Support Requests"),
        "",
        t(
            "引き継ぎやアナリティクス部門への相談で、最初に渡すためのまとめです。"
            "Teams・メール・問い合わせにそのまま貼れます。HTML 版では [コピー] と「接続先を含める」が使えます。",
            "A short summary to hand over first, for a handover or when asking the analytics team for help. "
            "Paste it as is into Teams, email or a support request. "
            "In the HTML version, use Copy and “Include connections”.",
        ),
        "",
        "### " + t("引き継ぎ用", "For a handover"),
        "",
        f"```{BRIEF_FENCE}",
        *handover_text(workbook, findings, caption_map, chapters, t, notes),
        "```",
        "",
        "### " + t("相談用", "For a support request"),
        "",
        t(
            "「(ここに書く)」を埋めてから送ってください。",
            "Fill in each “(write here)” before sending.",
        ),
        "",
        f"```{BRIEF_FENCE}",
        *consult_text(workbook, findings, chapters, t, notes),
        "```",
        "",
    ]
    return lines


# --- 引き継ぎ用 -----------------------------------------------------------------------


def handover_text(
    workbook: Workbook,
    findings: tuple[HealthFinding, ...],
    caption_map: dict[str, str],
    chapters: dict[str, int],
    t: Translator = JA,
    notes: Notes | None = None,
) -> list[str]:
    lines = [_workbook_line(workbook, t), _purpose_line(notes, t)]

    dashboards = workbook.dashboards
    lines.append(f"■ {t('ダッシュボード', 'Dashboards')} ({len(dashboards)})")
    for dashboard in dashboards[:MAX_DASHBOARDS]:
        lines.append(f"- {dashboard.name}: {_dashboard_summary(dashboard, notes, t)}")
    lines.extend(_more(len(dashboards) - MAX_DASHBOARDS, chapters.get("dashboards"), t))
    if not dashboards:
        lines.append("- " + t("(なし)", "(none)"))

    lines.append(f"■ {t('データ', 'Data')} ({len(workbook.datasources)})")
    lines.extend(_datasource_lines(workbook.datasources, chapters.get("datasources"), t, "- "))

    lines.append("■ " + t("フィルターとパラメーター", "Filters and parameters"))
    filters, parameters = _controls(workbook, caption_map, t)
    if filters:
        lines.append(f"- {t('ダッシュボードのフィルター', 'Filters on dashboards')}: {_names(filters, t)}")
    if parameters:
        lines.append(f"- {t('ダッシュボードのパラメーター', 'Parameters on dashboards')}: {_names(parameters, t)}")
    if not filters and not parameters:
        lines.append("- " + t("(なし)", "(none)"))

    calcs = _main_calcs(workbook)
    lines.append(
        "■ "
        + t(
            f"主な計算フィールド (ダッシュボードで使う {len(calcs)} 件)",
            f"Main calculated fields ({len(calcs)} used on dashboards)",
        )
    )
    for calc in calcs[:MAX_CALCS]:
        lines.append(f"- {calc.display_name}: {_calc_summary(calc, notes)}")
    lines.extend(_more(len(calcs) - MAX_CALCS, chapters.get("calculations"), t))
    if not calcs:
        lines.append("- " + t("(なし)", "(none)"))

    warnings = [f for f in findings if f.severity == SEVERITY_WARNING]
    lines.append(
        "■ "
        + t(
            f"注意点 (健康診断の警告 {len(warnings)} 件)",
            f"Things to watch ({len(warnings)} health check warnings)",
        )
    )
    for finding in warnings[:MAX_WARNINGS]:
        lines.append("- " + _finding_text(finding))
    lines.extend(_more(len(warnings) - MAX_WARNINGS, chapters.get("health"), t))
    if not warnings:
        lines.append("- " + t("(なし)", "(none)"))

    lines.append("■ " + t(f"詳しくは設計書「{_title(workbook)} 設計書」", f"Details: “{_title(workbook)} Documentation”"))
    return lines


# --- 相談用 ---------------------------------------------------------------------------


def consult_text(
    workbook: Workbook,
    findings: tuple[HealthFinding, ...],
    chapters: dict[str, int],
    t: Translator = JA,
    notes: Notes | None = None,
) -> list[str]:
    placeholder = t("(ここに書く)", "(write here)")
    lines = [
        f"■ {t('相談したいこと', 'What I need help with')}: {placeholder}",
        f"■ {t('期待する結果', 'What I expect')}: {placeholder}",
        f"■ {t('試したこと', 'What I have tried')}: {placeholder}",
        f"■ {t('対象のダッシュボード・シート', 'Dashboard or sheet')}: {placeholder}",
        "■ " + t("ワークブックの情報", "About the workbook"),
        "- " + _workbook_line(workbook, t).removeprefix("■ "),
    ]
    purpose = _purpose(notes, t)
    if purpose:
        lines.append(f"- {t('目的', 'Purpose')}: {purpose}")
    names = [d.name for d in workbook.dashboards]
    if names:
        lines.append(f"- {t('ダッシュボード', 'Dashboards')}: {_names(names, t, MAX_DASHBOARDS)}")
    lines.append(f"- {t('データ', 'Data')} ({len(workbook.datasources)})")
    lines.extend(_datasource_lines(workbook.datasources, chapters.get("datasources"), t, "  - "))
    warnings = [f for f in findings if f.severity == SEVERITY_WARNING]
    lines.append(f"- {t('健康診断の警告', 'Health check warnings')}: " + t(f"{len(warnings)} 件", str(len(warnings))))
    for finding in warnings[:MAX_CONSULT_WARNINGS]:
        lines.append("  - " + _finding_text(finding))
    return lines


# --- 部品 -----------------------------------------------------------------------------


def _title(workbook: Workbook) -> str:
    return Path(workbook.meta.source_file).stem or workbook.meta.source_file


def _workbook_line(workbook: Workbook, t: Translator) -> str:
    text = f"■ {t('ワークブック', 'Workbook')}: {_title(workbook)} ({workbook.meta.source_file})"
    if workbook.meta.source_build:
        text += f" / Tableau {workbook.meta.source_build}"
    return text


def _purpose(notes: Notes | None, t: Translator) -> str:
    note = notes.workbook if notes is not None else None
    if note is None or not note.purpose.strip():
        return ""
    text = _one_line(note.purpose)
    if note.source != SOURCE_HUMAN:
        text += " " + t("(AI の下書き)", "(drafted by AI)")
    return text


def _purpose_line(notes: Notes | None, t: Translator) -> str:
    return f"■ {t('目的', 'Purpose')}: " + (_purpose(notes, t) or t("(未記入)", "(not written)"))


def _dashboard_summary(dashboard: Dashboard, notes: Notes | None, t: Translator) -> str:
    note = notes.dashboards.get(dashboard.name) if notes is not None else None
    if note is not None:
        for text in (note.purpose, note.how_to_read, note.description):
            if text.strip():
                return _one_line(text)
    sheets = [zone.name for zone in reading_order(dashboard) if zone.zone_type == ZONE_WORKSHEET and zone.name]
    if sheets:
        return t("シート: ", "Sheets: ") + _names(list(dict.fromkeys(sheets)), t, 6)
    return t("(説明なし)", "(no description)")


def _datasource_lines(
    datasources: tuple[Datasource, ...], chapter: int | None, t: Translator, bullet: str
) -> list[str]:
    """データソースごとの行と、その下に字下げした「接続先: …」の行。bullet は "- " か "  - "。"""
    indent = " " * len(bullet)
    lines: list[str] = []
    for datasource in datasources[:MAX_DATASOURCES]:
        kind = connection_class_label(datasource.connection_class, t)
        lines.append(f"{bullet}{datasource.display_name}: {kind}{t('・', ', ')}{describe_extract(datasource, t)}")
        sources = dict.fromkeys(c.source for c in datasource.connections if c.source)
        for source in sources:
            lines.append(f"{indent}{t(*CONNECTION_LABEL)}: {source}")
    lines.extend(bullet[:-2] + line for line in _more(len(datasources) - MAX_DATASOURCES, chapter, t))
    if not datasources:
        lines.append(bullet + t("(なし)", "(none)"))
    return lines


def _controls(workbook: Workbook, caption_map: dict[str, str], t: Translator) -> tuple[list[str], list[str]]:
    filters: dict[str, None] = {}
    parameters: dict[str, None] = {}
    for dashboard in workbook.dashboards:
        for zone in reading_order(dashboard):
            if not zone.param:
                continue
            if zone.zone_type == ZONE_FILTER:
                filters[humanize_field_ref(zone.param, caption_map, t)] = None
            elif zone.zone_type == ZONE_PARAMETER:
                parameters[humanize_field_ref(zone.param, caption_map, t)] = None
    return list(filters), list(parameters)


def _main_calcs(workbook: Workbook):
    """ダッシュボードに置いたシート (ダッシュボードが無ければ全シート) で使う計算フィールド。使う数の多い順。"""
    on_dashboards = {
        zone.name
        for dashboard in workbook.dashboards
        for zone in reading_order(dashboard)
        if zone.zone_type == ZONE_WORKSHEET and zone.name
    }
    sheets = [s for s in workbook.worksheets if s.name in on_dashboards] if workbook.dashboards else list(workbook.worksheets)
    counted = []
    seen: set[str] = set()
    for calc in workbook.calculated_fields:
        if calc.name in seen:
            continue
        uses = sum(1 for sheet in sheets if calc.name in sheet.used_columns)
        if uses:
            seen.add(calc.name)
            counted.append((uses, calc))
    counted.sort(key=lambda item: (-item[0], item[1].display_name.lower()))
    return [calc for _, calc in counted]


def _calc_summary(calc, notes: Notes | None) -> str:
    note = notes.calculated_fields.get(calc.name) if notes is not None else None
    if note is not None and note.description.strip() and not is_stale(note, calc.raw_formula):
        return _one_line(note.description)
    if calc.comment.strip():
        return _one_line(calc.comment)
    formula = calc.formula or calc.raw_formula
    return _one_line(_LINE_COMMENT_PATTERN.sub(" ", _BLOCK_COMMENT_PATTERN.sub(" ", formula)))


def _finding_text(finding: HealthFinding) -> str:
    return _one_line(f"{finding.target}: {finding.message}" if finding.target else finding.message)


def _names(names: list[str], t: Translator, limit: int = MAX_NAMES) -> str:
    shown = ", ".join(names[:limit])
    rest = len(names) - limit
    return shown + (t(f" ほか {rest} 件", f" and {rest} more") if rest > 0 else "")


def _more(count: int, chapter: int | None, t: Translator) -> list[str]:
    if count <= 0:
        return []
    if chapter is None:
        return ["- " + t(f"ほか {count} 件", f"and {count} more")]
    return ["- " + t(f"ほか {count} 件 (設計書の {chapter} 章)", f"and {count} more (chapter {chapter})")]


def _one_line(text: str, limit: int = MAX_TEXT) -> str:
    value = " ".join(text.split())
    return value if len(value) <= limit else value[: limit - 1] + "…"
