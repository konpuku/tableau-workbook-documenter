"""アクセシビリティの検査 (#80) のテスト。

- パーサー: 色のエンコード (parsers/colors.py)、文字の色・太字・背景 (parsers/text_styles.py)、
  ゾーンの表示形式と ID、ワークシートのキャプション
- CI ルール: ci/a11y_rules.py の a11y-* (出るとき・出ないとき・しきい値・off)
- 設定: .twbdoc.json の "accessibility"
- 出力: export の color_encodings / caption、設計書のアクセシビリティの章、HTML の色見本
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from twbdoc.ci.a11y_rules import A11Y_RULE_IDS, AccessibilityConfig
from twbdoc.ci.config import CheckConfig, load_config
from twbdoc.ci.rules import RULE_IDS, SEVERITY_INFO, SEVERITY_WARNING, run_checks
from twbdoc.errors import InvalidFileError
from twbdoc.i18n import EN
from twbdoc.model import COLOR_CATEGORICAL, COLOR_CONTINUOUS
from twbdoc.parsers import parse_workbook
from twbdoc.parsers.colors import parse_color_encodings
from twbdoc.parsers.dashboards import parse_dashboards
from twbdoc.parsers.text_styles import parse_text_styles
from twbdoc.parsers.worksheets import parse_worksheets
from twbdoc.renderers.export_json import build_export
from twbdoc.renderers.html import render_html
from twbdoc.renderers.markdown import render

REGION = "[ds].[none:Region:nk]"
RED, GREEN, BLUE, ORANGE = "#e15759", "#59a14f", "#4e79a7", "#f28e2b"


def _palette(field: str, colors: dict[str, str]) -> str:
    maps = "".join(f"<map to='{color}'><bucket>&quot;{value}&quot;</bucket></map>" for value, color in colors.items())
    return (
        f"<style><style-rule element='mark'><encoding attr='color' field='{field}' type='palette'>"
        f"{maps}</encoding></style-rule></style>"
    )


def _sheet(
    name: str = "View",
    color: str = REGION,
    *,
    shape: str = "",
    label: str = "",
    rows: str = "[ds].[sum:Sales:qk]",
    style: str = "",
    title: str = "",
    mark: str = "Circle",
) -> str:
    encodings = f"<color column='{color}' />" if color else ""
    if shape:
        encodings += f"<shape column='{shape}' />"
    if label:
        encodings += f"<text column='{label}' />"
    layout = (
        f"<layout-options><title><formatted-text>{title}</formatted-text></title></layout-options>"
        if title else ""
    )
    return (
        f"<worksheet name='{name}'>{layout}<table>{style}"
        f"<panes><pane><mark class='{mark}' /><encodings>{encodings}</encodings></pane></panes>"
        f"<rows>{rows}</rows><cols /></table></worksheet>"
    )


def _root(
    worksheets: str = "",
    dashboards: str = "",
    datasource_style: str = "",
    actions: str = "",
) -> ET.Element:
    return ET.fromstring(
        "<workbook><datasources><datasource name='ds' caption='Sales data'>"
        "<column name='[Region]' caption='Region' datatype='string' role='dimension' type='nominal' />"
        f"{datasource_style}</datasource></datasources>"
        f"<worksheets>{worksheets}</worksheets><dashboards>{dashboards}</dashboards>"
        f"<actions>{actions}</actions></workbook>"
    )


def _findings(root: ET.Element, rule: str, config: CheckConfig | None = None):
    workbook = parse_workbook(root, "x.twb")
    return [f for f in run_checks(workbook, EN, config=config) if f.rule == rule]


def _a11y(**values) -> CheckConfig:
    return CheckConfig(accessibility=AccessibilityConfig(**values))


def _dashboard(zones: str, name: str = "D", style: str = "") -> str:
    return f"<dashboard name='{name}'>{style}<zones><zone id='1' type-v2='layout-basic'>{zones}</zone></zones></dashboard>"


# --- パーサー ------------------------------------------------------------------------


class TestColorEncodingParser:
    def test_データソースの色の割り当てを使う(self) -> None:
        root = _root(_sheet(), datasource_style=_palette("[none:Region:nk]", {"East": RED, "West": GREEN}))
        (encoding,) = parse_color_encodings(root)
        assert encoding.worksheet == "View"
        assert encoding.field == REGION
        assert encoding.kind == COLOR_CATEGORICAL
        assert encoding.colors == (("East", RED), ("West", GREEN))
        assert encoding.mark_types == ("Circle",)
        assert not (encoding.has_shape or encoding.has_label or encoding.on_axis)

    def test_ワークシートの割り当てが優先する(self) -> None:
        root = _root(
            _sheet(style=_palette(REGION, {"East": BLUE})),
            datasource_style=_palette("[none:Region:nk]", {"East": RED}),
        )
        (encoding,) = parse_color_encodings(root)
        assert encoding.colors == (("East", BLUE),)

    def test_値のエスケープを戻す(self) -> None:
        root = _root(_sheet(style=(
            f"<style><style-rule element='mark'><encoding attr='color' field='{REGION}' type='palette'>"
            "<map to='#4E79A7'><bucket>&quot;A\\&quot;B \\%&quot;</bucket></map>"
            "<map to='#f28e2b'><bucket>2024</bucket></map>"
            "</encoding></style-rule></style>"
        )))
        (encoding,) = parse_color_encodings(root)
        assert encoding.colors == (('A"B %', BLUE), ("2024", ORANGE))

    def test_形状_ラベル_行と列の併用(self) -> None:
        root = _root(
            _sheet("Shape", shape=REGION)
            + _sheet("Label", label=REGION)
            + _sheet("Axis", rows=REGION)
        )
        flags = {e.worksheet: (e.has_shape, e.has_label, e.on_axis) for e in parse_color_encodings(root)}
        assert flags == {
            "Shape": (True, False, False),
            "Label": (False, True, False),
            "Axis": (False, False, True),
        }

    def test_メジャーネームと複数のメジャーは軸で区別できる(self) -> None:
        root = _root(_sheet(color="[ds].[:Measure Names]", rows="[ds].[Multiple Values]"))
        (encoding,) = parse_color_encodings(root)
        assert encoding.on_axis

    def test_メジャーネームの色はシートで使うメジャーだけ(self) -> None:
        style = _palette("[:Measure Names]", {
            "[ds].[sum:Sales:qk]": RED,
            "[ds].[avg:Profit:qk]": GREEN,
        }).replace("&quot;", "")
        root = _root(_sheet(color="[ds].[:Measure Names]", rows="[ds].[sum:Sales:qk]"), datasource_style=style)
        (encoding,) = parse_color_encodings(root)
        assert encoding.colors == (("[ds].[sum:Sales:qk]", RED),)

    def test_メジャーネームの値の連番を外す(self) -> None:
        style = _palette("[:Measure Names]", {  # Tableau は値を "..." で囲んで書く
            "[ds].[sum:Sales:qk:3]": RED,
            "[ds].[avg:Profit:qk]:1": GREEN,
        })
        root = _root(
            _sheet(color="[ds].[:Measure Names]", rows="[ds].[sum:Sales:qk:3] + [ds].[avg:Profit:qk]"),
            datasource_style=style,
        )
        (encoding,) = parse_color_encodings(root)
        assert encoding.colors == (("[ds].[sum:Sales:qk]", RED), ("[ds].[avg:Profit:qk]", GREEN))

    def test_連続の色(self) -> None:
        interpolated = (
            "<style><style-rule element='mark'><encoding attr='color' field='[ds].[sum:Profit:qk]' "
            "type='interpolated' palette='red_green_diverging_10_0' /></style-rule></style>"
        )
        custom = (
            "<style><style-rule element='mark'><encoding attr='color' field='[ds].[sum:Sales:qk]' "
            "type='custom-interpolated'><color-palette><color>#FFFFFF</color><color>#000000</color>"
            "</color-palette></encoding></style-rule></style>"
        )
        root = _root(
            _sheet("Default", color="[ds].[sum:Quantity:qk]")
            + _sheet("Named", color="[ds].[sum:Profit:qk]", style=interpolated)
            + _sheet("Custom", color="[ds].[sum:Sales:qk]", style=custom)
        )
        encodings = {e.worksheet: e for e in parse_color_encodings(root)}
        assert {e.kind for e in encodings.values()} == {COLOR_CONTINUOUS}
        assert encodings["Default"].colors == ()
        assert encodings["Named"].palette == "red_green_diverging_10_0"
        assert encodings["Custom"].colors == (("", "#ffffff"), ("", "#000000"))

    def test_色が無いシートは含めない(self) -> None:
        assert parse_color_encodings(_root(_sheet(color=""))) == ()


class TestTextStyleParser:
    def test_文字の色_太字_シートの背景(self) -> None:
        style = (
            "<style><style-rule element='table'><format attr='background-color' value='#000000' />"
            "</style-rule></style>"
        )
        root = _root(_sheet(
            color="", style=style,
            title="<run fontcolor='#AAAAAA' fontsize='14' bold='true'>Sales</run><run>Æ&#10;</run>",
        ))
        (title,) = [s for s in parse_text_styles(root) if s.role == "worksheet-title"]
        assert title.runs == (("#aaaaaa", 14.0, True),)
        assert title.background == "#000000"

    def test_透明の背景は白とみなす(self) -> None:
        style = (
            "<style><style-rule element='table'><format attr='background-color' value='#00000000' />"
            "</style-rule></style>"
        )
        root = _root(_sheet(color="", style=style, title="<run fontcolor='#333333'>Sales</run>"))
        (title,) = parse_text_styles(root)
        assert title.background == ""

    def test_ツールヒントの背景は白(self) -> None:
        root = _root(
            "<worksheet name='A'><table><style><style-rule element='table'>"
            "<format attr='background-color' value='#000000' /></style-rule></style>"
            "<panes><pane><customized-tooltip><formatted-text><run fontcolor='#555555'>Sales</run>"
            "</formatted-text></customized-tooltip></pane></panes></table></worksheet>"
        )
        (tooltip,) = parse_text_styles(root)
        assert tooltip.role == "tooltip"
        assert tooltip.background == ""

    def test_書式ルールの色と太字_凡例タイトルの文字列は色にしない(self) -> None:
        root = _root(
            "<worksheet name='A'><table><style>"
            "<style-rule element='header'><format attr='color' value='#999999' />"
            "<format attr='font-weight' value='bold' /><format attr='font-size' value='15' /></style-rule>"
            "<style-rule element='legend-title'><format attr='color' field='[ds].[x]' value='Region' />"
            "</style-rule></style></table></worksheet>"
        )
        styles = parse_text_styles(root)
        assert [(s.role, s.runs) for s in styles] == [("header", (("#999999", 15.0, True),))]

    def test_ダッシュボードのテキストは外側のコンテナーの背景(self) -> None:
        style = (
            "<style><style-rule element='table'><format attr='background-color' value='#ffffff' /></style-rule>"
            "<style-rule element='dash-container'>"
            "<format attr='background-color' id='dash-zone_2' value='#1a1a1a' /></style-rule></style>"
        )
        root = _root(dashboards=(
            f"<dashboard name='D'>{style}<zones><zone id='1' type-v2='layout-basic'>"
            "<zone id='2' type-v2='layout-flow'><zone id='3' type-v2='text'>"
            "<formatted-text><run fontcolor='#333333'>Note</run></formatted-text></zone></zone>"
            "</zone></zones></dashboard>"
        ))
        (text,) = parse_text_styles(root)
        assert text.background == "#1a1a1a"


class TestSheetCaption:
    def _root(self, caption: str = "", on_dashboard: bool = True, shown: bool = False) -> ET.Element:
        layout = (
            f"<layout-options><caption><formatted-text><run>{caption}</run></formatted-text>"
            "</caption></layout-options>" if caption else ""
        )
        sheet = f"<worksheet name='View'>{layout}<table /></worksheet>"
        dashboards = _dashboard("<zone type-v2='title' /><zone name='View' />") if on_dashboard else ""
        root = _root(sheet, dashboards)
        if shown:
            root.append(ET.fromstring(
                "<windows><window class='worksheet' name='View'><cards><edge name='right'><strip size='160'>"
                "<card type='caption' /></strip></edge></cards></window></windows>"
            ))
        return root

    def test_ダッシュボードのシートにキャプションがなければ情報(self) -> None:
        (finding,) = _findings(self._root(), "a11y-sheet-caption")
        assert finding.severity == SEVERITY_INFO
        assert finding.target == "View"
        assert "Live CI" in finding.fix_hint

    @pytest.mark.parametrize("kwargs", [{"caption": "Sales by month"}, {"on_dashboard": False}])
    def test_キャプションがあるかダッシュボードに無ければ出ない(self, kwargs) -> None:
        assert _findings(self._root(**kwargs), "a11y-sheet-caption") == []

    def test_キャプションの表示を読む(self) -> None:
        (shown,) = parse_worksheets(self._root("x", shown=True))
        (hidden,) = parse_worksheets(self._root("x"))
        assert (shown.caption_shown, hidden.caption_shown) == (True, False)


class TestOtherParsers:
    def test_ゾーンの表示形式と_ID(self) -> None:
        root = _root(dashboards=_dashboard(
            f"<zone id='7' type-v2='filter' mode='checkdropdown' param='{REGION}' />"
        ))
        (dashboard,) = parse_dashboards(root)
        (zone,) = dashboard.zones[0].children
        assert (zone.mode, zone.zone_id) == ("checkdropdown", "7")

    def test_キャプションの段落(self) -> None:
        root = _root(
            "<worksheet name='A'><layout-options><caption><formatted-text>"
            "<run>First line</run><run>Æ&#10;</run><run>Second line</run>"
            "</formatted-text></caption></layout-options><table /></worksheet>"
        )
        (worksheet,) = parse_worksheets(root)
        assert worksheet.caption == "First line\nSecond line"


# --- CI ルール -----------------------------------------------------------------------


class TestRuleRegistry:
    def test_すべての_a11y_ルールが登録されている(self) -> None:
        assert set(A11Y_RULE_IDS) <= set(RULE_IDS)
        assert all(rule.startswith("a11y-") for rule in A11Y_RULE_IDS)


class TestTextContrast:
    def _root(self, run: str, style: str = "") -> ET.Element:
        return _root(_sheet(color="", style=style, title=run))

    def test_薄い文字は警告(self) -> None:
        (finding,) = _findings(self._root("<run fontcolor='#aaaaaa' fontsize='12'>Sales</run>"),
                               "a11y-text-contrast")
        assert finding.severity == SEVERITY_WARNING
        assert finding.target == "View / worksheet title"
        assert "#aaaaaa" in finding.message and "2.32:1" in finding.message
        assert finding.fix_tools == ("format-worksheets",)

    def test_十分に濃い文字は出ない(self) -> None:
        assert _findings(self._root("<run fontcolor='#767676' fontsize='12'>Sales</run>"),
                         "a11y-text-contrast") == []

    @pytest.mark.parametrize("run", [
        "<run fontcolor='#888888' fontsize='18'>Sales</run>",
        "<run fontcolor='#888888' fontsize='14' bold='true'>Sales</run>",
    ])
    def test_大きな文字は3対1でよい(self, run: str) -> None:
        assert _findings(self._root(run), "a11y-text-contrast") == []

    def test_太字でも小さければ4_5対1(self) -> None:
        run = "<run fontcolor='#888888' fontsize='12' bold='true'>Sales</run>"
        assert len(_findings(self._root(run), "a11y-text-contrast")) == 1

    def test_暗い背景の暗い文字(self) -> None:
        style = (
            "<style><style-rule element='title'><format attr='background-color' value='#000000' />"
            "</style-rule></style>"
        )
        (finding,) = _findings(self._root("<run fontcolor='#333333'>Sales</run>", style), "a11y-text-contrast")
        assert "#000000" in finding.message

    def test_ツールヒントは情報(self) -> None:
        root = _root(
            "<worksheet name='A'><table><panes><pane><customized-tooltip><formatted-text>"
            "<run fontcolor='#bbbbbb'>Sales</run><run fontcolor='#cccccc'>Profit</run>"
            "</formatted-text></customized-tooltip></pane></panes></table></worksheet>"
        )
        (finding,) = _findings(root, "a11y-text-contrast")
        assert finding.severity == SEVERITY_INFO
        assert "#cccccc" in finding.message and "1 more" in finding.message

    def test_しきい値を変えられる(self) -> None:
        root = self._root("<run fontcolor='#767676' fontsize='12'>Sales</run>")
        assert len(_findings(root, "a11y-text-contrast", _a11y(text_contrast=7.0))) == 1


class TestSmallFont:
    def test_既定は9pt未満を警告(self) -> None:
        root = _root(_sheet(color="", title="<run fontsize='8'>Sales</run>"))
        (finding,) = _findings(root, "a11y-small-font")
        assert finding.severity == SEVERITY_WARNING
        assert "8pt" in finding.message and "9pt" in finding.message

    def test_9pt_は出ない_設定で上げられる(self) -> None:
        root = _root(_sheet(color="", title="<run fontsize='9'>Sales</run>"))
        assert _findings(root, "a11y-small-font") == []
        assert len(_findings(root, "a11y-small-font", _a11y(min_font_size=10))) == 1


class TestColorVision:
    def test_赤と緑は2型で見分けにくい(self) -> None:
        root = _root(_sheet(), datasource_style=_palette("[none:Region:nk]", {"East": RED, "West": GREEN}))
        (finding,) = _findings(root, "a11y-color-vision")
        assert finding.severity == SEVERITY_WARNING
        assert finding.target == "View / Region"
        assert '"East" (#e15759) and "West" (#59a14f)' in finding.message
        assert "deutan" in finding.message

    def test_青とオレンジは出ない(self) -> None:
        root = _root(_sheet(), datasource_style=_palette("[none:Region:nk]", {"East": BLUE, "West": ORANGE}))
        assert _findings(root, "a11y-color-vision") == []

    def test_同じ色の値は比べない(self) -> None:
        root = _root(_sheet(), datasource_style=_palette("[none:Region:nk]", {"East": RED, "West": RED}))
        assert _findings(root, "a11y-color-vision") == []

    def test_しきい値を変えられる(self) -> None:
        root = _root(_sheet(), datasource_style=_palette("[none:Region:nk]", {"East": RED, "West": GREEN}))
        assert _findings(root, "a11y-color-vision", _a11y(min_color_difference=0.5)) == []

    def test_赤と緑の連続パレット(self) -> None:
        style = (
            "<style><style-rule element='mark'><encoding attr='color' field='[ds].[sum:Profit:qk]' "
            "type='interpolated' palette='red_green_diverging_10_0' /></style-rule></style>"
        )
        root = _root(_sheet(color="[ds].[sum:Profit:qk]", style=style))
        (finding,) = _findings(root, "a11y-color-vision")
        assert "red_green_diverging_10_0" in finding.message


class TestColorOnly:
    def test_色だけで区別していれば情報(self) -> None:
        (finding,) = _findings(_root(_sheet()), "a11y-color-only")
        assert finding.severity == SEVERITY_INFO
        assert finding.target == "View / Region"

    @pytest.mark.parametrize("sheet", [
        _sheet(shape=REGION), _sheet(label=REGION), _sheet(rows=REGION),
        _sheet(color="[ds].[sum:Profit:qk]"),
    ])
    def test_ほかの手がかりがあるか連続なら出ない(self, sheet: str) -> None:
        assert _findings(_root(sheet), "a11y-color-only") == []


class TestTooManyColors:
    COLORS = {f"V{i}": f"#{i:02x}{i:02x}{i:02x}" for i in range(11)}

    def test_10色を超えると警告(self) -> None:
        root = _root(_sheet(style=_palette(REGION, self.COLORS)))
        (finding,) = _findings(root, "a11y-too-many-colors")
        assert "11 colours" in finding.message

    def test_上限を変えられる(self) -> None:
        root = _root(_sheet(style=_palette(REGION, self.COLORS)))
        assert _findings(root, "a11y-too-many-colors", _a11y(max_colors=12)) == []


class TestFilterControl:
    def test_スライダー_入力欄_範囲は情報(self) -> None:
        root = _root(dashboards=_dashboard(
            "<zone type-v2='title' />"
            f"<zone id='2' type-v2='filter' mode='slider' param='{REGION}' />"
            "<zone id='3' type-v2='paramctrl' mode='type_in' param='[Parameters].[Top N]' />"
            "<zone id='4' type-v2='filter' param='[ds].[sum:Sales:qk]' />"
        ))
        findings = _findings(root, "a11y-filter-control")
        assert {f.target for f in findings} == {"D / Region", "D / Top N", "D / Sales (Sum)"}
        assert {f.severity for f in findings} == {SEVERITY_INFO}
        messages = " ".join(f.message for f in findings)
        assert "slider" in messages and "type in" in messages and "range slider" in messages

    @pytest.mark.parametrize("mode", ["checkdropdown", "dropdown", "radiolist", "checklist"])
    def test_リストとドロップダウンは出ない(self, mode: str) -> None:
        root = _root(dashboards=_dashboard(f"<zone type-v2='filter' mode='{mode}' param='{REGION}' />"))
        assert _findings(root, "a11y-filter-control") == []


class TestHoverAction:
    def test_ホバーのアクションは警告(self) -> None:
        actions = (
            "<action caption='Highlight on hover' name='[Action1]'><activation type='on-hover' />"
            "<command command='tsc:brush' /></action>"
            "<action caption='Filter on select' name='[Action2]'><activation type='on-select' />"
            "<command command='tsc:tsl-filter' /></action>"
        )
        (finding,) = _findings(_root(actions=actions), "a11y-hover-action")
        assert finding.target == "Highlight on hover"
        assert finding.severity == SEVERITY_WARNING


class TestDashboardStructure:
    def test_最初がビューなら読み上げ順の情報(self) -> None:
        root = _root(_sheet(color=""), _dashboard("<zone name='View' /><zone type-v2='title' />"))
        (finding,) = _findings(root, "a11y-reading-order")
        assert finding.target == "D"

    def test_最初がタイトルなら出ない_レイアウトは飛ばす(self) -> None:
        root = _root(_sheet(color=""), _dashboard(
            "<zone type-v2='layout-flow'><zone type-v2='empty' /><zone type-v2='title' /></zone>"
            "<zone name='View' />"
        ))
        assert _findings(root, "a11y-reading-order") == []

    def test_説明のテキストがなければ情報(self) -> None:
        root = _root(dashboards=_dashboard("<zone type-v2='title' />")
                     + _dashboard("<zone type-v2='text'><formatted-text><run>About</run></formatted-text></zone>",
                                  name="E"))
        (finding,) = _findings(root, "a11y-dashboard-description")
        assert finding.target == "D"


class TestAllCapsTitle:
    @pytest.mark.parametrize("title, expected", [
        ("<run>SALES BY REGION</run>", 1),
        ("<run>Sales by region</run>", 0),
        ("<run>&lt;Sheet Name&gt; KPI</run>", 0),  # プレースホルダーは除き、3 文字以下は対象外
        ("<run>売上 TOTAL</run>", 1),
    ])
    def test_すべて大文字のタイトル(self, title: str, expected: int) -> None:
        root = _root(_sheet(color="", title=title))
        assert len(_findings(root, "a11y-all-caps-title")) == expected


# --- 設定 ------------------------------------------------------------------------------


class TestAccessibilityConfig:
    def _load(self, tmp_path: Path, data: dict) -> CheckConfig:
        path = tmp_path / ".twbdoc.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return load_config(path)

    def test_既定値(self) -> None:
        assert CheckConfig().accessibility == AccessibilityConfig()

    def test_読み込み(self, tmp_path: Path) -> None:
        config = self._load(tmp_path, {"accessibility": {
            "min_font_size": 10, "max_colors": 8, "text_contrast": 7,
            "large_text_contrast": 4.5, "min_color_difference": 15.5,
        }})
        assert config.accessibility == AccessibilityConfig(10.0, 8, 7.0, 4.5, 15.5)

    @pytest.mark.parametrize("section", [
        {"unknown": 1},
        {"min_font_size": 0},
        {"min_font_size": "9"},
        {"max_colors": 2.5},
        {"text_contrast": True},
        "not an object",
    ])
    def test_不正な設定はエラー(self, tmp_path: Path, section) -> None:
        with pytest.raises(InvalidFileError):
            self._load(tmp_path, {"accessibility": section})

    def test_ルールを止められる(self, tmp_path: Path) -> None:
        config = self._load(tmp_path, {"rules": {"a11y-color-only": "off"}})
        assert _findings(_root(_sheet()), "a11y-color-only", config) == []


# --- 出力 ------------------------------------------------------------------------------


def _sample_workbook():
    root = _root(
        _sheet(), _dashboard("<zone name='View' />"),
        datasource_style=_palette("[none:Region:nk]", {"East": RED, "West": GREEN}),
    )
    return parse_workbook(root, "x.twb")


class TestOutputs:
    def test_export_に色のエンコードとキャプション(self) -> None:
        (sheet,) = build_export(_sample_workbook(), EN)["worksheets"]
        assert sheet["caption"] == ""
        (encoding,) = sheet["color_encodings"]
        assert encoding["display_name"] == "Region"
        assert encoding["kind"] == "categorical"
        assert encoding["colors"] == [{"value": "East", "color": RED}, {"value": "West", "color": GREEN}]
        assert encoding["also_on_shape"] is False
        json.dumps(sheet)

    def test_設計書にアクセシビリティの章(self) -> None:
        markdown = render(_sample_workbook())
        assert "## 13. アクセシビリティ" in markdown
        assert "### 13.1 色のエンコード" in markdown
        assert f"East ■ {RED}" in markdown
        assert "色覚で見分けにくい色" in markdown
        assert "## 14. テーブル別フィールド一覧 (参考)" in markdown

    def test_英語の設計書(self) -> None:
        markdown = render(_sample_workbook(), t=EN)
        assert "## 13. Accessibility" in markdown
        assert "Colours hard to tell apart" in markdown

    def test_HTML_では色見本になる(self) -> None:
        html = render_html(f"| 色 |\n|---|\n| East ■ {RED} |\n", "t")
        assert f'<span class="swatch" style="background:{RED}" aria-hidden="true"></span>{RED}' in html

    def test_見え方の列は見本だけで読み上げのラベルを持つ(self) -> None:
        markdown = render(_sample_workbook())
        row = next(line for line in markdown.splitlines() if line.startswith("| View | Region |"))
        cells = [cell.strip() for cell in row.strip("|").split("|")]
        assert all(cell.startswith("■#") and " " not in cell for cell in cells[3:6])
        html = render_html(f"| 1 型 |\n|---|\n| ■{RED}■{GREEN} |\n", "t")
        assert f'<td><span class="swatches"><span class="swatch" style="background:{RED}" role="img" ' in html
        assert f'aria-label="{RED}" title="{RED}"></span><span' in html

    def test_連続の色は色の欄にパレット名(self) -> None:
        style = (
            "<style><style-rule element='mark'><encoding attr='color' field='[ds].[sum:Profit:qk]' "
            "type='interpolated' palette='orange_blue_diverging_10_0' /></style-rule></style>"
        )
        markdown = render(parse_workbook(_root(_sheet(color="[ds].[sum:Profit:qk]", style=style)), "x.twb"))
        assert "| 連続: orange_blue_diverging_10_0 |" in markdown
