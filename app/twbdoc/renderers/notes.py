"""notes.json から取り込んだ説明文の描画 (#33)。

説明は引用ブロック (> ...) で本文と分け、AI が書いたものには
「AI による説明」と確認のお願いを必ず付ける。
"""

from __future__ import annotations

from ..i18n import JA, Translator
from ..notes import SOURCE_HUMAN, CalcNote, DashboardNote, Notes, is_stale

NOTE_AI = ("AI による説明", "AI-written description")
NOTE_HUMAN = ("説明", "Description")
NOTE_AI_CAUTION = (
    "生成 AI が書いた説明です。内容を確認してから使ってください。",
    "Written by generative AI. Review it before relying on it.",
)
NOTE_STALE = (
    "⚠ 説明を書いた後に計算式が変わっています。説明が古い可能性があります。",
    "⚠ The formula has changed since this description was written. "
    "It may be out of date.",
)


def _quote(
    parts: list[tuple[str, str]], source: str, t: Translator, warning: str = ""
) -> list[str]:
    """(小見出し, 本文) の並びを、出所の表示付きの引用ブロックにする。"""
    parts = [(label, text.strip()) for label, text in parts if text.strip()]
    if not parts:
        return []
    is_ai = source != SOURCE_HUMAN
    header = f"> {t(*(NOTE_AI if is_ai else NOTE_HUMAN))}"
    if is_ai:
        header += f" — {t(*NOTE_AI_CAUTION)}"
    lines = [header]
    if warning:
        lines.extend([">", f"> {warning}"])
    for label, text in parts:
        lines.append(">")
        body = text.splitlines()
        if label:
            body[0] = f"{label}: {body[0]}"
        lines.extend(f"> {line}" if line.strip() else ">" for line in body)
    lines.append("")
    return lines


def render_workbook_notes(notes: Notes | None, number: int, t: Translator = JA) -> list[str]:
    """概要章に付ける、ワークブックの目的と用語集。"""
    if notes is None:
        return []
    lines: list[str] = []
    sub = 1
    if notes.workbook is not None and notes.workbook.purpose.strip():
        lines.extend([f"### {number}.{sub} " + t("目的", "Purpose"), ""])
        lines.extend(_quote([("", notes.workbook.purpose)], notes.workbook.source, t))
        sub += 1
    if notes.glossary:
        lines.extend([f"### {number}.{sub} " + t("用語集", "Glossary"), ""])
        lines.append(
            "| " + t("用語", "Term") + " | " + t("意味", "Meaning")
            + " | " + t("出所", "Source") + " |"
        )
        lines.append("|---|---|---|")
        for entry in notes.glossary:
            source = t("人", "Human") if entry.source == SOURCE_HUMAN else t("AI", "AI")
            definition = " ".join(entry.definition.split()).replace("|", "\\|")
            lines.append(f"| {entry.term.replace('|', chr(92) + '|')} | {definition} | {source} |")
        lines.append("")
        if any(entry.source != SOURCE_HUMAN for entry in notes.glossary):
            lines.extend([t(*NOTE_AI_CAUTION), ""])
    return lines


def render_dashboard_note(note: DashboardNote | None, t: Translator = JA) -> list[str]:
    if note is None:
        return []
    return _quote(
        [
            (t("目的", "Purpose"), note.purpose),
            (t("読み方", "How to read"), note.how_to_read),
            (t("ダッシュボードに置く説明", "Description on the dashboard"), note.description),
        ],
        note.source,
        t,
    )


def render_calc_note(note: CalcNote | None, raw_formula: str, t: Translator = JA) -> list[str]:
    if note is None:
        return []
    warning = t(*NOTE_STALE) if is_stale(note, raw_formula) else ""
    return _quote([("", note.description)], note.source, t, warning)
