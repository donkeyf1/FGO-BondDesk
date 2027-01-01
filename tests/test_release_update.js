const test = require('node:test');
const assert = require('node:assert/strict');
const {label, primary, summary, message, notes} = require('../web/release-update.js');
const update = {current:'1.1.2',latest:'1.1.3',phase:'available',available:true,name:'BondDesk-1.1.3-win-x64.zip',size:500};

test('标题栏仅在有新正式版时显示更新目标',()=>{
  assert.equal(summary(update),'更新到 v1.1.3');
  assert.equal(label(update),'发现新版本');
  assert.deepEqual(primary(update),['download','下载更新']);
  assert.equal(summary({phase:'current',current:'1.1.3-beta',latest:'1.1.2'}),'暂无更新的正式版');
  assert.equal(summary({phase:'current',current:'1.1.3',latest:'1.1.3'}),'已是最新正式版');
});
test('未核实完整包时只支持检查和前往发布页',()=>{
  const fallback={...update,name:'',size:0};
  assert.equal(primary(fallback)[0],'check');
  assert.match(message(fallback),/GitHub/);
  assert.equal(primary({phase:'checking'}),null);
  assert.deepEqual(primary({phase:'error'}),['check','重新检查']);
});
test('下载可以取消和续传，校验完成后才显示重启更新',()=>{
  const active={...update,phase:'downloading',received:104};
  assert.equal(summary(active),'正在下载 20%');
  assert.equal(primary(active)[0],'cancel');
  assert.equal(primary({...active,phase:'verifying'})[0],'cancel');
  assert.equal(primary({...active,phase:'cancelled'})[1],'继续下载');
  assert.equal(primary({...active,phase:'error'})[1],'重试下载');
  assert.deepEqual(primary({...active,phase:'ready'}),['install','重启更新']);
  assert.match(message({...active,phase:'ready'}),/保留设置、方案和周回进度/);
  assert.match(message({...active,phase:'ready'}),/SHA-256/);
});
test('来自 GitHub 的正文不会变成可执行 HTML 或外部链接',t=>{
  const items=[];
  const stub=()=>({children:[],append(obj){this.children.push(obj);}});
  const saved=global.document;
  t.after(()=>{if(saved===undefined)delete global.document; else global.document=saved;});
  global.document={createElement(tag){
    assert.ok(['p','span','strong'].includes(tag));
    return {...stub(),tag,set innerHTML(_){throw Error('unsafe');}};
  }};
  notes({replaceChildren(){items.length=0},append(row){items.push(row);}},
        '- **变更** <img onerror=alert(1)> [发布](https://example.org)\n## 详情');
  assert.equal(items.length,2);
  assert.equal(items[0].children[0].tag,'strong');
  assert.equal(items[0].children[1].textContent,' <img onerror=alert(1)> 发布');
});
