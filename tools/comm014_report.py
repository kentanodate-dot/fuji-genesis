"""python3 -B -m tools.comm014_report で保存証拠を再集計。"""
import gzip
import json
import statistics
from collections import Counter
from pathlib import Path
from tools.watchdog import Judge, parse_title

root = Path('docs/runs/comm014')

def read(name):
    p = root / (name + '.jsonl')
    with (p.open() if p.exists() else gzip.open(str(p)+'.gz','rt')) as f:
        return [json.loads(line) for line in f]

def span(values):
    a = list(values)
    return [round(x,3) for x in (a[0],min(a),statistics.median(a),max(a),a[-1])]

def gaps(rows,key):
    return span(b[key]-a[key] for a,b in zip(rows,rows[1:]))

def audit(ids):
    unique = set(ids)
    return dict(n=len(ids),missing=len(set(range(1,721))-unique),
                duplicates=len(ids)-len(unique),ordered=ids==list(range(1,721)))

def summarize():
    old = read('../phase33/longrun2_watchdog')
    detections = [x for x in old if x['kind']=='検知']
    periods = [b['t']-a['t'] for a,b in zip(detections,detections[1:]) if b['state']=='通信の停止']
    print('旧24h 意図外',Counter(x['state'] for x in detections if not x['intended']))
    print('直前の検知から通信停止まで 秒',len(periods),span(periods))
    b,h,n = map(read,['browser','http','events'])
    print('末尾',b[-1],h[-1],n[-1])
    print('CDP',Counter(x['kind'] for x in b))
    print('HTTP',Counter(x['kind'] for x in h))
    print('Node',Counter(x['kind'] for x in n))
    print('以下の分布は先頭、最小、中央値、最大、末尾')
    samples = [x for x in b if x['kind']=='sample']
    now = h[0]["at"]/1000
    judge = Judge(clock=lambda: now)
    states = Counter()
    i = 0
    pub = [x for x in h if x['kind']=='publish']
    for x in samples:
        now = x['at']/1000
        while i+1<len(pub) and pub[i+1]['at']<=x['at']:
            i += 1
        states[judge.observe(parse_title(x['title']),pub[i]['seq'])['state']] += 1
    print('監視判定',states,'採取間隔ms',gaps(samples,'at'))
    print('描画数',span(x['drawn'] for x in samples),'heap bytes',span(x['heap'] for x in samples),
          'DOM',span(x['nodes'] for x in samples))
    print('録画プロセス終了検知',sum(x['capture'] is not None for x in h if 'capture' in x))
    print('ページ時刻と採取時刻差ms',span(x['at']-x['wall'] for x in samples))
    for kind,key in [('apply','seq'),('event','e')]:
        rows = [x for x in b if x.get('stage')==kind]
        print(kind,audit([x[key] for x in rows]),'間隔ms',gaps(rows,'tick'))
    starts = [x for x in b if x.get('stage')=='start']
    print('poll間隔ms',gaps(starts,'tick'))
    requests = [x for x in b if x.get('url')=='/data/state.json']
    finished = {x['id']:x for x in b if x['kind']=='Network.loadingFinished'}
    served = [x for x in h if x.get('path')=='/data/state.json' and not x['probe']]
    print('state CDP/サーバー',len(requests),len(served),'未完',sum(x['id'] not in finished for x in requests))
    print('CDP所要ms',span(1000*(finished[x['id']]['t']-x['t']) for x in requests if x['id'] in finished))
    served = [x for x in served if x["start"] <= b[-1]["at"]]
    print("CDP終了までのブラウザstateサーバー受信",len(served))
    if len(requests)==len(served):
        print('順番で対応したサーバー受信−CDP開始ms',span(y['start']-1000*x['wall'] for x,y in zip(requests,served)))
    print('HTTP応答',Counter(x['status'] for x in b if x['kind']=='response'))
    probes = [x for x in h if x['kind']=='probe']
    print('probe',Counter(x['status'] for x in probes),'所要ms',span(x['at']-x['start'] for x in probes))
    resources = [x for x in n if x['kind']=='resources']
    applied = [x for x in n if x['kind']=='apply']
    print('Node',audit([x['seq'] for x in applied]),'間隔ms',gaps(applied,'ms'),'RSS bytes',span(x['rss'] for x in resources))

if __name__=='__main__':
    summarize()
