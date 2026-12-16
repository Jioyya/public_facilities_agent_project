"""F 组学段判定写库（2026-11-20）：用户 24 条详判 + 建议值批量采纳 + 7 条待核实留注。

- 序号 1-102 与 data/preprocess/logs/edu_split_F_review.md 一致（同序查询 ORDER BY county_name,name）；
  逐条 expected_name 硬校验，任何漂移即中止；
- 用户判定 → classify_method='user_verdict'（conf 0.6-0.95 按证据强度）；
  建议值采纳 → 'review_final'（●0.9 / ◐0.7 / ○方向 0.5）；
- 待核实 7 条（#26/35/48/51/69/71/74）不改学段，仅 raw_data.split_audit 记用户核查指引；
- --apply 才写库。审计：data/preprocess/logs/edu_split_verdicts_applied.md。
"""
from __future__ import annotations

# 2026-12-15: input preparation logs stay with data, before importing project config.
import os as _preprocess_os
from pathlib import Path as _PreprocessPath
_preprocess_root = _PreprocessPath(__file__).resolve().parents[2]
_preprocess_os.environ.setdefault("SYNPLAN_OUTPUT_DIR", str(_preprocess_root / "data/preprocess/logs"))

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

EXPECTED = [
    "蔡甸区高庙中学", "蔡甸区五公中学", "汉阳一中", "黄陵中学",
    "武汉经济技术开发区第一中学", "武汉经济技术开发区汉阳三中", "武汉精英学校",
    "武汉市蔡甸区汉阳二中", "消泗中学", "新农中学", "侏儒四中",
    "为明学校(武汉校区)", "武汉市常青第一学校金银湖校区",
    "博实乐教育集团连锁学校",
    "芳草中学", "汉阳铁中", "武汉第三寄宿中学联合学区七里中学",
    "武汉市第三中学四新分校", "武汉市建港中学",
    "华师大一附中", "华师一附中光谷分校", "华师一附中汤逊湖北区",
    "华中师大一附中", "华中师大一附中东原启城分校",
    "华中师大一附中光谷汤逊湖学校(北校区)", "杨家湾华师一附中校内", "长虹中学",
    "东风中学", "韩集中学", "横店中学-横店一中", "湖北黄陂第一中学",
    "湖北黄陂一中盘龙校区", "湖北省武汉市黄陂三中", "黄陂第四中学",
    "黄陂第四中学-黄陂职校实训基地", "黄陂前川一中", "黄陂五岭中学", "李集中学",
    "盘龙三中", "石门中学", "双凤中学(鲁台校区)", "同兴中学",
    "武汉黄陂二中", "武汉黄陂六中", "迎群中学", "长轩岭中学", "长堰中学",
    "江汉大学设计学院附属中学", "警予中学", "武汉七一华源中学",
    "武汉三中实验中学校区", "武汉十六中翔宇分校", "武汉市台北路学校",
    "武汉市致远学校",
    "武汉市砺志中学", "武汉一初学区五十一中分校",
    "广汽本田友芝友贺站希望中学", "宁港中学", "武汉江夏藏龙学校",
    "武汉市砺志中学", "武汉市武珞路中学光谷分校", "纸坊新一中",
    "武汉二十六中", "武汉市陈家墩学校", "武汉市第十一中学(南区)",
    "武汉四初博学校区",
    "钢城二中", "钢都中学", "公路武钢十中", "教委武钢四中",
    "武钢第一子di中学", "武钢三中", "武汉市钢城第十五中学",
    "国才中学部", "湖北省立第一中学", "湖北省武昌实验中学",
    "武昌实验小学-复地东湖国际中学", "武汉市东湖中学", "武珞路中学东湖国际校区",
    "钢扶楼寨中学", "火车站中学", "金台中学", "孔埠中学", "龙王咀中心学校",
    "潘塘第一中学", "双柳第一中学", "挖沟中学", "汪集五中",
    "武汉市新洲区第一中学", "新集镇中心中学", "新洲二中", "新洲区第四中学",
    "新洲区三店二中", "新洲区辛冲二中", "新洲区邾城五中", "新洲三中",
    "新洲一中(航天校区)", "新洲一中(阳逻校区)", "阳逻二中", "阳逻三中",
    "阳逻一中", "邾城二中",
]

# (l3, conf, method, note)；None l3 = 待核实不改学段
V = {
    1: ("初中", 0.9, "review_final", ""),
    2: ("初中", 0.7, "review_final", ""),
    3: ("高中", 0.9, "review_final", ""),
    4: ("初中", 0.95, "user_verdict", "经开区公办初中，中考成绩居经开区前列，无高中部证据"),
    5: ("高中", 0.9, "review_final", ""),
    6: ("高中", 0.9, "review_final", ""),
    7: ("高中", 0.9, "user_verdict", "民办；义务教育学段2015年停招，现招生均为高中"),
    8: ("高中", 0.7, "review_final", ""),
    9: ("初中", 0.9, "review_final", ""),
    10: ("初中", 0.7, "review_final", ""),
    11: ("初中", 0.7, "review_final", ""),
    12: ("完全中学", 0.7, "review_final", "民办K12"),
    13: ("九年一贯制", 0.7, "review_final", ""),
    14: ("完全中学", 0.7, "review_final", "民办K12"),
    15: ("初中", 0.7, "review_final", ""),
    16: ("初中", 0.7, "review_final", ""),
    17: ("初中", 0.7, "review_final", ""),
    18: ("高中", 0.7, "review_final", "三中系分校；独立计数（用户口径）"),
    19: ("高中", 0.7, "review_final", ""),
    20: ("高中", 0.9, "review_final", "华师一本部；与#23疑似重复POI待核"),
    21: ("完全中学", 0.7, "review_final", "民办华一光谷"),
    22: ("九年一贯制", 0.7, "review_final", "与#25疑似重复POI待核"),
    23: ("高中", 0.9, "review_final", "与#20疑似重复POI待核"),
    24: ("初中", 0.95, "user_verdict", "=武汉市洪山实验中学，官方定位单设初中（三环内校园面积最大单设初中）"),
    25: ("九年一贯制", 0.7, "review_final", "与#22疑似重复POI待核"),
    26: (None, 0.0, "pending", "校内点疑似应并入主校区，待核"),
    27: ("高中", 0.95, "user_verdict", "地址白沙四路39号=现纯高中部（原南湖初中部2023年分离为育英中学）"),
    28: ("初中", 0.7, "review_final", ""),
    29: ("初中", 0.7, "review_final", ""),
    30: ("初中", 0.95, "user_verdict", "黄陂2024义务教育片区列为初中；历史上办过高中但早已撤销"),
    31: ("高中", 0.9, "review_final", ""),
    32: ("高中", 0.7, "review_final", "一中分校区；独立计数"),
    33: ("高中", 0.7, "review_final", ""),
    34: ("高中", 0.9, "user_verdict", "现状普通高中（公办寄宿制），高中在校生明确、初中为0；历史曾完全中学"),
    35: (None, 0.0, "pending", "职校实训点（B类残留），建议删除待确认"),
    36: ("初中", 0.6, "user_verdict", "2002年转型单办初中（学术期刊）；另一官方页称完全中学，信息冲突，建议向黄陂区教育局确认"),
    37: ("初中", 0.95, "user_verdict", "祁家湾公办初中，工商登记初中学历教育，高中在校生0"),
    38: ("初中", 0.7, "review_final", ""),
    39: ("初中", 0.7, "review_final", ""),
    40: ("初中", 0.7, "review_final", ""),
    41: ("初中", 0.95, "user_verdict", "2017年与原鲁台中学合并为双凤中学寄宿部，公办初中"),
    42: ("初中", 0.7, "review_final", ""),
    43: ("高中", 0.95, "user_verdict", "黄陂区市级示范高中，农村高中定位"),
    44: ("高中", 0.95, "user_verdict", "1999年由黄陂师范改制高级中学，市级体艺特色高中"),
    45: ("初中", 0.7, "review_final", ""),
    46: ("初中", 0.95, "user_verdict", "工商登记'实施初中义务教育'，初一至初三26班；注：黄陂三中长轩岭校区（高中）是另一所学校"),
    47: ("初中", 0.7, "review_final", ""),
    48: (None, 0.0, "pending", "与育才美术高中场地/举办者关联不明，民办年检未列；向江岸区教育局核实"),
    49: ("初中", 0.9, "review_final", "=名录「武汉市第二十一（警予）中学」（别名键2字限制未自动匹配）"),
    50: ("初中", 0.9, "review_final", "民办七一系初中部"),
    51: (None, 0.0, "pending", "仅地图地址（京汉大道），教育局学校列表无法匹配法人/校区；可能培训点或停办，核实后决定保留"),
    52: ("初中", 0.7, "user_verdict", "2017年市教育局终止高中办学，后续信息为民办初中；需确认是否仍实际办学"),
    53: ("九年一贯制", 0.7, "review_final", ""),
    54: ("九年一贯制", 0.7, "review_final", "民办"),
    55: ("初中", 0.7, "review_final", "民办"),
    56: ("初中", 0.95, "user_verdict", "原五十一中已暂停招生，该分校属一初学区初中体系"),
    57: ("初中", 0.7, "review_final", ""),
    58: ("初中", 0.7, "review_final", ""),
    59: ("九年一贯制", 0.7, "review_final", ""),
    60: ("初中", 0.5, "review_final", "⚠与#55同名异址（唐家墩/佛祖岭），重复POI或同名分校需核对"),
    61: ("初中", 0.7, "review_final", ""),
    62: ("高中", 0.7, "review_final", "江夏一中系新校区可能"),
    63: ("高中", 0.7, "review_final", ""),
    64: ("九年一贯制", 0.7, "review_final", ""),
    65: ("高中", 0.7, "review_final", "十一中校区；独立计数"),
    66: ("初中", 0.7, "review_final", "'四初'=第四初级中学博学校区"),
    67: ("初中", 0.95, "user_verdict", "青山公办初中（原武钢二子弟），工人村片区唯一初中，中考数据印证"),
    68: ("高中", 0.95, "user_verdict", "青山区市级示范高中（原武钢二中、五中高中部合并），职能'实施高中学历教育'"),
    69: (None, 0.0, "pending", "完全中学/初中资料矛盾（或=钢城十中更名）；按白玉山青化路30号向青山区教育局确认"),
    70: ("高中", 0.7, "review_final", "钢城四中"),
    71: (None, 0.0, "pending", "武钢一子弟与一冶一中需区分（一冶一中2011年前后停办）；核实POI是否仍对应实体学校；名称错别字'子弟'"),
    72: ("高中", 0.9, "review_final", "省示范"),
    73: ("初中", 0.7, "review_final", ""),
    74: (None, 0.0, "pending", "'国才'主指培训品牌非学历中学，疑培训点或已不存在；核实后决定保留或删除"),
    75: ("高中", 0.95, "user_verdict", "=今武汉市第十四中学（昙华林），省级示范高中"),
    76: ("高中", 0.9, "review_final", "省示范首批"),
    77: ("初中", 0.7, "review_final", ""),
    78: ("高中", 0.7, "review_final", ""),
    79: ("初中", 0.7, "review_final", "武珞路系校区；独立计数"),
    80: ("初中", 0.9, "user_verdict", "有八/九年级考试数据，无高中办学信息；POI名称疑'楼寨中学'误写建议更正"),
    81: ("初中", 0.7, "review_final", ""),
    82: ("初中", 0.7, "review_final", ""),
    83: ("初中", 0.7, "review_final", ""),
    84: ("九年一贯制", 0.7, "review_final", "'中心学校'惯例"),
    85: ("初中", 0.5, "review_final", "乡镇'一中'方向判定，建议复核"),
    86: ("初中", 0.5, "review_final", "乡镇'一中'方向判定，建议复核"),
    87: ("初中", 0.7, "review_final", ""),
    88: ("初中", 0.7, "review_final", ""),
    89: ("高中", 0.9, "review_final", "省示范新洲一中"),
    90: ("初中", 0.7, "review_final", ""),
    91: ("高中", 0.7, "review_final", ""),
    92: ("高中", 0.7, "review_final", ""),
    93: ("初中", 0.7, "review_final", ""),
    94: ("初中", 0.7, "review_final", ""),
    95: ("初中", 0.7, "review_final", ""),
    96: ("高中", 0.7, "review_final", "位于阳逻；与阳逻三中（初中）区分（用户提醒）"),
    97: ("高中", 0.7, "review_final", "一中分校；独立计数"),
    98: ("高中", 0.7, "review_final", "一中分校；独立计数"),
    99: ("初中", 0.7, "review_final", ""),
    100: ("初中", 0.95, "user_verdict", "=阳逻街第三初级中学，高中在校生0；与新洲三中（高中，亦在阳逻）区分"),
    101: ("初中", 0.95, "user_verdict", "=阳逻街第一初级中学，工商登记仅初中学历教育，纯初中非完全中学"),
    102: ("初中", 0.95, "user_verdict", "=邾城街第二初级中学，邾城街三所公办初中之一"),
}


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    from synplan.db.postgis_client import PostGISClient

    client = PostGISClient()
    try:
        pool = client.query(
            "SELECT facility_id, name, type_level3 FROM data.data_facilities_edu "
            "WHERE is_active AND type_level2='中学' AND type_level3='中学' "
            "ORDER BY county_name, name")
        if len(pool) != len(EXPECTED):
            print("ABORT: pool=%d expected=%d" % (len(pool), len(EXPECTED)))
            return 1
        for i, p in enumerate(pool, 1):
            if p["name"] != EXPECTED[i - 1]:
                print("ABORT: 序号 %d 名称漂移：%r != %r" % (i, p["name"], EXPECTED[i - 1]))
                return 1
        lines = ["# F 组学段判定写库审计（2026-11-20）", ""]
        cnt_l3, cnt_m = Counter(), Counter()
        n_write = n_pending = 0
        for i, p in enumerate(pool, 1):
            l3, conf, method, note = V[i]
            if l3 is None:
                n_pending += 1
                lines.append("- [待核实] #%d %s：%s" % (i, p["name"], note))
                if args.apply:
                    client.execute(
                        "UPDATE data.data_facilities_edu SET "
                        "raw_data = raw_data || %s::jsonb WHERE facility_id=%s",
                        [json.dumps({"split_audit": "待核实：%s" % note},
                                    ensure_ascii=False), p["facility_id"]])
                continue
            cnt_l3[l3] += 1
            cnt_m[method] += 1
            n_write += 1
            lines.append("- #%d %s → %s (%s %.2f)%s" % (
                i, p["name"], l3, method, conf, ("｜%s" % note) if note else ""))
            if args.apply:
                client.execute(
                    "UPDATE data.data_facilities_edu SET type_level3=%s, "
                    "classify_method=%s, classify_confidence=%s, "
                    "raw_data = raw_data || %s::jsonb WHERE facility_id=%s",
                    [l3, method, conf,
                     json.dumps({"split_audit": note or "学段判定2026-11-20"},
                                ensure_ascii=False), p["facility_id"]])
        lines.insert(1, "**写库 %d 条 ｜ 待核实 %d 条 ｜ 依据分布：%s**" % (
            n_write, n_pending, ", ".join("%s×%d" % kv for kv in cnt_m.most_common())))
        lines.insert(2, "**学段分布：%s**" % ", ".join(
            "%s×%d" % kv for kv in cnt_l3.most_common()))
        if args.apply:
            dist = client.query(
                "SELECT type_level3, count(*) n FROM data.data_facilities_edu "
                "WHERE is_active AND type_level2='中学' GROUP BY 1 ORDER BY n DESC")
            lines += ["", "写库后中学池分布：" + ", ".join(
                "%s×%s" % (r["type_level3"], r["n"]) for r in dist)]
            print("applied: %d rows (+%d pending notes)" % (n_write, n_pending))
            print("中学池分布：" + ", ".join("%s×%s" % (r["type_level3"], r["n"]) for r in dist))
        else:
            print("学段分布：%s" % ", ".join("%s×%d" % kv for kv in cnt_l3.most_common()))
            print("待核实 %d 条；（dry-run 未写库）" % n_pending)
        Path("data/preprocess/logs").mkdir(parents=True, exist_ok=True)
        Path("data/preprocess/logs/edu_split_verdicts_applied.md").write_text(
            "\n".join(lines), encoding="utf-8")
        print("audit -> data/preprocess/logs/edu_split_verdicts_applied.md")
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
