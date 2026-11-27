"""Create two editable-source chapter diagrams as PNG and PDF."""
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'outputs/chapter6_freeze/figures'
plt.rcParams.update({'font.sans-serif':['SimSun','Microsoft YaHei'],'axes.unicode_minus':False,'pdf.fonttype':42})

def draw(name, title, labels):
    fig,ax=plt.subplots(figsize=(12,2.4)); ax.set_xlim(0,12); ax.set_ylim(0,2.4); ax.axis('off')
    ax.text(6,2.12,title,ha='center',va='center',fontsize=15,fontweight='bold')
    n=len(labels); width=1.65 if n==6 else 2.05; gap=(11.5-n*width)/(n-1); start=.25
    for i,label in enumerate(labels):
        x=start+i*(width+gap)
        ax.add_patch(FancyBboxPatch((x,.65),width,.95,boxstyle='round,pad=0.04,rounding_size=0.08',edgecolor='#53697a',facecolor='#edf2f4',linewidth=1.1))
        ax.text(x+width/2,1.125,label,ha='center',va='center',fontsize=11,linespacing=1.4)
        if i<n-1: ax.annotate('',xy=(x+width+gap-.05,1.125),xytext=(x+width+.05,1.125),arrowprops={'arrowstyle':'->','color':'#53697a','lw':1.2})
    OUT.mkdir(parents=True,exist_ok=True)
    for ext in ('png','pdf'): fig.savefig(OUT/f'{name}.{ext}',dpi=300,bbox_inches='tight',facecolor='white')
    plt.close(fig)

draw('F01_experiment','实验流程',['数据与规则\n版本冻结','四维诊断\n与数量门控','街道候选\n与方案求解','协商及\n主体反馈','市级整理\n与落选审计','全市路网\n统一复评'])
draw('F02_rules','规则进入任务的路径',['规则条款\n及适用条件','指标阈值\n与规模核算','候选准入\n和空间筛查','静态界值\n与协商提案','搜索、审计\n及结果复核'])
