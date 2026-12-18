// node tests/viewer_poll.test.cjs  通信・時刻・描画先だけを置換
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const html = require('node:fs').readFileSync(__dirname + '/../viewer/index.html', 'utf8');
const source = html.slice(html.indexOf('async function readData('), html.indexOf('async function pollStats('));

function setup(fetch) {
  const timers = new Map();
  const ctx = vm.createContext({
    fetch, AbortController, URLSearchParams, location:{search:''}, performance,
    setTimeout(fn, ms) { timers.set(fn, ms); return fn; },
    clearTimeout(fn) { timers.delete(fn); },
    $: () => ({style:{}}), drawDensity(){}, updateBar(){}, updatePeople(){},
    offline:0, lastSeq:0, cur:null, lastWall:0
  });
  vm.runInContext(source, ctx);
  return {ctx,timers};
}
const response = (seq, wall = Date.now()/1000) => ({ok:true,json:async()=>({seq,wall})});

for (const phase of ['headers','body']) {
  test('state stalls at ' + phase, async () => {
    let calls = 0;
    const {ctx,timers} = setup(async (_, {signal}) => {
      if (++calls > 1) return response(2);
      const wait = () => new Promise((_,reject) => signal?.addEventListener('abort',reject));
      return phase === 'headers' ? wait() : {ok:true,json:wait};
    });
    const pending = ctx.pollState();
    await new Promise(resolve => setImmediate(resolve));
    await ctx.pollState();
    assert.equal(calls, 1);
    assert.equal(timers.size, 1);
    for (const [expire,ms] of timers) { assert.ok(ms <= 10000); expire(); }
    await pending;
    assert.equal(ctx.lastSeq,0);
    await ctx.pollState();
    assert.equal(ctx.lastSeq,2);
    assert.equal(timers.size,0);
  });
}

test('2 hours of simulated state ticks, one context, no reload', async () => {
  let ms = 0, calls = 0, stalls = 0, lastChange = 0, maxGap = 0;
  const {ctx,timers} = setup(async (_, {signal}) => {
    calls++;
    if (ms && ms % 1980000 === 0) {
      stalls++;
      return new Promise((_,reject) => signal.addEventListener('abort',reject));
    }
    return response(1 + Math.floor(ms / 10000), ms / 1000);
  });
  ctx.Date = {now:()=>ms};
  let pending;
  for (; ms <= 7200000; ms += 2000) {
    const before = ctx.lastSeq;
    if (pending) {
      let expired = false;
      for (const [expire,remaining] of timers) {
        if (remaining <= 2000) { expire(); expired = true; }
        else timers.set(expire,remaining-2000);
      }
      if (expired) {
        await pending;
        pending = null;
      }
    }
    const tick = ctx.pollState();
    if (ms && ms % 1980000 === 0) pending = tick;
    else await tick;
    if (before !== ctx.lastSeq) {
      maxGap = Math.max(maxGap, ms-lastChange);
      lastChange = ms;
    }
  }
  console.log({calls, stalls, maxGap, seq:ctx.lastSeq});
  assert.equal(stalls,3);
  assert.equal(ctx.lastSeq,721);
  assert.ok(maxGap < 30000);
  assert.equal(timers.size,0);
});

test('image body timeout keeps old bitmap (real timer)', {timeout:15000}, async () => {
  const old = {};
  let aborted = false;
  const {ctx} = setup(async (_, {signal}) => ({
    ok:true, blob:() => new Promise((_,reject) => signal.addEventListener('abort',() => {
      aborted = true;
      reject();
    }))
  }));
  Object.assign(ctx,{setTimeout,clearTimeout});
  const start = performance.now();
  assert.equal(await ctx.img('/data/terrain.png', old),old);
  console.log('image abort ms', Math.round(performance.now()-start));
  assert.ok(aborted);
});
