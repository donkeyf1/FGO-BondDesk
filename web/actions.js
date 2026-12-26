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
function projectedAccount(before,plan,intervals,opened,lookup,scores={},cuts=[],multiplier=1) {
  const milestones=new Map(cuts.map(c=>[c.end,c.targets]));
  const people=new Map(before.map(p=>[p.id,{...p}]));
  let first=1,covered=0,read=0,checked=0,total=0;
  const aligned=new Set(),measured=new Set(),confirmedTen=new Set(),earned=[];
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
  const observed=Object.keys(scores).map(Number).filter(n=>Number.isSafeInteger(n)&&
    intervals.some(([a,b])=>a<=n&&n<=b)).sort((a,b)=>a-b);
  let cursor=0;
  for(const stage of plan.steps){
    const start=first;
    const last=first+stage.runs-1;
    let runs=0;
    for(const [a,z] of intervals)runs+=Math.max(0,Math.min(last,z)-Math.max(first,a)+1);
    first=last+1;
    if(!runs){openAt(last);continue;}
    covered+=runs;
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
      if(n>=start&&columns&&Array.isArray(scores[n])&&scores[n].length===5)entries.push(n);
    }
    for(const id of new Set([...each.keys(),...ids])){
      const perRun=(each.get(id)??0)*factor;
      const p=people.get(id);
      const caps=lookup(id)?.growth;
      if(!p || !caps || !Number.isSafeInteger(perRun)||perRun<0)continue;
      const cap=caps[p.maxRank-1];
      if(!Number.isSafeInteger(cap)||p.points>=cap)continue;
      total+=runs;
      const col=ids.indexOf(id);
      function advance(amount){
        p.points=Math.max(p.points,Math.min(cap,p.points+amount));
        while(p.rank<p.maxRank && caps[p.rank] && p.points>=caps[p.rank])p.rank++;
      }
      let used=0;
      for(const n of entries){
        const row=scores[n][col];
        if(!Array.isArray(row)||row.length!==2||!row.every(Number.isSafeInteger))continue;
        const [gain,need]=row;
        if(gain<=0||gain>602000||need<=0||need>=10000000)continue;
        let count=0;
        for(const [a,z] of intervals)count+=Math.max(0,Math.min(n,z)-Math.max(start,a)+1);
        if(count<=used)continue;
        if(count>used+1){advance((count-used-1)*perRun);aligned.delete(id);}
        used=count;
        const old=p.points;
        advance(gain);
        read++;measured.add(id);
        // 不从 NEXT 猜测等级或解锁上限。仅接受当前等级内合理且不倒退的落点。
        const low=caps[p.rank-1]??0,high=caps[p.rank];
        const actual=high-need;
        const delta=actual-p.points;
        if(p.rank<p.maxRank && actual>=low && actual>=old && actual<=cap &&
           (aligned.has(id)?delta===0:Math.abs(delta)<=Math.min(300000,(high-low)*.25))){
          p.points=actual;aligned.add(id);checked++;
        }else aligned.delete(id);
      }
      if(used<runs){advance((runs-used)*perRun);aligned.delete(id);}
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
  return {people,covered,read,checked,total,measured,confirmedTen,earned};
}

// A fresh calculation on each changed history keeps resumed runs and refreshes idempotent.
function liveRewards(rec,history,receipts,lookup,quartzFor){
  const plan=rec.plan;
  const allowed=new Set((plan.feeds??[]).map(f=>[f.id,f.level,f.afterRun].join('/')));
  const opened=new Map();
  for(const f of receipts){
    const key=[f.id,f.level,f.afterRun].join('/');
    if(rec.key&&f.plan===rec.key&&f.state==='done'&&allowed.has(key))opened.set(key,f);
  }
  const state=projectedAccount(rec.base,plan,history.intervals??[],[...opened.values()],lookup,
    history.scores,history.cuts,rec.config?.multiplier);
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
async function archive(write,value) {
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
      const req=write?store.put(value,'last'):store.get('last');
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
let paperReading=false, paper=null, manual=false, paperTimer=0, warning='', lastNotice='', lastFile='', lastSave='';
const sessions=new WeakMap();
const ready=archive(false).then(saved=>{last=saved;}).catch(()=>{});
function stale(value){
  if(!view||!result||visiblePlan()!==view.rec.plan)return;
  view.stale=value;
  refreshRange();
  banner();
  if(!value&&!view.key)register(view);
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
  const bound=m.estimate?(m.scoreNote?'结算读数':'按结算推算'):'登录数据';
  const txt=[bound+' · '+date(m.stamp),fmt(account.servants.length)+' 位从者',fmt(account.inventory.length)+' 种羁绊礼装',
    pendingLanterns().length+' 位梦火未满'];
  if(m.estimate)txt.push('等待下次登录校准');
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
  for(const e of events??[]){
    if(e.stamp<account.rotation.stamp)continue;
    const p=account.servants.find(x=>x.id===e.id);
    if(p&&p.maxRank<e.level){
      p.maxRank=e.level;
      const min=personInfo.get(e.id)?.growth[e.level-2];
      if(min!=null){p.points=Math.max(min,p.points);p.rank=Math.max(p.rank,e.level-1);}
      changed=true;
    }
  }
  return changed;
}
function signature(parsed){
  return parsed.servants.map(r=>r.id+'-'+r.points+'-'+r.maxRank).sort().join(',');
}
let desk=null,choosing=false,manualGate=false,seenFile='',deferNotice=false,autoDevice=true;
const fmtTime=(ts)=>new Date(ts*1000).toLocaleString('zh-CN',{hour12:false,year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit'});
function renderAccount(){
  const m=account?.rotation;
  text('paper-badge',accountDemo?'示例账号':!account?'尚未导入':m?.estimate?(m.scoreNote?'结算已同步':'按结算推算'):m?.manual?'手动导入':'已同步');
  ui('paper-badge').classList.toggle('active',!!account&&!accountDemo);
  if(account&&!accountDemo)saveAccountLabel();
}
function pathView(){
  if(!desk)return;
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
  return m?.profile===snap.profile&&(m.stamp>=snap.stamp||m.updated>=snap.stamp);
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
  if(!explicit&&result&&!restoredPreview&&(!last||view?.key!==last.key)){
    paperMsg('有更新的登录数据。为保留当前方案，等待你点「读取最新」。');return false;
  }
  if(!explicit&&recentEnough(m,snap))return false;
  if(explicit&&recentEnough(m,snap)&&source==='latest'){
    paperMsg('已使用较新的进度。如需回看较早的数据，请打开「历史数据」。');return false;
  }
  const back=recentEnough(m,snap)&&source!=='latest';
  if(explicit&&(back||changedAccount||result)&&!confirm(
    (changedAccount?'即将切换账号。':back?'所选数据早于或等于当前进度。':'当前方案会保留为参考。')+
    '原始文件和已记录的局数会保留。确定载入并重新规划吗？'))return false;
  if(job.busy||processing||worker)return false;
  const pinned=source==='history'||source==='file';
  parsed.rotation={profile:snap.profile,stamp:snap.stamp,estimate:false,updated:0,manual:pinned};
  acceptAccount(parsed);
  if(pinned)setAuto(false);
  paper={profile:snap.profile,stamp:snap.stamp,verified:snap.verified??[]};
  applyVerified(paper.verified);
  updateAccount();
  renderAccount();
  paperMsg((pinned?'已手动载入，自动同步已暂停。':'已同步本机登录数据。')+' 数据时间 '+fmtTime(snap.stamp)+'。');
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
    await confirmImport(parsed,{profile,stamp,verified},'file');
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
    if(!force&&(!ui('paper-auto').checked||accountDemo||job.busy||worker||processing))return;
    const snap=await call('folder-state',{file:selected});
    if(!snap){paperMsg('未发现 toplogin 文件。已检查所选目录、CN、results 和 results/CN。请确认抓包工具已保存国服登录结果（JSON 或 TXT）。现有账号已保留。');return;}
    if(!force&&recentEnough(m,snap)){
      renderAccount();
      paperMsg((m.estimate?'已保留周回推算进度，等待下次同步。':'自动同步已开启。')+' 最新文件的数据时间 '+fmtTime(snap.stamp)+'。');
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
function connectData(){
  const dlg=ui('desk-options');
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
  ui('desk-gear').onclick=async()=>{
    try{
      desk=await call('settings',{},20000);pathView();clearLink();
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
}


const snapshots=new WeakMap();
function rewardState(rec,s){
  const history=s.history??{};
  const receipts=s.receipts??(rec.profile&&paper?.profile===rec.profile?paper.verified:[])??[];
  const tick=JSON.stringify([rec.key,history.intervals,history.modified,Object.keys(history.scores??{}).length,
    history.cuts,receipts.map(f=>[f.plan,f.id,f.level,f.state,f.afterRun])]);
  const prev=snapshots.get(rec);
  if(prev?.tick===tick)return prev;
  const state=liveRewards(rec,history,receipts,personInfo.get.bind(personInfo),engine.bondQuartz);
  const snapshot={tick,state,receipts};
  snapshots.set(rec,snapshot);
  return snapshot;
}

function drawRewards(v,s){
  const panel=ui('rot-rewards');
  if(!panel)return;
  const rec=v.rec, plan=rec.plan;
  if(!s.history||!rec.base?.length||!rec.key){panel.hidden=true;return;}
  const {tick,state}=rewardState(rec,s);
  if(v.rewardTick===tick&&!panel.hidden)return;
  v.rewardTick=tick;
  const row=element('div','','reward-counts');
  for(const [label,value,target] of [
    ['已结算',state.covered,plan.runs],['羁绊礼装',state.ten.length,state.plannedTen],
    ['羁绊圣晶石',state.quartz,plan.quartz],['已用梦火',state.opened.length,plan.feeds?.length??0]
  ]){
    const metric=element('div','','reward-metric');
    metric.append(element('span',label),element('strong',fmt(value)),
      element('span',' / '+(Number.isSafeInteger(target)?fmt(target):'—')));
    row.append(metric);
  }
  const heading=element('div','','reward-heading');
  heading.append(element('strong','本方案收益'),element('span','当前累计 / 全程预计'));
  const names=state.ten.map(id=>{
    const card=globalThis.BOND_CE_NAMES?.[id];
    return personName(id)+(card?'《'+card+'》':'')+(state.confirmedTen.has(id)?'（已核实满绊）':'');
  });
  const items=[heading,row];
  if(names.length){
    const list=element('p','','reward-cards');
    list.append(element('b','新增 10 绊礼装　'),document.createTextNode(names.join('、')));
    items.push(list);
  }
  const note='局数按已核实结算统计，梦火仅计本方案已核实的自动使用。礼装和圣晶石按羁绊等级推算，以游戏实际发放为准。';
  items.push(element('p',note,'note'));
  if(state.covered){
    const details=element('details');
    details.open=!!panel.querySelector('details')?.open;
    details.append(element('summary','查看收益明细'));
    if(state.sources.size)details.append(element('p','羁绊圣晶石　'+[...state.sources].map(([id,n])=>personName(id)+' +'+fmt(n)).join('、')));
    if(state.opened.length)details.append(element('p','梦火　'+state.opened.map(f=>personName(f.id)+' Lv.'+f.level).join('、')));
    const count='已读取 '+fmt(state.read)+' / '+fmt(state.total)+' 人次羁绊加点，按 NEXT 校准 '+fmt(state.checked)+' 人次。';
    const estimate='未读到的部分按方案推算。实际道具消耗或加成与方案不一致时，请在下次登录后同步校准。';
    details.append(element('p',count+(state.read<state.total?estimate:''),'note'));
    items.push(details);
  }
  panel.replaceChildren(...items);
  panel.hidden=false;
}

function syncProgress(rec,s){
  if(!rec||!rec.profile||!rec.base||!account?.rotation||!s.history?.intervals?.length)return;
  const m=account.rotation;
  if(m.profile!==rec.profile||m.stamp!==rec.stamp||m.updated>s.history.modified)return;
  const {tick,state,receipts}=rewardState(rec,s);
  if(tick===lastSave||m.applied===tick){
    if(view?.key===rec.key&&m.estimate){
      text('rot-estimate',m.scoreNote||'已根据结算记录推算羁绊，实际点数以下次登录数据为准。');
      show('rot-estimate',true);
    }
    return;
  }
  const {people,covered,read,checked,total,measured}=state;
  for(const p of account.servants){
    const q=people.get(p.id);
    if(!q)continue;
    p.maxRank=Math.max(q.maxRank,p.maxRank);
    p.points=measured.has(p.id)&&m.fromKey===rec.key&&q.rank>=p.rank?q.points:Math.max(q.points,p.points);
    p.rank=Math.max(q.rank,p.rank);
  }
  m.scoreNote=read?'已核实 '+fmt(covered)+' 局 · 读取羁绊加点 '+fmt(read)+' / '+fmt(total)+' 人次，按 NEXT 校准 '+fmt(checked)+' 人次。'+
    (total>read?'未读到的部分按方案估算。':'')+'下次登录数据可校准账号。':'';
  m.estimate=true;m.updated=s.history.modified;m.applied=tick;m.fromKey=rec.key;
  applyVerified(receipts);
  lastSave=tick;
  updateAccount();renderAccount();
  text('rot-estimate',m.scoreNote||'已根据 '+fmt(covered)+' 局结算记录推算羁绊，实际点数以下次登录数据为准。');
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
}
function accountOk(r){

  if(accountDemo||!account)return false;
  if(!r.profile && r.manual)return r.identity===signature(account);
  if(r.profile)return account.rotation?.profile===r.profile&&r.stamp===account.rotation?.stamp&&
    (r.key&&r.key===account.rotation?.fromKey||(r.baseline??0)===(account.rotation?.updated??0));
  return !account.rotation&&r.identity===signature(account);
}
const slotNos=[1,2,3,4,5,6];
let scriptPlan='',scriptToken=0,scriptBusy=false,scriptFiles=[],bindings=new Map();
function rememberScripts(){
  if(!view?.key||view.key!==scriptPlan)return;
  try{localStorage.setItem('bond-scripts-'+scriptPlan,JSON.stringify([...bindings.values()]));}catch{}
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
  for(const [n,count] of [...groups].sort((a,b)=>a[0]-b[0])){
    const row=document.createElement('label'),select=document.createElement('select');
    row.textContent='编队 '+n+' · '+fmt(count)+' 局';
    select.add(new Option('沿用第一标签页',''));
    const prior=bindings.get(n);
    for(const item of scriptFiles)select.add(new Option(item.name,item.name));
    const match=scriptFiles.find(x=>x.name===prior?.name&&x.digest===prior?.digest);
    if(prior&&!match){
      const opt=new Option('已变化或缺失，请重选 · '+prior.name,'!',true,true);
      opt.disabled=true;select.add(opt);
    }
    select.value=prior?(match?match.name:'!'):'';
    select.onchange=()=>{
      const file=scriptFiles.find(x=>x.name===select.value);
      if(file)bindings.set(n,{formation:n,name:file.name,digest:file.digest});
      else bindings.delete(n);
      rememberScripts();
    };
    select.disabled=job.busy||processing;
    row.append(select);list.append(row);
  }
  rememberScripts();
}
async function loadScripts(){
  const token=++scriptToken;
  scriptBusy=true;
  text('rot-script-note','读取本机脚本…');
  try{
    const files=await call('script-catalog');
    if(token!==scriptToken)return;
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
    scriptPlan=key;scriptToken++;scriptBusy=false;scriptFiles=[];bindings=new Map();
    ui('rot-script-list').replaceChildren();
    if(key){
      try{for(const item of JSON.parse(localStorage.getItem('bond-scripts-'+key)||'[]'))bindings.set(item.formation,item);}catch{}
      rememberScripts();
      loadScripts();
    }
  }
  ui('rot-script-refresh').disabled=blocked||!key||scriptBusy;
  for(const el of ui('rot-script-list').querySelectorAll('select'))el.disabled=blocked||scriptBusy;
  ui('rot-auto-slots').disabled=blocked||ui('rot-custom').checked;
  ui('rot-items').disabled=blocked;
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
  text('rot-slot-desc',fixed===null?(ui('rot-auto-slots').checked?'自动保留脚本引用的站位。':'固定前排和 BBC 已指定的替补。'):
    '勾选的位置固定从者，其余按方案轮换。助战始终保留，实际站位以 BBC 为准。');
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
  ui('rot-items').checked=saved?.items===true;
  globalThis.emberUI?.restore(saved?.embers);
  automationDirty=false;
  text('rot-remember',key?
    '出击道具、自动喂梦火和满仓处理按账号保存在此浏览器。切换方案或重启后仍生效，手动关闭即可停用。':
    '未绑定可识别账号，自动使用设置仅在当前页面保留。');
}
function rememberAutomation(){
  if(!view||job.busy||processing)return;
  const key=automationKey(view.rec);
  const settings={master:ui('rot-master').checked,items:ui('rot-items').checked,feed:ui('rot-auto').checked,embers:globalThis.emberUI?.options()};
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
function refreshRange(){
  if(!view)return;
  if(automationDirty&&!processing&&!job.busy)restoreAutomation(view.rec);
  const a=number('rot-first'), z=number('rot-last'), r=view.rec, plan=r.plan;
  const finished=view.saved?.next>plan.runs&&!view.saved?.pending;
  const ok=!finished&&Number.isSafeInteger(a)&&Number.isSafeInteger(z)&&a>0&&a<=z&&z<=plan.runs;
  const n=stageIndex(plan,a);
  const cost=r.config.quest.ap;
  const count=z-a+1;
  text('rot-span',ok?'第 '+(n+1)+' 段起 · 共 '+fmt(count)+' 局'+(cost?' · 预计 '+fmt(count*cost)+' AP':''):
    finished||a>plan.runs?'本方案已完成':'请核对起始局和结束局');
  const receipts=(r.profile && paper?.profile===r.profile ? paper.verified : [])??[];
  const events=(plan.feeds??[]).filter(f=>f.afterRun>=a-1&&f.afterRun<=z&&
    !receipts.some(e=>e.id===f.id&&e.level===f.level&&e.state==='done'));
  const first=events[0];
  text('rot-due',first?(first.afterRun?'第 '+fmt(first.afterRun)+' 局后':'首局前')+' · '+
    events.filter(f=>f.afterRun===first.afterRun).map(f=>personName(f.id)+(f.level?' Lv.'+f.level:'')).join('、'):'本次范围无需梦火');
  const auto=ui('rot-auto');
  const can=!!(desk?.ocr&&r.profile&&paper?.profile===r.profile&&accountOk(r)&&first&&ok);
  view.canFeed=can;
  auto.disabled=job.busy||processing||(!can&&!auto.checked);
  show('rot-budget',auto.checked&&can);
  text('rot-feed-note',!auto.checked?'需要梦火时暂停提醒。段内由 BBC 补给，换段回关沿用 BBC 的首选和备用苹果设置。':
    !first?'已保留自动喂梦火设置，当前范围没有待开放目标，不会消耗梦火。':
    !can?'已保留勾选。当前无法自动喂梦火，需要时会暂停，请核对账号、范围和文字识别组件。':
    '本次涉及 '+events.length+' 个梦火。达到数量上限、余额不足、姓名或等级不符都将暂停。');
  const blocked=job.busy||processing||slotReading;
  updateSlots(blocked);
  ui('rot-edit-cap').disabled=blocked||!!worker;
  for(const id of ['first','last','device','limit','segment','own','master','keep'])ui('rot-'+id).disabled=blocked;
  const targets=view.goals.find(g=>g.end===plan.steps.slice(0,n+1).reduce((s,x)=>s+x.runs,0))?.targets;
  const who=targets?.map(([id,level])=>personName(id)+' Lv.'+level).join('、');
  text('rot-keep-note',ui('rot-keep').checked?
    (who?'本段满绊目标为 '+who+'。':'本段没有可提前核验的满绊目标。')+
    '请在 BBC 设置满绊、满仓停止。手帐等待 BBC 自行停止，目标全部核实满绊后才提前收段。省下的局数不计入结算。':
    '沿用 BBC 的满绊设置。若 BBC 提前停止，手帐会保留已核实的结算。');
  if(finished)for(const id of ['first','last','segment'])ui('rot-'+id).disabled=true;
  text('rot-own-note',ui('rot-own').checked?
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
  text('rot-run',view.saved?.pending||view.saved?.state==='running'?'核对后继续':view.saved?.next>plan.runs?'方案已完成':'一键启动周回');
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
  ui('drop').inert=busy;ui('desk-gear').disabled=busy||!connected;
  const msg=!connected?offline:busy?job.message:job.failed&&job.active===last?.key?job.message:'';
  show('rot-notice',!!msg);
  text('rot-notice',msg);
  ui('rot-notice').classList.toggle('err',!connected||!!job.failed);
  ui('planner-input').inert=busy;
  ui('plan-choice').inert=busy;
  ui('clear-result').disabled=busy||processing;
  ui('team-tab').disabled=busy&&same;
  for(const b of ['paper-read','paper-auto','desk-history','choose-folder'])ui(b).disabled=busy||!connected;
}
function applyState(v,s,initial=false){
  if(v!==view)return;
  const r=v.rec;
  const previous=v.saved?.next??1;
  const saved=v.saved=s.saved??{};
  const plan=r.plan,next=saved.next??1;
  v.history=s.history;
  const ours=s.active===v.key;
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
  text('rot-count',skipped?'实刷 '+fmt(progress)+' 局 · 提前达标省 '+fmt(skipped)+' 局 · 计划 '+fmt(plan.runs)+' 局':
    '进度 '+fmt(progress)+' / '+fmt(plan.runs)+' 局');
  text('rot-state',live?'执行中':pending?'待核实':complete?'已完成':saved.state==='paused'?'已暂停':saved.next?'有存档':'待启动');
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
  sessions.set(plan,r);
  if(rotationCache)rotationCache[slot]=r.session;
  warning='';
  const v=view={rec:r,mark,cards,goals:stageGoals(plan,r.base),err:'',key:'',sending:false};
  show('rot-estimate',false);
  show('rot-rewards',false);
  restoreAutomation(r);
  ui('rot-first').max=ui('rot-last').max=plan.runs;
  ui('rot-first').value=1;
  ui('rot-last').value=plan.runs;
  const budget=runBudget(r.config);
  const manual=budget.ordered&&budget.validOrder;
  const reason=manual?budget.manual:budget.bound;
  const shorter=plan.runs<(manual?budget.total:budget.max);
  const showCap=!!manual||shorter||budget.ap<(r.config.runLimit??Infinity)||r.config.quest.singleRun;
  show('rot-cap',!!showCap);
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
    const title=element('h3',mode==='auto'?'确认本次周回':'确认调整编队');
    title.id='rotation-start-title';
    dlg.setAttribute('aria-labelledby',title.id);
    dlg.append(title,element('p',summary[0],'note'));
    for(const line of summary.slice(1)){
      const p=element('p',line);p.style.whiteSpace='pre-line';dlg.append(p);
    }
    const list=data.forms??[];
    dlg.append(element('h3','战斗形象'));
    if(list.length){
      dlg.append(element('p','请在游戏里确认以下从者的战斗形象。手帐不会切换形象，本次换队时不再询问。'));
      for(const r of list){
        const row=element('div','','form-review-item');
        row.append(element('strong',r.name+'　·　第 '+fmt(r.first)+' 局起'));
        if(r.form)row.append(element('p','规划形象　'+r.form));
        if(r.condition)row.append(element('p',r.condition,'note'));
        dlg.append(row);
      }
    }else dlg.append(element('p','方案未指定形象。如脚本对灵基阶段有要求，请在游戏中确认。','note'));
    const actions=element('div','','actions');
    const cancel=element('button','取消','rotation-stop');
    const ok=element('button',mode==='auto'?'已确认，启动周回':'已确认，调整编队','button primary');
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
  if(kept.size)notes.push('「其它星级」只计算 COST，保留对应位置的原礼装，请自行核对卡名和星级。');
  return notes;
}
async function proceed(mode){
  const v=view;
  if(!v?.key||v.stale||job.busy||processing||visiblePlan()!==v.rec.plan||!accountOk(v.rec))return;
  processing=true;warning='';refreshRange();report('正在核对本次范围…');
  try{
    const r=v.rec,first=number('rot-first'),lastRun=number('rot-last'),autoFeed=mode==='auto'&&v.canFeed===true&&ui('rot-auto').checked;
    const limit=number('rot-limit');
    if(mode==='auto'){
      report('正在连接 BBC，未打开时会自动启动助战版…');
      text('rot-run','正在连接 BBC…');
      const bbc=await call('ensure-bbc',{key:v.key},90000);
      if(!bbc.ready)throw new Error(bbc.note);
      if(v!==view||v.stale||worker||!accountOk(r)||visiblePlan()!==r.plan)throw new Error('方案发生了变化，请重新核对。');
      report((bbc.started?'已自动启动 BBC。':'BBC 已连接。')+'正在核对设备与本次范围…');
      text('rot-run','正在核对…');
    }
    if(autoDevice){
      const detected=await call('detect-device',{},32000);
      if(!detected.serial)throw new Error(detected.note);
      ui('rot-device').value=detected.serial;
      desk.device=detected;
    }
    const serial=ui('rot-device').value.trim();
    const ownOnly=ui('rot-own').checked;
    const fixedSlots=selectedSlots();
    if(scriptBusy||scriptPlan!==v.key)throw new Error('正在核对脚本，请稍后重试。');
    const scripts=[...bindings.values()];
    if(scripts.some(row=>!scriptFiles.some(x=>x.name===row.name&&x.digest===row.digest)))throw new Error('绑定的脚本发生变化或已移走，请在「按编队切换 BBC 脚本」里重新选择。');
    const autoSlots=fixedSlots===null&&ui('rot-auto-slots').checked;
    const allowItems=mode==='auto'&&ui('rot-items').checked;
    const embers=mode==='auto'?globalThis.emberUI?.options():undefined;
    if(embers&&['sell','both'].includes(embers.mode)&&!embers.authorized)throw new Error('请勾选允许自动变还种火，或将满仓处理改为暂停任务。');
    const endOnCap=mode==='auto'&&ui('rot-keep').checked;
      const request={key:v.key,mode,first,last:lastRun,autoFeed,limit,serial,ownOnly,endOnCap,fixedSlots,autoSlots,autoMaster:ui('rot-master').checked,allowItems,scripts,embers,frontBonus:r.config?.frontBonus===true};
      let data=await call('prepare',request,25000);
      const prepared=Date.now();
    if(data.ownOnly!==ownOnly||data.endOnCap!==endOnCap||JSON.stringify(data.fixedSlots??null)!==JSON.stringify(fixedSlots))throw new Error('手帐版本或周回设置有变，请退出旧版手帐后重新打开。');
    const count=lastRun-first+1;
    if(mode!=='check'){
      const msg=[data.title+'  ·  模拟器 '+serial,...equipmentNotes(r.plan,first,mode==='auto'?lastRun:first)];
      if(mode==='auto')msg.push('回关时自动进入游戏标记为「上次执行」的关卡，运行中请勿切换关卡。');
      if(data.bindings?.length){
        for(const cfg of data.bindings){
          const free=slotNos.filter(n=>!cfg.locked.includes(n));
          msg.push((cfg.name?'编队 '+cfg.formation+' · '+cfg.name:'当前脚本')+(cfg.masterName?'，御主服 '+cfg.masterName:'')+'，助战位 '+cfg.support+'，固定 '+cfg.locked.join('、')+(free.length?'，轮换 '+free.join('、'):'')+'。');
        }
        if(scripts.length)msg.push('手帐会按所选脚本更换主力和助战设置。请确认关卡和助战位置与脚本一致。');
        msg.push('运行期间请勿修改 BBC 或另存脚本，结束后将还原临时配置。');
      }else if(fixedSlots!==null){
        const free=slotNos.filter(n=>!data.locked.includes(n));
        msg.push('固定第 '+data.locked.join('、')+' 位（含第 '+data.supportSlot+' 位助战）。'+(free.length?'轮换第 '+free.join('、')+' 位。':'无轮换位。'));
        if(mode==='auto')msg.push('需要时会临时同步 BBC 的从者，完成后还原。运行期间请勿编辑或另存脚本。');
      }
      msg.push(ownOnly?'仅核对自有编队。请自行确认助战适合当前脚本。':'同时核对助战从者和礼装。');
      if(mode==='auto')msg.push('启用种火处理时，连续核实从者满仓且局数一致后，手帐可停止本批 BBC，处理后从未结算局继续。');
      if(mode==='auto')msg.push(endOnCap?'请在 BBC 设置满绊、满仓停止。手帐不因等待助战、补给或超时而停止 BBC。BBC 自行停止后，若本段目标已全部满绊，按计划收段。':'沿用 BBC 的满绊停止设置。');
      if(mode==='auto'){
        if(data.ack){
          let q=data.saved.reason||'请先核对实际战果。';
          if(data.saved.state==='feeds')q+=data.auto?'\n请先返回原关卡列表，确认「上次执行」指向本关。手帐将核对本机开放记录，只处理尚未提交的对象。若已手动开放，请取消并核对本时点全部目标。':'\n请先在游戏里完成本时点所有梦火，确定对应等级已开放。';
          q+='\n\n请确认 BBC 已停止。存档的下一局是第 '+data.saved.next+' 局，确定第 '+first+' 局尚未通关、此前操作已完成吗？';
          if(!confirm(q)){report('未启动，保留原进度。');return;}
        }
        msg.push('第 '+first+' 至 '+lastRun+' 局，最多 '+count+' 局'+(data.ap?'，最多 '+fmt(count*data.ap)+' AP。':'。'));
        msg.push('启动时自动关闭 BBC 当前战斗标签的「清空 AP」，不修改已保存的脚本。BBC 负责段内补给。换段回关 AP 不足时，手帐优先使用 BBC 指定的苹果，按游戏默认用量确认。首选不可用时，仅在 BBC 允许时改用其他苹果，否则暂停。不会使用圣晶石。不限苹果总数，请核对脚本、助战与补给设置。');
        if(embers)msg.push(globalThis.emberUI.describe());
        msg.push(allowItems?'允许使用出击道具。手帐按方案开关茶壶，其他道具沿用游戏开关。请核对库存与授权。':'出击道具未授权。若开关开启且未确认库存为零，将暂停。');
        if(data.auto){
          msg.push('允许自动使用最多 '+limit+' 个梦火，按游戏实际费用扣除量子。');
          msg.push(data.events.slice(0,16).map(f=>(f.afterRun?'第 '+f.afterRun+' 局后':'首局前')+' · '+f.name+' → Lv.'+f.level).join('\n'));
          if(data.events.length>16)msg.push('共 '+data.events.length+' 项，完整安排见结果页。');
        }else msg.push('需要梦火时暂停。');
        msg.push(data.auto&&data.events.some(f=>f.afterRun===first-1)?
          '本次开始前需要核对梦火。请返回原关卡列表，确认「上次执行」指向本关，并使用 BBC 助战版。':
          '请从目标关卡的助战选择页或队伍确认页启动。请勿从连续出击后的助战页启动。');
      }else msg.push('调整第 '+first+' 局的队伍与礼装，保存到当前编队。不会出击。');
      if(!await confirmRotation(data,msg,mode)){report(mode==='auto'?'已取消周回，BBC 保持打开。':'已取消，未调整编队。');return;}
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
      job=await call('run',{ticket:data.ticket,ack:!!data.ack,formsConfirmed:mode!=='check'});
    processing=false;
    ui('rot-logbox').open=true;
    applyState(v,job);
    banner();
  }catch(e){warning=e.message;report(e.message,true);}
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
  if(checking||!loaded||processing)return;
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
  ui('rot-auto').onchange=ui('rot-items').onchange=ui('rot-master').onchange=rememberAutomation;
  if(globalThis.emberUI)globalThis.emberUI.onchange=rememberAutomation;
  ui('rot-keep').onchange=()=>{
    try{localStorage.setItem('bond-rotation-end-on-cap',ui('rot-keep').checked?'on':'off');}catch{}
    refreshRange();
  };
  ui('rot-custom').onchange=rememberSlots;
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
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)poll();});
  window.addEventListener('focus',()=>poll());
  window.addEventListener('storage',e=>{
    if(view&&(e.key===null||e.key===automationKey(view.rec))){
      automationDirty=true;
      refreshRange();
    }
    if(e.key!==cacheKey||!e.newValue||job.busy||worker)return;
    try{
      const saved=JSON.parse(e.newValue).account;
      if(saved?.rotation&&saved.rotation.profile===account?.rotation?.profile&&
        (saved.rotation.stamp>account.rotation.stamp||saved.rotation.updated>account.rotation.updated)){
        account=saved;
        saveAccountLabel();renderLanternSettings();renderSlots();renderExclusions(true);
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
