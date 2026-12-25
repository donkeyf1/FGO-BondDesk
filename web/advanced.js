/* SPDX-License-Identifier: AGPL-3.0-or-later */
(() => {
  'use strict';
  const panel=$('adv-panel'), host=$('adv-settings');
  const choices=[['auto','自动'],['prefer','尽量'],['must','必须'],['never','不喂'],['exclude','不上场']];
  const defaults=()=>({enabled:false,only:false,goal:'normal',ratio:50,keep:90,switching:'normal',minEarners:0,policy:{}});
  let scope='', state=defaults(), proposed=new Map(), rows=[], filter='all',query='',offset=0;
  const pageSize=32;
  const scopeKey=()=> 'bond-adv-v1-'+(account?.rotation?.profile|| (accountDemo?'demo':'manual'))+'-'+$('quest').value;
  const types=[['normal','沿用原目标'],['ten','多拿 10 绊礼装'],['nine','优先 9 绊'],['fifteen','优先 15 绊'],['quartz','多拿圣晶石'],['bond','有效羁绊最多']];
  function ensure(){
    if(scope===scopeKey())return;
    scope=scopeKey();state=defaults();proposed.clear();filter='all';query='';offset=0;
    try{
      const prior=JSON.parse(localStorage.getItem(scope));
      if(prior&&prior.policy&&typeof prior.policy==='object')state={...state,...prior};
    }catch{}
    if(panel.open)draw();
    caption();
  }
  function caption(){
    $('adv-caption').textContent=state.enabled?'已启用 · '+Object.keys(state.policy).length+' 条个人规则'+(state.only?' · 仅指定从者':''):'未启用';
  }
  function save(){
    try{localStorage.setItem(scope,JSON.stringify(state));}catch{}
    caption();cancelWork();syncResultStaleState();
  }
  function config(){
    ensure();
    if(!state.enabled)return {};
    const policy={};
    for(const {id} of accountForPlan().servants){
      const rule=state.policy[id];
      if(state.only&&!['must','prefer','exclude'].includes(rule?.mode))policy[id]={mode:'never',level:0};
      else if(rule)policy[id]={...rule};
    }
    const runs=$('mode').value==='runs';
    return {advanced:{policy,minEarners:runs?state.minEarners:0,goal:runs?state.goal:'normal',ratio:state.ratio,
      keep:state.keep,switching:runs?state.switching:'normal'}};
  }
  function btn(label,fn){
    const b=element('button',label);b.type='button';b.onclick=fn;return b;
  }
  function menu(label,options,value,fn){
    const s=element('select');s.setAttribute('aria-label',label);
    for(const [v,n] of options)s.add(new Option(n,v));
    s.value=value;s.onchange=()=>fn(s.value);return s;
  }
  function check(label,key){
    const l=element('label','','check'),c=element('input');c.type='checkbox';c.id='adv-'+key;c.checked=!!state[key];
    c.onchange=()=>{state[key]=c.checked;save();draw();};l.append(c,element('span',label));return l;
  }
  function group(title,key,options){
    const row=element('div','','adv-group'),list=element('div','','adv-chips');
    row.append(element('strong',title),list);
    for(const [v,label] of options){
      const b=btn(label,()=>{state[key]=v;save();draw();});b.dataset.choice=key+'-'+v;
      b.setAttribute('aria-pressed',String(state[key]===v));list.append(b);
    }
    return row;
  }
  function change(id,mode,level){
    if(mode==='auto'&&!level)delete state.policy[id];
    else state.policy[id]={mode,level};
  }
  function visible(){
    return rows.filter(p=>(filter==='all'||filter==='proposed'&&proposed.has(p.id)||filter==='edited'&&state.policy[p.id]||
      filter==='r'+p.rarity||filter==='c'+p.cls)&&(!query||p.name.toLowerCase().includes(query)||String(p.id)===query));
  }
  function people(){
    const matches=visible(), list=$('adv-list');
    if(offset>=matches.length)offset=0;
    list.replaceChildren();
    $('adv-count').textContent=matches.length?'共 '+matches.length+' 位 · '+(offset+1)+'–'+Math.min(matches.length,offset+pageSize):'没有符合筛选的从者';
    $('adv-back').disabled=offset===0;$('adv-more').disabled=offset+pageSize>=matches.length;
    for(const p of matches.slice(offset,offset+pageSize)){
      const entry=element('div','','adv-person'),title=element('div','','adv-who');
      const rule=state.policy[p.id]??{mode:'auto',level:0};
      const hint=proposed.has(p.id)?' · 原方案 '+proposed.get(p.id)+' 个梦火':'';
      title.append(element('strong',p.name),element('small',(p.rarity??'—')+'★ · '+p.rank+' 绊 · 已开放 '+p.maxRank+hint));
      const modes=element('div','','adv-chips');
      for(const [v,label] of choices){
        const b=btn(label,()=>{change(p.id,v,v==='never'||v==='exclude'?0:rule.level);save();people();});
        b.setAttribute('aria-pressed',String(rule.mode===v));b.setAttribute('aria-label',p.name+' '+label);modes.append(b);
      }
      const limit=menu(p.name+' 梦火上限',[[0,rule.mode==='must'?'必须 15 绊':'不限上限'],...[10,11,12,13,14,15].map(n=>[n,(rule.mode==='must'?'达到 ':'最多 ')+n+' 绊'])],rule.level,
        v=>{change(p.id,rule.mode,+v);save();people();});
      limit.disabled=rule.mode==='never'||rule.mode==='exclude';
      entry.append(cardPortrait('portraits/svt-'+p.id+'.png'),title,modes,limit);list.append(entry);
    }
  }
  function draw(){
    rows=accountForPlan().servants.map(p=>{
      const data=personInfo.get(p.id);
      return data?{...p,name:personName(p.id),cls:exclusionClassId(data.classId),rarity:engine.servantRarity(data)}:null;
    }).filter(Boolean).sort((a,b)=>Number(proposed.has(b.id))-Number(proposed.has(a.id))||b.rank-a.rank||a.id-b.id);
    const top=element('div','','adv-toolbar');
    top.append(check('启用进阶规划','enabled'),element('span','按账号和关卡在本机保存。关闭后沿用常规规划。','note'));
    host.replaceChildren(top);
    if(!state.enabled)return;
    if($('mode').value==='runs'){
      host.append(group('主目标','goal',types));
      if(['ten','nine'].includes(state.goal))host.append(group('优先场次','ratio',[[30,'三成'],[50,'一半'],[100,'全部']]),
        element('p','前段优先冲目标，其余场次偏向 15 绊。以原有梦火预算为限。','note'));
      host.append(group('换队方式','switching',[['normal','收益优先'],['fewer','减少换人'],['lazy','懒人模式']]));
      if(state.switching!=='normal')host.append(group('主目标最低保留','keep',[75,80,85,90,100].map(n=>[n,n+'%'])));
      host.append(group('有效吃绊人数下限','minEarners',[[0,'不限'],...[1,2,3,4,5].map(n=>[n,n+' 人'])]),
        element('p','选择 3 人时，若剩余各局都只有 1～2 名自有从者能获得有效羁绊，会提前结束规划。局数仍受 AP 和原上限约束。','note'));
    }else host.append(element('p','切换到指定局数模式还可设置目标偏好、换队方式和有效吃绊人数下限。','note'));
    const heading=element('div','','adv-toolbar');heading.append(element('h3','梦火与出场'),check('仅允许「尽量」和「必须」使用新梦火','only'));
    host.append(heading,element('p','「尽量」优先分配自动预算。「必须」指定达成等级，默认 15 绊。「不喂」仍可上场。「不上场」排除编入。规划不等于授权消耗。','note'));
    const tools=element('div','','adv-toolbar');
    const opts=[['all','全部从者'],['proposed','原方案要喂的从者'],['edited','已调整的从者'],
      ...[...new Set(rows.map(p=>p.rarity))].sort((a,b)=>b-a).map(n=>['r'+n,n+' 星']),
      ...[...new Set(rows.map(p=>p.cls))].sort((a,b)=>a-b).map(c=>['c'+c,globalThis.BOND_QUEST_CLASSES?.icons?.[c]?.label||'职阶 '+c])];
    const select=menu('筛选从者',opts,filter,v=>{filter=v;offset=0;people();});select.id='adv-filter';
    const search=element('input');search.type='search';search.placeholder='搜索姓名或编号';search.value=query;search.id='adv-search';
    search.oninput=()=>{query=search.value.trim().toLowerCase();offset=0;people();};
    function batch(mode){
      const matches=visible();if(!matches.length)return;
      if(matches.length>1&&!confirm('将全部 '+matches.length+' 位筛选结果改成「'+choices.find(([v])=>v===mode)[1]+'」并重置上限？'))return;
      for(const p of matches)change(p.id,mode,0);
      save();people();
    }
    tools.append(select,search,btn('筛选结果不喂',()=>batch('never')),btn('筛选结果不上场',()=>batch('exclude')),btn('恢复自动',()=>batch('auto')));
    const nav=element('div','','adv-toolbar'),count=element('span','','note'),back=btn('上一页',()=>{offset-=pageSize;people();}),more=btn('下一页',()=>{offset+=pageSize;people();});
    count.id='adv-count';back.id='adv-back';more.id='adv-more';nav.append(count,back,more);
    const list=element('div');list.id='adv-list';host.append(tools,nav,list);
    people();
  }
  function report(plan,cfg){
    ensure();proposed.clear();
    for(const event of plan.feeds??[])proposed.set(event.id,(proposed.get(event.id)||0)+1);
    const note=$('adv-result');
    note.hidden=!cfg.advanced;
    note.textContent=plan.advancedNote||'已应用进阶规划。可点「调整方案」修改后重新计算。';
    if(panel.open)draw();
  }
  $('adv-edit').onclick=()=>{
    if(globalThis.rotationUI?.busy()||worker)return;
    ensure();showPlannerTab(false);
    state.enabled=true;filter=proposed.size?'proposed':'all';offset=0;query='';
    panel.open=true;draw();save();panel.scrollIntoView({block:'start'});
  };
  panel.ontoggle=()=>{if(panel.open){ensure();draw();}};
  $('mode').addEventListener('change',()=>{if(panel.open)draw();});
  $('quest').addEventListener('change',()=>{ensure();if(panel.open)draw();});
  host.addEventListener('input',ev=>ev.stopPropagation());
  globalThis.bondAdvanced={config,report,reload:()=>{ensure();if(panel.open)draw();}};
  ensure();
})();
