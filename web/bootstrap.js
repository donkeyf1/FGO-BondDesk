(()=>{
  'use strict';
  const key=location.hash.match(/^#launch=([0-9a-f]{64})$/);
  if(key){
    sessionStorage.setItem('desk-token',key[1]);
    history.replaceState(null,'','/');
  }
  // 每份文档独立登记。最小化、切换标签和取消关窗都不会发送退出通知。
  const token=sessionStorage.getItem('desk-token');
  if(!/^[0-9a-f]{64}$/.test(token||''))return;
  let page='',heartbeat;
  function signal(op,keepalive=true){
    void fetch('/api/rotation',{method:'POST',credentials:'omit',redirect:'error',
      cache:'no-store',referrerPolicy:'no-referrer',keepalive,
      headers:{'Content-Type':'application/json','X-Plan-Key':token},
      body:JSON.stringify({op,window:page})
    }).then(r=>{if(r.status===410||r.status===403)clearInterval(heartbeat);}).catch(()=>{});
  }
  function attach(){
    if(page)return;
    page=Array.from(crypto.getRandomValues(new Uint8Array(16)),v=>v.toString(16).padStart(2,'0')).join('');
    signal('window-open');
    heartbeat=setInterval(()=>signal('window-open',false),30000);
  }
  addEventListener('pagehide',()=>{
    if(!page)return;
    clearInterval(heartbeat);
    signal('window-close');
    page='';
  });
  addEventListener('pageshow',attach);
  attach();
})();
