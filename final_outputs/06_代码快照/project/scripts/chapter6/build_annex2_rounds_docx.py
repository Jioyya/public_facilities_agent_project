# -*- coding: utf-8 -*-
"""附件二数据补充：市域限额实验典型案例逐轮明细 docx（自动从批次记录提取）。"""
import json
import os
from pathlib import Path

from docx import Document
from docx.shared import Pt, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

ROOT = Path(r"E:\公共服务设施布局优化项目\project")
RUN = ROOT / "outputs" / "experiments" / "quota-citywide-20261126"
SAVE = ROOT / "验收章节合编" / "附件二_限额实验案例逐轮明细.docx"

CASES = [("关东街道", "小学"), ("慈惠街道", "小学"), ("武东街道", "小学"),
         ("沌口街道", "小学"), ("安山街道", "小学"),
         ("慈惠街道", "基层医疗卫生机构"), ("安山街道", "基层医疗卫生机构")]
ARM_NAME = {"A0": "A0 贪婪覆盖对照", "A1": "A1 无规则多目标优化",
            "A2": "A2 静态规则多目标优化", "A3": "A3 协商与反馈闭环"}
ROUND_NAME = {"R0": "R0 协商后初始优化", "R1": "R1 主体仿真修正", "R2": "R2 反馈后再优化或沿用"}

doc = Document()
normal = doc.styles['Normal']
normal.font.name = 'Times New Roman'
normal.font.size = Pt(10.5)
normal.element.get_or_add_rPr()
normal.element.rPr.rFonts.set(qn('w:eastAsia'), '宋体')
normal.paragraph_format.line_spacing = 1.4


def para(text, bold=False):
    p = doc.add_paragraph()
    p.paragraph_format.first_line_indent = Pt(21)
    r = p.add_run(text)
    r.bold = bold


def h(t, level=2):
    doc.add_heading(t, level=level)


def table(caption, headers, rows):
    c = doc.add_paragraph(style='Caption')
    c.add_run(caption)
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = 'Table Grid'
    t.alignment = WD_TABLE_ALIGNMENT.CENTER if False else 1
    for i, hh in enumerate(headers):
        cell = t.rows[0].cells[i]
        cell.text = ''
        r = cell.paragraphs[0].add_run(hh)
        r.bold = True
        r.font.size = Pt(8.5)
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = ''
            r = cells[i].paragraphs[0].add_run(str(v))
            r.font.size = Pt(8.5)
    c2 = doc.add_paragraph()


a_rows = [json.loads(x) for x in (RUN / "PassA" / "results.jsonl").read_text(encoding="utf-8").splitlines()]
b_rows = [json.loads(x) for x in (RUN / "PassB" / "results.jsonl").read_text(encoding="utf-8").splitlines()]
audits = {}
for line in (RUN / "PassA" / "audit.jsonl").read_text(encoding="utf-8").splitlines():
    r = json.loads(line)
    if "audit" in r:
        audits[(r["street_name"], r["facility_type"])] = r

doc.add_heading('附件二（数据补充）市域限额实验典型案例逐轮明细', level=1)
para('本附件为第六章案例的逐轮指标与审计摘要，数据来源为运行批次 quota-citywide-20261126'
     '（PassB 基础对照批次与 PassA 闭环批次）的过程记录，各街道的规则审计、'
     '协商轮次、主体动作与终选复核可在批次归档中逐项回查。'
     '指标含义与第六章表6-3一致；C为名义覆盖率（%）、G为可达性基尼、V为重点群体覆盖（%）、'
     'T为已覆盖人口平均步行时间（分钟）、Uᴿ为规则半径外人口占比（%）、EC为容量折减有效覆盖（%）、'
     'OF为容量溢出率（%）。')

for street, ftype in CASES:
    h(f'{street} × {ftype}', level=2)
    # A0/A1/A2 行
    arm_rows = []
    for arm in ("A0", "A1", "A2"):
        row = next((r for r in b_rows if r["street_name"] == street
                    and r["facility_type"] == ftype and r["arm"] == arm), None)
        if row is None:
            continue
        audit = json.loads(row.get("audit_json") or "{}") if row.get("audit_json") else {}
        pg = audit.get("policy_gate") or {}
        ks = pg.get("ks")
        ks_txt = f"（K_s={ks}，缺口席{pg.get('deficit_seats')}）" if ks is not None else ""
        arm_rows.append([ARM_NAME[arm], row.get("n_new"),
                         round((row.get("before_coverage") or 0) * 100, 2),
                         round((row.get("after_coverage") or 0) * 100, 2),
                         round(row.get("after_gini") or 0, 4),
                         round((row.get("after_vulnerable") or 0) * 100, 2),
                         row.get("after_travel"),
                         row.get("status")])
    # A3 轮次行
    rounds = [r for r in a_rows if r["street_name"] == street
              and r["facility_type"] == ftype and r.get("status") == "ok"]
    rounds.sort(key=lambda r: r.get("round_id") or "")
    a3_rows = []
    for r in rounds:
        if r.get("method") == "scale_sufficient_no_build":
            a3_rows.append(["A3·R0", 0, "—", "规模达标·本期不建", "—", "—", "—", "不进搜索"])
            continue
        tag = ROUND_NAME.get(r.get("round_id"), r.get("round_id"))
        fin = "（终选）" if r.get("final_selection") else ""
        a3_rows.append([f"A3·{r['round_id']}{fin}", r.get("n_new"),
                        round((r.get("coverage") or 0) * 100, 2),
                        round((r.get("coverage") or 0) * 100, 2),
                        round(r.get("accessibility_gini") or 0, 4),
                        round((r.get("vulnerable_coverage") or 0) * 100, 2),
                        r.get("travel_min"),
                        f"EC {(r.get('effective_coverage') or 0)*100:.2f}%、OF {(r.get('overflow_ratio') or 0)*100:.2f}%"])
    table(f'{street} {ftype}：对照臂与闭环逐轮指标',
          ['方案/轮次', '点数', 'C前(%)', 'C后(%)', 'G', 'V(%)', 'T(分)', '备注'],
          arm_rows + a3_rows)
    # 审计摘要
    aud = audits.get((street, ftype), {}).get("audit", {})
    notes = []
    if aud.get("policy_gate"):
        pg = aud["policy_gate"]
        notes.append(f"池判定门控：{pg.get('gate')}，K_s={pg.get('ks')}，"
                     f"服务人口={pg.get('service_population')}")
    llm = aud.get("value_agent_reasoning")
    if llm:
        notes.append(f"实时语言模型提案：{len(llm)} 条记录（含采纳与驳回）")
    neg = aud.get("negotiation_rounds")
    if neg:
        notes.append(f"协商轮次 {len(neg) if isinstance(neg, list) else neg} 轮")
    act = aud.get("subject_agent_action")
    if act:
        notes.append(f"主体动作：expand={act.get('expand')}，n_cap={act.get('n_cap')}，"
                     f"优先格网 {len(act.get('priority_cells') or [])} 个")
    inc = aud.get("selection_increment_final")
    if inc:
        notes.append(f"终选点位 {len(inc)} 处，合计增量覆盖人口 "
                     f"{sum(x.get('increment_pop') or 0 for x in inc):.0f}")
    for n in notes:
        para("· " + str(n))

os.makedirs(SAVE.parent, exist_ok=True)
doc.save(str(SAVE))
print("saved:", SAVE)
