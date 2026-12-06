"""アクセシビリティのルール (a11y-*)。

基準は WCAG 2.2 AA (JIS X 8341-3 と同等) と、Tableau 公式ヘルプの
アクセシビリティの推奨 (アクセシブルなビューの作成・ダッシュボード)。しきい値は
.twbdoc.json の "accessibility" で変えられる。

色・文字・ダッシュボードの構成など、ワークブックから機械で判定できることだけを見る。
説明文の内容や代替テキストの良し悪しは判定しない (Tableau Agent と人が決める)。
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..colors import (
    CVD_KINDS,
    CVD_LABELS,
    Rgb,
    color_difference,
    contrast_ratio,
    parse_hex,
)
from ..fieldref import humanize_field_ref
from ..i18n import Translator
from ..model import COLOR_CATEGORICAL, ColorEncoding, TextStyle, Workbook, Zone
from ..parsers.dashboards import ZONE_TYPE_TEXT, ZONE_TYPE_TITLE, reading_order, walk_zones
from ..parsers.text_styles import SOURCE_FORMAT, TEXT_ROLE_TOOLTIP
from .style_rules import FORMAT_PREFIX, role_key, role_label

if TYPE_CHECKING:  # 循環 import 回避
    from .rules import Finding

WHITE: Rgb = (1.0, 1.0, 1.0)

RULE_TEXT_CONTRAST = "a11y-text-contrast"
RULE_COLOR_VISION = "a11y-color-vision"
RULE_COLOR_ONLY = "a11y-color-only"
RULE_TOO_MANY_COLORS = "a11y-too-many-colors"
RULE_SMALL_FONT = "a11y-small-font"
RULE_FILTER_CONTROL = "a11y-filter-control"
RULE_HOVER_ACTION = "a11y-hover-action"
RULE_READING_ORDER = "a11y-reading-order"
RULE_DASHBOARD_DESCRIPTION = "a11y-dashboard-description"
RULE_ALL_CAPS_TITLE = "a11y-all-caps-title"
RULE_SHEET_CAPTION = "a11y-sheet-caption"

A11Y_RULE_IDS = (
    RULE_TEXT_CONTRAST,
    RULE_COLOR_VISION,
    RULE_COLOR_ONLY,
    RULE_TOO_MANY_COLORS,
    RULE_SMALL_FONT,
    RULE_FILTER_CONTROL,
    RULE_HOVER_ACTION,
    RULE_READING_ORDER,
    RULE_DASHBOARD_DESCRIPTION,
    RULE_ALL_CAPS_TITLE,
    RULE_SHEET_CAPTION,
)

# 説明・キャプションは Live CI の編集タブでも書ける (edits.set_dashboard_text / set_sheet_caption)
LIVE_EDIT_HINT = (
    "Live CI の編集タブでも、プレビューしてから書き込めます。",
    " You can also preview and write it from the Live CI Edit tab.",
)

# 書式を直す Tableau MCP ツール (色・フォント)
FORMAT_TOOLS = ("format-worksheets",)

# 大きな文字 (WCAG: 18pt 以上、または太字で 14pt 以上) は 3:1 でよい
LARGE_TEXT_SIZE = 18.0
LARGE_BOLD_TEXT_SIZE = 14.0

# Tableau の案内で WCAG に適合するとされる表示形式は、単一値 / 複数値のリストとドロップダウン。
# それ以外 (スライダー・入力欄・ワイルドカード一致など) を知らせる。
_FILTER_MODE_LABELS = {
    "slider": ("スライダー", "slider"),
    "typein": ("入力欄", "type in"),
    "type_in": ("入力欄", "type in"),
    "pattern": ("ワイルドカード一致", "wildcard match"),
}
_RANGE_LABEL = ("範囲のスライダー", "range slider")

# 役割の名前 (style_rules.ROLE_LABELS に無いもの)
_EXTRA_ROLE_LABELS = {
    "dashboard-text": ("ダッシュボードのテキスト", "dashboard text"),
    "mark-label": ("マークラベル", "mark label"),
    "annotation": ("注釈", "annotation"),
}


@dataclass(frozen=True)
class AccessibilityConfig:
    """.twbdoc.json の "accessibility"。"""

    min_font_size: float = 9.0
    max_colors: int = 10
    text_contrast: float = 4.5
    large_text_contrast: float = 3.0
    # 2 色の色差 (ΔE00) がこれ未満なら見分けにくいとみなす
    min_color_difference: float = 10.0


def accessibility_findings(
    workbook: Workbook, t: Translator, config: AccessibilityConfig
) -> list[Finding]:
    findings: list[Finding] = []
    findings.extend(_text_contrast(workbook, t, config))
    findings.extend(_small_font(workbook, t, config))
    findings.extend(_color_vision(workbook, t, config))
    findings.extend(_color_only(workbook, t))
    findings.extend(_too_many_colors(workbook, t, config))
    findings.extend(_filter_controls(workbook, t))
    findings.extend(_hover_actions(workbook, t))
    findings.extend(_reading_order(workbook, t))
    findings.extend(_dashboard_descriptions(workbook, t))
    findings.extend(_all_caps_titles(workbook, t))
    findings.extend(_sheet_captions(workbook, t))
    return findings


# --- 文字 -----------------------------------------------------------------------


def _label(style: TextStyle, t: Translator) -> str:
    key = role_key(style)
    pair = _EXTRA_ROLE_LABELS.get(style.role) if style.source != SOURCE_FORMAT else None
    if pair:
        return t(*pair)
    label = role_label(key, t)
    if label.startswith(FORMAT_PREFIX):
        # 役割の名前が無い書式ルールは、要素名をそのまま出す
        return t(f"{style.role} の書式", f"{style.role} format")
    return label


def _target(style: TextStyle, t: Translator) -> str:
    owner = style.owner or t("ワークブック全体", "Whole workbook")
    return f"{owner} / {_label(style, t)}"


def _fmt_size(size: float) -> str:
    return f"{size:g}pt"


def _text_contrast(workbook: Workbook, t: Translator, config: AccessibilityConfig) -> list[Finding]:
    from .rules import SEVERITY_INFO, SEVERITY_WARNING, _make

    # 対象 (シート / 役割) ごとに、最もコントラストの低い文字だけを出す
    worst: dict[str, tuple[float, float, str, str, int]] = {}
    tooltips: set[str] = set()
    for style in workbook.text_styles:
        background_hex = style.background or "#ffffff"
        background = parse_hex(background_hex) or WHITE
        for color_hex, size, bold in style.runs:
            color = parse_hex(color_hex)
            if color is None:
                continue
            large = size is not None and (size >= LARGE_TEXT_SIZE or (bold and size >= LARGE_BOLD_TEXT_SIZE))
            need = config.large_text_contrast if large else config.text_contrast
            ratio = contrast_ratio(color, background)
            if ratio >= need:
                continue
            target = _target(style, t)
            if style.source != SOURCE_FORMAT and style.role == TEXT_ROLE_TOOLTIP:
                tooltips.add(target)
            current = worst.get(target)
            count = (current[4] if current else 0) + 1
            if current is None or ratio < current[0]:
                worst[target] = (ratio, need, color_hex, background_hex, count)
            else:
                worst[target] = (*current[:4], count)
    findings: list[Finding] = []
    for target, (ratio, need, color_hex, background_hex, count) in sorted(worst.items()):
        more = t(f"ほかに {count - 1} か所。", f" {count - 1} more.") if count > 1 else ""
        findings.append(
            _make(
                RULE_TEXT_CONTRAST,
                # ツールヒントはもともとキーボードやスクリーンリーダーで使えない (Tableau の案内) ため情報にする
                SEVERITY_INFO if target in tooltips else SEVERITY_WARNING,
                t("文字のコントラスト不足", "Low text contrast"),
                target,
                t(
                    f"文字の色 {color_hex} と背景 {background_hex} のコントラスト比が {ratio:.2f}:1 です "
                    f"(WCAG 2.2 AA の基準は {need:g}:1 以上)。{more}",
                    f"Text colour {color_hex} on {background_hex} has a contrast ratio of {ratio:.2f}:1 "
                    f"(WCAG 2.2 AA needs {need:g}:1 or more).{more}",
                ),
                t(
                    "文字の色を濃くするか、背景を明るくしてください。黒に近い色 (#333333 など) なら白地で十分な差になります。",
                    "Use a darker text colour or a lighter background. A near-black colour such as #333333 "
                    "is enough on white.",
                ),
                FORMAT_TOOLS,
            )
        )
    return findings


def _small_font(workbook: Workbook, t: Translator, config: AccessibilityConfig) -> list[Finding]:
    from .rules import SEVERITY_WARNING, _make

    smallest: dict[str, float] = {}
    for style in workbook.text_styles:
        sizes = [size for _, size, _ in style.runs if size is not None]
        if style.font_size is not None:
            sizes.append(style.font_size)
        if not sizes or min(sizes) >= config.min_font_size:
            continue
        target = _target(style, t)
        smallest[target] = min(min(sizes), smallest.get(target, min(sizes)))
    return [
        _make(
            RULE_SMALL_FONT,
            SEVERITY_WARNING,
            t("小さすぎる文字", "Text too small"),
            target,
            t(
                f"{_fmt_size(size)} の文字があります (最小 {_fmt_size(config.min_font_size)})。",
                f"Some text is {_fmt_size(size)} (minimum {_fmt_size(config.min_font_size)}).",
            ),
            t(
                "文字を大きくしてください。ワークブック全体の既定は [書式設定] > [ワークブック] で変えられます。",
                "Increase the font size. Set workbook-wide defaults in Format > Workbook.",
            ),
            FORMAT_TOOLS,
        )
        for target, size in sorted(smallest.items())
    ]


# --- 色 ---------------------------------------------------------------------------


def _caption_map(workbook: Workbook) -> dict[str, str]:
    captions = {
        field.name: field.display_name
        for datasource in workbook.datasources
        for field in datasource.fields
    }
    captions.update({calc.name: calc.display_name for calc in workbook.calculated_fields})
    return captions


def _encoding_target(encoding: ColorEncoding, captions: dict[str, str], t: Translator) -> str:
    return f"{encoding.worksheet} / {humanize_field_ref(encoding.field, captions, t)}"


def _value_label(value: str, captions: dict[str, str], t: Translator) -> str:
    # メジャーネームの値は '[データソース].[sum:Sales:qk]' のような参照
    if value.startswith("[") and value.endswith("]"):
        return humanize_field_ref(value, captions, t)
    return value or "—"


def _color_vision(workbook: Workbook, t: Translator, config: AccessibilityConfig) -> list[Finding]:
    from .rules import SEVERITY_WARNING, _make

    captions = _caption_map(workbook)
    findings: list[Finding] = []
    seen: set[str] = set()
    for encoding in workbook.color_encodings:
        target = _encoding_target(encoding, captions, t)
        if target in seen:
            continue
        problems = (
            _categorical_problems(encoding, captions, t, config)
            if encoding.kind == COLOR_CATEGORICAL
            else _continuous_problems(encoding, t, config)
        )
        if not problems:
            continue
        seen.add(target)
        shown = problems[:3]
        more = len(problems) - len(shown)
        tail = t(f"ほかに {more} 組。", f" {more} more.") if more else ""
        findings.append(
            _make(
                RULE_COLOR_VISION,
                SEVERITY_WARNING,
                t("色覚で見分けにくい色", "Colours hard to tell apart"),
                target,
                t("見分けにくい色があります: ", "Some colours are hard to tell apart: ")
                + t("、", "; ").join(shown) + t("。", ".") + tail,
                t(
                    "Tableau の Color Blind パレット ([色の編集] > [パレットの割り当て]) にするか、"
                    "明るさの差が大きい色を選んでください。ラベルや形状を足すと、色だけに頼らずに済みます。",
                    "Assign Tableau's Color Blind palette (Edit Colors > Assign Palette) or pick colours "
                    "that differ in lightness. Adding labels or shapes also avoids relying on colour alone.",
                ),
                FORMAT_TOOLS,
            )
        )
    return findings


def _categorical_problems(
    encoding: ColorEncoding, captions: dict[str, str], t: Translator, config: AccessibilityConfig
) -> list[str]:
    colors: dict[str, tuple[str, Rgb]] = {}
    for value, color_hex in encoding.colors:
        rgb = parse_hex(color_hex)
        # 同じ色を割り当てた値は、意図して同じグループにしたものとみなす
        if rgb is not None and color_hex not in colors:
            colors[color_hex] = (_value_label(value, captions, t), rgb)
    problems: list[tuple[float, str]] = []
    for (hex_a, (label_a, a)), (hex_b, (label_b, b)) in itertools.combinations(colors.items(), 2):
        pair = t(f"「{label_a}」({hex_a}) と「{label_b}」({hex_b})",
                 f'"{label_a}" ({hex_a}) and "{label_b}" ({hex_b})')
        normal = color_difference(a, b)
        if normal < config.min_color_difference:
            problems.append((normal, t(f"{pair} は色差 {normal:.1f}", f"{pair}: difference {normal:.1f}")))
            continue
        kind, diff = min(((kind, color_difference(a, b, kind)) for kind in CVD_KINDS), key=lambda x: x[1])
        if diff < config.min_color_difference:
            problems.append(
                (diff, t(f"{pair} は {t(*CVD_LABELS[kind])} で色差 {diff:.1f}",
                         f"{pair}: difference {diff:.1f} for {t(*CVD_LABELS[kind])} vision"))
            )
    return [text for _, text in sorted(problems)]


def _continuous_problems(encoding: ColorEncoding, t: Translator, config: AccessibilityConfig) -> list[str]:
    name = encoding.palette.lower()
    if "red" in name and "green" in name:
        return [t(f"赤と緑のパレット ({encoding.palette})", f"a red-green palette ({encoding.palette})")]
    ends = [parse_hex(color) for _, color in encoding.colors]
    ends = [rgb for rgb in ends if rgb is not None]
    if len(ends) < 2:
        return []
    first, last = ends[0], ends[-1]
    kind, diff = min(((kind, color_difference(first, last, kind)) for kind in CVD_KINDS), key=lambda x: x[1])
    if diff < config.min_color_difference:
        return [t(f"パレットの両端の色が {t(*CVD_LABELS[kind])} で色差 {diff:.1f}",
                  f"the two ends of the palette differ by only {diff:.1f} for {t(*CVD_LABELS[kind])} vision")]
    return []


def _color_only(workbook: Workbook, t: Translator) -> list[Finding]:
    from .rules import SEVERITY_INFO, _make

    captions = _caption_map(workbook)
    findings: dict[str, Finding] = {}
    for encoding in workbook.color_encodings:
        if encoding.kind != COLOR_CATEGORICAL:
            continue
        if encoding.has_shape or encoding.has_label or encoding.on_axis:
            continue
        target = _encoding_target(encoding, captions, t)
        findings.setdefault(
            target,
            _make(
                RULE_COLOR_ONLY,
                SEVERITY_INFO,
                t("色だけで区別", "Colour as the only cue"),
                target,
                t(
                    "色だけで値を区別しています。同じフィールドが形状・ラベル・行や列のどこにもありません。",
                    "Values are told apart by colour only; the field is not on Shape, Label, Rows or Columns.",
                ),
                t(
                    "マークラベルを表示するか、同じフィールドを形状にも置いてください (線のグラフなら形状を足す)。",
                    "Show mark labels, or put the same field on Shape as well (add shapes to line marks).",
                ),
                FORMAT_TOOLS,
            ),
        )
    return list(findings.values())


def _too_many_colors(workbook: Workbook, t: Translator, config: AccessibilityConfig) -> list[Finding]:
    from .rules import SEVERITY_WARNING, _make

    captions = _caption_map(workbook)
    findings: dict[str, Finding] = {}
    for encoding in workbook.color_encodings:
        if encoding.kind != COLOR_CATEGORICAL:
            continue
        count = len({color for _, color in encoding.colors})
        if count <= config.max_colors:
            continue
        target = _encoding_target(encoding, captions, t)
        findings.setdefault(
            target,
            _make(
                RULE_TOO_MANY_COLORS,
                SEVERITY_WARNING,
                t("色が多すぎる", "Too many colours"),
                target,
                t(f"{count} 色を使っています (上限 {config.max_colors} 色)。",
                  f"The view uses {count} colours (limit {config.max_colors})."),
                t(
                    "値をグループにまとめるか、上位だけに色を付けて残りを「その他」にしてください。",
                    "Group the values, or colour only the top ones and put the rest in \"Other\".",
                ),
                FORMAT_TOOLS,
            ),
        )
    return list(findings.values())


# --- ダッシュボード・操作 --------------------------------------------------------------


def _control_label(zone: Zone, workbook: Workbook, t: Translator) -> str:
    if zone.zone_type == "paramctrl":
        for parameter in workbook.parameters:
            if zone.param.endswith(parameter.name):
                return parameter.display_name
    return humanize_field_ref(zone.param, _caption_map(workbook), t) if zone.param else zone.name


def _filter_controls(workbook: Workbook, t: Translator) -> list[Finding]:
    from .rules import SEVERITY_INFO, _make

    findings: dict[str, Finding] = {}
    for dashboard in workbook.dashboards:
        for zone in walk_zones(dashboard.zones):
            if zone.zone_type not in ("filter", "paramctrl"):
                continue
            mode_pair = _FILTER_MODE_LABELS.get(zone.mode)
            if mode_pair is None and zone.zone_type == "filter" and not zone.mode and zone.param.endswith(":qk]"):
                # 連続のフィールドのフィルターは、表示形式を指定しなければ範囲のスライダー
                mode_pair = _RANGE_LABEL
            if mode_pair is None:
                continue
            label = _control_label(zone, workbook, t)
            target = f"{dashboard.name} / {label}"
            findings.setdefault(
                target,
                _make(
                    RULE_FILTER_CONTROL,
                    SEVERITY_INFO,
                    t("フィルターの表示形式", "Filter control type"),
                    target,
                    t(
                        f"「{label}」は{t(*mode_pair)}で表示しています。Tableau の案内で WCAG に適合するとされる"
                        "形式は、単一値・複数値のリストとドロップダウンです。",
                        f'"{label}" is shown as a {t(*mode_pair)}. Tableau lists single-value and '
                        "multiple-value lists and drop-downs as the WCAG-conformant control types.",
                    ),
                    t(
                        "表示形式をリストかドロップダウンに変えてください (単一値のときは「すべて」の表示を外す)。",
                        "Change the control to a list or a drop-down (for single values, hide \"All\").",
                    ),
                ),
            )
    return list(findings.values())


def _hover_actions(workbook: Workbook, t: Translator) -> list[Finding]:
    from .rules import SEVERITY_WARNING, _make

    findings: dict[str, Finding] = {}
    for action in workbook.actions:
        if action.activation != "on-hover":
            continue
        target = action.caption or action.name
        findings.setdefault(
            target,
            _make(
                RULE_HOVER_ACTION,
                SEVERITY_WARNING,
                t("ホバーだけで動くアクション", "Hover-only action"),
                target,
                t(
                    "マウスを乗せたときだけ動くアクションです。キーボードやスクリーンリーダーでは使えません。",
                    "The action runs only on hover, so keyboard and screen reader users cannot use it.",
                ),
                t(
                    "アクションの実行方法を「選択」にしてください。必要な情報は、タイトルやラベルにも出してください。",
                    "Run the action on Select instead, and show the key information in titles or labels too.",
                ),
            ),
        )
    return list(findings.values())


def _reading_order(workbook: Workbook, t: Translator) -> list[Finding]:
    from .rules import SEVERITY_INFO, _make

    findings: list[Finding] = []
    for dashboard in workbook.dashboards:
        objects = reading_order(dashboard)
        if not objects or objects[0].zone_type in (ZONE_TYPE_TITLE, ZONE_TYPE_TEXT):
            continue
        findings.append(
            _make(
                RULE_READING_ORDER,
                SEVERITY_INFO,
                t("読み上げ順", "Reading order"),
                dashboard.name,
                t(
                    "最初のオブジェクトがタイトルでも説明のテキストでもありません。スクリーンリーダーは"
                    "オブジェクトを追加した順に読み上げます。",
                    "The first object is neither a title nor a description. Screen readers read objects "
                    "in the order they were added.",
                ),
                t(
                    "ダッシュボードのタイトルを表示するか、説明のテキストオブジェクトを最初に置いてください。"
                    + LIVE_EDIT_HINT[0],
                    "Show the dashboard title, or put a description text object first." + LIVE_EDIT_HINT[1],
                ),
            )
        )
    return findings


def _dashboard_descriptions(workbook: Workbook, t: Translator) -> list[Finding]:
    from .rules import SEVERITY_INFO, _make

    return [
        _make(
            RULE_DASHBOARD_DESCRIPTION,
            SEVERITY_INFO,
            t("ダッシュボードの説明がない", "No dashboard description"),
            dashboard.name,
            t(
                "説明のテキストオブジェクトがありません。目的と、フィルターや凡例の使い方を書いてください。",
                "There is no description text object. Describe the purpose and how to use the filters "
                "and legends.",
            ),
            t(
                "テキストオブジェクトを追加し、ダッシュボードの最初に置いてください。" + LIVE_EDIT_HINT[0],
                "Add a text object and place it first on the dashboard." + LIVE_EDIT_HINT[1],
            ),
        )
        for dashboard in workbook.dashboards
        if not any(zone.zone_type == ZONE_TYPE_TEXT and zone.text for zone in walk_zones(dashboard.zones))
    ]


def _sheet_captions(workbook: Workbook, t: Translator) -> list[Finding]:
    """ダッシュボードに置いたワークシートに、キャプションの文章がない。"""
    from .rules import SEVERITY_INFO, _make

    return [
        _make(
            RULE_SHEET_CAPTION,
            SEVERITY_INFO,
            t("キャプションがない", "No caption"),
            sheet.name,
            t(
                "キャプションがありません。スクリーンリーダーの利用者は、キャプションでビューの内容を知ります。",
                "The sheet has no caption. Screen reader users rely on captions to learn what a view shows.",
            ),
            t(
                "ビューが示すことと読み方を 1〜2 文でキャプションに書き、[ワークシート] > [キャプションを表示] を"
                "オンにしてください。" + LIVE_EDIT_HINT[0],
                "Write one or two sentences on what the view shows and how to read it, and turn on "
                "Worksheet > Show Caption." + LIVE_EDIT_HINT[1],
            ),
        )
        for sheet in workbook.worksheets
        if sheet.dashboards and not sheet.caption.strip()
    ]


_PLACEHOLDER = re.compile(r"<[^<>]*>")


def _all_caps_titles(workbook: Workbook, t: Translator) -> list[Finding]:
    from .rules import SEVERITY_INFO, _make

    findings: list[Finding] = []
    for worksheet in workbook.worksheets:
        text = _PLACEHOLDER.sub("", worksheet.title)
        letters = [c for c in text if c.isascii() and c.isalpha()]
        if len(letters) < 4 or any(c.islower() for c in letters):
            continue
        findings.append(
            _make(
                RULE_ALL_CAPS_TITLE,
                SEVERITY_INFO,
                t("すべて大文字のタイトル", "All-caps title"),
                worksheet.name,
                t(
                    f"タイトル「{worksheet.title.strip()}」がすべて大文字です。読みにくく、"
                    "スクリーンリーダーが 1 文字ずつ読むことがあります。",
                    f'The title "{worksheet.title.strip()}" is all caps, which is harder to read and may be '
                    "spelled out by screen readers.",
                ),
                t("大文字と小文字を混ぜて書いてください。", "Use sentence or title case."),
            )
        )
    return findings
