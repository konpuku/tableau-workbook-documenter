"""相談・引き継ぎ用のまとめ (renderers/brief.py) のテスト。"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime

from twbdoc.health import SEVERITY_INFO, SEVERITY_WARNING, HealthFinding
from twbdoc.i18n import EN, JA
from twbdoc.model import (
    CalculatedField,
    Connection,
    Dashboard,
    Datasource,
    ExtractInfo,
    Workbook,
    WorkbookMeta,
    Worksheet,
    Zone,
)
from twbdoc.notes import (
    SOURCE_HUMAN,
    CalcNote,
    DashboardNote,
    Notes,
    WorkbookNote,
    formula_hash,
)
from twbdoc.parsers import parse_workbook
from twbdoc.renderers import render
from twbdoc.renderers.brief import (
    MAX_CALCS,
    MAX_DASHBOARDS,
    MAX_WARNINGS,
    consult_text,
    handover_text,
    is_connection_line,
    render_brief,
)

CHAPTERS = {"dashboards": 3, "datasources": 2, "calculations": 8, "health": 12}


def _dashboard(name: str, *zones: Zone) -> Dashboard:
    return Dashboard(name=name, zones=(Zone("layout-basic", children=zones),))


def _workbook(**kwargs) -> Workbook:
    return Workbook(meta=WorkbookMeta("売上.twbx", source_build="2026.2.0"), **kwargs)


def _sample_workbook() -> Workbook:
    calc = CalculatedField(
        name="[Calculation_1]",
        caption="利益率",
        formula="SUM([利益]) / SUM([売上]) // 利益率の計算",
        raw_formula="SUM([Profit]) / SUM([Sales])",
    )
    unused = CalculatedField(name="[Calculation_2]", caption="未使用", formula="1", raw_formula="1")
    return _workbook(
        datasources=(
            Datasource(
                name="federated.1",
                caption="スーパーストア",
                connection_class="federated",
                connections=(
                    Connection(name="excel.1", conn_class="excel-direct", source="C:/data/superstore.xlsx"),
                ),
                extract=ExtractInfo(enabled=True),
            ),
        ),
        calculated_fields=(calc, unused),
        worksheets=(
            Worksheet(name="売上推移", used_columns=("[Calculation_1]",)),
            Worksheet(name="ダッシュボード外", used_columns=("[Calculation_2]",)),
        ),
        dashboards=(
            _dashboard(
                "概要",
                Zone("title", name="概要"),
                Zone("worksheet", name="売上推移"),
                Zone("filter", name="売上推移", param="[federated.1].[none:地域:nk]"),
                Zone("paramctrl", param="[Parameters].[Parameter 1]"),
            ),
        ),
    )


class TestHandover:
    def test_事実が載る(self) -> None:
        lines = handover_text(_sample_workbook(), (), {}, CHAPTERS)
        text = "\n".join(lines)
        assert "■ ワークブック: 売上 (売上.twbx) / Tableau 2026.2.0" in text
        assert "■ 目的: (未記入)" in text
        assert "- 概要: シート: 売上推移" in text
        assert "- スーパーストア: " in text
        assert "  接続先: C:/data/superstore.xlsx" in lines
        assert "- ダッシュボードのフィルター: 地域" in text
        assert "- ダッシュボードのパラメーター: " in text

    def test_計算フィールドはダッシュボードで使うものだけでコメントを除く(self) -> None:
        text = "\n".join(handover_text(_sample_workbook(), (), {}, CHAPTERS))
        assert "■ 主な計算フィールド (ダッシュボードで使う 1 件)" in text
        assert "- 利益率: SUM([利益]) / SUM([売上])" in text
        assert "利益率の計算" not in text
        assert "未使用" not in text

    def test_notesの目的と説明を使う(self) -> None:
        workbook = _sample_workbook()
        notes = Notes(
            workbook=WorkbookNote(purpose="月次の売上を\n確認する", source=SOURCE_HUMAN),
            dashboards={"概要": DashboardNote(purpose="全体の傾向を見る")},
            calculated_fields={
                "[Calculation_1]": CalcNote(
                    description="利益を売上で割った比率",
                    formula_hash=formula_hash("SUM([Profit]) / SUM([Sales])"),
                )
            },
        )
        text = "\n".join(handover_text(workbook, (), {}, CHAPTERS, JA, notes))
        assert "■ 目的: 月次の売上を 確認する" in text
        assert "(AI の下書き)" not in text
        assert "- 概要: 全体の傾向を見る" in text
        assert "- 利益率: 利益を売上で割った比率" in text

    def test_AIの下書きの目的には印を付ける(self) -> None:
        notes = Notes(workbook=WorkbookNote(purpose="売上の確認"))
        text = "\n".join(handover_text(_workbook(), (), {}, CHAPTERS, JA, notes))
        assert "■ 目的: 売上の確認 (AI の下書き)" in text

    def test_式が変わった計算の説明は使わない(self) -> None:
        notes = Notes(
            calculated_fields={
                "[Calculation_1]": CalcNote(description="古い説明", formula_hash=formula_hash("古い式"))
            }
        )
        text = "\n".join(handover_text(_sample_workbook(), (), {}, CHAPTERS, JA, notes))
        assert "古い説明" not in text
        assert "- 利益率: SUM([利益]) / SUM([売上])" in text

    def test_警告だけを最大件数まで載せて残りは章を案内する(self) -> None:
        findings = tuple(
            HealthFinding(SEVERITY_WARNING, "unused", f"計算{i}", "参照されていません。")
            for i in range(MAX_WARNINGS + 2)
        ) + (HealthFinding(SEVERITY_INFO, "naming", "情報", "情報だけ"),)
        lines = handover_text(_workbook(), findings, {}, CHAPTERS)
        assert f"■ 注意点 (健康診断の警告 {MAX_WARNINGS + 2} 件)" in lines
        assert f"- 計算{MAX_WARNINGS - 1}: 参照されていません。" in lines
        assert f"- 計算{MAX_WARNINGS}: 参照されていません。" not in lines
        assert "- ほか 2 件 (設計書の 12 章)" in lines
        assert not any("情報だけ" in line for line in lines)

    def test_ダッシュボードと計算フィールドも最大件数で切る(self) -> None:
        count = max(MAX_DASHBOARDS, MAX_CALCS) + 3
        calcs = tuple(
            CalculatedField(name=f"[C{i}]", caption=f"計算{i:02}", formula="1", raw_formula="1")
            for i in range(count)
        )
        workbook = _workbook(
            calculated_fields=calcs,
            worksheets=(Worksheet(name="S", used_columns=tuple(c.name for c in calcs)),),
            dashboards=tuple(_dashboard(f"D{i}", Zone("worksheet", name="S")) for i in range(count)),
        )
        lines = handover_text(workbook, (), {}, CHAPTERS)
        assert f"- ほか {count - MAX_DASHBOARDS} 件 (設計書の 3 章)" in lines
        assert f"- ほか {count - MAX_CALCS} 件 (設計書の 8 章)" in lines

    def test_空のワークブックでも壊れない(self) -> None:
        lines = handover_text(_workbook(), (), {}, CHAPTERS)
        assert lines.count("- (なし)") == 5

    def test_英語(self) -> None:
        text = "\n".join(handover_text(_sample_workbook(), (), {}, CHAPTERS, EN))
        assert "■ Workbook: 売上 (売上.twbx) / Tableau 2026.2.0" in text
        assert "■ Purpose: (not written)" in text
        assert "  Connection: C:/data/superstore.xlsx" in text
        assert "■ Main calculated fields (1 used on dashboards)" in text


class TestConsult:
    def test_書く欄とワークブックの事実が載る(self) -> None:
        findings = (HealthFinding(SEVERITY_WARNING, "unused", "計算A", "参照されていません。"),)
        lines = consult_text(_sample_workbook(), findings, CHAPTERS)
        assert lines[0] == "■ 相談したいこと: (ここに書く)"
        assert "■ 対象のダッシュボード・シート: (ここに書く)" in lines
        assert "- ダッシュボード: 概要" in lines
        assert "- データ (1)" in lines
        assert "    接続先: C:/data/superstore.xlsx" in lines
        assert "- 健康診断の警告: 1 件" in lines
        assert "  - 計算A: 参照されていません。" in lines

    def test_英語(self) -> None:
        lines = consult_text(_sample_workbook(), (), CHAPTERS, EN)
        assert lines[0] == "■ What I need help with: (write here)"
        assert "- Health check warnings: 0" in lines


class TestConnectionLine:
    def test_字下げした接続先の行だけを判定する(self) -> None:
        assert is_connection_line("  接続先: a.xlsx")
        assert is_connection_line("    Connection: server")
        assert not is_connection_line("接続先: a.xlsx")
        assert not is_connection_line("- 接続先: a.xlsx")

    def test_まとめの接続先はすべて独立した行(self) -> None:
        lines = render_brief(_sample_workbook(), (), {}, CHAPTERS)
        sources = [line for line in lines if "superstore.xlsx" in line]
        assert len(sources) == 2
        assert all(is_connection_line(line) for line in sources)


class TestInDocument:
    def test_まとめは1章より前で章番号は変わらない(self, minimal_root: ET.Element) -> None:
        workbook = parse_workbook(minimal_root, "test.twbx")
        markdown = render(workbook, generated_at=datetime(2026, 7, 12, 10, 0))
        brief = markdown.index("## 相談・引き継ぎ用のまとめ")
        assert brief < markdown.index("## 1. ワークブック概要")
        assert "## 14. テーブル別フィールド一覧 (参考)" in markdown
        assert markdown.count("```brief") == 2

    def test_目次の先頭にまとめが出る(self, minimal_root: ET.Element) -> None:
        markdown = render(parse_workbook(minimal_root, "test.twbx"))
        toc = markdown[markdown.index("## 目次") :]
        entries = [line for line in toc.splitlines() if line.startswith("- [")]
        assert entries[0] == "- [相談・引き継ぎ用のまとめ](#相談引き継ぎ用のまとめ)"
        assert entries[1].startswith("- [1. ")

    def test_英語の見出し(self, minimal_root: ET.Element) -> None:
        markdown = render(parse_workbook(minimal_root, "test.twbx"), t=EN)
        assert "## Summary for Handover and Support Requests" in markdown
        assert "### For a handover" in markdown
        assert "### For a support request" in markdown
