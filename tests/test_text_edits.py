"""キャプションとダッシュボードの説明の書き込み (twbdoc/text_edits.py, #82) のテスト。

XML の形はサンプルの Superstore で確かめたもの:
- キャプション: worksheet/layout-options/caption/formatted-text/run。表示は window の <card type='caption'>
- 説明: 縦の layout-flow の中、タイトルの次にある <zone type-v2='text'>
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from twbdoc.edits import EditError
from twbdoc.i18n import EN
from twbdoc.parsers import parse_workbook
from twbdoc.parsers.dashboards import description_zone
from twbdoc.text_edits import (
    MAX_TEXT_CHARS,
    PARAGRAPH_BREAK,
    clean_text,
    set_dashboard_text,
    set_sheet_caption,
)

SHEET = """
<worksheet name='Sales'>
  <layout-options>
    <title><formatted-text><run>Sales</run></formatted-text></title>
    {caption}
  </layout-options>
  <table />
</worksheet>
"""

WINDOW = """
<window class='worksheet' name='Sales'>
  <cards>
    <edge name='left'><strip size='160'><card type='marks' /></strip></edge>
    {right}
  </cards>
</window>
"""

VERTICAL = """
<dashboard name='Commission'>
  <size maxheight='800' maxwidth='1000' minheight='800' minwidth='1000' />
  <zones>
    <zone id='7' type-v2='layout-basic' x='0' y='0' w='100000' h='100000'>
      <zone id='63' type-v2='layout-flow' param='vert' x='0' y='0' w='100000' h='100000'>
        <zone id='62' type-v2='title' x='0' y='0' w='100000' h='4000' />
        {first}
        <zone id='83' name='Sales' x='0' y='4000' w='100000' h='96000' />
      </zone>
    </zone>
  </zones>
  <devicelayouts>
    <devicelayout auto-generated='true' name='Phone'>
      <zones><zone id='90' name='Sales' /></zones>
    </devicelayout>
  </devicelayouts>
</dashboard>
"""

HORIZONTAL = """
<dashboard name='Overview'>
  <zones>
    <zone id='2' type-v2='layout-basic' x='0' y='0' w='100000' h='100000'>
      <zone id='39' type-v2='layout-flow' param='horz' x='0' y='0' w='100000' h='100000'>
        <zone id='1' name='Sales' x='0' y='0' w='70000' h='100000' />
        <zone id='41' type-v2='filter' param='[ds].[none:Region:nk]' x='70000' y='0' w='30000' h='100000' />
      </zone>
    </zone>
  </zones>
</dashboard>
"""

TEXT_ZONE = (
    "<zone id='4' type-v2='text' x='0' y='4000' w='100000' h='3000'><formatted-text>"
    "<run fontsize='11' fontcolor='#333333'>Old</run><run fontsize='11'>Æ&#10;</run>"
    "<run fontsize='11'>text</run></formatted-text></zone>"
)


def _xml(sheet: str = "", dashboard: str = "", window: str = "") -> bytes:
    windows = f"<windows>{window}</windows>" if window else ""
    return (
        "<?xml version='1.0' encoding='utf-8' ?>"
        f"<workbook><worksheets>{sheet}</worksheets><dashboards>{dashboard}</dashboards>{windows}</workbook>"
    ).encode("utf-8")


def _root(xml: bytes) -> ET.Element:
    return ET.fromstring(xml)


class TestCleanText:
    def test_改行と空白をそろえる(self) -> None:
        assert clean_text("  a  \r\nb\r\n\n") == "a\nb"

    @pytest.mark.parametrize("text", ["", "   ", "bad\x07", "x" * (MAX_TEXT_CHARS + 1)])
    def test_受け付けない文章(self, text: str) -> None:
        with pytest.raises(EditError):
            clean_text(text)


class TestSheetCaption:
    def test_キャプションを作り_表示をオンにする(self) -> None:
        xml = _xml(SHEET.format(caption=""), window=WINDOW.format(right=""))
        result = set_sheet_caption(xml, "Sales", "Monthly sales.\nHigher is better.")
        root = _root(result.xml)
        layout = root.find("worksheets/worksheet/layout-options")
        assert [child.tag for child in layout] == ["title", "caption"]
        runs = [run.text for run in layout.findall("caption/formatted-text/run")]
        assert runs == ["Monthly sales.", PARAGRAPH_BREAK, "Higher is better."]
        right = root.find("windows/window/cards/edge[@name='right']")
        assert [card.get("type") for card in right.iter("card")] == ["caption"]
        assert result.summary == {
            "kind": "caption", "target": "Sales", "before": "", "after": "Monthly sales.\nHigher is better.",
            "shown_before": False, "shown_after": True,
        }
        # パーサーで読み直せる
        (sheet,) = parse_workbook(root, "x.twb").worksheets
        assert (sheet.caption, sheet.caption_shown) == ("Monthly sales.\nHigher is better.", True)

    def test_既存のキャプションを書き換え_書式を残す(self) -> None:
        caption = "<caption><formatted-text><run fontcolor='#353535'>Old</run></formatted-text></caption>"
        right = "<edge name='right'><strip size='300'><card type='caption' /></strip></edge>"
        xml = _xml(SHEET.format(caption=caption), window=WINDOW.format(right=right))
        result = set_sheet_caption(xml, "Sales", "New")
        (run,) = _root(result.xml).findall("worksheets/worksheet/layout-options/caption/formatted-text/run")
        assert (run.text, run.get("fontcolor")) == ("New", "#353535")
        assert result.summary["before"] == "Old"
        assert result.summary["shown_before"] is True
        cards = list(_root(result.xml).iter("card"))
        assert [c.get("type") for c in cards].count("caption") == 1

    def test_既存の右の帯の最後に置く(self) -> None:
        right = "<edge name='right'><strip size='300'><card type='color' /></strip></edge>"
        xml = _xml(SHEET.format(caption=""), window=WINDOW.format(right=right))
        root = _root(set_sheet_caption(xml, "Sales", "x").xml)
        assert [c.get("type") for c in root.find("windows/window/cards/edge[@name='right']/strip")] == [
            "color", "caption",
        ]

    def test_layout_options_が無くても作る(self) -> None:
        xml = _xml("<worksheet name='Sales'><table /></worksheet>")
        result = set_sheet_caption(xml, "Sales", "x")
        assert [c.tag for c in _root(result.xml).find("worksheets/worksheet")] == ["layout-options", "table"]
        assert result.summary["shown_after"] is False

    def test_変わらなければエラー_無いシートはエラー(self) -> None:
        caption = "<caption><formatted-text><run>Same</run></formatted-text></caption>"
        right = "<edge name='right'><strip size='300'><card type='caption' /></strip></edge>"
        xml = _xml(SHEET.format(caption=caption), window=WINDOW.format(right=right))
        with pytest.raises(EditError, match="unchanged"):
            set_sheet_caption(xml, "Sales", "Same", EN)
        with pytest.raises(EditError, match="not found"):
            set_sheet_caption(xml, "Missing", "x", EN)

    def test_文章が同じでも表示がオフならオンにする(self) -> None:
        caption = "<caption><formatted-text><run>Same</run></formatted-text></caption>"
        xml = _xml(SHEET.format(caption=caption), window=WINDOW.format(right=""))
        result = set_sheet_caption(xml, "Sales", "Same")
        assert result.summary["shown_before"] is False


class TestDashboardText:
    def test_タイトルの次のテキストを書き換え_書式を残す(self) -> None:
        xml = _xml(dashboard=VERTICAL.format(first=TEXT_ZONE))
        result = set_dashboard_text(xml, "Commission", "New description")
        zone = next(z for z in _root(result.xml).iter("zone") if z.get("id") == "4")
        (run,) = zone.findall("formatted-text/run")
        assert (run.text, run.get("fontsize"), run.get("fontcolor")) == ("New description", "11", "#333333")
        assert result.summary["before"] == "Old\ntext"
        assert result.summary["inserted"] is False

    def test_無ければタイトルの次に高さを固定して足す(self) -> None:
        xml = _xml(dashboard=VERTICAL.format(first=""))
        result = set_dashboard_text(xml, "Commission", "How to use this dashboard.")
        root = _root(result.xml)
        container = next(z for z in root.iter("zone") if z.get("id") == "63")
        assert [z.get("type-v2") or z.get("name") for z in container] == ["title", "text", "Sales"]
        zone = container[1]
        assert zone.get("id") == "91"  # デバイスレイアウトも含めた最大値 + 1
        assert (zone.get("is-fixed"), zone.get("fixed-size")) == ("true", "36")
        assert (zone.get("x"), zone.get("y"), zone.get("w")) == ("0", "4000", "100000")
        assert result.summary["inserted"] is True
        assert result.summary["device_layouts"] is True
        # デバイスレイアウトは変えない
        assert [z.get("id") for z in root.find("dashboards/dashboard/devicelayouts").iter("zone")] == ["90"]
        # パーサーで読み直すと、説明のテキストになっている
        (dashboard,) = parse_workbook(root, "x.twb").dashboards
        assert description_zone(dashboard).text == "How to use this dashboard."

    def test_長い文章は高くする_上限あり(self) -> None:
        xml = _xml(dashboard=VERTICAL.format(first=""))
        two = set_dashboard_text(xml, "Commission", "a\nb")
        long = set_dashboard_text(xml, "Commission", "\n".join("x" for _ in range(30)))
        heights = [
            next(z for z in _root(r.xml).iter("zone") if z.get("type-v2") == "text").get("fixed-size")
            for r in (two, long)
        ]
        assert heights == ["56", "240"]

    def test_英字は全角の半分の幅で数える(self) -> None:
        # 幅 1000px: 英字 100 文字 (700px) は 1 行、日本語 100 文字 (1400px) は 2 行
        xml = _xml(dashboard=VERTICAL.format(first=""))
        heights = [
            next(
                z for z in _root(set_dashboard_text(xml, "Commission", text).xml).iter("zone")
                if z.get("type-v2") == "text"
            ).get("fixed-size")
            for text in ("a" * 100, "あ" * 100)
        ]
        assert heights == ["36", "56"]

    def test_一番上が横並びなら縦のコンテナーで包む(self) -> None:
        xml = _xml(dashboard=HORIZONTAL)
        result = set_dashboard_text(xml, "Overview", "Filter by region on the right.")
        top = _root(result.xml).find("dashboards/dashboard/zones/zone")
        (wrapper,) = list(top)
        assert (wrapper.get("type-v2"), wrapper.get("param"), wrapper.get("id")) == ("layout-flow", "vert", "42")
        assert [z.get("type-v2") for z in wrapper] == ["text", "layout-flow"]
        assert wrapper[0].get("id") == "43"
        assert wrapper[1].get("id") == "39"

    def test_最初がビューでもテキストが後ろにあれば先頭に足す(self) -> None:
        first = "<zone id='5' name='Sales' x='0' y='4000' w='100000' h='3000' />"
        later_text = VERTICAL.format(first=first).replace(
            "<zone id='83'", TEXT_ZONE.replace("id='4'", "id='6'") + "<zone id='83'"
        )
        result = set_dashboard_text(_xml(dashboard=later_text), "Commission", "Intro")
        assert result.summary["inserted"] is True
        container = next(z for z in _root(result.xml).iter("zone") if z.get("id") == "63")
        assert container[1].get("type-v2") == "text"
        assert container[1].find("formatted-text/run").text == "Intro"

    def test_置けないレイアウト_変わらない_無いダッシュボードはエラー(self) -> None:
        free = "<dashboard name='Free'><zones><zone id='1' name='Sales' /></zones></dashboard>"
        with pytest.raises(EditError, match="by hand"):
            set_dashboard_text(_xml(dashboard=free), "Free", "x", EN)
        same = VERTICAL.format(first=TEXT_ZONE)
        with pytest.raises(EditError, match="unchanged"):
            set_dashboard_text(_xml(dashboard=same), "Commission", "Old\ntext", EN)
        with pytest.raises(EditError, match="not found"):
            set_dashboard_text(_xml(dashboard=same), "Missing", "x", EN)

    def test_DTD_は受け付けない(self) -> None:
        xml = b"<?xml version='1.0'?><!DOCTYPE x [<!ENTITY a 'b'>]><workbook />"
        with pytest.raises(EditError):
            set_dashboard_text(xml, "D", "x")
