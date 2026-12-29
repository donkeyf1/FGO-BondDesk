/* BondDesk · AGPL-3.0 */
(()=>{
'use strict';
const cls=[0,1,2,3,4,5,6,7,8,9,11,10,23,25,28,33];
const classGroup=c=>[33,38,40].includes(c)?33:c;
const names=['全部','剑士','弓兵','枪兵','骑兵','魔术师','暗匿者','狂战士','盾兵','裁定者','复仇者','他人格','月之癌','降临者','身披角色者','兽'];
const className=c=>names[cls.indexOf(classGroup(c))]||'特殊';
const normalize=s=>String(s??'').normalize('NFKC').toLowerCase().replace(/[\s·・.－\-#〔〕()]/g,'');
function maxLevel(stars,card){
 if(!card||!Number.isInteger(card.limit)||card.limit<0)return null;
 const regular=[65,60,65,70,80,90][stars];
 if(!regular)return null;
 if(card.limit<4)return [[25,35,45,55],[20,30,40,50],[25,35,45,55],[30,40,50,60],[40,50,60,70],[50,60,70,80]][stars][card.limit];
 let cap=regular;
 for(let n=Math.min(40,card.grails||0);n>0&&cap<120;n--)cap+=cap===60?10:cap<90?5:2;
 return Math.min(120,cap);
}
function ownedRows(user,info,rarity,aliases){
 const out=new Map();
 for(const {id,trainingCard:card} of user?.servants||[]){
  const data=info.get(id);
  if(!data||out.has(id)||card===null)continue;
  const {name,no,classId}=data,stars=rarity(data);
  const level=card?.level>0?card.level:null,cap=maxLevel(stars,card);
  out.set(id,{id,no,name,classId,stars,level,cap,up:!!(level&&cap&&level<cap),
    search:normalize([name,aliases?.[id],className(classId)].join(' '))});
 }
 return out;
}
function filtered(rows,{keyword='',job=0,rank=-1,only=false,order='up'}={}){
 const q=normalize(keyword);
 return Array.from(rows.values()).filter(p=>(!job||classGroup(job)===classGroup(p.classId))&&(rank===-1||rank===p.stars)&&(!only||p.up)&&
   (!q||(/^\d+$/.test(q)?String(p.no)===q||String(p.id)===q:p.search.includes(q))))
   .sort((a,b)=>(order==='up'&&Number(b.up)-Number(a.up))||(order==='level'&&(a.level??999)-(b.level??999))||
      (order!=='id'&&b.stars-a.stars)||b.no-a.no);
}
function validTargets(targets,rows){
 const ids=new Set();
 return targets.length<=20&&targets.every(({id,level})=>rows.has(id)&&!ids.has(id)&&ids.add(id)&&Number.isInteger(level)&&level>=2&&level<=120);
}
if(typeof module!=='undefined'&&module.exports){module.exports={ownedRows,filtered,maxLevel,validTargets};return;}
const roster=()=>ownedRows(accountDemo?null:account,personInfo,engine.servantRarity,globalThis.shelfData.nick);
const el=(tag,cn='',t='')=>{const n=document.createElement(tag);if(cn)n.className=cn;n.textContent=t;return n};
function image(path,size,alt=''){
 const i=el('img');i.width=i.height=size;i.alt=alt;i.src=path+'.png';i.draggable=false;return i;
}
function face(id,size){return image('portraits/svt-'+id,size)}
function jobIcon(c,size){
 if(c)return image(c===38?'class-icons/class-38':'items/filter-'+c,size);
 const i=el('img');i.width=i.height=size;i.alt='';i.src='items/filter-all.svg';i.draggable=false;return i;
}
function btn(label,fn,cn=''){
 const b=el('button',cn,label);b.type='button';b.onclick=fn;return b;
}
function row(...nodes){const n=el('div','bd-line');n.append(...nodes);return n}
const label=p=>p.name+' · '+className(p.classId)+' #'+p.no+' · Lv.'+(p.level??'—');
function queue(list,rows,changed,lock=false){
 const box=el('div','bd-queue');
 let dragging=-1;
 function move(from,to){
  if(lock||from===to||from<0||to<0||to>=list.length)return;
  list.splice(to,0,...list.splice(from,1));changed();
 }
 list.forEach((t,i)=>{
  const p=rows.get(t.id),name=p?.name??'账号未持有';
  const c=el('div','bd-choice');c.draggable=!lock;
  c.ondragstart=e=>{dragging=i;e.dataTransfer.setData('text/plain',String(i))};
  c.ondragend=()=>{dragging=-1};c.ondragover=e=>{if(dragging>=0)e.preventDefault()};
  c.ondrop=e=>{e.preventDefault();move(dragging,i);dragging=-1};
  const title=el('div','bd-who');title.title=p?label(p):name;
  title.append(el('b','',name),el('small','',p?className(p.classId)+' · Lv.'+(p.level??'—'):'请重新选择'));
  const input=el('input');input.type='number';input.min=2;input.max=120;input.step=1;input.value=t.level;
  input.setAttribute('aria-label',name+'目标等级');input.disabled=lock;
  input.oninput=()=>{t.level=Number(input.value);input.setCustomValidity(t.level>=2&&t.level<=120&&Number.isInteger(t.level)?'':'请输入 2 到 120 的整数')};
  input.onchange=()=>{if(!input.checkValidity()){input.reportValidity();return}changed()};
  const pos=btn(String(i+1),()=>move(i,i-1),'bd-pos');
  pos.title='拖动排序，或点击序号向前移动';pos.disabled=lock||!i;
  const del=btn('×',()=>{list.splice(i,1);changed()},'bd-x');del.disabled=lock;del.setAttribute('aria-label','移除'+name);
  const goal=el('label','bd-goal','目标');goal.append(input);
  c.append(pos,p?face(t.id,40):el('span'),title,goal,del);box.append(c);
 });
 return box;
}
function picker(initial,save){
 const rows=roster(),owner=account;
 let draft=initial.filter(t=>rows.has(t.id)).map(t=>({...t}));
 const dlg=el('dialog','bd-picker');dlg.id='bd-picker';dlg.setAttribute('aria-label','选择强化从者');
 const find=el('input');find.type='search';find.placeholder='搜索从者、别名或图鉴编号';find.autocomplete='off';find.setAttribute('aria-label',find.placeholder);
 const only=el('input');only.type='checkbox';const check=el('label','bd-line');check.append(only,'仅看可强化');check.title='按登录时的等级、再临与圣杯估算，实际以游戏为准';
 const scroll=el('div','bd-scroll');
 const list=el('div','bd-grid'),jobs=el('div','bd-jobs'),ranks=el('div','bd-ranks'),selected=el('div','bd-chosen'),alert=el('span','bd-hint');
 alert.setAttribute('role','status');
 const sort=el('select');sort.setAttribute('aria-label','从者排序');
 for(const [k,title] of [['up','可强化优先'],['stars','星级优先'],['level','等级从低到高'],['id','图鉴倒序']])sort.add(new Option(title,k));
 const total=el('span','bd-total'),close=()=>{dlg.close();dlg.remove()},head=el('div','bd-top');
 const confirm=btn('确认选择',()=>{
  if(account!==owner||!validTargets(draft,roster())){alert.textContent='请核对目标等级和当前账号持有从者。';return}
  save(draft);close();
 },'bd-ok');
 const filters={job:0,rank:-1};
 const set=(key,val)=>{filters[key]=val;render()};
 const title=row(el('strong','','选择强化从者'),total);
 const x=btn('×',close,'bd-x');x.setAttribute('aria-label','关闭');
 const header=row(title,x);header.classList.add('bd-between');
 const tools=row(find,check);tools.classList.add('bd-find');
 for(const c of cls){
  const b=btn('',()=>set('job',c));b.title=className(c);b.setAttribute('aria-label',b.title);b.dataset.job=c;b.append(jobIcon(c,36));jobs.append(b);
 }
 for(let k=-1;k<6;k++){const b=btn(k===-1?'全部':k+'★',()=>set('rank',k));b.dataset.rank=k;ranks.append(b)}
 const bottom=row(ranks,sort);bottom.classList.add('bd-between');
 head.append(header,tools,jobs,bottom);
 function drawQueue(){
  confirm.textContent='确认选择（'+draft.length+'）';
  const top=row(el('b','','强化顺序'),el('b','bd-blue',draft.length+' / 20'),el('small','','拖动排序，点击等级可修改目标'));
  const reset=btn('清空选择',()=>{draft=[];refresh()},'bd-link');reset.disabled=!draft.length;
  const bar=row(top,reset);bar.classList.add('bd-between');
  selected.replaceChildren(bar,queue(draft,rows,refresh));
 }
 function refresh(){
  drawQueue();alert.textContent='按顺序消耗种火和 QP，不自动再临或喂圣杯。';
  for(const b of list.querySelectorAll('button')){
   const n=draft.findIndex(t=>t.id===Number(b.dataset.id));
   b.setAttribute('aria-pressed',n>=0);b.lastChild.textContent=n>=0?String(n+1):'';
  }
 }
 function render(){
  const people=filtered(rows,{...filters,keyword:find.value,only:only.checked,order:sort.value});
  total.textContent=(people.length===rows.size?'已持有 '+rows.size:'筛选 '+people.length+' / '+rows.size)+' 骑';
  for(const b of jobs.children)b.setAttribute('aria-pressed',Number(b.dataset.job)===filters.job);
  for(const b of ranks.children)b.setAttribute('aria-pressed',Number(b.dataset.rank)===filters.rank);
  list.replaceChildren();scroll.scrollTop=0;
  for(const p of people){
   const b=btn('',()=>{
    const idx=draft.findIndex(t=>t.id===p.id);
    if(idx>=0)draft.splice(idx,1);
    else if(draft.length>=20){alert.textContent='最多选择 20 骑，请先移除其他从者。';return}
    else draft.push({id:p.id,level:p.cap||90});
    refresh();
   },'bd-card bd-s'+p.stars);
   b.title=label(p)+(p.up?' · 可强化':'');b.setAttribute('aria-label',b.title);b.dataset.id=p.id;
   const image=face(p.id,94);image.loading='lazy';image.className='bd-pic';
   const foot=el('span','bd-lv','Lv.'+(p.level||'—'));foot.append(el('span','bd-star','★'.repeat(p.stars??0)));
   b.append(image,jobIcon(p.classId,23),foot,el('b','bd-badge'));list.append(b);
  }
  if(!people.length)list.append(el('div','bd-empty',!rows.size?'请先导入账号数据。':only.checked?'没有匹配的可强化从者。可取消勾选或重新同步账号。':'未找到匹配的已持有从者。'));
  refresh();
 }
 find.oninput=sort.onchange=only.onchange=render;
 const footer=row(alert,row(btn('取消',close),confirm));footer.classList.add('bd-between','bd-end');
 scroll.append(list);dlg.append(head,scroll,selected,footer);document.body.append(dlg);dlg.onclose=()=>dlg.remove();render();dlg.showModal();find.focus();
}

const resources=['圣晶石','金苹果','银苹果','青铜苹果','赤铜苹果','梦火'],ids=[6,100,101,104,102,1000];
function item(id,n){return image('items/item-'+id,n)}
const num=x=>x==null?'—':fmt(x);
function stock(target,m,label){
 const s=m?.resources;
 if(!s){target.textContent=label;return}
 const info=el('div','bd-stock');
 const when=ts=>new Date(ts*1000).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false});
 const stamp='抓包 '+when(m.stamp)+(m.estimate?'　估算更新 '+when(m.estimateAt||m.updated||m.stamp):'');
 const head=row(el('b','',m.estimate?'当前库存 · 估算':'抓包库存'),el('span','','御主 Lv.'+num(s.level)),el('span','','AP 上限 '+num(s.max)),el('small','',stamp));
 const used=m.estimate?s.used:null;
 const values=el('div','bd-items');
 [s.quartz,...s.apples,s.lanterns].forEach((n,i)=>{
  const data=el('div');data.append(el('span','',resources[i]),el('strong','',num(n)));
  if(used){
   const diff=i===0?used.earned-used.spent:i===5?-used.lanterns:-used.apples[i-1];
   const approx=i>0&&i<5&&used.observed[i-1]<used.apples[i-1];
   data.append(el('small','bd-change',i===0?'+'+num(used.earned)+' / −'+num(used.spent):
     diff?(approx?'约用 ':'已用 ')+num(-diff):'无变动'));
  }
  const cell=row(item(ids[i],42),data);values.append(cell);
  if(i===0&&s.free!=null&&s.paid!=null)cell.title='免费 '+s.free+' · 付费 '+s.paid;
 });
 info.append(head,values);
 if(used){
  const counts=['抓包后结算 '+num(used.runs)+' 局','预计消耗 '+num(used.ap)+' AP',
   '预计获得羁绊礼装 '+num(used.cards)+' 张'];
  if(used.tea)counts.push('计划用茶壶 '+num(used.tea)+' 次');
  if(used.unknown)counts.push('另有 '+num(used.unknown)+' 次补给数量未知');
  info.append(el('div','bd-changes',counts.join(' · ')));
  info.append(el('small','bd-stock-note','圣晶石含预计羁绊奖励，未领取部分不能用于补给。换方案沿用估算，下一份新抓包会校准。'));
 }
 if(s.free!=null&&s.paid!=null)info.append(el('small','','圣晶石含免费 '+num(s.free)+' 个、付费 '+num(s.paid)+' 个'));
 target.replaceChildren(info);
}
function summary(state,plan,supply){
 const box=el('div','bd-report');
 const progress=el('progress');progress.max=plan.runs||1;progress.value=Math.min(state.covered,progress.max);
 const top=row(el('b','','本方案已结算 '+num(state.covered)+' / '+num(plan.runs)+' 局'),progress);
 const metrics=el('div','bd-metrics');
 function panel(title,n,sub,note){
  const card=el('div','bd-stat');
  const t=row(el('b','',title),el('small','',note));t.classList.add('bd-between');
  const main=row(item(6,48),el('strong','',n),el('span','','圣晶石'));
  const under=el('div','bd-under');card.append(t,main,el('span','bd-sub',sub),under);metrics.append(card);return under;
 }
 const gains=panel('本方案羁绊收益','+'+num(state.quartz),plan.customTeams?'自定义队伍 · 仅计自有从者':'全方案预计获得 '+num(plan.quartz)+' 个','按结算推算');
 const ce=image('items/bond-back',30);ce.width=18;
 gains.append(row(ce,el('span','','羁绊礼装已获得 '+state.ten.length+(plan.customTeams?'':'/'+state.plannedTen)+' 张')),row(item(1000,27),el('span','','梦火已消耗 '+state.opened.length+'/'+(plan.feeds?.length||0)+' 个')));
 const spent=panel('本次 AP 补给',supply?.limit?supply.stones+' / '+supply.limit:'0',
   supply?.limit?'本次还可用 '+Math.max(0,supply.limit-supply.stones)+' 个':'未开启碎石',supply?.estimate?'苹果预计消耗':supply?'已记录消耗':'等待启动');
 spent.classList.add('bd-fruit');
 for(const [i,k] of ['gold','silver','blue','copper'].entries()){
  const f=row(item(ids[i+1],28),el('b','','× '+(supply?.estimate?.[k]??supply?.fruit?.[k]??'—')));f.title=resources[i+1];spent.append(f);
 }
 box.append(top,metrics);
 if(supply)box.append(el('small','bd-obs',(!supply.estimate&&supply.unknown?'另有 '+supply.unknown+' 次未识别数量。':'')+(supply.pending?'有一次补给待确认。':'')+(supply.estimate?'苹果按本次已结算局数、起始 AP、自然恢复和 BBC 首选苹果估算，备用苹果可能有偏差。圣晶石按实际确认计数。':'苹果按本次启动以来的观测累计，BBC 连续出击可能漏记。')));
 if(state.ten.length){
  const list=el('div','bd-gifts');box.append(el('b','','新增 10 绊礼装 · '+state.ten.length+' 张'),list);
  for(const sid of state.ten){
   const name=globalThis.BOND_CE_NAMES?.[sid],key=globalThis.shelfData.icons[sid];
   const pic=key?image('portraits/ce-'+key,64):face(sid,64);
   const detail=el('div');detail.append(el('b','',name||'羁绊礼装'),row(face(sid,22),el('span','',personName(sid))),el('small','',state.confirmedTen.has(sid)?'已核实满绊':'按羁绊推算'));
   list.append(row(pic,detail));
  }
 }
 return box;
}
globalThis.BDShelf={roster,validTargets,picker,queue,summary,stock,
 cardKit:{cls,className,classGroup,jobIcon,normalize,filtered,image}};
})();
