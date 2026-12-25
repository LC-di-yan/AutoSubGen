"""字幕样式纯函数契约：颜色通道换算与入参校验，不访问模型或外部服务。"""

import pytest

from core.subtitle_style import SubtitleStyle, hex_to_ass


@pytest.mark.parametrize(
    ("hex_color", "ass_color"),
    [
        ("#FFFFFF", "&H00FFFFFF"),  # 白
        ("#000000", "&H00000000"),  # 黑
        ("#FF0000", "&H000000FF"),  # 红：RR 换到末位
        ("#00FF00", "&H0000FF00"),  # 绿
        ("#0000FF", "&H00FF0000"),  # 蓝：BB 换到首位
        ("#ff0000", "&H000000ff"),  # 小写保留原样，仍按 BGR 换算
    ],
)
def test_hex_to_ass_swaps_rgb_to_bgr(hex_color: str, ass_color: str) -> None:
    assert hex_to_ass(hex_color) == ass_color


@pytest.mark.parametrize("bad_color", ["#FFF", "red", "1234567", ""])
def test_hex_to_ass_falls_back_to_white_on_malformed(bad_color: str) -> None:
    assert hex_to_ass(bad_color) == "&H00FFFFFF"


def test_from_dict_accepts_defaults_and_valid_custom_style() -> None:
    assert SubtitleStyle.from_dict({}) == SubtitleStyle()
    custom = SubtitleStyle.from_dict({
        "font_name": "Arial",
        "bold": True,
        "font_size_ratio": 0.03,
        "primary_color": "#112233",
        "outline_color": "#AABBCC",
        "outline_width": 3,
    })
    assert custom.font_name == "Arial"
    assert custom.bold is True
    assert custom.font_size_ratio == 0.03
    assert custom.outline_width == 3


@pytest.mark.parametrize("payload", [
    ["not", "an", "object"],
    {"unknown": "field"},
    {"font_name": " "},
    {"font_name": ""},
    {"font_name": "family,name"},
    {"primary_color": "#FFF"},
    {"outline_color": "white"},
    {"font_size_ratio": 0},
    {"font_size_ratio": 0.5},
    {"font_size_ratio": "0.02"},
    {"outline_width": True},
    {"outline_width": 11},
    {"outline_width": 2.0},
    {"bold": 1},
])
def test_from_dict_rejects_invalid_style(payload: object) -> None:
    with pytest.raises(ValueError):
        SubtitleStyle.from_dict(payload)
