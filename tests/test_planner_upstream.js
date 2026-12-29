/* SPDX-License-Identifier: AGPL-3.0-or-later */
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const {readCapture, readCaptureText, plan, groupCEs, ceEffectsForQuest, manualFormChoices, servantRarity, ceStock, normalizeCEInventory} = require('../web/engine.js')();

const growth = Array.from({length: 16}, (_, i) => (i + 1) * 100);
const person = (id, traits = []) => ({id, no: id, name: `从者 ${id}`, growth, variants: {4: {cost: 1, traits}}});
const held = (id, points = 0, rank = 0, maxRank = 10) => ({id, points, rank, maxRank, ascension: 4, grand: false});
const effect = (rate, flat = 0, target = []) => ({team: true, rate, flat, target});
const card = (id, effects) => ({id, name: `礼装 ${id}`, cost: 1, identity: id, cn: true,
  variants: [0, 1].map(() => ({own: effects, support: effects}))});
const catalog = (servants, ces = []) => ({servants, ces, rateCap: 5000});
const account = (servants, ids = []) => ({servants, inventory: ids.map((id) => ({id, levels: [1]}))});
const config = (patch = {}) => ({
  mode: 'runs', level: 10, quest: {bond: 10, ap: 40}, maxCost: 20, apBudget: null, runLimit: 2,
  teaCount: 0, multiplier: 2, finishLanterns: true, frontBonus: false, eventBonus: true,
  exact: true, onlyCnSupport: true, grandMax: 0, supplementedCEs: [], excludedServants: [],
  slots: [{}, {}], ...patch,
});

test('locked team bonuses favor a double match at full COST regardless of roster order', () => {
  const servants = [person(1), person(2), person(3, [100]), person(4, [100, 2780])];
  const data = catalog(servants, [card(11, [effect(200, 0, [100])]), card(12, [effect(200, 0, [2780])])]);
  for (const ids of [[1, 2, 3, 4], [4, 3, 2, 1]]) {
    const player = account(ids.map((id) => held(id, 900, 9)), [11, 12]);
    const result = plan(data, player, config({exact: false, runLimit: 1, maxCost: 5,
      slots: [{servant: 1, ce: '11:1'}, {servant: 2, ce: '12:1'}, {support: true, ce: '-1:0'}, {}]}));
    assert.equal(result.steps[0].cost, 5);
    assert.deepEqual(result.steps[0].gains.at(-1), [4, 14]);
  }
});

test('actual automatic cards beat higher estimates from unequipped cards at equal or lower servant COST', () => {
  const ces = [1, 2, 3, 4].map((trait) => card(10 + trait, [effect(trait <= 2 ? 200 : 300, 0, [trait])]));
  for (const cost of [2, 1]) {
    const servants = [person(1, [1, 2]), person(2, [1, 2]), person(3, [1, 2]),
      {...person(4), variants: {4: {cost: 2, traits: [1, 3, 4]}}},
      {...person(5), variants: {4: {cost, traits: [1, 2]}}}];
    const player = account(servants.map(({id}) => held(id, 900, 9)), ces.map(({id}) => id));
    const result = plan(catalog(servants, ces), player, config({exact: false, runLimit: 1, maxCost: 9,
      slots: [{servant: 1}, {servant: 2}, {servant: 3, ce: '-1:0'}, {ce: '-1:0'}]}));
    assert.deepEqual(result.steps[0].gains.at(-1), [5, 14]);
    assert.equal(result.steps[0].cost, 7 + cost);
  }
});

test('later locked CE cost is reserved even when every beam entry could buy an earlier CE', () => {
  const ces = Array.from({length: 26}, (_, i) => card(11 + i, [effect(100 + i)]));
  const data = catalog([person(1), person(2)], ces);
  const player = account([held(1), held(2)], ces.map(({id}) => id));
  for (const memoryMode of ['normal', 'low']) {
    const result = plan(data, player, config({exact: false, runLimit: 1, maxCost: 3, memoryMode,
      slots: [{servant: 1}, {servant: 2, ce: '11:1'}]}));
    assert.equal(result.total, 22);
    assert.equal(result.steps[0].cost, 3);
    assert.deepEqual(result.steps[0].cards.map(([ce]) => ce?.id), [undefined, 11]);
  }
});

test('pair search trades servant COST for a useful automatic CE', () => {
  const servants = [[4, [1, 2, 3]], [3, [1]], [4, [2, 3]], [3, []], [5, [1]]]
    .map(([cost, traits], i) => ({...person(i + 1), variants: {4: {cost, traits}}}));
  const ces = [2, 3, 3].map((cost, i) => ({...card(11 + i, [effect(200, 0, [i + 1])]), cost}));
  const player = account(servants.map(({id}) => held(id, 900, 9)), [11, 12, 13]);
  for (const exact of [false, true]) {
    const result = plan(catalog(servants, ces), player, config({runLimit: 1, maxCost: 8, exact}));
    assert.equal(result.total, 22);
    assert.deepEqual([...result.steps[0].members].sort(), [2, 4]);
    assert.equal(result.steps[0].cost, 8);
  }
});

test('exact search retains different front and rear outcomes with twelve candidates', () => {
  const servants = Array.from({length: 14}, (_, i) => person(i + 1, i === 13 ? [1] : []));
  const player = account(servants.map(({id}) => held(id)), [11]);
  const result = plan(catalog(servants, [card(11, [effect(500, 0, [1])])]), player, config({
    exact: true, runLimit: 1, frontBonus: true, slots: [{servant: 1}, {servant: 2}, {}, {}],
  }));
  assert.equal(result.proven, true);
  assert.equal(result.steps[0].members[2], 14);
  assert.equal(result.total, 52);
});

test('quartz mode counts low-rarity and special-servant rewards at the correct bond levels', () => {
  const fixtures = [
    [{...person(1), rarity: 1}, 8, 0],
    [{...person(1), rarity: 1}, 9, 1],
    [{...person(2), rarity: 2}, 7, 0],
    [{...person(2), rarity: 2}, 8, 1],
    [{...person(2), rarity: 2}, 9, 1],
    [person(1100100), 6, 2],
    [person(800100), 6, 2],
    [{...person(3), rarity: 5}, 10, 0],
  ];
  for (const [servant, level, quartz] of fixtures) {
    const row = held(servant.id, growth[level - 1] - 1, level - 1);
    const result = plan(catalog([servant]), account([row]), config({optimizeQuartz: true, runLimit: 1, slots: [{}]}));
    assert.equal(result.quartz, quartz, `${servant.id} at Lv.${level}`);
    assert.equal(result.runs, 1);
  }
  assert.equal(servantRarity(person(1100100)), 0);
  assert.equal(servantRarity(person(800100)), 4);
});

test('quartz mode prefers a reachable reward when another servant starts exactly at a reward threshold', () => {
  const data = catalog([101, 102].map((id) => ({...person(id), rarity: 5})));
  const player = account([held(101, growth[5], 6), held(102, growth[5] - 1, 5)]);
  for (const exact of [false, true]) {
    const result = plan(data, player, config({optimizeQuartz: true, exact, runLimit: 1, slots: [{}]}));
    assert.equal(result.quartz, 3);
    assert.deepEqual(result.steps[0].members, [102]);
    if (exact) assert.equal(result.proven, true);
  }
});

test('exact quartz mode breaks a reward tie with effective bond', () => {
  const data = catalog([101, 102].map((id) => ({...person(id), rarity: 5})));
  const player = account([held(101, growth[8] - 1, 8, 9), held(102, growth[8] - 2, 8, 9)]);
  const result = plan(data, player, config({optimizeQuartz: true, runLimit: 1, slots: [{}]}));
  assert.equal(result.quartz, 3);
  assert.equal(result.total, 2);
  assert.deepEqual(result.steps[0].members, [102]);
});

test('quartz mode respects bond caps and only counts dreamfire rewards reached by the plan', () => {
  const servant = {...person(101), rarity: 5};
  const data = catalog([servant]);
  const player = account([held(101, growth[10] - 1, 10, 11)]);
  const settings = config({optimizeQuartz: true, runLimit: 1, slots: [{servant: 101}], finishLanterns: false});
  const capped = plan(data, player, settings);
  assert.equal(capped.runs, 0);
  assert.equal(capped.quartz, 0);
  assert.equal(plan(data, player, {...settings, finishLanterns: true}).quartz, 30);
  const manual = plan(data, account([held(101, growth[9], 10)]), {
    ...settings, quest: {ap: 40, bond: 100}, manualLanterns: [{id: 101, maxLevel: 11, mustFinish: true}],
  });
  assert.equal(manual.lanternPlan.complete, true);
  assert.deepEqual(manual.feeds, [{afterRun: 0, id: 101, level: 11, source: 'manual'}]);
  assert.equal(manual.quartz, 30);
  assert.equal(plan(data, player, {...settings, mode: 'all', level: 11}).quartz, 30);
  assert.equal(plan(data, player, {...settings, finishLanterns: true, optimizeQuartz: false}).quartz, 30);
});

test('capture imports non-rounded account points and derives the unlocked level', () => {
  const raw = {response: [{credential: 'ignored'}], cache: {replaced: {
    userSvtCollection: [{svtId: '1', status: '2', friendship: '1043', friendshipRank: '10', friendshipExceedCount: '1', maxLimitCount: '4'}],
    userSvt: [{svtId: '1', status: '0', dispLimitCount: '3', lv: '100'}, {svtId: '9000001', limitCount: '4'}],
  }}};
  const parsed = readCapture(raw, catalog([person(1)], [card(9000001, [effect(50)])]));
  assert.deepEqual(parsed.servants, [held(1, 1043, 10, 11)]);
  assert.deepEqual(parsed.inventory, [{id: 9000001, levels: [1], counts: [0, 1]}]);
  assert.equal(JSON.stringify(parsed).includes('credential'), false);
});

test('登录抓包按满破档位分开计数，排除保管室和不可用卡', () => {
  const raw = {userSvtCollection: [{svtId: 1, status: 2, friendship: 0, friendshipRank: 0, friendshipExceedCount: 0}],
    userSvt: [{svtId: 1}, ...[0, 3, 4, 4, 4].map(limitCount => ({svtId: 11, limitCount})), {svtId: 11, limitCount: 4, status: 4}],
    userSvtStorage: [{svtId: 11, limitCount: 4}]};
  assert.deepEqual(readCapture(raw, catalog([person(1)], [card(11, [effect(50)])])).inventory,
    [{id: 11, levels: [0, 1], counts: [2, 3]}]);
});

test('抓包五星优先满破，未满破最多五张，四星各档保持原样', () => {
  const ces = [11,12,13].map(id => ({...card(id, [effect(50)]), cost:id===13?9:12}));
  const raw = {userSvtCollection: [{svtId:1,status:2,friendship:0,friendshipRank:0,friendshipExceedCount:0}],
    userSvt: [{svtId:1}, ...ces.flatMap(({id}) => [0,1,2,3,2,1,...(id===12 ? [] : [4,4])].map(limitCount=>({svtId:id,limitCount})))],
    userSvtStorage: [{svtId:12,limitCount:4}]};
  const parsed = readCapture(raw, catalog([person(1)], ces));
  assert.deepEqual(parsed.inventory, [
    {id:11,levels:[1],counts:[0,1]},
    {id:12,levels:[0],counts:[5,0]},
    {id:13,levels:[0,1],counts:[6,2]},
  ]);
  const prior = [{id:11,levels:[0,1]}, {id:12,levels:[0]}];
  const before = structuredClone(prior);
  assert.deepEqual(normalizeCEInventory(ces, prior), [{id:11,levels:[1]}, {id:12,levels:[0]}]);
  assert.deepEqual(prior,before);
});

test('五星库存已知为零与无库存信息分开，账号优先于手动附加，助战独立', () => {
  const ce={...card(11,[effect(100)]),cost:12};
  const caps=(inventory,extras=[])=>{
    const stock=ceStock([ce],inventory,extras);
    assert.equal(stock.describe(ce,1,true).copies,1);
    assert.equal(stock.describe(ce,0,true).copies,1);
    return [0,1].map(level=>stock.describe(ce,level).copies);
  };
  assert.deepEqual(caps([]),[5,1]);
  assert.deepEqual(caps([],['11:1']),[0,1]);
  assert.deepEqual(caps([{id:11,levels:[0,1]}]),[0,1]);
  assert.deepEqual(caps([{id:11,levels:[0]}]),[5,0]);
  assert.deepEqual(caps([{id:11,levels:[0],counts:[2,0]}],['11:1']),[2,0]);
  assert.deepEqual(caps([{id:11,levels:[1],counts:[0,0]}],['11:1']),[0,0]);
  assert.deepEqual(caps([{id:11,levels:[0],counts:[7,2]}]),[0,1]);
  for (const first of [0,1]) {
    const reserve=ceStock([ce]).reservations();
    assert.equal(reserve(ce,first,false,0),null);
    assert.match(reserve(ce,1-first,false,1,true).message,/第 2 位报酬提升栏.*第 1 位通常栏.*不能同时/);
    assert.equal(reserve(ce,1-first,true,2),null);
  }
});

test('手动锁和自动补位共用同一库存，四星两档可并存，五星有满破即不分配未满破', () => {
  const player = {...account([held(1), held(2), held(3)]), inventory: [{id: 11, levels: [0,1], counts: [2,2]}]};
  const settings = config({quest:{ap:40,bond:100,grand:true}, grandMax:1, maxCost:99, runLimit:1});
  const data = catalog([person(1),person(2),person(3)], [{...card(11,[effect(100)]),cost:9}]);
  const slots = [{servant:1, grand:true, ce:'11:1', rewardCe:'11:1'}, {servant:2,ce:'11:0'}, {servant:3,ce:'11:0'}, {support:true,ce:'11:1'}];
  for (const exact of [false,true]) {
    data.ces[0].cost=9;
    const run = slots => plan(data, player, {...settings, exact, slots}).steps[0];
    assert.equal(run(slots).cards.flat().filter(Boolean).length, 5);
    assert.throws(()=>run([...slots.slice(0,2),{servant:3,ce:'11:1'}]),/第 3 位.*超出/);
    const open = [{servant:1,grand:true,ce:'11:1'}, {servant:2}, {servant:3}];
    assert.deepEqual(run(open).cards.flat().filter(Boolean).map(x=>x.level).sort(),[0,0,1,1]);
    data.ces[0].cost=12;
    assert.throws(()=>run(slots),/第 1 位.*超出/);
    assert.throws(()=>run([{servant:1,ce:'11:1'},...slots.slice(1)]),/第 2 位.*不可用/);
    assert.deepEqual(run(open).cards.flat().filter(Boolean).map(x=>x.level),[1]);
    assert.deepEqual(run([{servant:1,grand:true},{servant:2},{support:true,ce:'11:0'}]).cards.flat().filter(Boolean).map(x=>x.level),[1,0]);
  }
});

test('五星跨栏双向互斥，未知可手锁五张，已知自动补位不得超量，旧数据只自动用已确认的份数', () => {
  const ids=[1,2,3,4,5];
  const data=catalog(ids.map(id=>person(id)),[{...card(11,[effect(100)]),cost:12}]);
  const slots=ids.map(servant=>({servant,grand:servant===1}));
  const settings=config({quest:{ap:40,bond:100,grand:true},grandMax:1,maxCost:120,runLimit:1,slots,declaredCEs:['11:0','11:1']});
  for(const exact of [false,true]){
    const run=(inventory,patch={})=>plan(data,{servants:ids.map(id=>held(id)),inventory},
      {...settings,exact,...patch}).steps[0].cards.flat().filter(Boolean).map(x=>x.level);
    for(const first of [0,1]){
      assert.throws(()=>run([],{slots:[{servant:1,grand:true,ce:'11:'+first,rewardCe:'11:'+(1-first)}]}),/满破和未满破不能同时/);
      assert.throws(()=>run([],{slots:[{servant:1,ce:'11:'+first},{servant:2,ce:'11:'+(1-first)}]}),/满破和未满破不能同时/);
    }
    const five=slots.map(slot=>({...slot,ce:'11:0'}));
    assert.deepEqual(run([],{slots:five}),[0,0,0,0,0]);
    assert.throws(()=>run([],{slots:[{...five[0],rewardCe:'11:0'},...five.slice(1)]}),/超出/);
    for(const n of [0,1,2,3,4,5,6]){
      const inventory=[{id:11,levels:[0],counts:[n,0]}];
      assert.deepEqual(run(inventory),Array(Math.min(n,5)).fill(0));
      if(n)assert.deepEqual(run(inventory,{slots:[{...slots[0],rewardCe:'11:0'},...slots.slice(1)]}),Array(Math.min(n,5)).fill(0));
    }
    assert.deepEqual(run([{id:11,levels:[0]}]),[0]);
    assert.deepEqual(run([{id:11,levels:[0,1]}]),[1]);
    assert.deepEqual(run([],{supplementedCEs:['11:1','11:0']}),[1]);
    assert.throws(()=>run([],{supplementedCEs:['11:1'],slots:[{servant:1,ce:'11:0'}]}),/超出/);
    assert.deepEqual(run([{id:11,levels:[0],counts:[2,0]}],{supplementedCEs:['11:1']}),[0,0]);
  }
});

test('low-memory search can still prove a small plan and never reuses the same owned CE twice', () => {
  const data = catalog([person(1), person(2)], [card(11, [effect(200)]), card(12, [effect(500, 0, [9])])]);
  const player = account([held(1), held(2)], [11, 12]);
  const settings = config({memoryMode: 'low', runLimit: 1, quest: {ap: 40, bond: 100},
    slots: [{servant: 1}, {servant: 2}]});
  for (const exact of [false, true]) {
    const result = plan(data, player, {...settings, exact});
    assert.deepEqual(result.steps[0].gains, [[1, 120], [2, 120]]);
    assert.equal(result.steps[0].cards.flat().filter(Boolean).length, 1);
    if (exact) assert.equal(result.proven, true);
  }
});

test('capture records the identity of owned CEs even if only non-MLB or in storage', () => {
  const fixture = {userSvtCollection: [{svtId: 1, status: 2, friendship: 0, friendshipRank: 0, friendshipExceedCount: 0}],
    userSvt: [{svtId: 1}, {svtId: 9000001, limitCount: 3}], userSvtStorage: [{svtId: 9000002, limitCount: 4}]};
  const parsed = readCapture(fixture, catalog([person(1)], [card(9000001, [effect(50)]), card(9000002, [effect(50)])]));
  assert.deepEqual(parsed.inventory, [{id: 9000001, levels: [0], counts: [1, 0]}]);
  assert.deepEqual(parsed.ownedCEIds, [9000001, 9000002]);
});

test('capture text imports plain and Base64 login JSON with the same exact points and CE inventory', () => {
  const fixture = [{response: [{message: '测试😀'}], cache: {replaced: {
    userSvtCollection: [{svtId: 1, status: 2, friendship: 1043, friendshipRank: 10, friendshipExceedCount: 1}],
    userSvt: [{svtId: 1}, {svtId: 9000001, limitCount: 4}],
  }}}];
  const data = catalog([person(1)], [card(9000001, [effect(50)])]);
  const json = JSON.stringify(fixture);
  const base64 = Buffer.from(json).toString('base64');
  const base64url = Buffer.from(json).toString('base64url');
  const expected = readCapture(fixture, data);
  for (const text of [`\uFEFF${json}\n`, base64, `${base64.slice(0, 32)}\r\n${base64.slice(32)}`,
    base64url, encodeURIComponent(base64)]) {
    assert.deepEqual(readCaptureText(text, data), expected);
  }
});

test('invalid capture text reports a format error and valid unrelated JSON reports missing game data', () => {
  const data = catalog([]);
  for (const invalid of ['{', '###', '%zz', '/w==', Buffer.from('not JSON').toString('base64')]) {
    assert.throws(() => readCaptureText(invalid, data), /无法解析此文件/);
  }
  for (const unrelated of ['{}', 'e30=']) {
    assert.throws(() => readCaptureText(unrelated, data), /没有找到 userSvtCollection/);
  }
});

test('locked alternatives share progress, budget and CE copies, and can prove a mixed rotation', () => {
  const data = catalog([person(1), person(2), person(3), person(4)], [card(9000001, [effect(100)])]);
  const player = account([held(1, 100), held(2, 100), held(3, 78), held(4, 89)], [9000001]);
  const formations = [3, 4].map((id) => [{servant: 1, ce: '9000001:1'}, {servant: 2}, {servant: id}]);
  const result = plan(data, player, config({mode: 'all', level: 1, formations, apBudget: 120, switchExtraRuns: 0}));
  assert.equal(result.proven, true);
  assert.equal(result.switches, 1);
  assert.equal(result.shortfalls.length, 0);
  assert.equal(result.eligible, 4);
  assert.equal(result.ap, 120);
  assert.deepEqual([...result.steps].sort((a, b) => a.formationIndex - b.formationIndex).map((step) =>
    [step.formationIndex, step.members, step.runs, step.cards[0][0].id]), [
    [0, [1, 2, 3], 2, 9000001], [1, [1, 2, 4], 1, 9000001],
  ]);
  assert.equal(result.switchSearch.provenSwitches, true);
});

test('a rotation keeps movable team CEs in the same slots in both searches', () => {
  const data = catalog([1, 2, 3, 4].map((id) => person(id)), [card(11, [effect(100)]), card(12, [effect(200)])]);
  const player = account([held(1, 100), held(2, 100), held(3), held(4)], [11, 12]);
  for (const reward of [false, true]) {
    const field = reward ? 'rewardCe' : 'ce';
    const slot = (servant, locked) => ({servant, ...(reward ? {grand: true, ce: '-1:0'} : {}), ...locked});
    const formations = [
      [slot(1, {[field]: '11:1'}), slot(2, {[field]: '12:1'}), {servant: 3, ce: '-1:0'}],
      [slot(1), slot(2), {servant: 4, ce: '-1:0'}],
    ];
    for (const exact of [false, true]) {
      const result = plan(data, player, config({mode: 'all', level: 1, exact, formations,
        quest: {bond: 100, ap: 40, grand: reward}, grandMax: reward ? 2 : 0, apBudget: 80, switchExtraRuns: 0}));
      assert.equal(result.runs, 2);
      assert.equal(result.switches, 1);
      assert.equal(result.switchSearch.baselineSwitches, 1);
      assert.equal(result.total, 200);
      for (const [i, step] of result.steps.entries()) {
        assert.equal(step.rawBond, 390);
        assert.deepEqual(step.gains, [[step.formationIndex + 3, 100]]);
        assert.equal(step.cost, 6);
        assert.deepEqual(step.cards.slice(0, 2).map((pair) => pair[Number(reward)].id), [11, 12], `stage ${i + 1}`);
      }
    }
  }
});

test('a rotation keeps wearer-dependent bonuses even when this requires moving CEs', () => {
  const data = catalog([1, 2, 3, 4].map((id) => person(id, [id])), [
    card(11, [effect(100), {...effect(100), wearer: [2]}]),
    card(12, [effect(200), {...effect(200), wearer: [1]}]),
  ]);
  const player = account([held(1, 100), held(2, 100), held(3), held(4)], [11, 12]);
  const formations = [
    [{servant: 1, ce: '11:1'}, {servant: 2, ce: '12:1'}, {servant: 3, ce: '-1:0'}],
    [{servant: 1}, {servant: 2}, {servant: 4, ce: '-1:0'}],
  ];
  const result = plan(data, player, config({mode: 'all', level: 1, exact: false, formations,
    quest: {bond: 100, ap: 40}, apBudget: 80}));
  assert.deepEqual(result.steps.map((step) => [step.formationIndex, step.rawBond, step.cards.slice(0, 2).map(([ce]) => ce.id)]), [
    [1, 480, [12, 11]], [0, 390, [11, 12]],
  ]);
});

test('a rotation keeps rear servants in place with their personal CEs and retains front-row bond', () => {
  const servants = [1, 2, 3, 4, 5, 7].map((id) => person(id, [id]));
  const personal = {...effect(200), team: false, wearer: [5]};
  const formations = [
    [{servant: 1}, {servant: 2}, {servant: 3}, {servant: 5}, {servant: 4}, {support: true}],
    [{servant: 7}, {servant: 2}, {servant: 3}, {}, {}, {support: true}],
  ];
  for (const ces of [[], [card(11, [personal])]]) for (const exact of [false, true]) {
    const player = account([held(1, 85), held(2, 200), held(3, 200), held(4, 50), held(5, 50), held(7, 85)],
      ces.map((ce) => ce.id));
    const result = plan(catalog(servants, ces), player, config({mode: 'all', level: 2, exact, formations,
      quest: {bond: 100, ap: 40}, frontBonus: true, apBudget: 80, switchExtraRuns: 0}));
    assert.equal(result.runs, 2);
    assert.equal(result.switches, 1);
    assert.equal(result.total, 530);
    assert.equal(result.shortfalls.length, 0);
    const firstGains = new Map(result.steps[0].gains);
    const lastGains = new Map(result.steps[1].gains);
    assert.equal(firstGains.get(4), 100);
    assert.equal(lastGains.get(4), 50);
    assert.equal(firstGains.get(5), ces.length ? 120 : 100);
    assert.equal(lastGains.get(5), ces.length ? 30 : 50);
    const steps = [...result.steps].sort((a, b) => a.formationIndex - b.formationIndex);
    assert.deepEqual(steps.map((row) => row.members), [[1, 2, 3, 5, 4, null], [7, 2, 3, 5, 4, null]]);
    for (const row of steps) {
      assert.equal(row.supportIndex, 5);
      assert.equal(row.rawBond, ces.length ? 580 : 560);
      assert.equal(row.cards[3][0]?.id, ces[0]?.id);
      assert.equal(row.cards[4][0], null);
    }
  }
});

test('a servant pinned in one alternative remains available for automatic slots in others', () => {
  const data = catalog([person(1), person(2), person(3)]);
  const player = account([held(1, 100), held(2), held(3, 100)]);
  const formations = [[{servant: 1}, {}, {servant: 3}], [{servant: 2}]];
  const result = plan(data, player, config({level: 1, formations, exact: false, runLimit: 1}));
  assert.equal(result.steps[0].formationIndex, 0);
  assert.deepEqual(result.steps[0].members, [1, 2, 3]);
  const excluded = plan(data, player, config({level: 1, formations, excludedServants: [2], runLimit: 1}));
  assert.equal(excluded.steps[0].formationIndex, 1);
});

test('exact search and rendering metadata preserve each formation’s support position', () => {
  const data = catalog([person(1)]);
  const player = account([held(1)]);
  const formations = [[{servant: 1}], [{servant: 1}, {support: true}]];
  const result = plan(data, player, config({formations, frontBonus: true, quest: {bond: 100, ap: 40}, runLimit: 1}));
  assert.equal(result.total, 124);
  assert.equal(result.proven, true);
  assert.equal(result.steps[0].formationIndex, 1);
  assert.equal(result.steps[0].supportIndex, 1);
  assert.throws(() => plan(data, player, config({formations: [formations[0], [{servant: 1}, {servant: 1}]]})),
    /编队 2：锁定从者不能重复/);
});

test('dreamfire unlock and Bond 15 progress carry across alternative formations', () => {
  const data = catalog([person(1), person(2), person(3)]);
  const player = account([held(1, 1400, 14, 14), held(2, 0, 0, 10), held(3, 100, 1, 10)]);
  const formations = [[{servant: 1, allowFixed15: true}, {servant: 3}], [{servant: 1}, {servant: 2}]];
  const result = plan(data, player, config({formations, level: 2, quest: {bond: 100, ap: 40}, runLimit: 2}));
  assert.equal(result.runs, 2);
  assert.equal(result.lanternPlan.manualSpent, 1);
  assert.equal(result.feeds[0].afterRun, 0);
  assert.ok(result.steps[1].bond15.includes(1));
  assert.equal(result.total, 325);
});

test('dreamfire count shares the manual, automatic and pinned Lv.15 pools and stops at the target', () => {
  const data = catalog([person(1), person(2), person(3)]);
  const player = account([held(1, 1200, 12, 12), held(2, 1400, 14, 14), held(3, 1300, 13, 13)]);
  const settings = config({mode: 'lanterns', lanternTarget: 3, quest: {bond: 100, ap: 40}, apBudget: 80,
    slots: [{servant: 1}, {servant: 2}, {servant: 3, allowFixed15: true}],
    manualLanterns: [{id: 1, maxLevel: 13}], autoLanterns: 1, switchExtraRuns: 1});
  const result = plan(data, player, settings);
  assert.equal(result.runs, 1);
  assert.equal(result.lanternPlan.filled, 3);
  assert.equal(result.lanternPlan.manualBudget, 3);
  assert.equal(result.lanternPlan.autoBudget, 1);
  assert.equal(result.lanternPlan.complete, true);
  assert.equal(result.switchSearch.provenSwitches, true);
  assert.deepEqual(result.feeds.map(({id, source, afterRun, filledAfter}) => [id, source, afterRun, filledAfter]),
    [[1, 'manual', 0, 1], [2, 'auto', 0, 1], [3, 'manual', 0, 1]]);
});

test('a previously unlocked rank and a newly fed but unfinished rank do not count', () => {
  const data = catalog([person(1)]);
  const player = account([held(1, 1000, 10, 11)]);
  const settings = config({mode: 'lanterns', lanternTarget: 1, quest: {bond: 50, ap: 40},
    manualLanterns: [{id: 1, maxLevel: 12}], slots: [{servant: 1}]});
  const short = plan(data, player, {...settings, apBudget: 120});
  assert.equal(short.lanternPlan.filled, 0);
  assert.equal(short.quartz, 30);
  assert.equal(short.lanternPlan.complete, false);
  assert.deepEqual(short.feeds, [{afterRun: 2, id: 1, level: 12, source: 'manual'}]);
  const complete = plan(data, player, {...settings, apBudget: 240});
  assert.equal(complete.runs, 4);
  assert.equal(complete.lanternPlan.filled, 1);
  assert.equal(complete.quartz, 60);
  assert.equal(complete.feeds[0].filledAfter, 4);
});

test('the dreamfire count goal can choose a longer gap that a targeted CE fills faster', () => {
  const data = catalog([person(1), person(2, [900])], [card(11, [effect(1000, 0, [900])])]);
  const player = account([held(1, 1000, 10), held(2, 997, 9)], [11]);
  const result = plan(data, player, config({mode: 'lanterns', lanternTarget: 1, autoLanterns: 1,
    quest: {bond: 25, ap: 40}, slots: [{}]}));
  assert.equal(result.runs, 3);
  assert.equal(result.lanternPlan.autoSpent, 1);
  assert.equal(result.lanternPlan.filled, 1);
  assert.deepEqual(result.feeds, [{id: 2, afterRun: 1, level: 11, source: 'auto', filledAfter: 3}]);
});

test('fixed-budget rotations explore stronger plans while completing a specified dreamfire', () => {
  const roster = [[4, 3, 9900], [3, 3, 155], [16, 2, 552], [12, 3, 312], [7, 1, 429], [12, 1, 99], [12, 3, 172]];
  const servants = roster.map(([cost, trait], i) => ({...person(i + 1), variants: {4: {cost, traits: [trait]}},
    growth: Array.from({length: 16}, (_, rank) => (rank + 1) * 1000)}));
  const ces = [500, 200, 200].map((rate, i) => ({...card(11 + i, [effect(rate, 0, [i + 1])]), cost: 12}));
  const player = account(roster.map(([, , points], i) => held(i + 1, points, i === 0 ? 9 : 0)), [11, 12, 13]);
  const phases = [];
  const result = plan(catalog(servants, ces), player, config({mode: 'runs', level: 1, runLimit: 13, maxCost: 34, frontBonus: true,
    exact: false, quest: {bond: 100, ap: 40}, slots: [{servant: 1}, {}, {}],
    manualLanterns: [{id: 1, maxLevel: 11, mustFinish: true}]}), ({rotationSearch}) => phases.push(rotationSearch));
  assert.ok(phases.includes('lanterns'));
  assert.equal(result.runs, 13);
  assert.equal(result.total, 4269);
  assert.equal(result.total, result.steps.flatMap((step) => step.gains).reduce((total, [, gain]) => total + gain, 0));
  assert.equal(result.lanternPlan.complete, true);
  assert.deepEqual(result.feeds, [{id: 1, afterRun: 1, level: 11, source: 'manual'}]);
  assert.ok(result.steps.every(({cost, members}) => cost <= 34 && members[0] === 1));
});

test('selected catch-up takes priority above the scoring cap and reports a budget shortfall', () => {
  const data = catalog([person(1), person(2), person(3)]);
  const player = account([held(1, 1250, 12, 13), held(2, 0), held(3, 1200, 12, 12)]);
  const settings = config({level: 10, finishLanterns: false, slots: [{}], lanternCatchUpIds: [1, 3]});
  const short = plan(data, player, settings);
  assert.deepEqual(short.steps[0].gains, [[1, 20]]);
  assert.deepEqual(short.lanternPlan.unmet, [{id: 1, gap: 30, catchUpLevel: 13}]);
  assert.equal(short.lanternPlan.complete, false);
  const complete = plan(data, player, {...settings, mode: 'all', slots: [{servant: 1}], switchExtraRuns: 0});
  assert.equal(complete.runs, 5);
  assert.equal(complete.lanternPlan.complete, true);
  assert.deepEqual(complete.feeds, []);
  assert.equal(complete.switchSearch.provenSwitches, true);
});

test('catch-up is required alongside newly fed dreamfire and does not count toward its quota', () => {
  const data = catalog([person(1), person(2)]);
  const player = account([held(1, 1250, 12, 13), held(2, 1000, 10, 10)]);
  const settings = config({mode: 'lanterns', lanternTarget: 1, quest: {bond: 100, ap: 40}, slots: [{}],
    manualLanterns: [{id: 2, maxLevel: 11}], lanternCatchUpIds: [1]});
  const result = plan(data, player, settings);
  assert.equal(result.runs, 2);
  assert.equal(result.lanternPlan.filled, 1);
  assert.equal(result.lanternPlan.complete, true);
  assert.deepEqual(result.feeds.map(({id, level}) => [id, level]), [[2, 11]]);
  const excluded = plan(data, player, {...settings, excludedServants: [1]});
  assert.equal(excluded.lanternPlan.filled, 1);
  assert.equal(excluded.lanternPlan.complete, false);
  assert.deepEqual(excluded.lanternPlan.unmet, [{id: 1, gap: 50, catchUpLevel: 13, unavailable: true}]);
});

test('dreamfire count validates the deduplicated capacity and respects compulsory levels', () => {
  const data = catalog([person(1)]);
  const player = account([held(1, 1300, 13, 13)]);
  const slots = [{servant: 1, allowFixed15: true}];
  const settings = config({mode: 'lanterns', lanternTarget: 1, quest: {bond: 100, ap: 40},
    formations: [slots, slots], autoLanterns: 2, manualLanterns: [{id: 1, maxLevel: 15, mustFinish: true}]});
  assert.throws(() => plan(data, player, {...settings, lanternTarget: 3}), /最多可安排 2 个/);
  assert.throws(() => plan(data, player, {...settings, lanternTarget: 0}), /须为正整数/);
  const result = plan(data, player, settings);
  assert.equal(result.runs, 2);
  assert.equal(result.lanternPlan.filled, 2);
  assert.equal(result.lanternPlan.complete, true);
});

test('a filled dreamfire breaks an otherwise identical result segment', () => {
  const data = catalog([person(1, [901]), person(2)], [card(9000001, [effect(1000, 0, [901])])]);
  const player = account([held(1, 1000, 10, 10), held(2, 1000, 10, 10)], [9000001]);
  const result = plan(data, player, config({mode: 'lanterns', lanternTarget: 2, quest: {bond: 50, ap: 40},
    slots: [{servant: 1, ce: '9000001:1'}, {servant: 2}], autoLanterns: 2}));
  assert.deepEqual(result.feeds.map(({filledAfter}) => filledAfter), [1, 2]);
  assert.deepEqual(result.steps.map(({runs}) => runs), [1, 1]);
  assert.equal(result.switches, 0);
});

test('dreamfire planning replaces capped automatic fillers and keeps manually locked positions', () => {
  const data = catalog([person(1), person(2), person(3), person(4), person(5)]);
  const player = account([held(1, 1000, 10, 10), held(2, 190, 1), held(3, 190, 1),
    held(4, 1500, 15, 15), held(5, 200, 2)]);
  const result = plan(data, player, config({mode: 'lanterns', lanternTarget: 1, level: 2,
    slots: [{}, {}, {servant: 5}], manualLanterns: [{id: 1, maxLevel: 11}], switchExtraRuns: 3}));
  assert.equal(result.runs, 10);
  assert.equal(result.lanternPlan.filled, 1);
  assert.deepEqual(result.steps.map(({runs}) => runs), [1, 1, 8]);
  const fillers = result.steps.slice(0, 2).map(({members}) => members.find((id) => id === 2 || id === 3));
  assert.deepEqual(new Set(fillers), new Set([2, 3]));
  for (const step of result.steps) {
    assert.ok(step.members.includes(1));
    assert.equal(step.members[2], 5);
    assert.ok(!step.members.includes(4));
  }
  assert.deepEqual(result.steps.at(-1).members, [1, null, 5]);
  assert.equal(result.switchSearch.alternative, null);
});

test('an optional designated servant is rotated out at the common cap even with a higher unlocked level', () => {
  const data = catalog([person(1), person(2)]);
  const player = account([held(1, 1400, 14, 14), held(2, 990, 9, 12)]);
  const result = plan(data, player, config({mode: 'lanterns', lanternTarget: 1, level: 10,
    slots: [{}, {}], manualLanterns: [{id: 1, maxLevel: 15}, {id: 2, maxLevel: 13}]}));
  assert.equal(result.lanternPlan.filled, 1);
  assert.deepEqual(result.steps[0].gains, [[1, 10], [2, 10]]);
  assert.ok(result.steps.slice(1).every(({members}) => !members.includes(2)));
});

test('Chaldea Teatime uses +15% on a maxed borrowed copy and its actual lower bonuses in other variants', () => {
  require('../web/catalog.js');
  const teatime = globalThis.BOND_CATALOG.ces.find((ce) => ce.id === 9403520);
  const data = catalog([person(1)], [teatime]);
  const player = account([held(1)], [teatime.id]);
  const settings = {quest: {bond: 100, ap: 40}, runLimit: 1};
  for (const [slots, expected] of [
    [[{servant: 1}, {support: true, ce: '9403520:1'}], 120],
    [[{servant: 1}, {support: true, ce: '9403520:0'}], 108],
    [[{servant: 1, ce: '9403520:1'}], 105],
  ]) assert.equal(plan(data, player, config({...settings, slots})).total, expected);
  const borrowed = plan(data, account([held(1)]), config({...settings, slots: [{servant: 1}, {support: true}]}));
  assert.equal(borrowed.total, 115);
  assert.equal(borrowed.steps[0].cards[1][0].level, 1);
});

test('lantern exception changes the credited cap while capped servants can fill open slots', () => {
  const data = catalog([person(1), person(2)]);
  const user = account([held(1, 1095, 10, 11), held(2, 975, 9, 10)]);
  const on = plan(data, user, config());
  const off = plan(data, user, config({finishLanterns: false}));
  assert.equal(on.total, 25);
  assert.equal(off.total, 20);
  assert.equal(on.steps.flatMap((step) => step.gains).filter(([id]) => id === 1).reduce((n, [, gain]) => n + gain, 0), 5);
  assert.ok(off.steps.every((step) => step.members.includes(1) && !step.gains.some(([id]) => id === 1)));
  assert.equal(on.proven, true);
});

test('a pinned servant may exceed the chosen cap and switches on +25% the following run', () => {
  const data = catalog([person(1), person(2)]);
  const player = account([held(1, 1490, 14, 15), held(2)]);
  const settings = {level: 9, runLimit: 3, slots: [{servant: 1}, {}], finishLanterns: false};
  for (const exact of [false, true]) {
    const off = plan(data, player, config({...settings, exact}));
    assert.equal(off.total, 30);
    const on = plan(data, player, config({...settings, exact, slots: [{servant: 1, allowFixed15: true}, {}]}));
    assert.equal(on.total, 44);
    assert.equal(on.switches, 0);
    assert.deepEqual(on.steps.map((row) => ({runs: row.runs, bond15: row.bond15, reached15: row.reached15})), [
      {runs: 1, bond15: [], reached15: [1]}, {runs: 2, bond15: [1], reached15: []},
    ]);
  }
});

test('grouping repeated formations preserves each servant’s bond when order changes the Lv.15 bonus', () => {
  const points = [1458, 821, 958, 980, 866];
  const data = catalog(points.map((_, i) => person(i + 1)));
  const player = account(points.map((value, i) => i ? held(i + 1, value, 9) : held(1, value, 14, 15)));
  const result = plan(data, player, config({level: 15, quest: {bond: 12, ap: 40}, runLimit: 5,
    teaCount: 2, exact: false, slots: [{servant: 1}, {}, {}]}));
  assert.deepEqual([result.runs, result.ap, result.switches, result.total], [5, 200, 3, 228]);
  assert.deepEqual(result.steps.map(({members, tea, bond15}) => [members, tea, bond15]), [
    [[1, 2, 5], true, []], [[1, 2, 3], true, []], [[1, 2, 3], false, [1]],
    [[1, 2, 4], false, [1]], [[1, 2, 5], false, [1]],
  ]);
  const gains = result.steps.flatMap((row) => row.gains);
  assert.deepEqual(points.map((_, i) => gains.reduce((total, [id, n]) => total + (id === i + 1 ? n : 0), 0)),
    [42, 93, 39, 15, 39]);
  assert.deepEqual(result.steps[1].reached15, [1]);
  assert.deepEqual(result.shortfalls.map(({id, gap}) => [id, gap]), [[2, 586], [3, 503], [4, 505], [5, 595]]);
});

test('grouping repeated formations preserves dreamfire feeding and completion runs', () => {
  const points = [1387, 985, 931, 942, 937, 957];
  const data = catalog(points.map((_, i) => person(i + 1)));
  const player = account(points.map((value, i) => i ? held(i + 1, value, 9) : held(1, value, 13, 14)));
  const result = plan(data, player, config({mode: 'lanterns', lanternTarget: 1, runLimit: 4, teaCount: 1,
    quest: {bond: 36, ap: 40}, slots: [{servant: 1}, {}, {}], exact: false,
    manualLanterns: [{id: 1, maxLevel: 15, mustFinish: true}]}));
  assert.deepEqual([result.runs, result.switches], [3, 1]);
  assert.deepEqual(result.steps.map(({members, tea}) => [members, tea]), [
    [[1, 3, 4], false], [[1, 3, 4], false], [[1, 5, 6], true],
  ]);
  assert.deepEqual(result.feeds, [{afterRun: 1, filledAfter: 3, id: 1, level: 15, source: 'manual'}]);
  assert.deepEqual(result.remaining, [0, 15, 0, 0, 0, 0]);
  assert.equal(result.lanternPlan.complete, true);
});

test('forced grouping keeps quartz when the route with less bond loss would miss a reward', () => {
  const points = [1448, 757, 941, 950, 983, 832];
  const data = catalog(points.map((_, i) => ({...person(i + 1), rarity: 5})));
  const player = account(points.map((value, i) => held(i + 1, value, Math.floor(value / 100), i ? 10 : 15)));
  const settings = {level: 15, quest: {bond: 16, ap: 40}, runLimit: 4, teaCount: 3,
    exact: false, slots: [{servant: 1}, {}, {}]};
  const baseline = plan(data, player, config(settings));
  assert.equal(baseline.forceGrouping, undefined);
  assert.deepEqual([baseline.runs, baseline.switches, baseline.total, baseline.quartz], [4, 2, 300, 36]);
  const {status, grouped, losses} = plan(data, player, config({...settings, forceGrouping: true})).forceGrouping;
  assert.equal(status, 'grouped');
  assert.deepEqual([grouped.runs, grouped.ap, grouped.switches, grouped.total, grouped.quartz], [4, 160, 1, 292, 36]);
  assert.equal(grouped.steps.reduce((n, row) => n + (row.tea ? row.runs : 0), 0), 3);
  assert.deepEqual(losses, [{id: 2, lost: 4, levels: []}, {id: 3, lost: 4, levels: []}]);
  assert.equal(grouped.proven, false);
});

test('forced grouping replays a legal dreamfire unlock and counts the completed cap', () => {
  const points = [1388, 933, 839, 828, 942];
  const data = catalog(points.map((_, i) => ({...person(i + 1), rarity: 5})));
  const player = account(points.map((value, i) => held(i + 1, value, Math.floor(value / 100), i ? 10 : 14)));
  const result = plan(data, player, config({level: 15, quest: {bond: 26, ap: 40}, runLimit: 7, teaCount: 2,
    exact: false, forceGrouping: true, slots: [{servant: 1}, {}, {}],
    manualLanterns: [{id: 1, maxLevel: 15, mustFinish: true}]}));
  const {status, grouped} = result.forceGrouping;
  assert.equal(status, 'grouped');
  assert.deepEqual([result.switches, grouped.switches, grouped.runs], [3, 2, 7]);
  assert.deepEqual(grouped.feeds, [{afterRun: 1, id: 1, level: 15, source: 'manual'}]);
  assert.deepEqual(grouped.steps[0].gains.find(([id]) => id === 1), [1, 12]);
  assert.equal(grouped.lanternPlan.filled, 1);
  assert.equal(grouped.lanternPlan.complete, true);
});

test('absolute extra rounds enable fewer switches without reducing anyone’s credited bond', () => {
  const data = catalog([person(1, [901]), person(2, [902])], [
    card(11, [effect(1000, 0, [901])]), card(12, [effect(1000, 0, [902])]),
  ]);
  const player = account([held(1, 970, 9), held(2, 970, 9)], [11, 12]);
  const settings = {runLimit: 2, maxCost: 3, slots: [{servant: 1}, {servant: 2}]};
  const original = plan(data, player, config({...settings, switchExtraRuns: 0}));
  assert.equal(original.total, 60);
  assert.equal(original.switches, 1);
  assert.equal(original.switchSearch.ceiling, 2);
  assert.equal(original.switchSearch.alternative, null);
  const extended = plan(data, player, config({...settings, switchExtraRuns: 1}));
  const {alternative, ceiling, provenSwitches} = extended.switchSearch;
  assert.equal(ceiling, 3);
  assert.equal(alternative.switches, 0);
  assert.equal(alternative.runs, 3);
  assert.deepEqual(alternative.remaining, original.remaining);
  assert.deepEqual(alternative.shortfalls, []);
  assert.equal(provenSwitches, true);
  const apLimited = plan(data, player, config({...settings, switchExtraRuns: 1, apBudget: 80})).switchSearch;
  assert.equal(apLimited.ceiling, 2);
  assert.equal(apLimited.alternative, null);
});

test('fewer switches rejects the shorter plan that leaves a formerly completed servant behind', () => {
  const data = catalog([person(1), person(2), person(3)]);
  const player = account([held(1, 999, 9), held(2, 987, 9), held(3, 998, 9)]);
  const result = plan(data, player, config({runLimit: 2, switchExtraRuns: 0}));
  assert.equal(result.total, 16);
  assert.deepEqual(result.shortfalls, []);
  assert.equal(result.switches, 1);
  assert.equal(result.switchSearch.alternative, null);
});

test('fewer switches still requires every target in the all-servants mode', () => {
  const data = catalog([person(1), person(2), person(3)]);
  const player = account([held(1, 999, 9), held(2, 987, 9), held(3, 998, 9)]);
  const result = plan(data, player, config({mode: 'all', switchExtraRuns: 100, apBudget: 80}));
  assert.deepEqual(result.shortfalls, []);
  assert.equal(result.switchSearch.ceiling, 2);
  assert.equal(result.switchSearch.alternative, null);
});

test('long blocks use real extra rounds to cut many swaps while matching every servant’s bond', () => {
  const gaps = [518, 617, 96, 771, 254, 209, 260, 319, 206];
  const data = catalog(gaps.map((_, i) => person(i + 1)));
  const player = account(gaps.map((gap, i) => held(i + 1, 1000 - gap, 9)));
  const settings = {quest: {bond: 20, ap: 40}, slots: [{}, {}, {}], runLimit: 200, maxCost: 3, exact: false, switchExtraRuns: 25};
  const result = plan(data, player, config(settings));
  const {alternative} = result.switchSearch;
  assert.deepEqual([result.runs, result.switches], [56, 11]);
  assert.equal(result.switchSearch.baselineSwitches, result.switches);
  assert.deepEqual([alternative.runs, alternative.switches], [66, 2]);
  assert.ok(alternative.steps.every((step) => step.runs > 0 && step.gains.length > 0));
  assert.deepEqual(alternative.remaining, result.remaining);
  assert.deepEqual(alternative.shortfalls, []);
});

test('a tighter extra-round cap still produces a valid intermediate rotation', () => {
  const gaps = [518, 617, 96, 771, 254, 209, 260, 319, 206];
  const data = catalog(gaps.map((_, i) => person(i + 1)));
  const player = account(gaps.map((gap, i) => held(i + 1, 1000 - gap, 9)));
  const settings = {quest: {bond: 20, ap: 40}, slots: [{}, {}, {}], runLimit: 200, maxCost: 3, exact: false};
  const result = plan(data, player, config({...settings, switchExtraRuns: 3}));
  const {alternative, ceiling} = result.switchSearch;
  assert.equal(ceiling, 59);
  assert.ok(alternative.runs <= ceiling);
  assert.ok(alternative.switches <= 5);
  assert.deepEqual(alternative.remaining, result.remaining);
});

test('permission to pass the goal applies only to the individually enabled pinned servant', () => {
  const data = catalog([person(1), person(2)]);
  const player = account([held(1, 1490, 14, 15), held(2, 1491, 14, 15)]);
  const settings = {level: 9, runLimit: 100, slots: [{servant: 1, allowFixed15: true}, {servant: 2}], finishLanterns: true};
  const result = plan(data, player, config(settings));
  assert.equal(result.runs, 1);
  assert.equal(result.ap, 40);
  assert.deepEqual(result.steps[0].gains, [[1, 10]]);
  assert.deepEqual(result.steps.flatMap((row) => row.reached15), [1]);
  assert.equal(result.steps.length, 1);
});

test('a mandatory manual lantern is fed only after capping, and the next stage fills the new rank', () => {
  const data = catalog([person(1)]);
  const player = account([held(1, 990, 9, 10)]);
  const result = plan(data, player, config({mode: 'all', level: 9, slots: [{}],
    manualLanterns: [{id: 1, maxLevel: 11, mustFinish: true}]}));
  assert.equal(result.runs, 11);
  assert.equal(result.total, 110);
  assert.deepEqual(result.feeds, [{afterRun: 1, id: 1, level: 11, source: 'manual'}]);
  assert.deepEqual(result.steps.map(({runs}) => runs), [1, 10]);
  assert.deepEqual(result.steps.map(({milestones}) => milestones), [[{id: 1, levels: [10]}], [{id: 1, levels: [11]}]]);
  assert.equal(result.lanternPlan.complete, true);
});

test('milestones include the scoring goal and every newly reached level 10 to 15 without feeding', () => {
  const data = catalog([person(1), person(2), person(3)]);
  const player = account([held(1, 899, 8), held(2, 1000, 10, 15), held(3, 1500, 15, 15)]);
  const result = plan(data, player, config({level: 9, quest: {bond: 600, ap: 40},
    slots: [{servant: 1}, {servant: 2, allowFixed15: true}, {servant: 3}]}));
  assert.deepEqual(result.feeds ?? [], []);
  assert.deepEqual(result.steps.flatMap(({milestones}) => milestones), [
    {id: 1, levels: [9]}, {id: 2, levels: [11, 12, 13, 14, 15]},
  ]);
  const atTen = plan(catalog([person(1)]), account([held(1, 999, 9)]), config({slots: [{}]}));
  assert.deepEqual(atTen.steps[0].milestones, [{id: 1, levels: [10]}]);
});

test('optional manual lanterns need not be fed in all-target mode after the original goal is met', () => {
  const data = catalog([person(1)]);
  const result = plan(data, account([held(1, 1000, 10, 10)]), config({mode: 'all', level: 9,
    manualLanterns: [{id: 1, maxLevel: 11, mustFinish: false}]}));
  assert.equal(result.runs, 0);
  assert.deepEqual(result.feeds, []);
});

test('auto allocation chooses a servant and keeps the compulsory target separate from the configured level', () => {
  const data = catalog([person(1), person(2)]);
  const result = plan(data, account([held(1, 1000, 10, 10), held(2, 970, 9, 10)]), config({mode: 'all',
    level: 9, autoLanterns: 1, mustFinishAuto: true}));
  assert.equal(result.runs, 10);
  assert.equal(result.lanternPlan.autoSpent, 1);
  assert.equal(result.lanternPlan.complete, true);
  assert.deepEqual(result.feeds, [{afterRun: 0, id: 1, level: 11, source: 'auto'}]);
});

test('Bond 15 allocation prioritizes the current rank and works down as higher ranks reach capacity', () => {
  const data = catalog([person(1), person(2), person(3), person(4)]);
  const player = account([held(1, 1250, 12, 14), held(2, 1300, 13, 13), held(3, 1400, 14, 14), held(4, 1000, 10, 10)]);
  const result = plan(data, player, config({mode: 'all', level: 10, autoLanterns: 3, mustFinishAuto: true,
    autoLanternStrategy: 'bond15'}));
  assert.equal(result.lanternPlan.complete, true);
  assert.deepEqual(result.feeds.filter(({id}) => id === 3).map(({level}) => level), [15]);
  assert.deepEqual(result.feeds.filter(({id}) => id === 2).map(({level}) => level), [14, 15]);
  assert.ok(result.feeds.every(({id}) => id === 2 || id === 3));
});

test('Bond 15 allocation favors the faster next rank when all candidates are at Bond 10', () => {
  const farther = {...person(1), growth: growth.map((points, i) => i >= 10 ? points + 50 : points)};
  const data = catalog([farther, person(2)]);
  const player = account([held(1, 1000, 10), held(2, 1000, 10)]);
  const settings = config({mode: 'all', level: 10, autoLanterns: 1, mustFinishAuto: true, autoLanternStrategy: 'bond15'});
  const result = plan(data, player, settings);
  assert.deepEqual(result.feeds.map(({id, level}) => [id, level]), [[2, 11]]);
  assert.equal(result.runs, 10);
  const quest = {...settings.quest, eventEffects: {1: [{...effect(1000), team: false}]}};
  const boosted = plan(data, player, {...settings, quest});
  assert.deepEqual(boosted.feeds.map(({id, level}) => [id, level]), [[1, 11]]);
  assert.equal(boosted.runs, 8);
});

test('the dreamfire count goal also uses higher ranked auto recipients first when requested', () => {
  const higher = {...person(1), growth: growth.map((points, i) => i >= 14 ? points + 400 : points)};
  const data = catalog([higher, person(2)]);
  const player = account([held(1, 1400, 14, 14), held(2, 1000, 10, 10)]);
  const settings = config({mode: 'lanterns', lanternTarget: 1, autoLanterns: 2, quest: {bond: 100, ap: 40}, slots: [{}]});
  const optimal = plan(data, player, settings);
  assert.deepEqual(optimal.feeds.map(({id, level}) => [id, level]), [[2, 11]]);
  const bond15 = plan(data, player, {...settings, autoLanternStrategy: 'bond15'});
  assert.deepEqual(bond15.feeds.map(({id, level}) => [id, level]), [[1, 15]]);
  assert.equal(bond15.lanternPlan.complete, true);
});

test('a second lantern waits for the first unlocked cap and reports the unmet quota within a short budget', () => {
  const data = catalog([person(1)]);
  const result = plan(data, account([held(1, 1000, 10, 10)]), config({level: 9, runLimit: 12, slots: [{}],
    manualLanterns: [{id: 1, maxLevel: 12, mustFinish: true}]}));
  assert.deepEqual(result.feeds, [{afterRun: 0, id: 1, level: 11, source: 'manual'}, {afterRun: 10, id: 1, level: 12, source: 'manual'}]);
  assert.equal(result.lanternPlan.complete, false);
  assert.deepEqual(result.lanternPlan.unmet, [{id: 1, gap: 80}]);
  assert.equal(result.total, 120);
});

test('dream lanterns cannot unlock level 16 or bypass the current level-10 requirement', () => {
  const data = catalog([person(1), person(2)]);
  const player = account([held(1, 1400, 14, 14), held(2, 500, 5, 5)]);
  const auto = plan(data, player, config({runLimit: 20, autoLanterns: 2, mustFinishAuto: true}));
  assert.equal(auto.lanternPlan.complete, false);
  assert.equal(auto.lanternPlan.autoSpent, 1);
  assert.deepEqual(auto.feeds, [{afterRun: 0, id: 1, level: 15, source: 'auto'}]);
  assert.throws(() => plan(data, player, config({manualLanterns: [{id: 1, maxLevel: 16}]})), /Lv\.11–15/);
  assert.throws(() => plan(data, player, config({manualLanterns: [{id: 2, maxLevel: 11}]})), /无法按指定羁绊上限规划/);
});

test('a checked pinned servant automatically gets permission to unlock up to level 15 without using the auto pool', () => {
  const data = catalog([person(1)]);
  const player = account([held(1, 1300, 13, 13)]);
  const result = plan(data, player, config({level: 9, runLimit: 30, slots: [{servant: 1, allowFixed15: true}]}));
  assert.deepEqual(result.feeds, [{afterRun: 0, id: 1, level: 14, source: 'manual'}, {afterRun: 10, id: 1, level: 15, source: 'manual'}]);
  assert.equal(result.total, 200);
  assert.equal(result.lanternPlan.autoSpent, 0);
  assert.equal(result.lanternPlan.manualBudget, 2);
});

test('a personal maximum uses the captured cap and cannot be raised by the automatic pool', () => {
  const data = catalog([person(1), person(2)]);
  const player = account([held(1, 1200, 12, 12), held(2, 1000, 10, 10)]);
  const result = plan(data, player, config({level: 9, runLimit: 40, manualLanterns: [{id: 1, maxLevel: 13, mustFinish: true}],
    autoLanterns: 2, mustFinishAuto: true}));
  assert.deepEqual(result.feeds.filter(({id}) => id === 1), [{afterRun: 0, id: 1, level: 13, source: 'manual'}]);
  assert.deepEqual(result.feeds.filter(({id}) => id === 2).map(({level}) => level), [11, 12]);
  assert.equal(result.lanternPlan.manualBudget, 1);
  assert.equal(result.lanternPlan.complete, true);
  const alreadyUnlocked = plan(data, account([held(1, 1150, 11, 13)]), config({level: 9, runLimit: 40,
    manualLanterns: [{id: 1, maxLevel: 12, mustFinish: true}]}));
  assert.deepEqual(alreadyUnlocked.feeds, []);
  assert.equal(alreadyUnlocked.total, 50);
  assert.equal(alreadyUnlocked.lanternPlan.complete, true);
});

test('existing Bond 15 sources stack, including a capped auto-selected helper', () => {
  const data = catalog([person(1), person(2), person(3)]);
  const player = account([held(1, 1500, 15, 15), held(2, 1500, 15, 15), held(3)]);
  const result = plan(data, player, config({quest: {bond: 100, ap: 40}, runLimit: 1,
    slots: [{servant: 1}, {}, {}, {support: true}]}));
  assert.equal(result.total, 150);
  assert.deepEqual([...result.steps[0].bond15].sort(), [1, 2]);
});

test('after everyone caps, the recommendation maximizes raw bond and ignores legacy non-bond fillers', () => {
  const data = {...catalog([person(1), person(2)], [card(11, [effect(50)])]), fillerCEs: [{id: 12, cost: 1, name: '补位礼装'}]};
  const player = {...account([held(1, 1000, 10), held(2, 1000, 10)], [11]), fillerInventory: [{id: 12, levels: [0]}]};
  const settings = {runLimit: 3, maxCost: 4, teaCount: 2, quest: {bond: 100, ap: 40}};
  const runs = plan(data, player, config(settings));
  assert.equal(runs.runs, 0);
  assert.equal(runs.limit, 3);
  assert.equal(runs.total, 0);
  assert.deepEqual([...runs.steps[0].members].sort(), [1, 2]);
  assert.deepEqual(runs.steps[0].cards.flat().filter(Boolean).map((item) => item.id), [11]);
  assert.equal(runs.steps[0].rawBond, 210);
  assert.equal(runs.steps[0].tea, false);
  const all = plan(data, player, config({...settings, mode: 'all'}));
  assert.equal(all.runs, 0);
  assert.equal(all.steps[0].runs, 0);
  assert.equal(all.steps[0].fillOnly, true);
  assert.deepEqual(all.steps[0].reached, []);
});

test('automatic CEs are omitted if no recipient matches or the remaining gear already hits the rate cap', () => {
  const party = [person(1), person(2)];
  const cards = [card(11, [effect(50)]), card(12, [effect(150)]), card(13, [effect(900, 0, [2780])])];
  const data = {...catalog(party, cards), rateCap: 100};
  const player = account([held(1), held(2)], [11, 12, 13]);
  for (const exact of [true, false]) {
    const result = plan(data, player, config({exact, runLimit: 1, quest: {bond: 100, ap: 40}}));
    assert.equal(result.total, 220);
    assert.deepEqual(result.steps[0].cards.flat().filter(Boolean).map((item) => item.id), [12]);
    assert.equal(result.steps[0].cost, 3);
  }
  const manual = plan(data, player, config({runLimit: 1, quest: {bond: 100, ap: 40}, slots: [{servant: 1, ce: '13:1'}, {}]}));
  assert.equal(manual.steps[0].cards[0][0].id, 13);
});

test('the CN costume release flag governs the outfit trait even with a matching quest trait addition', () => {
  const released = {...person(1, [2780]), cnCostumeTrait: true};
  const unreleased = {...person(2, [2780]), cnCostumeTrait: false,
    eventTraits: [{event: 7, limit: -1, traits: [2780]}]};
  const data = catalog([released, unreleased], [card(11, [effect(500, 0, [2780])])]);
  const player = account([held(1), held(2)], [11]);
  const settings = config({runLimit: 1, quest: {bond: 100, ap: 40, event: 7}, slots: [{servant: 1}, {servant: 2}]});
  const result = plan(data, player, settings);
  assert.deepEqual(result.steps[0].gains, [[1, 150], [2, 100]]);
  const noRecipient = plan(data, player, {...settings, slots: [{servant: 2}]});
  assert.deepEqual(noRecipient.steps[0].cards, [[null, null]]);
});

test('both searches can use an unlocked ascension and costume for From NFF with Love', () => {
  require('../web/catalog.js');
  const game = globalThis.BOND_CATALOG;
  const [scathach, kijo] = [301300, 703700].map((id) => game.servants.find((p) => p.id === id));
  const ce = game.ces.find((c) => c.id === 9407480);
  const data = catalog([scathach, kijo], [ce]);
  const capture = (costumeIds, kijoLimit = 4) => ({
    userSvtCollection: [scathach, kijo].map((p) => ({svtId: p.id, status: 2, maxLimitCount: 4,
      friendship: 0, friendshipRank: 0, friendshipExceedCount: 0, costumeIds: p === scathach ? costumeIds : []})),
    userSvt: [{svtId: scathach.id, dispLimitCount: 3}, {svtId: kijo.id, limitCount: kijoLimit, dispLimitCount: kijoLimit ? 3 : 1},
      {svtId: ce.id, limitCount: 4}],
  });
  const settings = config({runLimit: 1, quest: {ap: 40, bond: 1000}, maxCost: 50,
    slots: [{servant: scathach.id}, {servant: kijo.id}], switchExtraRuns: 0});
  for (const exact of [false, true]) {
    const result = plan(data, readCapture(capture([11]), data), {...settings, exact});
    assert.deepEqual(result.steps[0].forms, [301330, 0]);
    assert.deepEqual(result.steps[0].formLabels, ['穿刺兔女郎', '第 1 形象']);
    assert.deepEqual(result.steps[0].gains, [[scathach.id, 1200], [kijo.id, 1200]]);
  }
  const unavailable = plan(data, readCapture(capture([], 0), data), settings);
  assert.deepEqual(unavailable.steps[0].gains, [[scathach.id, 1000], [kijo.id, 1200]]);
  assert.equal(unavailable.steps[0].formLabels[1], '第 1 形象');
  assert.deepEqual(unavailable.steps[0].formCoverage.map((entries) => entries.flatMap(({forms}) => forms)),
    [[{form: 301330, name: '穿刺兔女郎', unlocked: false}], [{form: 0, name: '第 1 形象', unlocked: true}]]);
  assert.deepEqual(readCapture(capture('[11]'), data).servants[0].availableForms, [0, 2, 4, 301330]);

  const atalante = game.servants.find((p) => p.id === 200500);
  const covered = plan(catalog([atalante], [ce]), account([held(atalante.id)], [ce.id]), {
    ...settings, slots: [{servant: atalante.id}],
  }).steps[0];
  assert.deepEqual(covered.gains, [[atalante.id, 1200]]);
  assert.deepEqual(covered.formLabels, ['']);
  assert.deepEqual(covered.formCoverage, [[]]);
});

test('CE coverage shows unlocked forms when possible and red candidates when none are unlocked', () => {
  require('../web/catalog.js');
  const game = globalThis.BOND_CATALOG;
  const shiki = game.servants.find((p) => p.id === 102800);
  const ce = game.ces.find((c) => c.id === 9407480);
  const data = catalog([shiki, person(1, [2821])], [ce]);
  const settings = config({runLimit: 1, quest: {ap: 40, bond: 1000}, maxCost: 50,
    slots: [{servant: shiki.id}, {servant: 1}]});
  const coverage = (outfits) => plan(data, account([
    {...held(shiki.id), availableForms: [0, 2, 4, ...outfits]}, held(1),
  ], [ce.id]), settings).steps[0].formCoverage[0][0].forms.map(({form, unlocked}) => [form, unlocked]);

  assert.deepEqual(coverage([102850]), [[102850, true]]);
  assert.deepEqual(coverage([102840, 102850]), [[102840, true], [102850, true]]);
  assert.deepEqual(coverage([]), [[102830, false], [102840, false], [102850, false]]);
});

test('a manually selected form is kept in either search even when another form earns more bond', () => {
  const servant = {...person(1), variants: {0: {cost: 1, traits: []}, 2: {cost: 1, traits: []}, 4: {cost: 1, traits: [99]}}};
  const ce = card(11, [effect(200, 0, [99])]);
  const data = catalog([servant], [ce]);
  const player = account([held(1)], [ce.id]);
  const quest = {ap: 40, bond: 100};
  assert.deepEqual(manualFormChoices(quest, servant, held(1), ceEffectsForQuest(ce, 1, quest)).map(({form}) => form), [0, 2, 4]);
  assert.deepEqual(manualFormChoices(quest, servant, held(1), []), []);
  for (const exact of [false, true]) {
    const settings = config({quest, exact, runLimit: 1, switchExtraRuns: 0, slots: [{servant: 1, form: 0}]});
    const pinned = plan(data, player, settings).steps[0];
    assert.deepEqual(pinned.forms, [0]);
    assert.deepEqual(pinned.formLabels, ['第 1 形象']);
    assert.deepEqual(pinned.gains, [[1, 100]]);
    const automatic = plan(data, player, {...settings, slots: [{servant: 1}]}).steps[0];
    assert.deepEqual(automatic.gains, [[1, 120]]);
  }
  const lockedForm = account([{...held(1), ascension: 0, availableForms: [0]}], [ce.id]);
  assert.throws(() => plan(data, lockedForm, config({slots: [{servant: 1, form: 4}]})), /战斗形象不可用/);
});

test('the 48 Fantasy Tree recollections fix Mash to Paladin and apply her team bond passive once', () => {
  require('../web/catalog.js');
  const game = globalThis.BOND_CATALOG;
  const mash = game.servants.find((p) => p.id === 800100);
  const data = catalog([mash, person(1)]);
  const player = account([held(mash.id), held(1)]);
  const stages = game.quests.filter((q) => q.mashPaladin);
  assert.deepEqual(stages.map((q) => q.id).sort((a, b) => a - b), Array.from({length: 48}, (_, i) => 4000801 + i));
  assert.ok(stages.every((q) => q.grand && q.grandMax === 5 && q.grandPositions.length === 6));
  const quest = {...stages.find((q) => q.id === 4000806), bond: 100};
  const settings = config({runLimit: 1, maxCost: 17, quest, slots: [{servant: mash.id}, {servant: 1}]});
  const step = plan(data, player, settings).steps[0];
  assert.equal(step.cost, 17);
  assert.deepEqual(step.formLabels, ['圣骑士', '']);
  assert.deepEqual(step.servantCosts, [16, 1]);
  assert.deepEqual(step.gains, [[mash.id, 120], [1, 120]]);
  assert.equal(step.mashStargazing, true);
  assert.deepEqual(plan(data, player, {...settings, eventBonus: false}).steps[0].gains, [[mash.id, 100], [1, 100]]);
  assert.equal(plan(data, player, {...settings, quest: {...quest, field: []}}).steps[0].mashStargazing, false);
  const normalMash = plan(data, player, {...settings, quest: {...quest, mashPaladin: false},
    slots: [{servant: 1}, {}, {}, {servant: mash.id}]}).steps[0];
  assert.deepEqual(normalMash.gains, [[1, 120], [mash.id, 120]]);
  assert.equal(normalMash.cost, 1);
  const borrowed = plan(data, player, {...settings, slots: [{servant: 1}, {support: true, servant: mash.id}]}).steps[0];
  assert.deepEqual(borrowed.gains, [[1, 100]]);
  assert.throws(() => plan(data, player, {...settings, maxCost: 16}), /COST/);
  assert.equal(plan(data, player, {...settings, quest: {bond: 100, ap: 40}}).steps[0].cost, 1);
  const ordinary = {bond: 100, ap: 40};
  assert.deepEqual(manualFormChoices(ordinary, mash, held(mash.id), []).map(({cost}) => cost), [0, 16]);
  assert.deepEqual(manualFormChoices(quest, mash, held(mash.id), []).map(({cost}) => cost), [16]);
  for (const exact of [false, true]) {
    const forms = [{servant: mash.id, form: 800190}, {}];
    const paladin = plan(data, player, {...settings, quest: ordinary, exact, slots: forms}).steps[0];
    assert.deepEqual(paladin.servantCosts, [16, 1]);
    assert.equal(paladin.cost, 17);
    assert.throws(() => plan(data, player, {...settings, quest: ordinary, exact, maxCost: 15, slots: forms}), /COST/);
    const normal = plan(data, player, {...settings, quest: ordinary, exact, slots: [{servant: mash.id, form: 0}]}).steps[0];
    assert.deepEqual(normal.servantCosts, [0]);
    const forced = plan(data, player, {...settings, exact, slots: [{servant: mash.id, form: 0}]}).steps[0];
    assert.deepEqual(forced.servantCosts, [16]);
  }
  const paladinOnly = {...settings, quest: {bond: 100, ap: 40, restrictions: [{type: 'individuality', range: 'equal', values: [2849]}]},
    slots: [{servant: mash.id}]};
  assert.equal(plan(data, account([{...held(mash.id), availableForms: [0, 2, 4, 800190]}]), paladinOnly).steps[0].cost, 16);
});

test('CN costumes enter planning at their release time and JP-only costumes stay hidden', (t) => {
  const base = person(1);
  const costumeId = 100130;
  const jpOnlyId = 100140;
  const openedAt = 1800000000;
  const withCostumes = {...base, variants: {...base.variants,
    [costumeId]: {cost: 1, traits: [99], name: '国服灵衣', costumeId: 11, cnOpensAt: openedAt},
    [jpOnlyId]: {cost: 1, traits: [99], name: '日服灵衣', costumeId: 12, cnOpensAt: null},
  }};
  const ce = card(11, [effect(200, 0, [99])]);
  const player = account([{...held(1), availableForms: [4, jpOnlyId]}, held(2)], [11]);
  const data = catalog([withCostumes, person(2, [99])], [ce]);
  const settings = config({runLimit: 1, quest: {ap: 40, bond: 100}, slots: [{servant: 1}, {servant: 2}]});
  t.mock.timers.enable({apis: ['Date'], now: openedAt * 1000 - 1});
  const before = plan(data, player, settings).steps[0];
  assert.deepEqual(before.formCoverage, [[], []]);
  assert.deepEqual(before.gains, [[1, 100], [2, 120]]);
  t.mock.timers.setTime(openedAt * 1000);
  const after = plan(data, player, settings).steps[0];
  assert.deepEqual(after.formCoverage[0][0].forms, [{form: costumeId, name: '国服灵衣', unlocked: false}]);
  assert.deepEqual(after.gains, before.gains);
  player.servants[0].availableForms.push(costumeId);
  assert.deepEqual(plan(data, player, settings).steps[0].gains, [[1, 120], [2, 120]]);
});

test('a recollection uses five owned Grand positions by default, excluding support', () => {
  require('../web/catalog.js');
  const stages = globalThis.BOND_CATALOG.quests;
  const quest = stages.find((q) => q.id === 4000806);
  const ids = [1, 2, 3, 4, 5];
  const data = catalog(ids.map((id) => person(id)));
  const player = account(ids.map((id) => ({...held(id), grand: true})));
  const settings = config({quest, grandMax: undefined, runLimit: 1, exact: false,
    slots: [{}, {}, {support: true, grand: true}, {}, {}, {}]});
  const defaults = plan(data, player, settings).steps[0];
  assert.deepEqual(defaults.grand, [0, 1, 2, 3, 4, 5]);
  const customized = plan(data, player, {...settings, grandMax: 2}).steps[0];
  assert.equal(customized.grand.filter((i) => i !== 2).length, 2);
});

test('a merged segment reports everyone who reached the planned goal in its rounds', () => {
  const data = catalog([person(1), person(2)]);
  const player = account([held(1, 885, 8, 10), held(2, 875, 8, 10)]);
  const result = plan(data, player, config({level: 9, mode: 'all', slots: [{servant: 1}, {servant: 2}]}));
  assert.equal(result.runs, 3);
  assert.equal(result.steps.length, 1);
  assert.deepEqual(result.steps[0].reached.sort(), [1, 2]);
});

test('equivalent CE classes retain distinct concrete owned IDs when rendered', () => {
  const cards = [card(11, [effect(50)]), card(12, [effect(50)]), card(14, [effect(0, 50)]), card(15, [effect(0, 50)])];
  const items = cards.map((ce) => ({...ce, level: 1, effects: ce.variants[1].own}));
  assert.equal(groupCEs(items, false).length, 2);
  const data = catalog([person(1), person(2), person(3)], cards);
  const result = plan(data, account([held(1), held(2), held(3)], [11, 12]), config({
    slots: [{}, {}, {}], runLimit: 1, quest: {bond: 250, ap: 40},
  }));
  const displayed = result.steps[0].cards.flat().filter(Boolean).map((ce) => ce.id).sort();
  assert.deepEqual(displayed, [11, 12]);
  assert.equal(result.total, 825);
  assert.equal(result.proven, true);
});

test('CE priority applies to equivalent owned and supplemented cards in both search modes', () => {
  const data = catalog([person(1)], [card(11, [effect(50)]), card(12, [effect(50)])]);
  const player = account([held(1)], [11]);
  const settings = config({quest: {bond: 100, ap: 40}, slots: [{servant: 1}, {support: true}], runLimit: 1,
    supplementedCEs: ['12:1']});
  for (const exact of [false, true]) {
    const baseline = plan(data, player, {...settings, exact});
    const ranked = plan(data, player, {...settings, exact, cePriorityKeys: ['12:1', '11:1']});
    assert.deepEqual(baseline.steps[0].cards.map((position) => position[0].id), [11, 11]);
    assert.deepEqual(ranked.steps[0].cards.map((position) => position[0].id), [12, 11]);
    assert.equal(ranked.total, baseline.total);
  }
  const locked = plan(data, player, {...settings, slots: [{servant: 1, ce: '11:1'}], cePriorityKeys: ['12:1']});
  assert.equal(locked.steps[0].cards[0][0].id, 11);
});

test('CE priority leaves stronger gear available to the optimizer', () => {
  const data = catalog([person(1)], [card(11, [effect(50)]), card(12, [effect(50)]), card(13, [effect(150)])]);
  const result = plan(data, account([held(1)], [11, 12, 13]), config({quest: {bond: 100, ap: 40},
    slots: [{servant: 1}], runLimit: 1, cePriorityKeys: ['12:1', '11:1']}));
  assert.equal(result.steps[0].cards[0][0].id, 13);
});

test('a supplemented CE is eligible alongside owned CEs, and a slot can still be pinned', () => {
  const data = catalog([person(1, [900]), person(2)], [card(11, [effect(500, 0, [900])]), card(12, [effect(50)])]);
  const user = account([held(1), held(2)], [12]);
  const input = {quest: {bond: 100, ap: 40}, runLimit: 1, slots: [{servant: 1}]};
  assert.equal(plan(data, user, config(input)).total, 105);
  const supplied = plan(data, user, config({...input, supplementedCEs: ['11:1']}));
  assert.equal(supplied.total, 150);
  assert.equal(supplied.steps[0].cards[0][0].id, 11);
  assert.equal(plan(data, user, config({...input, supplementedCEs: ['11:1'], slots: [{servant: 1, ce: '12:1'}]})).total, 105);
});

test('a previously cached hidden CE is excluded from both sides of the formation', () => {
  const hidden = 9408810;
  const data = catalog([person(1)], [card(hidden, [effect(500)]), card(12, [effect(50)])]);
  const settings = {quest: {bond: 100, ap: 40}, runLimit: 1, slots: [{servant: 1}, {support: true}]};
  const result = plan(data, account([held(1)], [hidden, 12]), config({...settings, supplementedCEs: [`${hidden}:1`]}));
  assert.equal(result.total, 110);
  assert.throws(() => plan(data, account([held(1)], [hidden]), config({...settings, declaredCEs: [`${hidden}:1`],
    slots: [{servant: 1, ce: `${hidden}:1`}, {support: true}],
  })), /礼装不可用/);
});

test('the two event-only CEs in the picker are available only in their event', () => {
  require('../web/catalog');
  const cards = globalThis.BOND_CATALOG.ces.filter((ce) => [9408820, 9408830].includes(ce.id));
  assert.equal(cards.length, 2);
  for (const card of cards) {
    assert.deepEqual(ceEffectsForQuest(card, 1, {event: 0}), []);
    assert.deepEqual(ceEffectsForQuest(card, 1, {event: 80560}, true), []);
    assert.deepEqual(ceEffectsForQuest(card, 1, {event: 80559, noBattle: true}, true), []);
    assert.equal(ceEffectsForQuest(card, 1, {event: 80559, summaryOnly: true}).length, 1);
    assert.equal(ceEffectsForQuest(card, 1, {event: 80559, summaryOnly: true}, true).length, 1);
  }
});

test('event and field filters are both required; mixed CEs keep only the active effect', () => {
  const regular = effect(50);
  const conditional = {...effect(200), event: 80559, field: [123]};
  const ce = card(11, [regular, conditional]);
  assert.deepEqual(ceEffectsForQuest(ce, 1, {event: 0, field: [123]}), [regular]);
  assert.deepEqual(ceEffectsForQuest(ce, 1, {event: 80559, summaryOnly: true}), [regular]);
  assert.deepEqual(ceEffectsForQuest(ce, 1, {event: 80559, field: [123]}), [regular, conditional]);
});

test('rarity placeholders occupy the requested slots and charge only standard owned-slot COST', () => {
  const data = catalog([person(1), person(2)]);
  const player = account([held(1), held(2)]);
  const settings = {maxCost: 26, runLimit: 1, quest: {bond: 100, ap: 40, grand: true}, grandMax: 1,
    slots: [{servant: 1, ce: '-5:0', grand: true, rewardCe: '-4:0'}, {servant: 2, ce: '-5:0'}, {support: true, ce: '-3:0'}]};
  const result = plan(data, player, config(settings));
  assert.equal(result.steps[0].cost, 26);
  assert.equal(result.total, 200);
  assert.deepEqual(result.steps[0].cards.flat().filter(Boolean).map((ce) => ce.name), ['其它五星', '其它四星', '其它五星', '其它三星']);
  assert.throws(() => plan(data, player, config({...settings, maxCost: 25})), /超过上限/);
});

test('Caster-only target counts and rotates only Casters, including the outstanding list', () => {
  const data = catalog([{...person(1), classId: 5}, {...person(2), classId: 5}, {...person(3), classId: 1}]);
  const user = account([held(1, 890, 8), held(2, 850, 8), held(3, 0)]);
  const settings = {mode: 'all', level: 9, quest: {bond: 10, ap: 40, allowedClassIds: [5], classLabel: 'Caster'}};
  const short = plan(data, user, config({...settings, apBudget: 40}));
  assert.equal(short.eligible, 2);
  assert.deepEqual(short.shortfalls.map(({id}) => id), [2]);
  assert.deepEqual(new Set(short.steps[0].members), new Set([1, 2]));
  const done = plan(data, user, config(settings));
  assert.equal(done.runs, 5);
  assert.deepEqual(done.shortfalls, []);
  assert.throws(() => plan(data, user, config({...settings, slots: [{servant: 3}, {}]})), /限 Caster/);
});

test('AP-only budget takes account of remaining tea and can prove the optimum', () => {
  const data = catalog([person(1)]);
  const result = plan(data, account([held(1)]), config({runLimit: null, apBudget: 100, teaCount: 1, slots: [{}]}));
  assert.equal(result.runs, 2);
  assert.equal(result.ap, 80);
  assert.equal(result.total, 30);
  assert.equal(result.steps.filter((step) => step.tea).reduce((n, step) => n + step.runs, 0), 1);
  assert.equal(result.proven, true);
});

test('all-target mode stops at the target while a higher cap remains open', () => {
  const result = plan(catalog([person(1)]), account([held(1, 995, 9, 11)]), config({mode: 'all'}));
  assert.equal(result.runs, 1);
  assert.equal(result.shortfalls.length, 0);
  assert.equal(result.proven, true);
});

test('a budget can be proven insufficient for the requested all-target plan', () => {
  const result = plan(catalog([person(1)]), account([held(1, 950, 9)]), config({mode: 'all', apBudget: 80}));
  assert.equal(result.shortfalls[0].gap, 30);
  assert.equal(result.noGoalWithinBudget, true);
});

test('all-target mode swaps a capped helper for an earning servant when the goal takes the same time', () => {
  const data = catalog([person(1), person(2), person(3)]);
  const player = account([held(1, 890, 8), held(2, 1500, 15, 15), held(3, 900, 9, 11)]);
  for (const exact of [false, true]) {
    const result = plan(data, player, config({mode: 'all', level: 9, slots: [{servant: 1}, {}], exact}));
    assert.equal(result.runs, 1);
    assert.deepEqual(result.steps[0].members, [1, 3]);
    assert.deepEqual(result.steps[0].gains, [[1, 10], [3, 10]]);
  }
  const faster = plan(data, account([held(1, 888, 8), ...player.servants.slice(1)]),
    config({mode: 'all', level: 9, slots: [{servant: 1}, {}]}));
  assert.equal(faster.runs, 1);
  assert.deepEqual(faster.steps[0].members, [1, 2]);
  const tied = plan(data, account([held(1, 881, 8), ...player.servants.slice(1)]),
    config({mode: 'all', level: 9, slots: [{servant: 1}, {}], exact: false}));
  assert.equal(tied.runs, 2);
  assert.ok(tied.steps.every(({members}) => members.includes(3)));
});

test('alternate starting lineups can match the exact plan without requesting a proof', () => {
  const targeted = {...card(11, [effect(1000, 0, [900])]), cost: 2};
  const data = catalog([person(1, [900]), person(2)], [targeted]);
  const user = account([held(1, 900, 9), held(2, 920, 9)], [11]);
  const settings = config({mode: 'all', maxCost: 3,
    quest: {ap: 40, bond: 50, eventEffects: {2: [{...effect(-200), team: false}]}}});
  const progress = [];
  const heuristic = plan(data, user, {...settings, exact: false}, (update) => progress.push(update));
  const optimum = plan(data, user, settings);
  assert.equal(heuristic.runs, 2);
  assert.equal(heuristic.shortfalls.length, 0);
  assert.ok(progress.some(({rotationSearch}) => rotationSearch === 'seeds'));
  const fractions = progress.flatMap(({searchProgress}) => searchProgress === undefined ? [] : [searchProgress]);
  assert.ok(fractions.every((value, i) => value >= (fractions[i - 1] ?? 0) && value <= 1));
  assert.equal(optimum.runs, 2);
  assert.equal(optimum.proven, true);
});

test('long rotations swap cheap and expensive servants so both teams can afford a bond CE', () => {
  const servants = [3, 3, 16, 16, 16, 16, 16].map((cost, i) => ({
    ...person(i + 1, i < 4 ? [900] : []), variants: {4: {cost, traits: i < 4 ? [900] : []}},
    growth: Array.from({length: 16}, (_, rank) => 5500 * (rank + 1)),
  }));
  const data = catalog(servants, [{...card(11, [effect(100, 0, [900])]), cost: 12}]);
  const player = account(servants.map(({id}) => id <= 4 ? held(id) : held(id, 5500, 1)), [11]);
  const settings = config({level: 1, maxCost: 83, quest: {bond: 100, ap: 40},
    slots: [{servant: 5}, {servant: 6}, {servant: 7}, {}, {}]});
  for (const overrides of [{mode: 'all'}, {mode: 'all', apBudget: 4000}, {mode: 'runs', runLimit: 100}]) {
    const result = plan(data, player, {...settings, ...overrides});
    assert.equal(result.runs, 100);
    assert.equal(result.total, 22000);
    assert.deepEqual(result.shortfalls, []);
    assert.equal(result.steps.length, 2);
    for (const step of result.steps) {
      assert.equal(step.runs, 50);
      assert.equal(step.cost, 79);
      assert.deepEqual(step.members.slice(0, 3), [5, 6, 7]);
      assert.equal(step.members.slice(3).filter((id) => id <= 2).length, 1);
      assert.deepEqual(step.cards.flat().filter(Boolean).map(({id}) => id), [11]);
    }
  }
});

test('redistributing static team durations covers every target in fewer runs', () => {
  const entries = [[1924, 4, 3], [6823, 7, 3], [2919, 7, 3], [1339, 7, 1], [1704, 4, 3], [4094, 3, 3], [4584, 4, 3]];
  const servants = entries.map(([, cost, trait], i) => ({...person(i + 1), variants: {4: {cost, traits: [trait]}},
    growth: Array.from({length: 16}, (_, rank) => 10000 * (rank + 1))}));
  const ces = [[500, 7], [200, 12], [400, 12]].map(([rate, cost], i) => ({...card(11 + i, [effect(rate, 0, [i + 1])]), cost}));
  const player = account(entries.map(([gap], i) => held(i + 1, 10000 - gap)), [11, 12, 13]);
  const settings = config({mode: 'all', level: 1, exact: false, maxCost: 30, frontBonus: true,
    quest: {bond: 100, ap: 40}, slots: [{}, {}, {}]});
  const stages = [];
  const result = plan(catalog(servants, ces), player, settings, ({rotationSearch}) => stages.push(rotationSearch));
  assert.ok(stages.includes('durations'));
  assert.equal(result.runs, 49);
  assert.deepEqual(result.shortfalls, []);
  assert.equal(result.total, entries.reduce((sum, [gap]) => sum + gap, 0));
  assert.ok(result.steps.every(({cost, tea}) => cost <= 30 && !tea));
  const capped = plan(catalog(servants, ces), player, {...settings, apBudget: 1960});
  assert.equal(capped.runs, 49);
  assert.deepEqual(capped.shortfalls, []);
});

test('a single-clear phase stays at one run even when the selected budget permits more', () => {
  const result = plan(catalog([person(1)]), account([held(1)]), config({
    quest: {bond: 10, ap: 0, singleRun: true}, runLimit: null, apBudget: 120,
  }));
  assert.equal(result.limit, 1);
  assert.equal(result.runs, 1);
  assert.equal(result.ap, 0);
});

test('a story phase cannot gain bond from flat-value CEs', () => {
  const data = catalog([person(1)], [card(11, [effect(0, 50)])]);
  const result = plan(data, account([held(1)], [11]), config({
    quest: {bond: 0, ap: 0, singleRun: true, noBattle: true},
  }));
  assert.equal(result.total, 0);
  assert.equal(result.runs, 0);
});

test('a manual Grand lock keeps both CEs and only the regular one contributes COST', () => {
  const data = catalog([person(1)], [card(11, [effect(50)]), {...card(12, [effect(0, 50)]), cost: 15}]);
  const user = account([held(1)]);
  for (const exact of [false, true]) {
    const result = plan(data, user, config({quest: {bond: 100, ap: 40, grand: true}, runLimit: 1, maxCost: 2,
      exact, grandMax: 1, declaredCEs: ['11:1', '12:1'], slots: [{servant: 1, grand: true, ce: '11:1', rewardCe: '12:1'}],
    }));
    assert.deepEqual(result.steps[0].grand, [0]);
    assert.deepEqual(result.steps[0].cards[0].map((ce) => ce.id), [11, 12]);
    assert.equal(result.steps[0].cost, 2);
    assert.equal(result.total, 155);
  }
});

test('a locked normal servant stays normal and a forbidden Grand lock is rejected', () => {
  const data = catalog([person(1)], [card(11, [effect(50)]), card(12, [effect(0, 50)])]);
  const user = account([{...held(1), grand: true}], [11, 12]);
  const settings = {quest: {bond: 100, ap: 40, grand: true, grandPositions: [2]}, runLimit: 1, grandMax: 1};
  assert.throws(() => plan(data, user, config({...settings, slots: [{servant: 1, grand: true}]})), /不支持冠位/);
  const result = plan(data, user, config({...settings, quest: {...settings.quest, grandPositions: [1]}, slots: [{servant: 1}]}));
  assert.deepEqual(result.steps[0].grand, []);
});

test('equal-efficiency teams prefer fuller COST first, then higher-star servants', () => {
  const servants = [
    {...person(1), variants: {4: {cost: 3, traits: []}}},
    {...person(2), variants: {4: {cost: 7, traits: []}}},
    {...person(3), variants: {4: {cost: 12, traits: []}}},
    {...person(4), variants: {4: {cost: 12, traits: []}}},
    {...person(5), variants: {4: {cost: 16, traits: []}}},
  ];
  const player = account(servants.map((s) => held(s.id, 1000, 10)));
  // With 2 open slots and maxCost 24: [12, 12] = 24 beats [16, 7] = 23 (fuller COST wins)
  const fullerCost = plan(catalog(servants), player, config({
    mode: 'all', level: 1, maxCost: 24, exact: false, quest: {bond: 100, ap: 40}, slots: [{}, {}],
  }));
  assert.equal(fullerCost.steps[0].cost, 24);
  assert.deepEqual(fullerCost.steps[0].servantCosts, [12, 12]);

  // With 2 open slots and maxCost 19: [16, 3] = 19 beats [12, 7] = 19 (higher rarity wins on equal COST)
  const noFourPair = account([held(1, 1000, 10), held(2, 1000, 10), held(3, 1000, 10), held(5, 1000, 10)]);
  const higherRarity = plan(catalog(servants), noFourPair, config({
    mode: 'all', level: 1, maxCost: 19, exact: false, quest: {bond: 100, ap: 40}, slots: [{}, {}],
  }));
  assert.equal(higherRarity.steps[0].cost, 19);
  assert.deepEqual([...higherRarity.steps[0].servantCosts].sort((a, b) => b - a), [16, 3]);
});

test('two-slot rebalancing fills spare COST without reducing bond efficiency', () => {
  const servants = [
    {...person(1), variants: {4: {cost: 7, traits: [100]}}},
    {...person(2), variants: {4: {cost: 7, traits: [100]}}},
    {...person(3), variants: {4: {cost: 7, traits: [100]}}},
    {...person(4), variants: {4: {cost: 12, traits: [100]}}},
    {...person(5), variants: {4: {cost: 4, traits: [100]}}},
  ];
  const ces = [{...card(11, [effect(200, 0, [100])]), cost: 0}];
  const player = account(servants.map((s) => held(s.id, 1000, 10)), [11]);
  // 3 slots with maxCost 23: [7, 7, 7] = 21 can rebalance to [12, 7, 4] = 23 with identical rawBond
  const result = plan(catalog(servants, ces), player, config({
    mode: 'all', level: 1, maxCost: 23, exact: false, quest: {bond: 100, ap: 40}, slots: [{}, {}, {}],
  }));
  assert.equal(result.steps[0].cost, 23);
  assert.deepEqual([...result.steps[0].servantCosts].sort((a, b) => b - a), [12, 7, 4]);
});

test('auto dreamfire prefers higher-star servant when per-run bond rate is identical', () => {
  const servants = [
    {...person(1), variants: {4: {cost: 3, traits: []}}},
    {...person(2), variants: {4: {cost: 16, traits: []}}},
  ];
  const player = account([held(1, 1000, 10, 10), held(2, 1000, 10, 10)]);
  const result = plan(catalog(servants), player, config({
    mode: 'runs', level: 10, runLimit: 5, autoLanterns: 1, maxCost: 20, exact: false,
    quest: {bond: 100, ap: 40}, slots: [{}],
  }));
  assert.equal(result.feeds[0].id, 2);
});

test('automatic conditional CEs are omitted when they only match capped or Bond-15 teammates', () => {
  const caster = {...person(1, [104]), variants: {4: {cost: 16, traits: [104]}}};
  const saber = {...person(2, [100]), variants: {4: {cost: 12, traits: [100]}}};
  const low = {...person(3, [105]), variants: {4: {cost: 4, traits: [105]}}};
  const high = {...person(4, [105]), variants: {4: {cost: 12, traits: [105]}}};
  const casterCe = {...card(11, [effect(200, 0, [104])]), cost: 12};
  const lunchCe = {...card(12, [effect(100)]), cost: 12};
  const data = catalog([caster, saber, low, high], [casterCe, lunchCe]);
  const player = account([held(1, 1500, 15, 15), held(2), held(3), held(4)], [11, 12]);
  for (const exact of [false, true]) {
    const result = plan(data, player, config({
      exact, runLimit: 1, maxCost: 52, quest: {bond: 100, ap: 40},
      slots: [{servant: 1}, {servant: 2}, {}],
    }));
    const equippedIds = result.steps[0].cards.flat().filter(Boolean).map(({id}) => id);
    assert.deepEqual(equippedIds, [12]);
    assert.equal(result.steps[0].cost, 16 + 12 + 12 + 12);
    assert.equal(result.steps[0].members[2], 4);
  }
});

test('automatic conditional CEs stay equipped until the matching servant caps and are omitted afterwards', () => {
  const caster = {...person(1, [104]), variants: {4: {cost: 16, traits: [104]}}};
  const saber = {...person(2, [100]), variants: {4: {cost: 12, traits: [100]}}};
  const casterCe = {...card(11, [effect(200, 0, [104])]), cost: 12};
  const lunchCe = {...card(12, [effect(100)]), cost: 12};
  const data = catalog([caster, saber], [casterCe, lunchCe]);
  const player = account([held(1, 1490, 14, 15), held(2)], [11, 12]);
  for (const exact of [false, true]) {
    const result = plan(data, player, config({
      exact, level: 9, finishLanterns: false, runLimit: 3, maxCost: 60, quest: {bond: 100, ap: 40},
      slots: [{servant: 1, allowFixed15: true}, {servant: 2}],
    }));
    assert.deepEqual(result.steps.map((row) => ({
      runs: row.runs,
      cards: row.cards.flat().filter(Boolean).map(({id}) => id).sort(),
      cost: row.cost,
    })), [
      {runs: 1, cards: [11, 12], cost: 52},
      {runs: 2, cards: [12], cost: 40},
    ]);
  }
});

test('lantern mode omits conditional CEs that only match a capped servant without an assigned dreamfire', () => {
  const caster = {...person(1, [104]), variants: {4: {cost: 16, traits: [104]}}};
  const saber = {...person(2, [100]), variants: {4: {cost: 12, traits: [100]}}};
  const casterCe = {...card(11, [effect(200, 0, [104])]), cost: 12};
  const lunchCe = {...card(12, [effect(100)]), cost: 12};
  const data = catalog([caster, saber], [casterCe, lunchCe]);
  const player = account([held(1, 1000, 10, 10), held(2, 1000, 10, 10)], [11, 12]);
  const result = plan(data, player, config({
    mode: 'runs', level: 10, runLimit: 2, autoLanterns: 0, maxCost: 60, exact: false,
    quest: {bond: 100, ap: 40},
    manualLanterns: [{id: 2, maxLevel: 11, mustFinish: true}],
    slots: [{servant: 1}, {servant: 2}],
  }));
  assert.deepEqual(result.steps[0].cards.flat().filter(Boolean).map(({id}) => id), [12]);
  assert.equal(result.steps[0].cost, 40);
});

test('automatic CEs that only increase raw bond on a capped teammate after the earner hits rateCap are omitted', () => {
  const capped = {...person(1, [104]), variants: {4: {cost: 16, traits: [104]}}};
  const earner = {...person(2, [100]), variants: {4: {cost: 12, traits: [100]}}};
  const targeted = {...card(11, [effect(100, 0, [100])]), cost: 12};
  const universal = {...card(12, [effect(50)]), cost: 12};
  const data = {...catalog([capped, earner], [targeted, universal]), rateCap: 350};
  const player = account([held(1, 1500, 15, 15), held(2)], [11, 12]);
  for (const exact of [false, true]) {
    const result = plan(data, player, config({
      exact, runLimit: 1, maxCost: 60, quest: {bond: 100, ap: 40},
      slots: [{servant: 1}, {servant: 2}],
    }));
    assert.deepEqual(result.steps[0].cards.flat().filter(Boolean).map(({id}) => id), [11]);
    assert.equal(result.steps[0].cost, 40);
  }
});

test('male and female Kishinami Hakuno cannot be locked in the same formation', () => {
  const data = catalog([person(2300700), person(2300800), person(1)]);
  const player = account([held(2300700), held(2300800), held(1)]);
  assert.throws(() => plan(data, player, config({slots: [{servant: 2300700}, {servant: 2300800}]})), /不能同队编成/);
  const multi = plan(data, player, config({
    exact: false, runLimit: 2,
    formations: [[{servant: 2300700}, {servant: 1}], [{servant: 2300800}, {servant: 1}]],
  }));
  assert.equal(multi.steps.length > 0, true);
  for (const step of multi.steps) {
    assert.equal(step.members.includes(2300700) && step.members.includes(2300800), false);
  }
});

test('locking one Kishinami Hakuno prevents the other from filling an open slot', () => {
  const male = {...person(2300700, [100]), variants: {4: {cost: 12, traits: [100]}}};
  const female = {...person(2300800, [100]), variants: {4: {cost: 12, traits: [100]}}};
  const filler = {...person(1, []), variants: {4: {cost: 3, traits: []}}};
  const data = catalog([male, female, filler], [card(11, [effect(200, 0, [100])])]);
  const player = account([held(2300700, 900, 9), held(2300800, 900, 9), held(1, 0, 0)], [11]);
  for (const exact of [false, true]) {
    const result = plan(data, player, config({exact, runLimit: 1, maxCost: 40, slots: [{servant: 2300700}, {}]}));
    assert.deepEqual(result.steps[0].members, [2300700, 1]);
  }
});

test('auto selection and rotation swaps never pair male and female Kishinami Hakuno', () => {
  const male = {...person(2300700, [100]), variants: {4: {cost: 12, traits: [100]}}};
  const female = {...person(2300800, [100]), variants: {4: {cost: 12, traits: [100]}}};
  const otherA = {...person(1, []), variants: {4: {cost: 7, traits: []}}};
  const otherB = {...person(2, []), variants: {4: {cost: 3, traits: []}}};
  const data = catalog([male, female, otherA, otherB], [card(11, [effect(200, 0, [100])])]);
  const player = account([
    held(2300700, 950, 9),
    held(2300800, 950, 9),
    held(1, 950, 9),
    held(2, 950, 9),
  ], [11]);
  for (const exact of [false, true]) {
    const result = plan(data, player, config({
      exact, mode: 'all', level: 10, maxCost: 40, quest: {bond: 30, ap: 40}, slots: [{}, {}],
    }));
    for (const step of result.steps) {
      assert.equal(step.members.includes(2300700) && step.members.includes(2300800), false);
    }
    const leveled = new Set(result.steps.flatMap((step) => step.reached));
    assert.equal(leveled.has(2300700) && leveled.has(2300800), true);
  }
});

test('upgradeTeamCost trait swap allows replacing one Hakuno with the other but never pairs them', () => {
  const male = {...person(2300700, [100]), variants: {4: {cost: 12, traits: [100]}}};
  const female = {...person(2300800, [100, 2780]), variants: {4: {cost: 12, traits: [100, 2780]}}};
  const holder = {...person(1, []), variants: {4: {cost: 1, traits: []}}};
  const data = catalog([male, female, holder], [
    card(11, [effect(200, 0, [100])]),
    card(12, [effect(200, 0, [2780])]),
  ]);
  const player = account([held(2300700, 900, 9), held(2300800, 900, 9), held(1, 900, 9)], [11, 12]);
  const result = plan(data, player, config({
    exact: false, runLimit: 1, maxCost: 40,
    slots: [{servant: 1, ce: '11:1'}, {ce: '12:1'}],
  }));
  assert.deepEqual(result.steps[0].members, [1, 2300800]);
});
