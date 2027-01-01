// AGPL-3.0. Pure settlement projections and a minimal rendering fixture.
const test=require('node:test');
const assert=require('node:assert/strict');
const engine=require('../web/engine.js')();
const js=require('node:fs').readFileSync(require('node:path').join(__dirname,'../web/actions.js'),'utf8');
const part=(start,end)=>js.slice(js.indexOf(start),js.indexOf(end,js.indexOf(start)));
const code=part('function projectedAccount(','function stageIndex(');
const {liveRewards,projectedAccount}=new Function(code+'\nreturn {liveRewards,projectedAccount}')();
const lookup=id=>({id,rarity:5,growth:Array.from({length:15},(_,i)=>100*(i+1))});
const base=[{id:1,rank:9,points:960,maxRank:10},{id:2,rank:5,points:560,maxRank:10},
  {id:3,rank:11,points:1170,maxRank:12},{id:4,rank:10,points:1000,maxRank:10},
  {id:5,rank:15,points:1500,maxRank:15}];
const stage={members:[4,2,null,3,1,5],supportIndex:2,runs:8,
  rotationRaw:[[1,10],[2,10],[3,10],[4,10],[5,10]],milestones:[{id:1,levels:[10]}]};
const next={...stage,members:[null,2,3,1,4,5],supportIndex:0,runs:2,
  rotationRaw:[[1,50],[2,10],[3,10],[4,10],[5,10]],milestones:[]};
const feed={id:1,level:11,afterRun:8};
const plan={steps:[stage,next],runs:10,feeds:[feed],quartz:63};
const rec={base,key:'A',plan,profile:'B',config:{multiplier:3}};
const receipt={...feed,plan:'A',state:'done'};
const earned=(history,events=[],r=rec)=>liveRewards(r,history,events,lookup,engine.bondQuartz);

const teaCode=part('function teaRange(','function replayPlan(');
const {teaRange,teaSummary}=new Function('fmt',teaCode+'\nreturn {teaRange,teaSummary}')(String);
test('同队可用 3 个茶壶，规划与交给桌面的分段、库存上限和中途续跑一致',()=>{
  const catalog={rateCap:5000,servants:[1,2,3,4,5].map(id=>({...lookup(id),name:'从者'+id,
    variants:{0:{cost:3,traits:[]}}})),ces:[]};
  const servants=catalog.servants.map(({id})=>({id,rank:1,points:100,maxRank:10,ascension:0}));
  const config={mode:'runs',quest:{name:'茶壶测试',bond:20,ap:40},level:10,maxCost:114,runLimit:7,
    teaCount:3,multiplier:2,autoLanterns:0,manualLanterns:[],slots:servants.map(s=>({servant:s.id})),memoryMode:'low'};
  const result=engine.plan(catalog,{servants,inventory:[]},config);
  const doc={getElementById:id=>({getClientRects:()=>[1],textContent:'0'})};
  const bundle=new Function('visiblePlan','resultConfig','document','personInfo','personName',
    teaCode+part('function rotationBundle()', 'function stageGoals(')+'\nreturn rotationBundle')(
      ()=>result,config,doc,new Map(),id=>'从者'+id);
  assert.deepEqual(bundle().steps.map(s=>[s.start,s.end,s.tea]),[[1,3,true],[4,7,false]]);
  assert.deepEqual(teaRange(result,2,5),{count:2,spans:[[2,3]]});
  assert.match(teaSummary(result,2,5,true),/2 个.*2–3 局自动开.*自动关/);
  assert.match(teaSummary(result,2,5,false),/勾选/);
  assert.match(teaSummary(result,4,7,true),/不用茶壶.*自动关/);
  config.teaCount=2;
  assert.throws(bundle,/超过可用茶壶数/);
});
test('跨段合并连续茶壶区间，间隔的不用茶壶，尾段按指定结束局截断',()=>{
  const steps=[true,true,false,true].map(tea=>({runs:2,tea}));
  assert.deepEqual(teaRange({steps},2,7),{count:4,spans:[[2,4],[7,7]]});
  assert.match(teaSummary({steps},2,7,true),/第 2–4、7 局自动开/);
  assert.deepEqual(teaRange({steps},5,6),{count:0,spans:[]});
});

test('奇偶交替列出全部五个用壶局，范围很长也显示最后一段',()=>{
  const steps=Array.from({length:19},(_,i)=>({runs:1,tea:i%2===0}));
  assert.equal(teaSummary({steps},1,9,true),'计划使用茶壶 5 个 · 第 1、3、5、7、9 局自动开，其余局自动关。');
  assert.match(teaSummary({steps},4,9,true),/3 个.*第 5、7、9 局自动开/);
  assert.match(teaSummary({steps},1,19,true),/10 个.*第 1、3、5、7、…、19 局（共 10 段）自动开/);
});

test('only completed runs since the plan snapshot, including early caps and deduplicated openings',()=>{
  const history={intervals:[[1,2],[9,10]],cuts:[{after:2,end:8,targets:[[1,10]]}]};
  const events=[receipt,{...receipt,plan:'another'},receipt];
  const s=earned(history,events);
  assert.equal(s.covered,4);
  assert.equal(s.plannedTen,1);
  assert.deepEqual(s.ten,[1]);
  assert.equal(s.confirmedTen.has(1),true);
  assert.equal(s.opened.length,1);
  assert.equal(s.quartz,63);
  assert.deepEqual(s,earned(structuredClone(history),events));
  assert.equal(base[0].rank,9);
  assert.equal(earned(history,[{...receipt,plan:'other'},{...receipt,state:'sending'}]).quartz,33);
});

test('planned tea applies only to fallback, readings follow each stage own-slot order',()=>{
  const tea={...rec,plan:{...plan,steps:[{...stage,tea:true},next]}};
  const history={intervals:[[1,1],[9,9]],scores:{
    1:[null,[6,34],null,[12,28],null],
    9:[[4,30],null,[7,21],null,null],
    10:[[80,50],null,null,null,null]
  }};
  const s=earned(history,[],tea);
  assert.equal(s.read,4);
  assert.equal(s.people.get(1).points,979);
  assert.equal(s.people.get(2).points,570);
  assert.equal(s.people.get(3).points,1200);
  assert.equal(s.quartz,30);
  assert.deepEqual(s.ten,[]);
  assert.equal(earned({intervals:[[1,1]]},[],tea).people.get(1).points,990);
});

test('a later dreamfire never credits overflow from before the opening',()=>{
  const s=earned({intervals:[[1,8],[9,9]]},[receipt]);
  assert.equal(s.people.get(1).points,1050);
  assert.equal(s.quartz,33);
  const other={...rec,plan:{...plan,feeds:[{...feed,afterRun:0}]}};
  assert.deepEqual(earned({intervals:[]},[{...receipt,afterRun:0}],other).ten,[]);
});

test('rank 10 is a bond CE milestone, excludes an extra quartz reward',()=>{
  assert.equal(engine.bondQuartz(lookup(1),{points:590,rank:5},1000),12);
  assert.equal(engine.bondQuartz(lookup(1),{points:950,rank:9},1000),0);
  assert.equal(engine.bondQuartz(lookup(1),{points:1000,rank:10},1500),150);
  assert.equal(engine.bondQuartz({...lookup(1),rarity:1},{points:590,rank:5},1000),1);
});

test('panel rerenders on completed runs and confirmed feeds, not unchanged polling',()=>{
  class Node {
    constructor(text=''){this.text=text;this.children=[];}
    append(...items){this.children.push(...items);}
    querySelector(){return null;}
    replaceChildren(...items){this.children=items;}
    get classList(){return {add(){}}}
    toString(){return (this.textContent||this.text)+this.children.join('');}
  }
  const panel=new Node();
  const doc={createElement:()=>new Node(),createTextNode:s=>s};
  const shelf=require('node:fs').readFileSync(require('node:path').join(__dirname,'../web/shelf.js'),'utf8');
  const api=new Function('document','module','globalThis','personName','fmt',shelf+'\n return globalThis.BDShelf;')(doc,undefined,{shelfData:{icons:{}}},id=>'从者'+id,String);
  const draw=new Function('BDShelf','show','ui','engine','element','personInfo','personName','fmt','document',
    code+part('const snapshots=new WeakMap();','function syncProgress(')+'\nreturn drawRewards;')(
      api,()=>{},()=>panel,engine,(_,s)=>new Node(s),{get:lookup},id=>'从者'+id,String,{createTextNode:s=>s});
  const v={rec};
  const snapshots={history:{intervals:[[1,8]],modified:6},receipts:[]};
  draw(v,snapshots);
  assert.deepEqual(v.widgetSeed,{completed:8,cards:1,quartz:33,lanterns:0,
    quartzTarget:63,cardsTarget:1,lanternsTarget:1});
  assert.match(String(panel),/从者1/);
  assert.match(String(panel),/羁绊礼装已获得 \d+\/\d+ 张.*梦火已消耗 0\/1 个/);
  const first=panel.children;
  draw(v,structuredClone(snapshots));
  assert.equal(first,panel.children);
  draw(v,{...snapshots,receipts:[receipt]});
  assert.equal(v.widgetSeed.lanterns,1);
  assert.match(String(panel),/梦火已消耗 1\/1 个/);
  draw(v,{history:{intervals:[[1,10]],modified:7},receipts:[receipt]});
  assert.match(String(panel),/本方案羁绊收益.*\+63圣晶石全方案预计获得 63 个/);
  const b={...snapshots,supply:{limit:5,stones:2,fruit:{gold:7}}};
  draw(v,b);assert.match(String(panel),/2 \/ 5圣晶石.*× 7/);
  draw(v,{...b,supply:{...b.supply,estimate:{gold:12},unknown:67}});
  assert.match(String(panel),/苹果预计消耗.*× 12/);
  assert.match(String(panel),/67 次补给未计入/);
  assert.match(String(panel),/数量缺失时按 AP 缺口估算/);
  draw(v,{...b,supply:{...b.supply,stones:3}});assert.match(String(panel),/3 \/ 5圣晶石/);
});

test('右键继续会唤起结果页并重新读取进度，仅进入原有确认流程',async()=>{
  for(const mode of ['same','restore','otherWindow','done','changed','dialog','wrongPlan']){
    const w={job:'current',key:'demo',canResume:true,first:11,last:30,resumeRequest:'one'};
    const s={widget:w,job:w.job,active:w.key,saved:{next:13}};
    const view={key:w.key,rec:{plan:{runs:300}}}, calls=[];
    const fields={'rot-first':{},'rot-last':{},'rot-box':{scrollIntoView(){}},
      'planner-screen':{hidden:false},'rot-run':{disabled:false}};
    const page={title:'原页面',querySelector:()=>mode==='dialog'};
    const args={job:s,processing:false,worker:null,scriptBusy:true,scriptsReady:Promise.resolve(),
      view:mode==='restore'?null:view,last:mode==='wrongPlan'?null:{key:w.key},
      restore(){calls.push('restore');},newId:()=> 'marker',window:{focus(){}},document:page,
      call:async(op,payload)=>{
        calls.push(op);
        if(op==='widget-claim'){
          assert.equal(page.title,'羁绊手帐 · 继续周回 onemarker');
          return {accepted:mode!=='otherWindow'};
        }
        assert.equal(op,'state');
        return {...s,known:true,job:mode==='changed'?'new':s.job,saved:{next:mode==='done'?31:14}};
      },visiblePlan:()=>view.rec.plan,accountOk:()=>true,showPlannerTab:()=>calls.push('show'),
      refreshRange(){},ui:id=>fields[id],report(){},applyState(){},proceed:async m=>calls.push(m)};
    if(mode==='wrongPlan')args.view=null;
    const resume=new Function(...Object.keys(args),'initial',
      'const open=restore;restore=()=>{open();view=initial;};'+
      part('async function resumeFromWidget(','function pushWidgetRewards(')+'return resumeFromWidget;')(
        ...Object.values(args),view);
    await resume(s);
    assert.equal(page.title,'原页面');
    if(mode==='same'||mode==='restore'){
      assert.deepEqual(calls.filter(x=>x!=='restore'),['widget-claim','show','state','auto']);
      assert.equal(fields['rot-first'].value,14);
      assert.equal(fields['rot-last'].value,30);
    }else assert.equal(calls.includes('auto'),false);
  }
});

test('小窗与收益页同源，独立更新梦火，区分零目标和未设目标',()=>{
  const sent=[];
  const push=new Function('call','let widgetRewardTick="";'+
    part('function widgetEarnings(','function drawRewards(')+
    part('function pushWidgetRewards(','function connectData(')+'return pushWidgetRewards;')(
      async (op,data)=>{sent.push({op,data});return {accepted:true};});
  const s={widget:{job:'live',key:rec.key}};
  const history={intervals:[[1,8]]};
  const before=earned(history), after=earned(history,[receipt,receipt]);
  push(rec,{...s,known:false},before);
  push(rec,{widget:{job:'live',key:'another'}},before);
  push(rec,s,before);
  push(rec,s,before);
  push(rec,s,after);
  assert.equal(sent.length,2);
  assert.equal(sent[0].data.lanterns,0);
  assert.deepEqual(sent[1],{op:'widget-rewards',data:{job:'live',key:rec.key,
    completed:8,cards:1,quartz:33,lanterns:1,quartzTarget:63,cardsTarget:1,lanternsTarget:1}});
  const empty={...rec,plan:{...plan,quartz:0,steps:[{...stage,milestones:[]}],feeds:[]}};
  const current=earned(history,[],empty);
  push(empty,s,current);
  push({...empty,plan:{...empty.plan,customTeams:{}}},s,current);
  assert.equal(sent.length,4);
  for(const k of ['quartzTarget','cardsTarget','lanternsTarget']){
    assert.equal(sent[2].data[k],0);
    assert.equal(sent[3].data[k],null);
  }
  assert.equal(sent[3].data.quartz,current.quartz);
  assert.equal(sent[3].data.cards,current.ten.length);
});

function projectionUI(account,initialPaper=null){
 const source=[code,part('function replayPlan(','async function archive('),part('function applyVerified(','function signature('),
   part('let stockKey=','function stockLabel('),part('function recentEnough(','async function confirmImport('),
   part('const snapshots=new WeakMap();','function stageNow(')].join('\n');
 const api=Function('account','paper','personInfo','engine','fmt','fmtTime','view','updateAccount','renderAccount','text','show',
   source+';return {syncProgress,currentStock,snapshotNewer,recentEnough,applyVerified,carryForward,replayPlan,remainingAp}');
 return api(account,initialPaper,new Map(base.map(p=>[p.id,lookup(p.id)])),engine,String,String,null,()=>{},()=>{},()=>{},()=>{});
}
test('满仓强化独立更新从者等级，缺失或回退的读数不覆盖，不计入局数或羁绊',()=>{
 const a=fixture(), r={...rec,stamp:100,config:{quest:{ap:20}}};
 const p=a.servants[0], q=a.servants[1], {rank,points}=p;
 p.trainingCard={level:52,limit:2,grails:0};
 q.trainingCard={level:61,limit:2,grails:0};
 const api=projectionUI(a);
 function receive(level,stamp=150){
   const history={intervals:[],modified:0,trainingModified:stamp,trainingLevels:{[p.id]:{level,stamp}}};
   api.syncProgress(r,{history,receipts:[]});
 }
 receive(58); receive(58); receive(45); receive(999); receive(62,100);
 assert.equal(p.trainingCard.level,58);
 assert.equal(p.trainingCard.limit,2);
 assert.equal(q.trainingCard.level,61);
 assert.equal(p.rank,rank);assert.equal(p.points,points);
 assert.equal(a.rotation.changes[r.key].runs,0);
 receive(59,155);assert.equal(p.trainingCard.level,59);
 assert.equal(a.rotation.estimateAt,155);
});
function fixture(){
 return {servants:structuredClone(base),rotation:{profile:'B',stamp:100,updated:0,estimate:false,
  resources:{quartz:50,free:10,paid:40,apples:[5,0,12,10],lanterns:4}}};
}
test('新抓包只沿用其后 BBC 返回的升级，缺少等级不重算局数、AP 或羁绊',async()=>{
 const a=fixture(),api=projectionUI(a),r={...rec,stamp:100,config:{quest:{ap:20}}};
 const prior={profile:'B',stamp:100,estimateAt:180,changes:{[r.key]:{until:180}}};
 a.rotation.stamp=150;
 const rows=a.servants.slice(0,3);
 for(const p of rows)p.trainingCard={level:52,limit:2,grails:0};
 const bonds=rows.map(p=>[p.rank,p.points]);
 const history={intervals:[],modified:0,trainingModified:180,trainingLevels:{
   [rows[0].id]:{stamp:149,level:59},
   [rows[1].id]:{stamp:150,level:60},
   [rows[2].id]:{stamp:180,level:61}
 }};
 await api.carryForward(a,prior,[],r,async()=>({rec:r,history}));
 assert.deepEqual(rows.map(p=>p.trainingCard.level),[52,52,61]);
 assert.deepEqual(rows.map(p=>[p.rank,p.points]),bonds);
 assert.equal(a.rotation.estimateAt,180);
 const delta=a.rotation.changes[r.key];
 assert.equal(delta.runs,0);
 assert.equal(delta.ap,0);
 assert.deepEqual(delta.apples,[0,0,0,0]);
 const saved=structuredClone(a);
 api.syncProgress(r,{history,receipts:[]});
 assert.deepEqual(a,saved);
});
test('周回中间获得新抓包，只保留之后的羁绊、礼装、梦火与补给，旧方案轮询不再重复入账',async()=>{
 const a=fixture(),api=projectionUI(a);
 const r={...rec,stamp:100,config:{quest:{ap:40}}};
 const prior={profile:'B',stamp:100,estimateAt:190,changes:{A:{until:190}}};
 const fresh=a.rotation;fresh.stamp=150;
 fresh.resources.apples[0]=4;
 for(const p of a.servants.slice(0,3))p.points+=10;
 const events=[{...receipt,stamp:165},{...receipt,stamp:165},{...receipt,stamp:130,id:3,level:12}];
 const history={intervals:[[1,2],[9,10]],modified:190,cuts:[{after:2,end:8,targets:[[1,10]]}],
   settledAt:{1:120,2:160,9:180,10:190},supplyModified:177,
   supply:{fruit:{gold:1,copper:4},observed:{gold:1},stones:1,balance:37,maximum:150},
   supplyEvents:[[110,{fruit:{gold:1},observed:{gold:1}}],[175,{fruit:{copper:4}}],[177,{stones:1}]]};
 await api.carryForward(a,prior,events,r,async()=>({rec:r,history}));
 api.applyVerified(events);
 const stock=api.currentStock(fresh);
 assert.equal(stock.used.runs,3);
 assert.equal(stock.used.ap,120);
 assert.equal(a.servants[1].points,600);
 assert.equal(a.servants[0].rank,11);
 assert.equal(stock.used.cards,1);
 assert.equal(stock.used.earned,63);
 assert.equal(stock.quartz,112);
 assert.deepEqual(stock.apples,[4,0,12,6]);
 assert.equal(stock.lanterns,3);
 assert.equal(api.remainingAp(fresh,150),37);
 assert.equal(fresh.captureNotice,undefined);
 const saved=structuredClone(a);
 api.syncProgress(r,{history,receipts:events});
 await api.carryForward(a,fresh,events,r,async()=>assert.fail('同一抓包不应重复计算'));
 assert.deepEqual(a,saved);
});
test('跨重登首局不重复扣估算苹果，保留羁绊、实测补给与后续各局的估算',async()=>{
 for(const legacy of [false,true]){
  const a=fixture(),api=projectionUI(a),r={...rec,stamp:100,config:{quest:{ap:40}}};
  const prev={profile:'B',stamp:100,changes:{A:{until:220}}};
  a.rotation.stamp=150;
  a.rotation.resources.apples[0]=4; // BBC 已在抓包前消耗一金，直到 180 秒结算时才推算出这笔消耗。
  const history={intervals:[[1,2]],modified:220,settledAt:{1:180,2:220},
    supply:{fruit:{gold:1,blue:1,copper:4},observed:{blue:1},maximum:150,balance:110},
    supplyEvents:[[180,{fruit:{gold:1},...(!legacy&&{estimatedAfter:0})}],
      [190,{fruit:{blue:1},observed:{blue:1}}],
      [220,{fruit:{copper:4},...(!legacy&&{estimatedAfter:180})}]]};
  await api.carryForward(a,prev,[],r,async()=>({rec:r,history}));
  const stock=api.currentStock(a.rotation);
  assert.deepEqual(stock.apples,[4,0,11,6]);
  assert.equal(stock.used.runs,2);
  assert.equal(a.servants[1].points,580);
  assert.match(a.rotation.captureNotice,/跨抓包.*苹果.*当前 AP/);
  assert.equal(api.remainingAp(a.rotation,150),null);
 }
});
test('补刷先写结算再写补给时，仍以上一局判断是否跨抓包，保留同次实测数量',async()=>{
 const a=fixture(),api=projectionUI(a),r={...rec,stamp:100};
 const prev={profile:'B',stamp:100,changes:{A:{until:181}}};
 a.rotation.stamp=150;
 const history={intervals:[[8,8]],modified:180,settledAt:{8:120},extras:{8:[{stamp:180}]},
   supply:{fruit:{copper:8},observed:{copper:4},maximum:150,balance:0},
   supplyEvents:[[181,{fruit:{copper:8},observed:{copper:4},estimatedAfter:120}]]};
 await api.carryForward(a,prev,[],r,async()=>({rec:r,history}));
 const stock=api.currentStock(a.rotation);
 assert.deepEqual(stock.apples,[5,0,12,6]);
 assert.equal(stock.used.runs,1);
 assert.match(a.rotation.captureNotice,/跨抓包/);
});
test('抓包之后已确认另一方案结算，后续方案首局估算仍有效',async()=>{
 const a=fixture(),api=projectionUI(a);
 const prev={profile:'B',stamp:100,changes:{A:{until:170},B:{until:220}}};
 a.rotation.stamp=150;
 const first={...rec,stamp:100},second={...first,key:'B'};
 const records={
   A:{rec:first,history:{intervals:[[1,1]],modified:170,settledAt:{1:170}}},
   B:{rec:second,history:{intervals:[[1,1]],modified:220,settledAt:{1:220},
     supply:{fruit:{gold:1},maximum:150,balance:110},
     supplyEvents:[[220,{fruit:{gold:1},estimatedAfter:0}]]}}
 };
 await api.carryForward(a,prev,[],second,async key=>records[key]);
 assert.equal(api.currentStock(a.rotation).apples[0],4);
 assert.equal(api.remainingAp(a.rotation,150),110);
 assert.equal(a.rotation.captureNotice,undefined);
});
test('真实导入入口用新抓包作底档，后台未注册方案也能衔接，同一份抓包不重复导入',async()=>{
 const a=fixture(),latest={...rec,stamp:100,config:{quest:{ap:40}}};
 Object.assign(a.rotation,{estimate:true,estimateAt:180,updated:180,changes:{A:{until:180}}});
 let queries=0;
 const history={intervals:[[1,2]],settledAt:{1:125,2:180},modified:180,
   supplyEvents:[[120,{fruit:{gold:1}}]],supply:{fruit:{gold:1},maximum:150,balance:70}};
 const args={account:a,last:latest,accountDemo:false,job:{},worker:null,processing:false,choosing:false,
   folderSource:null,sourceQuery:null,personInfo:new Map(base.map(p=>[p.id,lookup(p.id)])),engine,
   paper:null,sourceName:String,estimateTime:m=>m.estimateAt,paperMsg(){},updateAccount(){},renderAccount(){},banner(){},
   acceptAccount:parsed=>Object.assign(a,parsed),call:async(op,{key})=>{
     queries++;assert.equal(key,latest.key);assert.equal(op,'state');return {history,known:false};
   }};
 const fn=new Function(...Object.keys(args),[code,part('function applyVerified(','function signature('),
   part('function writeProjection(','function syncProgress('),part('function recentEnough(','async function importLocal('),
   'return confirmImport;'].join('\n'))(...Object.values(args));
 const snap={stamp:150,profile:'B',verified:[],stock:{apples:[4,0,12,10],lanterns:4,quartz:52}};
 const parsed=fixture();
 parsed.servants[1].points=581;
 assert.equal(await fn(parsed,snap,'watch'),true);
 assert.equal(a.rotation.stamp,150);
 assert.equal(a.rotation.apBalance.balance,70);
 assert.equal(a.servants[1].points,591);
 assert.equal(a.rotation.changes.A.runs,1);
 assert.equal(projectionUI(a).currentStock(a.rotation).apples[0],4);
 assert.equal(await fn(fixture(),snap,'watch'),false);
 assert.equal(queries,1);
});
test('跨多方案依次衔接，仅有补刷时不重算上一个阶段，也不使用茶壶',async()=>{
 const a=fixture(),api=projectionUI(a);
 const prior={profile:'B',stamp:100,changes:{A:{until:155},C:{until:180}}};
 a.rotation.stamp=150;
 const first=api.replayPlan({...rec,stamp:100,plan:{steps:[{...stage,tea:true}]}});
 const second=api.replayPlan({...rec,key:'C',stamp:100,customRates:[[[2,20]]],plan:{steps:[stage]}});
 const records={
   A:{rec:first,history:{modified:155,intervals:[[8,8]],settledAt:{8:120},extras:{8:[{stamp:140},{stamp:155}]}}},
   C:{rec:second,history:{modified:180,intervals:[[1,1]],settledAt:{1:180},supply:{maximum:150,balance:70}}}
 };
 await api.carryForward(a,prior,[],second,async key=>records[key]);
 const stock=api.currentStock(a.rotation);
 assert.equal(stock.used.runs,2);assert.equal(stock.used.tea,0);
 assert.equal(a.servants[1].points,590);assert.equal(a.rotation.fromKey,'C');
 assert.equal(api.remainingAp(a.rotation,150),70);
 assert.equal(api.remainingAp(a.rotation,152),null);
});
test('时间缺失或同秒保留抓包值并标记，跨账号和较新抓包不复用旧消耗',async()=>{
 const a=fixture(),api=projectionUI(a),r={...rec,stamp:100};
 const prev={stamp:100,profile:'B',changes:{A:{until:170}}};
 const history={intervals:[[1,3]],modified:170,settledAt:{2:150,3:170},
   supply:{fruit:{gold:3},maximum:150,balance:100}};
 a.rotation.stamp=150;
 await api.carryForward(a,prev,[],r,async()=>({rec:r,history}));
 assert.match(a.rotation.captureNotice,/同秒或缺少时间/);
 assert.equal(a.servants[1].points,570);
 assert.equal(api.remainingAp(a.rotation,150),null);
 assert.equal(api.currentStock(a.rotation).apples[0],5);
 const b=fixture();b.rotation.stamp=200;
 await api.carryForward(b,prev,[],r,async()=>({rec:r,history}));
 assert.equal(b.rotation.estimate,false);
 b.rotation.profile='X';
 await api.carryForward(b,prev,[],r,async()=>assert.fail('不跨账号读取记录'));
});
test('同账号切换方案仅继承 AP 余量，不重复扣苹果，未确认补给不视作可用 AP',()=>{
 const a=fixture(),api=projectionUI(a),r={...rec,stamp:100};
 api.syncProgress(r,{history:{intervals:[[1,1]],modified:110,supply:{fruit:{gold:1},balance:110,maximum:150}}});
 assert.equal(api.remainingAp(a.rotation,150),110);
 const second={...r,key:'new',base:structuredClone(a.servants),baseline:a.rotation.updated};
 const history={intervals:[[1,1]],modified:130,supply:{fruit:{gold:0},maximum:150,balance:70}};
 api.syncProgress(second,{history});
 assert.equal(api.remainingAp(a.rotation,150),70);
 assert.equal(api.currentStock(a.rotation).apples[0],4);
 history.supply.pending='silver';
 api.syncProgress(second,{history});
 assert.equal(api.remainingAp(a.rotation,150),null);
});
test('同一抓包多方案重算 · 实读、茶壶、升绊、补给和刷新均只算一次',()=>{
 const a=fixture(),api=projectionUI(a);
 const r={...rec,stamp:100,baseline:0,config:{quest:{ap:40},multiplier:2}};
 const history={intervals:[[1,1]],modified:140,levels:{1:[[3,12],[3,12],[999,15]],2:[[2,15]]},
   supply:{fruit:{gold:1,copper:4},observed:{gold:1},stones:1,unknown:1}};
 const apply=()=>api.syncProgress(r,{history,receipts:[]});
 apply();
 const saved=structuredClone(a);
 apply();
 assert.deepEqual(a,saved);
 assert.equal(a.servants[2].points,1200);
 assert.equal(a.servants[2].rank,12);
 assert.equal(a.servants[1].points,570);
 let stock=api.currentStock(a.rotation);
 assert.deepEqual(stock.apples,[4,0,12,6]);
 assert.deepEqual(a.rotation.resources.apples,[5,0,12,10]);
 assert.equal(stock.quartz,79);assert.equal(stock.available,49);
 assert.equal(stock.used.levels,1);assert.equal(stock.used.unknown,1);
 history.intervals=[[1,2]];history.modified=150;
 history.supply.fruit.gold=2;
 apply();
 assert.equal(api.currentStock(a.rotation).apples[0],3);
 assert.equal(a.rotation.estimateAt,150);
 const second={...r,key:'second',baseline:a.rotation.updated,base:structuredClone(a.servants),
   plan:{steps:[{...stage,tea:true}],feeds:[]}};
 const update={history:{intervals:[[1,1]],modified:160,supply:{fruit:{blue:3}}},receipts:[]};
 api.syncProgress(second,update);
 assert.equal(a.servants[1].points,600);
 stock=api.currentStock(a.rotation);
 assert.deepEqual(stock.apples,[3,0,9,6]);
 assert.equal(stock.used.runs,3);assert.equal(stock.used.tea,1);
 assert.equal(stock.used.ap,120);
 assert.equal(stock.used.earned,33);assert.equal(stock.used.spent,1);
 const restored=structuredClone(a);
 projectionUI(restored).syncProgress(structuredClone(second),structuredClone(update));
 assert.deepEqual(restored,a);
 apply();assert.deepEqual(restored,a);
});
test('新抓包覆盖估算，只在同一账号同一快照下回写',()=>{
 const a=fixture(),api=projectionUI(a);
 const h={history:{intervals:[[1,2]],modified:200,supply:{fruit:{silver:1}}},receipts:[]};
 const r={...rec,stamp:100,baseline:0};
 api.syncProgress(r,h);
 assert.equal(api.recentEnough(a.rotation,{profile:'B',stamp:150}),false);
 for(const stamp of [90,100])assert.equal(api.recentEnough(a.rotation,{profile:'B',stamp}),true);
 assert.equal(api.snapshotNewer({profile:'B',stamp:150,updated:0},a.rotation),true);
 assert.equal(api.snapshotNewer({profile:'B',stamp:99,updated:400},a.rotation),false);
 assert.equal(api.snapshotNewer({profile:'C',stamp:401,updated:500},a.rotation),false);
 const latest=fixture();latest.rotation.stamp=150;latest.rotation.resources.apples[0]=100;
 Object.assign(a,structuredClone(latest));api.syncProgress(r,h);
 api.syncProgress({...r,profile:'C',stamp:150},h);
 assert.deepEqual(a,latest);
 assert.equal(api.currentStock(a.rotation).apples[0],100);
});
test('首战前梦火和已确认补给无需等到结算，库存未知时仍为未知',()=>{
 const a=fixture(),api=projectionUI(a);
 a.rotation.resources.apples[0]=null;
 const r={...rec,stamp:100,baseline:0,plan:{...plan,feeds:[{...feed,afterRun:0}]}};
 const done={...receipt,afterRun:0,stamp:110};
 const h={history:{intervals:[],modified:0,supplyModified:118,supply:{fruit:{gold:2,blue:30},stones:2}},
    receipts:[done,done,{...done,id:2,state:'sending'},{...done,id:5,stamp:88}]};
 api.syncProgress(r,h);api.syncProgress(r,h);
 const stock=api.currentStock(a.rotation);
 assert.equal(stock.lanterns,3);assert.equal(stock.apples[0],null);assert.equal(stock.apples[2],0);
 assert.equal(a.servants[0].maxRank,11);assert.equal(a.servants[0].points,1000);
 assert.equal(a.rotation.estimateAt,118);assert.equal(stock.quartz,48);
 assert.equal(stock.used.runs,0);
});
test('自定义队伍按已知礼装推算，优先结算实读且不对助战加点',()=>{
 const a=fixture(),api=projectionUI(a);
 const r={...rec,stamp:100,baseline:0,customRates:[[[2,20],[3,8],[1,65]]],
   plan:{customTeams:{},steps:[{...stage,rotationRaw:undefined}],feeds:[]}};
 api.syncProgress(r,{history:{intervals:[[1,1]],modified:115,scores:{1:[null,[12,28],null,null,null]}},receipts:[]});
 assert.equal(a.servants[0].rank,10);
 assert.equal(a.servants[1].points,572);
 assert.equal(a.servants[2].points,1178);
 assert.equal(api.currentStock(a.rotation).used.cards,1);
});
test('无已结算局或确认消耗时保持原快照，未结算的奖励不计入',()=>{
 const a=fixture(),api=projectionUI(a);
 api.syncProgress({...rec,stamp:100},{history:{intervals:[],supply:{pending:'stone'},levels:{1:[[3,12]]}},receipts:[]});
 assert.deepEqual(a,fixture());
});

test('重启未注册方案时保留已完成的梦火和后续几局收益',()=>{
 const a=fixture(), r={...rec,stamp:100,baseline:0};
 const done={...receipt,stamp:160};
 const history={intervals:[[1,10]],modified:180};
 projectionUI(a).syncProgress(r,{known:true,history,receipts:[done]});
 const saved=JSON.parse(JSON.stringify(a));
 const status={known:false,history,receipts:[]};
 for(const cache of [null,{profile:'B',stamp:88,verified:[]},{profile:'B',stamp:100,verified:[done]}]){
   const api=projectionUI(a,cache);
   api.syncProgress(r,status);
   assert.deepEqual(JSON.parse(JSON.stringify(a)),saved);
   assert.equal(api.currentStock(a.rotation).used.earned,63);
   assert.equal(api.currentStock(a.rotation).lanterns,3);
 }
});

test('同一秒逐列补录、冲突撤回和升绊校准只替换同一局',()=>{
 const a=fixture(),api=projectionUI(a);
 const r={...rec,stamp:100,baseline:0,customRates:[[[2,20],[3,8],[1,65]]],
   plan:{customTeams:{},steps:[{...stage,rotationRaw:undefined}],feeds:[]},config:{quest:{ap:40}}};
 const h={intervals:[[1,1]],modified:115,supply:{fruit:{gold:1}},scores:{},scoreRevision:0};
 const apply=()=>{
   api.syncProgress(r,{history:h,receipts:[]});
   assert.equal(a.rotation.changes.A.runs,1);
   assert.equal(a.rotation.changes.A.ap,40);
   assert.equal(api.currentStock(a.rotation).apples[0],4);
 };
 apply();
 assert.equal(a.servants[0].rank,10);
 h.scores[1]=[null,null,null,[12,28],null]; h.scoreRevision++; apply();
 assert.equal(a.servants[0].points,972);
 assert.equal(a.servants[0].rank,9);
 assert.deepEqual(a.rotation.changes.A.cards,[]);
 assert.equal(a.servants[1].points,580);
 h.scores[1][1]=[8,32]; h.scoreRevision++; apply();
 assert.equal(a.servants[1].points,568);
 h.scores[1][1]=null; h.scoreRevision++; apply();
 assert.equal(a.servants[1].points,580);
 h.levels={1:[[3,12]]}; apply(); apply();
 assert.equal(a.servants[2].points,1200);
 assert.equal(a.servants[2].rank,12);
 assert.equal(a.rotation.changes.A.levels,1);
});

test('补刷也能迟到实读，之后新抓包阻止旧局回写',()=>{
 const a=fixture(),api=projectionUI(a),r={...rec,stamp:100,baseline:0};
 const h={intervals:[[8,8]],modified:120,extras:{8:[{id:2,stamp:120,rows:null}]}};
 api.syncProgress(r,{history:h});
 assert.equal(a.servants[1].points,580);
 h.extras[8][0].rows=[null,[6,24],null,null,null];h.scoreRevision=1;
 api.syncProgress(r,{history:h});
 assert.equal(a.servants[1].points,576);
 assert.equal(a.rotation.changes.A.runs,2);
 const fresh=fixture();fresh.rotation.stamp=130;fresh.servants[1].points=588;
 Object.assign(a,fresh);
 h.scoreRevision=2;api.syncProgress(r,{history:h});
 assert.equal(a.servants[1].points,588);
 assert.equal(a.rotation.changes,undefined);
});
