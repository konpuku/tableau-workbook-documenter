"""アクセシビリティの章のレンダリング。

- 色のエンコード: ワークシートごとに、色に置いたフィールドの色と、色覚の型ごとの見え方
- 検査結果: ci/a11y_rules.py の検出 (設計書では既定のしきい値で判定する)

色見本は「■ #rrggbb」(見本とコード) か「■#rrggbb」(見本だけ) と書く。HTML では、この形を
色の付いた四角に置き換える (renderers/html.py)。
"""

from __future__ import annotations

from ..ci.a11y_rules import AccessibilityConfig, accessibility_findings
from ..ci.rules import SEVERITY_ORDER
from ..colors import CVD_KINDS, CVD_LABELS, parse_hex, simulate_cvd, to_hex
from ..fieldref import humanize_field_ref
from ..i18n import JA, Translator
from ..model import COLOR_CATEGORICAL, ColorEncoding, Workbook
from .tables import table as _table

SWATCH = "■"

SEVERITY_LABELS = {
    "error": ("✖ エラー", "✖ Error"),
    "warning": ("⚠ 警告", "⚠ Warning"),
    "info": ("ℹ 情報", "ℹ Info"),
}

INTRO = (
    "WCAG 2.2 AA (JIS X 8341-3 と同等) と Tableau のアクセシビリティの推奨に沿って、"
    "色・文字・ダッシュボードの構成を機械的にチェックした結果です。"
    "説明文や代替テキストの内容は判定していません。",
    "Automated check of colours, text and dashboard structure against WCAG 2.2 AA and "
    "Tableau's accessibility recommendations. The content of descriptions and alt text is not judged.",
)

COLOR_NOTE = (
    "色を割り当てていないフィールド (既定のパレットのまま) は、ワークブックに色が保存されないため、"
    "色の欄が空になります。1 型・2 型・3 型は、色覚の型ごとの見え方 (Machado ほか 2009 による近似) です。",
    "Fields that still use the default palette have no colours saved in the workbook, so their colour "
    "cells are empty. Protan / deutan / tritan show an approximation of how each type of colour vision "
    "sees the colours (Machado et al. 2009).",
)


def swatch(color_hex: str) -> str:
    """見本とコード。HTML では色の付いた四角とコードになる。"""
    return f"{SWATCH} {color_hex}"


def swatch_only(color_hex: str) -> str:
    """見本だけ。HTML では色の付いた四角になる (Markdown ではコードも読める)。"""
    return f"{SWATCH}{color_hex}"


def render_accessibility(
    workbook: Workbook, number: int, caption_map: dict[str, str], t: Translator = JA
) -> list[str]:
    lines = [f"## {number}. " + t("アクセシビリティ", "Accessibility"), "", t(*INTRO), ""]

    lines.extend([f"### {number}.1 " + t("色のエンコード", "Colour encodings"), ""])
    if workbook.color_encodings:
        lines.extend([t(*COLOR_NOTE), ""])
        lines.extend(_color_table(workbook.color_encodings, caption_map, t))
    else:
        lines.extend([t("色に置いたフィールドはありません。", "No field is on Color."), ""])

    lines.extend([f"### {number}.2 " + t("検査結果", "Check results"), ""])
    findings = sorted(
        accessibility_findings(workbook, t, AccessibilityConfig()),
        key=lambda f: (SEVERITY_ORDER.get(f.severity, 9), f.rule, f.target),
    )
    if not findings:
        lines.extend([t("問題は検出されませんでした。", "No issues were detected."), ""])
        return lines
    lines.extend(
        _table(
            (t("重要度", "Severity"), t("項目", "Check"), t("対象", "Target"), t("内容", "Detail")),
            [
                (
                    t(*SEVERITY_LABELS.get(f.severity, (f.severity, f.severity))),
                    f.category,
                    f.target,
                    f.message,
                )
                for f in findings
            ],
        )
    )
    return lines


def _color_table(
    encodings: tuple[ColorEncoding, ...], caption_map: dict[str, str], t: Translator
) -> list[str]:
    rows = []
    for encoding in encodings:
        colors = [color for _, color in encoding.colors if parse_hex(color) is not None]
        colors = list(dict.fromkeys(colors))
        if encoding.kind == COLOR_CATEGORICAL:
            normal = " / ".join(
                f"{_value(value, caption_map, t)} {swatch(color)}"
                for value, color in encoding.colors
                if parse_hex(color) is not None
            )
        else:
            # 連続の色は、パレットの名前か、自分で決めた色の並び
            detail = " ".join(swatch(color) for color in colors) or encoding.palette
            normal = t("連続", "Continuous") + (f": {detail}" if detail else "")
        # 見え方の列は見本だけ (コードは HTML のツールチップと読み上げのラベルに入る)
        simulated = [
            "".join(swatch_only(to_hex(simulate_cvd(parse_hex(color), kind))) for color in colors)  # type: ignore[arg-type]
            for kind in CVD_KINDS
        ]
        alone = (
            t("はい", "Yes")
            if encoding.kind == COLOR_CATEGORICAL
            and not (encoding.has_shape or encoding.has_label or encoding.on_axis)
            else ""
        )
        rows.append(
            (
                encoding.worksheet,
                humanize_field_ref(encoding.field, caption_map, t),
                normal,
                *simulated,
                alone,
            )
        )
    return _table(
        (
            t("ワークシート", "Worksheet"),
            t("フィールド", "Field"),
            t("色", "Colours"),
            *(t(*CVD_LABELS[kind]) for kind in CVD_KINDS),
            t("色だけ", "Colour only"),
        ),
        rows,
    )


def _value(value: str, caption_map: dict[str, str], t: Translator) -> str:
    if value.startswith("[") and value.endswith("]"):
        return humanize_field_ref(value, caption_map, t)
    return value
