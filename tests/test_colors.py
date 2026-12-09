"""色の計算 (twbdoc/colors.py) のテスト: コントラスト比・色覚の型の見え方・色差 (ΔE00)。"""

from __future__ import annotations

import pytest

from twbdoc.colors import (
    CVD_DEUTAN,
    CVD_KINDS,
    color_difference,
    contrast_ratio,
    delta_e2000,
    parse_hex,
    simulate_cvd,
    to_hex,
    to_lab,
)

WHITE = (1.0, 1.0, 1.0)


class TestParseHex:
    def test_6桁と大文字小文字(self) -> None:
        assert parse_hex("#FF8000") == (1.0, 128 / 255, 0.0)
        assert parse_hex("ff8000") == (1.0, 128 / 255, 0.0)

    def test_8桁は不透明のときだけ(self) -> None:
        assert parse_hex("#336699ff") is not None
        assert parse_hex("#00000000") is None  # Tableau の「透明」
        assert parse_hex("#33669980") is None

    @pytest.mark.parametrize("value", ["", "#000", "red", "Sales", "#12345g"])
    def test_色でない値は_None(self, value: str) -> None:
        assert parse_hex(value) is None

    def test_to_hex_は往復する(self) -> None:
        assert to_hex(parse_hex("#4e79a7")) == "#4e79a7"  # type: ignore[arg-type]


class TestContrast:
    def test_黒と白は21対1(self) -> None:
        assert contrast_ratio((0.0, 0.0, 0.0), WHITE) == pytest.approx(21.0)

    def test_767676_と白は4_54対1(self) -> None:
        assert contrast_ratio(parse_hex("#767676"), WHITE) == pytest.approx(4.54, abs=0.01)  # type: ignore[arg-type]

    def test_順番によらない(self) -> None:
        gray = parse_hex("#888888")
        assert contrast_ratio(gray, WHITE) == contrast_ratio(WHITE, gray)  # type: ignore[arg-type]


class TestDeltaE2000:
    # Sharma, Wu, Dalal (2005) の参照データ
    @pytest.mark.parametrize("lab1, lab2, expected", [
        ((50.0, 2.6772, -79.7751), (50.0, 0.0, -82.7485), 2.0425),
        ((50.0, 3.1571, -77.2803), (50.0, 0.0, -82.7485), 2.8615),
        ((50.0, 2.5, 0.0), (50.0, 0.0, -2.5), 4.3065),
        ((50.0, 2.5, 0.0), (73.0, 25.0, -18.0), 27.1492),
    ])
    def test_参照データと一致する(self, lab1, lab2, expected) -> None:
        assert delta_e2000(lab1, lab2) == pytest.approx(expected, abs=1e-4)

    def test_白の_Lab(self) -> None:
        assert to_lab(WHITE) == pytest.approx((100.0, 0.0, 0.0), abs=1e-3)


class TestColorVision:
    def test_2型では赤が黄土色に見える(self) -> None:
        assert to_hex(simulate_cvd((1.0, 0.0, 0.0), CVD_DEUTAN)) == "#a39000"

    def test_灰色は変わらない(self) -> None:
        gray = parse_hex("#808080")
        for kind in CVD_KINDS:
            assert to_hex(simulate_cvd(gray, kind)) == "#808080"  # type: ignore[arg-type]

    def test_Tableau_10_の赤と緑は2型で見分けにくい(self) -> None:
        red, green = parse_hex("#e15759"), parse_hex("#59a14f")
        assert color_difference(red, green) > 50  # type: ignore[arg-type]
        assert color_difference(red, green, CVD_DEUTAN) < 1  # type: ignore[arg-type]

    def test_青とオレンジはどの型でも見分けられる(self) -> None:
        blue, orange = parse_hex("#4e79a7"), parse_hex("#f28e2b")
        for kind in CVD_KINDS:
            assert color_difference(blue, orange, kind) > 40  # type: ignore[arg-type]
