from pathlib import Path
from pptx import Presentation
from pptx.util import Inches,Pt
from pptx.dml.color import RGBColor
ROOT=Path(__file__).resolve().parents[2]
src=ROOT/'report'/'项目技术与实验_内容核对修订版'/'政策规则与多智能体空间优化_内容核对修订版.pptx'
p=Presentation(src)
keep=p.slides._sldIdLst[11]
for sid in list(p.slides._sldIdLst):
 if sid is not keep:
  p.part.drop_rel(sid.rId);p.slides._sldIdLst.remove(sid)
s=p.slides[0]
def replace(i,value,size=None,y=None,height=None):
 sh=s.shapes[i]; tf=sh.text_frame
 old=next((r for para in tf.paragraphs for r in para.runs),None)
 sz=Pt(size) if size else (old.font.size if old else Pt(14))
 color=old.font.color.rgb if old and old.font.color.type else RGBColor.from_string('5D7189')
 bold=old.font.bold if old else False
 tf.clear()
 for j,t in enumerate(value.split('\n')):
  para=tf.paragraphs[0] if j==0 else tf.add_paragraph();para.space_after=Pt(5)
  r=para.add_run();r.text=t;r.font.name='Microsoft YaHei';r.font.size=sz;r.font.bold=bold;r.font.color.rgb=color
 if y is not None:sh.top=Inches(y)
 if height is not None:sh.height=Inches(height)
replace(2,'C=人口覆盖率↑；G=可达性基尼↓；V=脆弱群体覆盖率↑；T=平均出行指标↓；Uᴿ=半径外未覆盖人口占比↓',14.4)
replace(16,'提高C覆盖与V脆弱覆盖\n降低G基尼与T出行\n同一路网矩阵核算',12.3)
replace(24,'保留非支配方案前沿\n可行集按规则加权分选优\n无可行解时报告未达标项',12.2)
replace(26,'优化目标：max [C(x), −G(x), V(x), −T(x)]        决策：选择哪些候选点；新增数量≤8',18)
replace(27,'约束判定：四项未达标缺口相加',17)
replace(28,'J = max(0, Cmin−C) + max(0, G−Gmax)\n    + max(0, Vmin−V) + max(0, Uᴿ−Uᴿmax)\nmin / max为执行下限/上限；半径项仅启用时计入。',13,y=5.46,height=1.03)
replace(30,'搜索配置：40个体 × 60代，seed=42',17)
replace(31,'同数据、候选池、路网矩阵与容量假设；\n数量超上限时修复；R2上限可放宽至10。\nT作为优化目标，当前不计入J。',13.5,y=5.46,height=1.03)
replace(33,'方案排序',13.5)
replace(34,'J=0表示满足当前纳入的四项约束，优先选择；J>0时优先较小者。J不是政策违规条数。',13.1)
s.notes_slide.notes_text_frame.text='单独修订原第12页。J为RuleConstraints.violation中C/G/V/U_R未达标缺口之和，非违法条款计数。当前max_avg_travel_time虽被解析但未纳入该违反量。半径未启用时不计U_R项。依据optimization/rule_constraints.py、evaluator.py、nsga2.py。Deb优先比较可行性/违反程度，再按目标占优分层；有规则时在第一前沿优先可行集按rule_weighted_score选解，无可行时不虚报完全合规。原完整汇报文件未改动。'
out=ROOT/'report'/'第12页_空间优化算法设计_单页修订'
out.mkdir(exist_ok=True)
p.save(out/'第12页_空间优化算法设计_修订版.pptx')
print(out)
