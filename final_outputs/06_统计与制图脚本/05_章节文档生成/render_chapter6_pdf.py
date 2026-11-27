"""Rasterize the chapter PDF for visual inspection using PyMuPDF."""
from pathlib import Path
import pymupdf
from PIL import Image, ImageDraw

ROOT=Path(__file__).resolve().parents[1]
out=ROOT/'outputs/第六章_限额实验修订工作稿/render3'
pdf=next(out.glob('*.pdf'))
doc=pymupdf.open(pdf)
sheet=Image.new('RGB',(1000,((len(doc)+3)//4)*370),'white')
for i,page in enumerate(doc):
    path=out/f'page-{i+1:02}.png'
    page.get_pixmap(matrix=pymupdf.Matrix(1.4,1.4),alpha=False).save(path)
    im=Image.open(path).convert('RGB'); im.thumbnail((240,340))
    sheet.paste(im,((i%4)*250,(i//4)*370))
    ImageDraw.Draw(sheet).text(((i%4)*250+5,(i//4)*370+342),str(i+1),fill='black')
sheet.save(out/'contact.png')
print('pages',len(doc))
