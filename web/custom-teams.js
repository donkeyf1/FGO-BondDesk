/* BondDesk · AGPL-3.0 */
(()=>{
'use strict';
const FORMAT='bond-desk-teams/1', MAX=500, LIMIT=999999, SIZE=2*1024*1024;
const fail=m=>{throw Error(m)};
const key=s=>String(s).normalize('NFKC').replace(/[\s·・]/g,'').toLowerCase();
const blank=()=>({servant:null,ce:null,rewardCe:null});
const support='助战';
const {ceStock}=typeof module!=='undefined'?require('./engine.js')():engine;
function object(v,keys,label){
 if(!v||typeof v!=='object'||Array.isArray(v))fail(label+'应为对象');
 for(const k of Object.keys(v))if(!keys.includes(k))fail(label+'含有未知字段「'+k.slice(0,30)+'」');
}
function integer(n,where){
 if(!Number.isSafeInteger(n)||n<1||n>LIMIT)fail(where+'须是 1 至 '+LIMIT+' 的整数');
 return n;
}
function resolveTable(items){
 const byId=new Map(), byName=new Map();
 for(const item of items){
  byId.set(item.id,item);
  const k=key(item.name);
  byName.set(k,byName.has(k)?null:item);
 }
 return (v,where)=>{
  const value=typeof v==='string'?v.trim():v;
  let r;
  if(Number.isSafeInteger(value)||typeof value==='string'&&/^\d+$/.test(value))r=byId.get(Number(value));
  else if(typeof value==='string'&&value.length<=120)r=byName.get(key(value));
  if(r===null)fail(where+'有同名项，请使用手帐 ID');
  if(!r)fail(where+'无法识别「'+(typeof value==='string'||typeof value==='number'?String(value).slice(0,55):'未选择')+'」，请查阅名称表');
  return r;
 };
}
function validate(raw,people,ces,inventory){
 object(raw,['format','name','segments'],'文件');
 if(raw.format!==FORMAT)fail('文件版本须为 '+FORMAT);
 if(typeof raw.name!=='string'||!raw.name.trim()||raw.name.trim().length>60||/[\x00-\x1f]/.test(raw.name))fail('请填写 1 至 60 字的队伍名称');
 if(!Array.isArray(raw.segments)||!raw.segments.length||raw.segments.length>MAX)fail('请设置 1 至 '+MAX+' 个区间');
 const sv=resolveTable(people),ce=resolveTable(ces),stock=ceStock(ces,inventory);
 let next=1,assist=-1;
 const segments=raw.segments.map((part,i)=>{
  const where='第 '+(i+1)+' 段';
  object(part,['start','end','slots','tea'],where);
  if('tea' in part&&typeof part.tea!=='boolean')fail(where+'的茶壶设置 tea 须为 true 或 false');
  const start=integer(part.start,where+'起始局'),end=integer(part.end,where+'结束局');
  if(start!==next)fail(where+'应从第 '+next+' 局开始，不能留空或重叠');
  if(end<start)fail(where+'结束局不能小于起始局');
  next=end+1;
  if(!Array.isArray(part.slots)||part.slots.length!==6)fail(where+'应按顺序填写 6 个位置');
  const ai=part.slots.indexOf(support);
  if(ai<0||part.slots.lastIndexOf(support)!==ai)fail(where+'需要且只能有一个“助战”');
  if(i&&ai!==assist)fail(where+'助战位置须与首段一致，请统一为 '+(assist+1)+' 号位');
  assist=ai;
  const ids=new Set(),check=stock.reservations();
  const slots=part.slots.map((slot,j)=>{
   if(slot===support)return slot;
   const pos=where+'第 '+(j+1)+' 位';
   object(slot,['servant','ce','rewardCe'],pos);
   const p=sv(slot.servant,pos+'从者');
   if(ids.has(p.id))fail(pos+'重复上阵了「'+p.name+'」');
   ids.add(p.id);
   function card(value,reward){
    if(value==null)return null;
    const c=ce(value,pos+(reward?'报酬提升礼装':'通常礼装'));
    const issue=check(c,1,false,j,reward);
    if(issue)fail(where+issue.message);
    return c.id;
   }
   return {servant:p.id,ce:card(slot.ce,false),rewardCe:card(slot.rewardCe,true)};
  });
  return part.tea?{start,end,slots,tea:true}:{start,end,slots};
 });
 return {format:FORMAT,name:raw.name.trim(),segments};
}
function parse(text,people,ces,inventory){
 if(typeof text!=='string'||new TextEncoder().encode(text).length>SIZE)fail('配置文件请控制在 2 MB 以内');
 text=text.replace(/^\uFEFF/,'');
 let raw;
 try{raw=JSON.parse(text)}catch(e){fail('JSON 格式错误，请检查双引号、括号和逗号。'+e.message.slice(0,110))}
 // Reject duplicate keys before accepting JSON.parse's last value for a slot.
 const stack=[];
 for(const m of text.matchAll(/"(?:\\.|[^"\\])*"\s*:?|[{}]/g)){
  const t=m[0];
  if(t==='{')stack.push(new Set());
  else if(t==='}')stack.pop();
  else if(t.endsWith(':')){
   const k=JSON.parse(t.slice(0,-1));
   if(stack.at(-1).has(k))fail('同一个对象重复填写了字段「'+k.slice(0,32)+'」');
   stack.at(-1).add(k);
  }
 }
 return validate(raw,people,ces,inventory);
}
function planFor(input,quest,people,ces,inventory,teaCount=0){
 const data=validate(input,people,ces,inventory);
 const runs=data.segments.at(-1).end;
 const need=data.segments.reduce((n,s)=>n+(s.tea?s.end-s.start+1:0),0);
 if(need&&(!Number.isSafeInteger(teaCount)||need>teaCount))
  fail('这套队伍共需 '+need+' 个茶壶，超过「可用茶壶数」。请调整编成页的数量或取消部分区间的茶壶。');
 if(quest.singleRun&&runs>1)fail('所选关卡只能执行一局');
 if(!quest.name?.trim())fail('请先在编成页选择关卡');
 const ceMap=new Map(ces.map(c=>[c.id,c]));
 const card=id=>id?{id,name:ceMap.get(id).name,level:1}:null;
 const steps=data.segments.map(({start,end,slots,tea=false},i)=>{
  const members=slots.map(s=>s===support?null:s.servant);
  const cards=slots.map(s=>s===support?[null,null]:[card(s.ce),card(s.rewardCe)]);
  const grand=slots.flatMap((s,j)=>s.rewardCe?[j]:[]);
  return {runs:end-start+1,formationIndex:i,members,cards,grand,supportIndex:slots.indexOf(support),
   gains:[],milestones:[],reached:[],reached15:[],bond15:[],tea,formLabels:slots.map(()=>''),forms:slots.map(()=>null),
   servantCosts:slots.map(()=>0),formCoverage:slots.map(()=>[]),cost:null};
 });
 return {customTeams:data,runs,steps,ap:runs*(quest.ap||0),switches:steps.length-1,feeds:[],quartz:0,total:0,
  unsupported:[],missingThresholds:[],shortfalls:[],eligible:1,bounds:{}};
}
function example(){
 const slots=[{servant:100100,ce:'迦勒底午餐时光'},{servant:'玛修·基列莱特'},support,
  {servant:100500,ce:'迦勒底之人'},{servant:'齐格飞'},{servant:'阿蒂拉'}];
 return {format:FORMAT,name:'两段轮换示例',segments:[{start:1,end:10,slots},{start:11,end:25,slots:[...slots.slice(0,3),
  {servant:'盖乌斯·尤利乌斯·恺撒',ce:'迦勒底之人'},slots[4],slots[5]]}]};
}
function guide(people,ces){
 return ['# 羁绊手帐 · 自定义队伍配置','',
 '## 给 AI 的指令','请按我提供的上场名单、礼装和局数安排分段。只输出一个有效的 UTF-8 JSON 对象，不要 Markdown 围栏、说明、注释、重复字段或尾随逗号。只能使用下方名称表中的完整名称或手帐 ID。若我给了昵称、重名或信息不足，先向我确认。不要猜测持有情况。','',
 '## 文件格式','- 顶层只写 format、name、segments。format 固定为 "bond-desk-teams/1"。name 是 1 至 60 字的配置名。文件不超过 2 MB。','- segments 为 1 至 500 个区间。每段写 start、end、slots。可选 tea 字段，只能填布尔值 true 或 false。留空默认不用茶壶，true 代表本段每局 1 个。合计不能超过编成页的可用茶壶数。导入不会授权使用道具。起止局为 1 至 999999 的整数，两端都包含。第一段从 1 开始，下一段起始局等于上一段结束局加一。中途启动可在结果页修改起始局。','- slots 是长度为 6 的数组，依次对应游戏 1–6 号位。每段有且仅有一个字符串 "助战"，各段位置相同，并与 BBC 一致。助战和助战礼装由 BBC 选择。','- 其他五项为对象。servant 必填，ce 表示通常礼装，rewardCe 表示冠位报酬提升礼装。二者可省略或填 null，表示空栏，会卸除原有礼装。保留牵绊礼装栏。只有具备对应栏位的冠位从者才能设置 rewardCe。','- ID 为手帐内部数字 ID，不是图鉴编号。只支持手帐可识别的满破礼装，名称不加“满破”。每段自有从者不得重复，同段自有通常与报酬栏合并计数，每种满破五星限一张，其他满破礼装按已知库存。英灵肖像、英灵逢魔等受限系列各限一张。不同段可复用。','- 不写关卡、账号、脚本、设备、密钥、梦火、补给或其他授权。配置仅排队，不计算羁绊收益。','',
 '## 导入与执行','在目标关卡打开「自定义队伍」→「导入配队」，核对持有、冠位、COST、关卡限制和灵基形象。点「应用到结果」后，每段对应一个编队编号，可分别绑定 BBC 脚本。需使脚本依赖位置与队伍一致。先用「只读检查」。只换当前起始局的队伍选「只换队」，自动跨段选「一键启动周回」。继续未完成的任务请用「上次周回」，重新应用会创建新任务。','',
 '## 示例',JSON.stringify(example(),null,2),'','## 从者名称表（ID 和正式名称）',...people.map(p=>p.id+' '+p.name+'　No.'+p.no+' '+(globalThis.BOND_QUEST_CLASSES?.icons?.[p.classId]?.label||'')),'','## 满破礼装名称表（ID 和正式名称）',...ces.map(c=>c.id+' '+c.name)].join('\n');
}
function ceEffect(fx,mode){
 if(mode==='all')return true;
 const limited=x=>!!(x.target?.length||x.groups?.length||x.wearerTrait);
 return fx.some(x=>mode==='flat'?x.flat>0:mode==='event'?!!x.event:
   mode==='team'?x.team&&!limited(x):mode==='target'&&(!x.team||limited(x)));
}
function placeSupport(slots,pos){
 if(!Number.isInteger(pos)||pos<1||pos>6)fail('请选择 1 至 6 号助战位');
 const from=slots.indexOf(support);
 if(from>=0)slots[from]=slots[pos-1];
 slots[pos-1]=support;
}
function teamCELocks(slots,ceMap,inventory,editIndex,editField){
 const check=ceStock([...ceMap.values()],inventory).reservations();
 let issue='';
 for(const [i,s] of slots.entries()){
  if(s===support)continue;
  for(const k of ['ce','rewardCe']){
   if(i===editIndex&&k===editField)continue;
   const card=ceMap.get(s[k]);
   if(!card)continue;
   const conflict=check(card,1,false,i,k==='rewardCe');
   if(conflict&&!issue)issue=conflict.message;
  }
 }
 return {check,issue};
}
function fromFormation(src,pos,ceMap,inventory){
 const fromKey=v=>{const [id,level]=String(v||'').split(':').map(Number);return level===1&&ceMap.has(id)?id:null};
 const slots=Array.from({length:6},(_,i)=>{
  if(i+1===src.support)return support;
  const v=i<src.size&&src.locked[i];
  return v?{servant:v.servant||null,ce:fromKey(v.ce),rewardCe:v.grand?fromKey(v.rewardCe):null}:blank();
 });
 placeSupport(slots,pos);
 const {issue}=teamCELocks(slots,ceMap,inventory);
 if(issue)fail(issue);
 return slots;
}
function rangeIssue(parts,i){
 const {start,end}=parts[i],next=i?parts[i-1].end+1:1;
 if(![start,end].every(n=>Number.isSafeInteger(n)&&n>=1&&n<=LIMIT)||end<start)return '起止局无效';
 if(start===next)return '';
 if(!i)return '应从第 1 局开始';
 if(next>LIMIT)return '已超出局数上限';
 return (start<next?'重叠':'缺局')+'，应从第 '+next+' 局开始';
}
function withoutSegment(parts,index){
 if(parts.length<=1||!parts[index])fail('请选择可删除的区间。');
 const kept=parts.slice(0,index);
 if(index===parts.length-1)return kept;
 let start=index?integer(kept.at(-1).end,'上一段结束局')+1:1;
 for(let i=index+1;i<parts.length;i++){
  const p=parts[i],where='第 '+(i+1)+' 段';
  const span=integer(p.end,where+'结束局')-integer(p.start,where+'起始局');
  if(span<0)fail(where+'结束局不能小于起始局，请修正后再删除。');
  const end=integer(start+span,where+'顺延后的结束局');
  kept.push({...p,start,end});
  start=end+1;
 }
 return kept;
}
const api={validate,parse,planFor,example,guide,ceEffect,placeSupport,fromFormation,teamCELocks,rangeIssue,withoutSegment};
if(typeof module!=='undefined'){module.exports=api;return}

const main=$('ct-editor'),picker=$('ct-picker');
const by=id=>$('ct-'+id);
let draft,idx=0,context,people,ces,storeKey,dirty=false,reading=false;
const notify=(s,error=false)=>{by('message').textContent=s;by('message').classList.toggle('ct-error',error)};
const button=(label,fn,cls='')=>{
 const b=element('button',label,cls);b.type='button';b.onclick=fn;return b;
};
const busy=()=>worker||updatingGameData||globalThis.rotationUI?.busy();
function fresh(){
 const slots=Array.from({length:6},blank);
 slots[(Number($('support').value)||3)-1]=support;
 return {format:FORMAT,name:'我的队伍',segments:[{start:1,end:10,slots}]};
}
function remember(changed=true){
 dirty=changed;
 try{localStorage.setItem(storeKey,JSON.stringify({...draft,unexported:dirty}))}
 catch{notify('浏览器未能保存草稿，请另存配置文件。',true)}
}
function note(){
 const a=draft.segments[idx];
 by('count').textContent=a.end>=a.start&&a.start>0?'共 '+fmt(a.end-a.start+1)+' 局':'请核对区间';
}
function drawTabs(){
 const tabs=by('list');
 tabs.replaceChildren(...draft.segments.map((a,i)=>{
  const b=button('',()=>{idx=i;draw()});
  b.append(element('small','编队 '+(i+1)+(a.tea?' · 茶壶':'')),element('strong','第 '+(a.start||'?')+'–'+(a.end||'?')+' 局'));
  const issue=rangeIssue(draft.segments,i);
  if(issue)b.append(element('small',issue,'ct-conflict'));
  b.setAttribute('aria-pressed',String(i===idx));return b;
 }));
 by('remove').disabled=draft.segments.length===1;
 by('add').disabled=draft.segments.length>=MAX;
 const pots=draft.segments.reduce((n,s)=>n+(s.tea?Math.max(0,s.end-s.start+1):0),0);
 by('total').textContent=draft.segments.length+' 段'+(pots?' · 茶壶 '+fmt(pots)+' 个':'');
 note();
}
function choice(item,isPerson){
 const frag=document.createDocumentFragment();
 frag.append(cardPortrait('portraits/'+(isPerson?'svt-':'ce-')+item.id+'.png'),element('span',item.name));
 return frag;
}
function pick(pos,field){
 const slots=draft.segments[idx].slots,slot=slots[pos],sv=field==='servant',reward=field==='rewardCe';
 const kit=BDShelf.cardKit;
 const own=new Map((sv?account?.servants??[]:(account?.inventory??[]).filter(x=>x.levels?.includes(1))).map(x=>[x.id,x]));
 const search=by('search'),only=by('only'),items=by('choices'),sort=by('sort'),total=by('total-matches');
 const jobs=by('jobs'),effects=by('effects'),ranks=by('ranks'),hint=by('pick-msg');
 const current=slot[field],taken=new Map(),rows=new Map();
 let chosen=current,job=0,rank=-1,effect='all';
 const label=sv?'从者':reward?'报酬提升礼装':'通常礼装';
 const showOwned=!!own.size&&!accountDemo;
 if(sv)for(const [i,s] of slots.entries()){
  if(s.servant&&i!==pos)taken.set(s.servant,{badge:i+1,message:'第 '+(i+1)+' 位已使用'});
 }
 const locks=sv?null:teamCELocks(slots,ceInfo,lineupCEInventory(),pos,field);
 for(const data of sv?people:ces){
  const {id,name,no,classId}=data;
  const conflict=locks?.check(data,1);
  if(conflict)taken.set(id,{badge:conflict.index==null?'缺':conflict.index+1,message:conflict.message});
  const stars=sv?engine.servantRarity(data):({5:3,9:4,12:5}[data.cost]??data.rarity);
  const level=sv?own.get(id)?.trainingCard?.level:null;
  const aliases=sv?[globalThis.shelfData?.nick?.[id],kit.className(classId)]:[];
  rows.set(id,{id,no:sv?no:id,name,stars,level,classId,cost:data.cost,fx:data.variants?.[1]?.own||[],
    search:kit.normalize([name,...aliases].join(' '))});
 }
 by('target').textContent='选择'+label;
 by('placement').textContent='第 '+(pos+1)+' 位 · '+label;
 by('only-label').hidden=!showOwned;
 only.checked=showOwned;
 search.value='';search.placeholder=sv?'搜索从者、别名或图鉴编号':'搜索礼装名称或手帐 ID';
 search.setAttribute('aria-label',search.placeholder);
 jobs.replaceChildren();jobs.hidden=!sv;effects.replaceChildren();effects.hidden=sv;ranks.replaceChildren();
 sort.replaceChildren();
 for(const [key,title] of (sv?[['stars','星级优先'],['id','图鉴倒序'],['level','等级从低到高']]:
      [['default','图鉴顺序'],['high','基础 COST 从高到低'],['low','基础 COST 从低到高'],['name','名称顺序']])){
  if(key!=='level'||[...rows.values()].some(r=>r.level))sort.add(new Option(title,key));
 }
 if(sv){
  for(const c of kit.cls){
   const b=button('',()=>{job=c;render()});
   b.title=kit.className(c);b.setAttribute('aria-label',b.title);b.dataset.job=c;
   b.append(kit.jobIcon(c,36));jobs.append(b);
  }
 }else{
  for(const [key,title] of [['all','全部效果'],['team','全队加成'],['target','指定对象'],['flat','固定点数'],['event','活动限定']]){
   const b=button(title,()=>{effect=key;render()});b.dataset.effect=key;effects.append(b);
  }
 }
 for(const k of sv?[-1,0,1,2,3,4,5]:[-1,3,4,5]){
  const b=button(k===-1?'全部':k+'★',()=>{rank=k;render()});b.dataset.rank=k;ranks.append(b);
 }
 function occupied(p){return taken.has(p.id)}
 function note(p){
  if(sv)return kit.className(p.classId)+' · No.'+p.no+(p.level?' · Lv.'+p.level:'');
  return '满破 · '+(reward?'报酬栏 0 COST':'COST '+p.cost)+' · ID '+p.id;
 }
 function refresh(){
  const p=rows.get(chosen),selected=by('selected');
  selected.replaceChildren();
  if(p){
   const who=element('div','','bd-who');
   who.append(element('b',p.name),element('small',note(p)));
   selected.append(kit.image('portraits/'+(sv?'svt-':'ce-')+p.id,42),who);
  }else selected.append(element('span',sv?'暂未选择从者':'不装备礼装','bd-hint'));
  for(const b of items.querySelectorAll('[data-id]')){
   const id=Number(b.dataset.id),active=id===chosen;
   b.setAttribute('aria-pressed',String(active));
   b.lastElementChild.textContent=active?String(pos+1):taken.get(id)?.badge??'';
  }
  by('clear').disabled=chosen==null;
  hint.textContent=chosen==null&&current!=null?(sv?'确认后清空当前从者。':'确认后将此栏设为不装备。'):
      (sv?'灰色角标表示已上场的位置。':'仅支持满破礼装。五星限一张，其他按库存。灰色角标表示占用位置或缺货。');
 }
 function choose(id){
  if(taken.has(id))return;
  chosen=id;refresh();
 }
 function render(){
  for(const b of jobs.children)b.setAttribute('aria-pressed',String(+b.dataset.job===job));
  for(const b of effects.children)b.setAttribute('aria-pressed',String(b.dataset.effect===effect));
  for(const b of ranks.children)b.setAttribute('aria-pressed',String(+b.dataset.rank===rank));
  const pool=[...rows.values()].filter(p=>!only.checked||own.has(p.id));
  const q=kit.normalize(search.value);
  const visible=sv?kit.filtered(pool,{keyword:search.value,job,rank,order:sort.value}):
    pool.filter(p=>(rank===-1||rank===p.stars)&&(!q||p.search.includes(q)||String(p.id)===q)&&ceEffect(p.fx,effect))
        .sort((a,b)=>sort.value==='name'?a.name.localeCompare(b.name,'zh-CN'):sort.value==='high'?b.cost-a.cost:sort.value==='low'?a.cost-b.cost:0);
  total.textContent=(visible.length===pool.length?(only.checked?'已持有 ':'共 ')+pool.length:'筛选 '+visible.length+' / '+pool.length)+(sv?' 骑':' 张');
  const fragment=document.createDocumentFragment();
  for(const p of visible){
   const b=button('',()=>choose(p.id),'bd-card bd-s'+p.stars);
   b.title=p.name+' · '+note(p)+(occupied(p)?' · '+taken.get(p.id).message:'');
   b.setAttribute('aria-label',b.title);b.dataset.id=p.id;b.disabled=occupied(p);
   const pic=kit.image('portraits/'+(sv?'svt-':'ce-')+p.id,94);pic.className='bd-pic';pic.loading='lazy';
   b.append(pic);
   if(sv)b.append(kit.jobIcon(p.classId,23));
   const foot=element('span',sv?(p.level?'Lv.'+p.level:'No.'+p.no):'COST '+(reward?0:p.cost),'bd-lv');
   foot.append(element('span','★'.repeat(p.stars??0),'bd-star'));
   b.append(foot,element('b','','bd-badge'));fragment.append(b);
  }
  if(!visible.length)fragment.append(element('div','没有匹配的'+label+'，请调整关键词或筛选条件。','bd-empty'));
  items.replaceChildren(fragment);by('scroll').scrollTop=0;refresh();
 }
 by('clear').textContent=sv?'清空选择':'不装备';
 by('clear').onclick=()=>choose(null);
 by('confirm').onclick=()=>{
  if(taken.has(chosen))return;
  if(current!==chosen){slot[field]=chosen;remember();draw()}
  picker.close();
 };
 search.oninput=sort.onchange=only.onchange=render;
 render();picker.showModal();search.focus();
}
function draw(){
 const a=draft.segments[idx];
 by('name').value=draft.name;
 by('tea').checked=a.tea===true;
 for(const k of ['start','end'])by(k).value=a[k]||'';
 const pos=a.slots.indexOf(support)+1;
 by('assist').value=pos;
 for(const b of supportButtons)b.setAttribute('aria-pressed',String(+b.value===pos));
 drawTabs();
 const tabs=by('list'),tab=tabs.children[idx];
 if(tab.offsetTop<tabs.scrollTop||tab.offsetTop+tab.offsetHeight>tabs.scrollTop+tabs.clientHeight)tabs.scrollTop=tab.offsetTop;
 const grid=by('grid');grid.replaceChildren();
 for(const title of ['位置','上场从者','通常礼装','冠位 · 报酬提升'])grid.append(element('strong',title));
 a.slots.forEach((s,j)=>{
  grid.append(element('b',j+1));
  if(s===support){grid.append(element('div','助战 · 从者和礼装由 BBC 选择','ct-support'));return}
  for(const k of ['servant','ce','rewardCe']){
   const sv=k==='servant',item=(sv?personInfo:ceInfo).get(s[k]);
   const b=button(item?'':sv?'＋ 选择从者':'不装备',()=>pick(j,k),'ct-cell');
   if(item)b.append(choice(item,sv));
   b.setAttribute('aria-label','第 '+(j+1)+' 位'+(sv?'从者':k==='ce'?'通常礼装':'报酬礼装')+' · '+(item?item.name:'空'));
   grid.append(b);
  }
 });
 notify('');
}
function openEditor(){
 if(busy())return alert('请等待当前任务结束。');
 context=$('quest').value;
 storeKey='bond-custom-draft-v1-'+context+'-'+(account?.rotation?.profile||'local');
 people=[...personInfo.values()].sort((a,b)=>a.no-b.no);
 ces=[...ceInfo.values()].filter(c=>c.variants?.[1]&&c.id>0);
 draft=fresh();dirty=false;
 try{
  const saved=JSON.parse(localStorage.getItem(storeKey));
  if(saved?.format===FORMAT&&typeof saved.name==='string'&&Array.isArray(saved.segments)&&saved.segments.length&&saved.segments.length<=MAX&&
    saved.segments.every(p=>p&&Array.isArray(p.slots)&&p.slots.length===6&&p.slots.filter(s=>s===support).length===1&&p.slots.every(s=>s===support||s&&typeof s==='object'))){
   dirty=saved.unexported!==false;
   draft={format:saved.format,name:saved.name,segments:saved.segments};
  }
 }catch{}
 idx=0;
 by('quest').textContent=by('quest').title=configFromForm().quest.name;
 main.showModal();main.scrollTop=0;draw();
}
by('open').onclick=openEditor;
by('close').onclick=()=>main.close();
by('cancel').onclick=by('back').onclick=()=>picker.close();
by('name').oninput=e=>{draft.name=e.target.value;remember()};
for(const k of ['start','end'])by(k).oninput=e=>{draft.segments[idx][k]=Number(e.target.value);remember();drawTabs();notify('')};
function setSupport(pos){
 if(draft.segments.every(s=>s.slots[pos-1]===support))return;
 for(const {slots} of draft.segments)placeSupport(slots,pos);
 remember();draw();notify('各段助战已切到第 '+pos+' 位，从者和礼装同步对调。');
}
const supportButtons=Array.from(by('assist').options,opt=>{
 const b=button(opt.value,()=>setSupport(Number(opt.value)));
 b.value=opt.value;b.title='各段助战切至第 '+opt.value+' 位';
 b.setAttribute('aria-label',b.title);return b;
});
by('support-bar').append(...supportButtons);
by('assist').onchange=e=>setSupport(Number(e.target.value));
by('tea').onchange=e=>{
 const seg=draft.segments[idx];
 if(e.target.checked)seg.tea=true;else delete seg.tea;
 remember();drawTabs();
};
by('add').onclick=()=>{
 const last=draft.segments.at(-1);
 if(!Number.isSafeInteger(last.end)||last.end<1||last.end>=LIMIT)return notify('请先核对末段结束局。',true);
 draft.segments.push({start:last.end+1,end:Math.min(LIMIT,last.end+Math.max(1,draft.segments[idx].end-draft.segments[idx].start+1)),slots:structuredClone(draft.segments[idx].slots)});
 idx=draft.segments.length-1;remember();draw();by('end').focus();by('end').select();
};
by('remove').onclick=()=>{
 if(draft.segments.length===1)return;
 let next;
 try{next=withoutSegment(draft.segments,idx)}catch(e){return notify(e.message,true)}
 if(!confirm('删除本段？后续各段将按原局数连续排列。'))return;
 draft.segments=next;
 idx=Math.min(idx,draft.segments.length-1);remember();draw();
};
by('new').onclick=()=>{
 if(!confirm('重新创建空白队伍？本地草稿将被替换，已保存的文件不受影响。'))return;
 draft=fresh();idx=0;remember();draw();
};
by('fill').onclick=()=>{
 const a=draft.segments[idx],src=formationDrafts()[activeFormation];
 const pos=a.slots.indexOf(support)+1;
 const alignment=src.support===pos?'':src.support?
  '带入时会对调第 '+src.support+' 位和第 '+pos+' 位的从者及礼装，原编成不变。':
  '原编成没有助战，第 '+pos+' 位将留给助战，该位的从者和礼装不会带入。';
 if(!confirm('用当前编成替换这一段？'+alignment+'未指定的从者、非满破礼装和占位礼装会留空。'))return;
 try{a.slots=fromFormation(src,pos,ceInfo,lineupCEInventory())}
 catch(err){return notify(err.message,true)}
 remember();draw();notify('已带入当前编成，请补全从者并核对所有空栏。');
};
const download=(name,s)=>downloadBlob(new Blob([s],{type:name.endsWith('.json')?'application/json':'text/plain;charset=utf-8'}),name);
by('example').onclick=()=>download('自定义队伍-示例.json',JSON.stringify(example(),null,2));
by('guide').onclick=()=>download('自定义队伍-AI编写说明与名称表.txt',guide(people,ces));
by('save').onclick=()=>{
 try{
  const data=validate(draft,people,ces,lineupCEInventory());
  download(data.name.replace(/[\\/:*?"<>|]/g,'_')+'.json',JSON.stringify(data,null,2));
  notify('已生成 JSON 文件，请在浏览器下载列表查看。');remember(false);
 }catch(e){notify(e.message,true)}
};
by('import').onclick=()=>by('file').click();
by('file').onchange=async e=>{
 const file=e.target.files[0];e.target.value='';
 if(!file||reading)return;
 reading=true;by('body').inert=true;
 const target=draft;
 try{
  if(file.size>SIZE)fail('文件不能超过 2 MB');
  const loaded=parse(await file.text(),people,ces,lineupCEInventory());
  if(!main.open||target!==draft)return;
  if(dirty&&!confirm('用导入的配队替换未导出的草稿吗？'))return;
  draft=loaded;idx=0;draw();notify('已导入 '+draft.segments.length+' 段，请核对队伍。尚未启动周回。');remember(false);
 }catch(err){notify(err.message,true)}
 finally{reading=false;by('body').inert=false}
};
by('apply').onclick=()=>{
 try{
  if(busy()||reading||context!==$('quest').value)fail('当前任务或关卡已改变，请关闭后再打开。');
  const {quest,frontBonus,eventBonus,teaCount,multiplier}=configFromForm();
  const plan=planFor(draft,quest,people,ces,lineupCEInventory(),teaCount);
  if(quest.fixedSupport&&quest.supportPosition>0&&quest.supportPosition!==plan.steps[0].supportIndex+1)fail('本关要求助战位为 '+quest.supportPosition+' 号位。');
  if(quest.supportPosition<0)fail('这个关卡不允许使用助战。');
  if(result?.customTeams&&JSON.stringify(result.customTeams)===JSON.stringify(plan.customTeams)&&resultConfig?.quest.name===quest.name&&
     $('result-stale').hidden&&!confirm('当前结果已是这套配队。重新应用会新建任务并从第 1 局开始。继续原进度请取消并返回结果。'))return;
  resultLoadToken++;rotationCache={};showingFewer=false;restoredPreview=false;
  resultConfig={quest,mode:'runs',runLimit:plan.runs,formationCount:plan.steps.length,level:15,teaCount,multiplier,frontBonus,eventBonus};
  result=plan;resultFingerprint=currentPlanFingerprint();
  renderResult({switchTab:true,scroll:true});
  main.close();
 }catch(e){notify(e.message,true)}
};
})();

