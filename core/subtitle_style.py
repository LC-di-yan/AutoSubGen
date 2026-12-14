"""字幕样式定义"""

import dataclasses
import re
from dataclasses import dataclass, asdict


# ── 预设字体列表 ──────────────────────────────────────────────────────────────

FONT_PRESETS = [
    # Windows 中文
    {"label": "微软雅黑",    "value": "Microsoft YaHei"},
    {"label": "黑体",       "value": "SimHei"},
    {"label": "宋体",       "value": "SimSun"},
    {"label": "新宋体",     "value": "NSimSun"},
    {"label": "楷体",       "value": "KaiTi"},
    {"label": "仿宋",       "value": "FangSong"},
    {"label": "华文细黑",   "value": "STXihei"},
    # macOS / 跨平台
    {"label": "苹方",       "value": "PingFang SC"},
    {"label": "思源黑体",   "value": "Source Han Sans CN"},
    {"label": "思源宋体",   "value": "Source Han Serif CN"},
    {"label": "Noto Sans CJK",  "value": "Noto Sans CJK SC"},
    # 英文字体
    {"label": "Arial",           "value": "Arial"},
    {"label": "Helvetica",       "value": "Helvetica"},
    {"label": "Verdana",         "value": "Verdana"},
    {"label": "Times New Roman", "value": "Times New Roman"},
    {"label": "Impact",          "value": "Impact"},
    {"label": "Courier New",     "value": "Courier New"},
]


# ── 数据模型 ──────────────────────────────────────────────────────────────────

@dataclass
class SubtitleStyle:
    """字幕样式配置"""
    # 字体
    font_name: str = "Microsoft YaHei"
    # 字号相对视频高度的比例 (0.025 ≈ 18px 在 720p 下)
    font_size_ratio: float = 0.025
    # 颜色 (hex, 如 #FFFFFF)
    primary_color: str = "#FFFFFF"
    outline_color: str = "#000000"
    # 描边宽度
    outline_width: int = 2
    # 字形
    bold: bool = False

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: object) -> "SubtitleStyle":
        if not isinstance(d, dict):
            raise ValueError("样式必须为 JSON 对象")
        valid_keys = {f.name for f in dataclasses.fields(SubtitleStyle)}
        if not d.keys() <= valid_keys:
            raise ValueError("含有未知的样式字段")
        style = SubtitleStyle(**d)
        font = style.font_name
        if (not isinstance(font, str) or not 1 <= len(font) <= 80
                or not font.strip() or not font.isprintable() or "," in font):
            raise ValueError("字体名称无效")
        for color in (style.primary_color, style.outline_color):
            if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
                raise ValueError("颜色应为 #RRGGBB")
        ratio = style.font_size_ratio
        if type(ratio) not in (int, float) or not 0.005 <= ratio <= 0.2:
            raise ValueError("字号比例必须在 0.005 至 0.2 之间")
        if type(style.outline_width) is not int or not 0 <= style.outline_width <= 10:
            raise ValueError("描边宽度必须为 0 至 10 的整数")
        if type(style.bold) is not bool:
            raise ValueError("加粗选项必须为布尔值")
        return style


# ── 颜色工具 ──────────────────────────────────────────────────────────────────

def hex_to_ass(hex_color: str) -> str:
    """#RRGGBB → &H00BBGGRR  (ASS 颜色格式)"""
    hex_color = hex_color.lstrip("#")
    if len(hex_color) != 6:
        return "&H00FFFFFF"
    r, g, b = hex_color[0:2], hex_color[2:4], hex_color[4:6]
    return f"&H00{b}{g}{r}"
