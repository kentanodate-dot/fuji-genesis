"""隔離試験。試験音と強制した期末を含むためゲーム史には使用しない。"""
import json, os, resource, subprocess as sp, tempfile, threading, time
from pathlib import Path
from http.server import ThreadingHTTPServer
from tests.test_live import extinct, lines
from sim.live import Live, resume
from sim.sim import Sim
from viewer.serve import make_handler
from himari.commentator import Himari
from tools.longrun import Run, CHROME
from types import SimpleNamespace

def check(*args):
    return sp.check_output(args, timeout=40)

def run(root):
    data=root/'live/seed1'
    lv=Live(Sim(1),data)
    lv.tick()
    r=Run(SimpleNamespace(out=root,seed=1,display='',port=0,debug_port=0,slot_h=5/3600))
    r.start_rotation()
    r.rot.step()
    extinct(lv.sim)
    lv.tick()
    backup=lv.backup('_015')
    del lv
    lv=resume(backup,data,1)
    lv.tick()
    assert lv.sim.season==2
    print('backup restored',backup.stat().st_size,lv.seq)
    import numpy as np
    raw=check('ffmpeg','-v','error','-i','../speech.wav','-ar','24000','-f','s16le','-')
    bounds=np.flatnonzero(np.abs(np.frombuffer(raw,dtype='<i2'))>500)
    speech=raw[2*bounds[0]:2*(bounds[-1]+1)]
    h=Himari(root/'himari',voice=lambda text:(speech,24000))
    h.announce('This is a local audio and subtitle test. Please check the timing of this recording.','test')
    line=h.speak()
    audio=h.out/line['audio']
    assert audio.read_bytes()==speech and line['sample_rate']==24000
    env=dict(PATH=os.environ['PATH'],TMPDIR=str(root),HOME=str(root),LANG='C.UTF-8')
    with ThreadingHTTPServer(('127.0.0.1',0),make_handler(data,h.out/'commentary.json')) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        profile=root/'profile'
        browser=sp.Popen([CHROME[-1],'--autoplay-policy=no-user-gesture-required','--headless','--no-sandbox','--disable-dev-shm-usage','--disable-background-networking',
            '--disable-sync','--disable-component-update','--disable-extensions','--no-first-run','--window-size=1280,720',
            '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--proxy-server=http://127.0.0.1:0',
            '--proxy-bypass-list=127.0.0.1','--user-data-dir='+str(profile),'--remote-debugging-port=0','about:blank'],
            env=env,stderr=sp.DEVNULL)
        r.procs['chrome']=browser
        try:
            for _ in range(100):
                if (profile/'DevToolsActivePort').exists(): break
                time.sleep(.1)
            debug=(profile/'DevToolsActivePort').read_text().splitlines()[0]
            with sp.Popen(['node','../capture30.mjs',debug,str(server.server_port),root],env=env) as cap:
                for i in range(65):
                    if cap.poll() is not None: break
                    lv.tick()
                    r.rot.step()
                    time.sleep(.2)
                assert cap.wait(timeout=10)==0
        finally:
            browser.terminate()
            browser.wait(timeout=10)
            server.shutdown()
    slots=r.rot.st['slots']
    print('slots',[(s['state'],s['spans']) for s in slots])
    assert len(slots)>=2 and len(slots[0]['spans'])==2
    visible=[i for i in range(160) if (root/f'sub{i}').exists()]
    delay=int((root/'offset').read_text())
    print('video sub ms',visible[0]*50,'offset ms',delay)
    print('subtitle ms',visible[0]*50,len(visible)*50,'source s',line['duration_s'])
    assert abs(len(visible)*50-line['duration_s']*1000)<150 and visible[-1]<159
    times=json.loads((root/'times').read_text())
    # 各出力時刻に一番近い実フレームを選び、同じ画像を使った回数も残す。
    chosen=[min(range(len(times)),key=lambda i:abs(times[i]-k/30)) for k in range(240)]
    print("selected unique",len(set(chosen)), "of",len(chosen))
    for k,i in enumerate(chosen):
        os.link(root/f"screen{i}.jpg",root/f"{k}.jpg")
    video=root/'test.mp4'
    check('ffmpeg','-v','error','-framerate','30','-i',root/'%d.jpg','-f','s16le','-ar',(root/'rate').read_text(),'-i',root/'played.pcm',
          '-c:v','libx264','-threads','2','-pix_fmt','yuv420p','-af',f'adelay={delay},apad','-t','8',video)
    print(check('ffprobe','-v','error','-show_entries','stream=codec_name,width,height,duration,nb_frames',video).decode())
    pcm=check('ffmpeg','-v','error','-xerror','-i',video,'-f','null','-','-map','0:a','-ar','24000','-f','s16le','-')
    assert len(pcm)>=240000 and any(pcm)
    active=np.flatnonzero(np.abs(np.frombuffer(pcm,dtype='<i2'))>500)/24
    print('audio ms',active[0],active[-1])
    assert abs(active[0]-visible[0]*50)<150 and abs(active[-1]-(visible[-1]+1)*50)<150
    Path('../sample30.mp4').write_bytes(video.read_bytes())
    assert r.check_events()['duplicate_ids']==r.check_events()['eseq_gaps']==0
    lv.checkpoint()
    seq=lv.seq
    r.start_live(resume=True)
    try:
        for _ in range(150):
            if json.loads((data/'state.json').read_text())['seq']>seq: break
            time.sleep(.1)
    finally:
        r.stop('live')
    print('stop',r.procs['live'].returncode,(root/'live.out').read_text()[-300:])
    assert r.procs['live'].returncode==0
    restored=resume(data/'state.pkl.gz',data,1)
    events=[e['eseq'] for e in lines(data)]
    assert restored.seq>seq and events==list(range(1,len(events)+1))
    print('seq',seq,restored.seq,'events',len(events),'rssKiB self/child peak',*[resource.getrusage(k).ru_maxrss for k in (0,-1)])
    print('OK')

if __name__=='__main__':
    with tempfile.TemporaryDirectory(dir='.') as tmp:
        run(Path(tmp).resolve())
