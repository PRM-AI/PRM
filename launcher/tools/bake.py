# bake the clean video frames (no text / particles) at 960x540, plus a 21-frame fan-only hold loop
import sys,math,os
sys.argv=['comp',sys.argv[1],'[]']
src=open('/tmp/s/comp.py').read().split("if __name__")[0]; exec(src)
from multiprocessing import Pool
OUT=f'/tmp/fx/v/{V}'; os.makedirs(OUT,exist_ok=True)
def clean(hw,f):
    t=f/FPS; im=BG.copy(); a_in=smooth(t/.35)
    if a_in<1: hw=hw.copy(); hw.putalpha(hw.getchannel('A').point(lambda v:int(v*a_in)))
    im.paste(hw,(0,0),hw)
    pre=Image.new('RGB',(W,H)); pre.paste(hw,(0,0),hw); q=pre.resize((W//4,H//4),Image.BOX); n=np.asarray(q).astype(np.float32); mx=n.max(2,keepdims=True); mn=n.min(2,keepdims=True)
    n=n*np.clip((mx-150)/90,0,1)*(.12+.88*np.clip((mx-mn)/110,0,1)); q=Image.fromarray(n.astype('uint8'))
    g=np.asarray(q.filter(ImageFilter.GaussianBlur(3))).astype(np.float32)*.55+np.asarray(q.filter(ImageFilter.GaussianBlur(14))).astype(np.float32)*.85
    im=ImageChops.screen(im,Image.fromarray(np.clip(g,0,255).astype('uint8')).resize((W,H),Image.BICUBIC))
    im.paste((5,6,14) if not X else (6,8,12),(0,0),SH)
    return im.resize((960,540),Image.LANCZOS)
# ---- projection of the GPU fan plane (same camera / rig as anim.py)
EL=math.radians(41); DIST=98; TG=np.array((0,-1.2,.6)); CO=TG+np.array((0,-math.cos(EL)*DIST,math.sin(EL)*DIST))
fw=(TG-CO)/DIST; rt=np.array((1.,0,0)); up=np.cross(rt,fw)
def ease(u): u=max(0,min(1,u)); return u*u*u*(u*(6*u-15)+10)
def yaw(t): return -.50-.15*(5-t)*.9-.95*(1-ease(min(1,t/3.6)*.5+.5))*2*.25
def proj(p,f):
    t=f/FPS; a=yaw(t); c,s=math.cos(a),math.sin(a); x,y,z=p; x,y=c*x-s*y,s*x+c*y; r=math.radians(4); y,z=math.cos(r)*y-math.sin(r)*z,math.sin(r)*y+math.cos(r)*z; z+=math.sin(t*.9)*.3
    d=np.array((x,y,z))-CO; k=62/36*W/(d@fw); return (W/2+(d@rt)*k, H/2-(d@up)*k-.045*W*(1) )
def ph(p,f):
    x,y=proj(p,f); return x,y
Z=3.1+2.7/2-.2
def hom(src,dst):
    A=[];b=[]
    for (x,y),(u,v) in zip(src,dst): A+=[[x,y,1,0,0,0,-u*x,-u*y],[0,0,0,x,y,1,-v*x,-v*y]]; b+=[u,v]
    return np.linalg.lstsq(np.array(A),np.array(b),rcond=None)[0]
def hold(i):
    f=129+i; last=Image.open(f'/tmp/s/{V}/0149.png').convert('RGBA'); a=Image.open(f'/tmp/s/{V}/{f:04d}.png').convert('RGBA')
    out=last.copy()
    for x in(-7.9,0,7.9):
        P=[(x+r*math.cos(q),-7.2+r*math.sin(q),Z) for r in(3.4,) for q in np.linspace(0,2*math.pi,9)[:-1]]
        h=hom([ph(p,149) for p in P],[ph(p,f) for p in P])      # output(149) -> input(f)
        w=a.transform((W,H),Image.PERSPECTIVE,tuple(h),Image.BICUBIC)
        E_=[ph((x+3.42*math.cos(q),-7.2+3.42*math.sin(q),Z),149) for q in np.linspace(0,2*math.pi,80)]
        m=Image.new('L',(W,H)); ImageDraw.Draw(m).polygon(E_,fill=255); m=m.filter(ImageFilter.GaussianBlur(2.0)); out.paste(w,(0,0),m)
    return out
def job(f):
    if f<150: hw=Image.open(f'/tmp/s/{V}/{f:04d}.png').convert('RGBA'); im=clean(hw,f)
    else: im=clean(hold(f-150),149)
    im.save(f'{OUT}/{f:04d}.png',compress_level=1)
if __name__=='__main__':
    with Pool(2) as p: p.map(job,range(0,171),chunksize=8)
    # overlay check of the projection
    if V=='n':
        im=Image.open('/tmp/s/n/0149.png').convert('RGB'); d=ImageDraw.Draw(im)
        for x in(-7.9,0,7.9): d.polygon([ph((x+3.42*math.cos(q),-7.2+3.42*math.sin(q),Z),149) for q in np.linspace(0,2*math.pi,80)],outline=(255,0,0))
        im.save('/tmp/w/proj.jpg')
