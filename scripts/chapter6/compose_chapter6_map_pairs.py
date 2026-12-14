"""Combine existing city maps into paired panels while retaining their legends."""
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.image as mpimg
from matplotlib.font_manager import FontProperties
ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'outputs/chapter6_freeze/figures'; OUT.mkdir(parents=True,exist_ok=True)
EXP=ROOT/'outputs/experiments/quota-citywide-20261126/figures'
PRI=ROOT/'outputs/chapter6_quota/primary'; MED=ROOT/'outputs/chapter6_quota/medical'
jobs=[('paired_status',PRI/'map_city_status.png',MED/'map_city_status.png',
       ('（a）小学A3组街道任务状态','（b）基层医疗A3组街道任务状态')),
      ('paired_city_layout',EXP/'city_layout_A3_小学.png',EXP/'city_layout_A3_基层医疗卫生机构.png',
       ('（a）小学A3组拟建点位分布','（b）基层医疗A3组拟建点位分布')),
      ('paired_city_selection',EXP/'selection_map_A3_小学.png',EXP/'selection_map_A3_基层医疗卫生机构.png',
       ('（a）小学新增点位市级整理结果','（b）基层医疗新增点位市级整理结果'))]
for name,left,right,titles in jobs:
    fig,axs=plt.subplots(1,2,figsize=(12,7.6))
    for ax,path,label in zip(axs,(left,right),titles):
        image=mpimg.imread(path)
        # Remove only the original top title strip; retain the mapped area and furniture.
        crop_fraction = .035 if name == 'paired_city_layout' else .075
        image=image[int(image.shape[0]*crop_fraction):,:,:]
        ax.imshow(image);ax.axis('off')
        ax.set_title(label,fontproperties=FontProperties(family='SimSun',size=13,weight='bold'),pad=4)
    fig.subplots_adjust(left=.01,right=.99,bottom=.01,top=.94,wspace=.025)
    for extension in ('png','pdf'):fig.savefig(OUT/f'{name}.{extension}',dpi=300,facecolor='white')
    plt.close(fig)
