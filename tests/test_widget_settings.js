const test=require('node:test');
const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');
const read=name=>readFileSync(require('node:path').join(__dirname,'../web',name),'utf8');
const js=read('actions.js');
const fixture=new Function('call',[
  'const nodes={},ui=id=>nodes[id]??={},text=(id,s)=>ui(id).textContent=s,show=(id,v)=>ui(id).hidden=!v;',
  js.slice(js.indexOf('let widgetState='),js.indexOf('let foldedJob=')),
  js.slice(js.indexOf('function widgetControls('),js.indexOf('function syncWidget(')),
  js.slice(js.indexOf("ui('widget-visible').onchange="),js.indexOf("const pick=ui('desk-picker')")),
  "return {sync:widgetControls,visible:ui('widget-visible'),characters:ui('widget-characters'),",
  "  pinned:ui('widget-topmost'),drops:ui('widget-loot-drops'),warning:ui('widget-warning')};"
].join('\n'));

test('收获掉落默认打开，跟随小窗和角色可用性，单独记住选择',async()=>{
  assert.match(read('index.html'),/id="widget-loot-drops" role="switch" checked disabled[^>]*>收获掉落动画/);
  let revision=0, saved={visible:false,topmost:true,revision};
  const send=async(op,data)=>{
    assert.equal(op,'widget-settings');
    return saved={...data,revision:++revision};
  };
  const f=fixture(send);
  f.sync(saved);
  assert.ok(f.drops.checked&&f.drops.disabled);
  const change=async(control,checked)=>{
    control.checked=checked;
    await control.onchange();
  };
  await change(f.visible,true);
  assert.ok(f.drops.checked&&!f.drops.disabled);
  await change(f.drops,false);
  assert.deepEqual(saved,{visible:true,topmost:true,characters:true,lootDrops:false,revision:2});
  await change(f.pinned,false);
  await change(f.characters,false);
  assert.ok(!f.drops.checked&&f.drops.disabled);
  await change(f.visible,false);
  await change(f.visible,true);
  assert.ok(!f.drops.checked&&f.drops.disabled);
  await change(f.characters,true);
  const next=fixture(send);
  next.sync(saved);
  assert.ok(!next.drops.checked&&!next.drops.disabled);
  await change(next.drops,true);
  assert.ok(saved.lootDrops);
});

test('保存掉落设置时禁用重复提交，旧轮询及失败不能覆盖上次选择',async()=>{
  let finish;
  const f=fixture((op,data)=>new Promise((resolve,reject)=>{
    finish=()=>data.lootDrops?reject(new Error('写入失败')):resolve({...data,revision:6});
  }));
  const old={visible:true,topmost:false,characters:true,revision:5};
  f.sync(old);
  f.drops.checked=false;
  const pending=f.drops.onchange();
  assert.ok(f.drops.disabled&&f.visible.disabled&&f.characters.disabled&&f.pinned.disabled);
  finish();
  await pending;
  f.sync(old);
  assert.ok(!f.drops.checked&&!f.drops.disabled);
  f.drops.checked=true;
  const failed=f.drops.onchange();
  finish();
  await failed;
  assert.ok(!f.drops.checked&&!f.drops.disabled&&!f.warning.hidden);
  assert.equal(f.warning.textContent,'写入失败');
});

test('角色默认显示，关闭小窗和重新打开都保留隐藏选择',async()=>{
  assert.match(read('index.html'),/id="widget-characters" role="switch" checked disabled>显示咕哒子和玛修/);
  let revision=0;
  const f=fixture(async(op,data)=>{
    assert.equal(op,'widget-settings');
    return {...data,revision:++revision};
  });
  f.sync({visible:false,topmost:true,revision});
  assert.ok(f.characters.checked&&f.characters.disabled);
  f.visible.checked=true;
  await f.visible.onchange();
  assert.ok(f.characters.checked&&!f.characters.disabled);
  f.characters.checked=false;
  await f.characters.onchange();
  assert.ok(f.pinned.checked&&!f.characters.checked);
  f.visible.checked=false;
  await f.visible.onchange();
  assert.ok(f.characters.disabled&&!f.characters.checked);
  f.visible.checked=true;
  await f.visible.onchange();
  assert.ok(!f.characters.disabled&&!f.characters.checked);
  f.pinned.checked=false;
  await f.pinned.onchange();
  assert.ok(!f.pinned.checked&&!f.characters.checked);
});

test('保存失败回到最后成功的设置，旧轮询不会覆盖人物开关',async()=>{
  let revision=3;
  const f=fixture(async(op,data)=>{
    if(revision>3)throw new Error('连接中断');
    return {...data,revision:++revision};
  });
  const initial={visible:true,topmost:false,characters:true,revision};
  f.sync(initial);
  f.characters.checked=false;
  await f.characters.onchange();
  f.sync(initial);
  f.pinned.checked=true;
  await f.pinned.onchange();
  assert.ok(!f.pinned.checked&&!f.characters.checked&&!f.characters.disabled);
  assert.ok(!f.warning.hidden);
  assert.equal(f.warning.textContent,'连接中断');
});

test('等待保存时右键关闭小窗，后到的旧回执不会重新打开或锁住开关',async()=>{
  let finish;
  const f=fixture((op,data)=>new Promise(resolve=>{finish=()=>resolve({...data,revision:2});}));
  f.sync({visible:true,topmost:true,characters:true,revision:1});
  f.characters.checked=false;
  const pending=f.characters.onchange();
  assert.ok(f.characters.disabled&&f.pinned.disabled&&f.visible.disabled);
  f.sync({visible:false,topmost:true,characters:false,revision:3});
  finish();
  await pending;
  assert.ok(!f.visible.checked&&!f.visible.disabled);
  assert.ok(f.characters.disabled&&!f.characters.checked&&f.pinned.checked);
});
