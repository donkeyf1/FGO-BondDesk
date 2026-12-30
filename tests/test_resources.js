const test=require('node:test'), assert=require('node:assert/strict');
const engine=require('../web/engine.js')();
const webSource=file=>require('node:fs').readFileSync(require('node:path').join(__dirname,'../web',file),'utf8');
function accountFooter(account,read=async()=>null){
  const js=webSource('actions.js');
  const fields={};
  const api=Function('account','fmtTime','desk','accountDemo','text','show','call','savePlannerCache',
    js.slice(js.indexOf('let folderSource='),js.indexOf('let stockKey='))+
    ';return {sourceInfo,renderSource,lookupSource,rememberSource};')(
    account,String,{items:{folder:{ok:true}}},false,(k,v)=>fields[k]=v,(k,v)=>fields[k+'Visible']=v,read,()=>{});
  return {...api,fields};
}
test('账号底栏分开显示最新抓包、已载入文件和用于规划的估算记录',()=>{
  const m={stamp:101,profile:'a',captureName:'C:\\folder\\old.json',captureSource:'history',manual:true};
  const {fields,renderSource,rememberSource}=accountFooter({rotation:m});
  rememberSource(m,{latestStamp:222,latestName:'new.txt',captureName:'duplicate.json'});
  assert.equal(fields['source-capture'],'222');
  assert.equal(fields['source-estimate'],'暂无估算');
  assert.equal(fields['source-mode'],'历史抓包');
  assert.equal(fields['source-file'],'old.json');
  assert.match(fields['source-newer'],/101.+new\.txt/);
  assert.equal(fields['source-detailsVisible'],false);
  const rec='a'.repeat(24);
  Object.assign(m,{estimate:true,estimateAt:233,fromKey:rec,changes:{[rec]:{},'../bad':{}},usedLanterns:1});
  renderSource();
  assert.equal(fields['source-estimate'],'233');
  assert.match(fields['source-mode'],/周回估算/);
  assert.equal(fields['source-records'],rec+'.json\n梦火开放回执');
  m.estimateAt=239;
  renderSource();
  assert.equal(fields['source-estimate'],'239');
  assert.equal(fields['source-capture'],'222');
});
test('旧缓存仅补同账号同时间的抓包文件名，迟到的目录查询不能切换账号',async()=>{
  const m={stamp:108,profile:'aa'},account={rotation:m};
  let deliver;
  const {lookupSource,fields,rememberSource,renderSource}=accountFooter(account,()=>new Promise(r=>deliver=r));
  rememberSource(m,{captureName:'toplogin.txt',latestStamp:108});
  assert.equal(m.captureName,'toplogin.txt');
  const pending=lookupSource(m);
  account.rotation={stamp:240,profile:'bb',previousEstimateAt:202,captureName:'base.json'};
  renderSource();
  deliver({latestStamp:333,latestName:'other.json'});await pending;
  assert.equal(fields['source-capture'],'240');
  assert.equal(fields['source-file'],'base.json');
  assert.equal(fields['source-estimate'],'202（未使用）');
  assert.equal(fields['source-newerVisible'],false);
  account.rotation=null;renderSource();
  assert.equal(fields['paper-sourceVisible'],false);
});
test('窗口关闭使用通过鉴权的 keepalive，切后台和取消退出不会误关，恢复时换新标识',()=>{
  const listeners={},sent=[],timers=new Set(),token='d'.repeat(64);
  require('node:vm').runInNewContext(webSource('bootstrap.js'),{
    crypto:require('node:crypto').webcrypto,location:{hash:''},sessionStorage:{getItem:()=>token},
    setInterval:fn=>{timers.add(fn);return fn;},clearInterval:fn=>timers.delete(fn),
    addEventListener:(name,fn)=>listeners[name]=fn,
    fetch:async(url,opts)=>{sent.push({url,opts,...JSON.parse(opts.body)});return {status:200};}
  });
  listeners.pageshow();listeners.visibilitychange?.();listeners.beforeunload?.();
  assert.equal(timers.size,1);
  assert.equal(sent.length,1);
  assert.equal(sent[0].op,'window-open');
  assert.match(sent[0].window,/^[a-f0-9]{32}$/);
  listeners.pagehide();listeners.pagehide();
  assert.equal(timers.size,0);
  assert.equal(sent.length,2);
  assert.equal(sent[1].op,'window-close');
  assert.equal(sent[1].window,sent[0].window);
  assert.equal(sent[1].opts.keepalive,true);
  assert.equal(sent[1].opts.headers['X-Plan-Key'],token);
  listeners.pageshow({persisted:true});
  assert.notEqual(sent[2].window,sent[0].window);
});
const sample={userGame:[{userId:1,lv:'55',actMax:'100',freeStone:'12',chargeStone:'8'}],
  userItem:[100,101,102,103,104].map((itemId,i)=>({userId:'1',itemId:String(itemId),num:String(i)}))};
test('按登录回满时刻估算初始 AP，已有结算或不确定时不回到抓包起点',()=>{
  const js=webSource('actions.js');
  const ap=Function(js.slice(js.indexOf('function remainingAp('),js.indexOf('function currentStock('))+';return remainingAp;')();
  const stamp=1800000000;
  const read=actRecoverAt=>engine.readResources({userGame:[{actMax:147,actRecoverAt}]});
  const m={stamp,resources:read(String(stamp+7500))};
  for(const [sec,want] of [[0,122],[299,122],[300,123],[1450,126],[7500,147],[8000,147]])
    assert.equal(ap(m,147,stamp+sec),want);
  for(const value of [null,0,1.8e12,{},'invalid',' 1800007500','1800007500.0',true])
    assert.equal(read(value).actRecoverAt,undefined);
  for(const extra of [{estimate:true},{captureNotice:'跨抓包'},{changes:{k:{runs:1}}},{resources:read(stamp+90000)}])
    assert.equal(ap({...m,...extra},147,stamp),null);
  assert.equal(ap({...m,apBalance:{maximum:147,balance:0}},147,stamp+1000),0);
  assert.equal(ap(m,140,stamp),null);
});
test('估算首选苹果跟随 BBC，手动改选后保留，不能从 BBC 开启碎石',()=>{
  const js=webSource('actions.js');
  const nodes={},ui=k=>nodes[k]??={value:'',checked:false};
  const h=Function('ui',js.slice(js.indexOf('let stockKey='),js.indexOf('function applyApProgress('))+
    ';return {syncAppleHint,manual(){manualPref=true}}')(ui);
  for(const [i,kind] of ['gold','silver','blue','copper'].entries()){
    h.syncAppleHint(kind);assert.equal(ui('rot-pref').value,String(i));
  }
  h.syncAppleHint('stone');
  assert.equal(ui('rot-pref').value,'3');assert.equal(ui('rot-stone').checked,false);
  h.manual();ui('rot-pref').value='2';h.syncAppleHint('silver');assert.equal(ui('rot-pref').value,'2');
});
test('userItem 103 is a sapling and zero inventory is retained',()=>{
  assert.deepEqual(engine.readResources(sample),{level:55,max:100,quartz:20,free:12,paid:8,apples:[0,1,4,2],lanterns:null});
});
test('梦火只读取同账号 1000 号道具，0 个、未同步和重复条目分别处理',()=>{
  const item={userId:'1',itemId:'1000',num:'5'};
  const capture=(...items)=>engine.readResources({...sample,userItem:[...sample.userItem,...items]}).lanterns;
  assert.equal(capture(item,{...item,itemId:1001},{...item,userId:'2'}),5);
  assert.equal(capture({...item,num:0}),0);
  assert.equal(capture({...item,num:-1}),null);
  assert.equal(capture({...item,itemId:1001}),null);
  assert.equal(capture(item,item),null);
  assert.equal(engine.readResources({userGame:[{}],userItem:[{itemId:1000,num:'0'}]}).lanterns,0);
});
test('file import and reduced directory snapshot match',()=>{
  const t={...sample,userItem:[...sample.userItem,{userId:1,itemId:1000,num:7}],userSvtCollection:[{userId:1,svtId:123,status:2,friendship:0,friendshipRank:0,friendshipExceedCount:0}]};
  for(const raw of [JSON.stringify([t]),Buffer.from(JSON.stringify({cache:{replaced:t}})).toString('base64')]){
    const metadata={};
    engine.readCaptureText(raw,{servants:[{id:123,variants:{0:{}}}],ces:[]},metadata);
    assert.deepEqual(metadata.resources,engine.readResources(t));
    assert.equal(metadata.resources.lanterns,7);
  }
});
test('do not mix other players, missing fruit or duplicate stacks',()=>{
  const s=engine.readResources({...sample,userItem:[...sample.userItem,{userId:2,itemId:101,num:55},{itemId:104,num:1}]});
  assert.deepEqual(s.apples,[0,1,null,2]);
  assert.equal(engine.readResources({userGame:[{}]}),null);
  assert.equal(engine.readResources({userGame:[{stone:0}]}).quartz,0);
});
test('stock renders once per capture, never turns on stones',()=>{
  const js=require('node:fs').readFileSync(require('node:path').join(__dirname,'../web/actions.js'),'utf8');
  const account={rotation:{profile:'a',stamp:99,resources:engine.readResources(sample)}},controls={};
  const ui=k=>controls[k]??=( {value:'',checked:false} );
  const fill=Function('ui','account','text','show','accountDemo','fmt','fmtTime',js.slice(js.indexOf('let stockKey='),js.indexOf('function renderAccount()'))+';return fillStock;')(ui,account,()=>{},()=>{},false,String,String);
  fill();assert.equal(ui('rot-apmax').value,100);assert.equal(ui('rot-stock2').value,4);assert.equal(ui('rot-stone').checked,false);
  ui('rot-stock2').value=30;fill();assert.equal(ui('rot-stock2').value,30);
  account.rotation.apBalance={maximum:100,balance:60};
  fill();assert.equal(ui('rot-apnow').value,60);
  account.rotation.apBalance={maximum:150,balance:110};
  fill();assert.equal(ui('rot-apnow').value,0);
  account.rotation={stamp:100,profile:'b'};fill();assert.equal(ui('rot-stock2').value,'');
  assert.equal(ui('rot-apnow').value,0);
});

// Mount the real control on a small in-memory DOM. No account or device is read.
function mountEmbers(){
  const nodes={};
  function createElement(tag){
    return {tag,children:[],value:'',setAttribute(){},
      set id(id){nodes[id]=this;this._id=id},get id(){return this._id},
      append(...items){this.children.push(...items)},
      replaceChildren(...items){this.children=items;if(tag==='select')this.value=''}};
  }
  nodes['rot-embers']=createElement('div');
  let next=[],edit;
  const BDShelf={roster:()=>new Map([[1,{}],[2,{}]]),validTargets:require('../web/shelf.js').validTargets,picker:(_,save)=>save(next),
    queue:(list,_,changed)=>{edit=fn=>{fn(list);changed()};return createElement('div')}};
  const source=require('node:fs').readFileSync(require('node:path').join(__dirname,'../web/embers.js'),'utf8');
  const owner={};
  Function('document','BDShelf','globalThis',source)({createElement,getElementById:id=>nodes[id]},BDShelf,owner);
  const node=id=>nodes['ember-'+id];
  const change=(id,value)=>{
    const el=node(id);
    el[el.type==='checkbox'?'checked':'value']=value;
    el.onchange();
  };
  return {ui:owner.emberUI,node,change,choose:team=>{next=team;nodes['bd-open'].onclick()},edit:fn=>edit(fn)};
}

test('优先强化仅在同时启用存放时可选，切换顺序后重新确认，变还仍沿用 BBC 范围',()=>{
  const {ui,node,change,choose}=mountEmbers();
  change('store5',true);change('sell5',true);change('train',true);
  choose([{id:1,level:90}]);change('train-first',true);
  change('train-authorize',true);change('authorize',true);
  const saved=ui.preferences();
  assert.equal(ui.options().trainFirst,true);
  assert.deepEqual(ui.options().stars,[4,5]);
  assert.equal(node('sell3').checked,true);
  assert.match(ui.describe(),/BBC 强化指定从者.*放入保管室.*保管室满后.*全部一至五星/);
  ui.restore(saved,ui.training());
  assert.equal(ui.options().trainAuthorized,true);
  assert.equal(ui.options().authorized,true);
  change('train-first',false);
  assert.equal(ui.options().authorized,false);
  assert.equal(ui.options().trainAuthorized,undefined);
  assert.equal(ui.options().trainFirst,undefined);
});

test('BBC independent storage, sale and feeding rows cover every combination without a limit',()=>{
  for(const storage of [0,4,5])for(const sell of [0,3,4,5])for(const train of [false,true]){
    const {ui,node,change,choose}=mountEmbers();
    for(const id of ['mode','native-range','engine','limit'])assert.equal(node(id),undefined);
    if(storage)change('store'+storage,true);
    if(sell)change('sell'+sell,true);
    if(train){
      change('train',true);
      choose([{id:1,level:90}]);
      change('train-authorize',true);
    }
    const mode=sell?(storage?'both':'sell'):storage?'store':train?'train':'stop';
    const storeStars=storage===4?[4,5]:[5];
    const stars=sell?(sell===5?[4,5]:[sell]):storage?storeStars:train?[4,5]:[4];
    const expected={mode,stars,limit:0,authorized:false};
    if(mode!=='stop')expected.nativeBBC=true;
    if(mode==='both')expected.storeStars=storeStars;
    if(sell)expected.qpOverflow=false;
    if(train)expected.trainAuthorized=true;
    assert.deepEqual(ui.options(),expected);
    if(sell){
      change('authorize',true);
      expected.authorized=true;
      assert.match(ui.describe(),{3:/变还一至三星种火/,4:/变还一至四星种火，不限张数/,5:/变还全部一至五星种火/}[sell]);
    }
    if(storage)assert.match(ui.describe(),storage===5?/将五星种火放入/:/将四、五星种火放入/);
    if(train)assert.match(ui.describe(),storage?/放入保管室.*保管室满后，BBC 强化指定从者/:/BBC 强化指定从者/);
    if(train&&sell)assert.match(ui.describe(),/强化指定从者.*变还/);
    if(mode==='stop')assert.match(node('note').textContent,/暂停任务/);
    assert.doesNotMatch(ui.describe(),/63 张|105 张/);
    const fresh=mountEmbers().ui;
    fresh.restore(JSON.parse(JSON.stringify(ui.preferences())),ui.training());
    assert.deepEqual(fresh.options(),expected);
  }
});

test('star boxes reflect BBC behavior and never expand an authorization',()=>{
  const {ui,node,change}=mountEmbers();
  change('store4',true);
  assert.equal(node('store5').checked,true);
  assert.equal(node('sell4').checked,false);
  change('sell5',true);
  assert.equal(node('sell4').checked,true);
  change('authorize',true);
  change('sell5',false);
  assert.equal(node('sell4').checked,true);
  assert.equal(ui.options().authorized,false);
  change('store4',false);
  change('authorize',true);
  assert.deepEqual(ui.options(),{mode:'both',stars:[4],storeStars:[5],limit:0,nativeBBC:true,authorized:true,qpOverflow:false});
  assert.match(node('note').textContent,/存放五星.*变还一至四星/);
  change('store5',false);
  assert.equal(ui.options().mode,'sell');
  assert.equal(ui.options().authorized,false);
  change('authorize',true);
  change('sell5',true);
  assert.equal(ui.options().authorized,false);
  change('sell4',false);
  assert.equal(node('sell5').checked,false);
  assert.deepEqual(ui.options().stars,[3]);
  change('sell3',false);
  assert.equal(ui.options().mode,'stop');
  change('store4',true);
  change('store5',false);
  assert.equal(node('store4').checked,false);
});

test('older precise and shared-star BBC preferences keep targets but cannot grant new permissions',()=>{
  const {ui,node,change}=mountEmbers();
  const team=[{id:1,level:80}];
  for(const saved of [
    {mode:'both',stars:[5],limit:63,authorized:true},
    {mode:'both',stars:[4],limit:0,nativeBBC:true,authorized:true,trainAuthorized:true,
      saleScope:'bbc/both/4',trainingScope:'bbc/both/4/[[1,80]]'},
    {mode:'sell',stars:[4,5],limit:0,nativeBBC:true,authorized:true,trainAuthorized:true,
      saleScope:'bbc/sell/4+5',trainingScope:'bbc/sell/4+5/[[1,80]]'}
  ]){
    ui.restore(saved,team);
    assert.deepEqual(ui.training(),team);
    assert.equal(ui.options().authorized,false);
    assert.equal(ui.options().trainAuthorized,undefined);
  }
  change('store5',true);
  change('authorize',true);change('train-authorize',true);
  ui.block(true);
  assert.ok(['store4','store5','sell3','sell4','sell5','qp-overflow','authorize','train','train-authorize'].every(id=>node(id).disabled));
  ui.block(false);
  const saved=JSON.parse(JSON.stringify(ui.preferences()));
  ui.restore({...saved,storeStars:[4,5]},team);
  assert.equal(ui.options().authorized,false);
  assert.equal(ui.options().trainAuthorized,true);
  ui.restore({...saved,stars:[4]},team);
  assert.equal(ui.options().authorized,false);
  ui.restore(saved,[{id:1,level:90}]);
  assert.equal(ui.options().trainAuthorized,undefined);
  assert.equal(ui.options().authorized,true);
  ui.restore(null);
  assert.deepEqual(ui.training(),[]);
  assert.deepEqual(ui.options(),{mode:'stop',stars:[4],limit:0,authorized:false});
});

test('QP overflow defaults off, is tied to the sale scope and never affects storage alone',()=>{
  const {ui,node,change}=mountEmbers();
  assert.equal(node('qp-overflow').disabled,true);
  change('store5',true);
  assert.ok(!Object.hasOwn(ui.options(),'qpOverflow'));
  change('sell5',true);
  assert.equal(node('sell3').checked,true);
  assert.equal(ui.options().qpOverflow,false);
  change('authorize',true);
  change('qp-overflow',true);
  assert.equal(ui.options().authorized,false);
  assert.match(ui.describe(),/允许 QP 溢出/);
  change('authorize',true);
  const saved=ui.preferences();
  ui.restore(saved);
  assert.equal(ui.options().qpOverflow,true);
  assert.equal(ui.options().authorized,true);
  ui.restore({...saved,qpOverflow:false});
  assert.equal(ui.options().authorized,false);
  change('qp-overflow',true);
  change('sell3',false);
  assert.equal(ui.options().mode,'store');
  assert.ok(!Object.hasOwn(ui.options(),'qpOverflow'));
  change('sell3',true);
  assert.equal(ui.options().qpOverflow,false);
});

test('BBC training consent follows ordered targets and is independent of sale consent',()=>{
  const {ui,node,change,choose,edit}=mountEmbers();
  change('sell4',true);
  change('authorize',true);
  change('train',true);
  assert.equal(node('train-authorize').disabled,true);
  choose([{id:1,level:80},{id:2,level:90}]);
  for(const mutate of [list=>list.reverse(),list=>list[0].level=95,list=>list.pop()]){
    change('train-authorize',true);
    assert.equal(ui.options().trainAuthorized,true);
    edit(mutate);
    assert.equal(ui.options().trainAuthorized,undefined);
    assert.equal(node('train-authorize').checked,false);
    assert.equal(ui.options().authorized,true);
  }
  change('train-authorize',true);
  change('train',false);
  assert.deepEqual(ui.training(),[]);
  assert.equal(ui.options().trainAuthorized,undefined);
  change('train',true);
  assert.equal(ui.options().trainAuthorized,undefined);
});

test('每次满仓共用总上限，按账号回读并将旧强化上限迁移到存放和变还',()=>{
  const team=[{id:1,level:80},{id:2,level:90}];
  for(const store of [false,true])for(const sell of [false,true]){
    const {ui,node,change,choose}=mountEmbers();
    assert.equal(node('train-limit').disabled,true);
    if(store)change('store5',true);
    if(sell){change('sell4',true);change('authorize',true)}
    change('train',true);
    choose(team);
    change('train-authorize',true);
    assert.equal(node('train-limit').value,'');
    assert.match(ui.describe(),/每次满仓不限张数/);
    const unlimited=ui.options();
    assert.equal(unlimited.trainLimit,undefined);
    change('train-limit','17');
    assert.equal(node('train-authorize').checked,false);
    assert.equal(ui.options().authorized,false);
    if(sell)change('authorize',true);
    change('train-authorize',true);
    assert.deepEqual(ui.options(),{...unlimited,limit:17});
    assert.deepEqual(ui.training(),team);
    assert.match(ui.describe(),/每次满仓合计最多处理 17 张.*下次满仓重新计数/);
    assert.match(node('note').textContent,/每次满仓合计最多处理 17 张/);
    assert.doesNotMatch(ui.describe(),/不限张数/);
    const saved=JSON.parse(JSON.stringify(ui.preferences()));
    const fresh=mountEmbers();
    fresh.ui.restore(saved,team);
    assert.equal(fresh.node('train-limit').value,'17');
    assert.deepEqual(fresh.ui.options(),ui.options());
    fresh.ui.block(true);
    assert.equal(fresh.node('train-limit').disabled,true);
    fresh.change('train-limit','99999');
    assert.deepEqual(fresh.ui.options(),ui.options());
    fresh.ui.block(false);
    assert.equal(fresh.node('train-limit').disabled,false);
    const legacy={...saved,limit:0,trainLimit:17,saleScope:saved.saleScope.replace('/limit/17','')};
    fresh.ui.restore(legacy,team);
    assert.deepEqual(fresh.ui.options(),ui.options());
    for(const trainLimit of [0,18,undefined,-1,'17']){
      fresh.ui.restore({...saved,trainLimit},team);
      assert.throws(()=>fresh.ui.options(),/1 至 99999/);
      assert.equal(fresh.node('authorize').checked,false);
      assert.equal(fresh.node('train-authorize').checked,false);
    }
    change('train',false);
    assert.equal(node('train-limit').disabled,!store&&!sell);
    assert.equal(ui.options().limit,store||sell?17:0);
    assert.ok(!Object.hasOwn(ui.options(),'trainLimit'));
    assert.ok(!Object.hasOwn(ui.preferences(),'trainLimit'));
    ui.restore(null);
    assert.equal(node('train-limit').value,'');
  }
});

test('关闭自动喂从者保留总上限和名单草稿，不恢复强化许可',()=>{
  const team=[{id:2,level:95},{id:1,level:80}];
  for(const store of [false,true])for(const sell of [false,true]){
    const old=mountEmbers();
    if(store)old.change('store5',true);
    if(sell){old.change('sell4',true);old.change('authorize',true)}
    old.change('train',true);
    old.choose(team);
    old.change('train-limit','100');
    if(sell)old.change('authorize',true);
    old.change('train-authorize',true);
    const active=old.ui.preferences();
    old.change('train',false);
    const saved=JSON.parse(JSON.stringify(old.ui.preferences()));
    assert.deepEqual(old.ui.training(),[]);
    assert.equal(saved.trainingScope,'');
    assert.equal(saved.trainLimit,undefined);
    const fresh=mountEmbers();
    // 即使有旧授权和名单残留，显式停用仍优先。
    fresh.ui.restore({...saved,trainAuthorized:true,trainingScope:active.trainingScope},team);
    assert.equal(fresh.node('train').checked,false);
    assert.equal(fresh.node('train-authorize').checked,false);
    assert.deepEqual(fresh.ui.options(),old.ui.options());
    assert.deepEqual(fresh.ui.training(),[]);
    assert.equal(fresh.ui.options().trainDraft,undefined);
    assert.equal(fresh.ui.options().trainLimit,undefined);
    fresh.ui.restore(JSON.parse(JSON.stringify(fresh.ui.preferences())),[]);
    fresh.change('train',true);
    assert.deepEqual(fresh.ui.training(),team);
    assert.equal(fresh.node('train-limit').value,'100');
    assert.equal(fresh.ui.options().limit,100);
    assert.equal(fresh.ui.options().trainAuthorized,undefined);
    assert.equal(fresh.ui.options().authorized,sell);
    fresh.change('train-authorize',true);
    assert.equal(fresh.ui.options().trainAuthorized,true);
  }
});

test('停用草稿按账号清空，异常名单不可复用，非法上限不能变成无限额授权',()=>{
  const {ui,node,change,choose}=mountEmbers();
  change('train',true);choose([{id:2,level:80}]);change('train-limit','0');change('train',false);
  const saved=JSON.parse(JSON.stringify(ui.preferences()));
  ui.restore(saved);
  change('train',true);
  assert.throws(()=>ui.options(),/1 至 99999/);
  assert.equal(node('train-authorize').disabled,true);
  for(const targets of [[null],[{id:3,level:80}],[{id:2,level:121}],[{id:1,level:60},{id:1,level:66}]]){
    ui.restore({...saved,limitDraft:undefined,trainDraft:{targets,limitText:'100'}});
    change('train',true);
    assert.deepEqual(ui.training(),[]);
    assert.equal(node('train-limit').value,'');
  }
  ui.restore(saved);
  ui.restore(null);
  change('train',true);
  assert.deepEqual(ui.training(),[]);
  assert.equal(node('train-limit').value,'');
});

test('满仓处理上限只接受正整数或留空，输入有误不按不限量授权',()=>{
  const {ui,node,change,choose}=mountEmbers();
  change('train',true);
  choose([{id:1,level:80}]);
  change('train-authorize',true);
  const old=ui.preferences();
  ui.restore({...old,trainLimit:0},ui.training());
  assert.equal(ui.options().trainAuthorized,true);
  for(const value of ['0','-1','1.5','3e2','100000','  ','三']){
    node('train-limit').value=value;
    node('train-limit').oninput();
    assert.equal(node('train-error').hidden,false);
    assert.equal(node('train-authorize').disabled,true);
    assert.equal(ui.preferences().trainAuthorized,undefined);
    assert.throws(()=>ui.options(),/1 至 99999/);
  }
  for(const value of ['1','99999','']){
    change('train-limit',value);
    assert.equal(node('train-error').hidden,true);
    assert.equal(node('train-authorize').disabled,false);
    assert.equal(ui.options().trainAuthorized,undefined);
    change('train-authorize',true);
    assert.equal(ui.options().limit,value?Number(value):0);
    assert.equal(ui.options().trainAuthorized,true);
  }
});
