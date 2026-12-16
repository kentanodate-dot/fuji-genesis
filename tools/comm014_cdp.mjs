// Node 22+。専用ページだけを計測し、ページの再読み込みは行わない。
const [debug, server] = process.argv.slice(2).map(Number);
const local = port => 'http://127.0.0.1:'+port;
const pages = async () => (await fetch(local(debug)+'/json',{signal:AbortSignal.timeout(3000)})).json();
const page = (await pages()).find(p=>p.type==='page' && p.url==='about:blank');
const ws = new WebSocket('ws://127.0.0.1:'+debug+'/devtools/page/'+page.id);
const log = (kind,data)=>console.log(JSON.stringify({at:Date.now(),kind,...data}));
let id = 0;
const pending = new Map();
function send(method,params={}){
  return new Promise((resolve,reject)=>{
    pending.set(++id,{resolve,reject});
    ws.send(JSON.stringify({id,method,params}));
  });
}
ws.onmessage = ({data})=>{
  const {id,method,params:p,result,error} = JSON.parse(data);
  if(id){
    const cb = pending.get(id);
    pending.delete(id);
    return error ? cb.reject(Error(error.message)) : cb.resolve(result);
  }
  if(method==='Network.requestWillBeSent')
    log('request',{id:p.requestId,url:new URL(p.request.url).pathname,t:p.timestamp,wall:p.wallTime});
  if(method==='Network.responseReceived') log('response',{id:p.requestId,status:p.response.status,t:p.timestamp});
  if(method==='Network.loadingFinished'||method==='Network.loadingFailed')
    log(method,{id:p.requestId,t:p.timestamp,error:p.errorText});
  if(method==='Page.frameNavigated') log('navigation',{loader:p.frame.loaderId});
  if(method==='Runtime.exceptionThrown') log('exception',{msg:p.exceptionDetails.exception?.description});
  if(method==='Runtime.bindingCalled') log('page',JSON.parse(p.payload));
};
await new Promise((resolve,reject)=>{ws.onopen=resolve;ws.onerror=reject;});
for(const domain of ['Network','Page','Runtime']) await send(domain+'.enable');
await send('Runtime.addBinding',{name:'record014'});
await send('Page.addScriptToEvaluateOnNewDocument',{source:`
  const emit014 = x=>record014(JSON.stringify({wall:Date.now(),tick:performance.now(),...x}));
  const original014 = window.setInterval;
  window.setInterval = function(fn,ms,...args){
    if(fn.name!=='pollState') return original014(fn,ms,...args);
    return original014(async ()=>{
      emit014({stage:'start'});
      try {await fn()} finally {emit014({stage:'end',seq:lastSeq,offline})}
    },ms);
  };
  addEventListener('DOMContentLoaded',()=>{
    const draw=drawDensity;
    drawDensity=function(st){emit014({stage:'apply',seq:st.seq});return draw(st)};
    const add=seen.add.bind(seen);
    seen.add=function(e){emit014({stage:'event',e});return add(e)};
  });
`});
await send('Page.navigate',{url:local(server)+'/?hb=1'});
const start = performance.now();
async function sample(){
  try {
    const title = (await pages()).find(p=>p.id===page.id)?.title;
    const {result,exceptionDetails} = await send('Runtime.evaluate',{
      expression:'({wall:Date.now(),drawn,lastSeq,offline,evNext,count:seen.size,heap:performance.memory.usedJSHeapSize,nodes:document.getElementsByTagName("*").length})',
      returnByValue:true});
    log('sample',{title,...result.value,error:exceptionDetails?.text});
  } catch(e){log('sampleError',{error:e.message});}
}
const timer = setInterval(sample,5000);
while(performance.now()-start<7200000) await new Promise(r=>setTimeout(r,Math.max(1,7200000-performance.now()+5+start)));
clearInterval(timer);
await sample();
log('end',{elapsed:performance.now()-start});
ws.close();
