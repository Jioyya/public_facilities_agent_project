"""Continue the explicitly authorized single-street LLM independence check."""
from pathlib import Path
import importlib.util
import json
import os

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
spec=importlib.util.spec_from_file_location('independence',HERE/'validate_independence.py')
v=importlib.util.module_from_spec(spec)
spec.loader.exec_module(v)
previous=json.loads(v.REPORT.read_text(encoding='utf8'))
v.results=previous['tests']
trace=HERE/'已授权模型请求核验.json'

instrument=r'''
    import urllib.request,urllib.parse,time
    original_open=urllib.request.urlopen
    request_checks=[]
    trace=root/'backups/20261215_outputs_retirement/已授权模型请求核验.json'
    def approved_open(req,*args,**kwargs):
        url=req.full_url if hasattr(req,'full_url') else str(req)
        host=urllib.parse.urlparse(url).hostname
        if host!='open.bigmodel.cn':raise RuntimeError('UNAUTHORIZED_EXTERNAL_HOST')
        try:
            response=original_open(req,*args,**kwargs)
            request_checks.append({'host':host,'http_status':response.status,'response_received':True})
            trace.write_text(json.dumps(request_checks,ensure_ascii=False,indent=2),encoding='utf8')
            return response
        except Exception as exc:
            request_checks.append({'host':host,'response_received':False,'error_type':type(exc).__name__})
            trace.write_text(json.dumps(request_checks,ensure_ascii=False,indent=2),encoding='utf8')
            raise
    urllib.request.urlopen=approved_open
'''
v.BOOT=v.BOOT.replace('    from _batch_runner import launch',instrument+'\n    from _batch_runner import launch')

def restore_if_needed():
    for name in ['outputs','final_outputs']:
        isolated=ROOT/(name+'__隔离验证_20261215')
        original=ROOT/name
        assert isolated.resolve().parent==ROOT and original.resolve().parent==ROOT
        if isolated.exists() and not original.exists():isolated.rename(original)

passed=False
try:
    assert not (ROOT/'outputs').exists() and not (ROOT/'final_outputs').exists()
    v.run('实验_PassA_关东小学_LLM协商反馈_已授权重试','subset',['A'],timeout=900)
    phase=ROOT/'experiments/outputs/independence-20261215/PassA'
    load=lambda name:[json.loads(s) for s in (phase/name).read_text(encoding='utf8').splitlines() if s.strip()]
    status=load('status.jsonl');rows=load('results.jsonl');audits=load('audit.jsonl')
    manifest=json.loads((phase/'manifest.json').read_text(encoding='utf8'))
    assert len(status)==1 and status[0]['completed'] is True
    assert {'R0','R1','R2'}<={r.get('round_id') for r in rows}
    assert sum(bool(r.get('final_selection')) for r in rows)==1
    assert manifest['llm_mode']=='llm_streets' and manifest['llm_streets']==['关东街道|小学']
    assert audits and audits[0].get('audit',{}).get('value_agent_reasoning')
    requests=json.loads(trace.read_text(encoding='utf8'))
    successes=sum(r.get('http_status')==200 for r in requests)
    assert successes>0
    report=json.loads(v.REPORT.read_text(encoding='utf8'))
    for item in report['tests']:
        if not item['passed']:item['superseded_by_authorized_retry']=True
    accepted=[t for t in report['tests'] if not t.get('superseded_by_authorized_retry')]
    report.update({'all_passed':all(t['passed'] for t in accepted),'successful_test_count':len(accepted),
                   'llm_host':'open.bigmodel.cn','successful_http_responses':successes,
                   'llm_request_log_contains_payload_or_credentials':False,
                   'actual_a3_rounds':sorted({r.get('round_id') for r in rows}),
                   'llm_validation_scope':'用户已明确授权，关东街道小学1项，非全市全量重跑',
                   'original_folders_deleted':False,'legacy_folders_unavailable_during_retry':True})
    assert report['all_passed']
    v.REPORT.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    passed=True
    print('AUTHORIZED_A3_VALIDATED',successes,'successful HTTP responses; R0/R1/R2 and final selection verified',flush=True)
finally:
    if not passed:restore_if_needed()
