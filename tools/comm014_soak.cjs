// node tools/comm014_soak.cjs > docs/runs/comm014/events.jsonl
// 通信のみ。10秒ごとに新しい合成seqを発行し、別プロセスからも直接取得する。
const http = require('node:http'), vm = require('node:vm');
const {fork} = require('node:child_process');
const log = (kind, data) => console.log(JSON.stringify({at:Date.now(),kind,...data}));
const host = '127.0.0.1';
if (process.send) {
  let id = 0;
  function probe() {
    const start = Date.now(), n = ++id;
    const req = http.get({host,port:+process.argv[2],path:'/data/state.json',agent:false,
      headers:{'x-id':'p'+n}}, res => {
      let body = '';
      res.on('data', chunk => body += chunk);
      res.on('end',()=>process.send({start,n,status:res.statusCode,seq:JSON.parse(body).seq,end:Date.now()}));
    });
    req.setTimeout(5000,()=>req.destroy());
    req.on('error',e=>process.send({start,n,error:e.message}));
  }
  probe();
  const timer = setInterval(probe,2000);
  process.on('disconnect',()=>clearInterval(timer));
} else {
  const html = require('node:fs').readFileSync(__dirname+'/../viewer/index.html','utf8');
  const source = html.slice(html.indexOf('async function readData('),html.indexOf('async function pollStats('));
  let start, n = 0, last = 0;
  const elapsed = () => performance.now()-start;
  const server = http.createServer((req,res)=>{
    const seq = 1+Math.min(719,Math.floor(elapsed()/10000));
    const id = req.headers['x-id'];
    log('server',{id,seq});
    res.on('close',()=>log('close',{id,complete:res.writableFinished}));
    res.writeHead(200,{'Content-Type':'application/json'});
    res.end(JSON.stringify({seq,wall:Date.now()/1000}));
  });
  server.listen(0,host,async()=>{
    const port = server.address().port;
    start = performance.now();
    log('start',{port,node:process.version});
    const probe = fork(__filename,[String(port)]);
    probe.on('message',m=>log('probe',m));
    const ctx = vm.createContext({
      async fetch(path,opts){
        const id = 'v'+(++n);
        log('request',{id,ms:elapsed()});
        try {
          const res = await fetch('http://'+host+':'+port+path,{...opts,redirect:'error',headers:{'x-id':id}});
          log('headers',{id,status:res.status});
          return res;
        } catch(e) {log('error',{id,error:e.name});throw e;}
      },
      AbortController,URLSearchParams,location:{search:''},performance,setTimeout,clearTimeout,
      $:()=>({style:{}}),drawDensity(st){log('apply',{seq:st.seq,ms:elapsed()});last=st.seq;},
      updateBar(){},updatePeople(){},offline:0,lastSeq:0,cur:null,lastWall:0
    });
    vm.runInContext(source,ctx);
    const sample = ()=>log('resources',{ms:elapsed(),last,...process.memoryUsage(),cpu:process.cpuUsage()});
    sample();
    const resources = setInterval(sample,60000);
    const active = new Set();
    function tick(){
      const p = ctx.pollState().then(()=>{log('done',{last,offline:ctx.offline});active.delete(p);});
      active.add(p);
    }
    tick();
    const timer = setInterval(tick,2000);
    function finish(){
      if(elapsed()<7200000) return setTimeout(finish,7200000-elapsed()+1);
      clearInterval(timer);clearInterval(resources);
      probe.once('exit',async code=>{
        await Promise.all(active);
        sample();
        server.close(()=>log('end',{ms:elapsed(),code,n,last}));
      });
      probe.disconnect();
    }
    setTimeout(finish,7200000);
  });
}
