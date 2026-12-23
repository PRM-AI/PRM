import math,struct,zlib,random,glob
from PIL import Image,ImageDraw,ImageFont,ImageFilter,ImageChops
S=2
def F(sz,w,f='noto.ttf'):
    x=ImageFont.truetype('/tmp/s/'+f,sz); x.set_variation_by_axes([w]); return x
out=[]
def add(name,im,ox=0,oy=0): out.append((name,im.convert('RGBA'),ox,oy))      # ox,oy = position in 960x540 units
def layer(fn):                                                                # draw on a 2x canvas, crop to content
    im=Image.new('RGBA',(1920,1080),(255,255,255,0)); fn(ImageDraw.Draw(im),im); b=im.getchannel('A').getbbox(); b=(b[0]&~1,b[1]&~1,b[2],b[3]); return im.crop(b),b[0]/S,b[1]/S
ic=Image.open(glob.glob('/mnt/project-files/resource-monitor/PRM徽章*/银河旋转图标_128px.webp')[0]).convert('RGBA').resize((100,100),Image.LANCZOS)
def title(d,im):
    im.paste(ic,(80,914)); d.text((201,963),'PRM',font=F(57,700,'orb.ttf'),fill='white',anchor='ls'); d.text((202,1006),'电脑资源监视器',font=F(28,400),fill=(205,214,235,255),anchor='ls')
im,x,y=layer(title); add('title',im,x,y)
G=[('spring','新春快乐',(255,214,120)),('lantern','元宵节快乐',(255,206,120)),('dragon','端午安康',(196,240,150)),('qixi','七夕快乐',(226,190,255)),('moon','中秋快乐',(255,226,150)),('newyear','元旦快乐',(255,220,140)),('valentine','情人节快乐',(255,182,206)),('labour','劳动节快乐',(255,214,120)),('national','国庆快乐',(255,214,90)),('halloween','万圣节快乐',(255,176,84)),('xmas','圣诞快乐',(255,206,110))]
for k,t,c in G:
    im,x,y=layer(lambda d,_:d.text((375,961),t,font=F(33,500),fill=(*c,255),anchor='ls')); add('g_'+k,im,x,y)
for i,t in enumerate(['正在启动','正在解压组件','加载程序模块','启动采集服务','创建界面窗口','加载界面','准备就绪']):
    im,x,y=layer(lambda d,_:d.text((1839,1006),t,font=F(27,400),fill=(190,202,228,255) if i<6 else (120,240,180,255),anchor='rs')); add(f's{i}',im,x,y)
fo=F(39,600,'orb.ttf')
for c in '0123456789%':
    w=int(fo.getlength('0' if c!='%' else '%'))+2; im=Image.new('RGBA',(w,44),(255,255,255,0)); ImageDraw.Draw(im).text((w/2,38),c,font=fo,fill='white',anchor='ms'); add('d'+c,im)
# ---- particle sprites, supersampled 4x
def spr(name,w,h,fn,blur=0,glow=None):
    k=4; im=Image.new('RGBA',(w*k,h*k),(255,255,255,0)); fn(ImageDraw.Draw(im),w*k,h*k,im)
    if glow:
        a=im.getchannel('A').filter(ImageFilter.GaussianBlur(glow[1]*k)); g=Image.new('RGBA',im.size,(*glow[0],0)); g.putalpha(a.point(lambda v:int(v*glow[2]))); g.alpha_composite(im); im=g
    im=im.resize((w,h),Image.LANCZOS); add(name,im)
def rad(col,p=2.0):
    def f(d,w,h,im):
        for i in range(60,0,-1):
            r=i/60; a=int(255*(1-r)**p); d.ellipse((w/2-r*w/2,h/2-r*h/2,w/2+r*w/2,h/2+r*h/2),fill=(*col,a))
    return f
spr('snow',32,32,rad((248,251,255),1.1)); spr('dot',24,24,rad((255,255,255),2.2))
def lantern(d,w,h,im):
    for i in range(40):
        t=i/39; y=h*(.16+.58*t); hw=w*(.20+.12*math.sin(math.pi*min(1,t*.62+.18))); d.rectangle((w/2-hw,y,w/2+hw,y+h*.02),fill=(255,int(120+110*t),int(40+90*t),255))
    d.ellipse((w*.3,h*.1,w*.7,h*.24),fill=(255,128,46,255)); d.rectangle((w*.36,h*.74,w*.64,h*.775),fill=(150,58,16,255)); d.ellipse((w*.43,h*.66,w*.57,h*.8),fill=(255,250,205,255))
spr('lantern',72,96,lantern,glow=((255,140,40),7,.75))
def leaf(d,w,h,im):
    P=[(w*(.06+.88*t),h*(.5-.2*math.sin(math.pi*t)**.8)) for t in [i/40 for i in range(41)]]; Q=[(w*(.06+.88*t),h*(.5+.2*math.sin(math.pi*t)**.8)) for t in [i/40 for i in range(40,-1,-1)]]
    d.polygon(P+[(w*.94,h*.5)],fill=(126,196,84,255)); d.polygon([(w*.06,h*.5)]+Q,fill=(78,150,60,255)); d.line((w*.06,h*.5,w*.94,h*.5),fill=(200,236,150,255),width=int(h*.025))
spr('leaf',72,40,leaf)
def star(d,w,h,im):
    P=[]
    for i in range(8): r=(.48 if i%2==0 else .085)*w; a=i*math.pi/4; P.append((w/2+r*math.sin(a),h/2-r*math.cos(a)))
    d.polygon(P,fill=(255,246,214,255))
spr('star',48,48,star,glow=((255,226,160),4,.8))
def heart(d,w,h,im):
    P=[]
    for i in range(80): t=2*math.pi*i/80; P.append((w/2+w*.026*16*math.sin(t)**3,h*.47-h*.026*(13*math.cos(t)-5*math.cos(2*t)-2*math.cos(3*t)-math.cos(4*t))))
    d.polygon(P,fill=(255,98,146,255)); d.ellipse((w*.24,h*.22,w*.42,h*.36),fill=(255,176,204,255))
spr('heart',48,48,heart,glow=((255,90,150),3,.6))
def conf(d,w,h,im): d.rounded_rectangle((w*.1,h*.2,w*.9,h*.8),h*.12,fill=(255,255,255,255))
spr('conf',22,16,conf)
def bat(d,w,h,im):
    L=[(.5,.36),(.46,.26),(.44,.36),(.36,.34),(.2,.14),(.02,.3),(.12,.4),(.16,.58),(.27,.5),(.34,.66),(.42,.6),(.5,.8)]
    P=[(x*w,y*h) for x,y in L]+[((1-x)*w,y*h) for x,y in L[::-1]]; d.polygon(P,fill=(28,14,40,255)); d.line(P+[P[0]],fill=(190,120,255,200),width=int(h*.02))
    for s in(-1,1): d.ellipse((w*(.5+s*.03)-h*.03,h*.42,w*(.5+s*.03)+h*.03,h*.48),fill=(255,190,60,255))
spr('bat',84,52,bat)
def pump(d,w,h,im):
    d.rounded_rectangle((w*.46,h*.08,w*.55,h*.3),w*.03,fill=(96,140,50,255))
    for x,r,c in((.3,.24,(214,96,16)),(.7,.24,(214,96,16)),(.5,.26,(246,128,28))): d.ellipse((w*(x-r),h*.22,w*(x+r),h*.92),fill=(*c,255))
    y=(255,226,110,255); d.polygon([(w*.27,h*.52),(w*.42,h*.52),(w*.36,h*.38)],fill=y); d.polygon([(w*.73,h*.52),(w*.58,h*.52),(w*.64,h*.38)],fill=y)
    d.polygon([(w*.24,h*.62),(w*.36,h*.68),(w*.42,h*.63),(w*.5,h*.69),(w*.58,h*.63),(w*.64,h*.68),(w*.76,h*.62),(w*.62,h*.81),(w*.5,h*.84),(w*.38,h*.81)],fill=y)
spr('pump',64,64,pump,glow=((255,130,30),3,.6))
def moon(d,w,h,im):
    d.ellipse((w*.2,h*.2,w*.8,h*.8),fill=(255,243,206,255)); random.seed(4)
    L=Image.new('RGBA',im.size,(236,214,160,0)); e=ImageDraw.Draw(L)
    for x,y,r,a in((.40,.40,.09,120),(.56,.36,.06,90),(.60,.56,.11,110),(.42,.62,.06,90),(.50,.50,.04,70),(.34,.52,.035,80)): e.ellipse((w*(x-r),h*(y-r),w*(x+r),h*(y+r)),fill=(214,188,130,a//2))
    im.alpha_composite(L.filter(ImageFilter.GaussianBlur(w*.012)))
spr('moon',300,300,moon,glow=((255,224,150),24,.8))
idx=b'';blob=b''
for n,im,x,y in out:
    r,g,b,a=im.split(); r,g,b=(ImageChops.multiply(c,a) for c in(r,g,b)); raw=Image.merge('RGBA',(b,g,r,a)).tobytes()   # premultiplied BGRA
    idx+=struct.pack('<12sHHffI',n.encode(),im.width,im.height,x,y,len(blob)); blob+=raw
raw=struct.pack('<II',len(out),len(blob))+idx+blob; z=zlib.compress(raw,9); open('/tmp/fx/sprites.bin','wb').write(struct.pack('<I',len(raw))+z); print(len(out),len(raw),len(z))
# preview sheet
W=Image.new('RGBA',(1200,520),(24,26,50,255)); x=y=8; hh=0
for n,im,_,_ in out:
    if x+im.width>1190: x=8;y+=hh+6;hh=0
    W.alpha_composite(im,(x,y)); x+=im.width+10; hh=max(hh,im.height)
W.convert('RGB').save('/tmp/w/spr.png')
# lunar festival dates 2026-2050 (yyyymmdd)
from lunardate import LunarDate
rows=[]
for yr in range(2026,2051):
    s=LunarDate(yr,1,1).toSolarDate(); g=lambda m,d:LunarDate(yr,m,d).toSolarDate()
    rows.append('{%s}'%','.join(str(q.year*10000+q.month*100+q.day) for q in(s,g(1,15),g(5,5),g(7,7),g(8,15))))
open('/tmp/fx/lunar.inc','w').write(',\n'.join(rows)+'\n'); print(rows[0],rows[1])
