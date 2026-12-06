"""説明文 (notes.json) の読み書き・結合・設計書への取り込みのテスト (#33)。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from twbdoc.cli import main
from twbdoc.commands import EXIT_INPUT_ERROR, EXIT_OK
from twbdoc.errors import InvalidFileError
from twbdoc.i18n import EN
from twbdoc.notes import (
    CalcNote,
    DashboardNote,
    GlossaryEntry,
    Notes,
    WorkbookNote,
    WorksheetNote,
    formula_hash,
    is_stale,
    load_notes,
    merge_notes,
    notes_path_for,
    notes_status,
    notes_to_dict,
    parse_notes,
    save_notes,
)
from twbdoc.parsers import parse_workbook
from twbdoc.renderers import render
from twbdoc.renderers.html import render_html


@pytest.fixture
def workbook(minimal_root):
    return parse_workbook(minimal_root, source_file="min.twb")


def _calc(workbook, display_name):
    return next(c for c in workbook.calculated_fields if c.display_name == display_name)


class TestHash:
    def test_コメントと空白と大文字小文字は無視する(self) -> None:
        assert formula_hash("SUM([A]) / 2") == formula_hash("// 説明\nsum([A])   /  2 /* x */")

    def test_式が変われば変わる(self) -> None:
        assert formula_hash("SUM([A])") != formula_hash("SUM([B])")

    def test_ハッシュがなければ古いと判定しない(self) -> None:
        assert not is_stale(CalcNote(description="x"), "SUM([A])")
        assert is_stale(CalcNote(description="x", formula_hash=formula_hash("SUM([A])")), "SUM([B])")


class TestFile:
    def test_置き場所はワークブックの隣(self, tmp_path: Path) -> None:
        assert notes_path_for(tmp_path / "売上.twbx") == tmp_path / "売上.twbdoc" / "notes.json"

    def test_無ければ_None(self, tmp_path: Path) -> None:
        assert load_notes(tmp_path / "none.json") is None

    def test_保存して読み直すと同じ(self, tmp_path: Path) -> None:
        notes = Notes(
            workbook=WorkbookNote("売上の確認", "human"),
            dashboards={"D": DashboardNote("目的", "読み方")},
            calculated_fields={"[C]": CalcNote("説明", "C", "abc", "ai")},
            glossary=(GlossaryEntry("GP", "粗利"),),
        )
        path = tmp_path / "x.twbdoc" / "notes.json"
        save_notes(path, notes)
        assert load_notes(path) == notes
        assert json.loads(path.read_text(encoding="utf-8"))["schema_version"] == 1

    @pytest.mark.parametrize(
        "data",
        [
            [],
            {"dashboards": []},
            {"dashboards": {"D": {"purpose": 1}}},
            {"calculated_fields": {"[C]": {"source": "robot"}}},
            {"glossary": [{"definition": "x"}]},
            {"workbook": "x"},
        ],
    )
    def test_形が不正ならエラー(self, data) -> None:
        with pytest.raises(InvalidFileError):
            parse_notes(data)

    def test_壊れた_JSON_はエラー(self, tmp_path: Path) -> None:
        path = tmp_path / "notes.json"
        path.write_text("{", encoding="utf-8")
        with pytest.raises(InvalidFileError):
            load_notes(path)

    def test_省略した項目は空(self) -> None:
        notes = parse_notes({})
        assert notes.is_empty()
        assert notes_to_dict(notes)["dashboards"] == {}


class TestMerge:
    def test_ハッシュと表示名を付けて_ai_で保存する(self, workbook) -> None:
        rate = _calc(workbook, "利益率")
        draft = parse_notes({"calculated_fields": {rate.name: {"description": "利益の割合"}}})
        merged, report = merge_notes(None, draft, workbook)
        note = merged.calculated_fields[rate.name]
        assert note == CalcNote("利益の割合", "利益率", formula_hash(rate.raw_formula), "ai")
        assert report["updated"] == [f"calc:{rate.name}"]

    def test_人が書いた項目は上書きしない(self, workbook) -> None:
        rate = _calc(workbook, "利益率")
        dash = workbook.dashboards[0].name
        existing = Notes(
            workbook=WorkbookNote("人の目的", "human"),
            dashboards={dash: DashboardNote("人の説明", source="human")},
            calculated_fields={rate.name: CalcNote("人の説明", source="human")},
            glossary=(GlossaryEntry("GP", "人の定義", "human"),),
        )
        draft = parse_notes({
            "workbook": {"purpose": "AI"},
            "dashboards": {dash: {"purpose": "AI"}},
            "calculated_fields": {rate.name: {"description": "AI"}},
            "glossary": [{"term": "GP", "definition": "AI"}, {"term": "LOD", "definition": "AI"}],
        })
        merged, report = merge_notes(existing, draft, workbook)
        assert merged.workbook.purpose == "人の目的"
        assert merged.dashboards[dash].purpose == "人の説明"
        assert merged.calculated_fields[rate.name].description == "人の説明"
        assert [(g.term, g.definition) for g in merged.glossary] == [("GP", "人の定義"), ("LOD", "AI")]
        assert len(report["skipped_human"]) == 4
        assert report["updated"] == ["term:LOD"]

    def test_利用者が書いた説明は_human_で上書きする(self, workbook) -> None:
        rate = _calc(workbook, "利益率")
        existing = Notes(calculated_fields={rate.name: CalcNote("古い", source="human")})
        draft = parse_notes({"calculated_fields": {rate.name: {"description": "新しい"}}})
        merged, report = merge_notes(existing, draft, workbook, source="human")
        assert merged.calculated_fields[rate.name].description == "新しい"
        assert merged.calculated_fields[rate.name].source == "human"
        assert report["skipped_human"] == []

    def test_ワークブックにない名前は取り込まない(self, workbook) -> None:
        draft = parse_notes({
            "dashboards": {"存在しない": {"purpose": "x"}},
            "calculated_fields": {"[Nope]": {"description": "x"}},
        })
        merged, report = merge_notes(None, draft, workbook)
        assert merged.is_empty()
        assert sorted(report["unknown"]) == ["calc:[Nope]", "dashboard:存在しない"]

    def test_既存の_ai_の項目は残し_下書きの分だけ更新する(self, workbook) -> None:
        rate, judge = _calc(workbook, "利益率"), _calc(workbook, "利益率判定")
        existing = Notes(calculated_fields={judge.name: CalcNote("判定の説明")})
        draft = parse_notes({"calculated_fields": {rate.name: {"description": "率"}}})
        merged, _ = merge_notes(existing, draft, workbook)
        assert set(merged.calculated_fields) == {rate.name, judge.name}


class TestCaptionsAndDescriptions:
    """アクセシビリティの説明 (#82): ワークシートのキャプションと、ダッシュボードに置く説明。"""

    def test_読み書きの往復(self, tmp_path: Path) -> None:
        notes = Notes(
            dashboards={"D": DashboardNote("目的", description="説明のテキスト")},
            worksheets={"売上推移": WorksheetNote("月ごとの売上", "human")},
        )
        path = tmp_path / "notes.json"
        save_notes(path, notes)
        assert load_notes(path) == notes
        assert json.loads(path.read_text(encoding="utf-8"))["worksheets"] == {
            "売上推移": {"caption": "月ごとの売上", "source": "human"}
        }

    def test_古い_notes_json_も読める(self) -> None:
        notes = parse_notes({"dashboards": {"D": {"purpose": "x"}}})
        assert notes.dashboards["D"].description == ""
        assert notes.worksheets == {}

    @pytest.mark.parametrize("data", [
        {"worksheets": {"A": {"caption": 1}}},
        {"worksheets": ["A"]},
        {"dashboards": {"D": {"description": ["x"]}}},
    ])
    def test_不正な形はエラー(self, data) -> None:
        with pytest.raises(InvalidFileError):
            parse_notes(data)

    def test_説明だけの下書きは目的を消さない(self, workbook) -> None:
        dash = workbook.dashboards[0].name
        existing = Notes(dashboards={dash: DashboardNote("目的", "読み方")})
        draft = parse_notes({"dashboards": {dash: {"description": "説明"}}})
        merged, report = merge_notes(existing, draft, workbook)
        assert merged.dashboards[dash] == DashboardNote("目的", "読み方", "ai", "説明")
        assert report["updated"] == [f"dashboard:{dash}"]

    def test_キャプションの結合_人の項目と未知のシート(self, workbook) -> None:
        existing = Notes(worksheets={"単独シート": WorksheetNote("人のキャプション", "human")})
        draft = parse_notes({"worksheets": {
            "売上推移": {"caption": "AI のキャプション"},
            "単独シート": {"caption": "AI"},
            "無いシート": {"caption": "AI"},
        }})
        merged, report = merge_notes(existing, draft, workbook)
        assert merged.worksheets["売上推移"] == WorksheetNote("AI のキャプション", "ai")
        assert merged.worksheets["単独シート"].caption == "人のキャプション"
        assert report == {
            "updated": ["worksheet:売上推移"],
            "skipped_human": ["worksheet:単独シート"],
            "unknown": ["worksheet:無いシート"],
        }

    def test_状態(self, workbook) -> None:
        notes = Notes(worksheets={"売上推移": WorksheetNote("x", "human"), "消えたシート": WorksheetNote("x")})
        status = notes_status(notes, workbook)
        assert {w["name"]: w["state"] for w in status["worksheets"]} == {
            "売上推移": "human", "単独シート": "missing",
        }
        assert "worksheet:消えたシート" in status["orphans"]

    def test_設計書にダッシュボードに置く説明を出す(self) -> None:
        from twbdoc.renderers.notes import render_dashboard_note

        text = "\n".join(render_dashboard_note(DashboardNote(description="使い方の説明")))
        assert "ダッシュボードに置く説明: 使い方の説明" in text


class TestStatus:
    def test_状態(self, workbook) -> None:
        rate, judge, moving = (_calc(workbook, n) for n in ("利益率", "利益率判定", "移動平均売上"))
        notes = Notes(
            calculated_fields={
                rate.name: CalcNote("x", formula_hash=formula_hash(rate.raw_formula)),
                judge.name: CalcNote("x", formula_hash="0000", source="human"),
                "[Gone]": CalcNote("x"),
            },
        )
        status = notes_status(notes, workbook)
        states = {c["display_name"]: c["state"] for c in status["calculated_fields"]}
        assert states == {"利益率": "ai", "利益率判定": "stale", "移動平均売上": "missing"}
        assert status["dashboards"][0]["state"] == "missing"
        assert status["workbook"] == "missing"
        assert status["orphans"] == ["calc:[Gone]"]
        assert moving.name not in notes.calculated_fields


class TestRender:
    def _notes(self, workbook, stale: bool = False) -> Notes:
        rate = _calc(workbook, "利益率")
        return Notes(
            workbook=WorkbookNote("地域別の売上と利益を確認する"),
            dashboards={workbook.dashboards[0].name: DashboardNote("経営会議用", "左上から見る\n色は利益率", "human")},
            calculated_fields={
                rate.name: CalcNote("利益を売上で割った割合",
                                    formula_hash="0" * 16 if stale else formula_hash(rate.raw_formula)),
            },
            glossary=(GlossaryEntry("利益率", "利益 ÷ 売上"),),
        )

    def test_notes_がなければ今までと同じ(self, workbook) -> None:
        assert render(workbook, notes=None) == render(workbook)
        assert "AI による説明" not in render(workbook)

    def test_説明を載せて_AI_と明記する(self, workbook) -> None:
        markdown = render(workbook, notes=self._notes(workbook))
        assert "### 1.1 目的" in markdown and "### 1.2 用語集" in markdown
        assert "> AI による説明 — 生成 AI が書いた説明です" in markdown
        assert "> 地域別の売上と利益を確認する" in markdown
        assert "> 利益を売上で割った割合" in markdown
        assert "| 利益率 | 利益 ÷ 売上 | AI |" in markdown
        # 人が書いた説明には AI の表示を付けない
        assert "> 説明\n>\n> 目的: 経営会議用\n>\n> 読み方: 左上から見る\n> 色は利益率" in markdown
        assert "説明が古い可能性" not in markdown

    def test_式が変わっていれば古いと表示する(self, workbook) -> None:
        markdown = render(workbook, notes=self._notes(workbook, stale=True))
        assert "説明が古い可能性があります" in markdown

    def test_英語(self, workbook) -> None:
        markdown = render(workbook, t=EN, notes=self._notes(workbook, stale=True))
        assert "> AI-written description — Written by generative AI." in markdown
        assert "### 1.2 Glossary" in markdown
        assert "It may be out of date." in markdown

    def test_HTML_では引用ブロックになる(self, workbook) -> None:
        html = render_html(render(workbook, notes=self._notes(workbook)), title="x")
        assert "<blockquote><p>AI による説明 — " in html


class TestCommand:
    def _setup(self, tmp_path: Path, xml: str) -> Path:
        path = tmp_path / "min.twb"
        path.write_text(xml, encoding="utf-8")
        return path

    def test_設計書生成で_notes_json_を取り込む(self, tmp_path, minimal_twb_xml) -> None:
        book = self._setup(tmp_path, minimal_twb_xml)
        save_notes(notes_path_for(book), Notes(workbook=WorkbookNote("ワークブックの目的")))
        out = tmp_path / "out"
        assert main([str(book), "--output", str(out), "--no-sample", "--lang", "ja"]) == EXIT_OK
        markdown = next(out.glob("*/*.md")).read_text(encoding="utf-8-sig")
        assert "> ワークブックの目的" in markdown

    def test_壊れた_notes_json_は警告して無視する(self, tmp_path, minimal_twb_xml, capsys) -> None:
        book = self._setup(tmp_path, minimal_twb_xml)
        path = notes_path_for(book)
        path.parent.mkdir()
        path.write_text("{", encoding="utf-8")
        assert main([str(book), "--output", str(tmp_path / "out"), "--no-sample"]) == EXIT_OK
        assert "notes" in capsys.readouterr().err

    def test_status_と_apply(self, tmp_path, minimal_twb_xml, capsys) -> None:
        book = self._setup(tmp_path, minimal_twb_xml)
        assert main(["notes", "status", str(book)]) == EXIT_OK
        status = json.loads(capsys.readouterr().out)
        assert status["exists"] is False
        name = status["calculated_fields"][0]["name"]

        draft = tmp_path / "notes.draft.json"
        draft.write_text(json.dumps({"calculated_fields": {name: {"description": "説明"}}}), encoding="utf-8")
        assert main(["notes", "apply", str(book), "--draft", str(draft), "--dry-run"]) == EXIT_OK
        assert json.loads(capsys.readouterr().out)["saved"] is False
        assert not notes_path_for(book).exists()

        assert main(["notes", "apply", str(book), "--draft", str(draft)]) == EXIT_OK
        result = json.loads(capsys.readouterr().out)
        assert result["saved"] is True and result["updated"] == [f"calc:{name}"]
        saved = load_notes(notes_path_for(book))
        assert saved.calculated_fields[name].formula_hash

        assert main(["notes", "status", str(book)]) == EXIT_OK
        states = {c["name"]: c["state"] for c in json.loads(capsys.readouterr().out)["calculated_fields"]}
        assert states[name] == "ai"

    def test_studio_で未保存ならエラー(self, monkeypatch, minimal_twb_xml) -> None:
        from twbdoc.live import studio

        class FakeClient:
            def workbook(self) -> dict:
                return {"title": "新規", "location": None}

            def document(self) -> bytes:
                return minimal_twb_xml.encode("utf-8")

        monkeypatch.setattr(studio, "connect", lambda workbook=None: FakeClient())
        assert main(["notes", "status", "--studio"]) == EXIT_INPUT_ERROR

    def test_studio_の保存先の隣を使う(self, monkeypatch, tmp_path, minimal_twb_xml, capsys) -> None:
        from twbdoc.live import studio

        location = tmp_path / "編集中.twbx"

        class FakeClient:
            def workbook(self) -> dict:
                return {"title": "編集中", "location": str(location)}

            def document(self) -> bytes:
                return minimal_twb_xml.encode("utf-8")

        monkeypatch.setattr(studio, "connect", lambda workbook=None: FakeClient())
        assert main(["notes", "status", "--studio"]) == EXIT_OK
        assert json.loads(capsys.readouterr().out)["notes_file"] == str(notes_path_for(location))

    def test_下書きが不正ならエラー(self, tmp_path, minimal_twb_xml) -> None:
        book = self._setup(tmp_path, minimal_twb_xml)
        draft = tmp_path / "bad.json"
        draft.write_text('{"glossary": "x"}', encoding="utf-8")
        assert main(["notes", "apply", str(book), "--draft", str(draft)]) == EXIT_INPUT_ERROR
