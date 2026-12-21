import subprocess,tempfile,pathlib,time,json,urllib.request,os
root=pathlib.Path.cwd()
profile=pathlib.Path(tempfile.mkdtemp(prefix='prm-bar-'))
proc=subprocess.Popen([r'C:\Program Files\Google\Chrome\Application\chrome.exe','--headless=new','--no-sandbox','--remote-debugging-port=0','--user-data-dir='+str(profile),(root/'web/index.html').as_uri()],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
try:
 for _ in range(150):
  if (profile/'DevToolsActivePort').exists():break
  time.sleep(.2)
 port=(profile/'DevToolsActivePort').read_text().splitlines()[0]
 page=next(p for p in json.load(urllib.request.urlopen('http://127.0.0.1:'+port+'/json/list')) if p['type']=='page')
 js=r"""
 const fs=require('node:fs'),ws=new WebSocket(process.argv[1]);let id=0;const pending=new Map();
 ws.onmessage=e=>{const m=JSON.parse(e.data);if(pending.has(m.id)){pending.get(m.id)(m);pending.delete(m.id)}};
 const send=(method,params)=>new Promise(r=>{const n=++id;pending.set(n,r);ws.send(JSON.stringify({id:n,method,params}))});
 const ev=async expression=>(await send('Runtime.evaluate',{expression,returnByValue:true})).result?.result?.value;
 ws.onopen=async()=>{try{
 await send('Emulation.setDeviceMetricsOverride',{width:1600,height:300,deviceScaleFactor:1,mobile:false});
 await new Promise(r=>setTimeout(r,700));
 const rect=await ev(`(()=>{document.body.dataset.uiSkin="hardware3d";let s=document.querySelector("#hardware-scene");s.hidden=false;s.dataset.tpl="jianbai";s.style.cssText="display:block!important;position:fixed!important;inset:0!important;z-index:99999!important;background:linear-gradient(135deg,#dce6f1,#b9c9da)!important";let style=document.createElement("style");style.textContent="#hardware-scene .hs-view > :not(.hs-bar){display:none!important}";document.head.append(style);let r=s.querySelector(".hs-bar").getBoundingClientRect();return {width:Math.ceil(r.right+12),height:Math.ceil(r.bottom+12),buttons:s.querySelectorAll(".hs-bar button").length}})()`);
 if(!rect?.buttons)throw Error("Toolbar buttons missing");
 await send('Page.enable',{});
 const shot=await send('Page.captureScreenshot',{format:'png',clip:{x:0,y:0,width:rect.width,height:rect.height,scale:1},captureBeyondViewport:true});
 fs.writeFileSync(process.argv[2],Buffer.from(shot.result.data,'base64'));console.log(JSON.stringify(rect));
 }catch(e){console.error(e);process.exitCode=1}finally{ws.close()}}
 """
 out=pathlib.Path(os.environ['USERPROFILE'])/'Desktop'/'PRM_6.9.5_按钮栏预览.png'
 r=subprocess.run(['node','-e',js,page['webSocketDebuggerUrl'],str(out)],capture_output=True,text=True,timeout=40)
 print(r.stdout,r.stderr);raise SystemExit(r.returncode)
finally:proc.terminate()
