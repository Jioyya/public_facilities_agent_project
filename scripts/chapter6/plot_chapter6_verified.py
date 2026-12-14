"""Plot task status and paired point transitions from reconciliation CSVs."""
from pathlib import Path
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'outputs/chapter6_freeze'; OUT=BASE/'figures'; OUT.mkdir(parents=True,exist_ok=True)
plt.rcParams.update({'font.sans-serif':['SimSun','Microsoft YaHei'],'axes.unicode_minus':False,'pdf.fonttype':42})
def save(fig,name):
    for ext in ('png','pdf'): fig.savefig(OUT/f'{name}.{ext}',dpi=300,bbox_inches='tight',facecolor='white')
    plt.close(fig)

d=pd.read_csv(BASE/'street_reconciliation.csv')
fig,ax=plt.subplots(figsize=(9,3.2)); colors=['#7798ac','#d5b77c','#a8b8a7']; left=[0,0]
for status,label,color in zip(['ok','empty','pool_out_no_new'],['有效方案','空方案','池外'],colors):
    values=[int(((d['设施']==f)&(d['A2状态']==status)).sum()) for f in ['小学','基层医疗卫生机构']]
    ax.barh([1,0],values,left=left,label=label,color=color,height=.48)
    for y,x,v in zip([1,0],left,values):
        if v: ax.text(x+v/2,y,str(v),ha='center',va='center',fontsize=11)
    left=[a+b for a,b in zip(left,values)]
ax.set_yticks([1,0],['小学','基层医疗卫生机构']); ax.set_xlabel('街道数'); ax.set_xlim(0,185)
for y,total in zip([1,0],left): ax.text(total+1,y,f'合计 {total}',va='center',fontsize=10)
ax.legend(ncol=3,loc='upper center',bbox_to_anchor=(.5,1.25),frameon=False)
save(fig,'F05_status')

d=pd.read_csv(BASE/'point_transitions.csv'); d=d[(d['设施']=='基层医疗卫生机构') & d['比较'].isin(['R1-R0','R2-R1'])]
g=d.groupby('比较')[['保留','新纳入','移除','净变化']].sum().reindex(['R1-R0','R2-R1'])
fig,ax=plt.subplots(figsize=(9,3.8)); y=[1,0]
ax.barh(y,g['保留'],label='保留',color='#8ba5ad'); ax.barh(y,g['新纳入'],left=g['保留'],label='新纳入',color='#bd7755')
for j,(_,r) in enumerate(g.iterrows()):
    ax.text(r['保留']/2,y[j],str(r['保留']),ha='center',va='center')
    if r['新纳入'] > 20: ax.text(r['保留']+r['新纳入']/2,y[j],str(r['新纳入']),ha='center',va='center')
    ax.text(r['保留']+r['新纳入']+4,y[j],f"新纳入 {r['新纳入']}　移除 {r['移除']}　净增 {r['净变化']}",va='center',fontsize=10)
ax.set_yticks(y,['R0 → R1','R1 → R2']); ax.set_xlim(0,520); ax.set_xlabel('后轮点位数（处）'); ax.legend(frameon=False,ncol=2,loc='upper right')
save(fig,'F12_rounds')

fig,ax=plt.subplots(figsize=(8,2.4))
ax.barh([1,0],[7,8],color=['#ae9d7c','#829aad'],height=.55)
ax.set_yticks([1,0],['间距冲突','零边际覆盖收益']); ax.set_xlabel('落选点位数（处）'); ax.set_xlim(0,10)
for y,n in [(1,7),(0,8)]: ax.text(n+.15,y,str(n),va='center')
save(fig,'F09_rejection')

d=pd.read_csv(BASE/'street_reconciliation.csv'); d=d[d['设施']=='小学']
counts=d['核算上限'].value_counts().reindex([0,1,2,3],fill_value=0)
fig,ax=plt.subplots(figsize=(7.6,4.8)); bars=ax.bar(range(4),counts.values,width=.55,color=['#8aa891','#7d94a8','#9db4c8','#d98d5f'],edgecolor='white')
ax.bar_label(bars,padding=3,fontsize=12); ax.set_ylim(0,max(counts)*1.15)
ax.set_xticks(range(4),['0（本期不建）','1','2','3（封顶）'],fontsize=12)
ax.set_xlabel('街道新增上限（处）',fontsize=12); ax.set_ylabel('街道数（个）',fontsize=12)
ax.set_title('小学各街道新增上限分布',fontsize=13)
save(fig,'F06_ks')
