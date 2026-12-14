const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const ts=require('typescript');
for(const extension of ['.ts','.tsx'])require.extensions[extension]=(module,file)=>module._compile(
  ts.transpileModule(fs.readFileSync(file,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,file);
const {watchTranslations}=require('../src/lib/translation-polling.ts');
const {ApiError}=require('../src/lib/api.ts');
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const result=(status)=>({version:2,complete:status==='completed',chunks:[{chunk_id:'c1',status,original:'source',text:status==='completed'?'saved':null}]});

function setup(responses, body={}) {
  const timers=new Map(),calls=[],values=[],errors=[];
  let timerId=0;
  const stop=watchTranslations('/translations',{language:'ja',chunk_ids:['c1'],...body},v=>values.push(v),e=>errors.push(e),{
    request:async(...args)=>{
      calls.push(args);
      const value=responses.shift();
      if(value instanceof Error)throw value;
      return typeof value==='function'?value(...args):value;
    },
    schedule:(fn,ms)=>{const id=++timerId;timers.set(id,{fn,ms});return id;},
    cancel:id=>timers.delete(id),
  });
  const next=async()=>{
    const [id,timer]=[...timers].sort((a,b)=>a[1].ms-b[1].ms)[0];
    timers.delete(id);timer.fn();await tick();
  };
  return {stop,next,timers,calls,values,errors};
}

test('Reads original/cache first, requests missing work and pins the version',async()=>{
  const run=setup([result('missing'),result('queued'),result('completed')]);
  await tick();
  assert.equal(run.calls[0][1].method,undefined);
  assert.equal(run.values[0].chunks[0].original,'source');
  await run.next();
  assert.equal(run.calls[1][1].method,'POST');
  assert.equal(JSON.parse(run.calls[1][1].body).version,2);
  await run.next();
  assert.equal(run.values.at(-1).chunks[0].text,'saved');
  assert.equal(run.timers.size,0);
});

test('An active lease is polled with GET without launching duplicate work',async()=>{
  const run=setup([result('running'),result('completed')]);
  await tick();await run.next();
  assert.equal(run.calls[1][1].method,undefined);
  assert.ok(run.calls[1][0].includes('version=2'));
  assert.equal(run.timers.size,0);
});

test('Transient POST failure retains original passages and resumes the same request',async()=>{
  const run=setup([result('missing'),new TypeError('network interrupted'),result('completed')]);
  await tick();await run.next();
  assert.equal(run.values.length,1);
  assert.ok(run.errors.at(-1));
  await run.next();
  assert.equal(run.calls[2][1].method,'POST');
  assert.equal(run.values.at(-1).complete,true);
  assert.equal(run.errors.at(-1),undefined);
});

test('Repeated transport failures stop after three retries',async()=>{
  const run=setup(Array.from({length:4},()=>new ApiError('unavailable',503)));
  await tick();
  for(let i=0;i<3;i++)await run.next();
  assert.equal(run.calls.length,4);
  assert.equal(run.timers.size,0);
});

test('Permission and stale-source errors are terminal',async()=>{
  for(const status of [401,403,404,409,422]){
    const run=setup([new ApiError('denied',status)]);
    await tick();
    assert.equal(run.calls.length,1);
    assert.equal(run.timers.size,0);
  }
});

test('Completed, blocked and exhausted translations never trigger POST',async()=>{
  for(const status of ['completed','blocked','failed']){
    const run=setup([result(status)]);
    await tick();
    assert.equal(run.calls.length,1);
    assert.equal(run.timers.size,0);
  }
});

test('Explicit retry resets once and is not replayed after an uncertain network response',async()=>{
  const run=setup([result('failed'),new TypeError('lost response'),result('completed')],{retry_failed:true});
  await tick();await run.next();
  assert.equal(JSON.parse(run.calls[1][1].body).retry_failed,true);
  await run.next();
  assert.equal(JSON.parse(run.calls[2][1].body).retry_failed,false);
  assert.equal(run.values.at(-1).complete,true);
  assert.equal(run.timers.size,0);
});

test('Switching selection aborts the request and ignores its late response',async()=>{
  let complete;
  const pending=new Promise(resolve=>{complete=resolve;});
  const run=setup([()=>pending]);
  run.stop();
  assert.equal(run.calls[0][1].signal.aborted,true);
  complete(result('missing'));await tick();
  assert.equal(run.values.length,0);
  assert.equal(run.timers.size,0);
});

test('A hung request is aborted and then retried within the bounded retry budget',async()=>{
  const run=setup([(_path,options)=>new Promise((_,reject)=>{
    options.signal.addEventListener('abort',()=>reject(new DOMException('Timeout','AbortError')));
  }),result('completed')]);
  await tick();await run.next();
  assert.equal(run.calls[0][1].signal.aborted,true);
  await run.next();
  assert.equal(run.values.at(-1).complete,true);
  assert.equal(run.timers.size,0);
});

test('Browser timers receive no foreign receiver when opening and closing a citation',async()=>{
  function timer() {
    'use strict';
    assert.equal(this,undefined);
    return 1;
  }
  const values=[];
  const stop=watchTranslations('/translations',{language:'ja'},v=>values.push(v),()=>{},{
    request:async()=>result('completed'),schedule:timer,cancel:timer,
  });
  await tick();
  assert.equal(values.length,1);
  stop();
});
