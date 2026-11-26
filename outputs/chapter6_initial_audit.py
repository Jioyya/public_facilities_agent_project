from pathlib import Path
import json
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib import font_manager

root = Path(__file__).resolve().parent
experiment = root / "experiments"
out = root / "第六章_实验结果初核"
out.mkdir(exist_ok=True)

def read(path):
    with path.open(encoding="utf-8-sig") as source:
        return [json.loads(line) for line in source if line.strip()]

bs = read(experiment / "wuhan-formal-v1/PassB/results.jsonl")
summary, detail, paired = [], [], []
for name, directory in [("小学", "wuhan-formal-a-pilot"), ("基层医疗卫生机构", "wuhan-formal-a-med")]:
    folder = experiment / directory / "PassA"
    status = {x["street_name"]: x for x in read(folder / "status.jsonl")}
    ar = read(folder / "results.jsonl")
    final = [x for x in ar if x.get("final_selection")]
    assert len(final) == len({x["street_name"] for x in final})
    for r in status.values():
        summary.append({"设施类型": name, "街道": r["street_name"], "完成": r["completed"], "闭环状态": r["stage_status"].get("loop")})
    for r in bs:
        if r["facility_type"] == name and r["status"] == "ok":
            detail.append({"设施类型": name, "街道": r["street_name"], "方案": r["arm"], "覆盖率": r["after_coverage"], "基尼": r["after_gini"], "时间": r["after_travel"], "拟建数量": r["n_new"]})
    for r in final:
        detail.append({"设施类型": name, "街道": r["street_name"], "方案": "A3", "轮次": r["round_id"], "覆盖率": r["coverage"], "基尼": r["accessibility_gini"], "时间": r["travel_min"], "拟建数量": r["n_new"]})

status_frame = pd.DataFrame(summary)
frame = pd.DataFrame(detail)
status_frame.to_csv(out / "任务状态.csv", index=False, encoding="utf-8-sig")
frame.to_csv(out / "方案指标原值.csv", index=False, encoding="utf-8-sig")
for name, group in frame.groupby("设施类型"):
    for a,b in [("A0","A1"),("A1","A2"),("A2","A3")]:
        left=group[group["方案"]==a].set_index("街道")
        right=group[group["方案"]==b].set_index("街道")
        for metric in ["覆盖率","基尼","时间","拟建数量"]:
            x=pd.concat([left[metric],right[metric]],axis=1).dropna()
            delta=x.iloc[:,1]-x.iloc[:,0]
            scale=100 if metric=="覆盖率" else 1
            paired.append({"设施类型":name,"对照":f"{b}−{a}","指标":metric,"有效配对数":len(x),"中位差":delta.median()*scale,"四分位数25":delta.quantile(.25)*scale,"四分位数75":delta.quantile(.75)*scale,"单位":"百分点" if metric=="覆盖率" else "分钟" if metric=="时间" else "处" if metric=="拟建数量" else "无量纲"})
pd.DataFrame(paired).to_csv(out / "街道配对原始指标初核.csv",index=False,encoding="utf-8-sig")

font = font_manager.FontProperties(fname="C:/Windows/Fonts/simsun.ttc")
fig, ax = plt.subplots(figsize=(8,4))
for i,name in enumerate(["小学","基层医疗卫生机构"]):
    rows=status_frame[status_frame["设施类型"]==name]
    vals=[int((rows["闭环状态"]==x).sum()) for x in ["ok","empty"]]
    ax.barh(i, vals[0],color="#6590b9",label="有效终选" if i==0 else None)
    ax.barh(i, vals[1],left=vals[0],color="#d5c09a",label="空方案" if i==0 else None)
    for left,n in [(0,vals[0]),(vals[0],vals[1])]:
        ax.text(left+n/2,i,str(n),ha="center",va="center")
ax.set_yticks([0,1],["小学","基层医疗卫生机构"],fontproperties=font)
ax.set_xlabel("街道数",fontproperties=font)
ax.legend(prop=font,frameon=False)
fig.tight_layout()
fig.savefig(out / "两类设施闭环任务状态.png",dpi=250)
plt.close(fig)

notes = """# 第六章实验结果初核

本材料依据现有 PassA、PassB 文件按街道名称整理，任务清单与方案逐条底表可在同目录核查。两类各 172 条街道状态，小学有 139 条有效闭环终选、33 条空方案，基层医疗有 154 条有效闭环终选、18 条空方案。小学终选 R0、R1、R2 分别为 50、1、88，基层医疗分别为 56、7、91。空方案的原因需结合逐任务审计判断。

方案指标配对表展示历史结果中同街道、同设施类型的记录差值。比较方向为后组减前组，覆盖率差以百分点表示。该表是核对素材，使用记录值，尚需核验两批输入、网络、评价口径及共同规则阈值，完成同口径复算后才可作为消融效果结论。

第六章小学已有修订稿位于 project/outputs/chapter6_primary_revised，含规则机制、诊断、案例及地图。基层医疗需要独立核验人口口径、规则半径、容量假设与案例，再开展统一市域网络复评。市域复评需可用的 PostGIS 连接及 Python 数据库驱动。
"""
(out / "结果初核说明.md").write_text(notes, encoding="utf-8")
print(out)
