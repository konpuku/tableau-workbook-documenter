"""意味の台帳 (`twbdoc-catalog.json`)。

複数のワークブックにまたがって、指標 (metric)・ディメンション (dimension)・
用語 (term) の定義を 1 か所にまとめるファイル。プロジェクトのフォルダに置き、
Git で管理する前提。ワークブックの隣の notes.json (説明文) をプロジェクト単位に
広げたもので、twbdoc 本体は生成 AI を使わず、読み・検証し・下書きを安全に結合する。

    {
      "schema_version": 1,
      "entries": [
        {
          "id": "gross_margin",
          "name": "利益率",
          "kind": "metric",
          "definition": "売上に対する利益の割合",
          "formula": "SUM([利益]) / SUM([売上])",
          "formula_hash": "…",            (保存時に formula から計算する)
          "grain": "注文明細",
          "level": "aggregate",            (row / aggregate / lod / table_calc)
          "synonyms": ["粗利率"],
          "owner": "営業企画",
          "status": "certified",
          "source": "human",
          "replaced_by": "",
          "origins": [{"workbook": "sales.twbx", "field": "[Calculation_100]"}],
          "verifications": [                 (数値の突き合わせの記録。catalog verify が足す)
            {"date": "2026-12-01", "condition": "2026 年 11 月・全地域",
             "tableau_value": 0.231, "target_value": 0.231, "target": "dbt: gross_margin",
             "matched": true, "source": "ai", "workbook": "sales.twbx"}
          ]
        }
      ]
    }

- status は draft (下書き) / candidate (候補) / certified (認定) / deprecated (廃止予定)。
- source は "ai" (AI が書いた) か "human" (人が書いた・手直しした)。
  認定と廃止予定にできるのは人だけ (source=human)。AI の書き込みは下書きと候補に限る。
- level は計算の分類 (行レベル・集計・LOD 表現・表計算。twbdoc.promotion)。
  `catalog scan` の候補に付く値を写す。
- verifications は、Tableau の計算と置き換え先 (DWH など) で同じ条件の数値を比べた記録。
  認定を判断する材料で、記録するだけでは状態は変わらない。
- formula は計算フィールドの式を表示名で書いたもの。ワークブックの計算式と比べるときは
  `canonical_formula` で空白・大文字小文字・コメント・データソース名の違いを吸収する。
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path

from .errors import InvalidFileError
from .health import _BLOCK_COMMENT_PATTERN, _LINE_COMMENT_PATTERN
from .i18n import JA, Translator
from .notes import SOURCE_AI, SOURCE_HUMAN, SOURCES, Notes
from .promotion import LEVELS

SCHEMA_VERSION = 1
CATALOG_FILE_NAME = "twbdoc-catalog.json"

KIND_METRIC = "metric"
KIND_DIMENSION = "dimension"
KIND_TERM = "term"
KINDS = (KIND_METRIC, KIND_DIMENSION, KIND_TERM)

STATUS_DRAFT = "draft"
STATUS_CANDIDATE = "candidate"
STATUS_CERTIFIED = "certified"
STATUS_DEPRECATED = "deprecated"
STATUSES = (STATUS_DRAFT, STATUS_CANDIDATE, STATUS_CERTIFIED, STATUS_DEPRECATED)
# 人だけが付けられる状態
HUMAN_ONLY_STATUSES = frozenset({STATUS_CERTIFIED, STATUS_DEPRECATED})


@dataclass(frozen=True)
class Origin:
    """台帳の項目がどのワークブックのどのフィールドから生まれたか。"""

    workbook: str
    field: str = ""


@dataclass(frozen=True)
class Verification:
    """数値の突き合わせの記録 (同じ条件で Tableau と置き換え先の値を比べた結果)。"""

    date: str
    condition: str
    tableau_value: float
    target_value: float
    matched: bool
    target: str = ""
    source: str = SOURCE_AI
    workbook: str = ""

    def to_dict(self) -> dict:
        data: dict = {
            "date": self.date,
            "condition": self.condition,
            "tableau_value": self.tableau_value,
            "target_value": self.target_value,
            "matched": self.matched,
        }
        if self.target:
            data["target"] = self.target
        data["source"] = self.source
        if self.workbook:
            data["workbook"] = self.workbook
        return data


def values_match(tableau_value: float, target_value: float, tolerance: float = 1e-9) -> bool:
    """相対誤差 tolerance 以内なら一致 (値が 0 に近いときは絶対誤差で比べる)。"""
    return abs(tableau_value - target_value) <= tolerance * max(1.0, abs(tableau_value), abs(target_value))


@dataclass(frozen=True)
class CatalogEntry:
    id: str
    name: str
    kind: str = KIND_METRIC
    definition: str = ""
    formula: str = ""
    grain: str = ""
    level: str = ""
    synonyms: tuple[str, ...] = ()
    owner: str = ""
    status: str = STATUS_DRAFT
    source: str = SOURCE_AI
    replaced_by: str = ""
    origins: tuple[Origin, ...] = ()
    verifications: tuple[Verification, ...] = ()

    @property
    def last_verification(self) -> Verification | None:
        return self.verifications[-1] if self.verifications else None

    @property
    def formula_hash(self) -> str:
        return formula_fingerprint(self.formula) if self.formula else ""

    def names(self) -> tuple[str, ...]:
        """名前と同義語 (照合用)。"""
        return (self.name, *self.synonyms)


@dataclass(frozen=True)
class Catalog:
    entries: tuple[CatalogEntry, ...] = ()
    path: Path | None = None

    def get(self, entry_id: str) -> CatalogEntry | None:
        return next((e for e in self.entries if e.id == entry_id), None)


# --- 式と名前の正規化 -------------------------------------------------------------

_QUALIFIER = re.compile(r"\[[^\[\]]*\]\.(?=\[)")


def canonical_formula(formula: str) -> str:
    """ワークブックをまたいで比べるための式の正規形。

    - コメントを除き、[...] と文字列リテラルの外の空白を除く (語と語の間は空白 1 つ)
    - 文字列リテラル以外は小文字にする
    - [データソース].[フィールド] の修飾を外す (データソースの内部名はワークブックごとに違う)
    """
    text = _LINE_COMMENT_PATTERN.sub(" ", _BLOCK_COMMENT_PATTERN.sub(" ", formula))
    out: list[str] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch in "'\"":
            end = i + 1
            while end < len(text):
                if text[end] == ch:
                    if end + 1 < len(text) and text[end + 1] == ch:  # '' や "" はエスケープ
                        end += 2
                        continue
                    break
                end += 1
            out.append(text[i : end + 1])
            i = end + 1
        elif ch == "[":
            end = text.find("]", i)
            end = len(text) - 1 if end < 0 else end
            out.append(" ".join(text[i : end + 1].split()).lower())
            i = end + 1
        elif ch.isspace():
            end = i
            while end < len(text) and text[end].isspace():
                end += 1
            # 語と語の間 (THEN 1 など) だけ空白 1 つを残す
            if out and _is_word(out[-1][-1]) and end < len(text) and _is_word(text[end]):
                out.append(" ")
            i = end
        else:
            out.append(ch.lower())
            i += 1
    return _QUALIFIER.sub("", "".join(out))


def _is_word(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


_BRACKET = re.compile(r"\[([^\[\]]*)\]")
_MAX_EXPANSION_DEPTH = 20


def expanded_formula(
    formula: str, definitions: dict[str, str], seen: tuple[str, ...] = ()
) -> str:
    """canonical_formula に加え、ほかの計算への参照 [名前] をその計算の式に展開する。

    definitions は name_key(名前) → 式。参照先の計算の名前が変わっても (利益率 → 粗利率)、
    それを使う計算の比較結果が変わらないようにする。seen は展開中の名前 (循環の防止)。
    """

    def expand(match: re.Match) -> str:
        key = name_key(match.group(1))
        target = definitions.get(key)
        if target is None or key in seen or len(seen) >= _MAX_EXPANSION_DEPTH:
            return match.group(0)
        return "(" + expanded_formula(target, definitions, (*seen, key)) + ")"

    return _BRACKET.sub(expand, canonical_formula(formula))


def formula_fingerprint(
    formula: str, definitions: dict[str, str] | None = None, own_name: str = ""
) -> str:
    """式を比べるためのハッシュ (16 桁)。

    definitions (name_key → 式) を渡すと、ほかの計算への参照を展開してから比べる。
    own_name はその式自身の名前 (自分への参照を展開しない)。
    """
    seen = (name_key(own_name),) if own_name else ()
    text = expanded_formula(formula, definitions or {}, seen)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def display_formula(formula: str) -> str:
    """メッセージに載せる 1 行の式 (コメントを除き、空白をまとめる)。"""
    text = _LINE_COMMENT_PATTERN.sub(" ", _BLOCK_COMMENT_PATTERN.sub(" ", formula))
    return " ".join(text.split())


def is_trivial_formula(formula: str) -> bool:
    """フィールドを参照しない式 (定数など)。ワークブック横断の照合から外す。"""
    return "[" not in canonical_formula(formula)


def name_key(name: str) -> str:
    """名前の照合キー (全角半角・大文字小文字・空白の違いを無視)。"""
    return "".join(unicodedata.normalize("NFKC", name).casefold().split())


# --- 探す・読む・書く ----------------------------------------------------------------


def find_catalog(start: Path) -> Path | None:
    """start から親フォルダへ遡って twbdoc-catalog.json を探す。"""
    current = start.resolve()
    if current.is_file() or not current.exists():
        current = current.parent
    for folder in (current, *current.parents):
        candidate = folder / CATALOG_FILE_NAME
        if candidate.is_file():
            return candidate
    return None


def load_catalog(path: Path, t: Translator = JA) -> Catalog:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise InvalidFileError(
            t(f"台帳を読めません: {path} ({error})", f"Cannot read the catalog: {path} ({error})")
        ) from error
    return replace(parse_catalog(data, t, str(path)), path=path)


def parse_catalog(
    data: object, t: Translator = JA, where: str = CATALOG_FILE_NAME, strict: bool = True
) -> Catalog:
    """台帳の dict を読む。

    strict=False は下書き (catalog apply --draft) 用で、出典と状態の組み合わせ・
    replaced_by の参照先を検査しない (結合時に検査する)。
    """

    def fail(detail: str) -> InvalidFileError:
        return InvalidFileError(
            t(f"台帳の形が正しくありません ({where}): {detail}",
              f"The catalog is not valid ({where}): {detail}")
        )

    if not isinstance(data, dict):
        raise fail("{...}")
    items = data.get("entries", [])
    if not isinstance(items, list):
        raise fail("entries [...]")
    entries: list[CatalogEntry] = []
    seen: set[str] = set()
    for index, item in enumerate(items):
        ctx = f"entries[{index}]"
        if not isinstance(item, dict):
            raise fail(ctx)

        def text(key: str, default: str = "") -> str:
            value = item.get(key, default)
            if not isinstance(value, str):
                raise fail(f"{ctx}.{key}")
            return value.strip()

        def choice(key: str, choices: tuple[str, ...], default: str) -> str:
            value = item.get(key, default)
            if value not in choices:
                raise fail(f"{ctx}.{key} ({' / '.join(choices)})")
            return value

        entry_id, name = text("id"), text("name")
        if not entry_id or not name:
            raise fail(f"{ctx}: id, name")
        if entry_id in seen:
            raise fail(t(f"id が重複しています: {entry_id}", f"duplicate id: {entry_id}"))
        seen.add(entry_id)
        synonyms = item.get("synonyms", [])
        if not isinstance(synonyms, list) or not all(isinstance(s, str) for s in synonyms):
            raise fail(f"{ctx}.synonyms")
        origins = item.get("origins", [])
        if not isinstance(origins, list) or not all(
            isinstance(o, dict) and isinstance(o.get("workbook"), str)
            and isinstance(o.get("field", ""), str)
            for o in origins
        ):
            raise fail(f"{ctx}.origins [{{workbook, field}}]")
        verifications = item.get("verifications", [])
        if not isinstance(verifications, list):
            raise fail(f"{ctx}.verifications [...]")
        checks: list[Verification] = []
        for v_index, v in enumerate(verifications):
            v_ctx = f"{ctx}.verifications[{v_index}]"
            numbers_ok = isinstance(v, dict) and all(
                isinstance(v.get(k), (int, float)) and not isinstance(v.get(k), bool)
                for k in ("tableau_value", "target_value")
            )
            if not numbers_ok or not all(
                isinstance(v.get(k, ""), str) for k in ("date", "condition", "target", "workbook")
            ) or not isinstance(v.get("matched"), bool) or v.get("source", SOURCE_AI) not in SOURCES:
                raise fail(f"{v_ctx} {{date, condition, tableau_value, target_value, matched}}")
            checks.append(Verification(
                date=v.get("date", ""), condition=v.get("condition", ""),
                tableau_value=v["tableau_value"], target_value=v["target_value"],
                matched=v["matched"], target=v.get("target", ""),
                source=v.get("source", SOURCE_AI), workbook=v.get("workbook", ""),
            ))
        entry = CatalogEntry(
            id=entry_id,
            name=name,
            kind=choice("kind", KINDS, KIND_METRIC),
            definition=text("definition"),
            formula=text("formula"),
            grain=text("grain"),
            level=choice("level", ("", *LEVELS), ""),
            synonyms=tuple(s.strip() for s in synonyms if s.strip()),
            owner=text("owner"),
            status=choice("status", STATUSES, STATUS_DRAFT),
            source=choice("source", SOURCES, SOURCE_AI),
            replaced_by=text("replaced_by"),
            origins=tuple(Origin(o["workbook"], o.get("field", "")) for o in origins),
            verifications=tuple(checks),
        )
        if strict and entry.source == SOURCE_AI and entry.status in HUMAN_ONLY_STATUSES:
            raise fail(
                t(f"{entry_id}: AI が書いた項目 (source: ai) は {entry.status} にできません。"
                  "人が確認したら source を human にしてください",
                  f"{entry_id}: an AI-written entry (source: ai) cannot be {entry.status}. "
                  "Set source to human once a person has reviewed it")
            )
        entries.append(entry)
    if strict:
        for entry in entries:
            if entry.replaced_by and entry.replaced_by not in seen:
                raise fail(f"{entry.id}.replaced_by: {entry.replaced_by}")
    return Catalog(tuple(entries))


def entry_to_dict(entry: CatalogEntry) -> dict:
    data: dict = {"id": entry.id, "name": entry.name, "kind": entry.kind}
    if entry.definition:
        data["definition"] = entry.definition
    if entry.formula:
        data["formula"] = entry.formula
        data["formula_hash"] = entry.formula_hash
    if entry.grain:
        data["grain"] = entry.grain
    if entry.level:
        data["level"] = entry.level
    if entry.synonyms:
        data["synonyms"] = list(entry.synonyms)
    if entry.owner:
        data["owner"] = entry.owner
    data["status"] = entry.status
    data["source"] = entry.source
    if entry.replaced_by:
        data["replaced_by"] = entry.replaced_by
    if entry.origins:
        data["origins"] = [
            {"workbook": o.workbook, "field": o.field} if o.field else {"workbook": o.workbook}
            for o in entry.origins
        ]
    if entry.verifications:
        data["verifications"] = [v.to_dict() for v in entry.verifications]
    return data


def catalog_to_dict(catalog: Catalog) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "entries": [entry_to_dict(e) for e in catalog.entries],
    }


def save_catalog(path: Path, catalog: Catalog) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(catalog_to_dict(catalog), ensure_ascii=False, indent=2)
    path.write_text(text + "\n", encoding="utf-8")


# --- 下書きの結合 (catalog apply) ------------------------------------------------------


def merge_catalog(
    existing: Catalog | None, draft: Catalog, source: str = SOURCE_AI
) -> tuple[Catalog, dict]:
    """下書きの項目を台帳に結合する (id で突き合わせる)。

    - source=ai (既定): AI の下書き。人が書いた (source=human) 項目は上書きしない。
      認定・廃止予定の状態は付けられない (その項目は取り込まない)
    - source=human: 人が書いた・確認した項目。人の項目も含めて上書きする
    - 別の項目と同じ名前 (同義語を含む) の新しい項目は、重複になるため取り込まない
    - 取り込んだ項目は source の値で保存し、origins と verifications は既存のものに足す

    戻り値: (結合後の Catalog, {"added", "updated", "skipped_human", "rejected": [{id, reason}]})
    """
    if source not in SOURCES:
        raise ValueError(source)
    base = existing or Catalog()
    entries = list(base.entries)
    positions = {e.id: i for i, e in enumerate(entries)}
    report: dict[str, list] = {"added": [], "updated": [], "skipped_human": [], "rejected": []}

    for entry in draft.entries:
        if source == SOURCE_AI and entry.status in HUMAN_ONLY_STATUSES:
            report["rejected"].append({"id": entry.id, "reason": f"status:{entry.status}"})
            continue
        current = entries[positions[entry.id]] if entry.id in positions else None
        if current is not None and source == SOURCE_AI and current.source == SOURCE_HUMAN:
            report["skipped_human"].append(entry.id)
            continue
        others = [e for e in entries if e.id != entry.id]
        taken = {name_key(n): e.id for e in others for n in e.names()}
        clash = next((taken[name_key(n)] for n in entry.names() if name_key(n) in taken), None)
        if clash is not None:
            report["rejected"].append({"id": entry.id, "reason": f"same-name:{clash}"})
            continue
        known_ids = {e.id for e in entries} | {e.id for e in draft.entries}
        if entry.replaced_by and entry.replaced_by not in known_ids:
            report["rejected"].append({"id": entry.id, "reason": f"replaced_by:{entry.replaced_by}"})
            continue
        origins = tuple(dict.fromkeys((*(current.origins if current else ()), *entry.origins)))
        verifications = tuple(dict.fromkeys(
            (*(current.verifications if current else ()), *entry.verifications)
        ))
        merged = replace(entry, source=source, origins=origins, verifications=verifications)
        if current is None:
            positions[entry.id] = len(entries)
            entries.append(merged)
            report["added"].append(entry.id)
        else:
            entries[positions[entry.id]] = merged
            report["updated"].append(entry.id)
    return Catalog(tuple(entries), base.path), report


def draft_from_notes(notes: Notes) -> dict[str, Catalog]:
    """notes.json の用語集を台帳の下書きにする (出典ごとに分ける)。

    AI が書いた用語は下書き (draft)、人が書いた用語は候補 (candidate) として取り込む。
    """
    drafts: dict[str, list[CatalogEntry]] = {SOURCE_AI: [], SOURCE_HUMAN: []}
    for entry in notes.glossary:
        drafts[entry.source].append(
            CatalogEntry(
                id=entry.term,
                name=entry.term,
                kind=KIND_TERM,
                definition=entry.definition,
                status=STATUS_DRAFT if entry.source == SOURCE_AI else STATUS_CANDIDATE,
                source=entry.source,
            )
        )
    return {source: Catalog(tuple(items)) for source, items in drafts.items() if items}


def catalog_status(catalog: Catalog) -> dict:
    """状態ごとの件数と、状態ごとの項目一覧。"""
    by_status: dict[str, list[dict]] = {s: [] for s in STATUSES}
    for entry in catalog.entries:
        by_status[entry.status].append(
            {"id": entry.id, "name": entry.name, "kind": entry.kind, "source": entry.source,
             "verified": entry.last_verification.matched if entry.last_verification else None}
        )
    return {
        "path": str(catalog.path) if catalog.path else None,
        "counts": {s: len(items) for s, items in by_status.items()},
        "entries": by_status,
    }

