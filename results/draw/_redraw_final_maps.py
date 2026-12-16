"""Data-driven redraws of the seven final report maps; no report/zip image input."""
from pathlib import Path
import argparse
import csv
import hashlib
import json
import os
import sys

BASE=Path(__file__).resolve().parents[1]
PROJECT=BASE.parent
RUN='quota-citywide-20261126'
os.environ.setdefault('SYNPLAN_OUTPUT_DIR',str(BASE/'data/_work/final-map-redraw'))
sys.path.insert(0,str(PROJECT))
sys.path.insert(0,str(BASE/'draw/_source'))

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import geopandas as gpd
from pyproj import Transformer
from PIL import Image
import export_chapter6 as ex
from synplan import config
from synplan.dataio import loaders
from synplan.db.postgis_client import PostGISClient
from synplan.reporting.cartography import MAP_CRS, cn_font, map_extent, plot_outer_exteriors, set_map_fonts, add_north_arrow, add_scale_bar
from synplan.reporting.population_heatmap import add_population_heatmap
from synplan.reporting import tianditu_basemap as tiles

CASES=[('关东街道','小学','guandong','primary'),('沌口街道','小学','zhuankou','primary'),
       ('粮道街街道','基层医疗卫生机构','liangdaojie','medical'),
       ('安山街道','小学','anshan','primary'),('安山街道','基层医疗卫生机构','anshan','medical'),
       ('武东街道','小学','wudong','primary')]
ROUND_NAMES={'A2':'静态规则','R0':'初始优化','R1':'仿真修正','R2':'反馈再优化'}

def readlines(path):
    with path.open(encoding='utf-8-sig') as stream:
        return [json.loads(line) for line in stream if line.strip()]

def writecsv(path,rows,fields=None):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=fields or list(rows[0]));writer.writeheader();writer.writerows(rows)

def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def load_inputs(run_id):
    raw=PROJECT/'experiments/outputs'/run_id
    return raw,readlines(raw/'PassA/results.jsonl'),readlines(raw/'PassB/results.jsonl'),readlines(raw/'PassA/audit.jsonl')

def spatial_inputs(run_id,refresh=False):
    """Freeze read-only contextual DB layers separately from experimental results."""
    folder=BASE/'data/redraw_inputs'/run_id
    required=[folder/'boundaries.geojson']
    for street,facility,slug,group in CASES:
        required.extend(folder/f'{slug}_{group}_{suffix}' for suffix in ['population.json','supply.json'])
    if refresh or not all(p.is_file() for p in required):
        folder.mkdir(parents=True,exist_ok=True)
        with PostGISClient() as client:
            boundaries=client.gdf('SELECT district_name AS street_name, geom FROM data.data_boundaries')
            boundaries.to_file(folder/'boundaries.geojson',driver='GeoJSON')
            for street,facility,slug,group in CASES:
                cells=loaders.load_street_cells(client,street)
                population={key:list(map(float,cells[key])) for key in ['lon','lat',config.demand_col_for(facility)]}
                supply=loaders.load_supply(client,street,facility,buffer_m=1250)
                local={p['facility_id'] for p in loaders.load_local_supply(client,street,facility)}
                supply=[dict(facility_id=str(p['facility_id']),name=p['name'],lon=float(p['lon']),lat=float(p['lat']),inside=p['facility_id'] in local) for p in supply]
                (folder/f'{slug}_{group}_population.json').write_text(json.dumps(population,ensure_ascii=False),encoding='utf-8')
                (folder/f'{slug}_{group}_supply.json').write_text(json.dumps(supply,ensure_ascii=False),encoding='utf-8')
        (folder/'spatial_sources.json').write_text(json.dumps({'source':'当前配置数据库只读导出，不宣称是历史数据库冻结',
            'database_tables':['data.data_boundaries','人口与供给通过synplan.dataio.loaders读取'],
            'supply_query_buffer_m':1250,'projection':str(MAP_CRS),
            'note':'正式点位与轮次始终来自experiments；空间上下文单独冻结，刷新需要显式--refresh-spatial-inputs'},ensure_ascii=False,indent=2),encoding='utf-8')
    return folder,gpd.read_file(folder/'boundaries.geojson').to_crs(MAP_CRS)

def cached_basemap(extent):
    """Use genuine cached Tianditu tiles only; never make HTTP requests."""
    original=tiles._tile
    def offline_tile(cache_dir,layer,zoom,x,y,key):
        path=cache_dir/f'{layer}_w'/str(zoom)/str(x)/f'{y}.png'
        if not path.is_file():raise RuntimeError('缺少离线天地图瓦片')
        with Image.open(path) as image:return image.convert('RGBA')
    tiles._tile=offline_tile
    try:
        raster,zoom=tiles.street_basemap(extent,key='offline-cache-only',cache_dir=config.CACHE_DIR/'tianditu',fade=.52)
        return raster,f'天地图离线缓存（z={zoom}）'
    except (RuntimeError,OSError,ValueError):
        return None,'街道边界底图（离线瓦片不足）'
    finally:tiles._tile=original

def save_figure(fig,full,panels):
    ex.style_text(fig)
    full.parent.mkdir(parents=True,exist_ok=True)
    fig.savefig(full,dpi=300,facecolor='white')
    for path,box in panels:
        path.parent.mkdir(parents=True,exist_ok=True)
        fig.savefig(path,dpi=300,facecolor='white',bbox_inches=box)
    plt.close(fig)
    return [full,*[path for path,_ in panels]]

def draw_cases(run_id,root,refresh=False):
    raw,a,b,audits=load_inputs(run_id)
    spatial,boundaries=spatial_inputs(run_id,refresh)
    tx=Transformer.from_crs('EPSG:4326',MAP_CRS,always_xy=True)
    outputs=[];checks=[];point_rows=[]
    for street,facility,slug,group in CASES:
        records=[r for r in a if r.get('street_name')==street and r.get('facility_type')==facility]
        audit=next(r for r in audits if r['street_name']==street and r['facility_type']==facility)
        static=next(r for r in b if r.get('street_name')==street and r.get('facility_type')==facility and r.get('arm')=='A2')
        no_build=any(r.get('method')=='scale_sufficient_no_build' for r in records)
        terminal_records=[r for r in records if r.get('final_selection')]
        if len(terminal_records)!=1:raise ValueError('终选记录不唯一：'+street+facility)
        terminal=None if no_build else terminal_records[0]['round_id']
        rounds={r['round_id']:r for r in records if r.get('status')=='ok'}
        groups={'A2':ex.points(static) if static.get('status')=='ok' else {}}
        for code in ['R0','R1','R2']:
            if not no_build and code not in rounds:raise ValueError('缺少轮次：'+street+code)
            groups[code]={} if no_build else ex.points(rounds[code])
        selection=BASE/'data'/run_id/'batch_aux'/f'citywide-selection-A3-{facility}.json'
        if not selection.is_file():raise FileNotFoundError('需01/02正式市级筛选：'+str(selection))
        city=json.loads(selection.read_text(encoding='utf-8-sig'))
        citypoints=ex.points({'selected':[p for p in city['selected'] if p['street_name']==street]})
        if terminal and not set(citypoints).issubset(groups[terminal]):raise ValueError('市级点不属于街道终选')
        region=boundaries[boundaries.street_name==street]
        if region.empty:raise ValueError('缺少街道边界：'+street)
        geom=region.geometry.union_all()
        policy=(audit.get('audit',{}).get('radius_rule') or {}).get('R_m')
        policy_source='本任务正式审计radius_rule'
        if policy is None and no_build:
            # No-search stubs never executed a radius check. Only use the unique
            # same-batch/type rule as a visual reference, never a claimed check.
            peers={(r.get('audit',{}).get('radius_rule') or {}).get('R_m') for r in audits if r['facility_type']==facility}
            peers.discard(None)
            if len(peers)!=1:raise ValueError('本期不建任务缺少唯一可追溯制图参照半径')
            policy=peers.pop()
            policy_source='同批次同设施唯一规则半径，仅为本期不建任务制图参照，未执行半径校验'
        if policy is None:raise ValueError('缺少正式规则半径：'+street+facility)
        query_radius=float((audit.get('diagnosis_snapshot',{}).get('access_detail') or {}).get('catchment_m') or 1250)
        if query_radius!=1250:raise ValueError('供给快照缓冲口径不同，需扩展导出逻辑')
        population=json.loads((spatial/f'{slug}_{group}_population.json').read_text(encoding='utf-8'))
        supply=json.loads((spatial/f'{slug}_{group}_supply.json').read_text(encoding='utf-8'))
        fig,axes,boxes=ex.map_panels(2,2)
        for ax in axes:map_extent(ax,geom.buffer(query_radius).bounds,side_pad=.025,bottom_pad=.025,top_pad=.025)
        extent=tiles.fill_axes_extent(axes[0]);raster,basemap=cached_basemap(extent)
        allpoints=sorted(set().union(*(set(g) for g in groups.values())))
        labels={xy:f'S{i+1:02d}' for i,xy in enumerate(allpoints)}
        supply_points=[(p,*tx.transform(p['lon'],p['lat'])) for p in supply]
        for ax,(code,points) in zip(axes,groups.items()):
            if raster is not None:ax.imshow(raster,extent=(extent[0],extent[2],extent[1],extent[3]),zorder=-1)
            else:region.plot(ax=ax,color='#f2f0e9',zorder=-1)
            ax.set_xlim(extent[0],extent[2]);ax.set_ylim(extent[1],extent[3])
            add_population_heatmap(ax,population,geom,demand_col=config.demand_col_for(facility),max_alpha=.30)
            for geometry,color,style in [(geom.buffer(query_radius),'#758492',':'),(geom.buffer(float(policy)),'#405f7c','--')]:
                for polygon in ([geometry] if geometry.geom_type=='Polygon' else geometry.geoms):ax.plot(*polygon.exterior.xy,color=color,linestyle=style,linewidth=.8,zorder=3)
            plot_outer_exteriors(ax,geom,color='#30343a',linewidth=1)
            for p,x,y in supply_points:ax.scatter(x,y,marker='s',s=23,facecolor='#30343a' if p['inside'] else 'white',edgecolor='#30343a',linewidth=.7,zorder=4)
            for xy,p in points.items():
                admitted=code==terminal and xy in citypoints
                ax.scatter(*tx.transform(*xy),s=85 if admitted else 37,marker='*' if admitted else 'o',color='#be582f' if admitted else '#147b75',edgecolor='white',linewidth=.6,zorder=5)
                point_rows.append(dict(street=street,facility=facility,round=code,candidate_id=p.get('cand_id'),lon=xy[0],lat=xy[1],terminal=code==terminal,city_selected=admitted))
            supply_labels=[(x,y,f'E{i+1:02d}') for i,(p,x,y) in enumerate(supply_points)] if len(supply_points)<=15 else []
            ex.label_named_points(ax,supply_labels+[(*tx.transform(*xy),labels[xy]) for xy in points],fontsize=7,connectors=False,max_distance=17)
            suffix='（规模达标，未搜索）' if no_build else '（街道终选）' if code==terminal else ''
            title='A2组 静态规则多目标优化' if code=='A2' else f'A3组 · {code} {ex.ROUNDS[code]}'
            ax.set_title(title+suffix,fontproperties=cn_font(11,True))
            add_north_arrow(ax,x=.92,y=.91,size=.063);add_scale_bar(ax,x=.08,y=.055)
            handles=[Line2D([],[],color='#30343a',label='街道界'),Line2D([],[],color='#405f7c',ls='--',label=f'规则半径外扩 {policy:g} m'),Line2D([],[],color='#758492',ls=':',label=f'供给查询外扩 {query_radius:g} m'),ex.marker('#30343a','街道内现状设施','s'),Line2D([],[],marker='s',ls='',markerfacecolor='white',markeredgecolor='#30343a',label='街道外纳入供给'),ex.marker('#147b75','本轮拟建点位'),Patch(facecolor='#e99073',alpha=.5,label=ex.facility_terms(facility)['heat'])]
            if code==terminal and citypoints:handles.append(ex.marker('#be582f','市级入选点位','*'))
            ex.map_legend(ax,handles)
        fig.suptitle(f'{street} · {facility}方案与点位演变',fontproperties=cn_font(17,True))
        fig.text(.01,.003,f'正式批次 {run_id} | {basemap} | EPSG:32650',fontproperties=cn_font(6.5))
        location=root/'fig'/run_id/'chapter6_quota'/group/'典型街道'/street
        full=location/f'{slug}_case_{group}_layout_comparison.png'
        names=['A2_静态规则','A3_R0_初始优化','A3_R1_仿真修正','A3_R2_反馈再优化']
        outputs+=save_figure(fig,full,[(location/'子图'/f'{slug}_case_{group}_{name}.png',box) for name,box in zip(names,boxes)])
        changes={f'{l}_to_{r}':{'added':len(set(groups[r])-set(groups[l])),'removed':len(set(groups[l])-set(groups[r]))} for l,r in [('A2','R0'),('R0','R1'),('R1','R2')]}
        checks.append(dict(street=street,facility=facility,terminal=terminal,no_build=no_build,counts={k:len(v) for k,v in groups.items()},city_selected=len(citypoints),changes=changes,basemap=basemap,policy_radius_m=policy,policy_radius_source=policy_source,query_radius_m=query_radius))
        print('绘制完成',street,facility,checks[-1]['counts'],basemap,flush=True)
    evidence=root/'data/redraw_evidence'/run_id;evidence.mkdir(parents=True,exist_ok=True)
    writecsv(evidence/'case_points.csv',point_rows,['street','facility','round','candidate_id','lon','lat','terminal','city_selected'])
    (evidence/'case_validation.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
    return outputs

def draw_primary(run_id,root,refresh=False):
    raw,a,b,audits=load_inputs(run_id)
    spatial,boundaries=spatial_inputs(run_id,refresh)
    snapshot=BASE/'data'/run_id/'chapter6_quota/primary/diagnosis_recomputed.json'
    diagnostic={r['street_name']:r for r in json.loads(snapshot.read_text(encoding='utf-8-sig'))}
    formal={r['street_name']:r['diagnosis_snapshot'] for r in audits if r['facility_type']=='小学'}
    manifest=json.loads((raw/'PassA/manifest.json').read_text(encoding='utf-8-sig'))
    streets=set(manifest.get('street_names') or diagnostic)
    if streets!=set(diagnostic):raise ValueError('正式街道全集与诊断快照不符')
    rows=[]
    for street in sorted(streets):
        d=diagnostic[street];f=formal.get(street)
        values={'bottomline':d['bottomline']['actual'],'scale':d['scale']['gap'],'access':d['access']['gap'],'quality':d['quality']['detail']['equity_gap']}
        source='正式PassA审计diagnosis_snapshot' if f else '报告期配套诊断快照（正式审计缺失）'
        if f:
            from_formal={'bottomline':f['bottomline_count'],'scale':f['scale_gap'],'access':f['access_gap'],'quality':f['quality_detail']['equity_gap']}
            if any(abs(values[k]-from_formal[k])>1e-9 for k in values):raise ValueError('正式审计与报告期快照不符：'+street)
            values=from_formal
        expected=max(0,float(d['accessibility_gini'])-float(d['quality']['standard']))
        if abs(values['quality']-expected)>1e-9:raise ValueError('均衡缺口计算不符')
        rows.append(dict(street_name=street,source=source,**values,gini=d['accessibility_gini'],gini_limit=d['quality']['standard']))
    fig,axes,boxes=ex.map_panels(2,2)
    titles={'bottomline':'底线管控 · 已识别问题数（项）','scale':'规模总量 · 诊断缺口','access':'支撑能力 · 诊断缺口','quality':'空间品质 · 可达性均衡缺口'}
    for ax,(key,title) in zip(axes,titles.items()):
        vals={r['street_name']:r[key] for r in rows}
        limits=None if key=='bottomline' else (0,1)
        ex.geo(ax,boundaries,vals,'YlOrRd',limits)
        ax.set_title(title,fontproperties=cn_font(11,True))
    fig.suptitle('武汉市小学四维诊断空间分布',fontproperties=cn_font(15,True))
    fig.text(.01,.003,'来源：正式批次诊断审计及报告期补全快照 | EPSG:32650',fontproperties=cn_font(6.5))
    folder=root/'fig'/run_id/'chapter6_quota/primary'
    names=['map_diagnosis_底线管控','map_city_scale','map_city_access','map_city_quality']
    outputs=save_figure(fig,folder/'map_city_four_dimension_diagnosis_final.png',[(folder/'子图'/f'{name}.png',box) for name,box in zip(names,boxes)])
    evidence=root/'data/redraw_evidence'/run_id;evidence.mkdir(parents=True,exist_ok=True)
    writecsv(evidence/'primary_diagnosis_values.csv',rows)
    print('小学四维图完成',len(rows),'正式审计',len(formal),'补全',len(rows)-len(formal),flush=True)
    return outputs

def main(kind):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id',default=RUN)
    parser.add_argument('--output-root',type=Path,default=BASE)
    parser.add_argument('--refresh-spatial-inputs',action='store_true')
    parser.add_argument('--dry-run',action='store_true')
    args=parser.parse_args()
    if args.run_id!=RUN:parser.error('此入口当前仅配置验收正式批次，不得套用于新批次')
    root=args.output_root.resolve();root.relative_to(PROJECT.resolve())
    if args.dry_run:
        print(json.dumps({'kind':kind,'raw':str(PROJECT/'experiments/outputs'/args.run_id),'output_root':str(root),'uses_report_or_zip_images':False,'network':False},ensure_ascii=False));return
    set_map_fonts()
    outputs=draw_cases(args.run_id,root,args.refresh_spatial_inputs) if kind=='cases' else draw_primary(args.run_id,root,args.refresh_spatial_inputs)
    supporting=list((BASE/'data/redraw_inputs'/args.run_id).glob('*'))
    if kind=='cases':
        supporting += list((BASE/'data'/args.run_id/'batch_aux').glob('citywide-selection-A3-*.json'))
    else:
        supporting += [BASE/'data'/args.run_id/'chapter6_quota/primary/diagnosis_recomputed.json']
    provenance={'run_id':args.run_id,'kind':kind,'inputs':{str(p.relative_to(PROJECT)):fingerprint(p) for phase in ['PassA','PassB'] for p in (PROJECT/'experiments/outputs'/args.run_id/phase).glob('*.json*')},
                'supporting_inputs':{p.relative_to(PROJECT).as_posix():fingerprint(p) for p in supporting if p.is_file()},
                'outputs':{p.relative_to(root).as_posix():fingerprint(p) for p in outputs},'uses_report_or_zip_images':False,'reoptimizes':False}
    evidence=root/'data/redraw_evidence'/args.run_id;evidence.mkdir(parents=True,exist_ok=True)
    (evidence/f'{kind}_provenance.json').write_text(json.dumps(provenance,ensure_ascii=False,indent=2),encoding='utf-8')

