import subprocess,tempfile,pathlib,time,json,urllib.request
root=pathlib.Path.cwd()
profile=pathlib.Path(tempfile.mkdtemp(prefix='prm-layout-'))
proc=subprocess.Popen([r'C:\Program Files\Google\Chrome\Application\chrome.exe','--headless=new','--no-sandbox','--remote-debugging-port=0','--user-data-dir='+str(profile),(root/'web/index.html').as_uri()],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
try:
 for _ in range(150):
  if (profile/'DevToolsActivePort').exists():break
  time.sleep(.2)
 port=(profile/'DevToolsActivePort').read_text().splitlines()[0]
 pages=json.load(urllib.request.urlopen('http://127.0.0.1:'+port+'/json/list'))
 page=next(p for p in pages if p['type']=='page')
 js=r"""
 const ws=new WebSocket(process.argv[1]);let id=0;const pending=new Map();
 ws.onmessage=e=>{const m=JSON.parse(e.data);if(pending.has(m.id)){pending.get(m.id)(m);pending.delete(m.id)}};
 const send=(method,params)=>new Promise(r=>{const n=++id;pending.set(n,r);ws.send(JSON.stringify({id:n,method,params}))});
 const ev=async expression=>(await send('Runtime.evaluate',{expression,returnByValue:true})).result?.result?.value;
 ws.onopen=async()=>{try{
 for(const width of [1600,1024,800,600]){
 await send('Emulation.setDeviceMetricsOverride',{width,height:900,deviceScaleFactor:1,mobile:false});
 const result=await ev('(()=>{document.body.dataset.uiSkin="hardware3d";let s=document.querySelector("#hardware-scene");s.hidden=false;s.style.display="block";let bar=s.querySelector(".hs-bar");bar.scrollLeft=bar.scrollWidth;let b=bar.getBoundingClientRect(),r=s.querySelector("#hs-home").getBoundingClientRect(),a=s.querySelector(".hs-brand b").getBoundingClientRect(),e=s.querySelector(".hs-brand small").getBoundingClientRect();return {contained:r.right<=b.right&&r.left>=b.left&&r.bottom<=b.bottom,stacked:e.top>=a.bottom,barWidth:b.width}})()');
 console.log(width,JSON.stringify(result));if(!result?.contained||!result?.stacked)process.exitCode=1;
 }
 }catch(e){console.error(e);process.exitCode=1}finally{ws.close()}}
 """
 r=subprocess.run(['node','-e',js,page['webSocketDebuggerUrl']],capture_output=True,text=True,timeout=45)
 print(r.stdout,r.stderr);raise SystemExit(r.returncode)
finally:proc.terminate()
