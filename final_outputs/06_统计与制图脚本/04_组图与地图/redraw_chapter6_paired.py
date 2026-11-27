"""Redraw the two paired charts from archived summary tables with standard group names."""
import sys
from pathlib import Path
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'));sys.path.insert(0,str(ROOT))
import export_chapter6 as ex
from synplan.reporting.cartography import set_map_fonts
set_map_fonts()
for group,facility in [('primary','小学'),('medical','基层医疗卫生机构')]:
    out=ROOT/'outputs/chapter6_quota'/group
    data=pd.read_csv(out/'table_6-9.csv')
    fig,axes=plt.subplots(3,2,figsize=(9,11))
    for ax,code in zip(axes.flat,('C','G','V','T','UR','N')):
        rows=data[(data.metric==code)&(data.comparison.isin(['A1−A0','A2−A1','A3−A2']))]
        for i,(_,r) in enumerate(rows.iterrows()):
            if r['n']:
                ax.hlines(i,r['q25'],r['q75'],color='#4a7896',lw=3)
                ax.plot(r['median'],i,'o',color='#ad5938')
        ax.axvline(0,color='#999',lw=.7)
        ax.set_yticks(range(len(rows)),[f"{r['comparison'].replace('−','-')}（{int(r['n'])}）" for _,r in rows.iterrows()])
        unit='百分点' if code in {'C','V','UR'} else {'G':'无量纲','T':'分钟','N':'处'}[code]
        symbol=r'$\mathrm{U}^{\mathrm{R}}$' if code=='UR' else code
        ax.set_title(f"{symbol} {rows.iloc[0]['label']}（{unit}）",fontsize=13)
        ax.tick_params(labelsize=11)
    fig.suptitle(f'{facility}街道方案配对差（后者减前者）',fontproperties=ex.cn_font(15,True))
    fig.text(.5,.012,'A0 贪心覆盖对照　A1 无规则多目标优化\nA2 静态规则多目标优化　A3 协商与反馈方案',ha='center',fontproperties=ex.cn_font(11))
    fig.legend(handles=[ex.marker('#ad5938','中位差'),Line2D([],[],color='#4a7896',lw=3,label='四分位区间'),Line2D([],[],color='#999',lw=.7,label='零差参考线')],loc='lower center',bbox_to_anchor=(.5,.045),ncol=3,frameon=False,prop=ex.cn_font(9))
    fig.tight_layout(rect=(0,.12,1,.95))
    ex.save(fig,out,'6-5')
