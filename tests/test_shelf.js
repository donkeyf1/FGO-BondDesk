const test=require('node:test'),assert=require('node:assert/strict');
const shelf=require('../web/shelf.js');
require('../web/shelf-data.js');require('../web/catalog.js');
const engine=require('../web/engine.js')();
const people=new Map(BOND_CATALOG.servants.map(p=>[p.id,p]));
const fixture={servants:[{id:502100,trainingCard:{level:60,limit:4}},{id:300100,trainingCard:{level:70,limit:4}},{id:100100,trainingCard:null},{id:111111111}]};
const rows=shelf.ownedRows(fixture,people,engine.servantRarity,shelfData.nick);
test('only owned and present, no demo or full catalogue fallback',()=>{
 assert.equal(rows.size,2);
 assert.equal(shelf.ownedRows(null,people).size,0);
 assert.equal(shelf.filtered(rows,{keyword:'呆毛王'}).length,0);
});
test('class, stars, name, alias, ID and levelling filters compose',()=>{
 const match=filters=>shelf.filtered(rows,filters).map(p=>p.id);
 assert.deepEqual(match({keyword:'库丘林',job:3}),[300100]);
 assert.deepEqual(match({keyword:'Ｃ狗',rank:3,only:true}),[502100]);
 assert.deepEqual(match({keyword:'#38'}),[502100]);
 assert.deepEqual(match({keyword:'大狗',job:5}),[]);
 assert.deepEqual(match({rank:0}),[]);
 assert.deepEqual(match({only:true}),[502100]);
});
test('honor current ascension and grail level',()=>{
 assert.equal(shelf.maxLevel(5,{limit:0}),50);
 assert.equal(shelf.maxLevel(4,{limit:4}),80);
 assert.equal(shelf.maxLevel(1,{limit:4,grails:1}),70);
 assert.equal(shelf.maxLevel(5,{limit:4,grails:15}),120);
});
test('queue rejects duplicate IDs, unowned, out-of-range and fractional targets',()=>{
 const t={id:502100,level:65};
 assert.equal(shelf.validTargets([t,{id:300100,level:80}],rows),true);
 for(const bad of [t,{id:100100,level:80},...[-1,0,121,80.3].map(level=>({...t,level}))])
  assert.equal(shelf.validTargets([t,{...bad,id:bad.id===502100&&bad!==t?300100:bad.id}],rows),false);
});
test('levelled and stored cards do not become duplicate targets',()=>{
 const body={userSvtCollection:[502100,300100].map(svtId=>({svtId,friendship:0,friendshipRank:0,friendshipExceedCount:0,status:2})),userSvt:[
  {svtId:502100,lv:60,limitCount:4},{svtId:502100,lv:1,limitCount:0},{svtId:300100,lv:40,status:4}]};
 const a=engine.readCapture(body,BOND_CATALOG);
 const active=shelf.ownedRows(a,people,engine.servantRarity,shelfData.nick);
 assert.equal(active.size,1);assert.equal(active.get(502100).level,60);
});

test('兽阶为单一筛选组，不合并不同从者',()=>{
 const people=new Map([33,38,40,1].map((classId,id)=>[id,{id,classId,stars:5,no:id}]));
 assert.deepEqual(shelf.filtered(people,{job:33}).map(p=>p.classId),[40,38,33]);
 assert.equal(shelf.filtered(people,{job:0}).length,4);
 assert.equal(shelf.filtered(people,{job:1}).length,1);
});
