"""リポジトリ直下で python3 -B -m tools.comm014_browser。合成データだけを配信。"""
import base64, contextlib, http.client, json, os, subprocess, tempfile, threading, time
from http.server import ThreadingHTTPServer
from pathlib import Path
from viewer.serve import make_handler

HOST = '127.0.0.1'
OUT = Path('docs/runs/comm014')
chrome = sorted(Path.home().glob('.cache/ms-playwright/chromium-*/chrome-linux64/chrome'))[-1]

def stop(p):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(8)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()

def run():
    OUT.mkdir(parents=True, exist_ok=True)
    with contextlib.ExitStack() as stack:
        root = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=Path.cwd())))
        env = dict(HOME=str(root), TMPDIR=str(root), PATH=os.environ['PATH'], LANG='C.UTF-8')
        def launch(args, **kw):
            p = subprocess.Popen(args,env=env,**kw)
            stack.callback(stop,p)
            return p
        xv = launch(['Xvfb','-displayfd','1','-screen','0','1280x720x24','-nolisten','tcp'],stdout=subprocess.PIPE)
        env['DISPLAY'] = ':'+str(int(xv.stdout.readline()))
        data = root/'data'
        data.mkdir()
        for name in ['terrain','territory']:
            (data/(name+'.png')).write_bytes(base64.b64decode(
                'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='))
        for name in ['layers','series','commentary','stats']:
            (data/(name+'.json')).write_text(json.dumps(dict(nations=[],species={},gods=[],tech={},ocean={},underground={},transport={}) if name=='stats' else {}))
        lock = threading.Lock()
        stream = stack.enter_context((OUT/'http.jsonl').open('x'))
        def log(kind,**fields):
            with lock:
                print(json.dumps(dict(at=time.time_ns()//1000000,kind=kind,**fields)),file=stream,flush=True)
        class Handler(make_handler(data)):
            def do_GET(self):
                self.begin = time.time_ns()//1000000
                super().do_GET()
            def _send(self,code,body,*args):
                super()._send(code,body,*args)
                log('http',start=self.begin,path=self.path,status=code,
                    probe=bool(self.headers.get('X-Probe')),
                    seq=json.loads(body)['seq'] if self.path=='/data/state.json' else None)
        server = stack.enter_context(ThreadingHTTPServer((HOST,0),Handler))
        port = server.server_port
        threading.Thread(target=server.serve_forever,daemon=True).start()
        stack.callback(server.shutdown)
        profile = root/'profile'
        browser = launch([chrome,'--no-sandbox','--kiosk','--window-size=1280,720','--window-position=0,0',
            '--user-data-dir='+str(profile),'--disable-dev-shm-usage','--no-first-run','--enable-unsafe-swiftshader',
            '--test-type','--disable-infobars','--disable-translate','--disable-background-networking',
            '--disable-component-update','--disable-sync','--disable-default-apps','--disable-extensions',
            '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--proxy-server=http://127.0.0.1:0',
            '--proxy-bypass-list=127.0.0.1','--remote-debugging-port=0','--remote-debugging-address=127.0.0.1','about:blank'],
            stderr=subprocess.DEVNULL)
        for _ in range(150):
            if (profile/'DevToolsActivePort').exists(): break
            time.sleep(.1)
        debug = int((profile/'DevToolsActivePort').read_text().splitlines()[0])
        capture = launch(['ffmpeg','-v','error','-f','x11grab','-draw_mouse','0','-framerate','30','-video_size','1280x720',
            '-i',env['DISPLAY'],'-c:v','libx264','-threads','2','-preset','veryfast','-pix_fmt','yuv420p','-f','null','-'],stdin=subprocess.DEVNULL)
        start = time.monotonic()
        log('start',port=port,debug=debug)
        def publish(seq):
            st = dict(seq=seq,t=seq*10,wall=time.time(),season=1,year=1,pop=0,phase='平時',people=[],ships=[],
                      monsters=[],battles=[],settlements=[],density_grid=16,density=[0]*1024)
            (data/'temp').write_text(json.dumps(st))
            (data/'temp').replace(data/'state.json')
            with (data/'events.jsonl').open('a') as events:
                print(json.dumps(dict(eseq=seq,t=seq*10,level=1,type='test',text='test')),file=events)
            log('publish',seq=seq)
        publish(1)
        monitor = launch(['node','tools/comm014_cdp.mjs',str(debug),str(port)],
                         stdout=stack.enter_context((OUT/'browser.jsonl').open('x')))
        seq = 1
        it = 0
        while monitor.poll() is None:
            if time.monotonic()-start>7240 or browser.poll() is not None:
                raise RuntimeError('monitor timeout or browser exited')
            if it and it%5==0 and seq<720:
                seq += 1
                publish(seq)
            c = http.client.HTTPConnection(HOST,port,timeout=1.8)
            begin = time.time_ns()//1000000
            try:
                c.request('GET','/data/state.json',headers={'X-Probe':'1'})
                r = c.getresponse()
                log('probe',start=begin,status=r.status,seq=json.loads(r.read())['seq'])
            except Exception as e:
                log('probeError',error=str(e))
            finally:
                c.close()
            if it%30==0:
                log('health',capture=capture.poll(),browser=browser.poll(),elapsed=time.monotonic()-start)
            it += 1
            time.sleep(max(0,start+it*2-time.monotonic()))
        log('end',code=monitor.returncode,elapsed=time.monotonic()-start,capture=capture.poll())
        if monitor.returncode: raise RuntimeError('CDP failed')

if __name__=='__main__':
    run()
