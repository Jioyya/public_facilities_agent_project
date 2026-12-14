"""Assemble archived dimension maps without changing their data or legends."""
from pathlib import Path
from PIL import Image
Image.init()
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'outputs/chapter6_freeze/figures'; OUT.mkdir(parents=True,exist_ok=True)
for group in ('primary','medical'):
    src=ROOT/'outputs/chapter6_quota'/group
    names=['map_city_bottomline.png','map_city_scale.png','map_city_access.png','map_city_quality.png']
    images=[Image.open(src/n).convert('RGB') for n in names]
    w,h=images[0].size
    canvas=Image.new('RGB',(w*2,h*2),'white')
    for i,im in enumerate(images): canvas.paste(im,((i%2)*w,(i//2)*h))
    canvas.save(OUT/f'F07_{group}.png')
    canvas.save(OUT/f'F07_{group}.pdf',resolution=220)
