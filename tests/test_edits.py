"""計算フィールドの編集 (twbdoc/edits.py) のテスト (#66)。"""

from __future__ import annotations

import pytest

from twbdoc import edits
from twbdoc.catalog import Catalog, CatalogEntry
from twbdoc.edits import EditError

DS = "federated.abc"

WORKBOOK = """<?xml version='1.0' encoding='utf-8' ?>
<!-- build 20263.26.1120.1648 -->
<workbook version='18.1' xmlns:user='http://www.tableausoftware.com/xml/user'>
  <datasources>
    <datasource caption='売上' name='federated.abc'>
      <column caption='利益率' datatype='real' name='[Calculation_1]' role='measure' type='quantitative'>
        <calculation class='tableau' formula='SUM([Profit])/SUM([Sales])' />
      </column>
      <column caption='利益率 (コピー)' datatype='real' name='[Calculation_2]' role='measure' type='quantitative'>
        <calculation class='tableau' formula='// 古いメモ&#13;&#10;SUM([Profit])/SUM([Sales])' />
      </column>
      <column caption='判定' datatype='boolean' name='[Calculation_3]' role='dimension' type='nominal'>
        <calculation class='tableau' formula='[Calculation_2] &gt; 0.1' />
      </column>
      <column-instance column='[Calculation_2]' derivation='User' name='[usr:Calculation_2:qk]' pivot='key' type='quantitative' />
      <column-instance column='[Calculation_1]' derivation='User' name='[usr:Calculation_1:qk]' pivot='key' type='quantitative' />
    </datasource>
  </datasources>
  <worksheets>
    <worksheet name='A'>
      <table>
        <view>
          <datasources><datasource caption='売上' name='federated.abc' /></datasources>
          <datasource-dependencies datasource='federated.abc'>
            <column caption='利益率' datatype='real' name='[Calculation_1]' role='measure' type='quantitative'>
              <calculation class='tableau' formula='SUM([Profit])/SUM([Sales])' />
            </column>
            <column-instance column='[Calculation_1]' derivation='User' name='[usr:Calculation_1:qk]' pivot='key' type='quantitative' />
          </datasource-dependencies>
        </view>
        <rows>[federated.abc].[usr:Calculation_1:qk]</rows>
      </table>
    </worksheet>
    <worksheet name='B'>
      <table>
        <view>
          <datasources><datasource caption='売上' name='federated.abc' /></datasources>
          <datasource-dependencies datasource='federated.abc'>
            <column caption='利益率 (コピー)' datatype='real' name='[Calculation_2]' role='measure' type='quantitative'>
              <calculation class='tableau' formula='// 古いメモ&#13;&#10;SUM([Profit])/SUM([Sales])' />
            </column>
            <column-instance column='[Calculation_2]' derivation='User' name='[usr:Calculation_2:qk]' pivot='key' type='quantitative' />
          </datasource-dependencies>
        </view>
        <rows>[federated.abc].[usr:Calculation_2:qk]</rows>
      </table>
    </worksheet>
  </worksheets>
</workbook>
"""


def _xml(text: str = WORKBOOK) -> bytes:
    return text.encode("utf-8")


def _calcs(xml: bytes) -> dict[str, edits.CalcInfo]:
    root, _ = edits.parse(xml)
    return {c.name: c for c in edits.list_calcs(root)}


class TestHeaderComment:
    def test_先頭の_コメント行だけを読む(self) -> None:
        formula = "// 1 行目\r\n//2 行目\r\nSUM([a]) // 行末のコメント"
        assert edits.header_comment(formula) == "1 行目\n2 行目"

    def test_先頭のコメントを置き換え_改行コードを保つ(self) -> None:
        formula = "// 古い\r\nSUM([a])"
        assert edits.with_header_comment(formula, "新しい\n説明") == "// 新しい\r\n// 説明\r\nSUM([a])"

    def test_改行のない式には_CRLF_で足す(self) -> None:
        assert edits.with_header_comment("SUM([a])", "説明") == "// 説明\r\nSUM([a])"

    def test_空のコメントは取り除く(self) -> None:
        assert edits.with_header_comment("// 古い\r\nSUM([a])", "") == "SUM([a])"


class TestListCalcs:
    def test_使っているシートと参照している計算を数える(self) -> None:
        calcs = _calcs(_xml())
        assert calcs["[Calculation_1]"].sheets == ("A",)
        assert calcs["[Calculation_2]"].sheets == ("B",)
        assert calcs["[Calculation_2]"].referenced_by == ("[Calculation_3]",)
        assert calcs["[Calculation_2]"].header_comment == "古いメモ"
        assert calcs["[Calculation_1]"].datasource_caption == "売上"


class TestSetComment:
    def test_データソースとシートの写しの両方を書き換える(self) -> None:
        result = edits.set_comment(_xml(), DS, "[Calculation_2]", "利益 ÷ 売上\n率で表す")
        assert result.summary["places"] == 2
        assert result.summary["after"].startswith("// 利益 ÷ 売上\r\n// 率で表す\r\n")
        calcs = _calcs(result.xml)
        assert calcs["[Calculation_2]"].header_comment == "利益 ÷ 売上\n率で表す"
        assert result.xml.decode("utf-8").count("// 利益 ÷ 売上") == 2
        # 名前空間の接頭辞を保つ
        assert b'xmlns:user="http://www.tableausoftware.com/xml/user"' in result.xml

    def test_変わらないコメントや制御文字は受け付けない(self) -> None:
        with pytest.raises(EditError):
            edits.set_comment(_xml(), DS, "[Calculation_2]", "古いメモ")
        with pytest.raises(EditError):
            edits.set_comment(_xml(), DS, "[Calculation_2]", "a\x07b")
        with pytest.raises(EditError):
            edits.set_comment(_xml(), DS, "[Calculation_2]", "x" * (edits.MAX_COMMENT_CHARS + 1))
        with pytest.raises(EditError):
            edits.set_comment(_xml(), DS, "[Calculation_9]", "説明")


class TestDuplicateGroups:
    def test_コメントを除いて同じ式をまとめ_使われている方を勧める(self) -> None:
        root, _ = edits.parse(_xml())
        (group,) = edits.duplicate_groups(root)
        assert [m.name for m in group.members] == ["[Calculation_1]", "[Calculation_2]"]
        assert group.suggested_keep == "[Calculation_2]"  # シート 1 + 計算 1
        assert group.blocked == ""

    def test_台帳で認定済みの名前を優先する(self) -> None:
        root, _ = edits.parse(_xml())
        catalog = Catalog(entries=(CatalogEntry(id="m1", name="利益率", status="certified", source="human"),))
        (group,) = edits.duplicate_groups(root, catalog)
        assert group.suggested_keep == "[Calculation_1]"

    def test_同じシートで両方を使っていれば統合しない(self) -> None:
        text = WORKBOOK.replace("<worksheet name='B'>", "<worksheet name='A'>")
        root, _ = edits.parse(_xml(text))
        (group,) = edits.duplicate_groups(root)
        assert "A" in group.blocked
        with pytest.raises(EditError):
            edits.merge(_xml(text), DS, "[Calculation_1]", "[Calculation_2]")

    def test_データ型が違えば統合しない(self) -> None:
        text = WORKBOOK.replace(
            "caption='利益率 (コピー)' datatype='real'", "caption='利益率 (コピー)' datatype='integer'", 1
        )
        root, _ = edits.parse(_xml(text))
        (group,) = edits.duplicate_groups(root)
        assert group.blocked


class TestMerge:
    def test_参照を付け替えて消す方を削除する(self) -> None:
        result = edits.merge(_xml(), DS, "[Calculation_1]", "[Calculation_2]")
        text = result.xml.decode("utf-8")
        assert "Calculation_2" not in text
        calcs = _calcs(result.xml)
        assert set(calcs) == {"[Calculation_1]", "[Calculation_3]"}
        assert calcs["[Calculation_3]"].formula == "[Calculation_1] > 0.1"
        assert calcs["[Calculation_1]"].sheets == ("A", "B")
        # シート B の行シェルフと写しも残す方になる
        assert "<rows>[federated.abc].[usr:Calculation_1:qk]</rows>" in text
        assert text.count("caption=\"利益率 (コピー)\"") == 0
        # データソースの column-instance は 1 つにまとまる
        root, _ = edits.parse(result.xml)
        datasource = root.find("datasources/datasource")
        assert len(datasource.findall("column-instance")) == 1
        assert result.summary["sheets"] == ["B"]
        assert result.summary["calcs"] == ["判定"]
        assert result.summary["references"] >= 4

    def test_統合したあとは重複がなくなる(self) -> None:
        result = edits.merge(_xml(), DS, "[Calculation_2]", "[Calculation_1]")
        root, _ = edits.parse(result.xml)
        assert edits.duplicate_groups(root) == []
        assert _calcs(result.xml)["[Calculation_2]"].sheets == ("A", "B")

    def test_同じものや重複でないものは統合しない(self) -> None:
        with pytest.raises(EditError):
            edits.merge(_xml(), DS, "[Calculation_1]", "[Calculation_1]")
        with pytest.raises(EditError):
            edits.merge(_xml(), DS, "[Calculation_1]", "[Calculation_3]")

    def test_DTD_を含む_XML_は扱わない(self) -> None:
        with pytest.raises(EditError):
            edits.parse(b"<!DOCTYPE x [<!ENTITY a 'b'>]><workbook/>")
