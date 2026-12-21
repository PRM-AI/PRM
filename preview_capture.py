import subprocess, pathlib, tempfile
exe=r'C:\Program Files\Google\Chrome\Application\chrome.exe'
import sys
theme=sys.argv[1] if len(sys.argv)>1 else 'huanlan'
url=(pathlib.Path.cwd()/'web/scene-preview.html').as_uri()+'?theme='+theme
out=pathlib.Path.cwd()/('preview_'+theme+'.png')
args=[exe,'--headless=new','--no-sandbox','--disable-gpu-sandbox','--enable-unsafe-swiftshader','--use-angle=swiftshader','--user-data-dir='+tempfile.mkdtemp(prefix='prm-preview-'),'--window-size=1600,900','--virtual-time-budget=15000','--screenshot='+str(out),url]
r=subprocess.run(args,capture_output=True,timeout=60,creationflags=subprocess.CREATE_NO_WINDOW)
print(r.returncode, out.exists(),r.stderr.decode(errors='replace')[-1500:])
