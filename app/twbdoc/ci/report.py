"""CI チェック結果の出力 (JSON / Markdown / テキスト)。"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Iterable

from ..i18n import JA, Translator
from ..promotion import level_label
from .rules import (
    SEVERITY_ERROR,
    SEVERITY_INFO,
    SEVERITY_WARNING,
    Finding,
    count_by_severity,
)

REPORT_SCHEMA_VERSION = 1

_ICONS = {SEVERITY_ERROR: "✖", SEVERITY_WARNING: "⚠", SEVERITY_INFO: "ℹ"}


def severity_label(severity: str, t: Translator) -> str:
    return {
        SEVERITY_ERROR: t("エラー", "Error"),
        SEVERITY_WARNING: t("警告", "Warning"),
        SEVERITY_INFO: t("情報", "Info"),
    }.get(severity, severity)


def to_report_dict(
    workbook_name: str,
    findings: Iterable[Finding],
    generated_at: datetime | None = None,
    source: str = "file",
) -> dict:
    findings = tuple(findings)
    return {
        "schema": REPORT_SCHEMA_VERSION,
        "workbook": workbook_name,
        "source": source,
        "generated_at": (generated_at or datetime.now()).isoformat(timespec="seconds"),
        "summary": count_by_severity(findings),
        "findings": [f.to_dict() for f in findings],
    }


def to_json(report: dict) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2)


def to_markdown(report: dict, t: Translator = JA) -> str:
    summary = report["summary"]
    lines = [
        f"## {t('CI チェック', 'CI check')}: {report['workbook']}",
        "",
        t(
            f"エラー {summary[SEVERITY_ERROR]} / 警告 {summary[SEVERITY_WARNING]} "
            f"/ 情報 {summary[SEVERITY_INFO]}",
            f"{summary[SEVERITY_ERROR]} errors / {summary[SEVERITY_WARNING]} "
            f"warnings / {summary[SEVERITY_INFO]} info",
        ),
        "",
    ]
    if not report["findings"]:
        lines.append(t("検出はありません。", "No findings."))
        return "\n".join(lines) + "\n"
    header = t(
        "| 重要度 | ルール | 対象 | 内容 | 対処 |",
        "| Severity | Rule | Target | Message | Fix |",
    )
    lines += [header, "|---|---|---|---|---|"]
    for f in report["findings"]:
        cells = [
            f"{_ICONS.get(f['severity'], '')} {severity_label(f['severity'], t)}",
            f"`{f['rule']}`",
            f["target"],
            f["message"],
            f["fix_hint"],
        ]
        lines.append("| " + " | ".join(_escape(c) for c in cells) + " |")
    return "\n".join(lines) + "\n"


def to_text(report: dict, t: Translator = JA) -> str:
    lines = [f"{report['workbook']}:"]
    for f in report["findings"]:
        lines.append(
            f"  {_ICONS.get(f['severity'], '')} [{f['rule']}] {f['target']}: {f['message']}"
        )
    summary = report["summary"]
    lines.append(
        "  "
        + t(
            f"→ エラー {summary[SEVERITY_ERROR]} / 警告 {summary[SEVERITY_WARNING]} "
            f"/ 情報 {summary[SEVERITY_INFO]}",
            f"→ {summary[SEVERITY_ERROR]} errors / {summary[SEVERITY_WARNING]} "
            f"warnings / {summary[SEVERITY_INFO]} info",
        )
    )
    return "\n".join(lines)


def _summary_line(summary: dict, t: Translator) -> str:
    return t(
        f"エラー {summary[SEVERITY_ERROR]} / 警告 {summary[SEVERITY_WARNING]} "
        f"/ 情報 {summary[SEVERITY_INFO]}",
        f"{summary[SEVERITY_ERROR]} errors / {summary[SEVERITY_WARNING]} "
        f"warnings / {summary[SEVERITY_INFO]} info",
    )


def scan_to_text(report: dict, t: Translator = JA) -> str:
    """`catalog scan` の結果 (ci/catalog_rules.scan_report) をテキストにする。"""
    catalog = report["catalog"] or t("なし", "none")
    lines = [
        t(f"台帳の照合: ワークブック {len(report['workbooks'])} 冊 (台帳: {catalog})",
          f"Catalog scan: {len(report['workbooks'])} workbooks (catalog: {catalog})")
    ]
    for error in report["errors"]:
        lines.append(f"  ✖ {error['workbook']}: {error['error']}")
    for f in report["findings"]:
        lines.append(
            f"  {_ICONS.get(f['severity'], '')} [{f['rule']}] {f['target']}: {f['message']}"
            f"  ({', '.join(f['workbooks'])})"
        )
    lines.append("  → " + _summary_line(report["summary"], t))
    if report["candidates"]:
        lines.append(t(f"台帳の候補 (2 冊以上で使われている式): {len(report['candidates'])} 件",
                       f"Catalog candidates (formulas used in 2+ workbooks): "
                       f"{len(report['candidates'])}"))
        for c in report["candidates"]:
            lines.append(
                f"  - {' / '.join(c['names'])} [{level_label(c['level'], t)}]: "
                f"{c['formula']}  ({', '.join(c['workbooks'])})"
            )
    blocked = report.get("not_promotable") or []
    if blocked:
        lines.append(t(f"昇格できない式 (ビューの文脈に依存): {len(blocked)} 件",
                       f"Not promotable (depends on the view context): {len(blocked)}"))
        for c in blocked:
            lines.append(
                f"  - {' / '.join(c['names'])} [{level_label(c['level'], t)}]: "
                + "; ".join(b["message"] for b in c["blockers"])
            )
    return "\n".join(lines)


def scan_to_markdown(report: dict, t: Translator = JA) -> str:
    catalog = report["catalog"] or t("なし", "none")
    lines = [
        f"## {t('台帳の照合', 'Catalog scan')}",
        "",
        t(f"ワークブック {len(report['workbooks'])} 冊、台帳: {catalog}",
          f"{len(report['workbooks'])} workbooks, catalog: {catalog}"),
        "",
        _summary_line(report["summary"], t),
        "",
    ]
    if report["findings"]:
        lines += [
            t("| 重要度 | ルール | 対象 | 内容 | ワークブック |",
              "| Severity | Rule | Target | Message | Workbooks |"),
            "|---|---|---|---|---|",
        ]
        for f in report["findings"]:
            cells = [
                f"{_ICONS.get(f['severity'], '')} {severity_label(f['severity'], t)}",
                f"`{f['rule']}`", f["target"], f["message"], ", ".join(f["workbooks"]),
            ]
            lines.append("| " + " | ".join(_escape(c) for c in cells) + " |")
        lines.append("")
    if report["candidates"]:
        lines += [
            f"### {t('台帳の候補', 'Catalog candidates')}",
            "",
            t("| 名前 | 分類 | 式 | ワークブック |", "| Names | Level | Formula | Workbooks |"),
            "|---|---|---|---|",
        ]
        for c in report["candidates"]:
            cells = [" / ".join(c["names"]), level_label(c["level"], t),
                     f"`{c['formula']}`", ", ".join(c["workbooks"])]
            lines.append("| " + " | ".join(_escape(x) for x in cells) + " |")
        lines.append("")
    blocked = report.get("not_promotable") or []
    if blocked:
        lines += [
            f"### {t('昇格できない式', 'Not promotable')}",
            "",
            t("| 名前 | 分類 | 理由 | ワークブック |", "| Names | Level | Reasons | Workbooks |"),
            "|---|---|---|---|",
        ]
        for c in blocked:
            cells = [" / ".join(c["names"]), level_label(c["level"], t),
                     "; ".join(b["message"] for b in c["blockers"]), ", ".join(c["workbooks"])]
            lines.append("| " + " | ".join(_escape(x) for x in cells) + " |")
    return "\n".join(lines).rstrip("\n") + "\n"


def _escape(cell: str) -> str:
    return str(cell).replace("|", "\\|").replace("\n", " ")
