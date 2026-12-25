/* SPDX-License-Identifier: AGPL-3.0-or-later */
(() => {
  'use strict';
  const host=document.getElementById('rot-embers');
  if(!host)return;
  const names={stop:'暂停任务',store:'存入保管室',sell:'变还',both:'先存入保管室，再变还'};
  function el(tag,cls='',text=''){
    const node=document.createElement(tag);
    if(cls)node.className=cls;
    if(text)node.textContent=text;
    return node;
  }
  function select(id,values){
    const node=el('select');
    node.id='ember-'+id;
    node.autocomplete='off';
    for(const [value,title] of values){
      const option=el('option','',title);
      option.value=String(value);
      node.append(option);
    }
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

  const header=el('label','rotation-row');
  const mode=select('mode',Object.entries(names));
  header.append(el('strong','','背包满时处理种火'),mode);
  const settings=el('div','ember-options');
  const stars=el('div','ember-stars');
  stars.setAttribute('role','group');
  stars.setAttribute('aria-label','处理的种火星级');
  const four=checkbox('star4','4 星',true), five=checkbox('star5','5 星');
  stars.append(el('span','','种火星级'),four.label,five.label);
  const limit=select('limit',[[63,'63 张'],[105,'105 张'],[0,'全部']]);
  const quantity=el('label','ember-limit');
  quantity.append(el('span','','每次上限'),limit);
  settings.append(stars,quantity);
  const note=el('p','note');
  note.id='ember-note';
  note.setAttribute('role','status');
  const warning=el('div','ember-warning');
  const risk=el('p');
  risk.id='ember-risk';
  const auth=checkbox('authorize','我了解变还无法撤销，允许按以上设置自动变还种火，直到我手动关闭');
  auth.box.setAttribute('aria-describedby',risk.id);
  warning.append(risk,auth.label);
  host.replaceChildren(header,settings,note,warning);

  let disabled=false, approved='', last=null;
  const selling=value=>value==='sell'||value==='both';
  function selected(){
    const stars=[];
    if(four.box.checked)stars.push(4);
    if(five.box.checked)stars.push(5);
    return stars;
  }
  function signature(){
    return [mode.value,selected().join('+'),limit.value].join('/');
  }
  function options(){
    return {mode:mode.value,stars:selected(),limit:Number(limit.value),
      authorized:selling(mode.value)&&auth.box.checked&&approved===signature()};
  }
  function scope(o){
    const rarity=o.stars.map(n=>n+' 星').join('、');
    return rarity+'种火，'+(o.limit?'每次最多 '+o.limit+' 张':'每次处理所有符合条件的种火');
  }
  function describe(){
    const o=options();
    if(o.mode==='stop')return '背包满时暂停任务，不自动处理种火。';
    const action=o.mode==='both'?'先存入保管室，空间不足时变还剩余种火':names[o.mode];
    return '背包满时'+action+'。仅处理 '+scope(o)+'。'+
      (selling(o.mode)?(o.authorized?'本次已授权自动变还。':'本次尚未授权变还。')+
        '变还无法撤销，周回中可多次触发。':'')+'识别失败时暂停。';
  }
  function block(value){
    disabled=!!value;
    mode.disabled=disabled;
    const stop=mode.value==='stop';
    for(const box of [four.box,five.box,limit])box.disabled=disabled||stop;
    auth.box.disabled=disabled||!selling(mode.value);
  }
  function render(message=''){
    const o=options();
    settings.hidden=o.mode==='stop';
    warning.hidden=!selling(o.mode);
    note.textContent=message||(o.mode==='stop'?'背包满时暂停，请手动清理后继续。':
      (o.mode==='both'?'先存入保管室，空间不足时才变还剩余种火。存入与变还共用每次上限。':
       o.mode==='store'?'保管室空间不足时暂停，不会变还。':'仅变还勾选星级的种火。')+
       '会清空原筛选，完成后恢复原列数。没有匹配种火或识别失败时暂停。');
    risk.textContent='仅处理 '+scope(o)+'。周回中可多次触发，变还后无法找回。';
    block(disabled);
  }
  function restore(saved){
    const valid=saved&&Object.hasOwn(names,saved.mode)&&typeof saved.mode==='string'&&
      Array.isArray(saved.stars)&&saved.stars.length>0&&saved.stars.length<=2&&
      new Set(saved.stars).size===saved.stars.length&&saved.stars.every(n=>n===4||n===5)&&
      [63,105,0].includes(saved.limit)&&typeof saved.authorized==='boolean';
    const o=valid?saved:{mode:'stop',stars:[4],limit:63,authorized:false};
    mode.value=o.mode;
    limit.value=String(o.limit);
    four.box.checked=o.stars.includes(4);
    five.box.checked=o.stars.includes(5);
    auth.box.checked=selling(o.mode)&&o.authorized;
    approved=auth.box.checked?signature():'';
    last=options();
    render();
  }
  function commit(){
    approved=selling(mode.value)&&auth.box.checked?signature():'';
    auth.box.checked=!!approved;
    last=options();
    render();
    globalThis.emberUI.onchange?.();
  }
  for(const control of [mode,limit,four.box,five.box]){
    control.onchange=()=>{
      if(disabled){restore(last);return;}
      if(!selected().length){
        restore(last);
        render('请至少保留一个星级。若只处理另一星级，请先勾选该项。');
        return;
      }
      const o=options();
      if(last.authorized&&selling(o.mode)){
        const broader=o.stars.some(n=>!last.stars.includes(n))||
          (o.limit||Infinity)>(last.limit||Infinity)||(last.mode==='both'&&o.mode==='sell');
        if(broader&&!confirm('将扩大自动变还范围。'+names[o.mode]+'，'+scope(o)+
          '。变还无法撤销，后续周回也会沿用。确定修改吗？')){
          restore(last);
          return;
        }
      }
      commit();
    };
  }
  auth.box.onchange=()=>{
    if(disabled||!selling(mode.value)){restore(last);return;}
    commit();
  };
  restore(null);
  globalThis.emberUI={options,block,restore,describe};
})();
