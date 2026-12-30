/* SPDX-License-Identifier: AGPL-3.0-or-later */
(() => {
  'use strict';
  const host=document.getElementById('rot-embers');
  if(!host)return;
  function el(tag,cls='',text=''){
    const node=document.createElement(tag);
    if(cls)node.className=cls;
    if(text)node.textContent=text;
    return node;
  }
  function checkbox(id,text,checked=false){
    const label=el('label','check');
    const box=el('input');
    box.type='checkbox';
    box.id='ember-'+id;
    box.autocomplete='off';
    box.checked=checked;
    label.append(box,el('span','',text));
    return {box,label};
  }

  const header=el('div','rotation-row');
  header.append(el('strong','','背包满时处理种火'),el('span','rotation-tag','BBC 搓丸子'));
  const note=el('p','note');
  note.id='ember-note';
  note.setAttribute('role','status');
  function group(id,title,help){
    const box=el('div','ember-group');
    box.setAttribute('role','group');
    box.setAttribute('aria-label',title);
    const line=el('div','rotation-row');
    const controls=el('div','ember-checks');
    const three=id==='sell'?checkbox(id+'3','3星狗粮'):null;
    if(three)controls.append(three.label);
    const four=checkbox(id+'4','4星狗粮'),five=checkbox(id+'5','5星狗粮');
    controls.append(four.label,five.label);
    line.append(el('strong','',title),controls);
    box.append(line,el('p','note',help));
    return {box,three:three?.box,four:four.box,five:five.box};
  }
  const sale=group('sell','自动贩卖选项','勾选任一星级，也会贩卖更低星级的种火。勾选 3 星包含 1、2 星。');
  const store=group('store','保存狗粮到保管室','勾选 4 星会同时存放 5 星。可以单独存放 5 星。');
  const first=checkbox('train-first','优先强化，剩余种火再按设置存放');
  const qp=checkbox('qp-overflow','QP 溢出时仍允许贩卖');
  const warning=el('div','ember-warning');
  const risk=el('p');
  risk.id='ember-risk';
  const auth=checkbox('authorize','我了解变还无法撤销，允许 BBC 按以上范围自动变还种火');
  auth.box.setAttribute('aria-describedby',risk.id);
  warning.append(risk,auth.label);
  sale.box.append(qp.label,warning);
  const trainBox=el('div','ember-group train-box');
  const enable=checkbox('train','自动喂从者');
  const editor=el('div');
  const rows=el('div');
  const add=el('button','rotation-button','选择强化从者');
  add.type='button';add.id='bd-open';
  const trainHelp=el('p','note','请在游戏中开启自动推荐并选好种火星级。BBC 按推荐结果直接强化，手帐不逐张核对。读到新等级后更新，未读到时继续运行。单批或大成功可能超过目标等级，不会自动再临或使用圣杯。');
  const capRow=el('div','train-cap');
  const capLabel=el('label');
  const cap=el('input');
  cap.id='ember-train-limit';
  // 保留无效输入，避免浏览器把非法数字读作空值而解除限额。
  cap.type='text';cap.inputMode='numeric';cap.autocomplete='off';cap.placeholder='不限';
  capLabel.append(el('span','','每次满仓处理上限'),cap,el('span','','张'));
  const capHelp=el('span','note','强化、存放和变还共用，留空不限。');
  capHelp.id='ember-train-help';
  const capError=el('p','train-error','处理上限请填 1 至 99999 的整数，或留空不限。');
  capError.id='ember-train-error';
  capError.setAttribute('role','alert');
  cap.setAttribute('aria-describedby',capHelp.id+' '+capError.id);
  capRow.append(capLabel,capHelp);
  const trainAuth=checkbox('train-authorize','允许 BBC 按上述顺序和目标等级自动强化，消耗种火和 QP');
  const trainingOn=()=>enable.box.checked;
  const storing=()=>store.four.checked||store.five.checked;
  const selling=()=>sale.three.checked||sale.four.checked||sale.five.checked;
  const active=()=>trainingOn()||storing()||selling();
  const controls=[store.four,store.five,sale.three,sale.four,sale.five,qp.box,enable.box,first.box,auth.box,trainAuth.box,cap];
  const trainFirst=()=>trainingOn()&&storing()&&first.box.checked;
  let targets=[], disabled=false, approved='', trainingApproved='', last=null;
  function syncRoster(){
    const own=BDShelf.roster();
    add.textContent=targets.length?'编辑强化顺序（'+targets.length+' / 20）':'选择强化从者';
    add.disabled=disabled||!own.size;
    rows.replaceChildren();
    if(!own.size){rows.append(el('p','note','请先同步账号，选择列表只显示已持有的从者。'));return}
    rows.append(BDShelf.queue(targets,own,()=>{if(!disabled)commit()},disabled));
  }
  add.onclick=()=>{
    if(disabled)return;
    BDShelf.picker(targets,value=>{
      if(disabled)return;
      targets=value;
      commit();
    });
  };
  editor.append(add,rows,trainHelp,first.label,trainAuth.label);
  trainBox.append(enable.label,editor);
  host.replaceChildren(header,capRow,capError,note,store.box,trainBox,sale.box);

  function training(){
    return trainingOn()?targets.map(t=>({...t})):[];
  }
  function storeStars(){
    return store.four.checked?[4,5]:[5];
  }
  function saleStars(){
    return sale.five.checked?[4,5]:sale.four.checked?[4]:[3];
  }
  function saleRange(){
    return sale.five.checked?'全部一至五星':sale.four.checked?'一至四星':'一至三星';
  }
  function totalLimit(){
    if(!active()||cap.value==='')return 0;
    return /^[1-9]\d{0,4}$/.test(cap.value)?Number(cap.value):null;
  }
  function limitText(){
    const limit=totalLimit();
    if(limit===null)return '请修改处理上限。';
    return limit?'每次满仓合计最多处理 '+limit+' 张，达到上限即结束本次处理，下次满仓重新计数。':'每次满仓不限张数。';
  }
  // 两项授权都受总上限约束，不能在清空或改大上限时沿用旧许可。
  function saleSignature(limit=totalLimit()){
    return 'bbc3/sell/'+(storing()?storeStars().join('+'):'none')+'/'+saleStars().join('+')+'/'+Number(qp.box.checked)+(trainFirst()?'/first':'')+(limit?'/limit/'+limit:'');
  }
  function trainingSignature(){
    const limit=totalLimit();
    return 'bbc3/train/'+JSON.stringify(targets.map(t=>[t.id,t.level]))+(limit?'/limit/'+limit:'')+(trainFirst()?'/first':'');
  }
  function options(forStorage=false){
    const limit=totalLimit();
    if(limit===null&&!forStorage)throw new Error(capError.textContent);
    const mode=selling()?(storing()?'both':'sell'):storing()?'store':trainingOn()?'train':'stop';
    const stars=selling()?saleStars():storing()?storeStars():trainingOn()?[4,5]:[4];
    const o={mode,stars,limit:limit??0,authorized:limit!==null&&selling()&&auth.box.checked&&approved===saleSignature()};
    if(mode!=='stop')o.nativeBBC=true;
    if(mode==='both')o.storeStars=storeStars();
    if(selling())o.qpOverflow=qp.box.checked;
    if(trainFirst())o.trainFirst=true;
    if(trainingOn()&&limit!==null&&targets.length&&trainAuth.box.checked&&trainingApproved===trainingSignature()){
      o.trainAuthorized=true;
    }
    return o;
  }
  // 单独保存当前账号的勾选和授权范围。后端只接收 options()。
  function preferences(){
    const saved={...options(true),trainEnabled:trainingOn(),saleScope:approved,trainingScope:trainingApproved};
    // 即使关闭强化，存放和变还仍要受同一个限额约束。保留未填完的输入。
    if((!active()||totalLimit()===null)&&cap.value!=='')saved.limitDraft=cap.value;
    if(!trainingOn()&&(targets.length||cap.value!=='')){
      saved.trainDraft={targets:targets.map(({id,level})=>({id,level})),limitText:cap.value};
    }
    return saved;
  }
  function saleText(){
    return (storing()?'保管室满后，':'')+'BBC 搓丸子会变还'+saleRange()+'种火'+(totalLimit()===0?'，不限张数':'')+'。'+
      (qp.box.checked?'允许 QP 溢出，超出上限的部分会损失。':'QP 溢出时不再贩卖。')+
      '周回中可多次触发，变还后无法找回。';
  }
  function describe(){
    const actions=[];
    const archive='BBC 将'+(store.four.checked?'四、五星':'五星')+'种火放入保管室。';
    if(storing()&&!trainFirst())actions.push(archive);
    if(trainingOn()){
      actions.push((storing()&&!trainFirst()?'保管室满后，':'')+'BBC 强化指定从者，消耗游戏自动推荐的种火和 QP。');
    }
    if(trainFirst())actions.push(archive);
    if(selling())actions.push(saleText());
    if(!actions.length)return '背包满时暂停，请手动清理后继续。';
    if(!selling())actions.push('无法腾出空间时暂停。');
    return limitText()+actions.join('');
  }
  function block(value){
    const changed=disabled!==!!value;
    disabled=!!value;
    for(const box of controls)box.disabled=disabled;
    first.box.disabled=disabled||!storing()||!trainingOn();
    if(changed){if(disabled)document.getElementById('bd-picker')?.close();syncRoster();}
    qp.box.disabled=disabled||!selling();
    auth.box.disabled=qp.box.disabled||totalLimit()===null;
    cap.disabled=disabled||!active();
    trainAuth.box.disabled=disabled||!trainingOn()||!targets.length||totalLimit()===null;
  }
  function render(){
    editor.hidden=!trainingOn();
    first.label.hidden=!storing();
    const limit=totalLimit();
    capError.hidden=limit!==null;
    cap.setAttribute('aria-invalid',String(limit===null));
    syncRoster();
    warning.hidden=!selling();
    const order=[];
    if(storing())order.push('存放'+(store.four.checked?'四、五星':'五星'));
    if(trainingOn())order.push('强化指定从者');
    if(trainFirst())order.reverse();
    if(selling())order.push('变还'+saleRange());
    note.textContent=order.length?'满仓处理顺序为'+order.join(' → ')+'。'+limitText():'未勾选任何选项，满仓时暂停任务。';
    risk.textContent=selling()?saleText()+(limit?'仅使用剩余处理额度。':''):'';
    block(disabled);
  }
  function validStars(list){
    return Array.isArray(list)&&list.length>0&&list.length<=2&&new Set(list).size===list.length&&
      list.every(n=>n===4||n===5);
  }
  function restore(saved,team=[]){
    const valid=saved&&['stop','train','store','sell','both'].includes(saved.mode)&&
      (validStars(saved.stars)||(['sell','both'].includes(saved.mode)&&Array.isArray(saved.stars)&&
        saved.stars.length===1&&saved.stars[0]===3&&saved.nativeBBC===true))&&
      typeof saved.authorized==='boolean'&&
      (Object.hasOwn(saved,'nativeBBC')?saved.nativeBBC===true&&saved.mode!=='stop':[63,105,0].includes(saved.limit))&&
      (!Object.hasOwn(saved,'storeStars')||saved.mode==='both'&&validStars(saved.storeStars)&&saved.storeStars.includes(5));
    const o=valid?saved:{mode:'stop',stars:[]};
    // 旧配置共用 stars。迁移选项和名单，但旧版许可不能授权新的独立范围。
    const storage=o.mode==='both'||o.mode==='store'?o.storeStars??o.stars:[];
    const sold=o.mode==='both'||o.mode==='sell'?o.stars:[];
    store.four.checked=storage.includes(4);
    store.five.checked=storage.length>0;
    sale.three.checked=sold.length>0;
    sale.four.checked=sold.includes(4)||sold.includes(5);
    sale.five.checked=sold.includes(5);
    qp.box.checked=selling()&&o.nativeBBC===true&&o.qpOverflow===true;
    targets=(valid&&Array.isArray(team)?team:[]).filter(t=>Number.isSafeInteger(t?.id)&&t.id>0)
      .map(t=>({id:t.id,level:t.level}));
    enable.box.checked=o.mode!=='stop'&&o.trainEnabled!==false&&
      (o.mode==='train'||o.trainEnabled===true||targets.length>0);
    first.box.checked=trainingOn()&&storing()&&o.trainFirst===true;
    const oldCap=Object.hasOwn(o,'trainLimit');
    const capValid=v=>Number.isSafeInteger(v)&&v>=0&&v<=99999;
    const validCap=o.nativeBBC!==true||(capValid(o.limit)&&(!oldCap||(capValid(o.trainLimit)&&(!o.limit||o.limit===o.trainLimit))));
    const effective=o.nativeBBC===true&&validCap?(o.limit||o.trainLimit||0):0;
    cap.value=!validCap?'?':effective?String(effective):typeof o.limitDraft==='string'?o.limitDraft:'';
    if(o.trainEnabled===false){
      const draft=o.trainDraft;
      targets=[];
      if(Array.isArray(draft?.targets)&&typeof draft.limitText==='string'&&
          draft.targets.every(t=>Number.isSafeInteger(t?.id)&&t.id>0)&&
          BDShelf.validTargets(draft.targets,BDShelf.roster())){
        targets=draft.targets.map(({id,level})=>({id,level}));
        // 保留未完成的输入，重新勾选时仍走原有校验，不将错误输入当成无限额。
        if(!cap.value)cap.value=draft.limitText;
      }
    }
    const current=validCap&&totalLimit()!==null&&o.nativeBBC===true&&(o.mode!=='both'||!!o.storeStars)&&
      (!selling()||typeof o.qpOverflow==='boolean');
    // 旧版的强化上限迁移为总上限，只收紧原先不限量的变还许可。
    auth.box.checked=current&&selling()&&o.authorized&&(o.saleScope===saleSignature()||
      (oldCap&&o.limit===0&&effective>0&&o.saleScope===saleSignature(0)));
    trainAuth.box.checked=current&&validCap&&trainingOn()&&targets.length>0&&o.trainAuthorized===true&&
      o.trainingScope===trainingSignature();
    approved=auth.box.checked?saleSignature():'';
    trainingApproved=trainAuth.box.checked?trainingSignature():'';
    remember();
    render();
  }
  function remember(){
    last={settings:preferences(),team:training()};
  }
  function commit(){
    if(!selling())qp.box.checked=false;
    if(!selling()||totalLimit()===null||approved!==saleSignature())approved='';
    if(!trainingOn()||totalLimit()===null||!targets.length||trainingApproved!==trainingSignature())trainingApproved='';
    auth.box.checked=!!approved;
    trainAuth.box.checked=!!trainingApproved;
    remember();
    render();
    globalThis.emberUI.onchange?.();
  }
  for(const control of controls){
    control.onchange=()=>{
      if(disabled||control.disabled){restore(last.settings,last.team);return;}
      // 显示 BBC 实际覆盖的星级。撤销必选星级时一并关闭依赖项。
      if(control===store.four&&store.four.checked)store.five.checked=true;
      if(control===store.five&&!store.five.checked)store.four.checked=false;
      if(!storing()||!trainingOn())first.box.checked=false;
      if(control===sale.five&&sale.five.checked)sale.four.checked=true;
      if(control===sale.three&&!sale.three.checked)sale.four.checked=false;
      if(sale.four.checked)sale.three.checked=true;
      else sale.five.checked=false;
      if(control===auth.box)approved=auth.box.checked?saleSignature():'';
      if(control===trainAuth.box)trainingApproved=trainAuth.box.checked?trainingSignature():'';
      commit();
    };
  }
  cap.oninput=cap.onchange;
  restore(null);
  globalThis.emberUI={options,preferences,block,restore,describe,training,syncRoster};
})();
