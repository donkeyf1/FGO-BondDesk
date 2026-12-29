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
  assert.match(String(panel),/从者1/);
  assert.match(String(panel),/羁绊礼装已获得 \d+\/\d+ 张.*梦火已消耗 0\/1 个/);
  const first=panel.children;
  draw(v,structuredClone(snapshots));
  assert.equal(first,panel.children);
  draw(v,{...snapshots,receipts:[receipt]});
  assert.match(String(panel),/梦火已消耗 1\/1 个/);
  draw(v,{history:{intervals:[[1,10]],modified:7},receipts:[receipt]});
  assert.match(String(panel),/本方案羁绊收益.*\+63圣晶石全方案预计获得 63 个/);
  const b={...snapshots,supply:{limit:5,stones:2,fruit:{gold:7}}};
  draw(v,b);assert.match(String(panel),/2 \/ 5圣晶石.*× 7/);
  draw(v,{...b,supply:{...b.supply,estimate:{gold:12},unknown:67}});
  assert.match(String(panel),/苹果预计消耗.*× 12/);
  assert.doesNotMatch(String(panel),/67 次未识别/);
  draw(v,{...b,supply:{...b.supply,stones:3}});assert.match(String(panel),/3 \/ 5圣晶石/);
});

function projectionUI(account,initialPaper=null){
 const source=[code,part('function applyVerified(','function signature('),
   part('let stockKey=','function stockLabel('),part('function recentEnough(','async function confirmImport('),
   part('const snapshots=new WeakMap();','function stageNow(')].join('\n');
 const api=Function('account','paper','personInfo','engine','fmt','fmtTime','view','updateAccount','renderAccount','text','show',
   source+';return {syncProgress,currentStock,snapshotNewer,recentEnough,applyVerified}');
 return api(account,initialPaper,new Map(base.map(p=>[p.id,lookup(p.id)])),engine,String,String,null,()=>{},()=>{},()=>{},()=>{});
}
function fixture(){
 return {servants:structuredClone(base),rotation:{profile:'B',stamp:100,updated:0,estimate:false,
  resources:{quartz:50,free:10,paid:40,apples:[5,0,12,10],lanterns:4}}};
}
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
