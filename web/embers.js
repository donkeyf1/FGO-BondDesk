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
  const store=group('store','优先保存狗粮到保管室','勾选 4 星会同时存放 5 星。可以单独存放 5 星。');
  const sale=group('sell','自动贩卖选项','勾选任一星级，也会贩卖更低星级的种火。勾选 3 星包含 1、2 星。');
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
  const trainHelp=el('p','note','按游戏内自动配置选择种火星级。请开启自动推荐，四星、五星可单选或都选。若含其他素材，手帐将阻止提交。单批或大成功可能超过目标等级，不会自动再临或使用圣杯。');
  const capRow=el('div','train-cap');
  const capLabel=el('label');
  const cap=el('input');
  cap.id='ember-train-limit';
  // 保留无效输入，避免浏览器把非法数字读作空值而解除限额。
  cap.type='text';cap.inputMode='numeric';cap.autocomplete='off';cap.placeholder='不限';
  capLabel.append(el('span','','每次满仓强化上限'),cap,el('span','','张'));
  const capHelp=el('span','note','名单内所有从者合计，留空不限。');
  capHelp.id='ember-train-help';
  const capError=el('p','train-error','强化上限请填 1 至 99999 的整数，或留空不限。');
  capError.id='ember-train-error';
  capError.setAttribute('role','alert');
  cap.setAttribute('aria-describedby',capHelp.id+' '+capError.id);
  capRow.append(capLabel,capHelp);
  const capDetail=el('p','note','推荐数量超过剩余额度时，手帐联动会尝试减少选材，无法安全减少时不提交。下次满仓重新计数。限额不影响存放和已授权的贩卖。');
  const trainAuth=checkbox('train-authorize','允许 BBC 按上述顺序、目标等级和强化上限自动强化，消耗种火和 QP');
  const trainingOn=()=>enable.box.checked;
  const storing=()=>store.four.checked||store.five.checked;
  const selling=()=>sale.three.checked||sale.four.checked||sale.five.checked;
  const controls=[store.four,store.five,sale.three,sale.four,sale.five,qp.box,enable.box,auth.box,trainAuth.box,cap];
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
  editor.append(add,rows,trainHelp,capRow,capError,capDetail,trainAuth.label);
  trainBox.append(enable.label,editor);
  host.replaceChildren(header,note,store.box,trainBox,sale.box);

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
  function trainingLimit(){
    if(!trainingOn()||cap.value==='')return 0;
    return /^[1-9]\d{0,4}$/.test(cap.value)?Number(cap.value):null;
  }
  // 变还许可包含存放前提。强化许可跟随名单、次序、目标等级和每次满仓的总上限。
  function saleSignature(){
    return 'bbc3/sell/'+(storing()?storeStars().join('+'):'none')+'/'+saleStars().join('+')+'/'+Number(qp.box.checked);
  }
  function trainingSignature(){
    const limit=trainingLimit();
    return 'bbc3/train/'+JSON.stringify(targets.map(t=>[t.id,t.level]))+(limit?'/limit/'+limit:'');
  }
  function options(forStorage=false){
    const limit=trainingLimit();
    if(limit===null&&!forStorage)throw new Error(capError.textContent);
    const mode=selling()?(storing()?'both':'sell'):storing()?'store':trainingOn()?'train':'stop';
    const stars=selling()?saleStars():storing()?storeStars():trainingOn()?[4,5]:[4];
    const o={mode,stars,limit:0,authorized:selling()&&auth.box.checked&&approved===saleSignature()};
    if(mode!=='stop')o.nativeBBC=true;
    if(mode==='both')o.storeStars=storeStars();
    if(selling())o.qpOverflow=qp.box.checked;
    if(limit)o.trainLimit=limit;
    if(trainingOn()&&limit!==null&&targets.length&&trainAuth.box.checked&&trainingApproved===trainingSignature()){
      o.trainAuthorized=true;
    }
    return o;
  }
  // 单独保存当前账号的勾选和授权范围。后端只接收 options()。
  function preferences(){
    return {...options(true),trainEnabled:trainingOn(),saleScope:approved,trainingScope:trainingApproved};
  }
  function saleText(){
    return (storing()&&!trainingOn()?'保管室满后，':'')+'BBC 搓丸子会变还'+saleRange()+'种火，不限张数。'+
      (qp.box.checked?'允许 QP 溢出，超出上限的部分会损失。':'QP 溢出时不再贩卖。')+
      '周回中可多次触发，变还后无法找回。';
  }
  function describe(){
    const actions=[];
    if(storing())actions.push('BBC 将'+(store.four.checked?'四、五星':'五星')+'种火放入保管室，不限张数。');
    if(trainingOn()){
      const limit=trainingLimit();
      actions.push((storing()?'保管室满后，':'')+'BBC 强化指定从者，消耗四、五星种火和 QP。'+
        (limit?'每次满仓整份强化名单合计最多用 '+limit+' 张，下次满仓重新计数。':'强化不限张数。'));
    }
    if(selling())actions.push(saleText());
    if(!actions.length)return '背包满时暂停，请手动清理后继续。';
    if(!selling())actions.push('无法腾出空间时暂停。');
    return actions.join('');
  }
  function block(value){
    const changed=disabled!==!!value;
    disabled=!!value;
    for(const box of controls)box.disabled=disabled;
    if(changed){if(disabled)document.getElementById('bd-picker')?.close();syncRoster();}
    qp.box.disabled=auth.box.disabled=disabled||!selling();
    cap.disabled=disabled||!trainingOn();
    trainAuth.box.disabled=cap.disabled||!targets.length||trainingLimit()===null;
  }
  function render(){
    editor.hidden=!trainingOn();
    const limit=trainingLimit();
    capError.hidden=limit!==null;
    cap.setAttribute('aria-invalid',String(limit===null));
    capDetail.hidden=!limit;
    syncRoster();
    warning.hidden=!selling();
    const order=[];
    if(storing())order.push('存放'+(store.four.checked?'四、五星':'五星'));
    if(trainingOn())order.push('强化指定从者'+(limit?'（每次满仓合计最多 '+limit+' 张）':limit===null?'（请修改上限）':'（不限张数）'));
    if(selling())order.push('变还'+saleRange());
    note.textContent=order.length?'满仓后由 BBC 处理，顺序为'+order.join(' → ')+'。':'未勾选任何选项，满仓时暂停任务。';
    risk.textContent=selling()?saleText():'';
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
      [63,105,0].includes(saved.limit)&&typeof saved.authorized==='boolean'&&
      (!Object.hasOwn(saved,'nativeBBC')||saved.nativeBBC===true&&saved.mode!=='stop'&&saved.limit===0)&&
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
    enable.box.checked=o.mode!=='stop'&&(o.mode==='train'||o.trainEnabled===true||targets.length>0);
    const validCap=!Object.hasOwn(o,'trainLimit')||Number.isSafeInteger(o.trainLimit)&&o.trainLimit>=0&&o.trainLimit<=99999;
    cap.value=trainingOn()&&validCap&&o.trainLimit?String(o.trainLimit):'';
    const current=o.nativeBBC===true&&(o.mode!=='both'||!!o.storeStars)&&
      (!selling()||typeof o.qpOverflow==='boolean');
    auth.box.checked=current&&selling()&&o.authorized&&o.saleScope===saleSignature();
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
    if(!selling()||approved!==saleSignature())approved='';
    if(!trainingOn()||trainingLimit()===null||!targets.length||trainingApproved!==trainingSignature())trainingApproved='';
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
