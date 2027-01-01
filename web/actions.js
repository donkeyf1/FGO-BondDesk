/* BondDesk · AGPL-3.0 */
(()=>{
'use strict';
const pair=sessionStorage.getItem('desk-token')||'';
function rotationBundle() {
    const fail = msg => {throw new Error(msg)};
    const plan = visiblePlan();
    if (!plan || !resultConfig?.quest || !document.getElementById('result')?.getClientRects().length) {
      return fail('请先完成计算，打开轮换结果并选定方案。');
    }
    if (!Number.isSafeInteger(plan.runs) || plan.runs < 1) return fail('零局参考编成不能用于刷本。');
    if (!Array.isArray(plan.steps) || !Array.isArray(plan.feeds ?? [])) return fail('规划格式不兼容。');
    const source = resultConfig.quest;
    const quest = {name: source.name.trim().replace(/\s+/g,' ')};
    for (const key of ['id', 'phase', 'ap', 'bond']) {
      if (Number.isSafeInteger(source[key]) && source[key] >= 0) quest[key] = source[key];
    }
    const feeds = (plan.feeds ?? []).map(f => {
      const entry = {afterRun: f.afterRun, id: f.id, name: personName(f.id), count: 1, level: f.level};
      if (f.filledAfter != null) entry.filledAfter = f.filledAfter;
      return entry;
    });
    const feedText = document.getElementById('result-lantern-total').textContent;
    const feedCount = Number(feedText.split('（')[0].replaceAll(',', '').trim());
    if (!Number.isInteger(feedCount) || feedCount !== feeds.length) {
      return fail('页面显示的梦火总数与当前方案不一致，请重新计算后导出。');
    }

    const cardName = c => c ? c.name + (c.level ? ' · 满破' : '') : '';
    const formInfo = item => cardName({name: item.card, level: item.level}) +
      (item.role === 'wearer' ? ' · 佩戴条件 · ' : ' · 受益形象 · ') +
      item.forms.map(f => f.name + (f.unlocked ? '' : '（未解锁）')).join('、');
    const clean = value => String(value ?? '').trim().replace(/^[=+@-]/, "'$&");
    const rows = [['起始局', '结束局', '位置', '从者', '普通礼装', '冠位礼装', '有效羁绊', '茶壶',
      '本段达标', '本段升至 Lv.15', '编队', '本段到达等级', '战斗形象', '礼装形象条件', '从者ID', '职阶']];
    const steps = [];
    const boundaries = new Set([0]);
    let total = 0;
    for (const part of plan.steps) {
      if (!Number.isSafeInteger(part.runs) || part.runs < 1 || !Array.isArray(part.members) ||
          part.members.length > 6 || typeof part.tea !== 'boolean') return fail('编队段缺少局数、成员或茶壶设置。');
      const start = total + 1;
      total += part.runs;
      boundaries.add(total);
      const slots = Array.from({length: 6}, () => ({
        id: '', name: '', class: '', ce: '', grand: '', form: '', condition: ''
      }));
      const gains = new Map(part.gains);
      const milestones = new Map(part.milestones.map(m => [m.id, m.levels]));
      part.members.forEach((sid, pos) => {
        const support = pos === part.supportIndex;
        if (sid == null && !support) return;
        const classId = support ? null : personInfo.get(sid)?.classId;
        const slot = slots[pos];
        slot.name = support ? '助战' : clean(personName(sid));
        slot.id = support ? '' : String(sid);
        slot.class = support ? '' : clean(globalThis.BOND_QUEST_CLASSES?.icons?.[classId]?.label);
        slot.ce = clean(cardName(part.cards[pos][0]));
        slot.grand = clean(cardName(part.cards[pos][1]));
        slot.form = clean(part.formLabels[pos]);
        slot.condition = clean(part.formCoverage[pos].map(formInfo).join(' / '));
        rows.push([start, total, pos + 1, slot.name, slot.ce, slot.grand, gains.get(sid) ?? 0,
          part.tea ? '使用' : '', part.reached.includes(sid) ? 'Lv.' + resultConfig.level : '',
          part.reached15.includes(sid) ? 'Lv.15' : '', '编队 ' + (part.formationIndex + 1),
          (milestones.get(sid) ?? []).map(n => 'Lv.' + n).join(' / '), slot.form,
          slot.condition, slot.id, slot.class]);
      });
      steps.push({start, end: total, slots, tea: part.tea});
    }
    if (total !== plan.runs || feeds.some(f => !boundaries.has(f.afterRun))) {
      return fail('总局数或梦火时间与编队边界不一致，已停止。');
    }
    if (Number.isSafeInteger(resultConfig.teaCount) && teaRange(plan,1,total).count > resultConfig.teaCount) {
      return fail('方案安排的茶壶超过可用茶壶数，请重新计算。');
    }
    const quote = value => '"' + String(value).replaceAll('"', '""') + '"';
    const csv = '\uFEFF' + rows.map(row => row.map(quote).join(',')).join('\r\n');
    const data = {format: 'fgo-bond-rotation/1', quest, runs: total, feedCount, feeds, steps, csv};
    return data;
}

// Derive cap targets from the original account and the selected plan, not from
// the current (possibly already projected) login data. Keep the plan key stable.
function stageGoals(plan,base){
  const caps=new Map((base??[]).map(p=>[p.id,p.maxRank]));
  const due=new Map(), filled=new Map(), goals=[];
  for(const f of plan.feeds??[]){
    if(!due.has(f.afterRun))due.set(f.afterRun,[]);
    due.get(f.afterRun).push(f);
    if(f.filledAfter!=null){
      if(!filled.has(f.filledAfter))filled.set(f.filledAfter,[]);
      filled.get(f.filledAfter).push(f);
    }
  }
  let end=0;
  for(const step of plan.steps){
    for(const f of due.get(end)??[])caps.set(f.id,f.level);
    end+=step.runs;
    const targets=new Map();
    const gaining=new Set(step.gains.filter(([,amount])=>amount>0).map(([id])=>id));
    const expect=(id,level)=>{
      if(level>=10&&level<=15&&caps.get(id)===level&&gaining.has(id))targets.set(id,level);
    };
    for(const m of step.milestones??[])for(const level of m.levels)expect(m.id,level);
    for(const id of step.reached15??[])expect(id,15);
    for(const f of filled.get(end)??[])expect(f.id,f.level);
    for(const f of due.get(end)??[])expect(f.id,f.level-1);
    // A lower, non-cap target cannot be proven by another servant's MAX text.
    if((step.reached??[]).some(id=>!targets.has(id)))continue;
    if((due.get(end)??[]).some(f=>targets.get(f.id)!==f.level-1))continue;
    if((filled.get(end)??[]).some(f=>targets.get(f.id)!==f.level))continue;
    if(targets.size)goals.push({end,targets:[...targets]});
  }
  return goals;
}

// 在局部闭包中运行。每次从计算时的基准点数推算，重连和重读不重复计入。
function projectedAccount(before,plan,intervals,opened,lookup,scores={},cuts=[],multiplier=1,extras={},levels={}) {
  const milestones=new Map(cuts.map(c=>[c.end,c.targets]));
  const people=new Map(before.map(p=>[p.id,{...p}]));
  let first=1,covered=0,read=0,checked=0,total=0,tea=0,calibrated=0;
  const aligned=new Set(),measured=new Set(),confirmedTen=new Set(),earned=[];
  const participating=new Set();
  // Do not let a later opening grant earlier runs points above their old cap.
  const byEnd=new Map();
  for(const receipt of opened){
    const n=receipt.afterRun;
    if(!byEnd.has(n))byEnd.set(n,[]);
    byEnd.get(n).push(receipt);
  }
  function openAt(n){
    for(const {id,level} of byEnd.get(n)??[]){
      const p=people.get(id), minimum=lookup(id)?.growth?.[level-2];
      if(!p||!Number.isSafeInteger(minimum)||level<11||level>15||level<=p.maxRank)continue;
      if(level===11&&n>0&&covered&&p.points>=minimum)confirmedTen.add(id);
      p.points=Math.max(p.points,minimum);
      p.rank=Math.max(p.rank,level-1);
      p.maxRank=level;
      aligned.delete(id);
    }
  }
  openAt(0);
  const observed=[...new Set([...Object.keys(scores),...Object.keys(levels)])].map(Number).filter(n=>Number.isSafeInteger(n)&&
    intervals.some(([a,b])=>a<=n&&n<=b)).sort((a,b)=>a-b);
  let cursor=0;
  for(const stage of plan.steps){
    const start=first;
    const last=first+stage.runs-1;
    let runs=0;
    for(const [a,z] of intervals)runs+=Math.max(0,Math.min(last,z)-Math.max(first,a)+1);
    first=last+1;
    const extra=Array.isArray(extras[last])?extras[last]:[];
    // 新抓包可能恰好夹在段末和补刷之间，仅重放抓包之后的补刷。
    if(!runs&&!extra.length){openAt(last);continue;}
    covered+=runs+extra.length;
    if(stage.tea)tea+=runs;
    // rotationRaw omits the tea bonus. A settlement reading already includes it.
    const factor=stage.tea && (multiplier===2||multiplier===3)?multiplier:1;
    const each=new Map(stage.rotationRaw??[]);
    // watch.launch uses stagegoals.columns to normalize each result to planner order.
    const ids=(stage.members??[]).filter((id,i)=>i!==stage.supportIndex&&id!=null);
    const initial=ids.map(id=>people.get(id)).filter(Boolean).map(p=>({...p}));
    const columns=ids.length===5 && new Set(ids).size===5;
    const entries=[];
    while(cursor<observed.length&&observed[cursor]<=last){
      const n=observed[cursor++];
      if(n>=start&&columns)entries.push(n);
    }
    for(const id of new Set([...each.keys(),...ids])){
      const perRun=(each.get(id)??0)*factor;
      const p=people.get(id);
      const caps=lookup(id)?.growth;
      if(!p || !caps || !Number.isSafeInteger(perRun)||perRun<0)continue;
      let cap=caps[p.maxRank-1];
      if(!Number.isSafeInteger(cap))continue;
      // 只有结算后的奖励页，且姓名唯一对应本队自有从者时才会写入 levels。
      const observedLevel=n=>Array.isArray(levels[n])?levels[n].find(v=>Array.isArray(v)&&
        v[0]===id&&Number.isInteger(v[1])&&v[1]>=11&&v[1]<=15)?.[1]:null;
      if(p.points>=cap&&!entries.some(n=>observedLevel(n)>p.rank))continue;
      participating.add(id);
      total+=runs+extra.length;
      const col=ids.indexOf(id);
      function advance(amount){
        p.points=Math.max(p.points,Math.min(cap,p.points+amount));
        while(p.rank<p.maxRank && caps[p.rank] && p.points>=caps[p.rank])p.rank++;
      }
      function calibrate(need,old){
        if(!Number.isSafeInteger(need)||need<=0||need>=10000000){aligned.delete(id);return;}
        // 仅用合理的 NEXT 读数校准，不跨越尚未开放的上限。
        const low=caps[p.rank-1]??0,high=caps[p.rank];
        const actual=high-need;
        const delta=actual-p.points;
        if(p.rank<p.maxRank && actual>=low && actual>=old && actual<=cap &&
           (aligned.has(id)?delta===0:Math.abs(delta)<=Math.min(300000,(high-low)*.25))){
          p.points=actual;aligned.add(id);checked++;
        }else aligned.delete(id);
      }
      let used=0;
      for(const n of entries){
        const row=Array.isArray(scores[n])&&scores[n].length===5?scores[n][col]:null;
        const [gain,need]=Array.isArray(row)?row:[];
        const valid=Number.isSafeInteger(gain)&&gain>0&&gain<=602000;
        const level=observedLevel(n);
        if(!valid&&!level)continue;
        let count=0;
        for(const [a,z] of intervals)count+=Math.max(0,Math.min(n,z)-Math.max(start,a)+1);
        if(count<=used)continue;
        if(count>used+1){advance((count-used-1)*perRun);aligned.delete(id);}
        used=count;
        const old=p.points;
        advance(valid?gain:perRun);
        if(valid){read++;measured.add(id);}
        if(level&&level>=p.rank&&level<=p.rank+1&&level<=p.maxRank+1&&Number.isSafeInteger(caps[level-1])){
          p.maxRank=Math.max(p.maxRank,level);
          cap=caps[p.maxRank-1];
          p.rank=level;
          p.points=Math.max(p.points,caps[level-1]);
          calibrated++;measured.add(id);aligned.delete(id);
          continue;
        }
        calibrate(valid?need:null,old);
      }
      if(used<runs){advance((runs-used)*perRun);aligned.delete(id);}
      // 补刷仍属于开放前的原编队，禁止把额外局数算进下一段或再乘茶壶。
      for(const job of extra){
        if(p.points>=cap)break;
        const gain=columns?job.rows?.[col]?.[0]:0;
        const valid=Number.isSafeInteger(gain)&&gain>0&&gain<=602000;
        const old=p.points;
        advance(valid?gain:(each.get(id)??0));
        if(valid){read++;measured.add(id);}
        calibrate(valid?job.rows[col][1]:null,old);
      }
      if(byEnd.get(last)?.some(r=>r.id===id&&r.level===p.maxRank+1)){
        p.points=cap;p.rank=p.maxRank;measured.add(id);
      }
    }
    // A confirmed cap applies exactly once, before gains from the next team.
    for(const [id,level] of milestones.get(last)??[]){
      const p=people.get(id), max=lookup(id)?.growth?.[level-1];
      if(!p||!ids.includes(id)||!Number.isSafeInteger(max)||level>p.maxRank)continue;
      p.points=max;p.rank=level;measured.add(id);aligned.delete(id);
      if(level===10)confirmedTen.add(id);
    }
    for(const prior of initial){
      const p=people.get(prior.id);
      if(p.rank>prior.rank)earned.push({prior,end:p.points,rank:p.rank});
    }
    openAt(last);
  }
  return {people,covered,read,checked,total,measured,participating,confirmedTen,earned,tea,calibrated};
}

// A fresh calculation on each changed history keeps resumed runs and refreshes idempotent.
function liveRewards(rec,history,receipts,lookup,quartzFor){
  const plan=rec.customRates?{...rec.plan,steps:rec.plan.steps.map((row,i)=>({...row,rotationRaw:rec.customRates[i]}))}:rec.plan;
  const allowed=new Set((plan.feeds??[]).map(f=>[f.id,f.level,f.afterRun].join('/')));
  const opened=new Map();
  for(const f of receipts){
    const key=[f.id,f.level,f.afterRun].join('/');
    if(rec.key&&f.plan===rec.key&&f.state==='done'&&allowed.has(key))opened.set(key,f);
  }
  const state=projectedAccount(rec.base,plan,history.intervals??[],[...opened.values()],lookup,
    history.scores,history.cuts,rec.config?.multiplier,history.extras,history.levels);
  const expected=new Set();
  for(const row of plan.steps){
    for(const event of row.milestones??[])if(event.levels.includes(10))expected.add(event.id);
  }
  const ten=new Set();
  let quartz=0;
  const sources=new Map();
  for(const {prior,end,rank} of state.earned){
    if(prior.rank<10&&rank>=10)ten.add(prior.id);
    const stones=quartzFor(lookup(prior.id),prior,end);
    if(!stones)continue;
    quartz+=stones;
    sources.set(prior.id,(sources.get(prior.id)??0)+stones);
  }
  return {...state,ten:[...ten],plannedTen:expected.size,quartz,sources,opened:[...opened.values()]};
}

function stageIndex(plan,next){
  let sum=0;
  return plan.steps.findIndex(row=>(sum+=row.runs)>=next);
}
function teaRange(plan,first,last){
  let pos=1,count=0;
  const spans=[];
  for(const step of plan.steps){
    if(pos>last)break;
    const start=Math.max(first,pos),end=Math.min(last,pos+step.runs-1);
    pos+=step.runs;
    if(step.tea!==true||start>end)continue;
    count+=end-start+1;
    const prev=spans.at(-1);
    if(prev&&prev[1]+1===start)prev[1]=end;
    else spans.push([start,end]);
  }
  return {count,spans};
}
function teaSummary(plan,first,last,allowed){
  const {count,spans}=teaRange(plan,first,last);
  if(!count)return allowed?'本次不用茶壶，出击前自动关。':'本次不用茶壶。';
  const formatSpan=([a,b])=>a===b?String(a):a+'–'+b;
  const when=spans.length<=6?spans.map(formatSpan).join('、'):
    spans.slice(0,4).map(formatSpan).join('、')+'、…、'+formatSpan(spans.at(-1));
  const range='第 '+when+' 局'+(spans.length>6?'（共 '+spans.length+' 段）':'');
  return '计划使用茶壶 '+fmt(count)+' 个 · '+range+
    (allowed?'自动开'+(count<last-first+1?'，其余局自动关。':'。'):'。请勾选「允许自动使用出击道具」。');
}
// 跨抓包重算只需本方案的站位、每局加点、开放时点，无需保留历次账号快照。
function replayPlan(rec){
  const steps=rec.plan.steps.map(({runs,members,supportIndex,rotationRaw,tea},i)=>
    ({runs,members,supportIndex,tea,rotationRaw:rec.customRates?.[i]??rotationRaw}));
  const feeds=(rec.plan.feeds??[]).map(({id,level,afterRun})=>({id,level,afterRun}));
  return {key:rec.key,profile:rec.profile,stamp:rec.stamp,plan:{steps,feeds},
    config:{quest:{ap:rec.config?.quest?.ap},multiplier:rec.config?.multiplier}};
}
async function archive(write,value,replayKey='') {
  const db=await new Promise((resolve,reject)=>{
    const req=indexedDB.open('bond-local-rotation',1);
    req.onupgradeneeded=()=>req.result.createObjectStore('rotation');
    req.onsuccess=()=>resolve(req.result);
    req.onerror=()=>reject(req.error);
  });
  try{
    return await new Promise((resolve,reject)=>{
      const tx=db.transaction('rotation',write?'readwrite':'readonly');
      const store=tx.objectStore('rotation');
      if(write&&value?.profile){
        const keep=new Set([...Object.keys(account?.rotation?.changes??{}),value.key]);
        const keys=store.getAllKeys();
        keys.onsuccess=()=>{
          for(const k of keys.result)if(typeof k==='string'&&k.startsWith('replay:')&&!keep.has(k.slice(7)))store.delete(k);
        };
        store.put(replayPlan(value),'replay:'+value.key);
      }
      const req=write?(value?store.put(value,'last'):store.clear()):store.get(replayKey?'replay:'+replayKey:'last');
      tx.oncomplete=()=>resolve(req.result);
      tx.onabort=()=>reject(tx.error);
      tx.onerror=()=>reject(tx.error);
    });
  }finally{db.close();}
}


const ui=id=>document.getElementById(id);
const text=(id,s)=>{ui(id).textContent=s;};
const show=(id,v)=>{ui(id).hidden=!v;};
const date=sec=>new Date(sec*1000).toLocaleString('zh-CN',{hour12:false,month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'});
const number=id=>Number(ui(id).value);
const newId=()=>Array.from(crypto.getRandomValues(new Uint8Array(12)),x=>x.toString(16).padStart(2,'0')).join('');
const offline='本机服务未连接。请重新打开羁绊手帐，在「上次周回」核对存档进度。';
let view=null, last=null, connected=false, job={}, processing=false, checking=false, loaded=false;
let paperReading=false, paper=null, manual=false, paperTimer=0, warning='', lastNotice='', lastFile='';
const sessions=new WeakMap();
const ready=archive(false).then(saved=>{last=saved;}).catch(()=>{});
function stale(value){
  if(!view||!result||visiblePlan()!==view.rec.plan)return;
  view.stale=value;
  refreshRange();
  banner();
  if(!value&&!view.key&&!view.sending)view.registering=register(view);
}
const baselines=new WeakMap();
const report=(msg,error=false)=>{
  text('rot-status',msg);
  ui('rot-status').classList.toggle('err',error);
};
const paperMsg=(s,flag=false)=>{
  text('paper-text',s);
  ui('paper-text').classList.toggle('err',flag);
};
async function call(op,body={},limit=9000){
  const timeout=new AbortController();
  const timer=setTimeout(()=>timeout.abort(),limit);
  try {
    const res=await fetch('/api/rotation',{method:'POST',credentials:'omit',cache:'no-store',
      redirect:'error',referrerPolicy:'no-referrer',signal:timeout.signal,
      headers:{'Content-Type':'application/json','X-Plan-Key':pair},body:JSON.stringify({op,...body})});
    const data=await res.json();
    if(res.status===410&&data?.closed===true){
      sessionStorage.removeItem('desk-token');
      loaded=false;
      document.title='羁绊手帐已切换';
      const msg=document.createElement('p');
      msg.textContent='已切换到另一份羁绊手帐。请关闭本窗口，前往新窗口继续。';
      if(!document.getElementById('desk-switched')){
        msg.id='desk-switched';
        for(const child of document.body.children)child.hidden=true;
        document.body.prepend(msg);
      }
      window.close();
      throw new Error(offline);
    }
    if(res.status===403)throw new Error(offline);
    if(!res.ok)throw new Error(data?.error||'本地周回连接没有通过核验，请重新打开规划器。');
    return data;
  }catch(e){if(op==='ensure-bbc'&&e.name==='AbortError')throw new Error('等待 BBC 超时，未启动周回。请核对 BBC 的首次提示和设备后重试。');if(e.name==='AbortError'||e instanceof TypeError)throw new Error(offline);throw e;}
  finally{clearTimeout(timer);}
}
function saveAccountLabel(){
  const m=account?.rotation;
  if(!m||accountDemo)return;
  const txt=['抓包 '+fmtTime(m.stamp),fmt(account.servants.length)+' 位从者',fmt(account.inventory.length)+' 种羁绊礼装',
    pendingLanterns().length+' 位梦火未满'];
  if(m.estimate)txt.push('估算更新 '+fmtTime(m.estimateAt||m.updated||m.stamp)+' · 可直接重新规划');
  text('import-status',txt.join(' · '));
}
function updateAccount(){
  saveAccountLabel();
  renderLanternSettings();
  renderSlots();
  renderExclusions(true);
  updateRunButton();
  savePlannerCache(false);
}
function applyVerified(events){
  let changed=false;
  if(!account?.rotation)return false;
  const m=account.rotation,used=new Set();
  for(const e of events??[]){
    if(e.state!=='done'||!Number.isSafeInteger(e.stamp)||e.stamp<=m.stamp)continue;
    used.add(e.id+'/'+e.level);
    m.estimateAt=Math.max(m.estimateAt||0,e.stamp);
    const p=account.servants.find(x=>x.id===e.id);
    if(p&&p.maxRank<e.level){
      p.maxRank=e.level;
      const min=personInfo.get(e.id)?.growth[e.level-2];
      if(min!=null){p.points=Math.max(min,p.points);p.rank=Math.max(p.rank,e.level-1);}
      changed=true;
    }
  }
  if(used.size>(m.usedLanterns||0)){m.usedLanterns=used.size;changed=true;}
  if(changed)m.estimate=true;
  return changed;
}
function signature(parsed){
  return parsed.servants.map(r=>r.id+'-'+r.points+'-'+r.maxRank).sort().join(',');
}
let desk=null,choosing=false,manualGate=false,seenFile='',deferNotice=false,autoDevice=true;
const fmtTime=(ts)=>new Date(ts*1000).toLocaleString('zh-CN',{hour12:false,year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit'});
// 目录里的最新抓包与规划实际使用的底档可能不同。查询只补充显示信息。
let folderSource=null,sourceQuery=null;
function sourceName(s){
  return typeof s==='string'?s.split(/[\\/]/).pop().replace(/[\x00-\x1f\u202a-\u202e\u2066-\u2069]/g,''):'';
}
function estimateTime(m){
  if(!m?.estimate)return 0;
  const at=Math.floor(m.estimateAt||m.updated||0);
  return at>0&&at<1e11?at:0;
}
function sourceInfo(m,dir){
  if(!m?.stamp)return null;
  const newer=dir?.latestStamp>m.stamp;
  const at=estimateTime(m);
  const files=[];
  if(m.estimate){
    for(const id of new Set([m.fromKey,...Object.keys(m.changes??{})])){
      if(typeof id==='string'&&/^[0-9a-f]{24}$/.test(id))files.push(id+'.json');
    }
    if(m.usedLanterns)files.push('梦火开放回执');
  }
  const kind=m.captureSource==='history'?'历史抓包':m.manual?'手动抓包':'原始抓包';
  return {
    capture:fmtTime(newer?dir.latestStamp:m.stamp),
    estimate:at?fmtTime(at):m.estimate?'时间未知':m.previousEstimateAt?fmtTime(m.previousEstimateAt)+'（未使用）':'暂无估算',
    mode:kind+(m.estimate?' + 周回估算':''),
    file:sourceName(m.captureName)||(!m.manual&&sourceName(dir?.captureName))||'缓存抓包（未记录文件名）',
    records:files.join('\n'),
    notice:[newer?'当前抓包时间 '+fmtTime(m.stamp)+'，尚未使用更新的抓包 '+sourceName(dir.latestName):'',
      m.captureNotice].filter(Boolean).join(' · ')
  };
}
function renderSource(){
  const m=accountDemo?null:account?.rotation;
  const info=sourceInfo(m,folderSource?.owner===m?folderSource:null);
  show('paper-source',!!info);
  if(!info)return;
  for(const k of ['capture','estimate','mode','file','records'])text('source-'+k,info[k]);
  text('source-newer',info.notice);
  show('source-newer',!!info.notice);
  show('source-details',!!info.records);
}
function rememberSource(m,data){
  sourceQuery=null;
  folderSource=data?{...data,owner:m}:null;
  // 老版自动导入未保存文件名。仅补充同账号、同次登录的名称，不覆盖手选文件。
  if(!m.manual&&!m.captureName&&data?.captureName){
    m.captureName=sourceName(data.captureName);
    savePlannerCache(false);
  }
  renderSource();
}
async function lookupSource(m){
  if(!m?.profile||!desk?.items.folder.ok||accountDemo||sourceQuery?.owner===m)return;
  const query=sourceQuery={owner:m};
  try{
    const data=await call('folder-source',{profile:m.profile,stamp:m.stamp},30000);
    if(query===sourceQuery&&account?.rotation===m&&!accountDemo)rememberSource(m,data);
  }catch{
    // 目录或连接异常由同步状态栏提示，不能影响周回和现有账号。
  }finally{if(query===sourceQuery)sourceQuery=null;}
}
let stockKey=null;
let manualPref=false,bbcPref=null;
function syncAppleHint(kind){
  const i=['gold','silver','blue','copper'].indexOf(kind);
  if(i<0)return;
  bbcPref=String(i);
  if(!manualPref)ui('rot-pref').value=bbcPref;
}
let stockSource='',previousApples=[],manualAp=false,manualApJob='',postClaimKey='';
function applyApProgress(s){
  // 启动回执不代表已出击。核验阶段暂停再继续时仍需保留玩家输入的 0 AP。
  if(manualApJob&&manualApJob===s.job&&s.supply?.progressed){
    manualAp=false;
    manualApJob='';
    postClaimKey='';
    stockKey=null;
  }
}
function remainingAp(m,max,now=Math.floor(Date.now()/1000)){
  const ap=m?.apBalance;
  if(ap)return ap.maximum===max&&Number.isSafeInteger(ap.balance)&&ap.balance>=0&&ap.balance<=9999
    ?ap.balance:null;
  // 一旦有结算或补给变化，不能再把登录时的回满时刻套在已消耗的 AP 上。
  if(!m||m.estimate||m.captureNotice||Object.keys(m.changes??{}).length)return null;
  const at=m.resources?.actRecoverAt;
  if(!Number.isSafeInteger(at)||!Number.isSafeInteger(m.stamp)||m.stamp<=1400000000||
      m.stamp>now+600||!Number.isSafeInteger(max)||max<1||max>999||max!==m.resources.max||
      at<=1400000000||at>=4102444800||at>m.stamp+max*300+600)return null;
  return Math.max(0,max-Math.ceil(Math.max(0,at-Math.max(now,m.stamp))/300));
}
function currentStock(m){
  // 永远以原始抓包为基准。每个方案只取一份最新累计，不把轮询结果反复相加。
  const base=m?.resources;
  if(!base)return null;
  const count=x=>Number.isSafeInteger(x)&&x>=0?x:0;
  const used={apples:[0,0,0,0],observed:[0,0,0,0],earned:0,spent:0,unknown:0,tea:0,ap:0,runs:0,levels:0};
  const cards=new Set();
  for(const row of Object.values(m.changes??{})){
    for(const k of ['earned','spent','unknown','tea','ap','runs','levels'])used[k]+=count(row[k]);
    for(const i of [0,1,2,3]){
      used.apples[i]+=count(row.apples?.[i]);
      used.observed[i]+=count(row.observed?.[i]);
    }
    for(const id of row.cards??[])cards.add(id);
  }
  used.cards=cards.size;
  used.lanterns=count(m.usedLanterns);
  const end=(n,delta)=>n==null?null:Math.max(0,n+delta);
  const quartz=end(base.quartz,used.earned-used.spent);
  const apples=base.apples.map((n,i)=>end(n,-used.apples[i]));
  const lanterns=end(base.lanterns,-used.lanterns);
  // 预计获得的羁绊奖励有可能还没领取，补给预算仅参考最近实有数扣减已知碎石。
  const available=end(base.quartz,-used.spent);
  const split=!used.spent&&!used.earned;
  return {...base,quartz,available,apples,lanterns,used,free:split?base.free:null,paid:split?base.paid:null};
}
function snapshotNewer(candidate,current){
  if(!candidate||candidate.profile!==current?.profile)return false;
  return candidate.stamp>current.stamp||(candidate.stamp===current.stamp&&
    ((candidate.updated||0)>(current.updated||0)||((candidate.updated||0)===(current.updated||0)&&
    (candidate.estimateAt||0)>(current.estimateAt||0))));
}
function stockLabel(m,s=currentStock(m)) {
  if(!s)return '';
  const count=v=>v==null?'—':fmt(v);
  const split=s.free!=null&&s.paid!=null?'（免费 '+count(s.free)+'，付费 '+count(s.paid)+'）':'';
  return '抓包时间 '+fmtTime(m.stamp)+(m.estimate?' · 估算更新 '+fmtTime(m.estimateAt||m.updated||m.stamp):'')+
    ' · 御主 Lv.'+count(s.level)+' · AP 上限 '+count(s.max)+
    ' · 圣晶石 '+count(s.quartz)+split+' · '+s.apples.map((n,i)=>['金','银','青铜','赤铜'][i]+' '+count(n)).join(' / ')+
    ' · 梦火 '+count(s.lanterns);
}
function fillStock(reset=false){
  const m=accountDemo?null:account?.rotation;
  const s=currentStock(m);
  const source=JSON.stringify([m?.profile,m?.stamp]);
  const key=JSON.stringify([source,s,m?.estimateAt,m?.updated,m?.apBalance,remainingAp(m,s?.max)]);
  if(!reset&&key===stockKey)return;
  const fresh=reset||source!==stockSource;
  stockKey=key;stockSource=source;
  const label=stockLabel(m,s);
  text('paper-stock',label);show('paper-stock',!!label);
  text('rot-stock-info',label||'尚无登录库存，请手动填写预算参数。');
  show('rot-stock-reset',!!s);
  if(s&&globalThis.BDShelf){
    const model={...m,resources:s};
    BDShelf.stock(ui('paper-stock'),model,label);
    BDShelf.stock(ui('rot-stock-info'),model,label);
  }
  for(let i=0;i<4;i++){
    const input=ui('rot-stock'+i);
    if(fresh||String(input.value)===String(previousApples[i]??''))input.value=s?.apples[i]??'';
  }
  previousApples=s?.apples??[];
  if(fresh){
    manualPref=false;
    if(bbcPref!==null)ui('rot-pref').value=bbcPref;
    manualAp=false;
    manualApJob='';
    postClaimKey='';
    ui('rot-apmax').value=s?.max??m?.apBalance?.maximum??150;
    ui('rot-stone').checked=false;
    show('rot-stone-options',false);
  }
  if(!manualAp)ui('rot-apnow').value=remainingAp(m,Number(ui('rot-apmax').value))??0;
}
function renderAccount(){
  fillStock();
  renderSource();
  globalThis.emberUI?.syncRoster();
  const m=account?.rotation;
  text('paper-badge',accountDemo?'示例账号':!account?'尚未导入':m?.estimate?(m.scoreNote?'结算已同步':'按结算推算'):m?.manual?'手动导入':'已同步');
  ui('paper-badge').classList.toggle('active',!!account&&!accountDemo);
  if(account&&!accountDemo)saveAccountLabel();
}
function pathView(){
  if(!desk)return;
  text('desk-build',desk.build?' · 构建 '+desk.build:'');
  const {maa,adb,folder}=desk.items;
  const enabled=folder.ok&&ui('paper-auto').checked;
  ui('desk-dot').classList.toggle('on',enabled);
  text('folder-name',folder.ok?'同步目录 · '+folder.label:folder.label?'目录不可用':'未设置同步目录');
  text('choose-folder',folder.ok?'更换目录':'选择目录');
  text('settings-folder',folder.ok?folder.label:'未设置');
  const {bbc,resources}=desk.items;
  const statusSteps={bbc:bbc.ok,resources:resources.ok&&!!desk.comm,adb:adb.ok};
  for(const [key,done] of Object.entries(statusSteps))ui('step-'+key).classList.toggle('done',done);
  text('settings-bbc',bbc.ok?('已找到 '+bbc.label+(desk.bbcVersion?' · BBC '+desk.bbcVersion:'')):'选择含 dist 与 assets 的 BBchannel。请先解压完整包，再覆盖更新。');
  text('settings-maa',desk.resourceError||(resources.ok?('已关联 '+resources.label+' · '+(desk.comm||'待匹配通信组件')+' · '+(desk.ocr?'含文字识别':'缺少文字识别')):'独立 BBC 可直接获取资源，无需启动 MaaFgo。已有 MXU 可选目录。'));
  text('bbc-title',desk.bbcVersion?'BBC '+desk.bbcVersion+' · 助战联动':'BBC 助战联动');
  text('bbc-note',desk.bbcError||(maa.ok?'一键周回会自动启动助战版，使用原脚本和设置。需要提前配置时可手动启动。':'支持指定的 BBC 3.90 和 3.96 x64。需先关联 BBC 和识别资源。'));
  text('settings-adb',adb.ok?(adb.auto?'已自动识别模拟器自带的 ADB':'已关联 adb.exe'):'打开 MuMu 或雷电后点「检查连接」，也可手动选择 adb.exe。');
  if(autoDevice&&desk.device)ui('rot-device').value=desk.device.serial||'';
  text('device-note',desk.device?.note||'国服 · 1280 × 720 横屏');
  ui('remove-folder').disabled=!folder.label;
  const next=!bbc.ok?'请先选择 BBC 目录':!resources.ok?'请选择或获取识别资源':!desk.comm?'请检查 BBC 和通信组件':!adb.ok?'请启动模拟器或指定 ADB':desk.ocr?'文件已就绪，请检查实际连接':'文件已就绪，自动梦火另需文字识别组件';
  text('desk-health',next);
  kitView(desk.installer);
  if(!folder.ok&&!account)paperMsg('选定目录后，自动读取新生成的 toplogin 文件。手帐仅在本机解析文件，不直接采集游戏流量。');
  renderAccount();
}
function setAuto(value){
  ui('paper-auto').checked=value;
  localStorage.setItem('bond-rotation-paper',value?'on':'off');
  manual=!value;
  seenFile='';
  pathView();
}
function recentEnough(m,snap){
  // 抓包与抓包比时间。之后产生的本地估算不能挡住一份较新的真实快照。
  return m?.profile===snap.profile&&m.stamp>=snap.stamp;
}
// 以登录时点为分界。只重放能确认在其后发生的结算、补刷和实际/估算补给。
// 同秒无法可靠排序，优先保留抓包值并提示；不从累计总数猜测本次增量。
function sinceCapture(h,stamp,earlierPlan=Infinity){
  const intervals=[],extras={},cuts=[],supply={fruit:{},observed:{},stones:0,unknown:0};
  let gap=false,appleGap=false,modified=0,supplyModified=0,firstRun=Infinity,firstExtra=Infinity;
  function after(at){
    if(!Number.isSafeInteger(at)||at===stamp){gap=true;return false;}
    return at>stamp;
  }
  const recorded=h.intervals??[];
  let dated=0,idx=0;
  // 整数键按局号递增，避免按没有逐局时间的旧区间逐局展开。
  for(const [key,at] of Object.entries(h.settledAt??{})){
    const n=Number(key);
    if(!Number.isSafeInteger(n)||n<1)continue;
    while(idx<recorded.length&&recorded[idx][1]<n)idx++;
    if(idx===recorded.length||n<recorded[idx][0])continue;
    dated++;
    if(!after(at))continue;
    firstRun=Math.min(firstRun,at);
    const prev=intervals.at(-1);
    if(prev&&prev[1]+1===n)prev[1]=n;else intervals.push([n,n]);
    modified=Math.max(modified,at);
  }
  if(dated!==recorded.reduce((sum,[a,b])=>sum+b-a+1,0))gap=true;
  for(const [n,rows] of Object.entries(h.extras??{})){
    for(const row of rows)if(after(row.stamp)){
      (extras[n]??=[]).push(row);
      firstExtra=Math.min(firstExtra,row.stamp);
      modified=Math.max(modified,row.stamp);
    }
  }
  for(const cut of h.cuts??[])if(intervals.some(([a,b])=>a<=cut.after&&cut.after<=b))cuts.push(cut);
  const logged={};
  for(const [at,delta] of h.supplyEvents??[]){
    const keep=after(at);
    // 估算时间是结算时间。首局可能在重登抓包前已经吃过苹果，只回放确定在抓包后的部分。
    // 旧回执没有上次结算时间，仅用严格早于补给事件的普通结算作依据（补刷先写结算再记账）。
    const lower=delta.estimatedAfter;
    const canEstimate=earlierPlan<at||(lower==null?firstRun<at:
      Number.isSafeInteger(lower)&&lower>stamp&&lower<=at);
    for(const k of ['gold','silver','blue','copper']){
      const all=delta.fruit?.[k]??0,observed=delta.observed?.[k]??0;
      logged[k]=(logged[k]??0)+all;
      if(!keep)continue;
      const ambiguous=all>observed&&!canEstimate;
      appleGap||=ambiguous;
      supply.fruit[k]=(supply.fruit[k]??0)+(ambiguous?observed:all);
      supply.observed[k]=(supply.observed[k]??0)+observed;
    }
    for(const k of ['stones','unknown']){
      logged[k]=(logged[k]??0)+(delta[k]??0);
      if(keep)supply[k]+=delta[k]??0;
    }
    if(keep)supplyModified=Math.max(supplyModified,at);
  }
  const prior=h.supply??{};
  for(const [k,n] of Object.entries({...prior.fruit,stones:prior.stones,unknown:prior.unknown})){
    if(n>(logged[k]??0))gap=true;
  }
  if(!gap&&!appleGap&&!prior.pending&&!prior.unknown){
    supply.maximum=prior.maximum;supply.balance=prior.balance;
  }
  const trainingLevels={};
  let trainingModified=0;
  for(const [id,r] of Object.entries(h.trainingLevels??{})){
    if(Number.isSafeInteger(r?.stamp)&&r.stamp>stamp&&Number.isInteger(r.level)&&r.level>0&&r.level<=120){
      trainingLevels[id]=r;
      trainingModified=Math.max(trainingModified,r.stamp);
    }
  }
  return {intervals,extras,cuts,modified,supply,supplyModified,trainingLevels,trainingModified,scores:h.scores,levels:h.levels,gap,appleGap,
    firstSettlement:Math.min(firstRun,firstExtra)};
}

async function carryForward(parsed,previous,receipts,latest,load){
  const m=parsed.rotation;
  if(!m.profile||previous?.profile!==m.profile||m.stamp<=previous.stamp)return;
  const plans=new Set(Object.keys(previous.changes??{}));
  if(latest?.key&&latest.profile===m.profile&&latest.stamp===previous.stamp)plans.add(latest.key);
  let count=0,gap=false,appleGap=false,firstSettlement=Infinity;
  const verified=receipts.filter(r=>r.state==='done'&&r.stamp>m.stamp);
  for(const key of plans){
    const until=previous.changes?.[key]?.until??previous.estimateAt;
    if(key!==latest?.key&&until&&until<m.stamp)continue;
    const {rec,history:h}=await load(key);
    if(!h||!rec||rec.key!==key||rec.profile!==m.profile||!(rec.stamp<=previous.stamp)){
      if(!until||until>=m.stamp)gap=true;
      continue;
    }
    const end=Math.max(h.modified||0,h.supplyModified||0,h.trainingModified||0,h.supplyEvents?.at(-1)?.[0]||0);
    if(end<m.stamp){
      if(until>=m.stamp&&!end)gap=true;
      continue;
    }
    const tail=sinceCapture(h,m.stamp,firstSettlement);
    firstSettlement=Math.min(firstSettlement,tail.firstSettlement);
    gap||=tail.gap;
    appleGap||=tail.appleGap;
    if(!tail.modified&&!tail.supplyModified&&!tail.trainingModified)continue;
    applyTrainingLevels(parsed.servants,tail,m.stamp);
    const state=liveRewards({...rec,base:parsed.servants},tail,verified,personInfo.get.bind(personInfo),engine.bondQuartz);
    for(const p of parsed.servants){
      const q=state.people.get(p.id);
      if(q){p.points=q.points;p.rank=q.rank;p.maxRank=q.maxRank;}
    }
    count+=state.covered;
    writeProjection(m,rec,tail,state);
  }
  if(m.estimate)m.scoreNote='已按新抓包校准，保留其后结算 '+count+' 局和已记录的补给。';
  gap||=receipts.some(r=>r.state==='done'&&r.stamp===m.stamp);
  if(gap||appleGap){
    m.captureNotice=(gap?'部分记录与抓包同秒或缺少时间，已按抓包值处理未能区分的部分。':'')+
      (appleGap?'跨抓包的首局可能已补给，未重复扣减该局估算的苹果。':'')+
      (gap?'请核对羁绊、库存和当前 AP。':'请核对苹果库存并填写当前 AP。');
    m.apBalance=null;
  }
}

async function confirmImport(parsed,snap,source){
  if(job.busy||worker||processing||choosing)return false;
  if(!parsed?.servants?.length)throw new Error('没有可用的从者和羁绊数据，已保留当前进度。');
  const m=account?.rotation;
  const changedAccount=!!(account&&!accountDemo&&(!m?.profile||m.profile!==snap.profile));
  const explicit=source!=='watch';
  if(changedAccount&&!explicit){
    text('paper-badge','待切换');
    paperMsg('检测到其他账号。已保留现有数据，可在「历史数据」中手动切换。',true);return false;
  }
  if(!explicit&&recentEnough(m,snap))return false;
  if(m?.profile&&m.profile===snap.profile&&m.stamp===snap.stamp&&m.estimate){
    paperMsg('这份抓包已载入，保留之后的周回估算。可直接重新规划。');return false;
  }
  if(explicit&&recentEnough(m,snap)&&source==='latest'){
    paperMsg('已使用较新的进度。如需回看较早的数据，请打开「历史数据」。');return false;
  }
  const back=recentEnough(m,snap)&&source!=='latest';
  if(explicit&&(back||changedAccount||result)&&!confirm(
    (changedAccount?'即将切换账号。':back?'所选数据早于或等于当前进度。':'当前方案会保留为参考。')+
    '原始文件和已记录的局数会保留。确定载入并重新规划吗？'))return false;
  if(job.busy||processing||worker)return false;
  const pinned=source==='history'||source==='file';
  const previousEstimateAt=m?.profile&&m.profile===snap.profile?estimateTime(m)||m.previousEstimateAt||0:0;
  parsed.rotation={profile:snap.profile,stamp:snap.stamp,estimate:false,updated:0,manual:pinned,
    captureName:sourceName(snap.captureName),captureSource:source,previousEstimateAt,
    resources:snap.stock??engine.readResources(snap.resources)};
  const before=m?.updated,latest=last;
  await carryForward(parsed,m,snap.verified??[],latest,async key=>{
    const rec=key===latest?.key?latest:await archive(false,null,key);
    const response=await call('state',{key});
    if(response.busy)throw new Error('仍在周回，结束后自动校准新抓包。');
    return {rec,history:response.history};
  });
  if(job.busy||processing||worker||account?.rotation!==m||before!==m?.updated||last!==latest)
    throw new Error('进度发生变化，已保留当前账号，稍后请重新同步。');
  folderSource=sourceQuery=null;
  acceptAccount(parsed);
  if(pinned)setAuto(false);
  paper={profile:snap.profile,stamp:snap.stamp,verified:snap.verified??[]};
  applyVerified(paper.verified);
  updateAccount();
  renderAccount();
  if(pinned)void lookupSource(account.rotation);
  paperMsg(pinned?'已手动载入，自动同步已暂停。':'');
  banner();
  return true;
}
async function importLocal(file){
  if(!file||job.busy||processing||worker||paperReading||manualGate)return;
  manualGate=true;
  try{
    if(!file.size||file.size>48*1024*1024)throw new Error('请选择 48 MB 以内的登录数据。');
    const meta={};
    const parsed=engine.readCaptureText(await file.text(),catalog,meta);
    const hasTime=Number.isSafeInteger(meta.stamp)&&meta.stamp>1400000000&&meta.stamp*1000<Date.now()+600000;
    const stamp=hasTime?meta.stamp:Math.floor((file.lastModified||Date.now())/1000);
    const ok=/^[0-9]{1,32}$/.test(meta.owner)&&Number(meta.owner)>0;
    const hash=ok?await crypto.subtle.digest('SHA-256',new TextEncoder().encode('CN-fgo-rotation-v1/'+meta.owner)):null;
    const profile=hash?Array.from(new Uint8Array(hash).slice(0,12),x=>x.toString(16).padStart(2,'0')).join(''):'';
    const verified=profile?await call('receipts',{profile}):[];
    await confirmImport(parsed,{profile,stamp,verified,stock:meta.resources,captureName:file.name},'file');
  }catch(e){paperMsg(e.message||'无法解析所选文件。',true);}
  finally{manualGate=false;}
}
async function readPaper(force=false,selected=''){
  if(!connected||manualGate||paperReading||choosing||!loaded)return;
  if(force&&(worker||job.busy||processing)){paperMsg('请等待当前任务结束。',true);return;}
  paperReading=true;
  try{
    if(!desk){desk=await call('settings');pathView();}
    const m=account?.rotation;
    if(m?.profile){
      const receipts=await call('receipts',{profile:m.profile});
      paper={profile:m.profile,stamp:m.stamp,verified:receipts};
      if(applyVerified(receipts)){updateAccount();renderAccount();}
    }
    if(!desk.items.folder.ok&&!selected){
      if(force)paperMsg('请先选择存放 toplogin 文件的目录，或直接选择文件。');
      return;
    }
    if(!force&&(!ui('paper-auto').checked||accountDemo||job.busy||worker||processing)){
      void lookupSource(m);
      return;
    }
    const snap=await call('folder-state',{file:selected});
    if(m&&account?.rotation===m&&!selected&&!accountDemo){
      if(!snap||snap.profile===m.profile){
        rememberSource(m,snap?{latestStamp:snap.stamp,latestName:snap.captureName,
          captureName:snap.stamp===m.stamp?snap.captureName:''}:null);
      }else void lookupSource(m);
    }
    if(!snap){paperMsg('未发现 toplogin 文件。已检查所选目录、CN、results 和 results/CN。请确认抓包工具已保存国服登录结果（JSON 或 TXT）。现有账号已保留。');return;}
    const needCopies=account?.inventory.some(item=>!Array.isArray(item.counts));
    if(m?.profile===snap.profile&&m.stamp===snap.stamp&&(needCopies||account.servants.some(p=>p.trainingCard===undefined))){
      const fresh=await call('folder-state',{file:selected,full:true});
      if(fresh?.profile===m.profile&&fresh.stamp===m.stamp&&account.rotation===m){
        const parsed=engine.readCapture(fresh.data,catalog);
        const cards=new Map(parsed.servants.map(p=>[p.id,p.trainingCard]));
        for(const p of account.servants){
          const card=cards.get(p.id)??null;
          if(card&&p.trainingCard?.level>card.level)card.level=p.trainingCard.level;
          p.trainingCard=card;
        }
        if(needCopies){
          account.inventory=parsed.inventory;
          account.ownedCEIds=parsed.ownedCEIds;
          for(const id of importedCardIds())supplementedCEs.delete(`${id}:1`);
          renderCEPool();updateRunButton();syncResultStaleState();
        }
        savePlannerCache(false);renderAccount();
      }
    }
    if(m?.profile===snap.profile&&m.stamp===snap.stamp&&(m.resources?.lanterns==null||m.resources?.actRecoverAt==null)){
      const stock=engine.readResources(snap.resources);
      const missing=['lanterns','actRecoverAt'].filter(k=>m.resources?.[k]==null&&stock?.[k]!=null);
      if(stock&&(!m.resources||missing.length)){
        m.resources=m.resources?{...m.resources,...Object.fromEntries(missing.map(k=>[k,stock[k]]))}:stock;
        savePlannerCache(false);
        renderAccount();
        refreshRange();
      }
    }
    if(!force&&recentEnough(m,snap)){
      renderAccount();
      paperMsg('');
      return;
    }
    const key=snap.profile+'-'+snap.stamp;
    if(!force&&seenFile===key)return;
    const full=await call('folder-state',{file:selected,full:true});
    if(!full||full.profile!==snap.profile||full.stamp!==snap.stamp||job.busy||processing||worker)return;
    const parsed=engine.readCapture(full.data,catalog);
    const ok=await confirmImport(parsed,full,selected?'history':force?'latest':'watch');
    if(ok||!force)seenFile=key;
  }catch(e){paperMsg(e.message,true);}
  finally{paperReading=false;}
}
async function choose(which,clear=false,historyMode=false){
  if(choosing||job.busy||processing||worker)return;
  choosing=true;
  text('desk-error','请在系统窗口中选择位置。');
  try{
    const before=desk?.items?.folder?.label;
    const pick=await call('choose',{which,clear},240000);
    if(which==='archive'&&!pick.cancelled){
      text('desk-error','');
      kitView(pick.installer);refreshRange();
      return;
    }
    if(!pick.cancelled){
      if(which==='folder')folderSource=sourceQuery=null;
      clearLink();
      desk=await call('settings',{},20000);
    }else desk={...(desk||pick),cancelled:true};
    text('desk-error','');
    if(desk.cancelled){
      if(which==='folder'&&!desk.items.folder.ok)setAuto(false);
      pathView();
      return;
    }
    if(which==='folder'){
      if(clear||!desk.items.folder.ok){setAuto(false);paperMsg('未连接同步目录。仍可手动选择登录数据。');}
      else if(historyMode)setAuto(false);
      else if(!before||before!==desk.items.folder.label||!ui('paper-auto').checked)setAuto(true);
      seenFile='';
    }
    pathView();
  }catch(e){paperMsg(e.message,true);text('desk-error',e.message);}
  finally{choosing=false;}
  if(which==='folder'&&!clear&&!historyMode)await readPaper();
}
async function fileList(){
  const area=ui('desk-files');
  area.replaceChildren();
  try{
    const rows=await call('folder-files');
    if(!rows.length)area.append(element('p','未发现登录数据。可选择 PaperMoon 根目录、results 或 CN 文件夹，也可手动选档。','note'));
    rows.forEach((entry,i)=>{
      const b=element('button',fmtTime(entry.date));
      b.type='button';
      b.append(element('span',i===0?'最新文件':'文件 '+(i+1)));
      b.onclick=()=>{ui('desk-picker').close();readPaper(true,entry.key);};
      area.append(b);
    });
  }catch(e){area.textContent=e.message;}
}
let kitTimer=0,linkChecking=false;
function clearLink(){
  text('link-message','');
  ui('link-report').hidden=true;
}
function kitView(state){
  if(!state)return;
  if(desk)desk.installer=state;
  clearTimeout(kitTimer);
  const busy=!!state.busy;
  for(const id of ['select-archive','select-bbc','select-maa','select-adb','install-kit'])ui(id).disabled=busy;
  ui('launch-bbc').disabled=busy||!desk?.items.maa.ok;
  ui('kit-progress').hidden=!busy;
  ui('kit-bar').value=state.percent;
  text('kit-message',state.msg+(busy?' · '+state.percent+'%':''));
  ui('kit-message').dataset.error=String(!!state.error);
  if(busy)kitTimer=setTimeout(async()=>{
    try{
      const s=await call('install-state');
      kitView(s);
      if(!s.busy){
        clearLink();
        desk=await call('settings',{},20000);
        pathView();refreshRange();
      }
    }catch(e){text('desk-error',e.message);}
  },850);
}
async function checkLink(save=false){
  if(linkChecking)return;
  linkChecking=true;
  clearLink();
  text('link-message','正在核对设备与识别图片，并实测游戏截图…');
  ui('check-link').disabled=ui('export-check').disabled=true;
  try{
    const auto=ui('auto-device').checked;
    const serial=auto?'':ui('settings-device').value.trim();
    if(!auto&&!serial)throw new Error('请填写本机地址或启用自动识别。');
    desk=await call('settings',{},20000);
    pathView();
    const result=await call('diagnose',{serial},75000);
    if(result.ok&&auto){
      const dev=await call('detect-device',{},32000);
      if(dev.serial){
        desk.device=dev;
        ui('settings-device').value=dev.serial;
        text('device-note',dev.note);
      }
    }
    text('desk-health',result.ok?'联动检查通过':'还有项目需要处理');
    ui('link-message').dataset.error=String(!result.ok);
    text('link-message',result.note);
    text('link-report',result.report.trim());
    ui('link-report').hidden=false;
    if(save){
      const url=URL.createObjectURL(new Blob(['\uFEFF',result.report],{type:'text/plain;charset=utf-8'}));
      const link=document.createElement('a');
      link.href=url;
      link.download='BondDesk-连接诊断.txt';
      document.body.appendChild(link);link.click();link.remove();
      setTimeout(()=>URL.revokeObjectURL(url),30000);
    }
    refreshRange();
  }catch(e){text('link-message',e.message);ui('link-message').dataset.error='true';}
  finally{linkChecking=false;ui('check-link').disabled=ui('export-check').disabled=false;}
}
// A single backend monotonic clock survives tab switches, background timer
// throttling and page reloads. The UI interpolates only between responses.
let widgetState=null, widgetPrefs=null, widgetSaving=false, widgetAnchor=0, widgetTimer=0;
let foldedJob='', widgetRewardTick='';
let waitingForSettlement=false;
async function watchHiddenSettlement(){
  // A minimized Edge window may throttle setInterval for over a minute.
  // Wake it on a new settlement without asking BBC or the device for data.
  const w=widgetState;
  if(waitingForSettlement||!document.hidden||!w||!connected||w.resumeRequest||
     (!w.running&&(!w.visible||!w.canResume)))return;
  waitingForSettlement=true;
  try{
    const reply=await call('widget-wait',{job:w.job,completed:w.completed,dataRevision:w.dataRevision,resumeOnly:!w.running},14000);
    waitingForSettlement=false;
    if(reply.changed)await poll();
    else void watchHiddenSettlement();
  }catch{waitingForSettlement=false;setTimeout(watchHiddenSettlement,2000);}
}
function clockString(ms){
  const seconds=Math.max(0,Math.floor(ms/1000));
  return [Math.floor(seconds/3600),Math.floor(seconds/60)%60,seconds%60]
    .map(n=>String(n).padStart(2,'0')).join(':');
}
function drawClock(){
  clearTimeout(widgetTimer);
  const w=widgetState, live=w?.running&&connected;
  const ms=(w?.elapsedMs||0)+(live?performance.now()-widgetAnchor:0);
  const label=clockString(ms);
  const elapsed=w?.job&&w.key===view?.key?label:'00:00:00';
  if(ui('rot-elapsed').textContent!==elapsed)text('rot-elapsed',elapsed);
  const monitor=!!(live&&w.key===view?.key&&w.module);
  show('rot-timing',monitor);
  show('rot-watch-warning',monitor&&!!w.warning);
  if(monitor){
    const delta=Math.max(0,Math.floor((ms-w.elapsedMs)/1000));
    const parts=[w.module,'本局 '+clockString((w.roundSeconds+delta)*1000),'本次实刷 '+w.sessionRuns+' 局'];
    if(w.average)parts.push('平均 '+clockString(w.average*1000));
    if(w.eta>delta){
      const end=new Date(Date.now()+(w.eta-delta)*1000);
      const same=end.toDateString()===new Date().toDateString();
      const label=end.toLocaleTimeString('zh-CN',{hour12:false,hour:'2-digit',minute:'2-digit'});
      parts.push('预计剩余 '+clockString((w.eta-delta)*1000),
        '预计 '+(same?'':(end.getMonth()+1)+'/'+end.getDate()+' ')+label+' 完成');
    }
    parts.push('中断恢复 '+w.recovered+' 次','最近变化 '+(w.sinceMove+delta)+' 秒前');
    text('rot-timing',parts.join(' · '));
    if(w.warning)text('rot-watch-warning',w.warning);
  }
  if(ui('rot-strip-elapsed').textContent!==label)text('rot-strip-elapsed',label);
  show('rot-strip-clock',!!w?.job&&(job.busy?job.job===w.job:last?.key===w.key));
  if(live)widgetTimer=setTimeout(drawClock,Math.max(30,1005-ms%1000));
}
function widgetControls(w){
  // 保存期间右键菜单也可能改变设置。以最新回执为准，失败时还原上一次有效选择。
  if(!w)return;
  if((w.revision??0)>=(widgetPrefs?.revision??0))widgetPrefs=w;
  if(widgetSaving)return;
  const visible=ui('widget-visible'), pinned=ui('widget-topmost'), characters=ui('widget-characters');
  const drops=ui('widget-loot-drops');
  visible.checked=!!widgetPrefs.visible;
  visible.disabled=false;
  pinned.checked=!!widgetPrefs.topmost;
  characters.checked=widgetPrefs.characters!==false;
  drops.checked=widgetPrefs.lootDrops!==false;
  characters.disabled=pinned.disabled=!visible.checked;
  drops.disabled=!visible.checked||!characters.checked;
  text('widget-warning',widgetPrefs.error||'');
  show('widget-warning',!!widgetPrefs.error);
}
async function saveWidget(){
  if(widgetSaving)return;
  const visible=ui('widget-visible'), pinned=ui('widget-topmost'), characters=ui('widget-characters');
  const drops=ui('widget-loot-drops');
  widgetSaving=visible.disabled=pinned.disabled=characters.disabled=drops.disabled=true;
  let state;
  try{
    state=await call('widget-settings',{visible:visible.checked,topmost:pinned.checked,
      characters:characters.checked,lootDrops:drops.checked});
  }catch(e){
    state={...widgetPrefs,error:e.message};
  }finally{
    widgetSaving=false;
    widgetControls(state);
  }
}
function syncWidget(s){
  const w=s.widget;
  if(!w)return;
  if(widgetState!==w){
    widgetState=w;
    widgetAnchor=performance.now();
    widgetControls(w);
  }
  drawClock();
  void watchHiddenSettlement();
  if(view?.key&&view.key===s.active&&s.busy&&s.mode==='auto'&&foldedJob!==s.job){
    foldedJob=s.job;
    const config=ui('rot-config');
    config.open=false;
    if(!ui('result').hidden&&ui('rot-pause').getBoundingClientRect().bottom<0)
      ui('rot-box').scrollIntoView({block:'start'});
  }
}
async function resumeFromWidget(s){
  const w=s.widget, request=w?.resumeRequest;
  if(!request||s.busy||w.job!==s.job||w.key!==s.active||processing||worker||!w.canResume)return;
  if(view?.key!==w.key&&last?.key!==w.key)return;
  if(document.querySelector('dialog[open]')){
    report('关闭当前对话框后即可继续周回。',true);
    return;
  }
  // 同一手帐打开多个窗口时，仅认领成功的窗口进入原有的启动确认流程。
  const previous=document.title;
  const marker=newId(), title='羁绊手帐 · 继续周回 '+request+marker;
  document.title=title;
  try{
    const reply=await call('widget-claim',{key:w.key,job:w.job,request,marker});
    if(!reply.accepted||job!==s||processing||worker)return;
    w.resumeRequest='';
  }finally{if(document.title===title)document.title=previous;}
  window.focus();
  if(document.querySelector('dialog[open]')){
    report('请先关闭当前对话框，再选择继续周回。',true);
    return;
  }
  if(!view||view.key!==w.key||view.stale||visiblePlan()!==view.rec.plan||ui('planner-screen').hidden){
    if(last?.key!==w.key||!accountOk(last))return report('原方案或账号已变化，请核实上次周回。',true);
    restore(last);
  }
  const v=view;
  if(!v)return;
  showPlannerTab(true);
  if(v.registering)await v.registering;
  if(!v.key&&!v.sending&&!v.err&&!v.stale)await register(v);
  if(view!==v||v.key!==w.key||v.stale||!accountOk(v.rec))return;
  refreshRange();
  if(scriptBusy)await scriptsReady;
  const current=await call('state',{key:w.key});
  if(current.busy||current.job!==w.job||current.active!==w.key||!current.known||view!==v||
     processing||worker||v.stale||visiblePlan()!==v.rec.plan||!accountOk(v.rec))return;
  const first=current.saved?.next??w.first;
  if(!Number.isSafeInteger(first)||first<w.first||first>w.last||w.last>v.rec.plan.runs)
    return report('原运行范围已完成或进度已改变，请核对起止局数。',true);
  applyState(v,current);
  ui('rot-first').value=first;
  ui('rot-last').value=w.last;
  refreshRange();
  ui('rot-box').scrollIntoView({block:'start'});
  if(!ui('rot-run').disabled)await proceed('auto');
}
function pushWidgetRewards(rec,s,state){
  const w=s.widget;
  if(!w?.job||w.key!==rec.key||s.known===false)return;
  const values={job:w.job,key:rec.key,...widgetEarnings(rec.plan,state)};
  if(Number.isSafeInteger(w.dataRevision))values.dataRevision=w.dataRevision;
  const tick=JSON.stringify(values);
  if(widgetRewardTick===tick)return;
  widgetRewardTick=tick;
  const retry=()=>{if(widgetRewardTick===tick)widgetRewardTick='';};
  call('widget-rewards',values).then(r=>{if(!r.accepted)retry();},retry);
}
function connectData(){
  const dlg=ui('desk-options');
ui('widget-visible').onchange=ui('widget-topmost').onchange=ui('widget-characters').onchange=
  ui('widget-loot-drops').onchange=saveWidget;
  const pick=ui('desk-picker');
  ui('install-kit').onclick=async()=>{
    if(!confirm('从 MaaFgo 的 GitHub 发布页获取约 492 MB 的 Windows x64 MXU 官方压缩包？需要至少 1.6 GB 可用空间。校验后只提取识别和通信组件，保存在本机，不上传账号数据。'))return;
    try{
      clearLink();text('desk-error','');
      kitView(await call('install'));refreshRange();
    }catch(e){text('desk-error',e.message);}
  };
  ui('kit-stop').onclick=async()=>{
    try{await call('cancel-install');text('kit-message','正在取消，请稍候。');}catch(e){text('desk-error',e.message);}
  };
  ui('check-link').onclick=()=>checkLink(false);
  ui('export-check').onclick=()=>checkLink(true);
  ui('settings-device').oninput=clearLink;
  ui('launch-bbc').onclick=async()=>{
    clearLink();
    const b=ui('launch-bbc');
    b.disabled=true;
    text('bbc-note','正在核验本机 BBC 和助战组件…');
    try{
      const result=await call('launch-bbc',{},60000);
      text('bbc-note',result.note);
      if(result.ready)await checkLink(false);
    }
    catch(e){text('bbc-note',e.message);}
    finally{b.disabled=!desk.items.maa.ok||!!desk.installer?.busy;}
  };
  function dsAvailability(){
    const active=ui('ds-enabled').checked;
    ui('ds-mask-game').disabled=!active;
    ui('ds-takeover').disabled=ui('ds-restart').disabled=!active;
    ui('ds-timeout').disabled=!active||!ui('ds-takeover').checked;
  }
  let dsScreen={seen:false,masked:false};
  function screenNotice(mask){
    const scope=mask?'已开启遮挡。手帐会按页面隐藏部分信息，陌生画面仍可能包含玩家信息。':
      '默认发送完整游戏画面，可能包含御主昵称、好友信息、留言和资源数量。';
    return confirm(['确认 AI 辅助恢复的截图设置',scope,
      '遇到异常时，手帐会向 DeepSeek 在线服务发送游戏画面、关卡名及恢复步骤，按 API 用量计费。不会截取 Windows 桌面。',
      '确定后保存设置。取消则不保存本次修改。'].join('\n\n'));
  }
  async function migrateGameScreen(){
    const previous=await call('ds-status');
    // 恢复窗口时不能因新版提示阻塞旧任务，也不能自动改动共享配置。
    ui('ds-screen-upgrade').hidden=!(previous?.enabled===true&&previous.screenNotice!==true);
  }
  function recoverySettings(){
    const active=ui('ds-enabled').checked;
    const bbcTakeover=active&&ui('ds-takeover').checked;
    const restartGame=active&&ui('ds-restart').checked;
    let stallMinutes=Number(ui('ds-timeout').value);
    if(!Number.isInteger(stallMinutes)||stallMinutes<3||stallMinutes>60){
      if(bbcTakeover)throw new Error('BBC 超时请填写 3 到 60 之间的整数分钟。');
      stallMinutes=8;
    }
    return {bbcTakeover,restartGame,stallMinutes};
  }
  for(const id of ['ds-enabled','ds-takeover'])if(ui(id))ui(id).onchange=dsAvailability;
  async function dsOptions(op){
    const ids=['ds-save','ds-test','ds-clear'];
    const input=ui('ds-key');
    ids.forEach(id=>ui(id).disabled=true);
    text('ds-message',op==='ds-test'?'正在测试 API 连接，不发送游戏截图…':'正在读取设置…');
    try{
      const payload=op==='ds-save'||op==='ds-test'?{enabled:ui('ds-enabled').checked,token:input.value.trim()}:{};
      if(op==='ds-save'){
        Object.assign(payload,recoverySettings(),{maskGame:ui('ds-mask-game').checked});
        if(payload.enabled&&(!dsScreen.seen||dsScreen.masked&&!payload.maskGame)){
          if(!screenNotice(payload.maskGame)){
            text('ds-message','已取消，原设置保持不变。');
            return;
          }
          payload.screenConfirmed=true;
        }
      }
      const state=await call(op,payload,25000);
      if(op==='ds-test'){text('ds-message','连接成功。点击「保存 AI 设置」使修改生效。');return;}
      input.value='';
      ui('ds-enabled').checked=state.enabled;
      dsScreen={seen:state.screenNotice===true,masked:state.maskGame===true};
      ui('ds-screen-upgrade').hidden=!state.enabled||dsScreen.seen;
      ui('ds-mask-game').checked=dsScreen.masked;
      ui('ds-takeover').checked=state.bbcTakeover===true;
      ui('ds-restart').checked=state.restartGame===true;
      ui('ds-timeout').value=state.stallMinutes??8;
      dsAvailability();
      const scope=!state.enabled?'':!dsScreen.seen?' · 待确认，暂时沿用遮挡':dsScreen.masked?' · 发送遮挡画面':' · 发送完整游戏画面';
      text('ds-message',(state.enabled?'已启用':'已关闭')+' · '+(state.saved?'本机已保存密钥':state.env?'环境变量可用':'未设置密钥')+scope);
    }catch(e){text('ds-message',e.message);}
    finally{ids.forEach(id=>ui(id).disabled=false);}
  }
  for(const id of ['ds-save','ds-test','ds-clear'])if(ui(id))ui(id).onclick=()=>dsOptions(id);
  dlg.addEventListener('close',()=>{if(ui('ds-key'))ui('ds-key').value='';});
  ui('desk-gear').onclick=async()=>{
    try{
      widgetControls(await call('widget-settings'));
      dlg.classList.toggle('widget-only',!!job.busy);
      show('widget-busy-note',!!job.busy);
      if(job.busy){dlg.showModal();return;}
      desk=await call('settings',{},20000);pathView();clearLink();
      if(ui('ds-key'))void dsOptions('ds-status');
      ui('settings-device').value=ui('rot-device').value;
      ui('auto-device').checked=autoDevice;
      ui('settings-device').readOnly=autoDevice;
      ui('auto-device').onchange=()=>{clearLink();ui('settings-device').readOnly=ui('auto-device').checked;};
      text('desk-error','');
      dlg.showModal();
    }catch(e){paperMsg(e.message,true);}
  };
  ui('desk-close').onclick=()=>dlg.close();
  ui('desk-save').onclick=()=>{
    const serial=ui('settings-device').value.trim();
    const auto=ui('auto-device').checked;
    if(!auto&&(!/^(?:(?:localhost|127\.0\.0\.1):|emulator-)[1-9]\d{0,4}$/i.test(serial)||Number(serial.split(/[:-]/).pop())>65535)){
      text('desk-error','请输入有效的本机模拟器地址。');return;
    }
    autoDevice=auto;
    localStorage.setItem('bond-device-choice',auto?'auto':'manual');
    ui('rot-device').value=auto?(desk.device?.serial||''):serial;
    ui('rot-device').readOnly=auto;
    localStorage.setItem('bond-rotation-device',serial);
    dlg.close();
    refreshRange();
  };
  ui('desk-forget').onclick=async()=>{
    if(job.busy||processing||worker||choosing||!confirm('清除本机缓存的账号、编队设置、自动使用偏好和所有关卡的计算结果，并关闭自动同步？登录文件、先前周回记录和用于避免重复消耗的记录会保留。'))return;
    try{
      setAuto(false);
      resultLoadToken++;
      await plannerData.clearResults();
      await archive(true,null);
      localStorage.removeItem(cacheKey);
      localStorage.removeItem(legacyCacheKey);
      localStorage.removeItem('bond-rotation-device');
      for(const key of Object.keys(localStorage))if(/^bond-fixed-[a-f0-9]{24}$/.test(key))localStorage.removeItem(key);
      localStorage.removeItem('bond-rotation-own');
      localStorage.removeItem('bond-rotation-end-on-cap');
      for(const key of Object.keys(localStorage))if(key.startsWith(automationPrefix))localStorage.removeItem(key);
      location.reload();
    }catch(e){text('desk-error','清除失败，请先关闭其他窗口再试。');}
  };
  ui('desk-history').onclick=()=>{pick.showModal();fileList();};
  ui('desk-choose-other').onclick=()=>{pick.close();ui('file').click();};
  ui('pick-folder').onclick=async()=>{await choose('folder',false,true);fileList();};
  ui('pick-close').onclick=()=>pick.close();
  ui('choose-folder').onclick=()=>choose('folder');
  for(const n of ['folder','maa','adb','bbc','archive'])ui('select-'+n).onclick=()=>choose(n);
  ui('remove-folder').onclick=()=>choose('folder',true);
  ui('paper-auto').onchange=async()=>{
    const on=ui('paper-auto').checked;
    if(on&&!desk?.items.folder.ok){await choose('folder');return;}
    setAuto(on);
    if(on)await readPaper();
    else paperMsg('自动同步已暂停，当前数据保留。');
  };
  ui('paper-read').onclick=()=>readPaper(true);
  ui('sample').addEventListener('click',()=>{setAuto(false);paperMsg('示例仅供体验规划。导入自己的数据后再周回。');});
  document.querySelector('.desk-import').onkeydown=e=>{
    if(e.key==='Enter'||e.key===' '){e.preventDefault();ui('file').click();}
  };
  renderAccount();
  if(ui('ds-screen-upgrade'))void migrateGameScreen().catch(()=>{ /* 未确认前保留旧版遮挡。 */ });
}


const snapshots=new WeakMap();
function rewardState(rec,s){
  const history=s.history??{};
  // 重启后后端尚未重新注册方案时，空列表只表示未加载。
  const receipts=(s.known===false?null:s.receipts)??
    (rec.profile&&paper?.profile===rec.profile&&rec.stamp===paper.stamp?paper.verified:null)??[];
  const tick=JSON.stringify([rec.key,history.intervals,history.modified,history.scoreRevision,Object.keys(history.scores??{}).length,
    history.cuts,history.levels,Object.entries(history.extras??{}).map(([at,list])=>[at,list.length]),
    receipts.map(f=>[f.plan,f.id,f.level,f.state,f.afterRun,f.stamp])]);
  const prev=snapshots.get(rec);
  if(prev?.tick===tick)return prev;
  const state=liveRewards(rec,history,receipts,personInfo.get.bind(personInfo),engine.bondQuartz);
  const snapshot={tick,state,receipts};
  snapshots.set(rec,snapshot);
  return snapshot;
}

function widgetEarnings(plan,state){
  // 自定义队伍只有局数安排，没有求解器给出的收益目标。
  return {
    completed:state.covered,cards:state.ten.length,quartz:state.quartz,lanterns:state.opened.length,
    quartzTarget:plan.customTeams?null:plan.quartz??null,
    cardsTarget:plan.customTeams?null:state.plannedTen??null,
    lanternsTarget:plan.customTeams?null:plan.feeds?.length??0
  };
}

function drawRewards(v,s){
  const panel=ui('rot-rewards');
  if(!panel)return;
  const rec=v.rec, plan=rec.plan;
  if(!s.history||!rec.base?.length||!rec.key){panel.hidden=true;return;}
  const {tick,state}=rewardState(rec,s);
  v.widgetSeed=widgetEarnings(plan,state);
  if(s.widget)pushWidgetRewards(rec,s,state);
  const supply=s.active===v.key?s.supply:null;
  const signature=tick+JSON.stringify([supply,s.history.supply]);
  if(v.rewardTick===signature&&!panel.hidden)return;
  v.rewardTick=signature;
  const items=[BDShelf.summary(state,plan,supply)];
  show('rot-spent',false);
  const added=Object.values(v.history?.extras??{}).reduce((n,rows)=>n+rows.length,0);
  if(added)items.push(element('p','已结算含梦火前补刷 '+fmt(added)+' 局，未占用后续计划局数。','note'));
  const note='局数按已核实结算统计，梦火仅计本方案已核实的自动使用。礼装和圣晶石按羁绊等级推算，以游戏实际发放为准。';
  items.push(element('p',note,'note'));
  if(state.covered){
    const details=element('details');
    details.open=!!panel.querySelector('details')?.open;
    details.append(element('summary','查看收益明细'));
    if(state.sources.size)details.append(element('p','羁绊圣晶石　'+[...state.sources].map(([id,n])=>personName(id)+' +'+fmt(n)).join('、')));
    if(state.opened.length)details.append(element('p','梦火　'+state.opened.map(f=>personName(f.id)+' Lv.'+f.level).join('、')));
    const count='已读取 '+fmt(state.read)+' / '+fmt(state.total)+' 人次羁绊加点，按 NEXT 校准 '+fmt(state.checked)+' 人次，升绊奖励校准 '+fmt(state.calibrated)+' 人次。';
    const estimate='未读到的部分按方案推算。实际道具消耗或加成与方案不一致时，请在下次登录后同步校准。';
    details.append(element('p',count+(state.read<state.total?estimate:''),'note'));
    const usage=s.history.supply;
    if(usage?.fruit)details.append(element('p','本方案累计补给（含续跑和补刷） · 圣晶石 '+fmt(usage.stones)+
      ' · '+['gold','silver','blue','copper'].map((k,i)=>['金','银','青铜','赤铜'][i]+fmt(usage.fruit[k]??0)).join(' / ')+
      (usage.estimated?' · 苹果含估算':'')+(usage.unknown?' · '+fmt(usage.unknown)+' 次数量未知':''),'note'));
    items.push(details);
  }
  panel.replaceChildren(...items);
  panel.hidden=false;
}

function writeProjection(m,rec,h,state){
  const usage=h.supply??{};
  const keys=['gold','silver','blue','copper'];
  const row={
    apples:keys.map(k=>usage.fruit?.[k]??0),observed:keys.map(k=>usage.observed?.[k]??0),
    scoreRevision:h.scoreRevision||0,
    spent:usage.stones??0,unknown:usage.unknown??0,earned:state.quartz,cards:state.ten,
    levels:state.calibrated,runs:state.covered,tea:state.tea,ap:state.covered*(rec.config?.quest?.ap||0),
    until:Math.max(h.modified||0,h.supplyModified||0,h.trainingModified||0,h.supplyEvents?.at(-1)?.[0]||0)
  };
  (m.changes??={})[rec.key]=row;
  // 只传递 AP 余量。苹果、碎石消耗始终按各自的方案累计，授权不会跨方案。
  if(state.covered||h.supplyModified){
    const {maximum,balance}=usage;
    m.apBalance=!usage.pending&&!usage.unknown&&Number.isSafeInteger(maximum)&&maximum>0&&maximum<=999&&
      Number.isSafeInteger(balance)&&balance>=0&&balance<=9999?{maximum,balance}:null;
  }
  m.estimate=true;
  m.estimateAt=Math.max(m.estimateAt||0,row.until);
  // 同一秒内的结算和奖励也要让其他窗口及新方案看见版本变化。
  m.updated=Math.max((m.updated||0)+.001,m.estimateAt);
  m.fromKey=rec.key;
}
function applyTrainingLevels(servants,history,stamp){
  let changed=false;
  for(const p of servants){
    const r=history.trainingLevels?.[p.id];
    if(!p.trainingCard||!Number.isSafeInteger(r?.stamp)||!(r.stamp>stamp)||
      !Number.isInteger(r.level)||r.level<1||r.level>120||!(r.level>p.trainingCard.level))continue;
    p.trainingCard.level=r.level;
    changed=true;
  }
  return changed;
}
function syncProgress(rec,s){
  applyApProgress(s);
  const h=s.history,m=account?.rotation;
  if(!rec?.key||!rec.profile||!rec.base?.length||!m||!h)return;
  if(m.profile!==rec.profile||m.stamp!==rec.stamp)return;
  if(m.fromKey!==rec.key&&(m.updated||0)!==(rec.baseline||0))return;
  if(s.known===false&&(paper?.profile!==rec.profile||paper?.stamp!==rec.stamp||!paper.verified))return;
  const {tick,state,receipts}=rewardState(rec,s);
  if(s.widget)pushWidgetRewards(rec,s,state);
  if(!h.intervals?.length&&!h.supplyModified&&!(h.trainingModified>m.stamp)&&!receipts.some(f=>f.plan===rec.key&&f.state==='done'))return;
  const mark=JSON.stringify([tick,h.supplyModified,h.trainingLevels,h.supply?.fruit,h.supply?.stones,h.supply?.unknown,h.supply?.observed,
    h.supply?.maximum,h.supply?.balance,h.supply?.pending]);
  if(m.applied===mark){
    if(view?.key===rec.key&&m.estimate){
      text('rot-estimate',m.scoreNote||'周回估算已保存，下一份新抓包会自动校准。');
      show('rot-estimate',true);
    }
    return;
  }
  const {people,covered,read,checked,total,measured,calibrated}=state;
  if(applyTrainingLevels(account.servants,h,m.stamp))globalThis.emberUI?.syncRoster?.();
  // 同一份抓包、同一方案的延迟实读可撤回预估升绊。绝不回退已开放上限或覆盖新抓包。
  const correcting=m.fromKey===rec.key&&(h.scoreRevision||0)>(m.changes?.[rec.key]?.scoreRevision||0);
  for(const p of account.servants){
    const q=people.get(p.id);
    if(!q)continue;
    if(correcting&&state.participating.has(p.id)&&p.maxRank===q.maxRank){
      p.points=q.points;p.rank=q.rank;
      continue;
    }
    p.maxRank=Math.max(q.maxRank,p.maxRank);
    p.points=measured.has(p.id)&&m.fromKey===rec.key&&q.rank>=p.rank?q.points:Math.max(q.points,p.points);
    p.rank=Math.max(q.rank,p.rank);
  }
  applyVerified(receipts);
  writeProjection(m,rec,h,state);
  m.applied=mark;
  m.scoreNote='估算更新 '+fmtTime(m.estimateAt)+' · 已结算 '+fmt(covered)+' 局 · 实读羁绊 '+fmt(read)+' / '+fmt(total)+
    ' 人次 · NEXT 校准 '+fmt(checked)+' 人次 · 升绊校准 '+fmt(calibrated)+' 人次。'+
    (total>read?'其余按方案和礼装估算。':'')+'可直接重新规划，新抓包优先。';
  updateAccount();renderAccount();
  text('rot-estimate',m.scoreNote);
  show('rot-estimate',true);
}
function stageNow(rec,number){
  const index=stageIndex(rec.plan,number);
  if(view?.rec!==rec||!view.mark)return;
  view.mark(index<0?undefined:index);
  let end=0;
  view.cards.forEach(({detail},i)=>{
    end+=rec.plan.steps[i].runs;
    const cut=view.history?.cuts?.find(c=>c.end===end);
    const full=!!cut||(view.history?.intervals??[]).some(([a,b])=>a<=end-rec.plan.steps[i].runs+1&&b>=end);
    if(cut&&!detail.querySelector('.rot-early')){
      detail.querySelector('summary')?.append(element('span','提前达标 · 省 '+fmt(cut.end-cut.after)+' 局','rot-early rotation-tag'));
    }
    detail.classList.toggle('rot-finished',full);
    if(i===index)detail.open=true;
  });
  // Only collapse a contiguous prefix with settlement evidence. Never mark manual gaps complete.
  const list=ui('stages');
  if(!list||!view.cards.length)return;
  let count=0;
  for(const {detail} of view.cards){
    if(!detail.classList.contains('rot-finished')||count===index)break;
    count++;
  }
  let group=list.querySelector('.completed-stages');
  if((Number(group?.dataset.count)||0)===count)return;
  if(group){
    group.replaceWith(...group.querySelector('.completed-stages-list').children);
  }
  if(!count)return;
  const done=view.cards.slice(0,count);
  if(!done.every(({detail})=>detail.parentNode===list))return;
  group=element('details','','completed-stages');group.dataset.count=count;
  const n=rec.plan.steps.slice(0,count).reduce((a,s)=>a+s.runs,0);
  group.append(element('summary','已完成 '+count+' 段 · 第 1–'+n+' 局，展开查看'));
  const past=element('div','','completed-stages-list');
  list.prepend(group);group.append(past);
  for(const {detail} of done){detail.open=false;past.append(detail);}
}
function accountOk(r){
  if(r.plan?.customTeams&&!account&&!r.profile&&!r.identity&&!accountDemo)return true;

  if(accountDemo||!account)return false;
  if(!r.profile && r.manual)return r.identity===signature(account);
  if(r.profile)return account.rotation?.profile===r.profile&&r.stamp===account.rotation?.stamp&&
    (r.key&&r.key===account.rotation?.fromKey||(r.baseline??0)===(account.rotation?.updated??0));
  return !account.rotation&&r.identity===signature(account);
}
const slotNos=[1,2,3,4,5,6];
let scriptPlan='',scriptToken=0,scriptBusy=false,scriptFiles=[],bindings=new Map(),scriptsReady=null;
let currentTab=new Set();
function suggestScripts(steps,files){
  const starts=new Map();
  let first=1;
  for(const step of steps){
    const n=(step.formationIndex??0)+1;
    if(!starts.has(n))starts.set(n,[]);
    starts.get(n).push(first);
    first+=step.runs;
  }
  const result=new Map();
  if(starts.size<2)return result;
  const lists=files.map(f=>[f,new Set(f.starts??[])]);
  for(const [n,runs] of starts)result.set(n,lists.filter(([,ids])=>runs.every(x=>ids.has(x))).map(([file])=>file));
  return result;
}
function scriptSelection(needed,enabled,bindings,currentTab){
  const scripts=[...bindings.values()].filter(x=>needed.has(x.formation)&&!x.auto)
    .map(({formation,name,digest})=>({formation,name,digest}));
  const manual=new Set(scripts.map(x=>x.formation));
  const autoFormations=enabled?[...needed].filter(n=>!currentTab.has(n)&&!manual.has(n)):[];
  return {scripts,autoFormations};
}
function rememberScripts(){
  if(!view?.key||view.key!==scriptPlan)return;
  try{localStorage.setItem('bond-scripts-'+scriptPlan,JSON.stringify([...bindings.values()].filter(x=>!x.auto).concat([...currentTab].map(formation=>({formation,current:true})))));}catch{}
  text('rot-script-count',bindings.size?' · 已绑定 '+bindings.size+' 套':' · 当前标签页');
}
function drawScripts(){
  const list=ui('rot-script-list');
  list.replaceChildren();
  const groups=new Map();
  for(const step of view.rec.plan.steps){
    const n=(step.formationIndex??0)+1;
    groups.set(n,(groups.get(n)||0)+step.runs);
  }
  const enabled=ui('rot-match').checked;
  const suggested=enabled?suggestScripts(view.rec.plan.steps,scriptFiles):new Map();
  const automatic=new Set(scriptSelection(new Set(groups.keys()),enabled,bindings,currentTab).autoFormations);
  for(const [n,count] of [...groups].sort((a,b)=>a[0]-b[0])){
    const row=document.createElement('label'),select=document.createElement('select');
    const candidates=suggested.get(n)??[];
    row.textContent='编队 '+n+' · '+fmt(count)+' 局';
    if(enabled){
      const hint=groups.size===1?'优先第一标签页':candidates.length===1?'候选 '+candidates[0].name:'启动前按本次范围核对';
      select.add(new Option(automatic.has(n)?'自动 · '+hint:'恢复自动匹配','@'));
    }
    select.add(new Option('沿用第一标签页',''));
    const prior=bindings.get(n);
    for(const item of scriptFiles)select.add(new Option((candidates.includes(item)?'匹配 · ':'')+item.name,item.name));
    const match=scriptFiles.find(x=>x.name===prior?.name&&x.digest===prior?.digest);
    if(prior&&!match){
      const opt=new Option('已变化或缺失，请重选 · '+prior.name,'!',true,true);
      opt.disabled=true;select.add(opt);
    }
    select.value=prior?(match?match.name:'!'):automatic.has(n)?'@':'';
    select.onchange=()=>{
      const file=scriptFiles.find(x=>x.name===select.value);
      if(select.value==='@'){bindings.delete(n);currentTab.delete(n);drawScripts();return;}
      if(file){bindings.set(n,{formation:n,name:file.name,digest:file.digest});currentTab.delete(n);}
      else {bindings.delete(n);currentTab.add(n);}
      drawScripts();
    };
    select.disabled=job.busy||processing;
    row.append(select);list.append(row);
  }
  rememberScripts();
  if(automatic.size)text('rot-script-count',' · 自动匹配 '+automatic.size+' 套'+(bindings.size?' · 手选 '+bindings.size+' 套':''));
}
async function loadScripts(){
  const token=++scriptToken;
  scriptBusy=true;
  scriptFiles=[];
  text('rot-script-note','读取本机脚本…');
  try{
    const multi=new Set(view.rec.plan.steps.map(s=>s.formationIndex??0)).size>1;
    const files=await call('script-catalog',{key:scriptPlan,match:multi&&ui('rot-match').checked},20000);
    if(token!==scriptToken)return;
    syncAppleHint(files.apple);
    scriptFiles=files.scripts;
    text('rot-script-note',scriptFiles.length?'按实际编队切换，使用当前设备和补给。会按脚本调整自有主力，结束后恢复 BBC。请核对助战站位和关卡。':'没有找到国服 JSON。请在设置中选择 BBC 目录，在 BBC 中保存脚本后刷新。');
  }catch(e){if(token===scriptToken)text('rot-script-note',e.message);}
  finally{
    if(token===scriptToken){
      scriptBusy=false;
      if(view?.key===scriptPlan)drawScripts();
      refreshRange();
    }
  }
}
function updateScripts(key,blocked){
  if(key!==scriptPlan){
    scriptPlan=key;scriptToken++;scriptBusy=false;scriptFiles=[];bindings=new Map();currentTab.clear();
    ui('rot-script-list').replaceChildren();
    if(key){
      try{for(const item of JSON.parse(localStorage.getItem('bond-scripts-'+key)||'[]')){if(item.current)currentTab.add(item.formation);else bindings.set(item.formation,item);}}catch{}
      rememberScripts();
      scriptsReady=loadScripts();
    }
  }
  ui('rot-match').disabled=ui('rot-script-refresh').disabled=blocked||!key||scriptBusy;
  for(const el of ui('rot-script-list').querySelectorAll('select'))el.disabled=blocked||scriptBusy;
  ui('rot-auto-slots').disabled=blocked||ui('rot-custom').checked;
  ui('rot-items').disabled=blocked;
  for(const id of ['rot-stone','rot-stone-limit','rot-strategy'])ui(id).disabled=blocked;
  globalThis.emberUI?.block(blocked);
}
let slotPlan='',slotReading=false;
const slotBox=n=>ui('rot-fix-'+n);
function selectedSlots(){
  return ui('rot-custom').checked?slotNos.filter(n=>slotBox(n).checked):null;
}
function updateSlots(blocked){
  const key=view?.key||'';
  if(slotPlan!==key){
    slotPlan=key;
    let saved;
    try{saved=JSON.parse(localStorage.getItem('bond-fixed-'+key));}catch{}
    const valid=Array.isArray(saved)&&saved.every(n=>slotNos.includes(n));
    ui('rot-custom').checked=valid;
    for(const n of slotNos)slotBox(n).checked=valid?saved.includes(n):n<=3;
    text('rot-slot-readout','');
  }
  updateScripts(key,blocked);
  const fixed=selectedSlots();
  ui('rot-custom').disabled=blocked||!key||slotReading;
  ui('rot-slot-panel').hidden=fixed===null;
  for(const n of slotNos)slotBox(n).disabled=blocked||slotReading;
  ui('rot-read-slots').disabled=blocked||slotReading;
  text('rot-slot-desc',fixed===null?(ui('rot-auto-slots').checked?'按出手顺序追踪换人，自动固定需要的开场从者和助战。':'固定前排和 BBC 已指定的替补。'):
    '按开场位置勾选。只被换下、未参与操作的从者可以轮换，助战始终保留。');
}
function rememberSlots(){
  if(!slotPlan||slotPlan!==view?.key)return;
  try{localStorage.setItem('bond-fixed-'+slotPlan,JSON.stringify(selectedSlots()));}catch{}
  text('rot-slot-readout','');
  refreshRange();
}
async function readScriptSlots(){
  if(slotReading||processing||job.busy)return;
  const key=slotPlan;
  slotReading=true;
  refreshRange();
  text('rot-slot-readout','正在读取 BBC 第一标签页…');
  try{
    const data=await call('read-slots',{});
    if(key!==slotPlan||processing||job.busy)return;
    for(const n of slotNos)slotBox(n).checked=data.locked.includes(n);
    rememberSlots();
    text('rot-slot-readout','已勾选脚本依赖的位置，含第 '+data.support+' 位助战。请补勾其他需要固定的位置。');
  }catch(e){if(key===slotPlan)text('rot-slot-readout',e.message);}
  finally{slotReading=false;refreshRange();}
}
// 长期偏好与本次实际能否执行分开。只保存开关及种火范围，不保存启动票据。
const automationPrefix='bond-automation-v1-';
const temporaryAutomation=new WeakMap();
let automationDirty=false;
function automationKey(rec){
  return !accountDemo&&/^[a-f0-9]{24}$/.test(rec.profile||'')?automationPrefix+rec.profile:'';
}
function restoreAutomation(rec){
  const key=automationKey(rec);
  let saved;
  try{
    saved=key?JSON.parse(localStorage.getItem(key)):temporaryAutomation.get(account);
  }catch{}
  ui('rot-master').checked=saved?.master!==false;
  ui('rot-auto').checked=saved?.feed===true;
  ui('rot-catch').checked=saved?.catchUp!==false;
  ui('rot-items').checked=saved?.items===true;
  globalThis.emberUI?.restore(saved?.embers,saved?.training);
  ui('rot-stone').checked=false;
  automationDirty=false;
  text('rot-remember',key?
    '出击道具、自动喂梦火和满仓处理按账号保存在此浏览器。切换方案或重启后仍生效，手动关闭即可停用。':
    '未绑定可识别账号，自动使用设置仅在当前页面保留。');
}
function rememberAutomation(){
  if(!view||job.busy||processing)return;
  const key=automationKey(view.rec);
  const settings={master:ui('rot-master').checked,items:ui('rot-items').checked,feed:ui('rot-auto').checked,training:globalThis.emberUI?.training(),catchUp:ui('rot-catch').checked,embers:globalThis.emberUI?.preferences()};
  if(key){
    try{localStorage.setItem(key,JSON.stringify(settings));}
    catch{
      // 即便配额耗尽也先移除旧授权，防止重启后重新打开已手动关闭的开关。
      try{localStorage.removeItem(key);}catch{}
      text('rot-remember','浏览器未能保存设置。重启后请再次核对道具、梦火和种火选项。');
    }
  }else if(account)temporaryAutomation.set(account,settings);
  refreshRange();
}
function forecast(ap){
  fillStock();
  const enabled=ui('rot-stone').checked;
  show('rot-stone-options',enabled);
  const max=number('rot-apmax'), start=number('rot-apnow'), pref=number('rot-pref');
  const stock=[0,1,2,3].map(i=>number('rot-stock'+i));
  if(!ap||max<1||![max,start,...stock].every(i=>Number.isSafeInteger(i)&&i>=0))return text('rot-forecast','请核对关卡 AP 和估算参数。');
  const direct=enabled&&ui('rot-strategy').value==='direct';
  let need=Math.max(0,ap-start);
  const value=[max,Math.ceil(max/2),40,10], used=[0,0,0,0];
  const latest=currentStock(account?.rotation);
  const unspecified=!latest&&!enabled&&[0,1,2,3].every(i=>ui('rot-stock'+i).value==='');
  if(!direct)for(const i of new Set([pref,0,1,2,3])){
    used[i]=Math.min(unspecified?Infinity:stock[i],Math.ceil(need/value[i]));
    need=Math.max(0,need-used[i]*value[i]);
  }
  const stones=enabled?Math.ceil(need/max):0;
  const fruit=used.map((n,i)=>n?['金','银','青铜','赤铜'][i]+n:'').filter(Boolean).join('、');
  const carry=!manualAp&&remainingAp(account?.rotation,max)===start;
  const origin=account?.rotation?.apBalance?'沿用估算余量 ':'按抓包回满时间推算 ';
  text('rot-forecast',(carry?origin+start+' AP · ':'')+'预计消耗 · 苹果 '+(fruit||'0')+' · 圣晶石 '+stones+' 个'+
      (!enabled&&need?' · 尚缺 '+need+' AP':'')+(enabled&&stones>number('rot-stone-limit')?' · 预计超出限额，不会超额碎石':'')+
      (enabled&&latest?.available!=null&&stones>latest.available?' · 超出抓包库存扣减已用后的圣晶石数量':'')+
      (unspecified?'（按首选苹果充足估算）':!direct&&[0,1,2,3].some(i=>ui('rot-stock'+i).value==='')?'（缺少的库存按 0 估算）':''));
}
function showSupply(m){
  show('rot-spent',!!m);
  if(!m)return;
  const f=m.estimate??m.fruit;
  text('rot-spent','本次补给 · 圣晶石 '+m.stones+' / '+m.limit+' 个 · '+(m.estimate?'苹果预计消耗':'已观测苹果')+'  金 '+f.gold+'、银 '+f.silver+'、青铜 '+f.blue+'、赤铜 '+f.copper+
    (m.unknown?' · 另有 '+m.unknown+' 次补给未计入':'')+(m.pending?' · 有一次补给待确认':'')+(m.estimate?'。苹果按实读和 AP 缺口估算。':'。BBC 段内补给可能漏记。'));
}
const lanternKey=f=>f.id+'/'+f.level;
function pendingLanternEvents(plan,receipts,first,last){
  const seen=new Set(receipts.filter(f=>f.state==='done').map(lanternKey));
  return (plan.feeds??[]).filter(f=>{
    if(f.afterRun<first-1||f.afterRun>last||seen.has(lanternKey(f)))return false;
    seen.add(lanternKey(f));
    return true;
  });
}
function lanternSupply(rec,need){
  const m=account?.rotation;
  const stock=rec.profile&&rec.profile===m?.profile&&rec.stamp===m.stamp?m.resources?.lanterns:null;
  const total='本次需要 '+fmt(need)+' 个梦火';
  if(!Number.isSafeInteger(stock)||stock<0)return {label:total+' · 同步库存未知',warning:''};
  // 登录快照不随周回改写，只扣除该账号在快照之后确认的消耗，含其他方案。
  const receipts=paper?.profile===rec.profile?paper.verified??[]:[];
  const used=Math.max(m.usedLanterns||0,new Set(receipts.filter(f=>f.state==='done'&&f.stamp>m.stamp).map(lanternKey)).size);
  const left=Math.max(0,stock-used);
  return {label:total+' · 同步库存 '+fmt(stock)+' 个'+(used?' · 预计可用 '+fmt(left)+' 个':''),
    warning:need>left?'梦火库存预计不足，还差 '+fmt(need-left)+' 个。可继续启动。':''};
}
function refreshRange(){
  if(!view)return;
  if(automationDirty&&!processing&&!job.busy)restoreAutomation(view.rec);
  const a=number('rot-first'), z=number('rot-last'), r=view.rec, plan=r.plan;
  const finished=view.saved?.next>plan.runs&&!view.saved?.pending;
  const ok=!finished&&Number.isSafeInteger(a)&&Number.isSafeInteger(z)&&a>0&&a<=z&&z<=plan.runs;
  const n=stageIndex(plan,a);
  const cost=r.config.quest.ap;
  const count=z-a+1;
  const running=widgetState?.running&&widgetState.key===view.key;
  text('rot-config-range',running?'本次第 '+widgetState.first+' 至 '+widgetState.last+' 局':
    ok?'第 '+a+' 至 '+z+' 局':finished?'方案已完成':'请检查局数');
  forecast(ok?count*cost:0);
  text('rot-span',ok?'第 '+(n+1)+' 段起 · 共 '+fmt(count)+' 局'+(cost?' · 预计 '+fmt(count*cost)+' AP':''):
    finished||a>plan.runs?'本方案已完成':'请核对起始局和结束局');
  text('rot-tea-plan',ok?teaSummary(plan,a,z,ui('rot-items').checked):'');
  const receipts=(r.profile && paper?.profile===r.profile ? paper.verified : [])??[];
  const events=ok?pendingLanternEvents(plan,receipts,a,z):[];
  const first=events[0];
  text('rot-due',first?(first.afterRun?'第 '+fmt(first.afterRun)+' 局后':'首局前')+' · '+
    events.filter(f=>f.afterRun===first.afterRun).map(f=>personName(f.id)+(f.level?' Lv.'+f.level:'')).join('、'):'本次范围无需梦火');
  const auto=ui('rot-auto');
  const can=!!(desk?.ocr&&r.profile&&paper?.profile===r.profile&&accountOk(r)&&first&&ok);
  view.canFeed=can;
  view.pendingAtStart=events.some(f=>f.afterRun===a-1);
  auto.disabled=job.busy||processing||(!can&&!auto.checked);
  const supply=lanternSupply(r,events.length);
  show('rot-lantern',ok&&plan.feeds?.length);
  text('rot-lantern-stock',supply.label);
  text('rot-lantern-warn',supply.warning);
  show('rot-lantern-warn',!!supply.warning);
  show('rot-catch-options',auto.checked&&can);
  ui('rot-catch').disabled=job.busy||processing;
  text('rot-feed-note',!auto.checked?'需要梦火时暂停提醒。段内由 BBC 补给，换段回关沿用 BBC 的首选和备用苹果设置。':
    !first?'已保留自动喂梦火设置，当前范围没有待开放目标，不会消耗梦火。':
    !can?'已保留勾选。当前无法自动喂梦火，需要时会暂停，请核对账号、范围和文字识别组件。':
    '按所选范围自动开放规划中的羁绊上限。梦火和量子是否足够由游戏判断。');
  const blocked=job.busy||processing||slotReading;
  updateSlots(blocked);
  ui('rot-edit-cap').disabled=blocked||!!worker;
  for(const id of ['first','last','device','segment','own','master','keep'])ui('rot-'+id).disabled=blocked;
  if(plan.customTeams)ui('rot-own').disabled=ui('rot-keep').disabled=true;
  const targets=view.goals.find(g=>g.end===plan.steps.slice(0,n+1).reduce((s,x)=>s+x.runs,0))?.targets;
  const who=targets?.map(([id,level])=>personName(id)+' Lv.'+level).join('、');
  text('rot-keep-note',ui('rot-keep').checked?
    (who?'本段满绊目标为 '+who+'。':'本段没有可提前核验的满绊目标。')+
    '新版助战版按本段目标临时设置满绊停止，忽略已达标位置。全部达标才提前收段，省下的局数不计入结算。满仓停止请在 BBC 设置。':
    '沿用 BBC 的满绊设置。若 BBC 提前停止，手帐会保留已核实的结算。');
  if(finished)for(const id of ['first','last','segment'])ui('rot-'+id).disabled=true;
  text('rot-own-note',plan.customTeams?'自定义队伍严格按 1–6 号位执行。BBC 负责助战，脚本依赖的站位必须与配队一致。':ui('rot-own').checked?
    '由 BBC 按脚本选助战，手帐仅检查自有从者和礼装。羁绊按方案估算。':
    '由 BBC 选择助战，手帐同时核对助战从者、通常礼装和冠位报酬礼装。');
  const ready=!desk?.installer?.busy&&desk?.items.maa.ok&&desk?.items.adb.ok&&!!view.key&&connected&&ok&&!blocked&&accountOk(r)&&!view.err&&!view.stale;
  const missing=desk?[!desk.items.bbc.ok&&'BBC 目录',!desk.items.resources.ok&&'识别资源',desk.items.bbc.ok&&desk.items.resources.ok&&!desk.comm&&'通信组件',!desk.items.adb.ok&&'模拟器 ADB'].filter(Boolean):[];
  const setup=connected&&!!missing.length&&!blocked;
  const why=ready||blocked||finished?'':desk?.installer?.busy?'请等待资源安装完成。':!connected?offline:setup?'请先关联'+missing.join('和')+'。':
    view.stale?'方案设置或账号已有变化，请重新计算。要继续原任务，请从「上次周回」恢复。':
    view.err||(!ok?(a>plan.runs?'方案已完成。':'请核对起始局和结束局。'):
    !accountOk(r)?(accountDemo?'示例仅供预览，请导入账号并重新计算。':'当前账号与方案不一致，请重新计算。'):
    !view.key?'正在关联当前方案…':'正在读取本机配置…');
  show('rot-setup',!!why);
  text('rot-disabled-reason',why);
  show('rot-open-settings',setup);
  for(const id of ['run','team','check']){
    ui('rot-'+id).disabled=!ready;
    ui('rot-'+id).title=why;
  }
  ui('rot-pause').disabled=!connected||!job.busy;
  ui('rot-pause').hidden=!!job.busy&&job.active!==view.key;
  text('rot-run',running?'周回中':view.saved?.pending||view.saved?.state==='running'?'核对后继续':view.saved?.next>plan.runs?'方案已完成':'一键启动周回');
  if(!view.err&&!job.busy&&!accountOk(r))report(accountDemo?'示例账号只能预览。请同步实际登录数据再计算。':'账号进度已更新，请重新计算。',true);
}

function questLine(q){
  return [q.name,q.phase?'进度 '+q.phase:'',q.ap!=null?q.ap+' AP':'',q.id?'ID '+q.id:''].filter(Boolean).join(' · ');
}
function banner(){
  const busy=!!job.busy;
  const title=busy?job.title:last?.config?.quest?.name;
  const same=!!view&&!view.stale&&visiblePlan()===view.rec.plan&&!ui('result').hidden&&!ui('planner-screen').hidden;
  const isLast=same&&last?.key&&last.key===view?.key;
  show('rot-current',busy||(!same&&(!!last||!connected)));
  ui('rot-current').classList.toggle('working',busy);
  text('rot-global',!connected?'未连接':busy?'周回中':last?'上次周回':'周回助手');
  text('rot-title',title??(connected?'计算完成后，可直接从结果页启动周回。':'等待本机助手'));
  show('rot-stop',busy&&connected);
  show('rot-resume',last&&!isLast);
  ui('drop').inert=busy;ui('desk-gear').disabled=!connected;
  if(busy&&ui('desk-options').open){
    ui('desk-options').classList.add('widget-only');
    show('widget-busy-note',true);
  }
  syncWidget(job);
  const msg=!connected?offline:busy?job.message:job.failed&&job.active===last?.key?job.message:'';
  show('rot-notice',!!msg);
  text('rot-notice',msg);
  ui('rot-notice').classList.toggle('err',!connected||!!job.failed);
  ui('planner-input').inert=busy;
  ui('plan-choice').inert=busy;
  ui('clear-result').disabled=busy||processing;
  ui('team-tab').disabled=busy&&same;
  if(ui('ct-open'))ui('ct-open').disabled=busy||processing;
  for(const b of ['paper-read','paper-auto','desk-history','choose-folder'])ui(b).disabled=busy||!connected;
}
function applyState(v,s,initial=false){
  if(v!==view)return;
  syncWidget(s);
  const r=v.rec;
  const previous=v.saved?.next??1;
  const saved=v.saved=s.saved??{};
  const plan=r.plan,next=saved.next??1;
  v.history=s.history;
  if(s.known&&r.profile&&paper?.profile===r.profile&&s.receipts)paper.verified=s.receipts;
  const ours=s.active===v.key;
  showSupply(ours&&(!s.history||!r.base?.length||!r.key)?s.supply:null);
  const progress=s.history?.intervals?.reduce((n,[a,b])=>n+b-a+1,0)??0;
  const pending=saved.pending||saved.state==='running';
  const live=ours&&s.busy;
  const complete=next>plan.runs;
  if(initial||next!==previous){
    const end=saved.last>=next?saved.last:plan.runs;
    ui('rot-first').value=Math.min(next,plan.runs);
    ui('rot-last').value=end;
    stageNow(r,next);
  }
  ui('rot-meter').max=plan.runs;
  const skipped=(s.history?.cuts??[]).reduce((n,c)=>n+c.end-c.after,0);
  ui('rot-meter').value=progress+skipped;
  drawRewards(v,s);
  globalThis.BDReport?.render(s.widget,v.key,v.widgetSeed);
  text('rot-count',skipped?'实刷 '+fmt(progress)+' 局 · 提前达标省 '+fmt(skipped)+' 局 · 计划 '+fmt(plan.runs)+' 局':
    '进度 '+fmt(progress)+' / '+fmt(plan.runs)+' 局');
  const extraCount=Object.values(s.history?.extras??{}).reduce((a,b)=>a+b.length,0);
  if(extraCount)text('rot-count','实刷 '+fmt(progress+extraCount)+' 局 · 含补刷 '+fmt(extraCount)+' 局 · 计划进度 '+fmt(progress+skipped)+' / '+fmt(plan.runs));
  const liveText=s.widget?.pausing==='after'?'本局后暂停':s.widget?.pausing==='now'?'正在暂停':'执行中';
  text('rot-state',live?liveText:pending?'待核实':complete?'已完成':saved.state==='paused'?'已暂停':saved.next?'有存档':'待启动');
  ui('rot-state').className='rotation-tag'+(!live&&pending?' warn':'');
  if(ours&&s.logs?.length){
    const msg=s.logs.join('\n');
    if(ui('rot-log').textContent!==msg){text('rot-log',msg);ui('rot-log').scrollTop=ui('rot-log').scrollHeight;}
  }
  if(!v.err&&!processing&&(!warning||live)){
    const info=ours&&s.message?s.message:saved.reason||(complete?'方案已完成。':desk&&(!desk.items.maa.ok||!desk.items.adb.ok)?'完成关联后即可检查队伍或启动周回。':'从关卡列表进入助战选择或队伍确认页。点击周回会自动打开 BBC 助战版。');
    report(info,ours?s.failed:pending);
  }
}
async function register(v){
  if(v!==view||v.err||v.stale||v.sending||job.busy&&v.rec.key!==job.active||!ui('result').getClientRects().length)return;
  v.sending=true;
  try{
    const r=v.rec;
    if(!v.bundle)v.bundle=rotationBundle();
    const s=await call('register',{bundle:v.bundle,stageGoals:v.goals,manual:!!r.manual,session:r.session,profile:r.profile||'',stamp:r.stamp});
    if(view!==v)return;
    if(r.key&&r.key!==s.key)throw new Error('本地资料与已保存方案不匹配，请重新计算。');
    v.key=r.key=s.key;
    connected=true;
    applyState(v,s,true);
    syncProgress(r,s);
  }catch(e){
    if(view===v){
      v.err=e.message===offline?'':e.message;
      if(!v.err)connected=false;
      report(e.message,true);refreshRange();
    }
  }finally{v.sending=false;}
}
function render(plan,mark,cards,slot){
  // Reopen the original session, including its pre-run account snapshot.
  const ref=rotationCache?.[slot];
  const saved=ref&&ref===last?.session&&last.quest===ui('quest').value?last:null;
  const old=sessions.get(plan)||(saved&&{...saved,plan});
  if(!baselines.has(resultConfig))baselines.set(resultConfig,account?.rotation?.updated??0);
  const r=old||{plan,config:structuredClone(resultConfig),session:ref||newId(),quest:ui('quest').value,
    baseline:baselines.get(resultConfig),
    base:account?.servants.map(({id,rank,maxRank,points})=>({id,rank,maxRank,points}))??[],
    profile:account?.rotation?.profile??'',stamp:account?.rotation?.stamp??0,identity:account?signature(account):'',manual:!!account?.rotation?.manual};
  if(plan.customTeams&&r.base?.length&&!r.customRates&&account?.rotation?.profile===r.profile&&account?.rotation?.stamp===r.stamp){
    r.customRates=plan.steps.map(step=>engine.customBondRates(catalog,account,r.config.quest,step,
      r.config.frontBonus,r.config.eventBonus));
  }
  sessions.set(plan,r);
  if(rotationCache)rotationCache[slot]=r.session;
  warning='';
  const v=view={rec:r,mark,cards,goals:plan.customTeams?[]:stageGoals(plan,r.base),err:'',key:'',sending:false};
  if(!job.busy&&r.session!==ui('rot-config').dataset.session)ui('rot-config').open=true;
  ui('rot-config').dataset.session=r.session;
  drawClock();
  show('rot-estimate',false);
  show('rot-rewards',false);
  show('rot-report',false);
  restoreAutomation(r);
  for(const id of ['own','keep']){
    const field=ui('rot-'+id);
    if(plan.customTeams){
      if(field.dataset.original==null)field.dataset.original=String(field.checked);
      field.checked=id==='own';
    }else if(field.dataset.original!=null){
      field.checked=field.dataset.original==='true';delete field.dataset.original;
    }
  }
  ui('rot-first').max=ui('rot-last').max=plan.runs;
  ui('rot-first').value=1;
  ui('rot-last').value=plan.runs;
  const budget=runBudget(r.config);
  const manual=budget.ordered&&budget.validOrder;
  const reason=manual?budget.manual:budget.bound;
  const shorter=plan.runs<(manual?budget.total:budget.max);
  const showCap=!!manual||shorter||budget.ap<(r.config.runLimit??Infinity)||r.config.quest.singleRun;
  show('rot-cap',!plan.customTeams&&!!showCap);
  ui('rot-cap').classList.toggle('limited',!!manual||shorter);
  const note=manual?'如需按预算规划，返回编成点「改为自动分配」，再计算轮换。':'若要增加局数，请调整预算或目标后重新计算。';
  text('rot-cap-note',(reason?reason+'。':'')+'本方案共 '+fmt(plan.runs)+' 局，结束局最多为 '+fmt(plan.runs)+'。'+note);
  ui('rot-edit-cap').onclick=()=>{
    if(job.busy||processing||worker)return;
    showPlannerTab(false);
    updateBudgetNote();
    const field=ui('mode').value==='runs'?ui('runs'):ui('mode');
    field.scrollIntoView({block:'center'});field.focus({preventScroll:true});
  };
  text('rot-log','本次尚未执行任务。');
  text('rot-count',fmt(plan.runs)+' 局');
  ui('rot-meter').value=0;
  text('rot-state','待核对');
  text('rot-quest',questLine(resultConfig.quest));
  report('正在关联当前显示的方案…');
  // renderResult calls stale() after the result and its fingerprint are in place.
}
function restore(r){
  if(!r)return;
  if(worker)return report('请先等待计算结束。',true);
  browse(r.quest==='custom'?'#/planner':'#/planner/'+r.quest);
  resultLoadToken++;
  rotationCache=null;
  restoredPreview=false;
  resultFingerprint='';
  result=r.plan;
  resultConfig=r.config;
  showingFewer=false;
  sessions.set(result,r);
  renderResult();
}

function confirmRotation(data,summary,mode){
  return new Promise(resolve=>{
    const dlg=element('dialog','','rotation-box route-dialog');
    const title=element('h3',mode==='claim'?'确认补记结算':mode==='auto'?'确认本次周回':'确认调整编队');
    title.id='rotation-start-title';
    dlg.setAttribute('aria-labelledby',title.id);
    dlg.append(title,element('p',summary[0],'note'));
    for(const line of summary.slice(1)){
      const p=element('p',line);p.style.whiteSpace='pre-line';dlg.append(p);
    }
    const list=mode==='claim'?[]:(data.forms??[]);
    if(mode!=='claim')dlg.append(element('h3','战斗形象'));
    if(list.length){
      dlg.append(element('p','请在游戏里确认以下从者的战斗形象。手帐不会切换形象，本次换队时不再询问。'));
      for(const r of list){
        const row=element('div','','form-review-item');
        row.append(element('strong',r.name+'　·　第 '+fmt(r.first)+' 局起'));
        if(r.form)row.append(element('p','规划形象　'+r.form));
        if(r.condition)row.append(element('p',r.condition,'note'));
        dlg.append(row);
      }
    }else if(mode!=='claim')dlg.append(element('p','方案未指定形象。如脚本对灵基阶段有要求，请在游戏中确认。','note'));
    const actions=element('div','','actions');
    const cancel=element('button','取消','rotation-stop');
    const ok=element('button',mode==='claim'?'只补记本局':mode==='auto'?'已确认，启动周回':'已确认，调整编队','button primary');
    cancel.type=ok.type='button';
    cancel.onclick=()=>dlg.close('cancel');
    ok.onclick=()=>dlg.close('ok');
    dlg.onclose=()=>{dlg.remove();resolve(dlg.returnValue==='ok');};
    actions.append(cancel,ok);dlg.append(actions);
    document.body.append(dlg);dlg.showModal();cancel.focus();
  });
}
function equipmentNotes(plan,first,last){
  const people=new Map((account?.servants??[]).map(p=>[p.id,p]));
  const captured=[...people.values()].some(p=>p.grand===true);
  const missing=new Set(),kept=new Set();
  let end=0;
  for(const part of plan.steps){
    if(end>=last)break;
    end+=part.runs;
    if(end<first)continue;
    part.members.forEach((sid,i)=>{
      if(sid==null||i===part.supportIndex)return;
      const [normal,reward]=part.cards[i];
      if(captured&&reward&&people.get(sid)?.grand===false)missing.add(personName(sid));
      if(normal?.other||/^其它[一二三四五]星$/.test(normal?.name??''))kept.add(i+1);
    });
  }
  const notes=[];
  if(missing.size)notes.push('登录数据未标记为冠位的从者有 '+[...missing].join('、')+'。请核对实际冠位，缺少报酬提升栏将暂停。');
  if(kept.size)notes.push('「其它星级」只计算 COST，保留对应位置的原礼装或空栏。发生冲突时优先满足指定卡名的栏位，占位栏可留空。若战斗依赖该礼装，请先核对。');
  return notes;
}
async function proceed(mode){
  const v=view;
  if(!v?.key||v.stale||job.busy||processing||visiblePlan()!==v.rec.plan||!accountOk(v.rec))return;
  processing=true;warning='';refreshRange();report('正在核对本次范围…');
  try{
    const r=v.rec,first=number('rot-first'),lastRun=number('rot-last'),autoFeed=mode==='auto'&&v.canFeed===true&&ui('rot-auto').checked;
    const stone=mode==='auto'&&ui('rot-stone').checked?{strategy:ui('rot-strategy').value,limit:number('rot-stone-limit')}:null;
    ui('rot-stone').checked=false;
    if(stone&&(!Number.isSafeInteger(stone.limit)||stone.limit<1||stone.limit>9999))throw new Error('请填写 1 至 9999 之间的碎石上限。');
    const embers=mode==='auto'?globalThis.emberUI?.options():undefined;
    const training=mode==='auto'?globalThis.emberUI?.training()||[]:[];
    if(embers&&embers.mode!=='stop'&&ui('ember-train').checked&&!training.length)throw new Error('请添加强化目标或关闭自动强化。');
    if(training.length&&!embers?.trainAuthorized)throw new Error('请核对强化顺序、目标等级和每次满仓的处理上限，勾选允许 BBC 自动强化，或关闭自动强化。');
    if(embers&&['sell','both'].includes(embers.mode)&&!embers.authorized)throw new Error('请核对变还范围并勾选允许 BBC 自动变还种火，或取消「自动贩卖选项」中的勾选。');
    if(training.length&&!BDShelf.validTargets(training,BDShelf.roster()))throw new Error('请核对当前账号持有的强化从者和目标等级。');
    if(mode==='auto'){
      report('正在连接 BBC，未打开时会自动启动助战版…');
      text('rot-run','正在连接 BBC…');
      const bbc=await call('ensure-bbc',{key:v.key},90000);
      if(!bbc.ready)throw new Error(bbc.note);
      if(v!==view||v.stale||worker||!accountOk(r)||visiblePlan()!==r.plan)throw new Error('方案发生了变化，请重新核对。');
      syncAppleHint(bbc.apple);
      refreshRange();
      report((bbc.started?'已自动启动 BBC。':'BBC 已连接。')+'正在核对设备与本次范围…');
      text('rot-run','正在核对…');
    }
    if(autoDevice){
      const detected=await call('detect-device',{rotation:mode==='auto'},32000);
      if(!detected.serial)throw new Error(detected.note);
      ui('rot-device').value=detected.serial;
      desk.device=detected;
    }
    const serial=ui('rot-device').value.trim();
    const ownOnly=!!r.plan.customTeams||ui('rot-own').checked;
    const fixedSlots=selectedSlots();
    if(scriptBusy||scriptPlan!==v.key)throw new Error('正在核对脚本，请稍后重试。');
    const catchUp=autoFeed&&ui('rot-catch').checked;
    const prior=catchUp&&(v.history?.intervals??[]).at(-1)?.[1]===first-1&&
      v.pendingAtStart?first-1:first;
    const needed=new Set();let from=1;
    for(const s of r.plan.steps){
      if(from<=(mode==='auto'?lastRun:first)&&from+s.runs-1>=prior)needed.add((s.formationIndex??0)+1);
      from+=s.runs;
    }
    const {scripts,autoFormations}=scriptSelection(needed,ui('rot-match').checked,bindings,currentTab);
    if(scripts.some(row=>!scriptFiles.some(x=>x.name===row.name&&x.digest===row.digest)))throw new Error('绑定的脚本发生变化或已移走，请在「按编队切换 BBC 脚本」里重新选择。');
    const autoSlots=fixedSlots===null&&ui('rot-auto-slots').checked;
    const allowItems=mode==='auto'&&ui('rot-items').checked;
    const endOnCap=!r.plan.customTeams&&mode==='auto'&&ui('rot-keep').checked;
      const request={key:v.key,strictSlots:!!r.plan.customTeams,mode,first,last:lastRun,autoFeed,catchUp,serial,ownOnly,endOnCap,fixedSlots,autoSlots,autoMaster:ui('rot-master').checked,allowItems,scripts,embers,stone,training,frontBonus:r.config?.frontBonus===true};
      if(ui('rot-match').checked||scripts.length)request.autoFormations=autoFormations;
      let data=await call('prepare',request,25000);
      const prepared=Date.now();
    if(!!data.catchUp!==catchUp||data.ownOnly!==ownOnly||data.endOnCap!==endOnCap||JSON.stringify(data.fixedSlots??null)!==JSON.stringify(fixedSlots))throw new Error('手帐版本或周回设置有变，请退出旧版手帐后重新打开。');
    let claimBond=false;
    const count=lastRun-first+1;
    if(mode!=='check'){
      const msg=[data.title+'  ·  模拟器 '+serial,...equipmentNotes(r.plan,first,mode==='auto'?lastRun:first)];
      if(mode==='auto')msg.push('回关优先使用「上次执行」，没有标记时按方案关卡名和难度查找。运行中请勿切换关卡。');
      if(data.bindings?.length){
        for(const cfg of data.bindings){
          const free=slotNos.filter(n=>!cfg.locked.includes(n));
          msg.push((cfg.name?'编队 '+cfg.formation+' · '+(cfg.auto?'自动匹配 ':'')+cfg.name:'当前脚本')+(cfg.masterName?'，御主服 '+cfg.masterName:'')+'，助战位 '+cfg.support+'，固定 '+cfg.locked.join('、')+(free.length?'，轮换 '+free.join('、'):'')+'。');
        }
        if(data.bindings.some(cfg=>cfg.name))msg.push('手帐会按所选脚本更换主力和助战设置。请确认关卡和助战位置与脚本一致。');
        msg.push('运行期间请勿修改 BBC 或另存脚本，结束后将还原临时配置。');
      }else if(fixedSlots!==null){
        const free=slotNos.filter(n=>!data.locked.includes(n));
        msg.push('固定第 '+data.locked.join('、')+' 位（含第 '+data.supportSlot+' 位助战）。'+(free.length?'轮换第 '+free.join('、')+' 位。':'无轮换位。'));
        if(mode==='auto')msg.push('需要时会临时同步 BBC 的从者，完成后还原。运行期间请勿编辑或另存脚本。');
      }
      msg.push(ownOnly?'仅核对自有编队。请自行确认助战适合当前脚本。':'同时核对助战从者和礼装。');
      if(mode==='auto')msg.push('启用种火处理时，连续核实从者满仓且局数一致后，手帐可停止本批 BBC，处理后从未结算局继续。');
      if(mode==='auto')msg.push(endOnCap?'有满绊目标时临时设置 BBC 满绊停止，全部达标后收段。旧助战版沿用原设置，满仓停止请在 BBC 设置。':'沿用 BBC 的满绊停止设置。');
      if(mode==='auto'){
        if(data.ack){
          let q=data.saved.reason||'请先核对实际战果。';
          if((data.saved.battlePaused||/只核实到 0\/[1-9]\d* 次结算/.test(data.saved.reason||''))&&data.saved.next===first)q+='\n若仍在战斗画面，请确认该战斗就是第 '+first+' 局，且 BBC 使用原脚本。手帐会交还 BBC 继续当前战斗。';
          if(data.saved.state==='feeds')q+=data.auto?'\n请先返回原关卡列表，确认本关有「上次执行」标记或完整名称与方案一致。手帐将核对本机开放记录，只处理尚未提交的对象。若已手动开放，请取消并核对本时点全部目标。':'\n请先在游戏里完成本时点所有梦火，确定对应等级已开放。';
          q+='\n\n请确认 BBC 已停止。存档的下一局是第 '+data.saved.next+' 局，确定第 '+first+' 局尚未通关、此前操作已完成吗？';
          if(data.saved.next===first&&data.saved.pending&&data.saved.state==='uncertain'&&(data.saved.battlePaused===true||/只核实到 0\/[1-9]\d* 次结算/.test(data.saved.reason||''))&&!data.events?.some(e=>e.afterRun===first-1)){
            claimBond=confirm('这批只完成了第 '+first+' 局，游戏仍停在这一局的牵绊结算或等级提升奖励页吗？\n确定将核验画面并只补记这一局，不会重刷。取消则进入普通恢复确认。');
          }
          if(!claimBond&&!confirm(q)){report('未启动，保留原进度。');return;}
        }
        if(claimBond)msg.push('核验并补记第 '+first+' 局。'+(count>1?'从第 '+(first+1)+' 局继续至第 '+lastRun+' 局，剩余 '+(count-1)+' 局。':'不再出击。'));
        else msg.push('第 '+first+' 至 '+lastRun+' 局，计划 '+count+' 局'+(data.ap?'，预计 '+fmt(count*data.ap)+' AP。':'。')+(data.catchUp?'不含额外补刷。':''));
        if(stone)msg.push('本次允许碎石，'+(stone.strategy==='direct'?'直接使用圣晶石':'用尽四种苹果后使用圣晶石')+'，最多 '+stone.limit+' 个。请保持 BBC 为苹果模式。');
        else msg.push('启动时自动关闭 BBC 当前战斗标签的「清空 AP」，不修改已保存的脚本。BBC 负责段内补给。换段回关 AP 不足时，手帐优先使用 BBC 指定的苹果，按游戏默认用量确认。首选不可用时，仅在 BBC 允许时改用其他苹果，否则暂停。不会使用圣晶石。不限苹果总数，请核对脚本、助战与补给设置。');
        if(embers)msg.push(globalThis.emberUI.describe());
        if(training.length)msg.push('强化目标为 '+data.training.map(t=>t.name+' #'+t.id+' 至 Lv.'+t.level).join('、')+'。按游戏内自动配置选择种火星级，BBC 直接确认强化。请先检查游戏推荐设置，手帐不逐张核对。单批可能超过目标等级，不会自动再临或使用圣杯。'+
          (embers.limit?'强化、存放和变还共用上限。推荐数量超过剩余额度时会减选，无法确认数量时不提交。':''));
        msg.push(allowItems?teaSummary(r.plan,first,lastRun,true)+'其他出击道具沿用游戏开关。':'出击道具未授权。若开关开启且未确认库存为零，将暂停。');
        if(data.auto){
          if(data.catchUp)msg.push('梦火目标未达标时，原队由 BBC 满绊停止，每批最多 10 局，旧助战版逐局补刷，可能额外消耗 AP 和苹果。补刷不开茶壶，不占下一段局数。');
          const supply=lanternSupply(r,data.events.length);
          msg.push(supply.label+'。'+supply.warning+'按方案自动使用，扣除游戏所需量子。');
          if(data.events.length)msg.push(data.events.slice(0,16).map(f=>(f.afterRun?'第 '+f.afterRun+' 局后':'首局前')+' · '+f.name+' → Lv.'+f.level).join('\n'));
          if(data.events.length>16)msg.push('共 '+data.events.length+' 项，完整安排见结果页。');
        }else msg.push('需要梦火时暂停。');
        msg.push(data.auto&&data.events.some(f=>f.afterRun===first-1)?
          '本次开始前需要核对梦火。请返回原关卡列表，确认本关有「上次执行」标记或完整名称与方案一致，并使用 BBC 助战版。':
          '正常启动请停在目标关卡的助战页或队伍确认页。已启用异常恢复时，可从游戏退出状态尝试重登回关。');
      }else msg.push('调整第 '+first+' 局的队伍与礼装，保存到当前编队。不会出击。');
      const claimOnly=claimBond&&count===1;
      if(claimOnly)msg.splice(1,msg.length-1,'只核验第 '+first+' 局的牵绊结算或等级提升奖励，更新本局进度和估算。不会重新出击。');
      if(!await confirmRotation(data,msg,claimOnly?'claim':mode)){report(mode==='auto'?'已取消周回，BBC 保持打开。':'已取消，未调整编队。');return;}
      if(stone&&!confirm('再次确认使用圣晶石恢复 AP\n'+(stone.strategy==='direct'?'直接碎石':'四种苹果全部耗尽后碎石')+'，本次最多消耗 '+stone.limit+' 个。换队和补刷合计，消耗无法撤销。确认授权吗？')){report('已取消，本次未启动。');return;}
      if(Date.now()-prepared>120000){
        const fresh=await call('prepare',request,25000);
        const content=({ticket,...details})=>JSON.stringify(details);
        if(content(fresh)!==content(data))throw new Error('等待时方案或进度发生变化，请重新核实后启动。');
        data=fresh;
      }
    }
    if(automationDirty)throw new Error('另一个窗口已更新自动使用设置，请核对后重新启动。');
    if(v!==view||v.stale||worker||!accountOk(r)||JSON.stringify(fixedSlots)!==JSON.stringify(selectedSlots()))throw new Error('方案或固定站位发生了变化，请重新核对。');
    if(mode==='auto'){
      await archive(true,r);
      last=r;
    }
    if(automationDirty)throw new Error('自动使用设置已更新，未启动。');
    if(mode==='auto')localStorage.setItem('bond-rotation-device',serial);
    const apAfterClaim=claimBond&&manualAp&&(!manualApJob||postClaimKey===v.key);
    job=await call('run',{ticket:data.ticket,claimBond,widgetSeed:v.widgetSeed,apMax:number('rot-apmax'),apStart:number('rot-apnow'),apExplicit:manualAp,apAfterClaim,stoneAck:stone?.limit,trainAck:training.length>0,ack:!!data.ack,formsConfirmed:mode!=='check'});
    if(mode==='auto'&&manualAp){manualApJob=job.job;postClaimKey=apAfterClaim?v.key:'';}
    processing=false;
    ui('rot-logbox').open=true;
    applyState(v,job);
    banner();
  }catch(e){
    if(e.message?.includes('按编队切换 BBC 脚本'))ui('rot-scripts').open=true;
    warning=e.message;report(e.message,true);
  }
  finally{processing=false;refreshRange();}
}
async function pause(){
  if(!job.busy)return;
  try {
    const s=await call('pause',{key:view?.key||'',job:job.job});
    job=s;banner();report(s.message);
  }catch(e){alert(e.message+' 请检查 BBC，必要时手动停止。');}
}
async function poll(){
  if(checking||!loaded||processing||globalThis.bondDeskUpdates?.installing)return;
  checking=true;
  const v=view, key=v?.key||last?.key||'';
  const prev=job, before=connected;
  try{
    const s=await call('state',{key});
    if(processing||v!==view)return;
    job=s;
    connected=true;
    const ended=prev.busy&&!s.busy;
    if(ended||!before)paperTimer=0;
    if(ended)warning='';
    if(s.busy||ended)document.title=s.busy?'周回中 · '+s.title:s.failed?'周回暂停 · 请核对':'羁绊手帐 · 周回已结束';
    if(v?.key&&(!s.known||!before))v.key='';
    if(v&&!v.key&&!v.err&&visiblePlan()===v.rec.plan&&!ui('result').hidden)await register(v);
    if(v?.key&&key===v.key)applyState(v,s);
    if(last?.key===key)syncProgress(last,s);
    else if(last?.key&&s.active===last.key){
      const other=await call('state',{key:last.key});
      syncProgress(last,other);
    }
    if(ended||s.failed&&s.job!==lastNotice){
      lastNotice=s.job;
      if(v&&v.key===s.active)ui('rot-logbox').open=true;
    }
    if(s.widget?.resumeRequest){
      await resumeFromWidget(s);
      return;
    }
    if(Date.now()>=paperTimer){
      paperTimer=Date.now()+(s.busy?12000:6500);
      await readPaper();
    }
  }catch(e){
    if(e.message===offline){
      connected=false;
      text('paper-badge','未连接');
      paperMsg(offline,true);
      if(job.busy){
        document.title='连接中断 · 请核对存档';
        text('rot-state','状态未知');
        ui('rot-state').className='rotation-tag warn';
        text('rot-count','离线，进度待核对');
      }
      report(offline+(job.busy?' 页面保留的是断线前的记录，请检查 BBC，勿按旧局数重新出击。':''),true);
    }else report(e.message,true);
  }finally{
    checking=false;
    banner();refreshRange();
  }
}
async function init(){
  if(loaded)return;
  await ready;
  loaded=true;
  try{
    autoDevice=localStorage.getItem('bond-device-choice')!=='manual';
    ui('rot-device').readOnly=autoDevice;
    ui('rot-device').value=autoDevice?'':localStorage.getItem('bond-rotation-device')||'';
    ui('rot-own').checked=localStorage.getItem('bond-rotation-own')!=='off';
    ui('rot-keep').checked=localStorage.getItem('bond-rotation-end-on-cap')!=='off';
    ui('paper-auto').checked=localStorage.getItem('bond-rotation-paper')==='on';
  }catch{}
  saveAccountLabel();
  globalThis.bondDeskUpdates?.attach(call,async()=>{
    // Give a short, already in-flight status request time to finish.
    for(let n=0;checking&&n<20;n++)await new Promise(resolve=>setTimeout(resolve,60));
    if(job.busy||worker||updatingGameData||processing||paperReading||choosing||manualGate||
       widgetSaving||linkChecking||desk?.installer?.busy)
      throw new Error('手帐正在执行任务，请等任务结束后再重启更新。');
    if(!cacheReady)throw new Error('正在加载本机设置，请稍后重试。');
    savePlannerCache(questProfiles.has($('quest').value));
    if(!ui('cache-warning').hidden)throw new Error('未能保存当前设置，已取消重启。请检查本机存储空间。');
  });
  ui('rot-first').oninput=ui('rot-last').oninput=refreshRange;
  ui('rot-segment').onclick=()=>{
    if(!view)return;
    let end=0;
    for(const s of view.rec.plan.steps){end+=s.runs;if(end>=number('rot-first'))break;}
    ui('rot-last').value=end;
    refreshRange();
  };
  ui('rot-locate').onclick=()=>{
    if(!view)return;
    const rec=view.rec, next=view.saved?.next??1;
    const idx=stageIndex(rec.plan,Math.min(next,rec.plan.runs));
    if(idx>=0){
      const d=view.cards[idx].detail;
      d.open=true;
      d.scrollIntoView({block:'center'});
    }
  };
  ui('rot-catch').onchange=ui('rot-auto').onchange=ui('rot-items').onchange=ui('rot-master').onchange=rememberAutomation;
  if(globalThis.emberUI)globalThis.emberUI.onchange=rememberAutomation;
  ui('rot-stone').checked=false;
  ui('rot-stock-reset').onclick=()=>{fillStock(true);refreshRange();};
  window.addEventListener('pageshow',()=>{ui('rot-stone').checked=false;show('rot-stone-options',false);});
  for(const el of [ui('rot-stone'),ui('rot-stone-limit'),ui('rot-strategy'),...ui('rot-estimates').querySelectorAll('input,select')])el.oninput=refreshRange;
  ui('rot-apnow').oninput=()=>{manualAp=true;manualApJob='';refreshRange();};
  ui('rot-pref').oninput=()=>{manualPref=true;refreshRange();};
  ui('rot-apmax').oninput=()=>{
    if(!manualAp)ui('rot-apnow').value=remainingAp(account?.rotation,number('rot-apmax'))??0;
    refreshRange();
  };
  ui('rot-keep').onchange=()=>{
    try{localStorage.setItem('bond-rotation-end-on-cap',ui('rot-keep').checked?'on':'off');}catch{}
    refreshRange();
  };
  ui('rot-custom').onchange=rememberSlots;
  try{ui('rot-match').checked=localStorage.getItem('bond-auto-match')!=='off';}catch{}
  ui('rot-match').onchange=()=>{
    try{localStorage.setItem('bond-auto-match',ui('rot-match').checked?'on':'off');}catch{}
    loadScripts();
  };
  ui('rot-script-refresh').onclick=loadScripts;
  ui('rot-auto-slots').onchange=refreshRange;
  ui('rot-read-slots').onclick=readScriptSlots;
  for(const n of slotNos)slotBox(n).onchange=rememberSlots;
  ui('rot-own').onchange=()=>{
    try{localStorage.setItem('bond-rotation-own',ui('rot-own').checked?'on':'off');}catch{}
    refreshRange();
  };
  ui('rot-run').onclick=()=>proceed('auto');
  ui('rot-open-settings').onclick=()=>ui('desk-gear').click();
  ui('rot-check').onclick=()=>proceed('check');
  ui('rot-team').onclick=()=>proceed('team');
  ui('rot-pause').onclick=ui('rot-stop').onclick=pause;
  ui('rot-resume').onclick=()=>restore(last);
  connectData();
  window.addEventListener('beforeunload',e=>{if(job.busy){e.preventDefault();e.returnValue='';}});
  document.addEventListener('visibilitychange',()=>{if(document.hidden)void watchHiddenSettlement();else poll();});
  window.addEventListener('focus',()=>poll());
  window.addEventListener('storage',e=>{
    if(view&&(e.key===null||e.key===automationKey(view.rec))){
      automationDirty=true;
      refreshRange();
    }
    if(e.key!==cacheKey||!e.newValue||job.busy||worker)return;
    try{
      const saved=JSON.parse(e.newValue).account;
      if(snapshotNewer(saved?.rotation,account?.rotation)){
        account=saved;
        renderAccount();renderLanternSettings();renderSlots();renderExclusions(true);
          syncResultStaleState();
        refreshRange();
      }
    }catch{}
  });
  await poll();

  if(last?.key&&last.key===job.active&&job.busy&&!view)restore(last);
  setInterval(()=>{if(!processing)poll();},1500);
}
globalThis.rotationUI={render,importLocal,busy:()=>processing||job.busy||paperReading,init,stale,ready};
if(cacheReady)init();
else{
  const waiting=setInterval(()=>{if(cacheReady){clearInterval(waiting);init();}},100);
}


})();
