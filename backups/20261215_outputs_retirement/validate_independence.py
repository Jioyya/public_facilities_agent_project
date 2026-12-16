"""Actual representative validation with both legacy output folders unavailable."""
from pathlib import Path
import json
import os
import subprocess
import sys
import time

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
PYTHON=Path(r'C:\Users\qiaoy\AppData\Local\Programs\Python\Python313\python.exe')
REPORT=HERE/'隔离验证结果.json'
results=[]

BOOT=r'''
from pathlib import Path
import sys,os,runpy,json,ast,copy
root=Path(sys.argv[1]).resolve()
blocked=[root/'outputs',root/'final_outputs',root/'outputs__隔离验证_20261215',root/'final_outputs__隔离验证_20261215']
def audit(event,args):
    if event in ('open','os.listdir','os.scandir') and args and isinstance(args[0],(str,bytes,os.PathLike)):
        p=Path(os.fsdecode(args[0])).absolute()
        for target in blocked:
            if p==target or target in p.parents:raise RuntimeError('LEGACY_OUTPUT_ACCESS_BLOCKED')
sys.addaudithook(audit)
sys.path.insert(0,str(root));sys.dont_write_bytecode=True
mode=sys.argv[2]
if mode=='script':
    script=root/sys.argv[3];sys.argv=[str(script),*sys.argv[4:]]
    runpy.run_path(str(script),run_name='__main__')
else:
    phase=sys.argv[3];run_id='independence-20261215'
    src=next((root/'experiments').glob('*_Pass'+phase+'_*py'))
    tree=ast.parse(src.read_text(encoding='utf8'))
    batch=None
    for node in tree.body:
        if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='BATCH' for t in node.targets):batch=json.loads(ast.literal_eval(node.value.args[0]))
    assert batch is not None
    batch=copy.deepcopy(batch);m=batch['manifest'];m['street_names']=['关东街道'];m['streets']=1;m['types']=['小学'];m['planned_combos']=1
    if phase=='A':m['llm_streets']=['关东街道|小学']
    # This is a separately labelled validation subset, not the citywide formal batch.
    sys.path.insert(0,str(root/'experiments'))
    from _batch_runner import launch
    sys.argv=[str(src),'--run-id',run_id]
    launch(batch)
'''

def run(name,mode,args,timeout=600):
    log=HERE/(name+'.log')
    print('START',name,flush=True)
    t=time.monotonic();rc=None;error=None
    env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','PYTHONUTF8':'1',
         'SYNPLAN_OUTPUT_DIR':str(ROOT/'experiments/outputs/_validation_runtime')}
    try:
        with log.open('w',encoding='utf8') as f:
            rc=subprocess.run([str(PYTHON),'-X','utf8','-B','-c',BOOT,str(ROOT),mode,*args],cwd=ROOT,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=timeout).returncode
    except subprocess.TimeoutExpired:error='timeout'
    legacy_created=[n for n in ['outputs','final_outputs'] if (ROOT/n).exists()]
    item={'name':name,'exit_code':rc,'error':error,'seconds':round(time.monotonic()-t,2),'log':str(log),'legacy_paths_recreated':legacy_created,'passed':rc==0 and not error and not legacy_created}
    results.append(item);REPORT.write_text(json.dumps({'tests':results,'all_passed':all(x['passed'] for x in results),'scope':'代表性真实执行，非全市全量重跑；原始目录被移开且Python读取被拦截'},ensure_ascii=False,indent=2),encoding='utf8')
    print('DONE',name,'PASS' if item['passed'] else 'FAIL',item['seconds'],flush=True)
    if not item['passed']:raise RuntimeError('VALIDATION_FAILED:'+name)

def main():
    assert not (ROOT/'outputs').exists() and not (ROOT/'final_outputs').exists()
    for folder in ['outputs__隔离验证_20261215','final_outputs__隔离验证_20261215']:assert (ROOT/folder).is_dir()
    # Offline statistics and graphics, then database-backed map rendering.
    for stem in ['08_配对统计与点位流转底表','09_LLM配置与提案审计表','10_对照可比性核验表','11_市级和轮次汇总图','16_配对差分布重绘','17_任务规模与轮次统计图','18_实验与规则路径示意图','19_四维诊断组图','20_全市地图对照组图','22_输入文件指纹与清单','12_全市拟建点位地图']:
        run(stem,'script',['results/draw/'+stem+'.py'])
    run('15_粮道街医疗实际地图','script',['results/draw/15_单街道点位轨迹图.py','--case','粮道街街道','--facility','基层医疗卫生机构'])
    run('实验_PassB_关东小学_正式搜索参数','subset',['B'])
    run('实验_PassA_关东小学_LLM协商反馈','subset',['A'],timeout=900)
    # Verify real records and published images exist, not just command return codes.
    for phase in ['PassB','PassA']:
        folder=ROOT/'experiments/outputs/independence-20261215'/phase
        states=[json.loads(s) for s in (folder/'status.jsonl').read_text(encoding='utf8').splitlines() if s.strip()]
        assert len(states)==1 and states[0]['completed'] is True
        rows=[json.loads(s) for s in (folder/'results.jsonl').read_text(encoding='utf8').splitlines() if s.strip()]
        assert rows
        if phase=='PassA':
            assert {'R0','R1','R2'}<={x.get('round_id') for x in rows}
            assert any(x.get('final_selection') for x in rows)
        else:assert {'A0','A1','A2'}<={x.get('arm') for x in rows}
    png=list((ROOT/'results/fig/quota-citywide-20261126/重绘与重算').rglob('*.png'))
    csv=list((ROOT/'results/tab/quota-citywide-20261126/重绘与重算').rglob('*.csv'))
    assert png and csv
    report=json.loads(REPORT.read_text(encoding='utf8'));report.update({'output_artifacts_verified':True,'png_count':len(png),'csv_count':len(csv),'legacy_folders_unavailable':True})
    REPORT.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print('ALL_VALIDATIONS_PASSED',len(results),'PNG',len(png),'CSV',len(csv),flush=True)

if __name__=='__main__':main()
