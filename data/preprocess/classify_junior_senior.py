"""初高中识别：初中名录（L1 权威，用户 2026-11-19 指定首要优先级）+ 名称规则（L2 辅助）。

- L1 名录匹配：data/poi/education/初中.csv（338 所，学校代码+地址+WGS84）
  名称规范化多键匹配（全半角括号统一→去括注别名→前缀剥离）+ 坐标缓冲兜底（800m + 名称相似度）；
- L2 名称规则（仅名录未命中者，置信降级 + 复核标记）：
  完全中学→双部 0.7 ｜ 初中部/初级中学/初中→初中 0.9 ｜ 高级中学/高中部/高中$→高中 0.8
  ｜ 实验学校→九年一贯制 0.65 ｜ 外国语$→高中 0.5 ｜ 第N中学$→高中倾向 0.6
  （名录未命中=非初中，武汉"第N中学"惯例多为高中/完全中学，仍列人工复核）；
- --apply 才写库（type_level3/classify_method/classify_confidence，raw_data 增 roster_code；
  type_level2 保持 '中学' 以兼容既有中学管线——初中/高中独立诊断类型为二期）；
- 审计：data/preprocess/logs/edu_split_classify.md（计数/样本/复核清单/名录有而 POI 无的学校=供给缺口线索）。
幂等：可重复运行（同样输入同结果；重复 apply 覆盖同值）。
"""
from __future__ import annotations

# 2026-12-15: input preparation logs stay with data, before importing project config.
import os as _preprocess_os
from pathlib import Path as _PreprocessPath
_preprocess_root = _PreprocessPath(__file__).resolve().parents[2]
_preprocess_os.environ.setdefault("SYNPLAN_OUTPUT_DIR", str(_preprocess_root / "data/preprocess/logs"))

import argparse
import csv
import difflib
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

ROSTER = "data/poi/education/初中.csv"
AUDIT_OUT = "data/preprocess/logs/edu_split_classify.md"
COORD_BUF_M = 800.0     # 坐标兜底匹配缓冲
NAME_SIM_MIN = 0.55     # 坐标兜底的最小名称相似度


def _norm(s: str) -> str:
    return (s or "").strip().replace("（", "(").replace("）", ")").replace(" ", "")


def _name_keys(name: str) -> set[str]:
    n = _norm(name)
    keys = {n, re.sub(r"\([^)]*\)", "", n)}
    k3 = re.sub(r"^武汉市", "", re.sub(r"\([^)]*\)", "", n))
    keys.add(k3)
    keys.add(re.sub(r"^武汉市", "", n))
    for alias in re.findall(r"\(([^)]+)\)", n):   # 括注别名（如「第二十一(警予)中学」→警予中学）
        keys.add(_norm(alias))
        keys.add(re.sub(r"^武汉市", "", _norm(alias)))
    return {k for k in keys if len(k) >= 3}


def _haversine(lon1, lat1, lon2, lat2) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _name_rule(name: str):
    """L2 名称规则 → (l3, method, confidence, review)。顺序先专后泛。"""
    n = _norm(name)
    if re.search(r"(聋哑|盲校|特殊教育|培智|启智)", n):
        return "edu_other", "name_infer", 0.9, False   # 特殊教育不入学段池
    if "完全中学" in n:
        return "完全中学", "name_infer", 0.7, True
    if re.search(r"(初中部|初级中学|初中)", n):
        return "初中", "name_infer", 0.9, False
    if re.search(r"(高级中学|高中部|高中$|^[^小初]*高中)", n):
        return "高中", "name_infer", 0.8, False
    if re.search(r"实验学校", n):
        return "九年一贯制", "name_infer", 0.65, True
    if re.search(r"外国语学校$", n):
        return "高中", "name_infer", 0.5, True
    if re.search(r"^第?[一二三四五六七八九十\d]+中学$", n.replace("武汉市", "")):
        return "高中", "name_infer_tendency", 0.6, True   # 名录未命中→非初中；武汉惯例高中倾向
    return "中学", "name_infer", 0.4, True   # 无学段词，人工复核


def load_roster() -> list[dict]:
    rows = list(csv.DictReader(open(ROSTER, encoding="gb18030")))
    out = []
    for r in rows:
        out.append({"code": (r.get("学校代码") or "").strip(),
                    "name": (r.get("学校名称") or "").strip(),
                    "addr": (r.get("学校地址") or "").strip(),
                    "lon": float(r["WGS84_经度"]), "lat": float(r["WGS84_纬度"])})
    return out


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="写库（缺省只输出审计不写库）")
    args = ap.parse_args()

    from synplan.db.postgis_client import PostGISClient

    roster = load_roster()
    key_index: dict[str, list[dict]] = {}
    for sc in roster:
        for k in _name_keys(sc["name"]):
            key_index.setdefault(k, []).append(sc)

    client = PostGISClient()
    try:
        pool = client.query(
            "SELECT facility_id, name, type_level3, classify_method, classify_confidence, "
            "wgs84_lon, wgs84_lat FROM data.data_facilities_edu "
            "WHERE is_active AND type_level2='中学' ORDER BY facility_id")
        results = []          # (facility_id, new_l3, method, conf, review, how, code)
        roster_matched_codes: set[str] = set()
        for p in pool:
            hit, how = None, ""
            for k in _name_keys(p["name"]):
                cands = key_index.get(k)
                if cands:
                    if len(cands) == 1:
                        hit, how = cands[0], "roster_name"
                    else:
                        hit = min(cands, key=lambda s: _haversine(
                            p["wgs84_lon"], p["wgs84_lat"], s["lon"], s["lat"]))
                        how = "roster_name_multi"
                    break
            if hit is None:
                best, best_d = None, COORD_BUF_M
                for sc in roster:
                    d = _haversine(p["wgs84_lon"], p["wgs84_lat"], sc["lon"], sc["lat"])
                    if d < best_d:
                        sim = difflib.SequenceMatcher(
                            None, _norm(p["name"]), _norm(sc["name"])).ratio()
                        if sim >= NAME_SIM_MIN:
                            best, best_d = sc, d
                if best is not None:
                    hit, how = best, "roster_coord_%.0fm" % best_d
            if hit is not None:
                roster_matched_codes.add(hit["code"])
                l3 = "完全中学" if ("完全中学" in _norm(p["name"])
                                    and "完全中学" not in _norm(hit["name"])) else "初中"
                review = l3 == "完全中学"   # 名录判初中但 POI 名含完全中学→双部，复核
                results.append((p["facility_id"], l3, "roster_l1", 0.95, review,
                                "%s %s" % (how, hit["code"]), hit["name"]))
            else:
                l3, method, conf, review = _name_rule(p["name"])
                results.append((p["facility_id"], l3, method, conf, review, "name_only", ""))

        # 名录有而 POI 池无 → 供给缺口线索（只审计）
        unmatched_roster = [sc for sc in roster if sc["code"] not in roster_matched_codes]

        cnt = Counter(r[1] for r in results)
        method_cnt = Counter(r[2].split("_")[0] for r in results)
        review_list = [r for r in results if r[4]]
        lines = ["# 初高中识别审计（初中名录 L1 + 名称 L2）", ""]
        lines.append("- 名录：%s（%d 所）；中学 POI 池：%d 处" % (ROSTER, len(roster), len(pool)))
        lines.append("- 识别结果：")
        for k, v in sorted(cnt.items(), key=lambda x: -x[1]):
            lines.append("  - %s：%d" % (k, v))
        lines.append("- 匹配方式：%s" % ", ".join("%s×%d" % kv for kv in method_cnt.most_common()))
        lines.append("")
        lines.append("## 人工复核清单（%d 条，全量）" % len(review_list))
        for fid, l3, method, conf, _, how, rname in review_list:
            name = next((p["name"] for p in pool if p["facility_id"] == fid), fid)
            lines.append("- %s → %s (%s %.2f)%s%s" % (
                name, l3, method, conf,
                " ←名录「%s」" % rname if rname else "",
                " %s" % how if how.startswith("roster_coord") else ""))
        lines.append("")
        lines.append("## 名录有而 POI 池无的学校（%d 所）→ 供给缺口线索" % len(unmatched_roster))
        for sc in unmatched_roster[:30]:
            lines.append("- %s %s（%s）" % (sc["code"], sc["name"], sc["addr"][:24]))
        if len(unmatched_roster) > 30:
            lines.append("- …共 %d 所" % len(unmatched_roster))

        if args.apply:
            n = 0
            for fid, l3, method, conf, _, how, rname in results:
                p = next(pp for pp in pool if pp["facility_id"] == fid)
                raw = p.get("raw_data") or {}
                client.execute(
                    "UPDATE data.data_facilities_edu SET type_level3=%s, "
                    "classify_method=%s, classify_confidence=%s, "
                    "raw_data = raw_data || %s::jsonb WHERE facility_id=%s",
                    [l3, method, conf,
                     json.dumps({"roster_code": rname and how.split()[-1] or None,
                                 "split_audit": how}, ensure_ascii=False),
                     fid])
                n += 1
            lines.append("")
            lines.append("已写库：%d 行（type_level3/classify_method/classify_confidence/raw_data.roster_code）" % n)
            print("applied: %d rows" % n)
        else:
            lines.append("")
            lines.append("（dry-run：未写库；加 --apply 生效）")

        Path("data/preprocess/logs").mkdir(parents=True, exist_ok=True)
        Path(AUDIT_OUT).write_text("\n".join(lines), encoding="utf-8")
        print("\n".join(lines[:24]))
        print("audit -> %s" % AUDIT_OUT)
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
