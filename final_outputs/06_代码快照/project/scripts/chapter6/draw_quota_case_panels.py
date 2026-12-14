"""Draw case A2/R0/R1/R2 panels using the archived quota batch and street buffers."""
import csv
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from pyproj import Transformer

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts'))
sys.path.insert(0,str(ROOT))
import export_chapter6 as ex
from synplan import config
from synplan.dataio import loaders
from synplan.db.postgis_client import PostGISClient
from synplan.reporting.cartography import MAP_CRS, add_north_arrow, add_scale_bar, map_extent, plot_outer_exteriors, set_map_fonts
from synplan.reporting.population_heatmap import add_population_heatmap
from synplan.reporting.tianditu_basemap import fill_axes_extent, street_basemap

RUN=ROOT/'outputs/experiments/quota-citywide-20261126'
OUT=ROOT/'outputs/第六章_限额实验修订工作稿/典型街道四联图'
JOBS=[('关东街道','小学'),('慈惠街道','小学'),('沌口街道','小学'),('武东街道','小学'),('安山街道','小学'),('安山街道','基层医疗卫生机构'),('慈惠街道','基层医疗卫生机构')]

def readlines(path):
    with path.open(encoding='utf-8-sig') as f:return [json.loads(x) for x in f if x.strip()]

def main():
    set_map_fonts()
    a=readlines(RUN/'PassA/results.jsonl'); b=readlines(RUN/'PassB/results.jsonl'); audit=readlines(RUN/'PassA/audit.jsonl')
    tx=Transformer.from_crs('EPSG:4326',MAP_CRS,always_xy=True)
    OUT.mkdir(parents=True,exist_ok=True)
    with PostGISClient() as client:
        for street,facility in JOBS:
            location=OUT/f'{street}_{facility}';location.mkdir(parents=True,exist_ok=True)
            bounds=client.gdf('SELECT district_name AS street_name, geom FROM data.data_boundaries WHERE district_name=%s',[street]).to_crs(MAP_CRS)
            if bounds.empty: raise ValueError('缺少街道边界 '+street)
            geom=bounds.geometry.union_all()
            ar=next(x for x in audit if x.get('street_name')==street and x.get('facility_type')==facility)
            recs=[x for x in a if x.get('street_name')==street and x.get('facility_type')==facility]
            a2=next(x for x in b if x.get('street_name')==street and x.get('facility_type')==facility and x.get('arm')=='A2')
            byround={x['round_id']:x for x in recs if x.get('status')=='ok'}
            no_build=any(x.get('method')=='scale_sufficient_no_build' for x in recs)
            terminal=next((x.get('round_id') for x in recs if x.get('final_selection') and not no_build),None)
            groups={'A2':ex.points(a2) if a2.get('status')=='ok' else {}}
            for code in ('R0','R1','R2'):groups[code]=ex.points(byround.get(code,{})) if not no_build else {}
            city=json.loads((RUN/f'citywide-selection-A3-{facility}.json').read_text(encoding='utf-8-sig'))
            citypoints=ex.points({'selected':[p for p in city['selected'] if p['street_name']==street]})
            policy_radius=float((ar.get('audit',{}).get('radius_rule') or {}).get('R_m') or (500 if facility=='小学' else 1000))
            query_radius=1250.0
            policy_geom=geom.buffer(policy_radius); query_geom=geom.buffer(query_radius)
            supply=loaders.load_supply(client,street,facility,buffer_m=query_radius)
            local={p['facility_id'] for p in loaders.load_local_supply(client,street,facility)}
            cells=loaders.load_street_cells(client,street)
            fig, panels, boxes=ex.map_panels(2,2)
            for ax in panels:map_extent(ax,query_geom.bounds,side_pad=.025,bottom_pad=.025,top_pad=.025)
            extent=fill_axes_extent(panels[0]); raster=None; basemap='街道边界底图'
            try:
                raster,_=street_basemap(extent,key=config.TIANDITU_SERVER_KEY,cache_dir=config.CACHE_DIR/'tianditu',fade=.52)
                basemap='天地图'
            except (RuntimeError,OSError,ValueError) as err:
                print('底图回退',street,facility,type(err).__name__,flush=True)
            plotted=[(p,*tx.transform(p['lon'],p['lat']),p['facility_id'] in local) for p in supply]
            supply_rows=[{'编号':f'E{i:02d}','设施ID':p['facility_id'],'名称':p['name'],'经度':p['lon'],'纬度':p['lat'],'位置':'街道内' if inside else '街道外供给查询区'} for i,(p,x,y,inside) in enumerate(plotted,1)]
            with (location/'supply.csv').open('w',encoding='utf-8-sig',newline='') as f:
                w=csv.DictWriter(f,fieldnames=['编号','设施ID','名称','经度','纬度','位置']);w.writeheader();w.writerows(supply_rows)
            allpoints=sorted(set().union(*(g.keys() for g in groups.values())))
            labels={xy:'S%02d'%(i+1) for i,xy in enumerate(allpoints)}
            rows=[]
            for ax,(code,group) in zip(panels,groups.items()):
                if raster is not None: ax.imshow(raster,extent=(extent[0],extent[2],extent[1],extent[3]),zorder=-1)
                else: bounds.plot(ax=ax,color='#f2f0e9',zorder=-1)
                ax.set_xlim(extent[0],extent[2]);ax.set_ylim(extent[1],extent[3])
                add_population_heatmap(ax,cells,geom,demand_col=config.demand_col_for(facility),max_alpha=.30)
                for geometry,color,style in [(query_geom,'#758492',':'),(policy_geom,'#405f7c','--')]:
                    for part in ([geometry] if geometry.geom_type=='Polygon' else geometry.geoms):ax.plot(*part.exterior.xy,color=color,linestyle=style,linewidth=.8,zorder=3)
                plot_outer_exteriors(ax,geom,color='#30343a',linewidth=1)
                for p,x,y,inside in plotted:ax.scatter(x,y,marker='s',s=23,facecolor='#30343a' if inside else 'white',edgecolor='#30343a',linewidth=.7,zorder=4)
                for xy,p in group.items():
                    x,y=tx.transform(*xy); selected_city=code==terminal and xy in citypoints
                    ax.scatter(x,y,s=85 if selected_city else 37,marker='*' if selected_city else 'o',color='#be582f' if selected_city else '#147b75',edgecolor='white',linewidth=.6,zorder=5)
                    rows.append({'街道':street,'设施':facility,'方案':code,'候选编号':p.get('cand_id'),'经度':xy[0],'纬度':xy[1],'图中编号':labels[xy],'街道终选':int(code==terminal),'市级入选':int(selected_city)})
                supply_labels=[(x,y,r['编号']) for (p,x,y,inside),r in zip(plotted,supply_rows)] if len(plotted)<=15 else []
                ex.label_named_points(ax,supply_labels+[(*tx.transform(*xy),labels[xy]) for xy in group],fontsize=7,connectors=False,max_distance=17)
                suffix='（规模达标，未搜索）' if no_build else ('（街道终选）' if code==terminal else '')
                panel_title = ('A2组 静态规则多目标优化' if code == 'A2'
                               else f'A3组 · {code} {ex.ROUNDS[code]}')
                ax.set_title(panel_title+suffix,fontproperties=ex.cn_font(11,True))
                add_north_arrow(ax,x=.92,y=.91,size=.063);add_scale_bar(ax,x=.08,y=.055)
                handles=[Line2D([],[],color='#30343a',lw=1,label='街道界'),Line2D([],[],color='#405f7c',ls='--',label=f'规则半径外扩 {policy_radius:g} m'),Line2D([],[],color='#758492',ls=':',label=f'供给查询外扩 {query_radius:g} m'),ex.marker('#30343a','街道内现状设施','s'),Line2D([],[],marker='s',ls='',markerfacecolor='white',markeredgecolor='#30343a',label='街道外纳入供给'),ex.marker('#147b75','本轮拟建点位'),Patch(facecolor='#e99073',alpha=.5,label=ex.facility_terms(facility)['heat'])]
                if code==terminal and citypoints:handles.append(ex.marker('#be582f','市级入选点位','*'))
                ex.map_legend(ax,handles)
            fig.suptitle(f'{street} · {facility}方案与点位演变',fontproperties=ex.cn_font(17,True))
            ex.save(fig,location,'6-7',zip((f'case_{code}' for code in groups),boxes))
            with (location/'points.csv').open('w',encoding='utf-8-sig',newline='') as f:
                headers=['街道','设施','方案','候选编号','经度','纬度','图中编号','街道终选','市级入选'];w=csv.DictWriter(f,fieldnames=headers);w.writeheader();w.writerows(rows)
            (location/'map_config.json').write_text(json.dumps({'街道':street,'设施':facility,'批次':str(RUN.relative_to(ROOT)),'实际街道终选轮次':terminal,'未搜索':no_build,'规则服务半径米':policy_radius,'供给查询缓冲米':query_radius,'供给查询说明':'15分钟×5公里/小时；与规则服务半径分别显示','底图':basemap,'坐标系':str(MAP_CRS),'现状供给数':len(supply),'市级入选数':len(citypoints)},ensure_ascii=False,indent=2),encoding='utf8')
            print('完成',street,facility,'终选',terminal,'市级',len(citypoints),'底图',basemap,flush=True)
if __name__=='__main__':main()
