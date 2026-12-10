"""Firefox smoke test for the static page; verifies the official link without visiting it."""
import argparse
import base64
import json
from pathlib import Path
import socket
import subprocess
import tempfile
import time
import urllib.request

parser = argparse.ArgumentParser()
parser.add_argument('--url', help='Live Pages URL; default is a temporary local server.')
parser.add_argument('--screenshots', type=Path)
args = parser.parse_args()
repo = Path(__file__).resolve().parents[1]
official = 'https://forms.osi.apps.mil/Pages/ResponsePage.aspx?id=AD4z43fIh0u2rUXpQt4XUDZFtDUHYtlEpYfjx363saZUQUdXNFlIMkwyTEJPTDNJQjBUT1hQQTY2UyQlQCN0PWcu'
def port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]

driver_port = port()
driver = f'http://127.0.0.1:{driver_port}'
app_port = port()
url = args.url or f'http://127.0.0.1:{app_port}/'
temp = tempfile.TemporaryDirectory(prefix='wreath-browser-')
logs = Path(temp.name)
app = None if args.url else subprocess.Popen(['python3','-m','http.server',str(app_port),'--bind','127.0.0.1'],cwd=repo,stdout=(logs/'app.log').open('w'),stderr=subprocess.STDOUT)
gecko = subprocess.Popen(['geckodriver','--host','127.0.0.1','--port',str(driver_port)],stdout=(logs/'gecko.log').open('w'),stderr=subprocess.STDOUT)
session = None
def request(endpoint, body=None, method=None, timeout=90):
    data = json.dumps(body).encode() if body is not None else None
    with urllib.request.urlopen(urllib.request.Request(endpoint,data=data,method=method,headers={'Content-Type':'application/json'}),timeout=timeout) as response:
        return response.read()
def wait(check, description):
    for _ in range(100):
        try:
            if check(): return
        except Exception: pass
        time.sleep(.15)
    raise AssertionError(description)
try:
    wait(lambda: request(driver+'/status'), 'Firefox driver did not start')
    if app is not None: wait(lambda: request(url), 'Local page did not load')
    response = json.loads(request(driver+'/session',{'capabilities':{'alwaysMatch':{'browserName':'firefox','webSocketUrl':True,'moz:firefoxOptions':{'args':['-headless']}}}}))['value']
    session = response['sessionId']
    ws = response['capabilities']['webSocketUrl']
    def wd(path, body=None, method=None):
        return json.loads(request(driver+'/session/'+session+path,body,method))['value']
    def run(script, *arguments):
        return wd('/execute/sync', {'script':script,'args':list(arguments)})
    def viewport(width,height):
        script="""const [url,w,h]=process.argv.slice(1);const ws=new WebSocket(url);let seq=0;const pending=new Map();
        ws.addEventListener('message',e=>{const m=JSON.parse(e.data);if(!pending.has(m.id))return;const [yes,no]=pending.get(m.id);pending.delete(m.id);m.type==='error'?no(Error(m.message)):yes(m.result)});
        const call=(method,params)=>new Promise((yes,no)=>{const id=++seq;pending.set(id,[yes,no]);ws.send(JSON.stringify({id,method,params}))});
        await new Promise((yes,no)=>{ws.addEventListener('open',yes,{once:true});ws.addEventListener('error',no,{once:true})});
        try{const tree=await call('browsingContext.getTree',{});await call('browsingContext.setViewport',{context:tree.contexts[0].context,viewport:{width:Number(w),height:Number(h)},devicePixelRatio:1});}finally{ws.close()}"""
        subprocess.run(['node','--input-type=module','-e',script,ws,str(width),str(height)],check=True,timeout=20)
        wait(lambda: run('return innerWidth===arguments[0]',width), f'Cannot set true {width}px viewport')
    for width in [320,390,768,1440]:
        viewport(width, 900 if width>=768 else 800)
        wd('/url',{'url':url})
        wait(lambda: run('return document.readyState==="complete" && document.querySelector("h1")?.textContent==="Martha’s Rest"'),'Expected page heading missing')
        report = run("""const rect=n=>n.getBoundingClientRect(), votes=[...document.querySelectorAll('a.vote')], first=rect(votes[0]);
        return {width:innerWidth,overflow:document.documentElement.scrollWidth>innerWidth+1,
          votes:votes.map(a=>a.getAttribute('href')), first:{top:first.top,bottom:first.bottom,width:first.width,height:first.height},
          images:[...document.images].map(i=>({alt:i.alt,src:i.getAttribute('src')})),forms:document.querySelectorAll('form').length,note:document.querySelector('.vote-note')?.textContent}""")
        assert not report['overflow'], report
        assert report['votes']==[official] and report['note']=='Voting requires CAC sign-in; this website does not.', report
        assert report['first']['top']>=0 and report['first']['bottom']<=800 and report['first']['height']>=44,report
        assert len(report['images'])==4 and all(i['alt'] for i in report['images']) and report['forms']==0,report
        for src in [i['src'] for i in report['images']]:
            run('document.querySelector("img[src="+JSON.stringify(arguments[0])+"]").scrollIntoView({block:"center"})',src)
            wait(lambda: run('const i=document.querySelector("img[src="+JSON.stringify(arguments[0])+"]");return i.complete&&i.naturalWidth>0',src),f'Image failed: {src}')
        run('scrollTo(0,0)')
        if args.screenshots and width in [390,1440]:
            args.screenshots.mkdir(parents=True,exist_ok=True)
            (args.screenshots/f'wreath-{width}.png').write_bytes(base64.b64decode(wd('/screenshot')))
            (args.screenshots/f'wreath-full-{width}.png').write_bytes(base64.b64decode(wd('/moz/screenshot/full')))
        print(f'PASS {width}px: four original-photo derivatives, single exact voting link, CAC note, visible CTA, no clipping or forms',flush=True)
finally:
    if session:
        try: request(driver+'/session/'+session,method='DELETE')
        except Exception: pass
    for proc in [gecko,app]:
        if proc is not None:
            if proc.poll() is None: proc.terminate()
            try: proc.wait(timeout=5)
            except subprocess.TimeoutExpired: proc.kill()
    temp.cleanup()
