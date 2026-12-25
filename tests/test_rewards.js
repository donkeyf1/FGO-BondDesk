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
    toString(){return this.text+this.children.join('');}
  }
  const panel=new Node();
  const draw=new Function('ui','engine','element','personInfo','personName','fmt','document',
    code+part('const snapshots=new WeakMap();','function syncProgress(')+'\nreturn drawRewards;')(
      ()=>panel,engine,(_,s)=>new Node(s),{get:lookup},id=>'从者'+id,String,{createTextNode:s=>s});
  const v={rec};
  const snapshots={history:{intervals:[[1,8]],modified:6},receipts:[]};
  draw(v,snapshots);
  assert.match(String(panel),/从者1/);
  assert.match(String(panel),/已用梦火0 \/ 1/);
  const first=panel.children;
  draw(v,structuredClone(snapshots));
  assert.equal(first,panel.children);
  draw(v,{...snapshots,receipts:[receipt]});
  assert.match(String(panel),/已用梦火1 \/ 1/);
  draw(v,{history:{intervals:[[1,10]],modified:7},receipts:[receipt]});
  assert.match(String(panel),/羁绊圣晶石63 \/ 63/);
});
