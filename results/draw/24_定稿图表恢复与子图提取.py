"""Rebuild deliverables using native redraws plus explicit archival recipes.

Seven maps and their panels use entries 25/26 with formal experimental records.
Other historical assets use explicitly marked archive/extraction recipes.
"""
from pathlib import Path
import argparse
import csv
import hashlib
import io
import json
import subprocess
import sys
import zipfile
from PIL import Image

BASE=Path(__file__).resolve().parents[1]
PROJECT=BASE.parent

def digest(payload):
    return hashlib.sha256(payload).hexdigest()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-root',type=Path,default=BASE,
                        help='Results root, or an empty directory for independent verification')
    parser.add_argument('--dry-run',action='store_true')
    args=parser.parse_args()
    target=args.output_root.resolve()
    target.relative_to(PROJECT.resolve())
    with (BASE/'data/图表恢复与子图提取清单.csv').open(encoding='utf-8-sig',newline='') as stream:
        recipes=list(csv.DictReader(stream))
    if args.dry_run:
        print(json.dumps({'outputs':len(recipes),'root':str(target),
                          'meaning':'25/26 data-driven redraws for seven maps; explicit archive/extraction recipes for other assets'},ensure_ascii=False))
        return
    archives={}
    try:
        entries=sorted({item['entry'] for item in recipes if item['mode']=='正式批次数据重绘'})
        for entry in entries:
            subprocess.run([sys.executable,'-X','utf8','-B',str(BASE/'draw'/entry),'--output-root',str(target)],check=True)
        for item in recipes:
            if item['mode']=='正式批次数据重绘':
                out=target/item['output']
                if not out.is_file() or digest(out.read_bytes())!=item['sha256']:
                    raise ValueError('Redrawn output differs from verified recipe: '+item['output'])
                continue
            archive=(PROJECT/item['archive']).resolve()
            archive.relative_to(PROJECT.resolve())
            if archive not in archives:archives[archive]=zipfile.ZipFile(archive)
            payload=archives[archive].read(item['member'])
            if digest(payload)!=item['input_sha256']:raise ValueError('Input fingerprint mismatch: '+item['member'])
            if item['mode']=='定稿图子图提取':
                source=Image.open(io.BytesIO(payload)).convert('RGB')
                image=source.crop(tuple(map(int,item['bbox'].split(','))))
                buffer=io.BytesIO();image.save(buffer,format='PNG');payload=buffer.getvalue()
            elif item['mode']!='归档结果恢复':raise ValueError('Unknown recipe type')
            if digest(payload)!=item['sha256']:raise ValueError('Output fingerprint mismatch: '+item['output'])
            out=(target/item['output']).resolve()
            out.relative_to(target)
            if Path(item['output']).parts[0] not in ['fig','tab']:raise ValueError('Invalid output category')
            out.parent.mkdir(parents=True,exist_ok=True)
            out.write_bytes(payload)
        print(json.dumps({'outputs':len(recipes),'root':str(target),'all_hashes_verified':True,
                          'native_redraw_entries':entries,'reoptimizes':False},ensure_ascii=False))
    finally:
        for archive in archives.values():archive.close()

if __name__=='__main__':
    main()
