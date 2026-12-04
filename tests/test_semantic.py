"""数値の突き合わせの記録と、セマンティックレイヤーへの書き出し (catalog verify / export) のテスト。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from twbdoc.catalog import (
    CATALOG_FILE_NAME,
    Catalog,
    CatalogEntry,
    InvalidFileError,
    Verification,
    load_catalog,
    merge_catalog,
    parse_catalog,
    save_catalog,
    values_match,
)
from twbdoc.cli import main
from twbdoc.commands import EXIT_CHECK_FAILED, EXIT_INPUT_ERROR, EXIT_OK
from twbdoc.i18n import EN
from twbdoc.semantic import (
    Unsupported,
    column_sql,
    exportable_metrics,
    row_expression_sql,
    to_dbt_yaml,
    translate,
)


def _metric(entry_id: str, formula: str, **kwargs) -> CatalogEntry:
    kwargs.setdefault("status", "certified")
    kwargs.setdefault("source", "human")
    return CatalogEntry(id=entry_id, name=kwargs.pop("name", entry_id), formula=formula, **kwargs)


def _check(matched: bool = True) -> Verification:
    return Verification("2026-12-01", "2026-11, all regions", 0.25, 0.25 if matched else 0.3, matched)


class TestVerification:
    def test_一致の判定(self) -> None:
        assert values_match(100.0, 100.0)
        assert values_match(0.0, 1e-12)
        assert not values_match(100.0, 100.01)
        assert values_match(100.0, 100.01, tolerance=1e-3)

    def test_保存して読み直せる_結合で消えない(self, tmp_path: Path) -> None:
        entry = _metric("gm", "SUM([a]) / SUM([b])", verifications=(_check(),))
        path = tmp_path / CATALOG_FILE_NAME
        save_catalog(path, Catalog((entry,)))
        saved = json.loads(path.read_text(encoding="utf-8"))["entries"][0]
        assert saved["verifications"][0]["matched"] is True
        assert load_catalog(path).entries[0] == entry
        # 下書きで項目を更新しても、突き合わせの記録は残る
        draft = Catalog((_metric("gm", "SUM([a]) / SUM([b])", status="candidate", source="ai"),))
        merged, _ = merge_catalog(Catalog((replace_source(entry, "ai"),)), draft)
        assert merged.entries[0].verifications == (_check(),)

    @pytest.mark.parametrize(
        "check",
        [
            {"date": "x", "condition": "c", "tableau_value": "1", "target_value": 1, "matched": True},
            {"date": "x", "condition": "c", "tableau_value": 1, "target_value": 1, "matched": "yes"},
            {"date": "x", "condition": "c", "tableau_value": True, "target_value": 1, "matched": True},
            {"date": "x", "condition": "c", "tableau_value": 1, "target_value": 1, "matched": True,
             "source": "bot"},
        ],
    )
    def test_形が正しくなければエラー(self, check) -> None:
        with pytest.raises(InvalidFileError):
            parse_catalog({"entries": [{"id": "a", "name": "A", "verifications": [check]}]}, EN)


def replace_source(entry: CatalogEntry, source: str) -> CatalogEntry:
    from dataclasses import replace

    return replace(entry, source=source, status="candidate")


class TestTranslate:
    def test_列名(self) -> None:
        assert column_sql("sales", {}) == "sales"
        assert column_sql("売上", {}) == '"売上"'
        assert column_sql('a"b', {}) == '"a""b"'
        assert column_sql("売上", {"売上": "sales_amount"}) == "sales_amount"

    def test_行レベルの式(self) -> None:
        assert row_expression_sql("[売上] - [原価] * 1.1", {}) == '"売上" - "原価" * 1.1'
        assert row_expression_sql("([ds].[a] + [b]) / 2", {}) == "(a + b) / 2"
        for bad in ("IF [a] > 0 THEN 1 END", "ZN([a])", "([a]", "[a] + 'x'"):
            with pytest.raises(Unsupported):
                row_expression_sql(bad, {})

    def test_単純な集計と割り算(self) -> None:
        simple = translate(_metric("sales", "SUM([売上])"), {"売上": "amount"})
        assert simple.kind == "simple"
        assert [(m.name, m.agg, m.expr) for m in simple.measures] == [
            ("sales_measure", "sum", "amount")
        ]
        ratio = translate(_metric("gm", "// 利益率\nSUM([利益]) / SUM([売上])"), {})
        assert ratio.kind == "ratio"
        assert [(m.name, m.agg, m.expr) for m in ratio.measures] == [
            ("gm_numerator", "sum", '"利益"'),
            ("gm_denominator", "sum", '"売上"'),
        ]
        customers = translate(_metric("customers", "COUNTD([Customer ID])"), {})
        assert customers.measures[0].agg == "count_distinct"
        assert customers.measures[0].expr == '"Customer ID"'

    @pytest.mark.parametrize(
        "formula",
        [
            "SUM([a]) + SUM([b])",
            "SUM([a]) / SUM([b]) / 2",
            "WINDOW_SUM(SUM([a]))",
            "{FIXED [c]: SUM([a])}",
            "MIN([a], [b])",
            "SUM(IF [a] > 0 THEN [a] END)",
            "",
        ],
    )
    def test_変換できない式(self, formula: str) -> None:
        with pytest.raises(Unsupported):
            translate(_metric("x", formula), {}, EN)

    def test_分類で除く(self) -> None:
        with pytest.raises(Unsupported, match="level lod"):
            translate(_metric("x", "SUM([a])", level="lod"), {}, EN)
        with pytest.raises(Unsupported, match="^Table calculation: Table calculations depend"):
            translate(_metric("x", "WINDOW_AVG(SUM([a]))"), {}, EN)
        with pytest.raises(Unsupported, match="^Aggregate: Uses a user function"):
            translate(_metric("x", "SUM(IF USERNAME() = [o] THEN [a] END)"), {}, EN)


class TestExport:
    def test_認定済みの指標だけを書き出し_理由を返す(self) -> None:
        catalog = Catalog((
            _metric("gross_margin", "SUM([利益]) / SUM([売上])", name="利益率",
                    definition="売上に対する利益の割合", owner="営業企画",
                    verifications=(_check(),)),
            _metric("draft_one", "SUM([a])", status="candidate", source="ai"),
            CatalogEntry(id="region", name="地域", kind="dimension", status="certified", source="human"),
            _metric("Bad-Name", "SUM([a])"),
            _metric("moving", "WINDOW_AVG(SUM([a]))"),
        ))
        metrics, skipped = exportable_metrics(catalog, t=EN)
        assert [m.entry.id for m in metrics] == ["gross_margin"]
        assert [s["id"] for s in skipped] == ["Bad-Name", "moving"]
        yaml = to_dbt_yaml(metrics, "orders", "order_date", EN)
        assert yaml.startswith("# Generated by twbdoc")
        assert '  - name: "orders"\n    model: "ref(\'orders\')"' in yaml
        assert '      agg_time_dimension: "order_date"' in yaml
        assert '      - name: "gross_margin_numerator"\n        agg: "sum"\n        expr: "\\"利益\\""' in yaml
        assert '    type: "ratio"' in yaml
        assert '      denominator: "gross_margin_denominator"' in yaml
        assert '      owner: "営業企画"' in yaml
        assert "      verified: true" in yaml

    def test_一致した記録だけに絞る(self) -> None:
        catalog = Catalog((
            _metric("ok", "SUM([a])", verifications=(_check(),)),
            _metric("ng", "SUM([a])", verifications=(_check(), _check(False))),
            _metric("none", "SUM([a])"),
        ))
        metrics, skipped = exportable_metrics(catalog, require_verified=True, t=EN)
        assert [m.entry.id for m in metrics] == ["ok"]
        assert [s["id"] for s in skipped] == ["ng", "none"]

    def test_空でも_YAML_になる(self) -> None:
        yaml = to_dbt_yaml([], "orders", t=EN)
        assert "    measures: []" in yaml and "metrics: []" in yaml
        assert "# add defaults.agg_time_dimension" in yaml


class TestCommands:
    def _catalog(self, tmp_path: Path) -> Path:
        path = tmp_path / CATALOG_FILE_NAME
        save_catalog(path, Catalog((
            _metric("gross_margin", "SUM([利益]) / SUM([売上])", name="利益率"),
            _metric("moving", "WINDOW_AVG(SUM([a]))"),
        )))
        return path

    def test_verify_は記録し_一致しなければ_5(self, tmp_path, capsys) -> None:
        path = self._catalog(tmp_path)
        args = ["catalog", "verify", "gross_margin", "--catalog", str(path),
                "--condition", "2026-11", "--target", "dbt: gross_margin", "--date", "2026-12-01"]
        assert main([*args, "--tableau-value", "0.25", "--target-value", "0.25"]) == EXIT_OK
        assert json.loads(capsys.readouterr().out)["matched"] is True
        assert main([*args, "--tableau-value", "0.25", "--target-value", "0.3",
                     "--from-workbook", "sales.twbx"]) == EXIT_CHECK_FAILED
        result = json.loads(capsys.readouterr().out)
        assert result["matched"] is False and result["difference"] == pytest.approx(0.05)
        checks = load_catalog(path).get("gross_margin").verifications
        assert [(c.matched, c.target, c.workbook, c.source) for c in checks] == [
            (True, "dbt: gross_margin", "", "ai"),
            (False, "dbt: gross_margin", "sales.twbx", "ai"),
        ]
        assert main(["catalog", "verify", "nothing", "--catalog", str(path), "--condition", "c",
                     "--tableau-value", "1", "--target-value", "1"]) == EXIT_INPUT_ERROR

    def test_export_は_YAML_を書き_書き出さない項目を示す(self, tmp_path, capsys) -> None:
        path = self._catalog(tmp_path)
        columns = tmp_path / "columns.json"
        columns.write_text(json.dumps({"利益": "profit", "売上": "sales"}), encoding="utf-8")
        out = tmp_path / "out" / "metrics.yml"
        assert main(["catalog", "export", "--catalog", str(path), "--model", "orders",
                     "--columns", str(columns), "-o", str(out), "--lang", "en"]) == EXIT_OK
        yaml = out.read_text(encoding="utf-8")
        assert 'expr: "profit"' in yaml and 'expr: "sales"' in yaml
        err = capsys.readouterr().err
        assert "[Skipped] moving:" in err and "Wrote 1 metrics" in err
        columns.write_text("[1]", encoding="utf-8")
        assert main(["catalog", "export", "--catalog", str(path), "--model", "orders",
                     "--columns", str(columns)]) == EXIT_INPUT_ERROR

    def test_export_の列の対応表は_JSON_を直接渡せる(self, tmp_path, capsys) -> None:
        path = self._catalog(tmp_path)
        out = tmp_path / "metrics.yml"
        mapping = json.dumps({"利益": "profit", "売上": "sales"}, ensure_ascii=False)
        assert main(["catalog", "export", "--catalog", str(path), "--model", "orders",
                     "--columns", f" {mapping}", "-o", str(out), "--lang", "en"]) == EXIT_OK
        yaml = out.read_text(encoding="utf-8")
        assert 'expr: "profit"' in yaml and 'expr: "sales"' in yaml
        # 壊れた JSON、対応表でない JSON、ないファイルは入力エラー
        for bad in ('{"利益": ', '{"利益": 1}', str(tmp_path / "missing.json")):
            assert main(["catalog", "export", "--catalog", str(path), "--model", "orders",
                         "--columns", bad]) == EXIT_INPUT_ERROR

    def test_status_に検証の結果が出る(self, tmp_path, capsys) -> None:
        path = self._catalog(tmp_path)
        main(["catalog", "verify", "gross_margin", "--catalog", str(path), "--condition", "c",
              "--tableau-value", "1", "--target-value", "1"])
        capsys.readouterr()
        assert main(["catalog", "status", "--catalog", str(path)]) == EXIT_OK
        certified = json.loads(capsys.readouterr().out)["entries"]["certified"]
        assert {e["id"]: e["verified"] for e in certified} == {"gross_margin": True, "moving": None}
