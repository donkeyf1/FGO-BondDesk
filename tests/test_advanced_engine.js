const test=require('node:test');
const assert=require('node:assert/strict');
const engine=require('../web/engine.js')();
const growth=Array.from({length:15},(_,i)=>100*(i+1));
const catalog={rateCap:5000,servants:[1,2,3,4,5,6].map(id=>({id,name:'从者'+id,rarity:id===2?1:5,growth,
  variants:{0:{cost:3,traits:[]}}})),ces:[]};
function run(entries,advanced,config={}){
  const servants=entries.map(([points,maxRank=10],i)=>({id:i+1,rank:Math.floor(points/100),points,maxRank,ascension:0}));
  return engine.plan(catalog,{servants,inventory:[]},{
    mode:'runs',quest:{bond:20,ap:40},level:10,maxCost:114,runLimit:7,teaCount:0,multiplier:2,
    autoLanterns:0,manualLanterns:[],slots:[{},{}],memoryMode:'low',...config,advanced
  });
}

test('advanced disabled follows the original result, no mutation of caller data',()=>{
  const entries=[[920],[980],[1100,12]];
  const standard=run(entries);
  assert.deepEqual(run(entries,{enabled:false,policy:{1:{mode:'exclude'}}}),standard);
  assert.equal(standard.advancedNote,undefined);
  assert.deepEqual(run(entries,{}).steps,standard.steps);
});

test('never takes precedence over manual, automatic and fixed 15, already open gains remain',()=>{
  const cfg={autoLanterns:3,slots:[{servant:1,allowFixed15:true},{}],
    manualLanterns:[{id:1,maxLevel:14,mustFinish:true}]};
  const adv={policy:{1:{mode:'never'},2:{mode:'auto',level:11}}};
  const result=run([[1060,11],[1000]],adv,cfg);
  assert.deepEqual(result.feeds.map(f=>[f.id,f.level]),[[2,11]]);
  assert.ok(result.steps.some(step=>step.members.includes(1)&&step.gains.some(([id,amount])=>id===1&&amount>0)));
  assert.equal(cfg.manualLanterns[0].maxLevel,14);
  assert.equal(adv.policy[1].mode,'never');
});

test('explicit individual ceiling applies to manual and fixed lanterns',()=>{
  const a=run([[1000],[1000]],{policy:{1:{mode:'auto',level:11},2:{mode:'auto',level:12}}},
    {slots:[{servant:1,allowFixed15:true},{servant:2}],runLimit:25,autoLanterns:4,
      manualLanterns:[{id:2,maxLevel:14,mustFinish:true}]});
  assert.deepEqual(a.feeds.map(f=>[f.id,f.level]).sort(),[[1,11],[2,11],[2,12]]);
});

test('exclude cannot be overridden by a lock, auto filling or catch-up settings',()=>{
  const adv={policy:{1:{mode:'exclude'}}};
  assert.throws(()=>run([[1000],[790]],adv,{slots:[{servant:1}]}),/从者1.*禁止登场/);
  const a=run([[1040,11],[850],[300]],adv,{lanternCatchUpIds:[1],autoLanterns:1});
  assert.ok(a.steps.every(step=>!step.members.includes(1)));
  assert.ok(!a.feeds.some(f=>f.id===1));
});

test('prefer uses the automatic budget, never creates a new manual budget',()=>{
  const adv={policy:{1:{mode:'prefer',level:11}}};
  const a=run([[900],[1000]],adv,{autoLanterns:1,slots:[{}],runLimit:8});
  assert.deepEqual(a.feeds.map(f=>[f.id,f.level,f.source]),[[1,11,'auto']]);
  assert.equal(a.lanternPlan.manualBudget,0);
  assert.deepEqual(run([[900],[1000]],adv,{slots:[{}]}).feeds??[],[]);
});

test('must adds a separate mandatory budget and rejects outcomes below the requested level',()=>{
  const adv={policy:{1:{mode:'must',level:11}}};
  const a=run([[1000],[700]],adv);
  assert.equal(a.lanternPlan.manualBudget,1);
  assert.equal(a.lanternPlan.autoBudget,0);
  assert.ok(a.feeds.every(f=>f.id===1&&f.source==='manual'&&f.level===11));
  assert.ok(a.steps.some(s=>s.milestones.some(m=>m.id===1&&m.levels.includes(11))));
  assert.throws(()=>run([[700],[880]],adv),/从者1 至 Lv.11.*还差/);
  assert.throws(()=>run([[700],[880]],adv,{slots:[{servant:2}]}),/从者1.*固定位置/);
  assert.throws(()=>run([[1000]],{policy:{1:{mode:'must',level:0}}}),/从者1 至 Lv.15/);
  assert.throws(()=>run([[800]],{policy:{1:{mode:'must',level:10}}}),/从者1 至 Lv.10/);
});

test('low yield tail is cut before spending or crediting rewards and AP',()=>{
  const a=run([[980],[980]],{minEarners:2,policy:{1:{mode:'prefer'}}},{autoLanterns:1});
  assert.equal(a.runs,1);
  assert.equal(a.total,40);
  assert.equal(a.ap,40);
  assert.equal(a.feeds.length,0);
  assert.equal(a.lanternPlan.autoSpent,0);
  assert.equal(a.quartz,0);
  assert.equal(a.steps.flatMap(s=>s.milestones).length,2);
  assert.match(a.advancedNote,/至少 2 人/);
  assert.throws(()=>run([[900],[1000]],{minEarners:2}),/至少 2 名/);
});

test('forced grouping must keep enough earners on the last run of each batch, including tea',()=>{
  // The tempting 2→1 order would leave servant 4 only 19 points for the last
  // two runs at 20 per run. Reversing the blocks keeps three earners through run 5.
  const formations=[[1,2,3,4],[1,3,4,5]].map(row=>row.map(servant=>({servant})));
  for(const [bond,teaCount] of [[20,0],[10,18]]){
    const result=run([[760],[971],[961],[909],[864]],{minEarners:3,goal:'quartz'},
      {formations,frontBonus:true,quest:{bond,ap:40},runLimit:18,teaCount,forceGrouping:true});
    const grouped=result.forceGrouping.grouped;
    assert.ok(grouped);
    assert.equal(grouped.runs,5);
    assert.equal(grouped.switches,1);
    for(const plan of [result,grouped]){
      for(const row of plan.steps){
        const raw=new Map(row.rotationRaw);
        const last=row.gains.filter(([id,total])=>total>(row.runs-1)*raw.get(id)*(row.tea?2:1));
        assert.ok(last.length>=3,JSON.stringify(row.gains));
      }
    }
  }
});

test('goal selections prefer close milestones, then switch to 15 after the configured share',()=>{
  const entries=[[800],[885],[960],[1450,15]];
  const config={slots:[{}],runLimit:5};
  const nine=run(entries,{goal:'nine',ratio:50},config);
  assert.deepEqual(nine.steps[0].members,[2]);
  const ten=run(entries,{goal:'ten',ratio:30},config);
  assert.deepEqual(ten.steps[0].members,[3]);
  assert.equal(ten.steps[0].runs,2);
  assert.deepEqual(ten.steps[1].members,[4]);
  assert.deepEqual(run(entries,{goal:'fifteen'},config).steps[0].members,[4]);
});

test('lazy switching preserves the requested share of the reference objective',()=>{
  const ordinary=[[904],[913],[978],[924],[867]];
  const before=run(ordinary,{goal:'bond'});
  const after=run(ordinary,{goal:'bond',switching:'fewer',keep:100});
  assert.ok(after.total>=before.total);
  assert.ok(after.switches<=before.switches);
  const entries=[[910],[885],[960],[1450,15]];
  for(const goal of ['quartz','bond','ten']){
    const cfg={slots:[{}],runLimit:7};
    const result=run(entries,{goal,switching:'lazy',keep:90},cfg);
    const baseline=run(entries,{goal},cfg);
    const value=r=>goal==='quartz'?r.quartz:goal==='bond'?r.total:
      r.steps.flatMap(s=>s.milestones).filter(m=>m.levels.includes(10)).length;
    assert.ok(value(result)>=.9*value(baseline));
  }
});
