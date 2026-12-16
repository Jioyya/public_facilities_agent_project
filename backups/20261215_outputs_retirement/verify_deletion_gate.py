"""Verify successful isolation checks and both compressed backups before deletion."""
from pathlib import Path
import hashlib
import json
import zipfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
report=json.loads((HERE/'隔离验证结果.json').read_text(encoding='utf8'))
assert report.get('all_passed') is True
assert report.get('successful_http_responses',0)>0
assert report.get('actual_a3_rounds')==['R0','R1','R2']
assert report.get('legacy_folders_unavailable_during_retry') is True
backup=json.loads((HERE/'备份核验.json').read_text(encoding='utf8'))

def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for data in iter(lambda:f.read(4194304),b''):h.update(data)
    return h.hexdigest()

checks=[]
for row in backup:
    name=row['folder'];archive=HERE/(name+'.zip');isolated=ROOT/(name+'__隔离验证_20261215')
    assert name in ['outputs','final_outputs']
    assert isolated.resolve().parent==ROOT and not isolated.is_symlink()
    assert not (ROOT/name).exists()
    assert sha(archive)==row['zip_sha256']
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        members=json.loads(z.read('_backup_manifest.json'))
        for entry in members:
            relative=Path(entry['entry']).relative_to(name)
            p=isolated/relative
            assert p.resolve().is_relative_to(isolated.resolve())
            assert sha(p)==entry['sha256']
        assert len([p for p in isolated.rglob('*') if p.is_file()])==len(members)
    checks.append({'folder':name,'files':len(members),'archive_sha256':row['zip_sha256'],'isolated_matches_archive':True})
assert len(checks)==2
(HERE/'删除前核验.json').write_text(json.dumps({'can_delete':True,'checks':checks,'validation_report':'隔离验证结果.json','scope':'只删除两个已隔离原目录，保留压缩包、新实验输出与图表'},ensure_ascii=False,indent=2),encoding='utf8')
print('DELETION_GATE_PASSED',json.dumps(checks,ensure_ascii=False))
