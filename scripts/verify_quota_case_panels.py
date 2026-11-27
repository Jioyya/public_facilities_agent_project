"""Verify plotted candidate and city-selection point sets against archived inputs."""
import csv
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
RUN=ROOT/'outputs/experiments/quota-citywide-20261126'
OUT=ROOT/'outputs/第六章_限额实验修订工作稿/典型街道四联图'
def lines(p):
    with p.open(encoding='utf-8-sig') as f:return [json.loads(x) for x in f if x.strip()]
def pts(rows):return {(round(float(p['lon']),6),round(float(p['lat']),6)) for p in rows}
def main():
    a=lines(RUN/'PassA/results.jsonl');b=lines(RUN/'PassB/results.jsonl');report=[]
    for folder in sorted(x for x in OUT.iterdir() if x.is_dir()):
        cfg=json.loads((folder/'map_config.json').read_text(encoding='utf-8')); street=cfg['街道'];facility=cfg['设施']
        with (folder/'points.csv').open(encoding='utf-8-sig',newline='') as f: rows=list(csv.DictReader(f))
        for code in ('A2','R0','R1','R2'):
            if code=='A2':
                r=next(x for x in b if x['street_name']==street and x['facility_type']==facility and x.get('arm')=='A2')
                selected=json.loads(r.get('selected_json') or '[]') if r.get('status')=='ok' else []
            else:
                r=next((x for x in a if x['street_name']==street and x['facility_type']==facility and x.get('round_id')==code),{})
                selected=r.get('selected',[]) if r.get('method')!='scale_sufficient_no_build' else []
            actual={(round(float(x['经度']),6),round(float(x['纬度']),6)) for x in rows if x['方案']==code}
            report.append({'街道':street,'设施':facility,'方案':code,'归档点数':len(selected),'图示点数':len(actual),'点集一致':int(actual==pts(selected))})
        city=json.loads((RUN/f'citywide-selection-A3-{facility}.json').read_text(encoding='utf-8-sig'))
        expected=pts([x for x in city['selected'] if x['street_name']==street])
        shown={(round(float(x['经度']),6),round(float(x['纬度']),6)) for x in rows if x['市级入选']=='1'}
        report.append({'街道':street,'设施':facility,'方案':'市级入选','归档点数':len(expected),'图示点数':len(shown),'点集一致':int(expected==shown)})
    with (OUT/'点位核验.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=report[0]);w.writeheader();w.writerows(report)
    failures=[r for r in report if not r['点集一致']]
    print('检查',len(report),'项，失败',len(failures));
    if failures:raise SystemExit(str(failures))
if __name__=='__main__':main()
