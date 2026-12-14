"""Reconcile frozen diagnosis and archived street task outcomes."""
import csv
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / 'outputs/experiments/quota-citywide-20261126'
OUT = ROOT / 'outputs/chapter6_freeze/street_reconciliation.csv'

def lines(p):
    with p.open(encoding='utf-8-sig') as f: return [json.loads(x) for x in f if x.strip()]

def main():
    b = {(x['facility_type'],x['street_name']):x for x in lines(RUN/'PassB/results.jsonl') if x.get('arm')=='A2'}
    audit = {(x['facility_type'],x['street_name']):x for x in lines(RUN/'PassA/audit.jsonl')}
    records=[]
    for facility, directory in [('小学','primary'),('基层医疗卫生机构','medical')]:
        diagnosis=json.loads((ROOT/'outputs/chapter6_quota'/directory/'diagnosis_recomputed.json').read_text(encoding='utf-8-sig'))
        for d in diagnosis:
            key=(facility,d['street_name']); task=b.get(key,{}); ar=audit.get(key,{}); gate=ar.get('audit',{}).get('policy_gate',{})
            population=d.get('total_pop'); count=d.get('facility_count')
            k=max(0,min(3,math.ceil(max(0,population*.065-count*1080)/1080))) if facility=='小学' and population is not None and count is not None else ''
            records.append({'设施':facility,'街道':d['street_name'],'人口':population,'街道设施数':count,'诊断覆盖率':d.get('coverage_rate'),
                            '核算上限':k,'A2状态':task.get('status','无记录'),'A2记录说明':task.get('note',''),
                            'PassA审计存在':int(bool(ar)),'审计上限':gate.get('ks',''),'审计池状态':gate.get('in_pool','')})
    OUT.parent.mkdir(parents=True,exist_ok=True)
    with OUT.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=records[0]);w.writeheader();w.writerows(records)
    print('rows',len(records),'A2 missing',sum(r['A2状态']=='无记录' for r in records),'PassA audit absent',sum(not r['PassA审计存在'] for r in records))

if __name__=='__main__': main()
