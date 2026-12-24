"""为桌面应用生成多分辨率图标。"""
from PIL import Image,ImageDraw
from pathlib import Path
f=8
img=Image.new('RGBA',(64*f,64*f))
pen=ImageDraw.Draw(img)
pen.rounded_rectangle((0,0,64*f-1,64*f-1),16*f,fill='#124b50')
def line(pts,color):
    pen.line([(x*f,y*f) for x,y in pts],fill=color,width=4*f,joint='curve')
    for x,y in pts:pen.ellipse(((x-2)*f,(y-2)*f,(x+2)*f,(y+2)*f),fill=color)
line([(17,19),(32,10),(50,21),(32,32),(14,43),(32,54),(46,45)],'#e1fff2')
line([(14,26),(32,36),(50,43)],'#53d8bc')
line([(32,10),(32,22)],'#87ead0')
for x,y in [(50,43),(14,23)]:
    pen.ellipse(((x-5)*f,(y-5)*f,(x+5)*f,(y+5)*f),fill='#ffdb96')
img.save(Path(__file__).with_name('BondDesk.ico'),sizes=[(x,x) for x in [16,24,32,48,64,128,256]])

