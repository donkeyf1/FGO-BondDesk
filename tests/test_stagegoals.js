// Offline checks for the desktop plan handoff. Only pure functions, no UI or API.
const test=require('node:test');
const assert=require('node:assert/strict');
const source=require('node:fs').readFileSync(require('node:path').join(__dirname,'../web/actions.js'),'utf8');
const {stageGoals,projectedAccount}=new Function(source.slice(source.indexOf('function stageGoals('),
  source.indexOf('function stageIndex('))+'\nreturn {stageGoals,projectedAccount};')();
const growth=Array.from({length:15},(_,i)=>100*(i+1));
const base=[{id:1,points:1030,rank:10,maxRank:11},{id:2,points:100,rank:1,maxRank:10}];
const stage={members:[1,2],runs:7,rotationRaw:[[1,10],[2,15]],gains:[[1,70],[2,105]],
  milestones:[{id:1,levels:[11]}],reached:[1]};
const next={members:[1,2],runs:2,rotationRaw:[[1,10],[2,15]],gains:[[1,20],[2,30]],
  milestones:[],reached:[]};
const feed={id:1,level:12,afterRun:7};
const plan={steps:[stage,next],feeds:[feed]};
const cuts=[{after:3,end:7,targets:[[1,11]]}];
const view=(receipts,intervals)=>projectedAccount(base,plan,intervals,receipts,()=>({growth}),{},cuts);

test('select the planned cap, not every incidental rank-up',()=>{
  assert.deepEqual(stageGoals(plan,base),[{end:7,targets:[[1,11]]}]);
  assert.deepEqual(stageGoals({...plan,steps:[{...stage,reached:[1,2]},next]},base),[]);
  assert.deepEqual(stageGoals({...plan,steps:[{...stage,milestones:[]},next]},base),[{end:7,targets:[[1,11]]}]);
  const earlier={...stage,milestones:[{id:1,levels:[10]}],reached:[]};
  assert.deepEqual(stageGoals({steps:[earlier],feeds:[]},base),[]);
});

test('cap rises after a planned dreamfire, not before',()=>{
  const final={...next,milestones:[{id:1,levels:[12]}]};
  const result=stageGoals({steps:[stage,final],feeds:[feed]},base);
  assert.deepEqual(result,[{end:7,targets:[[1,11]]},{end:9,targets:[[1,12]]}]);
});

test('credit only victories, pin the confirmed cap, never grant an unapproved dreamfire',()=>{
  const r=view([],[[1,3]]);
  assert.equal(r.covered,3);
  assert.deepEqual(r.people.get(1),{id:1,points:1100,rank:11,maxRank:11});
  assert.equal(r.people.get(2).points,145);
  const s=view([feed],[[1,3],[8,9]]);
  assert.equal(s.covered,5);
  assert.deepEqual(s.people.get(1),{id:1,points:1120,rank:11,maxRank:12});
  assert.equal(s.people.get(2).points,175);
  assert.deepEqual(view([feed],[[1,3],[8,9]]),s);
  assert.equal(base[0].points,1030);
});

