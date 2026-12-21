import subprocess,tempfile,pathlib,time,json,urllib.request,os
root=pathlib.Path.cwd()
profile=pathlib.Path(tempfile.mkdtemp(prefix='prm-cdp-'))
proc=subprocess.Popen([r'C:\Program Files\Google\Chrome\Application\chrome.exe','--headless=new','--no-sandbox','--disable-gpu-sandbox','--enable-unsafe-swiftshader','--use-angle=swiftshader','--remote-debugging-port=0','--user-data-dir='+str(profile),(root/'web/scene-preview.html').as_uri()],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
try:
 for _ in range(150):
  if (profile/'DevToolsActivePort').exists(): break
  time.sleep(.2)
 port=(profile/'DevToolsActivePort').read_text().splitlines()[0]
 pages=json.load(urllib.request.urlopen('http://127.0.0.1:'+port+'/json/list'))
 page=next(p for p in pages if p['type']=='page')
 script=r"""
 const ws=new WebSocket(process.argv[1]);let id=0;const pending=new Map();
 ws.onmessage=e=>{const m=JSON.parse(e.data);if(pending.has(m.id)){pending.get(m.id)(m);pending.delete(m.id)}};
 const send=(method,params)=>new Promise(r=>{const n=++id;pending.set(n,r);ws.send(JSON.stringify({id:n,method,params}))});
 const ev=async expression=>(await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true})).result?.result?.value;
 ws.onopen=async()=>{try{
 for(let i=0;i<100;i++){if(await ev('typeof eng !== "undefined" && eng && eng.scene.children.length > 0'))break;await new Promise(r=>setTimeout(r,200))}
 const initial=await ev('({realtime:eng.realtime,shadow:eng.renderer.shadowMap.enabled,environment:!!eng.scene.environment})');
 const enabled=await ev('(()=>{rt.checked=true;rt.onchange();let opened=dlg.open;dlg.close("yes");return opened})()');
 await new Promise(r=>setTimeout(r,1500));
 const on=await ev('({realtime:eng.realtime,shadow:eng.renderer.shadowMap.enabled,environment:!!eng.scene.environment})');
 await ev('(()=>{rt.checked=false;rt.onchange()})()');
 const off=await ev('({realtime:eng.realtime,shadow:eng.renderer.shadowMap.enabled,environment:!!eng.scene.environment})');
 console.log(JSON.stringify({initial,enabled,on,off}));
 if(initial.realtime||!enabled||!on.realtime||!on.shadow||!on.environment||off.realtime||off.shadow||off.environment)process.exitCode=1;
 }catch(e){console.error(e);process.exitCode=1}finally{ws.close()}}
 """
 r=subprocess.run(['node','-e',script,page['webSocketDebuggerUrl']],capture_output=True,text=True,timeout=60)
 print(r.stdout,r.stderr);raise SystemExit(r.returncode)
finally: proc.terminate()
