"""意味の台帳 (catalog.py)・台帳のルール (ci/catalog_rules.py)・`twbdoc catalog` のテスト (#45)。"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from twbdoc.catalog import (
    CATALOG_FILE_NAME,
    Catalog,
    CatalogEntry,
    Origin,
    canonical_formula,
    draft_from_notes,
    find_catalog,
    formula_fingerprint,
    load_catalog,
    merge_catalog,
    name_key,
    parse_catalog,
    save_catalog,
)
from twbdoc.ci.catalog_rules import (
    CATALOG_RULE_IDS,
    catalog_findings,
    scan_report,
    search_catalog,
)
from twbdoc.ci.config import CheckConfig
from twbdoc.ci.report import scan_to_markdown, scan_to_text
from twbdoc.ci.rules import RULE_IDS, run_checks
from twbdoc.cli import main
from twbdoc.commands import EXIT_CHECK_FAILED, EXIT_INPUT_ERROR, EXIT_OK
from twbdoc.errors import InvalidFileError
from twbdoc.i18n import EN
from twbdoc.live.runner import LiveRunner
from twbdoc.live.source import FileSource
from twbdoc.model import CalculatedField, Workbook, WorkbookMeta
from twbdoc.notes import GlossaryEntry, Notes

PROFIT_RATIO = "SUM([利益]) / SUM([売上])"


def _calc(caption: str, formula: str, name: str = "") -> CalculatedField:
    name = name or f"[Calculation_{caption}]"
    return CalculatedField(name=name, caption=caption, formula=formula, raw_formula=formula)


def _workbook(*calcs: CalculatedField, source_file: str = "book.twb") -> Workbook:
    return Workbook(meta=WorkbookMeta(source_file=source_file), calculated_fields=calcs)


def _entry(entry_id: str, name: str, formula: str = "", **kwargs) -> CatalogEntry:
    kwargs.setdefault("status", "certified")
    kwargs.setdefault("source", "human")
    return CatalogEntry(id=entry_id, name=name, formula=formula, **kwargs)


def _rules(findings) -> list[tuple[str, str]]:
    return [(f.rule, f.target) for f in findings]


class TestNormalize:
    def test_空白_大文字小文字_コメント_データソース名の違いを吸収する(self) -> None:
        a = "SUM([利益]) / SUM([売上])"
        b = "sum( [利益] )/SUM([federated.abc].[売上]) // 利益率"
        assert canonical_formula(a) == canonical_formula(b)
        assert formula_fingerprint(a) == formula_fingerprint(b)

    def test_文字列の中身と語の区切りは残す(self) -> None:
        assert canonical_formula("IF [R] = 'East  X' THEN 1 END") == "if[r]='East  X'then 1 end"
        assert formula_fingerprint("[R] = 'East'") != formula_fingerprint("[R] = 'EAST'")

    def test_ほかの計算への参照は展開して比べる(self) -> None:
        a = {name_key("利益率"): PROFIT_RATIO}
        b = {name_key("粗利率"): PROFIT_RATIO}
        assert formula_fingerprint("[利益率] > 0.1", a) == formula_fingerprint("[粗利率] > 0.1", b)

    def test_循環する参照でも止まる(self) -> None:
        defs = {name_key("A"): "[B] + 1", name_key("B"): "[A] + 1"}
        assert formula_fingerprint("[A]", defs, "A")

    def test_名前の照合は全角半角と空白を無視する(self) -> None:
        assert name_key("Ｐｒｏｆｉｔ　Ratio") == name_key("profit ratio") == "profitratio"


class TestFile:
    def test_保存して読み直せる_ハッシュは保存時に付く(self, tmp_path: Path) -> None:
        entry = _entry("gross_margin", "利益率", PROFIT_RATIO, synonyms=("粗利率",), level="aggregate",
                       origins=(Origin("a.twbx", "[Calculation_1]"),))
        path = tmp_path / CATALOG_FILE_NAME
        save_catalog(path, Catalog((entry,)))
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["schema_version"] == 1
        saved = data["entries"][0]
        assert saved["formula_hash"] == formula_fingerprint(PROFIT_RATIO)
        assert "grain" not in saved and "owner" not in saved  # 空の項目は書かない
        assert saved["level"] == "aggregate"
        loaded = load_catalog(path)
        assert loaded.entries == (entry,) and loaded.path == path

    @pytest.mark.parametrize(
        "entries",
        [
            [{"id": "a", "name": "A", "status": "certified", "source": "ai"}],
            [{"id": "a", "name": "A", "status": "deprecated"}],  # 出典を省くと ai
            [{"id": "a", "name": "A"}, {"id": "a", "name": "B"}],
            [{"id": "a", "name": "A", "kind": "kpi"}],
            [{"id": "a"}],
            [{"id": "a", "name": "A", "replaced_by": "zzz"}],
            [{"id": "a", "name": "A", "synonyms": "B"}],
            [{"id": "a", "name": "A", "level": "view"}],
        ],
    )
    def test_形が正しくなければエラー(self, entries) -> None:
        with pytest.raises(InvalidFileError):
            parse_catalog({"entries": entries}, EN)

    def test_親フォルダへ遡って探す(self, tmp_path: Path) -> None:
        (tmp_path / CATALOG_FILE_NAME).write_text('{"entries": []}', encoding="utf-8")
        book = tmp_path / "sales" / "q1" / "book.twbx"
        book.parent.mkdir(parents=True)
        book.write_bytes(b"")
        assert find_catalog(book) == tmp_path / CATALOG_FILE_NAME
        assert find_catalog(tmp_path / "sales") == tmp_path / CATALOG_FILE_NAME


class TestMerge:
    def test_AI_は下書きと候補だけを足せる(self) -> None:
        draft = parse_catalog({"entries": [
            {"id": "pr", "name": "利益率", "formula": PROFIT_RATIO, "status": "candidate"},
            {"id": "x", "name": "X", "status": "certified"},
        ]}, strict=False)
        merged, report = merge_catalog(None, draft)
        assert [e.id for e in merged.entries] == ["pr"]
        assert merged.entries[0].source == "ai" and merged.entries[0].status == "candidate"
        assert report["added"] == ["pr"]
        assert report["rejected"] == [{"id": "x", "reason": "status:certified"}]

    def test_AI_は人の項目を上書きしない_人は上書きできる(self) -> None:
        existing = Catalog((_entry("pr", "利益率", PROFIT_RATIO, definition="人の定義"),))
        draft = Catalog((CatalogEntry("pr", "利益率", definition="AI の定義", status="candidate"),))
        merged, report = merge_catalog(existing, draft, source="ai")
        assert merged.entries[0].definition == "人の定義" and report["skipped_human"] == ["pr"]
        human = Catalog((replace(draft.entries[0], status="certified"),))
        merged, report = merge_catalog(existing, human, source="human")
        assert merged.entries[0].definition == "AI の定義" and merged.entries[0].source == "human"
        assert report["updated"] == ["pr"]

    def test_別の項目と同じ名前_同義語は重複として取り込まない(self) -> None:
        existing = Catalog((_entry("pr", "利益率", PROFIT_RATIO, synonyms=("粗利率",)),))
        draft = Catalog((CatalogEntry("gm", "粗利率", status="candidate"),))
        merged, report = merge_catalog(existing, draft)
        assert len(merged.entries) == 1
        assert report["rejected"] == [{"id": "gm", "reason": "same-name:pr"}]

    def test_出どころは足していく(self) -> None:
        existing = Catalog((CatalogEntry("pr", "利益率", origins=(Origin("a.twb"),)),))
        draft = Catalog((CatalogEntry("pr", "利益率", origins=(Origin("b.twb"), Origin("a.twb"))),))
        merged, _ = merge_catalog(existing, draft)
        assert merged.entries[0].origins == (Origin("a.twb"), Origin("b.twb"))

    def test_notes_の用語集を取り込む(self) -> None:
        notes = Notes(glossary=(GlossaryEntry("粗利", "売上 - 原価", "ai"), GlossaryEntry("LTV", "顧客生涯価値", "human")))
        drafts = draft_from_notes(notes)
        assert drafts["ai"].entries[0].status == "draft" and drafts["ai"].entries[0].kind == "term"
        assert drafts["human"].entries[0].status == "candidate"


class TestRules:
    CATALOG = Catalog((
        _entry("pr", "利益率", PROFIT_RATIO, synonyms=("粗利率",)),
        _entry("old", "旧売上", "SUM([売上旧])", status="deprecated", replaced_by="sales"),
        _entry("sales", "売上合計", "SUM([売上])"),
        _entry("draft", "客単価", "SUM([売上]) / COUNTD([顧客])", status="candidate", source="ai"),
        _entry("term", "利益", kind="term", status="candidate"),
    ))

    def test_ルール_ID_は_RULE_IDS_に含まれる(self) -> None:
        assert set(CATALOG_RULE_IDS) <= set(RULE_IDS)

    def test_認定済みと同じ式なら名前を合わせるよう指摘する(self) -> None:
        book = _workbook(_calc("Profit Ratio", "sum([利益])/sum([売上])"), _calc("粗利率", PROFIT_RATIO))
        findings = catalog_findings(book, self.CATALOG, EN)
        assert _rules(findings) == [("catalog-not-using-certified", "Profit Ratio")]  # 同義語は OK
        assert findings[0].severity == "warning" and '"利益率"' in findings[0].message

    def test_同じ名前で式が違えば指摘する_候補なら情報(self) -> None:
        book = _workbook(_calc("利益率", "SUM([利益]) / SUM([数量])"), _calc("客単価", "AVG([売上])"))
        findings = {f.target: f for f in catalog_findings(book, self.CATALOG, EN)}
        assert findings["利益率"].rule == "catalog-definition-conflict"
        assert findings["利益率"].severity == "warning"
        assert findings["客単価"].severity == "info"

    def test_廃止予定は後継の名前を案内する(self) -> None:
        book = _workbook(_calc("売上 (旧)", "SUM([売上旧])"))
        findings = catalog_findings(book, self.CATALOG, EN)
        assert _rules(findings) == [("catalog-deprecated", "売上 (旧)")]
        assert '"売上合計"' in findings[0].message

    def test_候補と同じ式なら情報として知らせる(self) -> None:
        book = _workbook(_calc("平均客単価", "sum([売上])/countd([顧客])"))
        findings = catalog_findings(book, self.CATALOG, EN)
        assert _rules(findings) == [("catalog-matches-candidate", "平均客単価")]
        assert findings[0].severity == "info" and "candidate" in findings[0].message

    def test_台帳どおりなら指摘しない_用語は照合しない(self) -> None:
        book = _workbook(_calc("利益率", PROFIT_RATIO), _calc("利益", "SUM([Profit])"))
        assert catalog_findings(book, self.CATALOG, EN) == []

    def test_run_checks_は設定に付いた台帳を使い_off_にできる(self) -> None:
        book = _workbook(_calc("Profit Ratio", PROFIT_RATIO))
        config = CheckConfig(catalog=self.CATALOG)
        assert "catalog-not-using-certified" in {f.rule for f in run_checks(book, EN, config=config)}
        off = replace(config, severities={"catalog-not-using-certified": "off"})
        assert "catalog-not-using-certified" not in {f.rule for f in run_checks(book, EN, config=off)}
        assert "catalog-not-using-certified" not in {f.rule for f in run_checks(book, EN)}


class TestFind:
    CATALOG = Catalog((
        _entry("pr", "利益率", PROFIT_RATIO, synonyms=("粗利率",), definition="売上に対する利益の割合"),
        _entry("pr2", "利益率 (速報)", PROFIT_RATIO, status="candidate", source="ai"),
        _entry("hi", "高利益", "[利益率] > 0.1"),
        _entry("aov", "客単価", "SUM([売上]) / COUNTD([顧客])", definition="1 人あたりの売上"),
    ))

    def _ids(self, matches) -> list[str]:
        return [m["id"] for m in matches]

    def test_名前_同義語_一部_説明で探す(self) -> None:
        assert self._ids(search_catalog(self.CATALOG, "利益率"))[0] == "pr"
        assert search_catalog(self.CATALOG, "粗利率")[0]["match"] == ["synonym"]
        # 一部一致どうしは認定済みが先 (同じなら名前順)
        assert self._ids(search_catalog(self.CATALOG, "利益")) == ["pr", "hi", "pr2"]
        assert search_catalog(self.CATALOG, "1 人あたり")[0]["match"] == ["definition"]
        assert search_catalog(self.CATALOG, "在庫") == []

    def test_式で探し_認定済みを先に並べる(self) -> None:
        matches = search_catalog(self.CATALOG, formula="sum([利益])/sum([売上])")
        assert self._ids(matches) == ["pr", "pr2"]
        assert matches[0]["match"] == ["formula"] and matches[0]["status"] == "certified"

    def test_台帳の指標を参照する式も展開して探す(self) -> None:
        assert self._ids(search_catalog(self.CATALOG, formula="[粗利率] > 0.1")) == ["hi"]


class TestScan:
    def _report(self, catalog=None, config=None, **books):
        workbooks = [(label, _workbook(*calcs)) for label, calcs in books.items()]
        report, _ = scan_report(workbooks, catalog, EN, config)
        return report

    def test_同じ式で名前が違う_同じ名前で式が違う(self) -> None:
        report = self._report(
            a=[_calc("利益率", PROFIT_RATIO), _calc("移動平均", "WINDOW_AVG(SUM([売上]), -2, 0)")],
            b=[_calc("粗利率", PROFIT_RATIO), _calc("移動平均", "WINDOW_AVG(SUM([売上]), -3, 0)")],
        )
        found = {(f["rule"], f["target"]): f for f in report["findings"]}
        assert found[("catalog-same-formula", "利益率 / 粗利率")]["workbooks"] == ["a", "b"]
        assert ("catalog-same-name", "移動平均") in found
        assert report["summary"]["warning"] == 2

    def test_参照先の改名だけなら同じ名前の式の違いにしない(self) -> None:
        report = self._report(
            a=[_calc("利益率", PROFIT_RATIO), _calc("高利益", "[利益率] > 0.1")],
            b=[_calc("粗利率", PROFIT_RATIO), _calc("高利益", "[粗利率] > 0.1")],
        )
        assert [f["rule"] for f in report["findings"]] == ["catalog-same-formula"]

    def test_定数の式と_1_冊だけの重複は対象外(self) -> None:
        report = self._report(
            a=[_calc("ゼロ", "0"), _calc("A", PROFIT_RATIO), _calc("B", PROFIT_RATIO)],
            b=[_calc("零", "0")],
        )
        assert report["findings"] == [] and report["candidates"] == []

    def test_台帳の候補_台帳にある式は候補にも横断の指摘にもしない(self) -> None:
        books = dict(a=[_calc("利益率", PROFIT_RATIO)], b=[_calc("粗利率", PROFIT_RATIO)])
        report = self._report(**books)
        assert report["candidates"][0]["names"] == ["利益率", "粗利率"]
        assert report["candidates"][0]["fields"][0]["workbook"] == "a"
        catalog = Catalog((_entry("pr", "利益率", PROFIT_RATIO),))
        report = self._report(catalog, **books)
        assert report["candidates"] == []
        assert [(f["rule"], f["workbooks"]) for f in report["findings"]] == [
            ("catalog-not-using-certified", ["b"])
        ]

    def test_候補に分類を付け_昇格できない式は分ける(self) -> None:
        moving = "WINDOW_AVG(SUM([売上]), -2, 0)"
        report = self._report(
            a=[_calc("利益率", PROFIT_RATIO), _calc("移動平均", moving)],
            b=[_calc("粗利率", PROFIT_RATIO), _calc("3か月平均", moving)],
        )
        [candidate] = report["candidates"]
        assert (candidate["level"], candidate["promotable"]) == ("aggregate", True)
        [blocked] = report["not_promotable"]
        assert blocked["names"] == ["3か月平均", "移動平均"]
        assert blocked["level"] == "table_calc"
        assert [b["code"] for b in blocked["blockers"]] == ["table_calc"]
        text = scan_to_text(report, EN)
        assert "利益率 / 粗利率 [Aggregate]" in text
        assert "Not promotable (depends on the view context): 1" in text
        markdown = scan_to_markdown(report, EN)
        assert "### Not promotable" in markdown
        assert "| Table calculation | Table calculations depend on the view layout" in markdown

    def test_設定の除外が効く(self) -> None:
        config = CheckConfig(severities={"catalog-same-formula": "off"})
        report = self._report(config=config, a=[_calc("利益率", PROFIT_RATIO)], b=[_calc("粗利率", PROFIT_RATIO)])
        assert report["findings"] == []


class TestCommands:
    def _project(self, tmp_path: Path, xml: str) -> Path:
        project = tmp_path / "project"
        (project / "sales").mkdir(parents=True)
        (project / "a.twb").write_text(xml, encoding="utf-8")
        renamed = xml.replace(
            "caption='利益率' datatype='real' name='[Calculation_100]'",
            "caption='粗利率' datatype='real' name='[Calculation_100]'",
        )
        assert renamed != xml
        (project / "sales" / "b.twb").write_text(renamed, encoding="utf-8")
        return project

    def _write_catalog(self, project: Path, entries: list[dict]) -> Path:
        path = project / CATALOG_FILE_NAME
        path.write_text(json.dumps({"entries": entries}, ensure_ascii=False), encoding="utf-8")
        return path

    def test_scan_はフォルダ配下を照合する(self, tmp_path, minimal_twb_xml, capsys) -> None:
        project = self._project(tmp_path, minimal_twb_xml)
        assert main(["catalog", "scan", str(project), "--format", "json"]) == EXIT_OK
        data = json.loads(capsys.readouterr().out)
        assert [w["workbook"] for w in data["workbooks"]] == ["a.twb", "sales/b.twb"]
        assert data["catalog"] is None
        assert any(f["rule"] == "catalog-same-formula" for f in data["findings"])
        assert main(["catalog", "scan", str(project), "--fail-on", "warning"]) == EXIT_CHECK_FAILED
        assert "catalog-same-formula" in capsys.readouterr().out

    def test_scan_は台帳を見つけて使う(self, tmp_path, minimal_twb_xml, capsys) -> None:
        project = self._project(tmp_path, minimal_twb_xml)
        self._write_catalog(project, [
            {"id": "pr", "name": "利益率", "formula": "SUM([利益])/SUM([売上])",
             "status": "certified", "source": "human"},
        ])
        assert main(["catalog", "scan", str(project), "--format", "md", "--lang", "en"]) == EXIT_OK
        out = capsys.readouterr().out
        assert "catalog-not-using-certified" in out and "sales/b.twb" in out

    def test_scan_にワークブックが無ければ入力エラー(self, tmp_path, capsys) -> None:
        assert main(["catalog", "scan", str(tmp_path)]) == EXIT_INPUT_ERROR

    def test_apply_と_status(self, tmp_path, capsys, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        draft = tmp_path / "draft.json"
        draft.write_text(json.dumps({"entries": [
            {"id": "pr", "name": "利益率", "formula": PROFIT_RATIO, "status": "candidate"},
        ]}, ensure_ascii=False), encoding="utf-8")
        assert main(["catalog", "apply", "--draft", str(draft), "--dry-run"]) == EXIT_OK
        assert json.loads(capsys.readouterr().out)["saved"] is False
        assert not (tmp_path / CATALOG_FILE_NAME).exists()
        assert main(["catalog", "apply", "--draft", str(draft)]) == EXIT_OK
        assert json.loads(capsys.readouterr().out)["added"] == ["pr"]
        assert main(["catalog", "status"]) == EXIT_OK
        assert json.loads(capsys.readouterr().out)["counts"]["candidate"] == 1

    def test_apply_は_notes_の用語集を取り込む(self, tmp_path, capsys) -> None:
        notes = tmp_path / "notes.json"
        notes.write_text(json.dumps({"glossary": [{"term": "粗利", "definition": "売上 - 原価"}]},
                                    ensure_ascii=False), encoding="utf-8")
        catalog = tmp_path / CATALOG_FILE_NAME
        assert main(["catalog", "apply", "--from-notes", str(notes), "--catalog", str(catalog)]) == EXIT_OK
        assert load_catalog(catalog).entries[0].kind == "term"

    def test_status_は台帳が無ければ入力エラー(self, tmp_path, capsys, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        assert main(["catalog", "status"]) == EXIT_INPUT_ERROR

    def test_find(self, tmp_path, capsys, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        assert main(["catalog", "find", "利益率"]) == EXIT_INPUT_ERROR  # 台帳が無い
        save_catalog(tmp_path / CATALOG_FILE_NAME, Catalog((_entry("pr", "利益率", PROFIT_RATIO),)))
        capsys.readouterr()
        assert main(["catalog", "find"]) == EXIT_INPUT_ERROR  # 探すものが無い
        assert main(["catalog", "find", "--formula", "SUM([利益])/SUM([売上])"]) == EXIT_OK
        data = json.loads(capsys.readouterr().out)
        assert data["certified_match"] is True and data["matches"][0]["id"] == "pr"

    def _fake_studio(self, monkeypatch, location: str | None) -> None:
        from twbdoc.live import studio

        class Client:
            def workbook(self) -> dict:
                return {"title": "Book", "location": location}

        monkeypatch.setattr(studio, "connect", lambda workbook=None: Client())

    def test_studio_では開いているワークブックのフォルダから台帳を探す(
        self, tmp_path, capsys, monkeypatch
    ) -> None:
        project = tmp_path / "project"
        (project / "sales").mkdir(parents=True)
        save_catalog(project / CATALOG_FILE_NAME, Catalog((_entry("pr", "利益率", PROFIT_RATIO),)))
        monkeypatch.chdir(tmp_path)
        self._fake_studio(monkeypatch, str(project / "sales" / "book.twbx"))
        assert main(["catalog", "find", "利益率", "--studio"]) == EXIT_OK
        assert json.loads(capsys.readouterr().out)["catalog"] == str(project / CATALOG_FILE_NAME)

    def test_studio_で未保存なら台帳を作れない(self, tmp_path, capsys, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        self._fake_studio(monkeypatch, None)
        draft = tmp_path / "draft.json"
        draft.write_text('{"entries": [{"id": "a", "name": "A"}]}', encoding="utf-8")
        assert main(["catalog", "apply", "--draft", str(draft), "--studio"]) == EXIT_INPUT_ERROR
        assert not (tmp_path / CATALOG_FILE_NAME).exists()

    def test_check_は台帳を見つけて台帳のルールを足す(self, tmp_path, minimal_twb_xml, capsys) -> None:
        project = self._project(tmp_path, minimal_twb_xml)
        self._write_catalog(project, [
            {"id": "pr", "name": "利益率", "formula": "SUM([利益])/SUM([売上])",
             "status": "certified", "source": "human"},
        ])
        assert main(["check", str(project / "sales" / "b.twb"), "--format", "json"]) == EXIT_OK
        rules = {f["rule"] for f in json.loads(capsys.readouterr().out)["findings"]}
        assert "catalog-not-using-certified" in rules

    def test_壊れた台帳は入力エラー(self, tmp_path, minimal_twb_xml, capsys) -> None:
        project = self._project(tmp_path, minimal_twb_xml)
        self._write_catalog(project, [{"id": "pr", "name": "利益率", "status": "certified"}])
        assert main(["check", str(project / "a.twb")]) == EXIT_INPUT_ERROR
        assert main(["review", str(project / "a.twb")]) == EXIT_INPUT_ERROR


class TestLive:
    def test_台帳を書き換えると検査し直す(self, tmp_path, minimal_twb_xml) -> None:
        book = tmp_path / "b.twb"
        book.write_text(minimal_twb_xml.replace("caption='利益率' datatype", "caption='粗利率' datatype"),
                        encoding="utf-8")
        runner = LiveRunner(FileSource(book), None)
        assert runner.tick()
        assert "catalog-not-using-certified" not in {f["rule"] for f in runner.snapshot_state()["findings"]}
        assert runner.snapshot_state()["catalog"] is None
        save_catalog(tmp_path / CATALOG_FILE_NAME, Catalog((_entry("pr", "利益率", PROFIT_RATIO),)))
        assert runner.tick()  # ワークブックは変わっていないが、台帳が変わったので検査し直す
        state = runner.snapshot_state()
        assert "catalog-not-using-certified" in {f["rule"] for f in state["findings"]}
        assert state["catalog"] == {
            "path": str(tmp_path / CATALOG_FILE_NAME), "entries": 1, "certified": 1,
        }
        assert not runner.tick()
