"""Record retirement only after the two old folders have actually been deleted."""
from pathlib import Path
import json
import zipfile
from datetime import datetime

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
for name in ['outputs','final_outputs']:
    assert not (ROOT/name).exists()
    assert not (ROOT/(name+'__隔离验证_20261215')).exists()
gate=json.loads((HERE/'删除前核验.json').read_text(encoding='utf8'))
assert gate['can_delete']
p=HERE/'隔离验证结果.json'
report=json.loads(p.read_text(encoding='utf8'))
assert report['all_passed'] and report['successful_http_responses']>0
report.update({'original_folders_deleted':True,'original_folders_restored':False,
               'deleted_at':datetime.now().astimezone().isoformat(),
               'backups_retained':['outputs.zip','final_outputs.zip']})
p.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')

archives={}
for name in ['outputs','final_outputs']:
    with zipfile.ZipFile(HERE/(name+'.zip')) as z:
        archives[name]={r['entry']:r for r in json.loads(z.read('_backup_manifest.json'))}
p=ROOT/'results/data/图表来源清单.json'
items=json.loads(p.read_text(encoding='utf8'))
for item in items:
    source=item['source'].replace('\\','/')
    name=source.split('/')[0]
    if name in archives:
        assert source in archives[name] and archives[name][source]['sha256']==item['sha256'],source
        item['source_archive']={'archive':'backups/20261215_outputs_retirement/'+name+'.zip',
                                'entry':source,'sha256':item['sha256']}
        item['source_status']='原目录已压缩退役；source保留历史路径，副本校验对应source_archive；执行不读取旧目录'
p.write_text(json.dumps(items,ensure_ascii=False,indent=2),encoding='utf8')

note='''## 2026-12-15旧目录隔离验证与退役

原project/outputs与project/final_outputs均已删除，压缩备份保存在project/backups/20261215_outputs_retirement/outputs.zip与final_outputs.zip。两个压缩包通过CRC及逐文件SHA256检查，删除前再次核对隔离原目录与备份完全一致。

两个旧目录被移开且读取被拦截时，先完成13项实际验证（统计、图件、全市布局、粮道街医疗地图及关东小学A0—A2）。经用户明确授权，再将关东小学所需上下文发送到已配置的open.bigmodel.cn，A3实际执行完成，R0/R1/R2及唯一终选记录通过检查。共14项有效代表性验证通过；先前网络受限失败记录保留并标记为被已授权重试替代。模型核验日志仅记录主机、HTTP状态和响应情况，不保存密钥或请求正文。

这不是172街道×两类设施的全量重跑，也不表示当前外部模型必然复现历史数字。用于验证的单任务输出单独保存在experiments/outputs/independence-20261215，不能混入正式批次。

新入口已修复导入配置前的输出路径初始化，避免重新创建旧outputs。请使用experiments下的批次入口及results/draw编号入口；原scripts中固定读旧路径的旧命令不在本次新入口验证范围，需要追溯时从压缩包恢复到独立目录。

来源记录中的旧outputs/final_outputs路径仅是生成时来源，已在results/data/图表来源清单.json中补充对应压缩包成员与SHA256。新图表执行从experiments/outputs与results归档副本读取，不回读被删除的目录。验证日志与删除证据见backups/20261215_outputs_retirement/隔离验证结果.json及删除前核验.json。
'''
for name in ['experiments/README.md','results/README.md']:
    p=ROOT/name;s=p.read_text(encoding='utf8')
    marker='## 2026-12-15旧目录隔离验证'
    if marker in s:s=s[:s.index(marker)].rstrip()+'\n\n'
    p.write_text(s+note,encoding='utf8')
p=ROOT/'experiments/outputs/independence-20261215/README.md'
p.write_text('''# 目录独立性验证子集

仅用于2026-12-15旧目录隔离验证，不是正式全市结果。范围为关东街道小学1项任务，使用正式搜索参数。

- PassB：A0、A1、A2真实执行通过。
- PassA：经明确授权连接open.bigmodel.cn后真实执行通过，包含R0/R1/R2与唯一终选记录。
- PassA_failed_network：保留首次网络受限的失败记录，仅供追溯，不纳入成功结果。

两个旧目录均已压缩备份并在验证通过后删除。完整证据位于project/backups/20261215_outputs_retirement。
''',encoding='utf8')
p=ROOT/'README.md';s=p.read_text(encoding='utf8')
s+='\n## 2026-12-15输出目录整理\n\n正式实验入口与原始结果见experiments/README.md，制图制表入口见results/README.md。旧outputs与final_outputs经压缩备份、真实隔离验证后已删除，备份与证据保存在backups/20261215_outputs_retirement。优先使用新入口；旧脚本的固定旧路径不会自动恢复。\n';p.write_text(s,encoding='utf8')
(HERE/'处理说明.md').write_text(note,encoding='utf8')
print('RETIREMENT_RECORDED; source archive mappings:',len(items))
