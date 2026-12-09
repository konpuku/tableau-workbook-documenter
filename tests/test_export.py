"""export サブコマンド (renderers/export_json) のテスト。JSON の形を固定する。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from twbdoc.cli import main
from twbdoc.commands import EXIT_INPUT_ERROR, EXIT_OK
from twbdoc.model import (
    CalculatedField,
    Datasource,
    Field,
    Parameter,
    Workbook,
    WorkbookMeta,
    Worksheet,
)
from twbdoc.parsers import parse_workbook
from twbdoc.renderers.export_json import SCHEMA_VERSION, build_export

TOP_LEVEL_KEYS = {
    "schema_version", "tool", "workbook", "summary", "datasources",
    "calculated_fields", "parameters", "worksheets", "dashboards",
    "shared_filters", "actions",
}
CALC_KEYS = {
    "name", "display_name", "datasource", "datatype", "role", "calc_class",
    "formula", "raw_formula", "comment", "inline_comments", "table_calc",
    "depends_on", "depends_on_all", "referenced_by", "used_in_worksheets", "unused", "promotion",
}
FIELD_KEYS = {
    "name", "display_name", "datatype", "role", "table", "calculated", "hidden",
    "comment", "aliases", "used_in_worksheets", "referenced_by",
}
REF_KEYS = {"name", "display_name", "kind"}


@pytest.fixture
def exported(minimal_root) -> dict:
    return build_export(parse_workbook(minimal_root, source_file="min.twb"))


def _by_name(items: list[dict], display_name: str) -> dict:
    return next(item for item in items if item["display_name"] == display_name)


class TestShape:
    def test_トップレベルのキーと_schema_version(self, exported) -> None:
        assert set(exported) == TOP_LEVEL_KEYS
        assert exported["schema_version"] == SCHEMA_VERSION == 1
        assert exported["tool"]["name"] == "twbdoc"
        assert exported["workbook"]["source_file"] == "min.twb"
        assert exported["workbook"]["source"] == "file"

    def test_計算フィールドとフィールドのキー(self, exported) -> None:
        for calc in exported["calculated_fields"]:
            assert set(calc) == CALC_KEYS
            for ref in calc["depends_on"] + calc["referenced_by"]:
                assert set(ref) == REF_KEYS
        for ds in exported["datasources"]:
            for field in ds["fields"]:
                assert set(field) == FIELD_KEYS

    def test_件数の要約(self, exported) -> None:
        assert exported["summary"] == {
            "datasources": 1, "calculated_fields": 3, "parameters": 2,
            "worksheets": 2, "dashboards": 1, "actions": 3,
        }

    def test_JSON_に変換できる(self, exported) -> None:
        assert json.loads(json.dumps(exported, ensure_ascii=False)) == exported


class TestContent:
    def test_式は表示名に解決し内部名の式も持つ(self, exported) -> None:
        calc = _by_name(exported["calculated_fields"], "利益率判定")
        assert calc["name"] == "[Calculation_200]"
        assert "[利益率]" in calc["formula"]
        assert "[Calculation_100]" in calc["raw_formula"]

    def test_依存関係と参照元(self, exported) -> None:
        judge = _by_name(exported["calculated_fields"], "利益率判定")
        assert [(r["display_name"], r["kind"]) for r in judge["depends_on"]] == [
            ("利益率", "calculated_field"),
            ("上位顧客数", "parameter"),
        ]
        rate = _by_name(exported["calculated_fields"], "利益率")
        assert [r["name"] for r in rate["referenced_by"]] == ["[Calculation_200]"]

    def test_使用箇所と未使用(self, exported) -> None:
        rate = _by_name(exported["calculated_fields"], "利益率")
        assert rate["used_in_worksheets"] == ["売上推移"]
        assert rate["unused"] is False
        assert _by_name(exported["calculated_fields"], "利益率判定")["unused"] is True

    def test_昇格の判定(self, exported) -> None:
        rate = _by_name(exported["calculated_fields"], "利益率")["promotion"]
        assert rate["level"] == "aggregate" and rate["promotable"] is True
        judge = _by_name(exported["calculated_fields"], "利益率判定")["promotion"]
        assert judge["promotable"] is False
        assert [(b["code"], b["detail"]) for b in judge["blockers"]] == [
            ("parameter", "上位顧客数")
        ]

    def test_パラメーターの使用箇所(self, exported) -> None:
        top = _by_name(exported["parameters"], "上位顧客数")
        assert top["used_in_worksheets"] == ["売上推移"]
        assert [r["display_name"] for r in top["referenced_by"]] == ["利益率判定"]
        assert top["range"] == {"min": "5", "max": "20", "step": "5"}
        region = _by_name(exported["parameters"], "地域選択")
        assert region["members"][0] == {"value": '"east"', "alias": "東"}

    def test_ワークシートの項目_フィルター_ダッシュボード(self, exported) -> None:
        sheet = next(s for s in exported["worksheets"] if s["name"] == "売上推移")
        kinds = {r["display_name"]: r["kind"] for r in sheet["fields"]}
        assert kinds["利益率"] == "calculated_field"
        assert kinds["上位顧客数"] == "parameter"
        assert sheet["dashboards"] == ["売上ダッシュボード"]
        region_filter = sheet["filters"][0]
        assert region_filter["column_ref"].endswith("[none:Region:nk]")
        assert region_filter["members"] == ["East", "West"]
        dash = exported["dashboards"][0]
        assert "売上推移" in dash["worksheets"]

    def test_ダッシュボードの読み上げ順のオブジェクトと説明(self, exported) -> None:
        dash = exported["dashboards"][0]
        assert [o["type"] for o in dash["objects"]] == ["title", "worksheet", "filter", "text"]
        assert dash["objects"][1]["name"] == "売上推移"
        assert dash["objects"][2]["field"] == "利益率"
        assert dash["objects"][3]["text"] == "注釈テキスト"
        # 先頭 (タイトルの次) がビューなので、説明のテキストは無い
        assert dash["description"] == ""
        sheet = next(s for s in exported["worksheets"] if s["name"] == "売上推移")
        assert sheet["caption"] == ""
        assert sheet["caption_shown"] is False

    def test_非表示のフィールド(self, exported) -> None:
        fields = exported["datasources"][0]["fields"]
        assert next(f for f in fields if f["name"] == "[RowID]")["hidden"] is True

    def test_アクション(self, exported) -> None:
        assert [a["caption"] for a in exported["actions"]][1] == "詳細ページへ"


class TestLineage:
    def _workbook(self) -> Workbook:
        def calc(name: str, deps: tuple[str, ...]) -> CalculatedField:
            return CalculatedField(
                name=name, caption=name.strip("[]"), formula="", raw_formula="",
                depends_on=deps,
            )

        return Workbook(
            meta=WorkbookMeta(source_file="x.twb"),
            datasources=(Datasource(name="ds", fields=(Field(name="[Sales]"),)),),
            parameters=(Parameter(name="[P]", caption="閾値"),),
            calculated_fields=(
                calc("[A]", ("[Sales]",)),
                calc("[B]", ("[A]", "[Parameters].[P]")),
                calc("[C]", ("[B]", "[A]")),
                calc("[Loop]", ("[Loop]",)),
            ),
            worksheets=(Worksheet(name="S", used_columns=("[C]",)),),
        )

    def test_たどった依存をすべて重複なしで持つ(self) -> None:
        data = build_export(self._workbook())
        c = _by_name(data["calculated_fields"], "C")
        assert [r["name"] for r in c["depends_on_all"]] == ["[B]", "[A]", "[Sales]", "[P]"]
        assert _by_name(c["depends_on_all"], "閾値")["kind"] == "parameter"

    def test_パラメーター参照はデータソース名を外して対応づける(self) -> None:
        data = build_export(self._workbook())
        p = data["parameters"][0]
        assert [r["name"] for r in p["referenced_by"]] == ["[B]"]

    def test_自己参照でも止まる(self) -> None:
        data = build_export(self._workbook())
        assert _by_name(data["calculated_fields"], "Loop")["depends_on_all"] == []

    def test_未知の参照は_unknown(self) -> None:
        workbook = self._workbook()
        data = build_export(
            Workbook(
                meta=workbook.meta,
                calculated_fields=(
                    CalculatedField(name="[X]", caption="X", formula="", raw_formula="",
                                    depends_on=("[Nowhere]",)),
                ),
            )
        )
        assert data["calculated_fields"][0]["depends_on"] == [
            {"name": "[Nowhere]", "display_name": "Nowhere", "kind": "unknown"}
        ]


class TestCommand:
    def _write(self, tmp_path: Path, xml: str) -> Path:
        path = tmp_path / "min.twb"
        path.write_text(xml, encoding="utf-8")
        return path

    def test_標準出力に_JSON(self, tmp_path, minimal_twb_xml, capsys) -> None:
        path = self._write(tmp_path, minimal_twb_xml)
        assert main(["export", str(path)]) == EXIT_OK
        data = json.loads(capsys.readouterr().out)
        assert data["schema_version"] == SCHEMA_VERSION
        assert data["tool"]["version"]

    def test_ファイルに書き出す(self, tmp_path, minimal_twb_xml) -> None:
        path = self._write(tmp_path, minimal_twb_xml)
        out = tmp_path / "out" / "min.json"
        assert main(["export", str(path), "--output", str(out)]) == EXIT_OK
        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["workbook"]["source_file"] == "min.twb"

    def test_入力がなければエラー(self, capsys) -> None:
        assert main(["export"]) == EXIT_INPUT_ERROR

    def test_ファイルと_studio_の両方はエラー(self, tmp_path, minimal_twb_xml) -> None:
        path = self._write(tmp_path, minimal_twb_xml)
        assert main(["export", str(path), "--studio"]) == EXIT_INPUT_ERROR

    def test_存在しないファイルはエラー(self, tmp_path) -> None:
        assert main(["export", str(tmp_path / "none.twbx")]) == EXIT_INPUT_ERROR

    def test_studio_から読むと未保存フラグを持つ(self, monkeypatch, minimal_twb_xml, capsys) -> None:
        from twbdoc.live import studio

        class FakeClient:
            def workbook(self) -> dict:
                return {"title": "編集中", "unsavedChanges": True, "location": None}

            def document(self) -> bytes:
                return minimal_twb_xml.encode("utf-8")

        monkeypatch.setattr(studio, "connect", lambda workbook=None: FakeClient())
        assert main(["export", "--studio"]) == EXIT_OK
        data = json.loads(capsys.readouterr().out)
        assert data["workbook"]["source"] == "studio"
        assert data["workbook"]["source_file"] == "編集中.twb"
        assert data["workbook"]["unsaved"] is True

    def test_studio_に接続できなければ_6(self, monkeypatch) -> None:
        from twbdoc.commands import EXIT_STUDIO_UNAVAILABLE
        from twbdoc.live import studio

        def fail(workbook=None):
            raise studio.StudioUnavailable("not running")

        monkeypatch.setattr(studio, "connect", fail)
        assert main(["export", "--studio"]) == EXIT_STUDIO_UNAVAILABLE
