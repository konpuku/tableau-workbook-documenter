"""色の計算 (アクセシビリティの検査用)。標準ライブラリのみ。

- コントラスト比: WCAG 2.x の相対輝度による (文字は 4.5:1、大きな文字は 3:1 が AA)
- 色覚の見え方: Machado, Oliveira, Fernandes (2009) の行列 (重度 1.0) で、
  1 型 (protan)・2 型 (deutan)・3 型 (tritan) の見え方に変換する
- 色差: CIEDE2000 (ΔE00)。2 つの色の見分けやすさの目安に使う
"""

from __future__ import annotations

import math
import re

Rgb = tuple[float, float, float]
Lab = tuple[float, float, float]

CVD_PROTAN = "protan"
CVD_DEUTAN = "deutan"
CVD_TRITAN = "tritan"
CVD_KINDS = (CVD_PROTAN, CVD_DEUTAN, CVD_TRITAN)

# 色覚の型 → (日本語, 英語)
CVD_LABELS = {
    CVD_PROTAN: ("1 型 (P 型)", "protan"),
    CVD_DEUTAN: ("2 型 (D 型)", "deutan"),
    CVD_TRITAN: ("3 型 (T 型)", "tritan"),
}

# 線形 RGB に掛ける行列 (Machado ほか 2009、重度 1.0)
_CVD_MATRICES = {
    CVD_PROTAN: (
        (0.152286, 1.052583, -0.204868),
        (0.114503, 0.786281, 0.099216),
        (-0.003882, -0.048116, 1.051998),
    ),
    CVD_DEUTAN: (
        (0.367322, 0.860646, -0.227968),
        (0.280085, 0.672501, 0.047413),
        (-0.011820, 0.042940, 0.968881),
    ),
    CVD_TRITAN: (
        (1.255528, -0.076749, -0.178779),
        (-0.078411, 0.930809, 0.147602),
        (0.004733, 0.691367, 0.303900),
    ),
}

_HEX = re.compile(r"^#?([0-9a-fA-F]{6})([0-9a-fA-F]{2})?$")


def parse_hex(value: str) -> Rgb | None:
    """'#rrggbb' (または '#rrggbbaa') → 0〜1 の sRGB。不透明でない色・色でない文字列は None。

    Tableau は透明を '#00000000' のように 8 桁で書く。半透明の色は背景が決まらないため扱わない。
    """
    match = _HEX.match((value or "").strip())
    if match is None:
        return None
    alpha = match.group(2)
    if alpha is not None and alpha.lower() != "ff":
        return None
    digits = match.group(1)
    return tuple(int(digits[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]


def to_hex(rgb: Rgb) -> str:
    return "#" + "".join(f"{round(max(0.0, min(1.0, c)) * 255):02x}" for c in rgb)


def _to_linear(channel: float) -> float:
    return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4


def _from_linear(channel: float) -> float:
    channel = max(0.0, min(1.0, channel))
    return channel * 12.92 if channel <= 0.0031308 else 1.055 * channel ** (1 / 2.4) - 0.055


def relative_luminance(rgb: Rgb) -> float:
    r, g, b = (_to_linear(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a: Rgb, b: Rgb) -> float:
    """WCAG のコントラスト比 (1〜21)。"""
    high, low = sorted((relative_luminance(a), relative_luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def simulate_cvd(rgb: Rgb, kind: str) -> Rgb:
    """色覚の型 kind での見え方 (sRGB) を返す。"""
    matrix = _CVD_MATRICES[kind]
    linear = [_to_linear(c) for c in rgb]
    return tuple(  # type: ignore[return-value]
        _from_linear(sum(row[i] * linear[i] for i in range(3))) for row in matrix
    )


def to_lab(rgb: Rgb) -> Lab:
    """sRGB → CIELAB (D65)。"""
    r, g, b = (_to_linear(c) for c in rgb)
    x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047
    y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
    z = (0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / 1.08883

    def f(t: float) -> float:
        return t ** (1 / 3) if t > (6 / 29) ** 3 else t / (3 * (6 / 29) ** 2) + 4 / 29

    fx, fy, fz = f(x), f(y), f(z)
    return (116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz))


def delta_e2000(lab1: Lab, lab2: Lab) -> float:
    """CIEDE2000 の色差 (Sharma, Wu, Dalal 2005 の式)。"""
    l1, a1, b1 = lab1
    l2, a2, b2 = lab2
    c1 = math.hypot(a1, b1)
    c2 = math.hypot(a2, b2)
    c_mean = (c1 + c2) / 2
    g = 0.5 * (1 - math.sqrt(c_mean ** 7 / (c_mean ** 7 + 25 ** 7)))
    a1p, a2p = (1 + g) * a1, (1 + g) * a2
    c1p, c2p = math.hypot(a1p, b1), math.hypot(a2p, b2)
    h1p = math.degrees(math.atan2(b1, a1p)) % 360 if c1p else 0.0
    h2p = math.degrees(math.atan2(b2, a2p)) % 360 if c2p else 0.0

    dl = l2 - l1
    dc = c2p - c1p
    if c1p * c2p == 0:
        dh = 0.0
    elif abs(h2p - h1p) <= 180:
        dh = h2p - h1p
    elif h2p - h1p > 180:
        dh = h2p - h1p - 360
    else:
        dh = h2p - h1p + 360
    dH = 2 * math.sqrt(c1p * c2p) * math.sin(math.radians(dh / 2))

    l_mean = (l1 + l2) / 2
    cp_mean = (c1p + c2p) / 2
    if c1p * c2p == 0:
        hp_mean = h1p + h2p
    elif abs(h1p - h2p) <= 180:
        hp_mean = (h1p + h2p) / 2
    elif h1p + h2p < 360:
        hp_mean = (h1p + h2p + 360) / 2
    else:
        hp_mean = (h1p + h2p - 360) / 2
    t = (
        1
        - 0.17 * math.cos(math.radians(hp_mean - 30))
        + 0.24 * math.cos(math.radians(2 * hp_mean))
        + 0.32 * math.cos(math.radians(3 * hp_mean + 6))
        - 0.20 * math.cos(math.radians(4 * hp_mean - 63))
    )
    d_theta = 30 * math.exp(-(((hp_mean - 275) / 25) ** 2))
    rc = 2 * math.sqrt(cp_mean ** 7 / (cp_mean ** 7 + 25 ** 7))
    sl = 1 + (0.015 * (l_mean - 50) ** 2) / math.sqrt(20 + (l_mean - 50) ** 2)
    sc = 1 + 0.045 * cp_mean
    sh = 1 + 0.015 * cp_mean * t
    rt = -math.sin(math.radians(2 * d_theta)) * rc
    return math.sqrt(
        (dl / sl) ** 2 + (dc / sc) ** 2 + (dH / sh) ** 2 + rt * (dc / sc) * (dH / sh)
    )


def color_difference(a: Rgb, b: Rgb, kind: str | None = None) -> float:
    """2 色の ΔE00。kind を渡すと、その色覚の型での見え方どうしで比べる。"""
    if kind is not None:
        a, b = simulate_cvd(a, kind), simulate_cvd(b, kind)
    return delta_e2000(to_lab(a), to_lab(b))
