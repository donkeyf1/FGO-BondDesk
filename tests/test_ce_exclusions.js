const test = require('node:test');
const assert = require('node:assert/strict');
const engine = require('../web/engine.js')();
require('../web/catalog.js');
const id = 9408990;
const ce = globalThis.BOND_CATALOG.ces.find(c=>c.id===id);
const other = {...ce, id:9111111,name:'备用',identity:9111111};
const data = {rateCap:5000,servants:[{id:1,name:'测试',rarity:5,
  growth:Array.from({length:15},(_,i)=>10000*(i+1)),variants:{0:{cost:3,traits:[301,2858]}}}],ces:[ce,other]};
const roster = {servants:[{id:1,rank:0,points:0,maxRank:10,ascension:0}],
  inventory:[{id,levels:[0,1]},{id:other.id,levels:[1]}]};
const conf = {mode:'runs',quest:{bond:1000,ap:40},level:10,maxCost:40,runLimit:2,teaCount:0,multiplier:2,onlyCnSupport:true,
 autoLanterns:0,manualLanterns:[],slots:[{servant:1},{support:true}],memoryMode:'low',cePriorityKeys:[id+':1']};
function selected(config,r=roster) {
  return engine.plan(data,r,config).steps.flatMap(step=>step.cards.flat()).filter(Boolean).map(c=>c.id);
}
test('排除礼装对自有和助战、全部突破档、附加、优先级生效，不修改账号',()=>{
 const before=JSON.stringify(roster);
 const opts={...conf,excludedCEIds:[id],supplementedCEs:[id+':1']};
 assert.deepEqual(selected(opts),[other.id,other.id]);
 assert.deepEqual(selected({...opts,excludedCEIds:[id,other.id]}),[]);
 assert.deepEqual(selected(opts,{...roster,inventory:[]}),[other.id]);
 assert.equal(JSON.stringify(roster),before);
});
test('多队普通位及零 COST 报酬位不能绕过排除，解除后原锁定仍可用',()=>{
 const slots=[{servant:1,grand:true,ce:other.id+':1',rewardCe:id+':1'},{support:true,ce:id+':0'}];
 const opts={...conf,quest:{...conf.quest,grand:true},grandMax:1,
  formations:[slots,[{servant:1,ce:id+':1'},{support:true,ce:id+':1'}]],declaredCEs:[id+':1']};
 const original=JSON.stringify(opts);
 assert.ok(!selected({...opts,excludedCEIds:[id]}).includes(id));
 assert.equal(JSON.stringify(opts),original);
 assert.ok(selected(opts).includes(id));
});

test('迦勒底之人 · 自有满破、未满破和零持有都不限制借用助战两档',()=>{
 const catalog={...data,ces:[ce]};
 for(const exact of [false,true])for(const own of [null,0,1])for(const borrowed of [0,1]){
   const account={...roster,ownedCEIds:own==null?[]:[id],
     inventory:own==null?[]:[{id,levels:[own],counts:own?[0,1]:[1,0]}]};
   const slots=[{servant:1,ce:own==null?'':id+':'+own},{support:true,ce:id+':'+borrowed}];
   const options={...conf,exact,slots,declaredCEs:[id+':0',id+':1']};
   const {cards}=engine.plan(catalog,account,options).steps[0];
   assert.equal(cards[0][0]?.level??null,own);
   assert.equal(cards[1][0].id,id);
   assert.equal(cards[1][0].level,borrowed);
   if(own==null){
     slots[0].ce=id+':0';
     assert.throws(()=>engine.plan(catalog,account,options),/第 1 位.*超出/);
     slots[0].ce=id+':1';
     const supplemented=engine.plan(catalog,account,{...options,supplementedCEs:[id+':1']});
     assert.deepEqual(supplemented.steps[0].cards.map(row=>row[0]?.level),[1,borrowed]);
   }
 }
});

test('编成候选跳过正在编辑的栏、空栏和占位，冲突定位到队号与具体栏位',()=>{
 const source=require('node:fs').readFileSync(require.resolve('../web/app.js'),'utf8');
 const code=source.slice(source.indexOf('function formationCELocks('),source.indexOf('function pickCE('));
 const drafts=[1,2].map(()=>({size:6,support:3,locked:[
   {ce:id+':1'}, {grand:true,rewardCe:''}, {ce:id+':0'}, {ce:'-1:0'}, {ce:'-1:0'}, {ce:''}
 ]}));
 const excluded=new Set();
 const stock=engine.ceStock(data.ces,roster.inventory);
 const {formationCELocks,formationCEConflict}=new Function('engine','catalog','account','formationDrafts','otherCEByKey','excludedCE','ceInfo','supplementedCEs',
   code+'\nreturn {formationCELocks,formationCEConflict};')(engine,data,roster,()=>drafts,new Map([['-1:0',{}]]),
      key=>excluded.has(key),new Map(data.ces.map(c=>[c.id,c])),new Set());
 assert.equal(formationCEConflict(),'');
 assert.equal(formationCELocks(stock,drafts[1],0,'ce').check(ce,1),null);
 assert.equal(formationCELocks(stock,drafts[1],1,'rewardCe').check(ce,1).index,0);
 assert.equal(formationCELocks(stock,drafts[1],2,'ce').check(ce,1,true),null);
 assert.ok(formationCELocks(stock,drafts[1],0,'ce').check(ce,0));
 drafts[1].locked[1].rewardCe=id+':0';
 assert.match(formationCEConflict(),/编队 2.*第 2 位报酬提升栏.*迦勒底之人/);
 const manual=engine.ceStock(data.ces);
 for(const [first,second] of [[0,1],[1,0]]){
   drafts[1].locked[0].ce=id+':'+first;
   drafts[1].locked[1].rewardCe=id+':'+second;
   assert.ok(formationCELocks(manual,drafts[1]).issue);
   assert.ok(formationCELocks(manual,drafts[1],1,'rewardCe').check(ce,second));
 }
 drafts[1].locked[1].rewardCe=id+':1';
 assert.match(formationCEConflict(),/编队 2.*第 2 位报酬提升栏.*第 1 位通常栏/);
 excluded.add(id+':1');
 assert.equal(formationCEConflict(),'');
 excluded.clear();
 drafts[1].locked[1].grand=false;
 assert.equal(formationCEConflict(),'');
});
