"""Live CI の依存関係タブのデータ (renderers/lineage.py の lineage_graph) のテスト (#74)。"""

from __future__ import annotations

from dataclasses import dataclass

from twbdoc.model import (
    CalculatedField,
    Datasource,
    Field,
    Parameter,
    Workbook,
    WorkbookMeta,
    Worksheet,
)
from twbdoc.renderers.lineage import lineage_graph


@dataclass(frozen=True)
class _Finding:
    target: str
    severity: str


def _calc(name: str, caption: str, formula: str, depends_on: tuple[str, ...]) -> CalculatedField:
    return CalculatedField(
        name=name, caption=caption, formula=formula, raw_formula=formula,
        datatype="real", role="measure", datasource="ds", depends_on=depends_on,
    )


WORKBOOK = Workbook(
    meta=WorkbookMeta(source_file="Book.twb"),
    datasources=(
        Datasource(
            name="ds",
            fields=(
                Field(name="[Sales]", datatype="real", role="measure"),
                Field(name="[Profit]", caption="利益", datatype="real", role="measure"),
                Field(name="[Calculation_1]", caption="利益率", is_calculated=True),
            ),
        ),
    ),
    parameters=(Parameter(name="[Parameter 1]", caption="しきい値", datatype="real"),),
    calculated_fields=(
        _calc("[Calculation_1]", "利益率", "SUM([Profit])/SUM([Sales])", ("[Profit]", "[Sales]")),
        _calc("[Calculation_2]", "高利益", "[Calculation_1] > [Parameter 1]", ("[Calculation_1]", "[Parameter 1]")),
    ),
    worksheets=(
        # Sheet 1 は「高利益」だけを置いている (依存関係のコピーとして利益率・売上なども並ぶ)
        Worksheet(name="Sheet 1", used_columns=("[Calculation_2]", "[Calculation_1]", "[Profit]", "[Sales]", "[Parameter 1]")),
        # Sheet 2 は売上だけ
        Worksheet(name="Sheet 2", used_columns=("[Sales]",)),
        Worksheet(name="Empty"),
    ),
)


def _graph(findings=()) -> dict:
    return lineage_graph(WORKBOOK, findings)


def _nodes(graph: dict) -> dict[str, dict]:
    return {node["id"]: node for node in graph["nodes"]}


class TestLineageGraph:
    def test_ノードの種類と表示名(self) -> None:
        nodes = _nodes(_graph())
        assert nodes["c:[Calculation_1]"]["kind"] == "calc"
        assert nodes["c:[Calculation_1]"]["label"] == "利益率"
        assert nodes["c:[Calculation_1]"]["formula"] == "SUM([Profit])/SUM([Sales])"
        assert nodes["p:[Parameter 1]"]["kind"] == "parameter"
        assert nodes["p:[Parameter 1]"]["label"] == "しきい値"
        assert nodes["f:[Profit]"]["kind"] == "field"
        assert nodes["f:[Profit]"]["label"] == "利益"
        assert nodes["f:[Sales]"]["label"] == "Sales"
        assert nodes["w:Sheet 1"]["kind"] == "worksheet"

    def test_エッジは参照される側から参照する側へ(self) -> None:
        edges = _graph()["edges"]
        assert ["f:[Profit]", "c:[Calculation_1]"] in edges
        assert ["c:[Calculation_1]", "c:[Calculation_2]"] in edges
        assert ["p:[Parameter 1]", "c:[Calculation_2]"] in edges

    def test_ワークシートへは直接使うものだけから引く(self) -> None:
        edges = _graph()["edges"]
        into_sheet1 = {edge[0] for edge in edges if edge[1] == "w:Sheet 1"}
        # 利益率・利益・売上・しきい値は「高利益」の参照先なので、シートへの線は引かない
        assert into_sheet1 == {"c:[Calculation_2]"}
        assert ["f:[Sales]", "w:Sheet 2"] in edges

    def test_何も使わないシートは出さない(self) -> None:
        assert "w:Empty" not in _nodes(_graph())

    def test_エッジは重複しない(self) -> None:
        edges = [tuple(edge) for edge in _graph()["edges"]]
        assert len(edges) == len(set(edges))

    def test_検出の重要度を対象の名前で付ける(self) -> None:
        nodes = _nodes(_graph([
            _Finding("高利益", "info"),
            _Finding("高利益", "warning"),
            _Finding("利益率, 利益率 (コピー)", "warning"),
            _Finding("しきい値", "error"),
            _Finding("利益", "error"),  # データソースのフィールドには付けない
        ]))
        assert nodes["c:[Calculation_2]"]["severity"] == "warning"  # 重い方
        assert nodes["c:[Calculation_1]"]["severity"] == "warning"  # 「A, B」の対象
        assert nodes["p:[Parameter 1]"]["severity"] == "error"
        assert nodes["f:[Profit]"]["severity"] == ""

    def test_使われていないパラメーターもノードにする(self) -> None:
        workbook = Workbook(meta=WorkbookMeta(source_file="x.twb"), parameters=(Parameter(name="[P]"),))
        graph = lineage_graph(workbook)
        assert [node["id"] for node in graph["nodes"]] == ["p:[P]"]
        assert graph["edges"] == []

    def test_空のワークブック(self) -> None:
        assert lineage_graph(Workbook(meta=WorkbookMeta(source_file="x.twb"))) == {"nodes": [], "edges": []}

    def test_循環しても止まる(self) -> None:
        workbook = Workbook(
            meta=WorkbookMeta(source_file="x.twb"),
            calculated_fields=(
                _calc("[A]", "A", "[B]", ("[B]",)),
                _calc("[B]", "B", "[A]", ("[A]",)),
            ),
            worksheets=(Worksheet(name="S", used_columns=("[A]", "[B]")),),
        )
        graph = lineage_graph(workbook)
        assert {node["id"] for node in graph["nodes"]} >= {"c:[A]", "c:[B]"}
