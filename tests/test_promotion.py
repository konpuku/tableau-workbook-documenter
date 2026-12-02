"""計算フィールドの分類と昇格できるかの判定 (twbdoc.promotion) のテスト。"""

from __future__ import annotations

import pytest

from twbdoc.i18n import EN
from twbdoc.model import CalculatedField, Parameter, TableCalc, Workbook, WorkbookMeta
from twbdoc.promotion import (
    BLOCK_ANALYTICS_EXTENSION,
    BLOCK_LOD_VIEW,
    BLOCK_PARAMETER,
    BLOCK_RAWSQL,
    BLOCK_TABLE_CALC,
    BLOCK_UPSTREAM,
    BLOCK_USER,
    LEVEL_AGGREGATE,
    LEVEL_LOD,
    LEVEL_ROW,
    LEVEL_TABLE_CALC,
    NOTE_FIXED_FILTERS,
    classify_own,
    classify_workbook,
    level_label,
)


def _calc(formula: str, name: str = "[C]", deps: tuple[str, ...] = (), **kwargs) -> CalculatedField:
    return CalculatedField(
        name=name, caption=name.strip("[]"), formula=formula, raw_formula=formula,
        depends_on=deps, **kwargs,
    )


class TestOwn:
    @pytest.mark.parametrize(
        ("formula", "level"),
        [
            ("[売上] - [原価]", LEVEL_ROW),
            ("IF [地域] = 'SUM(x)' THEN 1 END", LEVEL_ROW),  # 文字列の中は見ない
            ("// SUM([売上])\n[売上]", LEVEL_ROW),  # コメントの中も見ない
            ("MIN([売上], [上限])", LEVEL_ROW),  # 引数 2 つの MIN は行レベルの比較
            ("MAX(DATEADD('day', 1, [日付]), [締め日])", LEVEL_ROW),
            ("SUM([利益]) / SUM([売上])", LEVEL_AGGREGATE),
            ("countd([顧客ID])", LEVEL_AGGREGATE),
            ("MAX([日付])", LEVEL_AGGREGATE),
            ("{FIXED [顧客ID]: MIN([注文日])}", LEVEL_LOD),
            ("{ SUM([売上]) }", LEVEL_LOD),
            ("WINDOW_AVG(SUM([売上]), -2, 0)", LEVEL_TABLE_CALC),
            ("RANK(SUM([売上]))", LEVEL_TABLE_CALC),
        ],
    )
    def test_分類(self, formula: str, level: str) -> None:
        assert classify_own(_calc(formula)).level == level

    def test_表計算の設定があれば表計算(self) -> None:
        calc = _calc("SUM([売上])", table_calc=TableCalc(ordering_type="Rows"))
        result = classify_own(calc)
        assert result.level == LEVEL_TABLE_CALC
        assert [r.code for r in result.blockers] == [BLOCK_TABLE_CALC]
        assert result.promotable is False

    def test_FIXED_は昇格できるが注意を付ける(self) -> None:
        result = classify_own(_calc("{FIXED [顧客ID]: MIN([注文日])}"))
        assert result.promotable is True
        assert [r.code for r in result.notes] == [NOTE_FIXED_FILTERS]

    @pytest.mark.parametrize("keyword", ["INCLUDE", "exclude"])
    def test_INCLUDE_EXCLUDE_はビューに依存する(self, keyword: str) -> None:
        result = classify_own(_calc(f"{{{keyword} [地域]: SUM([売上])}}"))
        assert result.level == LEVEL_LOD
        assert [r.code for r in result.blockers] == [BLOCK_LOD_VIEW]

    @pytest.mark.parametrize(
        ("formula", "code", "detail"),
        [
            ("IF ISMEMBEROF('営業') THEN [売上] END", BLOCK_USER, "ISMEMBEROF"),
            ("USERNAME() = [担当者]", BLOCK_USER, "USERNAME"),
            ("SCRIPT_REAL('x', SUM([売上]))", BLOCK_ANALYTICS_EXTENSION, "SCRIPT_REAL"),
            ("RAWSQL_REAL('%1 * 2', [売上])", BLOCK_RAWSQL, "RAWSQL_REAL"),
        ],
    )
    def test_ビューやユーザーに依存する関数(self, formula: str, code: str, detail: str) -> None:
        result = classify_own(_calc(formula))
        assert [(r.code, r.detail) for r in result.blockers] == [(code, detail)]

    def test_辞書と説明(self) -> None:
        result = classify_own(_calc("USERNAME() = [担当者]")).to_dict(EN)
        assert result["level"] == LEVEL_ROW and result["promotable"] is False
        assert result["blockers"] == [{
            "code": BLOCK_USER,
            "message": "Uses a user function (USERNAME); design it as row-level security in the warehouse",
            "detail": "USERNAME",
        }]
        assert level_label(LEVEL_LOD, EN) == "LOD expression"
        assert level_label(LEVEL_LOD) == "LOD 表現"


class TestWorkbook:
    def _classes(self, *calcs: CalculatedField, parameters=()) -> dict:
        workbook = Workbook(
            meta=WorkbookMeta(source_file="x.twb"),
            calculated_fields=calcs,
            parameters=parameters,
        )
        return classify_workbook(workbook)

    def test_参照先の分類を引き継ぐ(self) -> None:
        classes = self._classes(
            _calc("[売上] - [原価]", "[粗利]"),
            _calc("SUM([粗利])", "[粗利合計]", ("[粗利]",)),
            _calc("[粗利合計] > 0", "[黒字]", ("[粗利合計]",)),
            _calc("{FIXED [顧客ID]: SUM([売上])}", "[顧客売上]"),
            _calc("[顧客売上] > 1000", "[優良]", ("[顧客売上]",)),
        )
        assert classes["[粗利]"].level == LEVEL_ROW
        assert classes["[粗利合計]"].level == LEVEL_AGGREGATE
        assert classes["[黒字]"].level == LEVEL_AGGREGATE
        assert classes["[優良]"].level == LEVEL_LOD
        assert [r.code for r in classes["[優良]"].notes] == [NOTE_FIXED_FILTERS]
        assert all(c.promotable for c in classes.values())

    def test_参照先が昇格できなければ昇格できない(self) -> None:
        classes = self._classes(
            _calc("RUNNING_SUM(SUM([売上]))", "[累計]"),
            _calc("[累計] / 2", "[半分]", ("[累計]",)),
        )
        half = classes["[半分]"]
        assert half.level == LEVEL_TABLE_CALC
        assert [(r.code, r.detail) for r in half.blockers] == [(BLOCK_UPSTREAM, "累計")]

    def test_パラメーターを参照すると昇格できない(self) -> None:
        classes = self._classes(
            _calc("[売上] > [Parameters].[Parameter 1]", "[閾値超え]", ("[Parameter 1]",)),
            parameters=(Parameter(name="[Parameter 1]", caption="閾値"),),
        )
        assert [(r.code, r.detail) for r in classes["[閾値超え]"].blockers] == [
            (BLOCK_PARAMETER, "閾値")
        ]

    def test_循環参照でも止まる(self) -> None:
        classes = self._classes(
            _calc("[B] + 1", "[A]", ("[B]",)),
            _calc("SUM([A])", "[B]", ("[A]",)),
        )
        assert classes["[A]"].level == LEVEL_AGGREGATE
        assert classes["[B]"].level == LEVEL_AGGREGATE
