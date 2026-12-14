"""Check recorded fields relevant to A2/R0 comparability, retaining unknowns."""
import csv
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
RUN=ROOT/'outputs/experiments/quota-citywide-20261126'
OUT=ROOT/'outputs/chapter6_freeze/comparability.csv'
def lines(p):
    with p.open(encoding='utf-8-sig') as f:return [json.loads(x) for x in f if x.strip()]
def main():
    b={(x['facility_type'],x['street_name']):x for x in lines(RUN/'PassB/results.jsonl') if x.get('arm')=='A2' and x.get('status')=='ok'}
    a={(x['facility_type'],x['street_name']):x for x in lines(RUN/'PassA/results.jsonl') if x.get('round_id')=='R0' and x.get('status')=='ok' and x.get('method')!='scale_sufficient_no_build'}
    audit={(x['facility_type'],x['street_name']):x.get('audit',{}) for x in lines(RUN/'PassA/audit.jsonl')}
    records=[]
    for key in sorted(a.keys() & b.keys()):
        x,y=b[key],a[key]; bx=json.loads(x.get('audit_json') or '{}'); ay=audit.get(key,{})
        n0=bx.get('candidate_pool'); n1=y.get('n_candidates'); cap0=bx.get('street_cap'); cap1=ay.get('street_cap')
        records.append({'设施':key[0],'街道':key[1],'A2候选数':n0,'R0候选数':n1,'候选数相同':int(n0==n1) if n0 is not None and n1 is not None else '',
                        'A2街道上限':cap0,'A3街道上限':cap1,'上限相同':int(cap0==cap1) if cap0 is not None and cap1 is not None else '',
                        'A2计算口径':bx.get('metric_basis'),'A3计算口径':ay.get('metric_basis'),
                        'A2方法':x.get('method'),'R0方法':y.get('method'),
                        '候选身份核验':'归档仅保存池数量与选中点，不能由数量证明候选池相同'})
    with OUT.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=records[0]);w.writeheader();w.writerows(records)
    print('pairs',len(records),'candidate count matches',sum(x['候选数相同']==1 for x in records),'cap matches',sum(x['上限相同']==1 for x in records))
if __name__=='__main__':main()
