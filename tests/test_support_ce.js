const test=require('node:test');
const assert=require('node:assert/strict');
const engine=require('../web/engine.js')();
require('../web/catalog.js');
const ce=globalThis.BOND_CATALOG.ces.find(c=>c.id===9408990);
const solve=(traits,level,owned=false,card=ce)=>{
 const data={rateCap:5000,servants:[{id:1,name:'测试',rarity:5,growth:Array.from({length:15},(_,i)=>10000*(i+1)),variants:{0:{cost:3,traits}}}],ces:[card]};
 return engine.plan(data,{servants:[{id:1,rank:0,points:0,maxRank:10,ascension:0}],inventory:owned?[{id:ce.id,levels:[level]}]:[]},{
 mode:'runs',quest:{bond:1000,ap:40},level:10,maxCost:owned?15:3,runLimit:1,teaCount:0,multiplier:2,onlyCnSupport:true,
 autoLanterns:0,manualLanterns:[],slots:[{servant:1,ce:owned?ce.id+':'+level:''},{support:true,ce:ce.id+':'+level}],memoryMode:'low'
 }).steps[0];
};
test('国服助战迦勒底之人可选两档，不要求自持，不占用 COST',()=>{
 assert.equal(ce.cn,true);
 for (const level of [0,1]){
  const row=solve([301,2858],level);
  assert.equal(row.cards[1][0].id,ce.id);
  assert.equal(row.cost,3);
  assert.equal(row.rawBond,level?1200:1040);
  assert.equal(solve([],level).rawBond,1000);
 }
 assert.throws(()=>solve([301,2858],1,false,{...ce,cn:false}),/不可用/);
});
test('助战与自有可以分别携带迦勒底之人，只有自有扣费',()=>{
 const row=solve([301,2858],1,true);
 assert.equal(row.cost,15);
 assert.equal(row.rawBond,1400);
});
