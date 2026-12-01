"""公開前レビュー (ci/review, `twbdoc review`) とまとめ直しの計画 (ci/plan, `twbdoc fix-plan`) のテスト。"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from twbdoc.ci.config import CheckConfig, load_config
from twbdoc.ci.plan import fix_plan
from twbdoc.ci.review import read_history, review_report
from twbdoc.ci.rules import run_checks
from twbdoc.cli import main
from twbdoc.commands import EXIT_INPUT_ERROR, EXIT_OK
from twbdoc.i18n import EN
from twbdoc.model import (
    CalculatedField,
    Dashboard,
    Datasource,
    Field,
    Parameter,
    Workbook,
    WorkbookMeta,
    Worksheet,
)

LONG = " + ".join(f"SUM([Sales]) * {i}" for i in range(2, 12))  # コメントのない長い式


def _calc(name: str, caption: str, formula: str) -> CalculatedField:
    return CalculatedField(
        name=name, caption=caption, formula=formula, raw_formula=formula, datasource="売上",
    )


def _workbook(**kwargs) -> Workbook:
    base = dict(
        meta=WorkbookMeta(source_file="book.twb"),
        datasources=(Datasource(name="federated.abc", caption="売上", fields=(Field(name="[Sales]"),)),),
        parameters=(Parameter(name="[Parameter 1]", caption="選択"),),
        calculated_fields=(
            _calc("[Calculation_1]", "長い式", LONG),
            _calc("[Calculation_2]", "高利益", "IF SUM([Sales]) > 0.15 THEN 'H' END"),
            _calc("[Calculation_3]", "高利益フラグ", "SUM([Sales]) > 0.15 AND SUM([Sales]) < 900"),
        ),
        worksheets=(Worksheet(name="Sheet 1", used_columns=("[Calculation_1]", "[Calculation_2]", "[Calculation_3]")),),
        dashboards=(Dashboard(name="概要"),),
    )
    base.update(kwargs)
    return Workbook(**base)


def _naming_config(tmp_path: Path) -> CheckConfig:
    path = tmp_path / ".twbdoc.json"
    path.write_text(json.dumps({"naming": {"preset": "prefix"}}), encoding="utf-8")
    return load_config(path, EN)


class TestFixPlan:
    def test_コメントのない計算式をまとめる(self) -> None:
        workbook = _workbook()
        plan = fix_plan(workbook, run_checks(workbook, EN), CheckConfig())
        comments = plan["batches"]["comments"]
        assert [i["name"] for i in comments["items"]] == ["[Calculation_1]"]
        item = comments["items"][0]
        assert item["datasource"] == "売上" and item["datasource_name"] == "federated.abc"
        assert item["raw_formula"] == LONG
        assert comments["finding_ids"] == [item["finding_id"]]

    def test_同じ数値を使う計算式を値ごとにまとめる(self) -> None:
        workbook = _workbook()
        findings = run_checks(workbook, EN)
        groups = fix_plan(workbook, findings, CheckConfig())["batches"]["magic_numbers"]
        assert [(g["value"], [c["name"] for c in g["calcs"]]) for g in groups] == [
            ("0.15", ["[Calculation_2]", "[Calculation_3]"]),
            ("900", ["[Calculation_3]"]),
        ]
        magic_ids = {f.id for f in findings if f.rule == "magic-number"}
        assert set(groups[0]["finding_ids"]) == magic_ids

    def test_除外した指摘は計画に入らない(self, tmp_path: Path) -> None:
        workbook = _workbook()
        findings = run_checks(workbook, EN)
        target = next(f for f in findings if f.rule == "magic-number" and f.target == "高利益")
        config = CheckConfig(ignore_ids=frozenset({target.id}))
        groups = fix_plan(workbook, run_checks(workbook, EN, config=config), config)["batches"]["magic_numbers"]
        assert all(c["name"] != "[Calculation_2]" for g in groups for c in g["calcs"])

    def test_許可した数値は計画に入らない(self, tmp_path: Path) -> None:
        path = tmp_path / ".twbdoc.json"
        path.write_text(json.dumps({"magic_numbers": {"allow": [900]}}), encoding="utf-8")
        config = load_config(path, EN)
        workbook = _workbook()
        groups = fix_plan(workbook, run_checks(workbook, EN, config=config), config)["batches"]["magic_numbers"]
        assert [g["value"] for g in groups] == ["0.15"]

    def test_命名の指摘を種類と内部名つきでまとめる(self, tmp_path: Path) -> None:
        config = _naming_config(tmp_path)
        workbook = _workbook()
        plan = fix_plan(workbook, run_checks(workbook, EN, config=config), config)
        items = {i["display_name"]: i for i in plan["batches"]["naming"]["items"]}
        assert items["長い式"]["name"] == "[Calculation_1]"
        assert items["長い式"]["datasource_name"] == "federated.abc"
        assert items["選択"]["kind"] == "parameter" and items["選択"]["name"] == "[Parameter 1]"
        assert items["選択"]["datasource_name"] == "Parameters"
        assert items["長い式"]["rule"] in ("naming-convention", "naming-kind-mismatch")

    def test_指摘がなければ空(self) -> None:
        workbook = _workbook(calculated_fields=())
        plan = fix_plan(workbook, run_checks(workbook, EN), CheckConfig())
        assert plan["batches"] == {
            "comments": {"finding_ids": [], "items": []},
            "naming": {"finding_ids": [], "items": []},
            "magic_numbers": [],
        }


class TestReview:
    def test_基準との差分と指摘の新規_解消(self) -> None:
        base = _workbook()
        current = _workbook(
            calculated_fields=(
                replace(_calc("[Calculation_1]", "長い式", "// 説明\n" + LONG), inline_comments=("説明",)),
                _calc("[Calculation_2]", "高利益", "IF SUM([Sales]) > 0.15 THEN 'H' END"),
                _calc("[Calculation_4]", "新しい式", "SUM([Sales])"),
            ),
        )
        report = review_report(
            current, run_checks(current, EN), base, run_checks(base, EN), [{"at": "x"}], EN
        )
        kinds = {(c["kind"], c["target"]) for c in report["changes"]}
        assert ("added", "新しい式") in kinds
        assert ("removed", "高利益フラグ") in kinds
        assert ("changed", "長い式") in kinds
        resolved = {f["rule"] for f in report["findings"]["resolved"]}
        assert "uncommented-complex-calc" in resolved
        new = {(f["rule"], f["target"]) for f in report["findings"]["new"]}
        assert ("unused-calc", "新しい式") in new
        assert report["findings"]["summary"]["warning"] >= 1
        assert report["history"] == [{"at": "x"}]
        assert report["base"] == "book.twb"

    def test_基準がなければ差分なしで残りの指摘だけ(self) -> None:
        current = _workbook()
        report = review_report(current, run_checks(current, EN), t=EN)
        assert report["changes"] == [] and report["findings"]["new"] == []
        assert report["base"] is None and report["findings"]["base_summary"] is None
        assert report["findings"]["remaining"]

    def test_履歴は新しい方から件数を絞り_壊れた行は飛ばす(self, tmp_path: Path) -> None:
        path = tmp_path / "history.jsonl"
        lines = [json.dumps({"n": i}) for i in range(60)] + ["{broken", "[]"]
        path.write_text("\n".join(lines), encoding="utf-8")
        events = read_history(path, limit=5)
        assert [e["n"] for e in events] == [57, 58, 59]
        assert read_history(tmp_path / "none.jsonl") == []


class TestCommands:
    def _book(self, tmp_path: Path, xml: str, name: str = "min.twb") -> Path:
        path = tmp_path / name
        path.write_text(xml, encoding="utf-8")
        return path

    def test_fix_plan(self, tmp_path, minimal_twb_xml, capsys) -> None:
        book = self._book(tmp_path, minimal_twb_xml)
        assert main(["fix-plan", str(book)]) == EXIT_OK
        data = json.loads(capsys.readouterr().out)
        assert data["schema_version"] == 1 and data["workbook"] == "min.twb"
        assert set(data["batches"]) == {"comments", "naming", "magic_numbers"}

    def test_review_に_base_を渡す(self, tmp_path, minimal_twb_xml, capsys) -> None:
        old = self._book(tmp_path, minimal_twb_xml, "old.twb")
        new_xml = minimal_twb_xml.replace("caption='利益率判定'", "caption='利益率の判定'")
        assert new_xml != minimal_twb_xml
        new = self._book(tmp_path, new_xml, "new.twb")
        out = tmp_path / "review.json"
        assert main(["review", str(new), "--base", str(old), "-o", str(out)]) == EXIT_OK
        data = json.loads(out.read_text(encoding="utf-8"))
        assert any(c["kind"] == "changed" for c in data["changes"])
        assert data["base_file"] == str(old)

    def test_review_は_Live_CI_の履歴を読む(self, tmp_path, minimal_twb_xml, capsys) -> None:
        book = self._book(tmp_path, minimal_twb_xml)
        history = tmp_path / "min.twbdoc" / "history.jsonl"
        history.parent.mkdir()
        history.write_text(json.dumps({"at": "2026-11-28T10:00:00", "changes": []}) + "\n", encoding="utf-8")
        assert main(["review", str(book)]) == EXIT_OK
        data = json.loads(capsys.readouterr().out)
        assert data["history"][0]["at"] == "2026-11-28T10:00:00"
        assert data["base_file"] is None

    def test_studio_では保存済みのファイルを基準にする(self, monkeypatch, tmp_path, minimal_twb_xml, capsys) -> None:
        from twbdoc.live import studio

        saved = self._book(tmp_path, minimal_twb_xml, "saved.twb")
        edited = minimal_twb_xml.replace("caption='利益率判定'", "caption='利益率の判定'")

        class FakeClient:
            def workbook(self) -> dict:
                return {"title": "saved", "location": str(saved), "worksheets": []}

            def document(self) -> bytes:
                return edited.encode("utf-8")

            def diagnostics(self) -> dict:
                return {}

        monkeypatch.setattr(studio, "connect", lambda workbook=None: FakeClient())
        assert main(["review", "--studio"]) == EXIT_OK
        data = json.loads(capsys.readouterr().out)
        assert data["base_file"] == str(saved)
        assert any(c["kind"] == "changed" for c in data["changes"])

    @pytest.mark.parametrize("command", ["review", "fix-plan"])
    def test_入力の指定がなければエラー(self, command) -> None:
        assert main([command]) == EXIT_INPUT_ERROR
