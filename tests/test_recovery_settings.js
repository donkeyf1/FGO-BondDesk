const test=require('node:test');
const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');
const {resolve}=require('node:path');
const html=readFileSync(resolve(__dirname,'../web/index.html'),'utf8');
const js=readFileSync(resolve(__dirname,'../web/actions.js'),'utf8');
const body=js.slice(js.indexOf('function dsAvailability()'),js.indexOf("dlg.addEventListener('close',()=>{if(ui('ds-key')"));
function setup(state={}){
  const controls={},calls=[],messages=[],dialog={accept:true};
  const ui=id=>controls[id]??={value:'',checked:false};
  const text=(id,v)=>ui(id).textContent=v;
  const call=async(op,data)=>{
    calls.push({op,data});
    if(op==='ds-save')state={...state,...data,saved:true,screenNotice:data.screenConfirmed||state.screenNotice};
    if(op==='ds-clear')state={enabled:false};
    return state;
  };
  const confirm=s=>{messages.push(s);return dialog.accept;};
  const [options,migrate]=new Function('ui','call','text','confirm','job','dlg','document',body+'\nreturn [dsOptions,migrateGameScreen];')(ui,call,text,confirm,{busy:false},{open:false},{hidden:false});
  return {ui,options,calls,messages,dialog,migrate};
}

test('主界面实际绑定时显示升级提示，无需打开设置也不会修改配置',async()=>{
  const controls={},ops=[];
  const ui=id=>controls[id]??={hidden:true,addEventListener(){}};
  const call=async op=>{ops.push(op);return {enabled:true};};
  const src=js.slice(js.indexOf('function connectData(){'),js.indexOf('const snapshots=new WeakMap()'));
  const bind=new Function('ui','call','document','renderAccount','saveWidget','readPaper','choose','clearLink',
      src+'\nreturn connectData;')(ui,call,{querySelector:ui},()=>{},()=>{});
  bind();
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(ops,['ds-status']);
  assert.equal(ui('ds-screen-upgrade').hidden,false);
  assert.doesNotMatch(js.slice(js.indexOf('async function init(){')),/migrateGameScreen\(/);
});

test('首次发送完整游戏画面需先提示，取消不写入，重复保存不重复提示',async()=>{
  const {ui,options,calls,messages,dialog}=setup();
  await options('ds-status');
  assert.equal(ui('ds-mask-game').checked,false);
  ui('ds-enabled').checked=true;
  ui('ds-enabled').onchange();
  assert.equal(ui('ds-mask-game').disabled,false);
  dialog.accept=false;
  await options('ds-save');
  assert.equal(calls.length,1);
  assert.match(messages[0],/完整游戏画面.*好友/);
  dialog.accept=true;
  await options('ds-save');
  assert.equal(calls.at(-1).data.screenConfirmed,true);
  await options('ds-save');
  assert.equal(messages.length,2);
  ui('ds-mask-game').checked=true;
  await options('ds-save');
  assert.equal(messages.length,2);
  ui('ds-mask-game').checked=false;
  await options('ds-save');
  assert.equal(messages.length,3);
});
test('升级时不打断运行，首次保存选择画面范围，测试连接不触发授权',async()=>{
  for(const maskGame of [true,false]){
    const {migrate,calls,ui,messages,options}=setup({enabled:true,saved:true});
    await options('ds-test');
    assert.equal(messages.length,0);
    await migrate();
    assert.equal(messages.length,0);
    assert.equal(ui('ds-screen-upgrade').hidden,false);
    assert.equal(calls.at(-1).op,'ds-status');
    await options('ds-status');
    ui('ds-mask-game').checked=maskGame;
    await options('ds-save');
    assert.equal(calls.at(-1).data.maskGame,maskGame);
    assert.equal(calls.at(-1).data.screenConfirmed,true);
    assert.equal(ui('ds-screen-upgrade').hidden,true);
    await migrate();
    assert.equal(messages.length,1);
  }
});

test('AI 恢复两个授权默认关闭，旧版设置不隐式授权',async()=>{
  for(const key of ['ds-takeover','ds-restart']){
    const input=html.match(new RegExp('<input id="'+key+'"[^>]*>'))[0];
    assert.match(input,/disabled/);
    assert.doesNotMatch(input,/checked/);
  }
  const {ui,options}=setup({enabled:true,saved:true});
  await options('ds-status');
  assert.equal(ui('ds-takeover').checked,false);
  assert.equal(ui('ds-restart').checked,false);
  assert.equal(ui('ds-timeout').disabled,true);
  assert.equal(ui('ds-timeout').value,8);
});
test('保存可单独授权超时，连接测试不改设置，清除后关闭',async()=>{
  const {ui,options,calls}=setup({enabled:false});
  await options('ds-status');
  assert.ok(ui('ds-takeover').disabled);
  ui('ds-enabled').checked=true;
  ui('ds-enabled').onchange();
  assert.equal(ui('ds-restart').disabled,false);
  ui('ds-takeover').checked=true;
  ui('ds-takeover').onchange();
  assert.equal(ui('ds-timeout').disabled,false);
  ui('ds-timeout').value='18';
  await options('ds-test');
  assert.equal(calls.at(-1).data.stallMinutes,undefined);
  await options('ds-save');
  assert.deepEqual(calls.at(-1).data,{enabled:true,token:'',bbcTakeover:true,restartGame:false,stallMinutes:18,maskGame:false,screenConfirmed:true});
  ui('ds-restart').checked=true;
  await options('ds-save');
  assert.equal(calls.at(-1).data.restartGame,true);
  await options('ds-clear');
  assert.equal(ui('ds-restart').checked,false);
  assert.equal(ui('ds-takeover').checked,false);
  assert.equal(ui('ds-timeout').disabled,true);
});
test('禁用主开关时不保留隐式权限，分钟超界不写入',async()=>{
  const {ui,options,calls}=setup({enabled:true,bbcTakeover:true,restartGame:true,stallMinutes:3});
  await options('ds-status');
  for(const value of ['2','61','3.3','', 'NaN']){
    ui('ds-timeout').value=value;
    await options('ds-save');
    assert.match(ui('ds-message').textContent,/整数分钟/);
    assert.equal(calls.length,1);
  }
  ui('ds-enabled').checked=false;
  ui('ds-enabled').onchange();
  await options('ds-save');
  assert.equal(calls.at(-1).data.bbcTakeover,false);
  assert.equal(calls.at(-1).data.restartGame,false);
});
