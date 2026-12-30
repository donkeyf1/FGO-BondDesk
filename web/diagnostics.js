(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const details = byId('diag-details');
  const capture = byId('diag-capture');
  const attach = byId('diag-attach');
  const download = byId('diag-export');
  const status = byId('diag-status');
  const options = byId('desk-options');
  const key = sessionStorage.getItem('desk-token');
  if (!key || !capture || !attach || !download || !status || !options) return;

  let state;
  let active = false;
  async function call(op, data = {}) {
    const response = await fetch('/api/rotation', {
      method: 'POST', credentials: 'omit', cache: 'no-store',
      redirect: 'error', referrerPolicy: 'no-referrer',
      headers: {'Content-Type': 'application/json', 'X-Plan-Key': key},
      body: JSON.stringify({op, ...data})
    });
    const answer = await response.json();
    if (!response.ok) throw new Error(answer?.error || '请重新打开羁绊手帐。');
    return answer;
  }

  // 只发送页面脚本名、行列和异常类别到本机，不读取错误内容或 URL 参数。
  let reports = 0;
  function report(e) {
    if (reports++ >= 10) return;
    const kind = e.type === 'error' ? e.error?.name : e.reason?.name;
    const source = String(e.filename || '').split(/[?#]/)[0].split('/').pop();
    call('diag-web', {kind: typeof kind === 'string' ? kind : '', source, line: e.lineno, column: e.colno}).catch(() => {});
  }
  window.addEventListener('error', report);
  window.addEventListener('unhandledrejection', report);

  function display(msg) {
    status.textContent = msg;
    details.checked = Boolean(state?.details);
    details.disabled = active || !state;
    capture.checked = Boolean(state?.enabled);
    capture.disabled = active || !state;
    attach.checked = Boolean(state?.enabled && state?.image);
    attach.disabled = active || !state?.image || !state?.enabled;
    // 打开设置后还可能产生新记录，例如当场检查连接失败。
    download.disabled = active || !state;
  }

  async function refresh(change = null) {
    if (active) return;
    active = true;
    display('正在读取本机运行日志…');
    let msg;
    try {
      state = change === null ? await call('diag-info') : await call('diag-set', typeof change==='object'?change:{enabled:change});
      msg = state.logs ? '近 7 天有 '+state.photos+' 张游戏画面、'+state.count+' 张局部图。解压后打开故障索引.html。' : '暂无运行记录。';
      if(state.maxPictureBytes)msg+=' 截图已用 '+(state.pictureBytes/1048576).toFixed(1)+' MiB，最多保留 '+
        state.maxPictures+' 张、共 '+Math.round(state.maxPictureBytes/1048576)+' MiB。达到上限时优先保留报错现场。';
    } catch (e) {
      msg = e.message;
    } finally {
      active = false;
      display(msg);
    }
  }

  details.addEventListener('change', () => {
    if (!details.checked && !confirm('关闭会清除已保存的局部图，保留文字记录。继续吗？')) {
      details.checked=true;
      return;
    }
    refresh({details:details.checked});
  });
  capture.addEventListener('change', () => {
    if (!capture.checked && state?.image && !confirm('关闭后将删除现有报错截图，保留文字日志。继续吗？')) {
      details.checked = Boolean(state?.details);
    details.disabled = active || !state;
    capture.checked = true;
      return;
    }
    refresh(capture.checked);
  });
  download.addEventListener('click', async () => {
    if (active || !state) return;
    const add = !attach.disabled && attach.checked;
    if (add && !confirm('截图可能包含玩家名称等信息，无法自动脱敏。请在分享前检查。将全部 '+state.photos+' 张游戏画面加入本机 ZIP 吗？')) {
      attach.checked = false;
      return;
    }
    active = true;
    display('正在生成本地诊断包…');
    let msg;
    try {
      const pack = await call('diag-export', {attach:add, revision:state.revision, image:add ? state.image : ''});
      const data = atob(pack.content);
      const bytes = new Uint8Array(data.length);
      for (let i = 0; i < data.length; i++) bytes[i] = data.charCodeAt(i);
      const link = document.createElement('a');
      const url = URL.createObjectURL(new Blob([bytes], {type:'application/zip'}));
      link.href = url;
      link.download = 'BondDesk-报错日志-' + new Date().toISOString().slice(0,10) + (add ? '-含截图' : '') + '.zip';
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
      msg = add ? '已导出日志和全部报错截图，分享前请检查画面。' : '已导出诊断包，可能含报错局部图，请检查后再分享。';
    } catch (e) {
      msg = e.message;
    } finally {
      active = false;
      display(msg);
    }
  });
  new MutationObserver(() => {
    if (options.open) refresh();
  }).observe(options, {attributes:true, attributeFilter:['open']});
  if (options.open) refresh();
})();
