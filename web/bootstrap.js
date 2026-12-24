(()=>{
  'use strict';
  const key=location.hash.match(/^#launch=([0-9a-f]{64})$/);
  if(key){
    sessionStorage.setItem('desk-token',key[1]);
    history.replaceState(null,'','/');
  }
})();
