"""教育设施三级分类判定：名称/类别线索 → (type_level3, type_level2, 方法, 置信度)。

判定链（按优先级）：
  1. explicit   —— 源数据自带明确类别字段（用户提供 csv/xlsx 时）
  2. name_infer —— 名称正则推断（本模块规则表）
  3. osm_cross  —— 与 OSM education POI 名称前缀+距离交叉验证（导入时执行）
  4. unknown    —— 无法判定 → 人工清单（不参与诊断，仅入表留痕）

L3 → L2 上卷见 config.EDU_L3_TO_L2；"学校"类通用词不单独定级（避免"涢东学校"误判）。
"""
from __future__ import annotations

import re

from .. import config

# (l3, 正则, 置信度) —— 顺序即优先级，先专后泛
_NAME_RULES: list[tuple[str, str, float]] = [
    # 幼儿园/托幼（含"华农幼儿园""理工大第三幼儿园"等高校附属园——含大学关键词但后缀幼儿园）
    ("幼儿园", r"(幼儿园|幼托|托儿所)", 0.9),
    # 九年一贯制/实验学校（"XX实验学校"多数含小学+初中部）
    ("九年一贯制", r"(九年一贯|实验学校|实验中学附属)", 0.65),
    # 高中（高级中学、高中部；"完全中学"含初高中，按 L2=中学 双部口径）
    ("高中", r"(高级中学|高中部|完全中学|高中$|^[^小初]*高中)", 0.8),
    ("高中", r"(外国语学校$)", 0.5),   # 外国语学校常含初高中，弱置信
    # 初中（初级中学、XX初中、第N中学在武汉口径多为初中——仅作弱置信）
    ("初中", r"(初级中学|初中)", 0.9),
    ("初中", r"(第[一二三四五六七八九十\d]+中学$)", 0.6),
    # 泛中学
    ("中学", r"中学", 0.7),
    # 小学
    ("小学", r"(小学|中心小学)", 0.9),
    # 非基础教育：高校/职业/培训/进修 → edu_other
    ("edu_other", r"(大学|学院|职业技术学院|职业学院|技工|培训|进修|研修|函授|电大|开放大学|"
                  r"党校|军校|警校|警官|音乐学院|美术学院|体育学院|附属医院|教学点|继续教育)", 0.85),
    ("edu_other", r"(电脑学校|技术学校|职业学校|中专|中等专业|中等职业技术|师范学校)", 0.85),
]

_RE_CACHE: list[tuple[str, re.Pattern, float]] = [
    (l3, re.compile(pat), conf) for l3, pat, conf in _NAME_RULES
]


def classify_name(name: str) -> tuple[str, str, str, float]:
    """名称 → (l3, l2, method, confidence)。无法判定时返回 (unknown, unknown, unknown, 0.3)。"""
    n = (name or "").strip()
    if not n:
        return "unknown", "unknown", "unknown", 0.0
    for l3, pattern, conf in _RE_CACHE:
        if pattern.search(n):
            l2 = config.EDU_L3_TO_L2.get(l3, l3)
            return l3, l2, "name_infer", conf
    # 纯"XX学校"无学段词 → 人工清单
    if n.endswith("学校") or "学校" in n:
        return "unknown", "unknown", "unknown", 0.3
    return "unknown", "unknown", "unknown", 0.3


def classify_explicit(category: str, name: str = "") -> tuple[str, str, str, float]:
    """源数据显式类别 → (l3, l2, method, confidence)。category 取值宽松匹配。"""
    c = (category or "").strip()
    direct = {
        "幼儿园": "幼儿园", "托儿所": "幼儿园", "kindergarten": "幼儿园",
        "小学": "小学", "primary": "小学", "primary_school": "小学",
        "初中": "初中", "初级中学": "初中", "middle": "初中", "middle_school": "初中",
        "高中": "高中", "高级中学": "高中", "senior": "高中", "high_school": "高中",
        "中学": "中学", "完全中学": "完全中学", "九年一贯制": "九年一贯制",
        "九年一贯": "九年一贯制", "中等职业": "edu_other", "高校": "edu_other",
        "大学": "edu_other", "学院": "edu_other", "特殊教育": "edu_other",
        # 高德/百度 POI 三级类别（cat3）
        "高等院校": "edu_other", "成人教育": "edu_other", "培训机构": "edu_other",
        "职业技术学校": "edu_other", "技工学校": "edu_other", "中等专业学校": "edu_other",
    }
    key = c.lower()
    if c in direct or key in direct:
        l3 = direct.get(c) or direct.get(key)
        l2 = config.EDU_L3_TO_L2.get(l3, l3)
        return l3, l2, "explicit", 0.95
    # 显式字段不可识别 → 退回名称推断
    l3, l2, method, conf = classify_name(name)
    return (l3, l2, method, conf) if method == "name_infer" else ("unknown", "unknown", "unknown", 0.3)
