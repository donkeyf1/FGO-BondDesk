/* Desktop release notices, independent of the planner's game data updates. */
(() => {
  'use strict';
  const preference = 'bonddesk-release-auto';
  const home = 'https://github.com/donkeyf1/FGO-BondDesk/releases';
  const pending = s => ['checking','downloading','verifying'].includes(s.phase);
  const mb = n => (n / 1048576).toFixed(1) + ' MB';
  const percent = s => s.size ? Math.min(100, Math.floor(100 * s.received / s.size)) : 0;
  function summary(s) {
    if (s.phase === 'checking') return '正在检查更新…';
    if (s.phase === 'downloading') return '正在下载 ' + percent(s) + '%';
    if (s.phase === 'verifying') return '正在校验更新包…';
    if (s.phase === 'ready') return '已下载 v' + s.latest;
    if (s.available) return '更新到 v' + s.latest;
    if (s.phase === 'error') return '暂时无法检查更新';
    if (!s.latest) return '';
    return s.current === s.latest ? '已是最新正式版' : '暂无更新的正式版';
  }
  function label(s) {
    if (s.phase === 'checking') return '正在检查更新';
    if (s.phase === 'error') return s.available && s.name ? '更新未完成' : '暂时无法检查更新';
    if (s.phase === 'downloading') return '正在下载更新';
    if (s.phase === 'verifying') return '正在校验更新包';
    if (s.phase === 'ready') return '更新包已就绪';
    if (s.phase === 'cancelled') return '已取消下载';
    if (s.available) return '发现新版本';
    return summary(s) || '检查更新';
  }
  function primary(s) {
    if (s.phase === 'checking') return null;
    if (s.phase === 'ready') return ['install','重启更新'];
    if (s.phase === 'verifying' || s.phase === 'downloading') return ['cancel','取消下载'];
    if (s.available && s.name) {
      return ['download', s.phase === 'error' ? '重试下载' :
        s.phase === 'cancelled' && s.received > 0 ? '继续下载' : '下载更新'];
    }
    return ['check', s.phase === 'error' ? '重新检查' : '再次检查'];
  }
  function message(s) {
    if (s.error) return s.error;
    switch (s.phase) {
      case 'checking': return '正在查询 GitHub 最新正式版…';
      case 'ready': return 'SHA-256 校验通过。点击「重启更新」后，手帐会在原目录更新并自动重新打开，保留设置、方案和周回进度。';
      case 'downloading': return '关闭此窗口后会继续下载。退出手帐可中止下载。';
      case 'verifying': return '正在核对文件大小和 SHA-256。';
      case 'cancelled': return '没有改动当前程序。下次下载时可接着上次的进度继续。';
      case 'available': return s.name ? '下载后自动校验。你可以继续使用手帐，等任务结束后再点击「重启更新」。' :
        '暂时无法核验完整包，请前往 GitHub 发布页查看。';
      case 'current': return '上次检查 ' + new Date(s.checked * 1000).toLocaleString('zh-CN',{hour12:false});
      default: return '';
    }
  }

  // GitHub release notes are untrusted. Render only plain text and simple emphasis.
  function notes(container, body) {
    container.replaceChildren();
    for (const line of body.split(/\r?\n/).slice(0,100)) {
      if (!line.trim()) continue;
      const row = document.createElement('p');
      if (/^[-*+] /.test(line)) row.className = 'rel-bullet';
      const value = line.replace(/^([-*+]|#{1,6}) +/, '').replace(/\[([^\]]{1,180})\]\([^)]*\)/g,'$1').replaceAll('`','');
      value.split('**').forEach((part,i) => {
        if (!part) return;
        const el = document.createElement(i % 2 ? 'strong' : 'span');
        el.textContent = part;
        row.append(el);
      });
      container.append(row);
    }
    container.scrollTop = 0;
  }

  let attached = false;
  function attach(call, beforeRestart) {
    if (attached || !/^[a-f0-9]{64}$/.test(sessionStorage.getItem('desk-token') || '')) return;
    attached = true;
    const id = n => document.getElementById('release-' + n);
    const dialog = id('dialog');
    const auto = id('auto');
    const gear = document.getElementById('desk-gear');
    let state = {phase:'idle',revision:-1}, timer = null, lastBody = '', requestNo = 0;
    const resultKey = 'bonddesk-release-result';
    const result = sessionStorage.getItem(resultKey);
    sessionStorage.removeItem(resultKey);
    if (result === 'updated' || result === 'restored') {
      id('result').hidden = false;
      id('result').classList.toggle('rel-warning',result === 'restored');
      id('result-text').textContent = result === 'restored' ?
        '新版启动失败，已恢复原版本。设置和进度已保留。' : '已完成更新，设置和进度已保留。';
      id('dismiss').onclick = () => { id('result').hidden = true; };
    }
    function expand(on) {
      const button = id('expand'), box = id('notes');
      const more = box.childElementCount > (window.matchMedia('(max-width:510px)').matches ? 2 : 3);
      box.classList.toggle('rel-short',more && !on);
      button.hidden = !more;
      button.setAttribute('aria-expanded',String(on && more));
      button.textContent = on ? '收起更新内容 ↑' : '展开全部更新内容 ↓';
    }
    id('expand').onclick = () => expand(id('expand').getAttribute('aria-expanded') !== 'true');
    window.matchMedia('(max-width:510px)').addEventListener('change',() => expand(id('expand').getAttribute('aria-expanded') === 'true'));
    const enabled = () => {
      try { return localStorage.getItem(preference) !== 'off'; }
      catch { return true; }
    };
    function render(s) {
      if (result === 'updated' && s.current) id('result-text').textContent = '已更新到 v' + s.current + '，设置和进度已保留。';
      const badge = !!s.available;
      const fetching = s.phase === 'downloading' || s.phase === 'verifying';
      id('pill').hidden = !badge;
      id('label').textContent = summary(s);
      id('summary').textContent = summary(s);
      id('check').classList.toggle('rel-dot',badge);
      gear.classList.toggle('rel-dot',badge);
      id('about').textContent = badge ? summary(s) : '检查更新';
      id('title').textContent = label(s);
      const here = s.current ? '当前 v' + s.current : '羁绊手帐';
      id('versions').textContent = s.latest && s.latest !== s.current ?
        here + (badge ? '   →   v' : '   ·   最新正式版 v') + s.latest : here + '   ·   Windows x64';
      id('info').hidden = !badge || !s.notes;
      if (lastBody !== s.notes) {
        lastBody = s.notes;
        notes(id('notes'),s.notes || '');
        expand(false);
      }
      const d = new Date(s.published);
      const published = isNaN(d) ? '' : d.toLocaleDateString('zh-CN');
      id('meta').textContent = [published, s.size ? mb(s.size) : ''].filter(Boolean).join(' · ');
      id('transfer').hidden = !fetching;
      if (fetching) {
        id('stage').textContent = s.phase === 'verifying' ? '校验中' : '已下载 ' + percent(s) + '%';
        id('amount').textContent = mb(s.received) + ' / ' + mb(s.size);
        id('progress').max = s.size;
        id('progress').value = s.received;
      }
      id('message').textContent = message(s);
      id('message').classList.toggle('rel-error',s.phase === 'error');
      id('page').href = s.latest && /^https:\/\/github\.com\/donkeyf1\/FGO-BondDesk\/releases\/tag\/v?\d+\.\d+\.\d+$/.test(s.url)
        ? s.url : home + '/latest';
      id('later').textContent = fetching ? '后台下载' : s.phase === 'available' ? '稍后再说' : '关闭';
      id('reveal').hidden = !s.canReveal;
      const action = primary(s);
      const btn = id('action');
      btn.hidden = !action;
      if (action) {
        btn.textContent = action[1];
        btn.classList.toggle('rel-primary',action[0] !== 'cancel');
      }
    }

    async function request(op, data = {}) {
      if (globalThis.bondDeskUpdates.installing) return;
      const seq = ++requestNo;
      clearTimeout(timer);
      if (op !== 'state') id('action').disabled = true;
      try {
        const result = await call('release-' + op, data);
        if (seq !== requestNo || result.revision < state.revision) return;
        state = result;
        render(state);
        if (pending(state)) timer = setTimeout(() => request('state'), state.phase === 'checking' ? 500 : 650);
      } catch (error) {
        if (seq !== requestNo) return;
        state = {...state,phase:'error',error:error.message || '请稍后再试。'};
        render(state);
      } finally {
        if (seq === requestNo) id('action').disabled = false;
      }
    }
    function restarting(on) {
      globalThis.bondDeskUpdates.installing = on;
      dialog.setAttribute('aria-busy',String(on));
      for (const name of ['close','action','reveal','later']) id(name).disabled = on;
    }
    async function install() {
      if (globalThis.bondDeskUpdates.installing || state.phase !== 'ready') return;
      clearTimeout(timer);
      ++requestNo;
      restarting(true);
      id('title').textContent = '正在准备更新';
      id('action').textContent = '准备中…';
      id('message').classList.remove('rel-error');
      id('message').textContent = '正在解压并自检新版，请保持窗口打开。';
      let committed = false;
      try {
        await beforeRestart();
        const next = await call('release-install',{version:state.latest},185000);
        if (!next.restarting || !/^[a-f0-9]{32}$/.test(next.id) || !/^[a-f0-9]{64}$/.test(next.key))
          throw new Error('未能确认重启状态，请稍后再试。');
        committed = true;
        id('title').textContent = '正在重启手帐';
        id('action').textContent = '重启中…';
        id('message').textContent = '自检通过，正在切换版本。完成后本窗口会自动刷新。';
        const end = Date.now() + 150000;
        while (Date.now() < end) {
          await new Promise(resolve => setTimeout(resolve,400));
          let response;
          try {
            response = await fetch('/',{credentials:'omit',cache:'no-store',redirect:'error',
              referrerPolicy:'no-referrer',signal:AbortSignal.timeout(2000)});
          } catch { continue; }
          const status = response.headers.get('X-BondDesk-Result');
          if (response.ok && response.headers.get('X-BondDesk-Restart') === next.id &&
              (status === 'updated' || status === 'restored')) {
            sessionStorage.setItem('desk-token',next.key);
            sessionStorage.setItem(resultKey,status);
            location.reload();
            return;
          }
        }
        throw new Error('未能重新连接手帐，请在原目录打开 BondDesk.exe 查看版本。');
      } catch (error) {
        if (!committed) {
          try { state = await call('release-state'); } catch { /* Keep the existing error. */ }
        }
        restarting(false);
        render(state);
        if (committed) {
          id('title').textContent = '等待重启超时';
          id('action').hidden = id('reveal').hidden = true;
        }
        id('message').textContent = error.message || '更新未完成，请稍后再试。';
        id('message').classList.add('rel-error');
      }
    }
    dialog.addEventListener('cancel',event => {
      if (globalThis.bondDeskUpdates.installing) event.preventDefault();
    });
    id('reveal').onclick = () => request('reveal');
    function open(event) {
      if (!dialog.open) {
        expand(false);
        dialog.showModal();
        dialog.scrollTop = 0;
      }
      // Opening a notice must never start a download or discard an active transfer.
      if (pending(state) || state.phase === 'ready' || (state.available && event.currentTarget !== id('check'))) request('state');
      else request('check');
    }
    for (const name of ['pill','about','check']) id(name).onclick = open;
    for (const name of ['later','close']) id(name).onclick = () => dialog.close();
    id('action').onclick = () => {
      const task = primary(state);
      if (task?.[0] === 'install') return install();
      if (task) request(task[0], task[0] === 'download' ? {version:state.latest} : {});
    };
    auto.checked = enabled();
    auto.onchange = () => {
      try { localStorage.setItem(preference,auto.checked ? 'on' : 'off'); }
      catch {
        auto.checked = enabled();
        id('summary').textContent = '无法保存检查偏好';
        return;
      }
      if (auto.checked) request('check',{auto:true});
    };
    window.addEventListener('storage', event => {
      if (event.key === preference) auto.checked = enabled();
    });
    id('about').hidden = false;
    id('settings').hidden = false;
    // Ignore refreshes in other windows. The host shares one check per process.
    if (auto.checked) request('check',{auto:true});
    else request('state');
  }
  if (typeof module !== 'undefined' && module.exports) module.exports = {summary, label, primary, message, notes, attach};
  else globalThis.bondDeskUpdates = {attach};
})();
