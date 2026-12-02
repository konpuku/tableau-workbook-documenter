"""意味の台帳 (twbdoc-catalog.json) を使う CI ルールと、ワークブック横断の照合。

- ワークブック 1 冊 × 台帳 (`check` / `review` / `fix-plan` / Live CI / `catalog scan`):
  catalog-not-using-certified, catalog-definition-conflict, catalog-deprecated
- 複数のワークブック同士 (`catalog scan` のみ):
  catalog-same-formula, catalog-same-name

式の比較は表示名で書いた式 (CalculatedField.formula) を catalog.formula_fingerprint で
正規化して行う。内部名 ([Calculation_123] など) はワークブックごとに違うため使わない。
ほかの計算への参照はその式に展開してから比べるため、参照先の名前を変えても結果は変わらない。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..catalog import (
    KIND_TERM,
    STATUS_CERTIFIED,
    STATUS_DEPRECATED,
    Catalog,
    CatalogEntry,
    display_formula,
    formula_fingerprint,
    is_trivial_formula,
    name_key,
)
from ..i18n import JA, Translator
from ..model import Workbook
from .rules import (
    EDIT_CALC_TOOLS,
    RENAME_FIELD_TOOLS,
    SEVERITY_INFO,
    SEVERITY_ORDER,
    SEVERITY_WARNING,
    Finding,
    _make,
    count_by_severity,
)

if TYPE_CHECKING:
    from .config import CheckConfig

CATALOG_RULE_IDS = (
    "catalog-not-using-certified",
    "catalog-definition-conflict",
    "catalog-deprecated",
)
SCAN_RULE_IDS = ("catalog-same-formula", "catalog-same-name")
SCAN_SCHEMA_VERSION = 1


class _CatalogIndex:
    """台帳の項目を名前 (同義語を含む) と式のハッシュで引けるようにする。"""

    def __init__(self, catalog: Catalog) -> None:
        defined = [e for e in catalog.entries if e.kind != KIND_TERM]
        self.by_name: dict[str, CatalogEntry] = {}
        for entry in defined:
            for name in entry.names():
                self.by_name.setdefault(name_key(name), entry)
        # 台帳の式どうしの参照 ([利益率] > 0.1 など) も展開して比べる
        definitions = {
            name_key(name): entry.formula
            for entry in defined
            if entry.formula
            for name in entry.names()
        }
        self.fingerprints: dict[str, frozenset[str]] = {}
        self.by_hash: dict[str, CatalogEntry] = {}
        for entry in defined:
            if not entry.formula:
                continue
            prints = _fingerprints(entry.formula, definitions, entry.name)
            self.fingerprints[entry.id] = prints
            for fingerprint in prints:
                current = self.by_hash.get(fingerprint)
                # 同じ式の項目が複数あれば、認定済みを優先する
                if current is None or (
                    current.status != STATUS_CERTIFIED and entry.status == STATUS_CERTIFIED
                ):
                    self.by_hash[fingerprint] = entry
        self.ids = {e.id: e for e in catalog.entries}

    def find(self, prints: frozenset[str]) -> CatalogEntry | None:
        """どちらかのハッシュが一致する台帳の項目 (認定済みを優先)。"""
        found = [self.by_hash[p] for p in sorted(prints) if p in self.by_hash]
        certified = [e for e in found if e.status == STATUS_CERTIFIED]
        return (certified or found or [None])[0]

    def covers_hash(self, prints: frozenset[str]) -> bool:
        return any(p in self.by_hash for p in prints)

    def covers_name(self, name: str) -> bool:
        entry = self.by_name.get(name_key(name))
        return entry is not None and bool(entry.formula)


def _definitions(workbook: Workbook) -> dict[str, str]:
    """ワークブックの計算フィールドの name_key(表示名) → 式。"""
    return {name_key(c.display_name): c.formula for c in workbook.calculated_fields}


def _fingerprints(formula: str, definitions: dict[str, str], own_name: str) -> frozenset[str]:
    """参照を展開しないハッシュと、ほかの計算への参照を展開したハッシュ。

    どちらかが一致すれば同じ式とみなす。展開は参照先の改名に強くする一方、
    片側だけが計算フィールド (もう片側は元のフィールド) の名前を展開すると
    一致しなくなるため、展開しない方も残す。
    """
    return frozenset(
        {formula_fingerprint(formula), formula_fingerprint(formula, definitions, own_name)}
    )


def catalog_findings(workbook: Workbook, catalog: Catalog, t: Translator = JA) -> list[Finding]:
    """ワークブックの計算フィールドを台帳と照らし合わせる。"""
    index = _CatalogIndex(catalog)
    definitions = _definitions(workbook)
    findings: list[Finding] = []
    for calc in workbook.calculated_fields:
        prints = _fingerprints(calc.formula, definitions, calc.display_name)
        by_name = index.by_name.get(name_key(calc.display_name))
        by_hash = index.find(prints)

        deprecated = next(
            (e for e in (by_name, by_hash) if e is not None and e.status == STATUS_DEPRECATED),
            None,
        )
        if deprecated is not None:
            successor = index.ids.get(deprecated.replaced_by)
            instead = (
                t(f"代わりに「{successor.name}」を使ってください。",
                  f"Use \"{successor.name}\" instead.")
                if successor else ""
            )
            findings.append(
                _make(
                    "catalog-deprecated",
                    SEVERITY_WARNING,
                    t("廃止予定の指標", "Deprecated metric"),
                    calc.display_name,
                    t(f"台帳で廃止予定の「{deprecated.name}」({deprecated.id}) です。",
                      f"The catalog marks \"{deprecated.name}\" ({deprecated.id}) as deprecated. ")
                    + instead,
                    t("台帳の後継の指標に置き換える。",
                      "Replace it with the successor in the catalog."),
                    ("search-workbook-fields", *EDIT_CALC_TOOLS),
                )
            )
            continue

        if (
            by_name is not None
            and by_name.formula
            and not index.fingerprints.get(by_name.id, frozenset()) & prints
        ):
            certified = by_name.status == STATUS_CERTIFIED
            findings.append(
                _make(
                    "catalog-definition-conflict",
                    SEVERITY_WARNING if certified else SEVERITY_INFO,
                    t("台帳と定義が違う指標", "Definition differs from the catalog"),
                    calc.display_name,
                    t(f"台帳の「{by_name.name}」({by_name.id}, {by_name.status}) と同じ名前ですが、"
                      f"式が違います。台帳の式: {display_formula(by_name.formula)}",
                      f"Same name as \"{by_name.name}\" ({by_name.id}, {by_name.status}) in the "
                      f"catalog, but the formula differs. Catalog formula: "
                      f"{display_formula(by_name.formula)}"),
                    t("台帳の式に合わせるか、別の指標なら名前を変える。",
                      "Match the catalog formula, or rename it if it is a different metric."),
                    ("search-workbook-fields", *EDIT_CALC_TOOLS),
                )
            )
            continue

        if (
            by_hash is not None
            and by_hash.status == STATUS_CERTIFIED
            and name_key(calc.display_name) not in {name_key(n) for n in by_hash.names()}
        ):
            findings.append(
                _make(
                    "catalog-not-using-certified",
                    SEVERITY_WARNING,
                    t("認定済みの指標と同じ計算", "Same calculation as a certified metric"),
                    calc.display_name,
                    t(f"台帳の認定済みの指標「{by_hash.name}」({by_hash.id}) と同じ式です。"
                      "同じ意味なら名前を台帳に合わせてください。",
                      f"The formula is the same as the certified metric \"{by_hash.name}\" "
                      f"({by_hash.id}). If it means the same, use the catalog name."),
                    t(f"名前を「{by_hash.name}」に変える (公開データソースにあればそれを使う)。",
                      f"Rename it to \"{by_hash.name}\" (or use it from a published data source)."),
                    RENAME_FIELD_TOOLS,
                )
            )
    return findings


# --- ワークブック横断の照合 (catalog scan) -------------------------------------------------


@dataclass(frozen=True)
class CalcOccurrence:
    workbook: str
    name: str  # 内部名
    display_name: str
    formula: str  # 表示名で書いた式
    fingerprint: str  # ほかの計算への参照を展開したハッシュ (まとめる単位)
    plain: str  # 展開しないハッシュ

    @property
    def prints(self) -> frozenset[str]:
        return frozenset({self.fingerprint, self.plain})


def occurrences(label: str, workbook: Workbook) -> list[CalcOccurrence]:
    """照合の対象にする計算フィールド (フィールドを参照しない定数の式は除く)。"""
    definitions = _definitions(workbook)
    return [
        CalcOccurrence(
            label, c.name, c.display_name, c.formula,
            formula_fingerprint(c.formula, definitions, c.display_name),
            formula_fingerprint(c.formula),
        )
        for c in workbook.calculated_fields
        if c.formula.strip() and not is_trivial_formula(c.formula)
    ]


def _where(items: list[CalcOccurrence]) -> str:
    return ", ".join(f"{o.display_name} ({o.workbook})" for o in items)


def _prints(group: list[CalcOccurrence]) -> frozenset[str]:
    return frozenset().union(*(o.prints for o in group))


def cross_workbook_findings(
    items: list[CalcOccurrence], catalog: Catalog | None, t: Translator = JA
) -> list[tuple[Finding, list[str]]]:
    """同じ式で名前が違う / 同じ名前で式が違う計算フィールドを、ワークブックをまたいで探す。

    台帳で定義済みの式・名前は、ワークブックごとのルール (catalog_findings) が扱うため除く。
    戻り値は (検出, 関係するワークブック) の組。
    """
    index = _CatalogIndex(catalog or Catalog())
    findings: list[tuple[Finding, list[str]]] = []

    by_hash: dict[str, list[CalcOccurrence]] = {}
    for item in items:
        by_hash.setdefault(item.fingerprint, []).append(item)
    for group in by_hash.values():
        workbooks = sorted({o.workbook for o in group})
        names = sorted({o.display_name for o in group}, key=name_key)
        if len(workbooks) < 2 or len({name_key(n) for n in names}) < 2:
            continue
        if index.covers_hash(_prints(group)):
            continue
        findings.append((
            _make(
                "catalog-same-formula",
                SEVERITY_WARNING,
                t("同じ式で名前が違う", "Same formula, different names"),
                " / ".join(names),
                t(f"ワークブックをまたいで同じ式に別の名前が付いています: {_where(group)}",
                  f"The same formula has different names across workbooks: {_where(group)}"),
                t("名前をそろえ、台帳に候補として登録する。",
                  "Agree on one name and add it to the catalog as a candidate."),
                RENAME_FIELD_TOOLS,
            ),
            workbooks,
        ))

    by_name: dict[str, list[CalcOccurrence]] = {}
    for item in items:
        by_name.setdefault(name_key(item.display_name), []).append(item)
    for group in by_name.values():
        workbooks = sorted({o.workbook for o in group})
        # 展開したハッシュでも展開しないハッシュでも違うときだけ「式が違う」とする
        if (
            len(workbooks) < 2
            or len({o.fingerprint for o in group}) < 2
            or len({o.plain for o in group}) < 2
        ):
            continue
        if index.covers_name(group[0].display_name):
            continue
        formulas = "; ".join(f"{o.workbook}: {display_formula(o.formula)}" for o in group)
        findings.append((
            _make(
                "catalog-same-name",
                SEVERITY_WARNING,
                t("同じ名前で式が違う", "Same name, different formulas"),
                group[0].display_name,
                t(f"ワークブックによって式が違います: {formulas}",
                  f"The formula differs between workbooks: {formulas}"),
                t("どれが正しい定義かを決めて台帳に登録し、違う意味のものは名前を変える。",
                  "Decide the right definition, add it to the catalog, and rename the "
                  "fields that mean something else."),
                ("search-workbook-fields", *EDIT_CALC_TOOLS),
            ),
            workbooks,
        ))
    return findings


def candidates(items: list[CalcOccurrence], catalog: Catalog | None) -> list[dict]:
    """2 冊以上のワークブックで使われていて、台帳にまだ無い式 (台帳の候補)。"""
    index = _CatalogIndex(catalog or Catalog())
    groups: dict[str, list[CalcOccurrence]] = {}
    for item in items:
        groups.setdefault(item.fingerprint, []).append(item)
    result = []
    for fingerprint, group in groups.items():
        workbooks = sorted({o.workbook for o in group})
        if len(workbooks) < 2 or index.covers_hash(_prints(group)):
            continue
        result.append(
            {
                "formula": display_formula(group[0].formula),
                "formula_hash": fingerprint,
                "names": sorted({o.display_name for o in group}, key=name_key),
                "workbooks": workbooks,
                "fields": [
                    {"workbook": o.workbook, "field": o.name, "display_name": o.display_name}
                    for o in group
                ],
            }
        )
    result.sort(key=lambda c: (-len(c["workbooks"]), c["names"][0]))
    return result


def scan_report(
    workbooks: list[tuple[str, Workbook]],
    catalog: Catalog | None,
    t: Translator = JA,
    config: "CheckConfig | None" = None,
    errors: list[dict] | None = None,
) -> tuple[dict, list[Finding]]:
    """`catalog scan` の結果: 台帳との照合 (ワークブックごと)、ワークブック横断の照合、台帳の候補。

    戻り値は (JSON にできる結果, 検出の一覧)。
    """
    from .config import CheckConfig

    config = config or CheckConfig()
    items: list[CalcOccurrence] = []
    pairs: list[tuple[Finding, list[str]]] = []
    for label, workbook in workbooks:
        items.extend(occurrences(label, workbook))
        if catalog is not None:
            pairs.extend((f, [label]) for f in catalog_findings(workbook, catalog, t))
    pairs.extend(cross_workbook_findings(items, catalog, t))
    # 除外・重要度の上書き (.twbdoc.json) を 1 件ずつ当てる (同じ ID が別のワークブックにもありうる)
    result: list[tuple[Finding, list[str]]] = []
    for finding, labels in pairs:
        for applied in config.apply([finding]):
            result.append((applied, labels))
    result.sort(key=lambda p: (SEVERITY_ORDER.get(p[0].severity, 9), p[0].rule, p[0].target, p[1]))
    findings = [f for f, _ in result]
    report = {
        "schema_version": SCAN_SCHEMA_VERSION,
        "catalog": str(catalog.path) if catalog is not None and catalog.path else None,
        "workbooks": [
            {"workbook": label, "calculated_fields": len(wb.calculated_fields)}
            for label, wb in workbooks
        ],
        "errors": list(errors or []),
        "summary": count_by_severity(findings),
        "findings": [{**f.to_dict(), "workbooks": w} for f, w in result],
        "candidates": candidates(items, catalog),
    }
    return report, findings
