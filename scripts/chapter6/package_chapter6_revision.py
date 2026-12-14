"""Collect the working chapter, frozen evidence and provenance without changing source runs."""
import hashlib
import json
import shutil
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
DEST=ROOT/'outputs/第六章_限额实验修订工作稿'
def main():
    groups={'核验底表':ROOT/'outputs/chapter6_freeze', '既有小学底表':ROOT/'outputs/chapter6_quota/primary', '既有医疗底表':ROOT/'outputs/chapter6_quota/medical'}
    manifest=[]
    for folder,source in groups.items():
        target=DEST/folder; target.mkdir(parents=True,exist_ok=True)
        for p in source.iterdir():
            if p.is_file() and p.suffix.lower() in ('.csv','.json'):
                shutil.copy2(p,target/p.name)
                manifest.append({'来源':str(p.relative_to(ROOT)),'交付':str((target/p.name).relative_to(ROOT)),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
    for label,source in [('本轮核验图',ROOT/'outputs/chapter6_freeze/figures'),('实验批次图',ROOT/'outputs/experiments/quota-citywide-20261126/figures'),('小学图',ROOT/'outputs/chapter6_quota/primary'),('医疗图',ROOT/'outputs/chapter6_quota/medical')]:
        target=DEST/'图件'/label
        target.mkdir(parents=True,exist_ok=True)
        for p in source.iterdir():
            if p.is_file() and p.suffix.lower() in ('.png','.pdf'):
                shutil.copy2(p,target/p.name)
                manifest.append({'来源':str(p.relative_to(ROOT)),'交付':str((target/p.name).relative_to(ROOT)),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
    (DEST/'来源清单.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print('packaged',len(manifest),'files')
if __name__=='__main__': main()
