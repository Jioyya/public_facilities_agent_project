"""A/B/D 组复核处置（用户 2026-11-19 指令：删除）——中学池 POI 软删。

A 疑似非学校噪声 8 / B 校园楼宇附属点 10 / D 在建装修 5，共 23 条。
处置 = is_active=FALSE（软删，保留行可恢复；导入管线与诊断优化均只取 is_active）。
精确名称匹配且限 type_level2='中学'；任一名称命中 0 或 >1 条则跳过并报告（不做模糊删除）。
幂等：重复运行时已为 FALSE 的行不再命中 active 池 → 第二次命中 0 条属正常（--apply 时跳过）。
审计：data/preprocess/logs/edu_split_deactivate.md。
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

A_NOISE = [
    "冷为王时代", "云烟慕雨藏龙北街店",
    "湖北省第一厨师学校", "武汉市娲石技术学校",
    "武钢三中勤工俭学办公室", "武昌实验中学国际部国班招生办公室",
    "洪山区中学生中心党校", "江汉大学计算机技术实验中心",
]
B_BUILDING = [
    "武汉六中航空楼", "新洲区新集中学博奥楼", "新洲区第三中学教学楼",
    "武汉市黄陂区实验中学北区思学楼", "华中师大一附中(辅楼)", "华中师大一附中行政楼",
    "武汉中学贤琮楼", "滠口中学尚思楼", "武汉市第十二中学实验楼",
    "孔埠中学留守儿童服务站",
]
D_CONSTRUCTION = [
    "江夏汤逊湖中学(建设中)", "华中科技大学附属光谷乐鸣中学(建设中)",
    "蔡甸区南湖中学(装修中)", "保利心语中学(建设中)",
    "武汉外国语学校武汉新城校区(建设中)",
]
GROUPS = [("A 非学校噪声", A_NOISE), ("B 楼宇附属点", B_BUILDING),
          ("D 在建装修", D_CONSTRUCTION)]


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
    lines = ["# 中学池噪声处置（A/B/D 组软删，2026-11-19 用户指令）", ""]
    try:
        ok, miss, multi = [], [], []
        for label, names in GROUPS:
            lines.append("## %s（%d 条）" % (label, len(names)))
            for name in names:
                rows = client.query(
                    "SELECT facility_id, name, is_active FROM data.data_facilities_edu "
                    "WHERE type_level2='中学' AND name=%s", [name])
                if len(rows) == 1 and rows[0]["is_active"]:
                    ok.append((label, name, rows[0]["facility_id"]))
                    lines.append("- ✅ %s（facility_id=%s）" % (name, rows[0]["facility_id"]))
                elif len(rows) == 1 and not rows[0]["is_active"]:
                    lines.append("- ⏭ %s（已是非激活，跳过）" % name)
                elif len(rows) == 0:
                    miss.append(name)
                    lines.append("- ⚠ 未命中：%s" % name)
                else:
                    multi.append((name, len(rows)))
                    lines.append("- ⚠ 多条命中(%d)：%s（跳过）" % (len(rows), name))
            lines.append("")
        lines.append("汇总：可删 %d ｜ 未命中 %d ｜ 多条命中 %d" % (len(ok), len(miss), len(multi)))
        if args.apply:
            n = 0
            for _, name, fid in ok:
                client.execute(
                    "UPDATE data.data_facilities_edu SET is_active=FALSE "
                    "WHERE facility_id=%s", [fid])
                n += 1
            lines.append("已软删：%d 行（is_active=FALSE）" % n)
            cnt = client.query(
                "SELECT count(*) n FROM data.data_facilities_edu "
                "WHERE is_active AND type_level2='中学'")
            lines.append("中学池剩余激活：%d 处" % cnt[0]["n"])
            print("deactivated: %d rows" % n)
        else:
            lines.append("（dry-run：未写库；加 --apply 生效）")
        Path("data/preprocess/logs").mkdir(parents=True, exist_ok=True)
        Path("data/preprocess/logs/edu_split_deactivate.md").write_text("\n".join(lines), encoding="utf-8")
        print("\n".join(lines[:6]))
        print("... 汇总：可删 %d 未命中 %d 多命中 %d | audit -> data/preprocess/logs/edu_split_deactivate.md"
              % (len(ok), len(miss), len(multi)))
        return 0 if (args.apply and not miss and not multi) or not args.apply else 1
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
