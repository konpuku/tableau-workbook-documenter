"""設計書に取り込む説明文 (`<名前>.twbdoc/notes.json`)。

ワークブックの XML からは分からない「このダッシュボードは何のためのものか」
「この計算式は何を意味するか」を、人や Tableau Agent (Agent 版の twbdoc-explain
スキル) が書いて保存しておくファイル。twbdoc 本体は生成 AI を使わず、
ファイルを読んで設計書に載せ、下書きを安全に結合するだけ。

    {
      "schema_version": 1,
      "workbook": {"purpose": "...", "source": "ai"},
      "dashboards": {"<ダッシュボード名>": {"purpose": "...", "how_to_read": "...", "source": "ai"}},
      "calculated_fields": {"<内部名>": {"display_name": "...", "description": "...",
                                         "formula_hash": "...", "source": "human"}},
      "glossary": [{"term": "...", "definition": "...", "source": "ai"}]
    }

- source は "ai" (AI が書いた) か "human" (人が書いた・手直しした)。
  human の項目は `notes apply` で上書きしない。
- formula_hash は説明を書いたときの計算式 (コメント・空白を除く) のハッシュ。
  今の式と違えば、設計書に「説明が古い可能性あり」と出す。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, replace
from pathlib import Path

from .errors import InvalidFileError
from .health import _normalize_formula
from .i18n import JA, Translator
from .model import Workbook

SCHEMA_VERSION = 1
NOTES_FILE_NAME = "notes.json"
SOURCE_AI = "ai"
SOURCE_HUMAN = "human"
SOURCES = (SOURCE_AI, SOURCE_HUMAN)


@dataclass(frozen=True)
class WorkbookNote:
    purpose: str = ""
    source: str = SOURCE_AI


@dataclass(frozen=True)
class DashboardNote:
    purpose: str = ""
    how_to_read: str = ""
    source: str = SOURCE_AI


@dataclass(frozen=True)
class CalcNote:
    description: str = ""
    display_name: str = ""
    formula_hash: str = ""
    source: str = SOURCE_AI


@dataclass(frozen=True)
class GlossaryEntry:
    term: str
    definition: str = ""
    source: str = SOURCE_AI


@dataclass(frozen=True)
class Notes:
    workbook: WorkbookNote | None = None
    dashboards: dict[str, DashboardNote] = field(default_factory=dict)
    calculated_fields: dict[str, CalcNote] = field(default_factory=dict)
    glossary: tuple[GlossaryEntry, ...] = ()

    def is_empty(self) -> bool:
        return not (
            self.workbook or self.dashboards or self.calculated_fields or self.glossary
        )


def formula_hash(raw_formula: str) -> str:
    """コメント・空白・大文字小文字の違いを除いた計算式のハッシュ (16 桁)。"""
    normalized = _normalize_formula(raw_formula)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def notes_path_for(workbook_path: Path) -> Path:
    """ワークブックの隣の <名前>.twbdoc/notes.json。"""
    return workbook_path.parent / f"{workbook_path.stem}.twbdoc" / NOTES_FILE_NAME


def is_stale(note: CalcNote, raw_formula: str) -> bool:
    """説明を書いた後に計算式が変わったか (ハッシュが無ければ判定しない)。"""
    return bool(note.formula_hash) and note.formula_hash != formula_hash(raw_formula)


# --- 読み書き -----------------------------------------------------------------


def load_notes(path: Path, t: Translator = JA) -> Notes | None:
    """notes.json を読む。ファイルが無ければ None、形が不正なら InvalidFileError。"""
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise InvalidFileError(
            t(f"説明ファイルを読めません: {path} ({error})",
              f"Cannot read the notes file: {path} ({error})")
        ) from error
    return parse_notes(data, t, str(path))


def parse_notes(data: object, t: Translator = JA, where: str = "notes.json") -> Notes:
    def fail(detail: str) -> InvalidFileError:
        return InvalidFileError(
            t(f"説明ファイルの形が正しくありません ({where}): {detail}",
              f"The notes file is not valid ({where}): {detail}")
        )

    if not isinstance(data, dict):
        raise fail("{...}")

    def text(item: dict, key: str, ctx: str) -> str:
        value = item.get(key, "")
        if not isinstance(value, str):
            raise fail(f"{ctx}.{key}")
        return value

    def source(item: dict, ctx: str) -> str:
        value = item.get("source", SOURCE_AI)
        if value not in SOURCES:
            raise fail(f'{ctx}.source ("ai" / "human")')
        return value

    def mapping(key: str) -> dict:
        value = data.get(key, {})
        if not isinstance(value, dict) or not all(
            isinstance(v, dict) for v in value.values()
        ):
            raise fail(key)
        return value

    workbook = None
    if data.get("workbook") is not None:
        item = data["workbook"]
        if not isinstance(item, dict):
            raise fail("workbook")
        workbook = WorkbookNote(text(item, "purpose", "workbook"), source(item, "workbook"))
    dashboards = {
        name: DashboardNote(
            purpose=text(item, "purpose", f"dashboards[{name}]"),
            how_to_read=text(item, "how_to_read", f"dashboards[{name}]"),
            source=source(item, f"dashboards[{name}]"),
        )
        for name, item in mapping("dashboards").items()
    }
    calcs = {
        name: CalcNote(
            description=text(item, "description", f"calculated_fields[{name}]"),
            display_name=text(item, "display_name", f"calculated_fields[{name}]"),
            formula_hash=text(item, "formula_hash", f"calculated_fields[{name}]"),
            source=source(item, f"calculated_fields[{name}]"),
        )
        for name, item in mapping("calculated_fields").items()
    }
    glossary_data = data.get("glossary", [])
    if not isinstance(glossary_data, list) or not all(
        isinstance(item, dict) and isinstance(item.get("term"), str) and item["term"]
        for item in glossary_data
    ):
        raise fail("glossary [{term, definition}]")
    glossary = tuple(
        GlossaryEntry(item["term"], text(item, "definition", "glossary"), source(item, "glossary"))
        for item in glossary_data
    )
    return Notes(workbook, dashboards, calcs, glossary)


def notes_to_dict(notes: Notes) -> dict:
    data: dict = {"schema_version": SCHEMA_VERSION}
    if notes.workbook is not None:
        data["workbook"] = {"purpose": notes.workbook.purpose, "source": notes.workbook.source}
    data["dashboards"] = {
        name: {"purpose": n.purpose, "how_to_read": n.how_to_read, "source": n.source}
        for name, n in notes.dashboards.items()
    }
    data["calculated_fields"] = {
        name: {
            "display_name": n.display_name,
            "description": n.description,
            "formula_hash": n.formula_hash,
            "source": n.source,
        }
        for name, n in notes.calculated_fields.items()
    }
    data["glossary"] = [
        {"term": g.term, "definition": g.definition, "source": g.source}
        for g in notes.glossary
    ]
    return data


def save_notes(path: Path, notes: Notes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(notes_to_dict(notes), ensure_ascii=False, indent=2)
    path.write_text(text + "\n", encoding="utf-8")


# --- 下書きの結合 (notes apply) ----------------------------------------------------


def merge_notes(
    existing: Notes | None, draft: Notes, workbook: Workbook, source: str = SOURCE_AI
) -> tuple[Notes, dict]:
    """下書きを既存の notes に結合する。

    - source=ai (既定): AI の下書き。人が書いた (source=human) 項目は上書きしない
    - source=human: 利用者自身が書いた説明。人の項目も含めて上書きし、human として保存する
    - ワークブックに無いダッシュボード・計算フィールドは取り込まない
    - 計算フィールドには今の式のハッシュと表示名を付ける
    - 下書きの項目は source の値で保存する (notes.json を手で直したら human に変える)

    戻り値: (結合後の Notes, {"updated": [...], "skipped_human": [...], "unknown": [...]})
    """
    if source not in SOURCES:
        raise ValueError(source)
    base = existing or Notes()

    def protected(note) -> bool:
        return source == SOURCE_AI and note is not None and note.source == SOURCE_HUMAN

    report: dict[str, list[str]] = {"updated": [], "skipped_human": [], "unknown": []}

    workbook_note = base.workbook
    if draft.workbook is not None and draft.workbook.purpose:
        if protected(base.workbook):
            report["skipped_human"].append("workbook")
        else:
            workbook_note = replace(draft.workbook, source=source)
            report["updated"].append("workbook")

    dashboard_names = {d.name for d in workbook.dashboards}
    dashboards = dict(base.dashboards)
    for name, note in draft.dashboards.items():
        label = f"dashboard:{name}"
        if name not in dashboard_names:
            report["unknown"].append(label)
        elif protected(base.dashboards.get(name)):
            report["skipped_human"].append(label)
        else:
            dashboards[name] = replace(note, source=source)
            report["updated"].append(label)

    calcs_by_name = {c.name: c for c in workbook.calculated_fields}
    calcs = dict(base.calculated_fields)
    for name, note in draft.calculated_fields.items():
        label = f"calc:{name}"
        calc = calcs_by_name.get(name)
        if calc is None:
            report["unknown"].append(label)
        elif protected(base.calculated_fields.get(name)):
            report["skipped_human"].append(label)
        else:
            calcs[name] = CalcNote(
                description=note.description,
                display_name=calc.display_name,
                formula_hash=formula_hash(calc.raw_formula),
                source=source,
            )
            report["updated"].append(label)

    glossary = list(base.glossary)
    positions = {entry.term: i for i, entry in enumerate(glossary)}
    for entry in draft.glossary:
        label = f"term:{entry.term}"
        if entry.term in positions:
            index = positions[entry.term]
            if protected(glossary[index]):
                report["skipped_human"].append(label)
                continue
            glossary[index] = replace(entry, source=source)
        else:
            positions[entry.term] = len(glossary)
            glossary.append(replace(entry, source=source))
        report["updated"].append(label)

    return Notes(workbook_note, dashboards, calcs, tuple(glossary)), report


def notes_status(notes: Notes | None, workbook: Workbook) -> dict:
    """どの項目に説明があり、どれが無い・古い・人が書いたものかをまとめる。"""
    notes = notes or Notes()
    calcs = []
    for calc in workbook.calculated_fields:
        note = notes.calculated_fields.get(calc.name)
        if note is None:
            state = "missing"
        elif is_stale(note, calc.raw_formula):
            state = "stale"
        else:
            state = note.source
        calcs.append({"name": calc.name, "display_name": calc.display_name, "state": state})
    dashboards = [
        {
            "name": d.name,
            "state": notes.dashboards[d.name].source if d.name in notes.dashboards else "missing",
        }
        for d in workbook.dashboards
    ]
    known_calcs = {c.name for c in workbook.calculated_fields}
    known_dashboards = {d.name for d in workbook.dashboards}
    return {
        "workbook": "missing" if notes.workbook is None else notes.workbook.source,
        "dashboards": dashboards,
        "calculated_fields": calcs,
        "glossary": [{"term": g.term, "state": g.source} for g in notes.glossary],
        "orphans": sorted(
            [f"calc:{n}" for n in notes.calculated_fields if n not in known_calcs]
            + [f"dashboard:{n}" for n in notes.dashboards if n not in known_dashboards]
        ),
    }
