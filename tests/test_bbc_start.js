// Invoke the actual start-button handler with in-memory UI and server stubs.
const test=require('node:test')
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const source=readFileSync(require('node:path').resolve(__dirname,'../web/actions.js'),'utf8')
const body=source.slice(source.indexOf('async function proceed(mode)'),source.indexOf('async function pause()'))
const make=new Function('options', [
  "const calls=[],el={},plan={},view={key:'plan',rec:{plan}},desk={};",
  "const ui=id=>el[id]??={value:'127.0.0.1:7555',checked:false};",
  "const text=(id,x)=>{ui(id).label=x},visiblePlan=()=>plan,accountOk=()=>true,number=()=>1;",
  "const localStorage={setItem(){},getItem(){return null}},worker=false,refreshRange=()=>{},report=()=>{},fmt=String;",
  "const autoDevice=options.autoDevice!==false,applyState=()=>{},banner=()=>{};",
  "let job={},processing=false,warning='',last;",
  "const call=async(op,d)=>{calls.push(op);",
  " if(op==='ensure-bbc'){if(options.stale)view.stale=true; return {ready:!options.offline,started:true,note:'waiting'}}",
  " if(op==='detect-device')return {serial:'emulator-5554'};",
  " if(op==='prepare'){options.req=d;return {ticket:'abc',events:[],title:'test',ownOnly:false,endOnCap:false,ack:!!options.pending,saved:{next:1},fixedSlots:options.mismatch?null:d.fixedSlots,locked:options.locked??[1,2],supportSlot:1}}",
  " if(op==='run')return {busy:true};throw Error(op)};",
  "const confirm=()=>{calls.push('review');return false};",
  "const confirmRotation=async(data,msg)=>{options.lines=msg;calls.push('confirm');return !options.cancel};",
  "const archive=async()=>calls.push('archive');",
  source.slice(source.indexOf('const slotNos='),source.indexOf('function refreshRange()')),
  body,
  "return {proceed,calls,el,get warning(){return warning},get processing(){return processing}}"
].join('\n'))

test('automatic start checks BBC before device discovery and confirms before run',async()=>{
  const app=make({})
  await Promise.all([app.proceed('auto'),app.proceed('auto')])
  assert.deepEqual(app.calls,['ensure-bbc','detect-device','prepare','confirm','archive','run'])
  assert.equal(app.el['rot-device'].value,'emulator-5554')
})
test('manual device still starts BBC, cancel never issues a run',async()=>{
  const app=make({autoDevice:false,cancel:true})
  await app.proceed('auto')
  assert.deepEqual(app.calls,['ensure-bbc','prepare','confirm'])
  assert.equal(app.processing,false)
})
test('review of unresolved progress cannot be skipped',async()=>{
  const app=make({pending:true})
  await app.proceed('auto')
  assert.deepEqual(app.calls,['ensure-bbc','detect-device','prepare','review'])
})
test('no run when device is offline or plan changes during startup',async()=>{
  for(const options of [{offline:true},{stale:true}]){
    const app=make(options)
    await app.proceed('auto')
    assert.deepEqual(app.calls,['ensure-bbc'])
    assert.ok(app.warning)
    assert.equal(app.processing,false)
  }
})
test('checking or editing the team does not auto-start BBC',async()=>{
  for(const mode of ['check','team']){
    const app=make({})
    await app.proceed(mode)
    assert.equal(app.calls[0],'detect-device')
    assert.equal(app.calls.includes('ensure-bbc'),false)
    assert.equal(app.calls.at(-1),'run')
  }
})

test('custom confirmation includes mandatory support without overriding chosen pins',async()=>{
  const opts={}
  const app=make(opts)
  app.el['rot-custom']={checked:true}
  app.el['rot-fix-2']={checked:true}
  await app.proceed('auto')
  assert.deepEqual(opts.req.fixedSlots,[2])
  assert.match(opts.lines.join(' '),/固定第 1、2 位（含第 1 位助战）。轮换第 3、4、5、6 位/)
  assert.equal(app.calls.at(-1),'run')
})
test('empty custom selection differs from default, stale backend stops before confirmation',async()=>{
  const opts={mismatch:true}
  const app=make(opts)
  app.el['rot-custom']={checked:true}
  await app.proceed('auto')
  assert.deepEqual(opts.req.fixedSlots,[])
  assert.equal(app.calls.at(-1),'prepare')
  assert.match(app.warning,/设置有变/)
})
const makeSlots=new Function('call',[
  "const el={},view={key:'a'},job={},processing=false,cache=new Map();",
  "const ui=id=>el[id]??={checked:false},text=(id,msg)=>ui(id).msg=msg;",
  "const localStorage={getItem:k=>cache.get(k),setItem:(k,v)=>cache.set(k,v)};",
  "const refreshRange=()=>updateSlots(false);",
  source.slice(source.indexOf('const slotNos='),source.indexOf('function refreshRange()')),
  "refreshRange();return {ui,view,updateSlots,selectedSlots,rememberSlots,readScriptSlots};"
].join('\n'))
test('script pins can include reserves and are remembered only on that plan',async()=>{
  const app=makeSlots(async op=>{assert.equal(op,'read-slots');return {locked:[2,3,5],support:3}})
  assert.equal(app.selectedSlots(),null)
  app.ui('rot-custom').checked=true
  app.rememberSlots()
  assert.deepEqual(app.selectedSlots(),[1,2,3])
  await app.readScriptSlots()
  assert.deepEqual(app.selectedSlots(),[2,3,5])
  assert.match(app.ui('rot-slot-readout').msg,/第 3 位助战/)
  app.view.key='b'
  app.updateSlots(false)
  assert.equal(app.selectedSlots(),null)
  app.view.key='a'
  app.updateSlots(true)
  assert.deepEqual(app.selectedSlots(),[2,3,5])
  assert.equal(app.ui('rot-fix-5').disabled,true)
})
test('late BBC response cannot change another plan',async()=>{
  let resolve
  const app=makeSlots(()=>new Promise(r=>{resolve=r}))
  app.ui('rot-custom').checked=true
  app.rememberSlots()
  const read=app.readScriptSlots()
  app.view.key='b'
  app.updateSlots(false)
  resolve({locked:[4,5],support:4})
  await read
  assert.equal(app.selectedSlots(),null)
  app.view.key='a'
  app.updateSlots(false)
  assert.deepEqual(app.selectedSlots(),[1,2,3])
})
