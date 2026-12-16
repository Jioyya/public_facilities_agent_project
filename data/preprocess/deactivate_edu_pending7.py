"""待核实 7 条处置（用户 2026-11-20 指令：删除）——中学池软删。

#26 杨家湾校内点 / #35 四中实训点 / #48 江大附中 / #51 三中实验校区 /
#69 公路武钢十中 / #71 武钢一子弟 / #74 国才中学部 → is_active=FALSE。
精确名称匹配限中学池；命中 0/>1 即跳过报告。幂等。审计 data/preprocess/logs/edu_split_deactivate_pending7.md。
"""
from __future__ import annotations

# 2026-12-15: input preparation logs stay with data, before importing project config.
import os as _preprocess_os
from pathlib import Path as _PreprocessPath
_preprocess_root = _PreprocessPath(__file__).resolve().parents[2]
_preprocess_os.environ.setdefault("SYNPLAN_OUTPUT_DIR", str(_preprocess_root / "data/preprocess/logs"))

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

PENDING7 = [
    "杨家湾华师一附中校内",                # 26 校内点
    "黄陂第四中学-黄陂职校实训基地",        # 35 实训点
    "江汉大学设计学院附属中学",            # 48 民办关联不明
    "武汉三中实验中学校区",                # 51 疑培训点/停办
    "公路武钢十中",                       # 69 学段资料矛盾
    "武钢第一子di中学",                   # 71 疑撤并/更名（名称错别字）
    "国才中学部",                         # 74 疑培训品牌点
]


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
    lines = ["# 待核实 7 条软删（用户指令 2026-11-20）", ""]
    try:
        ok = []
        for name in PENDING7:
            rows = client.query(
                "SELECT facility_id, is_active FROM data.data_facilities_edu "
                "WHERE type_level2='中学' AND name=%s", [name])
            if len(rows) == 1 and rows[0]["is_active"]:
                ok.append((name, rows[0]["facility_id"]))
                lines.append("- ✅ %s（%s）" % (name, rows[0]["facility_id"]))
            elif len(rows) == 1:
                lines.append("- ⏭ %s（已非激活）" % name)
            else:
                lines.append("- ⚠ %s：命中 %d 条，跳过" % (name, len(rows)))
        if args.apply:
            for name, fid in ok:
                client.execute(
                    "UPDATE data.data_facilities_edu SET is_active=FALSE "
                    "WHERE facility_id=%s", [fid])
            dist = client.query(
                "SELECT type_level3, count(*) n FROM data.data_facilities_edu "
                "WHERE is_active AND type_level2='中学' GROUP BY 1 ORDER BY n DESC")
            total = client.query(
                "SELECT count(*) n FROM data.data_facilities_edu WHERE is_active")[0]["n"]
            lines += ["", "软删 %d 条；中学池分布：%s；全库激活教育设施 %d" % (
                len(ok), ", ".join("%s×%s" % (r["type_level3"], r["n"]) for r in dist), total)]
            print("deactivated: %d" % len(ok))
            print("中学池：" + ", ".join("%s×%s" % (r["type_level3"], r["n"]) for r in dist))
            print("全库激活教育设施: %d" % total)
        else:
            lines.append("（dry-run 未写库；可删 %d 条）" % len(ok))
            print("可删 %d 条" % len(ok))
        Path("data/preprocess/logs").mkdir(parents=True, exist_ok=True)
        Path("data/preprocess/logs/edu_split_deactivate_pending7.md").write_text(
            "\n".join(lines), encoding="utf-8")
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
