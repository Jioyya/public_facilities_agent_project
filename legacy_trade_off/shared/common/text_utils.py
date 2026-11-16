"""v5.9-v11: 文本编码审计工具。

检测常见的UTF-8→Latin-1→UTF-8乱码（mojibake），
在数据入口（案例配置、数据库查询、LLM响应）处审计。
"""
from typing import Optional

# 常见乱码标记字符（UTF-8中文字符被错误按Latin-1解码后产生的特征字符）
MOJIBAKE_MARKERS = (
    "涓", "鍏", "绔", "璺", "琛", "鎵",
    "瑙", "鍒", "鐩", "褰", "鍙", "鍙",
    "鏃", "鏈", "闂", "闅", "闆", "闇",
    "闃", "闄", "闃", "闅", "闆", "闇",
)


def looks_like_mojibake(value: Optional[str]) -> bool:
    """检测字符串是否包含乱码特征。

    命中>=2个标记字符即判定为疑似乱码。
    """
    if not isinstance(value, str) or not value:
        return False
    hits = sum(value.count(x) for x in MOJIBAKE_MARKERS)
    return hits >= 2


def audit_text_encoding(values: dict) -> dict:
    """审计一组文本字段的编码状态。

    返回:
        {
            "passed": bool,
            "corrupted_fields": [str],
            "field_details": {field: {"value": str, "mojibake": bool}}
        }
    """
    corrupted = []
    details = {}
    for field, value in values.items():
        is_mojibake = looks_like_mojibake(value) if isinstance(value, str) else False
        details[field] = {
            "value": value if isinstance(value, str) else str(value),
            "mojibake": is_mojibake,
        }
        if is_mojibake:
            corrupted.append(field)
    return {
        "passed": len(corrupted) == 0,
        "corrupted_fields": corrupted,
        "field_details": details,
    }
