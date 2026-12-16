# 在 Linux / 任意系统生成 Windows exe：沿用旧版网页版 exe（Python 3.13 + PyInstaller onefile）的启动器、Python 运行库
# 和 pywebview / pythonnet / WebView2 组件，替换为本目录的程序模块、web 文件夹和 LHM / CPU-Z / GPU-Z。
# 6.9.1：同时放入 Rust Core sidecar（rust_core\prm-rust-core.exe，可用 cargo --target x86_64-pc-windows-gnu 交叉编译）。
# 必须用 Python 3.13 运行。用法：python3.13 tools/repack_exe.py --exe 旧版网页版.exe --app 源码目录 --out 新.exe [--rust prm-rust-core.exe]
# 在 Windows 上更推荐直接运行 build_windows.bat（标准 PyInstaller 构建）。
import argparse, marshal, os, struct, sys, zlib, importlib.util
ap=argparse.ArgumentParser(); ap.add_argument("--exe"); ap.add_argument("--app"); ap.add_argument("--out"); ap.add_argument("--rust"); a=ap.parse_args()
assert sys.version_info[:2]==(3,13)
data=open(a.exe,"rb").read()
MAGIC=b"MEI\x0c\x0b\x0a\x0b\x0e";COOKIE="!8sIIII64s";CL=struct.calcsize(COOKIE)
pos=data.rfind(MAGIC);_,pkglen,tocoff,toclen,pyver,pylib=struct.unpack(COOKIE,data[pos:pos+CL])
start=pos+CL-pkglen;boot=data[:start];toc=data[start+tocoff:start+tocoff+toclen];entries=[];i=0
while i<len(toc):
    elen,eoff,clen,ulen,cflag,typ=struct.unpack("!IIIIBc",toc[i:i+18]);name=toc[i+18:i+elen].rstrip(b"\0").decode();i+=elen
    entries.append([name,typ.decode(),cflag,ulen,data[start+eoff:start+eoff+clen]])
APP={}
for base,dirs,files in os.walk(a.app):
    rel=os.path.relpath(base,a.app)
    if rel!="." and rel not in ("sensors","process"): continue
    for fn in files:
        if not fn.endswith(".py") or (rel=="." and fn=="main.py"): continue
        parts=[] if rel=="." else [rel]; stem=fn[:-3]
        name=".".join(parts) if stem=="__init__" else ".".join(parts+[stem])
        APP[name]=(os.path.join(base,fn),stem=="__init__")
print("程序模块:",sorted(APP))
def comp(path,name,pkg):
    fname=name.replace(".","\\")+("\\__init__.py" if pkg else ".py")
    return compile(open(path,"rb").read(),fname,"exec",optimize=0,dont_inherit=True)
def rebuild_pyz(blob):
    magic=blob[4:8]; assert magic==importlib.util.MAGIC_NUMBER, "字节码版本不一致"
    off=struct.unpack("!i",blob[8:12])[0];ptoc=marshal.loads(blob[off:])
    out=bytearray(b"\0"*12);newtoc=[]
    for name,(typ,o,l) in ptoc:
        if name in APP: continue
        newtoc.append((name,(typ,len(out),l)));out+=blob[o:o+l]
    for name,(p,pkg) in sorted(APP.items()):
        raw=zlib.compress(marshal.dumps(comp(p,name,pkg)),9)
        newtoc.append((name,(1 if pkg else 0,len(out),len(raw))));out+=raw
    no=len(out);out+=marshal.dumps(newtoc);out[0:12]=b"PYZ\0"+magic+struct.pack("!i",no);return bytes(out)
datas={}
for base,_,files in os.walk(os.path.join(a.app,"web")):
    for fn in files:
        full=os.path.join(base,fn);datas[os.path.relpath(full,a.app).replace("/","\\")]=full
for fn in ("LibreHardwareMonitor.zip","CPU-Z.zip","GPU-Z.exe","MPL-2.0.txt","THIRD-PARTY-NOTICES.txt","app.ico","LpcACPIEC.bin"):
    datas[fn]=os.path.join(a.app,fn)
for fn in sorted(os.listdir(os.path.join(a.app,"ec_profiles"))):     # 6.8.0：内置的 EC 机型配置
    if fn.endswith(".json"): datas["ec_profiles\\"+fn]=os.path.join(a.app,"ec_profiles",fn)
new=[]
for name,typ,cflag,ulen,blob in entries:
    if typ=="s" and name=="main":
        raw=marshal.dumps(compile(open(os.path.join(a.app,"main.py"),"rb").read(),"main.py","exec"))
        blob=zlib.compress(raw,9) if cflag else raw;ulen=len(raw)
    elif typ=="z":
        raw=rebuild_pyz(zlib.decompress(blob) if cflag else blob);blob=zlib.compress(raw,9) if cflag else raw;ulen=len(raw)
    elif typ=="x" and (name in datas or name.startswith("web\\") or name.startswith("ec_profiles\\")):
        continue
    elif name=="rust_core\\prm-rust-core.exe":
        continue
    new.append((name,typ,cflag,ulen,blob))
for name,path in sorted(datas.items()):
    raw=open(path,"rb").read();new.append((name,"x",1,len(raw),zlib.compress(raw,9)))
rust=a.rust or os.path.join(a.app,"rust_core","prm-rust-core.exe")
if os.path.isfile(rust):          # 6.9.1：Rust Core sidecar（解压到 _MEIPASS\rust_core\）
    raw=open(rust,"rb").read();new.append(("rust_core\\prm-rust-core.exe","b",1,len(raw),zlib.compress(raw,9)))
    print("Rust Core:",rust,len(raw)//1024,"KB")
else:
    print("警告：没有 Rust Core sidecar，exe 将只用 psutil：",rust)
print("数据文件",len(datas))
pkg=bytearray();tocs=[]
for name,typ,cflag,ulen,blob in new:
    tocs.append((len(pkg),len(blob),ulen,cflag,typ,name));pkg+=blob
ser=bytearray()
for off,clen,ulen,cflag,typ,name in tocs:
    nb=name.encode();nl=len(nb)+1
    if (18+nl)%16: nl+=16-(18+nl)%16
    ser+=struct.pack(f"!IIIIBc{nl}s",18+nl,off,clen,ulen,cflag,typ.encode(),nb)
to=len(pkg);pkg+=ser;pkg+=struct.pack(COOKIE,MAGIC,to+len(ser)+CL,to,len(ser),pyver,pylib)
open(a.out,"wb").write(boot+pkg);print("完成",a.out,(len(boot)+len(pkg))//1024,"KB")
