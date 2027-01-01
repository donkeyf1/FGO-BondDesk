const {test}=require('node:test');
const assert=require('node:assert/strict');
require('../web/catalog.js');
const c=require('../web/custom-teams.js');
const {customBondRates}=require('../web/engine.js')();
const {servants:s,ces}=globalThis.BOND_CATALOG;
const read=x=>c.parse(JSON.stringify(x),s,ces);
test('自定义茶壶 · 同队九段交替开关，文件不能越过可用上限',()=>{
 const raw=c.example(),slots=raw.segments[0].slots;
 raw.segments=Array.from({length:9},(_,i)=>({start:i+1,end:i+1,slots,tea:i%2===0}));
 const saved=read(raw);
 const run=n=>c.planFor(saved,{name:'演练',ap:40},s,ces,undefined,n);
 assert.throws(()=>run(4),/共需 5 个茶壶/);
 assert.throws(()=>run(undefined),/可用茶壶数/);
 assert.deepEqual(run(5).steps.map(s=>s.tea),[true,false,true,false,true,false,true,false,true]);
 assert.equal(run(9).steps.filter(s=>s.tea).length,5);
 for(const bad of ['true',1,null,{}]){
  raw.segments[0].tea=bad; assert.throws(()=>read(raw),/茶壶设置/);
 }
});
test('自定义队伍 · 删除重叠区间或断档区间，保留后段长度与队伍',()=>{
 for(const end of [4,10,100]){
  const parts=read(c.example()).segments;
  parts[0].end=end;
  const before=structuredClone(parts);
  const after=c.withoutSegment(parts,0);
  assert.deepEqual(after,[{...parts[1],start:1,end:15}]);
  assert.deepEqual(parts,before);
  assert.equal(c.rangeIssue(after,0),'');
  assert.equal(c.rangeIssue(parts,1).split('，')[0],end>10?'重叠':end===10?'':'缺局');
 }
});
test('自定义队伍 · 删除中段只重排后续，异常区间不破坏原记录',()=>{
 const parts=[{start:1,end:5},{start:6,end:100},{start:11,end:20},{start:25,end:27}];
 assert.deepEqual(c.withoutSegment(parts,1),[parts[0],{start:6,end:15},{start:16,end:18}]);
 assert.deepEqual(c.withoutSegment(parts,3),parts.slice(0,3));
 for(const bad of [{start:2,end:1},{start:1,end:999999},{start:0,end:20}]){
  const input=[...parts,bad],before=structuredClone(input);
  assert.throws(()=>c.withoutSegment(input,1));assert.deepEqual(input,before);
 }
});
test('自定义队伍 · 六个助战位来回切换，通常礼装和报酬礼装随从者移动',()=>{
 const data=read(c.example());
 data.segments[0].slots[0].rewardCe=9403520;
 const orig=structuredClone(data);
 for(let pos=1;pos<=6;pos++){
  for(const {slots} of data.segments)c.placeSupport(slots,pos);
  const saved=read(data);
  for(const [i,{slots}] of saved.segments.entries()){
   assert.equal(slots[pos-1],'助战');
   assert.deepEqual(slots[2],orig.segments[i].slots[pos-1]);
  }
  for(const {slots} of data.segments)c.placeSupport(slots,3);
  assert.deepEqual(data,orig);
 }
 for(const bad of [0,7,NaN,1.5])assert.throws(()=>c.placeSupport(data.segments[0].slots,bad));
});
test('自定义队伍 · 直接带入不同助战位的编成，不改原队和隐藏栏',()=>{
 const src={size:6,support:2,locked:Array.from({length:6},(_,i)=>({servant:10+i}))};
 Object.assign(src.locked[5],{grand:true,ce:'9401970:1',rewardCe:'9403520:1'});
 const cards=new Map(ces.map(ce=>[ce.id,ce])),orig=structuredClone(src);
 const result=c.fromFormation(src,6,cards);
 assert.equal(result[5],'助战');
 assert.deepEqual(result[1],{servant:15,ce:9401970,rewardCe:9403520});
 assert.deepEqual(src,orig);
 const small=c.fromFormation({...src,size:3},5,cards);
 assert.equal(small[4],'助战');
 assert.deepEqual(small[1],{servant:null,ce:null,rewardCe:null});
 assert.equal(small[5].servant,null);
 const noSupport=c.fromFormation({...src,support:0},1,cards);
 assert.equal(noSupport[0],'助战');
 assert.equal(noSupport[1].servant,11);
 assert.deepEqual(src,orig);
});
test('自定义队伍 · 示例按原位转为两段且可再次导入',()=>{
 const raw=c.example(),data=read(raw);
 assert.deepEqual(read(data),data);
 assert.deepEqual(c.parse('\uFEFF'+JSON.stringify(data),s,ces),data);
 const plan=c.planFor(data,{name:'关卡',ap:40},s,ces);
 assert.deepEqual(plan.steps.map(x=>x.runs),[10,15]);
 assert.equal(plan.ap,1000);
 assert.deepEqual(plan.steps[0].members,[100100,800100,null,100500,100800,101800]);
 assert.equal(plan.steps[1].members[3],101300);
 assert.equal(plan.steps[0].supportIndex,2);
 assert.equal(plan.steps[1].cards[3][0].level,1);
 assert.deepEqual(plan.feeds,[]);
 assert.throws(()=>c.planFor(data,{name:'关卡',singleRun:true},s,ces),/一局/);
});
test('自定义队伍 · 冠位礼装分栏及未指定空栏',()=>{
 const x=c.example();
 x.segments[0].slots[0].rewardCe=9403520;
 const step=c.planFor(x,{name:'关卡'},s,ces).steps[0];
 assert.deepEqual(step.grand,[0]);
 assert.deepEqual(step.cards[0].map(c=>c.id),[9401970,9403520]);
 assert.deepEqual(step.cards[1],[null,null]);
});
test('自定义队伍 · 满破五星跨栏冲突，助战和不同段可复用，编辑原栏不自占',()=>{
 const data=read(c.example()),map=new Map(ces.map(x=>[x.id,x]));
 const {slots}=data.segments[0],ce=map.get(slots[0].ce);
 const inv=[{id:ce.id,levels:[1],counts:[0,3]}];
 assert.equal(c.teamCELocks(slots,map,inv,0,'ce').check(ce,1),null);
 assert.equal(c.teamCELocks(slots,map,inv,0,'rewardCe').check(ce,1).index,0);
 assert.deepEqual(c.validate(data,s,ces,inv),data);
 slots[1].rewardCe=ce.id;
 for(const run of [()=>c.parse(JSON.stringify(data),s,ces,inv),()=>c.planFor(data,{name:'测试'},s,ces,inv)])
  assert.throws(run,/第 1 段第 2 位报酬提升栏.*第 1 位通常栏/);
 const src={size:3,support:3,locked:[{ce:ce.id+':1'},{grand:true,rewardCe:ce.id+':1'},{ce:ce.id+':1'}]};
 const before=structuredClone(src);
 assert.throws(()=>c.fromFormation(src,3,map,inv),/第 2 位报酬提升栏.*第 1 位通常栏/);
 assert.deepEqual(src,before);
 src.locked[1].rewardCe='';
 assert.equal(c.fromFormation(src,3,map,inv)[2],'助战');
});
test('自定义队伍 · 四星多张按库存放行，旧缓存与手动输入可复用，系列卡仍互斥',()=>{
 const data=read(c.example()),map=new Map(ces.map(x=>[x.id,x]));
 const {slots}=data.segments[0],card=map.get(9311310);
 slots[0].ce=slots[1].rewardCe=card.id;
 for(const inv of [undefined,[{id:card.id,levels:[1]}],[{id:card.id,levels:[1],counts:[0,2]}]]){
  assert.deepEqual(c.validate(data,s,ces,inv),data);
  assert.equal(c.teamCELocks(slots,map,inv,1,'rewardCe').check(card,1),null);
 }
 assert.throws(()=>c.validate(data,s,ces,[{id:card.id,levels:[1],counts:[3,1]}]),/最多 1 张/);
 assert.throws(()=>c.validate(data,s,ces,[{id:card.id,levels:[0],counts:[3,0]}]),/当前没有可用库存/);
 slots[0].ce=9400970;slots[1].rewardCe=9400980;
 assert.throws(()=>read(data),/第 1 位通常栏/);
});
test('自定义队伍 · 拦截错误配置与额外授权',()=>{
 for(const mutate of [
  a=>a[0].start=2,a=>a[0].end=11,a=>a[1].start=12,a=>a[0].end='10',
  a=>a[1].slots.pop(),a=>a[0].slots[0]='助战',a=>a[1].slots.reverse(),
  a=>a[0].slots[1].servant=100100,a=>a[0].slots[1].ce=9401970,
  a=>a[0].slots[1].rewardCe=9401970,a=>a[0].slots[1].ce='不存在',
  a=>a[0].slots[1].servant='阿尔托莉雅·潘德拉贡',a=>a[0].stone=true,
  a=>a[0].slots[1].script='x',a=>a[1].end=2.5,a=>a[0].slots[0]=null]){
  const x=c.example();mutate(x.segments);assert.throws(()=>read(x));
 }
 assert.throws(()=>c.parse('{"name":"a","name":"b"}',s,ces),/重复/);
 assert.throws(()=>c.parse('null',s,ces));
});

test('自定义配队 · 礼装效果筛选与对象限制',()=>{
 const fx=name=>ces.find(x=>x.name===name).variants[1].own;
 assert.equal(c.ceEffect(fx('英灵肖像：玛修·基列莱特'),'flat'),true);
 assert.equal(c.ceEffect(fx('迦勒底午餐时光'),'team'),true);
 assert.equal(c.ceEffect(fx('迦勒底午餐时光'),'target'),false);
 assert.equal(c.ceEffect(fx('来自ＮＦＦ的爱'),'target'),true);
 assert.equal(c.ceEffect(fx('来自ＮＦＦ的爱'),'team'),false);
 assert.equal(c.ceEffect(fx('一阳来复'),'event'),true);
 assert.equal(c.ceEffect([], 'all'),true);
});

test('自定义结算估算 · 前排、满 15 绊、通常与报酬礼装按原位叠加，不计未知助战',()=>{
 const catalog=globalThis.BOND_CATALOG,quest={name:'回放',bond:1000};
 const [stage]=c.planFor(c.example(),quest,s,ces).steps;
 const account={servants:stage.members.filter(Boolean).map((id,i)=>({id,ascension:0,rank:i?1:15}))};
 stage.cards[0][1]={id:9400970,level:1}; // 英灵肖像 +50
 stage.cards[2][0]={id:9403520,level:1}; // 忽略助战礼装
 stage.cards[3][0]=null;
 const before=structuredClone([account,quest,stage]);
 const rates=(front,q=quest)=>customBondRates(catalog,account,q,stage,front);
 assert.deepEqual(rates(true),[[100100,1724],[800100,1724],[100500,1454],[100800,1454],[101800,1454]]);
 assert.deepEqual(rates(false).map(x=>x[1]),[1400,1400,1400,1400,1400]);
 assert.deepEqual([account,quest,stage],before);
 assert.deepEqual(rates(true,{name:'无羁绊数据'}),[]);
 assert.deepEqual(rates(true,{...quest,noBattle:true}).map(x=>x[1]),[0,0,0,0,0]);
 assert.deepEqual(customBondRates(catalog,null,quest,stage,true),[]);
 stage.supportIndex=5;
 stage.members[2]=stage.members[5];stage.members[5]=null;
 stage.cards[2]=[null,null];
 assert.deepEqual(rates(true).map(x=>x[1]),[1670,1670,1670,1400,1400]);
});

test('自定义结算估算 · 按形象、活动和场地生效，采用原规划器上限及取整顺序',()=>{
 const catalog={rateCap:500,servants:[1,2].map(id=>({id,variants:{0:{traits:[2]},4:{traits:[3]}}})),
  ces:[{id:8,variants:[{own:[{team:true,rate:200,flat:10,wearer:[3],target:[2]}]}]}]};
 const account={servants:[{id:1,ascension:4},{id:2,ascension:0}]};
 const quest={bond:835,field:[505],eventEffects:{1:[{team:true,rate:400,flat:0,field:[505]}]}};
 const stage={members:[1,2,null],supportIndex:2,cards:[[{id:8,level:0}],[],[]]};
 const run=(event=true,q=quest)=>customBondRates(catalog,account,q,stage,true,event);
 assert.deepEqual(run(),[[1,1449],[2,1562]]);
 assert.deepEqual(run(false),[[1,1035],[2,1252]]);
 assert.deepEqual(run(true,{...quest,field:[]}),run(false));
 stage.forms=[0,null,null];
 assert.deepEqual(run(),[[1,1449],[2,1449]]);
});
