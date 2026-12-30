const test=require('node:test');
const assert=require('node:assert/strict');
const js=require('node:fs').readFileSync(require('node:path').join(__dirname,'../web/actions.js'),'utf8');
const part=(a,b)=>js.slice(js.indexOf(a),js.indexOf(b,js.indexOf(a)));
const {suggestScripts}=new Function(part('function suggestScripts(','function rememberScripts(')+';return {suggestScripts}')();
test('只为所选范围内未手选的队伍启用自动匹配，明确沿用第一标签页也不会被替换',()=>{
 const select=new Function(part('function scriptSelection(','function rememberScripts(')+'return scriptSelection;')();
 const manual={formation:2,name:'手选.json',digest:'1'};
 const bindings=new Map([[2,manual],[4,{...manual,formation:4}],[5,{...manual,formation:5,auto:true}]]);
 const run=enabled=>select(new Set([1,2,3,5]),enabled,bindings,new Set([3]));
 assert.deepEqual(run(true),{scripts:[manual],autoFormations:[1,5]});
 assert.deepEqual(run(false),{scripts:[manual],autoFormations:[]});
 assert.deepEqual(select(new Set([1]),true,new Map(),new Set()),{scripts:[],autoFormations:[1]});
});
test('自动匹配五队，顺序和文件名无关，同一队覆盖全部出场段',()=>{
 const steps=[0,1,2,3,4,0].map(formationIndex=>({runs:2,formationIndex}));
 const files=[0,1,2,3,4].map(n=>({name:'默认'+(9-n),starts:n?[2*n+1]:[1,11]}));
 const found=suggestScripts(steps,[...files].reverse().concat({name:'仅一段',starts:[1]}));
 for(let i=0;i<5;i++)assert.deepEqual(found.get(i+1),[files[i]]);
 assert.equal(suggestScripts([steps[0]],files).size,0);
 assert.equal(suggestScripts(steps,files.concat({name:'同编成不同脚本',starts:[3]})).get(2).length,2);
 assert.equal(suggestScripts(steps,[]).get(2).length,0);
});
test('补刷单独结算，原队加点在开放前封顶，后队局数不变，补刷不额外乘茶壶',()=>{
 const project=new Function(part('function projectedAccount(','function liveRewards(')+';return projectedAccount')();
 const lookup=()=>({growth:Array.from({length:15},(_,n)=>(n+1)*100)});
 const base=[1,2,3,4,5].map(id=>({id,points:id===1?979:900,rank:9,maxRank:10}));
 const stage={runs:1,tea:true,members:[null,1,2,3,4,5],supportIndex:0,rotationRaw:base.map(p=>[p.id,10])};
 const plan={steps:[stage,{...stage,tea:false}]};
 const receipts=[{id:1,level:11,afterRun:1}];
 const history={1:[{rows:[[7,1],[6,1],null,null,null],id:1}]};
 const run=()=>project(base,plan,[[1,2]],receipts,lookup,{},[],2,history);
 const result=run();
 assert.equal(result.covered,3);
 assert.equal(result.people.get(1).points,1010);
 assert.equal(result.people.get(2).points,936);
 assert.equal(result.people.get(3).points,940);
 assert.equal(run().people.get(2).points,936);
});
test('续跑只为尚未开放的上一段目标请求原脚本',()=>{
 const resume=new Function('plan','receipts','a','z','v','catchUp',
   'const first=a,view=v,ok=true;'+part('const lanternKey=', 'function refreshRange()')+
   part('const events=ok?pendingLanternEvents','const first=events')+
   part('view.pendingAtStart=','auto.disabled=job.busy')+part('const prior=catchUp','const needed=new Set')+'return prior;');
 const f={id:7,level:12,afterRun:3};
 const run=(receipts,on=true)=>resume({feeds:[f,{id:9,level:11,afterRun:7}]},receipts,4,7,{history:{intervals:[[1,3]]}},on);
 assert.equal(run([]),3);
 assert.equal(run([],false),4);
 assert.equal(run([{...f,state:'done'}]),4);
 assert.equal(run([{...f,state:'done',level:11}]),3);
});
test('梦火只计算本次范围，首局前、边界、多次开放和已完成回执',()=>{
 const pending=new Function(part('const lanternKey=','function refreshRange()')+'return pendingLanternEvents;')();
 const first={id:1,level:11,afterRun:0},second={id:1,level:12,afterRun:3},third={id:2,level:11,afterRun:4};
 const plan={feeds:[first,second,third,third]};
 assert.deepEqual(pending(plan,[],1,3),[first,second]);
 assert.deepEqual(pending(plan,[],4,4),[second,third]);
 assert.deepEqual(pending(plan,[{...second,state:'done'}],4,4),[third]);
 assert.deepEqual(pending(plan,[{...first,state:'done'}],1,4),[second,third]);
});
test('同步库存只扣除同账号登录后的已确认记录，不足警告不改变快照',()=>{
 const account={rotation:{profile:'a',stamp:200,resources:{lanterns:4}}};
 const rec={profile:'a',stamp:200};
 const receipt={id:1,level:11,state:'done',stamp:201,plan:'other'};
 const paper={profile:'a',verified:[receipt,receipt,{...receipt,id:2,stamp:200},{...receipt,id:3,state:'sending'}]};
 const supply=new Function('paper','account','fmt',part('const lanternKey=','function refreshRange()')+'return lanternSupply;')(paper,account,String);
 assert.equal(supply(rec,3).warning,'');
 assert.match(supply(rec,4).warning,/还差 1 个/);
 assert.match(supply(rec,3).label,/同步库存 4 个.*预计可用 3 个/);
 assert.equal(account.rotation.resources.lanterns,4);
 assert.match(supply({...rec,stamp:199},5).label,/未知/);
 assert.match(supply({...rec,profile:'b'},5).label,/未知/);
 paper.profile='b';
 assert.equal(supply(rec,4).warning,'');
 account.rotation.resources.lanterns=null;
 assert.equal(supply(rec,5).warning,'');
 assert.match(supply(rec,5).label,/未知/);
 account.rotation.resources.lanterns=0;
 assert.match(supply(rec,1).warning,/还差 1 个/);
});
