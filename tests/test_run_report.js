const test=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const {readFileSync}=require('node:fs');
const source=readFileSync(require('node:path').join(__dirname,'../web/run-report.js'),'utf8');

function setup(){
  class Element {
    constructor(tag){this.tag=tag;this.children=[];this.textContent='';}
    append(...children){this.children.push(...children);}
    replaceChildren(...children){this.children=children;}
    setAttribute(name,value){this[name]=value;}
    all(){return [this,...this.children.flatMap(c=>c.all())];}
    text(){return this.all().map(x=>x.textContent).join('|');}
  }
  const panel=new Element('details'),png=[],downloads=[];
  const ctx={scale(){},fillRect(){},fillText(text){png.push(text);}};
  const canvas={getContext:()=>ctx,toBlob:(cb,type)=>cb({type})};
  const env={
    document:{getElementById:id=>id==='rot-report'?panel:null,createElement:tag=>tag==='canvas'?canvas:new Element(tag)},
    downloadBlob:(blob,name)=>downloads.push({blob,name})
  };
  vm.runInNewContext(source,env);
  const widget={
    job:'private-job',key:'private-key',title:'private-quest',completed:21,running:false,
    report:{phase:'done',elapsedMs:3723000,runs:4,extra:1,skipped:2,switches:3,recovered:4,stalls:5,aiCalls:6,aiResolved:7,
      seed:{quartz:100,cards:4,lanterns:1},apples:{gold:0,silver:3,blue:0,copper:5,stones:1},
      applesUnknown:2,applesEstimated:true,logs:['private-log']}
  };
  const latest={completed:21,quartz:130,cards:6,lanterns:2,profile:'private-user'};
  const render=()=>env.BDReport.render(widget,widget.key,latest);
  return {panel,widget,latest,png,canvas,downloads,render,draw:env.BDReport.render};
}

test('只显示当前方案已经结束、暂停或异常的本次周回，并保留手动折叠状态',()=>{
  const {widget,panel,latest,render,draw}=setup();
  for(const [phase,title] of [['done','已完成'],['paused','已暂停'],['error','异常暂停']]){
    widget.job+='x';
    widget.report.phase=phase;
    render();
    assert.equal(panel.hidden,false);
    assert.equal(panel.open,true);
    assert.match(panel.text(),new RegExp(title+' · 实刷 4 局 · 01:02:03'));
    panel.open=false;
    const button=panel.all().find(x=>x.tag==='button');
    render();
    assert.equal(panel.open,false);
    assert.equal(panel.all().find(x=>x.tag==='button'),button);
    latest.quartz++;
    render();
    assert.equal(panel.open,false);
  }
  for(const w of [null,{...widget,running:true},{...widget,key:'other'},{...widget,report:null},{...widget,report:{phase:'running'}}]){
    render();
    draw(w,widget.key,latest);
    assert.equal(panel.hidden,true);
    assert.equal(panel.children.length,0);
  }
});

test('实刷已含补刷，奖励只记增量，补给按有记录的种类标示估算及未知次数',()=>{
  const {widget,panel,render}=setup();
  render();
  assert.match(panel.text(),/圣晶石\|30 个.*羁绊礼装\|2 张.*已用梦火\|1 个/);
  assert.match(panel.text(),/银苹果 × 3.*赤铜苹果 × 5.*补给用圣晶石 × 1.*含估算.*2 次数量未知/);
  assert.doesNotMatch(panel.text(),/金苹果|青铜苹果|private/);
  assert.match(panel.text(),/含补刷\|1 局.*提前收段节省\|2 局.*切换编队\|3 次/);
  assert.match(panel.text(),/卡顿记录\|5 次.*中断恢复\|4 次.*AI 介入\|6 次.*AI 恢复\|7 次/);
  widget.report.apples={gold:0,silver:0,blue:0,copper:0,stones:0};
  widget.report.applesUnknown=0;
  render();
  assert.match(panel.text(),/AP 补给\|未使用/);
});

test('数据未同步、缺少起点或倒退时不显示虚构的收益',()=>{
  const {widget,panel,latest,render}=setup();
  widget.report.apples=null;
  widget.report.applesUnknown=0;
  latest.completed--;
  render();
  assert.match(panel.text(),/圣晶石\|—.*羁绊礼装\|—.*已用梦火\|—.*AP 补给\|—/);
  latest.completed++;
  latest.cards=3;
  render();
  assert.match(panel.text(),/圣晶石\|30 个.*羁绊礼装\|—.*已用梦火\|1 个/);
  widget.report.seed=null;
  render();
  assert.match(panel.text(),/圣晶石\|—.*羁绊礼装\|—.*已用梦火\|—/);
});

test('PNG 仅导出实绩、估算说明与署名，绘制失败可重试',async()=>{
  const {panel,png,downloads,canvas,render}=setup();
  render();
  const button=panel.all().find(x=>x.tag==='button');
  await button.onclick();
  assert.deepEqual(downloads,[{blob:{type:'image/png'},name:'羁绊手帐-本次运行报告.png'}]);
  assert.equal(canvas.width,1920);
  assert.match(png.join('|'),/羁绊手帐.*实刷 4 局.*30 个.*按结算估算.*donkey/);
  assert.doesNotMatch(png.join('|'),/private/);
  canvas.toBlob=cb=>cb(null);
  await button.onclick();
  assert.equal(button.disabled,false);
  assert.match(panel.text(),/导出失败/);
  assert.equal(downloads.length,1);
});
