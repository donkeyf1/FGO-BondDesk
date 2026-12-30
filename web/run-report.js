/* 只呈现本次运行的数值，分享图不读取账号、方案、日志、路径或游戏画面。 */
(() => {
  'use strict';
  const phases=new Map([['done','已完成'],['paused','已暂停'],['error','异常暂停']]);
  const supplies=[['gold','金苹果'],['silver','银苹果'],['blue','青铜苹果'],['copper','赤铜苹果'],['stones','补给用圣晶石']];
  const valid=n=>Number.isSafeInteger(n)&&n>=0;
  const count=(n,unit)=>valid(n)?n.toLocaleString('zh-CN')+' '+unit:'—';
  function duration(ms){
    if(!valid(ms))return '—';
    const s=Math.floor(ms/1000);
    return [Math.floor(s/3600),Math.floor(s/60)%60,s%60].map(n=>String(n).padStart(2,'0')).join(':');
  }
  function supplyLine(r){
    const amounts=r.apples;
    const parts=[];
    if(amounts){
      for(const [key,label] of supplies){
        if(valid(amounts[key])&&amounts[key]>0)parts.push(label+' × '+amounts[key]);
      }
    }
    if(r.applesEstimated&&parts.length)parts.push('含估算');
    if(valid(r.applesUnknown)&&r.applesUnknown)parts.push(count(r.applesUnknown,'次数量未知'));
    if(parts.length)return parts.join('　');
    return amounts&&supplies.every(([key])=>amounts[key]===0)?'未使用':'—';
  }
  function summary(widget,key,latest){
    const r=widget?.report;
    if(!key||widget?.key!==key||widget.running||!phases.has(r?.phase))return null;
    const synced=valid(widget.completed)&&latest?.completed===widget.completed;
    const gain=(field,unit)=>{
      const a=r.seed?.[field], b=latest?.[field];
      return synced&&valid(a)&&valid(b)&&b>=a?count(b-a,unit):'—';
    };
    return {
      phase:phases.get(r.phase),runs:count(r.runs,'局'),time:duration(r.elapsedMs),
      gains:[['圣晶石',gain('quartz','个')],['羁绊礼装',gain('cards','张')],['已用梦火',gain('lanterns','个')]],
      supply:supplyLine(r),
      stats:[['含补刷',count(r.extra,'局')],['提前收段节省',count(r.skipped,'局')],['切换编队',count(r.switches,'次')],
             ['卡顿记录',count(r.stalls,'次')],['中断恢复',count(r.recovered,'次')],['AI 介入',count(r.aiCalls,'次')],['AI 恢复',count(r.aiResolved,'次')]],
      note:'圣晶石和羁绊礼装按结算估算。缺少同步数据时显示「—」。'
    };
  }
  function paint(canvas,data){
    // 采用独立画布，只绘制白名单中的汇总数字，导出不依赖 DOM 截图和网络资源。
    const width=960,height=704;
    canvas.width=width*2;
    canvas.height=height*2;
    const ctx=canvas.getContext('2d');
    ctx.scale(2,2);
    function box(x,y,w,h,color){
      ctx.fillStyle=color;
      ctx.fillRect(x,y,w,h);
    }
    const ink='#182b3d',muted='#586e7b',accent='#115950';
    function text(value,x,y,size,color,weight=400,max=width-88){
      ctx.font=weight+' '+size+'px "Segoe UI","Microsoft YaHei UI",sans-serif';
      ctx.fillStyle=color;
      ctx.fillText(value,x,y,max);
    }
    box(0,0,width,height,'#fff');
    box(0,0,width,180,accent);
    text('羁绊手帐   /   本次运行报告',44,52,23,'#cbefdf',600);
    text(data.phase,775,52,22,'#fff',600,138);
    text('实刷 '+data.runs,44,134,52,'#fff',700,492);
    text('用时  '+data.time,585,132,31,'#fff',600,330);
    function metrics(items,top,cols,size){
      const cell=(width-72)/cols;
      items.forEach(([label,value],i)=>{
        const x=44+cell*(i%cols),y=top+96*Math.floor(i/cols);
        text(label,x,y,19,muted,400,cell-18);
        text(value,x,y+42,size,cols===3?accent:ink,650,cell-18);
      });
    }
    metrics(data.gains,235,3,34);
    box(44,310,872,70,'#eef7f5');
    text('AP 补给',62,352,20,accent,650);
    text(data.supply,166,352,20,ink,400,730);
    metrics(data.stats,430,4,27);
    box(44,604,872,1,'#dbe3e7');
    text(data.note,44,658,18,muted,400,650);
    text('BondDesk  ·  donkey',694,658,20,accent,600,222);
  }
  async function exportPng(data){
    const canvas=document.createElement('canvas');
    paint(canvas,data);
    const png=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
    if(!png)throw new Error();
    downloadBlob(png,'羁绊手帐-本次运行报告.png');
  }
  function node(tag,text,cls){
    const item=document.createElement(tag);
    if(text!=null)item.textContent=text;
    if(cls)item.className=cls;
    return item;
  }
  function metrics(items,cls){
    const list=node('dl',null,cls);
    for(const [title,value] of items){
      const row=node('div');
      row.append(node('dt',title),node('dd',value));
      list.append(row);
    }
    return list;
  }
  let lastJob='',lastContent='';
  function render(widget,key,latest){
    const panel=document.getElementById('rot-report');
    if(!panel)return;
    const data=summary(widget,key,latest);
    if(!data){
      if(!panel.hidden)panel.hidden=true;
      if(lastJob)panel.replaceChildren();
      lastJob=lastContent='';
      return;
    }
    const job=JSON.stringify([widget.key,widget.job]);
    const signature=JSON.stringify(data);
    if(job===lastJob&&signature===lastContent&&!panel.hidden)return;
    const head=node('summary','本次运行报告');
    head.append(node('span',[data.phase,'实刷 '+data.runs,data.time].join(' · ')));
    const body=node('div',null,'report-body');
    const supply=node('p',null,'report-supply');
    supply.append(node('strong','AP 补给'),node('span',data.supply));
    const footer=node('div',null,'report-footer');
    const button=node('button','导出报告 PNG');
    const alert=node('span');
    alert.setAttribute('role','alert');
    button.type='button';
    button.onclick=async()=>{
      button.disabled=true;
      alert.textContent='';
      try{await exportPng(data);}
      catch{alert.textContent='导出失败，请重试。';}
      finally{button.disabled=false;}
    };
    footer.append(node('span',data.note),alert,button);
    body.append(metrics(data.gains,'report-gains'),supply,metrics(data.stats),footer);
    panel.replaceChildren(head,body);
    if(job!==lastJob)panel.open=true;
    panel.hidden=false;
    lastJob=job;
    lastContent=signature;
  }
  globalThis.BDReport={render};
})();
