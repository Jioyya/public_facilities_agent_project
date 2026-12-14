"""Report configured model tasks and the evidence actually retained in each audit."""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / 'outputs/experiments/quota-citywide-20261126/PassA'
OUT = ROOT / 'outputs/chapter6_freeze/model_task_evidence.csv'

def readlines(p):
    with p.open(encoding='utf-8-sig') as f: return [json.loads(x) for x in f if x.strip()]

def main():
    manifest=json.loads((RUN/'manifest.json').read_text(encoding='utf-8-sig'))
    audits={(r['street_name'],r['facility_type']):r for r in readlines(RUN/'audit.jsonl')}
    statuses={(r['street_name'],r['facility_type']):r for r in readlines(RUN/'status.jsonl')}
    records=[]
    for task in manifest['llm_streets']:
        street,facility=task.split('|',1); a=audits.get((street,facility),{}).get('audit',{})
        markers=[x for x in a.get('rule_audit',[]) if x.get('metric')=='llm_proposals']
        accepted=sum(len(x.get('value') or []) for x in markers)
        events=[e for role in (a.get('value_agent_reasoning') or []) for e in role.get('events',[])]
        s=statuses.get((street,facility),{})
        records.append({'街道':street,'设施':facility,'配置模式':manifest['llm_mode'],'配置模型':manifest['llm_model'],
                        '任务完成':s.get('completed'), '循环状态':s.get('stage_status',{}).get('loop'),
                        '价值主体记录数':len(a.get('value_agent_reasoning') or []),
                        '记录工具事件数':sum(e.get('phase')=='tool' for e in events),
                        '采纳提案数':accepted,'提案审计标识数':len(markers),
                        '证据边界':'采纳提案或主体事件是执行过程记录；归档不含独立请求响应或token日志'})
    OUT.parent.mkdir(parents=True,exist_ok=True)
    with OUT.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=records[0]);w.writeheader();w.writerows(records)
    print('configured',len(records),'completed',sum(bool(x['任务完成']) for x in records),'accepted markers',sum(x['提案审计标识数']>0 for x in records))

if __name__=='__main__':main()
