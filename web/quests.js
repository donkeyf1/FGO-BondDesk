'use strict';

const builtIns = {index: globalThis.BOND_QUEST_INDEX, phases: globalThis.BOND_CATALOG.quests};
let questIndex = builtIns.index;
const questClasses = {...globalThis.BOND_QUEST_CLASSES};
const questTypes = new Map([
  ['main', '主线'], ['free', '自由关卡'], ['friendship', '幕间物语'], ['event', '活动'],
  ['heroballad', '英雄诗篇'], ['warBoard', '圣杯战线'], ['autoExecute', '自动执行'],
]);
const typeFilters = new Map([...questTypes, ['grand', '冠位战']]);
const warName = (quest) => questIndex.wars[quest.war] || '其他章节';
let libraryOrder = orderQuests(questIndex.quests.filter((quest) => repeatablePhase(quest) != null));
let byQuest = new Map(libraryOrder.map((quest) => [quest.id, quest]));
const dataVersions = {};
const extraI = [8, 9, 11, 23];
const extraII = [10, 25, 28, 33, 38, 40];
const grandPracticeClasses = new Map([
  [8396, ['Saber', [1]]], [8406, ['Archer', [2]]], [8399, ['Lancer', [3]]],
  [8404, ['Rider', [4]]], [8407, ['Caster', [5]]], [8405, ['Assassin', [6]]],
  [8398, ['Berserker', [7]]], [8402, ['Extra Ⅰ', extraI]], [8403, ['Extra Ⅱ', extraII]],
]);
let shownQuests = [];
let rendered = 0;
let plannerKey = null;
let libraryScroll = 0;

function orderQuests(quests) {
  const ordered = [...quests].sort((a, b) => b.war - a.war || (a.order ?? Infinity) - (b.order ?? Infinity) || a.id - b.id);
  const alphabet = 'αβγδεζηθικλμνξοπρστυφχψω';
  const series = new Map();
  for (const [position, quest] of ordered.entries()) {
    const suffix = /^(.*(?:追忆战|追憶戦))\s*([α-ω])$/i.exec(quest.name) ??
      /^(.*追憶戦)\s*([α-ω])$/i.exec(quest.jp ?? '');
    if (!suffix) continue;
    const rank = alphabet.indexOf(suffix[2].toLowerCase());
    if (rank < 0) continue;
    const key = `${quest.war}/${suffix[1]}`;
    if (!series.has(key)) series.set(key, []);
    series.get(key).push({position, quest, rank});
  }
  // Change the order within a named series, keeping its original list positions.
  for (const entries of series.values()) {
    const positions = entries.map(({position}) => position);
    entries.sort((a, b) => a.rank - b.rank || a.position - b.position);
    positions.forEach((position, i) => { ordered[position] = entries[i].quest; });
  }
  return ordered;
}

function repeatablePhase(quest) {
  const phase = quest.afterClear === 'repeatFirst' ? quest.phases[0]
    : quest.afterClear === 'repeatLast' ? quest.phases.at(-1) : null;
  if (phase == null || quest.noBattle.includes(phase) || presets.get(`${quest.id}/${phase}`)?.noBattle) return null;
  return phase;
}

function cacheBadge(quest, phase) {
  const badge = element('span', '有缓存', 'quest-cache-badge');
  badge.dataset.cacheQuest = quest.id;
  if (phase != null) badge.dataset.cachePhase = phase;
  badge.hidden = !hasCachedQuest(quest, phase);
  return badge;
}

function hasCachedQuest(quest, phase) {
  return questProfiles.has(`${quest.id}/${phase ?? repeatablePhase(quest)}`);
}

function refreshCacheBadges() {
  for (const badge of document.querySelectorAll('[data-cache-quest]')) {
    badge.hidden = !hasCachedQuest(byQuest.get(Number(badge.dataset.cacheQuest)), badge.dataset.cachePhase);
  }
}

function phasePreset(quest, phase) {
  const known = presets.get(`${quest.id}/${phase}`);
  const repeat = repeatablePhase(quest) === phase;
  const noBattle = quest.noBattle.includes(phase) || known?.noBattle;
  const summaryOnly = known?.summaryOnly ?? !known;
  const inferredGrand = summaryOnly && !noBattle && Boolean(quest.grandBoardWar);
  // Overview data lacks phase restrictions. Class-only practice and certification
  // battles retain their documented roster; unlock battles use the phase data.
  const [classLabel, allowedClassIds] = quest.war === 8413 ? ['Extra', [...extraI, ...extraII]]
    : /冠位(?:研鑽|認定|钻研|认定)[戦战]/.test(quest.jp ?? quest.name) ? grandPracticeClasses.get(quest.war) ?? [] : [];
  return {
    id: quest.id, phase, name: quest.name,
    ap: ['ap', 'apAndItem'].includes(quest.costType) ? quest.cost : 0,
    bp: quest.costType === 'rp' ? quest.cost : 0,
    extraCost: ['item', 'apAndItem'].includes(quest.costType),
    ...known, event: known?.event ?? quest.event ?? 0, summaryOnly, singleRun: !repeat, classLabel, allowedClassIds,
    grand: known?.grand ?? inferredGrand, grandMax: known?.grandMax ?? (inferredGrand ? 1 : 0),
    eventEffects: known && plannerData.questEventEffects(known, catalog.servants),
    noBattle: Boolean(noBattle), bond: noBattle ? 0 : known?.bond ?? null, level: known?.level ?? (noBattle ? null : quest.level),
  };
}

function questCostLabel(preset) {
  if (preset.bp) return `${preset.bp} BP`;
  if (preset.extraCost) return preset.ap ? `${preset.ap} AP + 道具` : '入场道具';
  return `${preset.ap} AP`;
}

function enemyClassIcons(phase) {
  const ids = phase.noBattle ? [] : questClasses.phases[questKey(phase)] ?? [];
  const icons = ids.map((id) => classImage(id)).filter(Boolean);
  if (!icons.length) return null;
  const strip = element('span', '', 'quest-enemy-classes');
  strip.setAttribute('role', 'group');
  strip.setAttribute('aria-label', `进度 ${phase.phase} 敌方职阶：${icons.map((icon) => icon.alt).join('、')}`);
  strip.append(...icons);
  return strip;
}

function browse(target) {
  if (!$('quest-library').hidden) libraryScroll = window.scrollY;
  history.pushState(null, '', target);
  renderRoute();
}

function appendQuests() {
  const rows = document.createDocumentFragment();
  let lastWar = shownQuests[rendered - 1]?.war;
  for (const quest of shownQuests.slice(rendered, rendered + 60)) {
    if (lastWar !== quest.war) rows.append(element('h2', warName(quest), 'war-heading'));
    lastWar = quest.war;
    const phase = phasePreset(quest, repeatablePhase(quest));
    const button = element('button', '', 'quest-row');
    button.type = 'button';
    const text = element('span');
    text.append(element('strong', quest.name), cacheBadge(quest),
      element('small', `${questTypes.get(quest.type) ?? '其他'} · ${recommendedLevel(phase.level ?? quest.level)} · ${quest.id} · 进度 ${phase.phase}`));
    const aside = element('span', '', 'quest-row-aside');
    aside.append(element('span', questCostLabel(phase), 'quest-row-cost'));
    const icons = enemyClassIcons(phase);
    if (icons) aside.append(icons);
    button.append(text, aside, element('span', '›', 'chevron'));
    button.addEventListener('click', () => browse(`#/quest/${quest.id}`));
    rows.append(button);
    rendered++;
  }
  $('library-rows').append(rows);
  $('library-more').hidden = rendered >= shownQuests.length;
}

function refreshLibrary() {
  const query = $('library-search').value.trim().toLowerCase();
  const type = $('library-type').value;
  const war = $('library-war').value;
  shownQuests = libraryOrder.filter((quest) => (!type || (type === 'grand' ? quest.grandBoardWar : quest.type === type)) && (!war || String(quest.war) === war) &&
    (!query || `${quest.name} ${quest.jp ?? ''} ${quest.id} ${warName(quest)}`.toLowerCase().includes(query)));
  $('library-count').textContent = `共 ${fmt(shownQuests.length)} 个可重复关卡`;
  $('library-rows').replaceChildren();
  rendered = 0;
  if (!shownQuests.length) $('library-rows').append(element('p', '没有符合条件的关卡。', 'empty-library'));
  appendQuests();
  savePlannerCache(false);
}

function renderQuestDetail(quest) {
  const phase = repeatablePhase(quest);
  const info = phasePreset(quest, phase);
  const header = element('div', '', 'quest-context');
  header.append(element('h2', quest.name), element('p',
    `${warName(quest)} · ${questTypes.get(quest.type) ?? '其他'} · ${quest.id} · ${recommendedLevel(info.level)}`, 'note'));
  const card = element('article', '', 'quest-phase');
  const left = element('div');
  const labels = [recommendedLevel(info.level), questCostLabel(info), info.bond == null ? '基础羁绊未知' : `羁绊 ${fmt(info.bond)}`];
  if (info.grand) labels.push('冠位编成');
  if (info.classLabel) labels.push(`限 ${info.classLabel}`);
  const title = element('h2', `进度 ${phase} · 可重复`);
  title.append(cacheBadge(quest, phase));
  left.append(title, element('p', labels.join(' · '), 'note'));
  const action = element('button', '羁绊计算', 'primary');
  action.type = 'button';
  action.onclick = () => browse(`#/planner/${quest.id}/${phase}`);
  const aside = element('div', '', 'quest-phase-aside');
  const icons = enemyClassIcons(info);
  if (icons) aside.append(icons);
  aside.append(action);
  card.append(left, aside);
  $('quest-details').replaceChildren(header, card);
}

function renderRoute() {
  const [, route, id, phaseId] = location.hash.split('/');
  const quest = byQuest.get(Number(id));
  const phase = Number(phaseId);
  const detail = route === 'quest' && quest;
  const planner = route === 'planner' && (!id || quest && repeatablePhase(quest) === phase);
  if (!detail && !planner && location.hash !== '#/quests') history.replaceState(history.state, '', '#/quests');
  $('quest-library').hidden = Boolean(detail || planner);
  $('quest-details').hidden = !detail;
  $('planner-screen').hidden = !planner;
  $('navigate-back').hidden = !detail && !planner;
  $('screen-title').textContent = detail ? '关卡详情' : planner ? '队伍羁绊' : '关卡';
  if (detail) renderQuestDetail(quest);
  if (planner) {
    const key = quest ? `${quest.id}/${phase}` : 'custom';
    if (key !== plannerKey) {
      cancelWork();
      if (quest) presets.set(key, phasePreset(quest, phase));
      plannerKey = key;
      openQuestProfile(key);
      loadQuestResult(key, {openResultsTab: false});
    }
  }
  window.scrollTo(0, detail || planner ? 0 : libraryScroll);
  refreshCacheBadges();
  savePlannerCache(false);
}

function renderLibraryFilters() {
  const availableTypes = new Set(libraryOrder.map((quest) => quest.type));
  if (libraryOrder.some((quest) => quest.grandBoardWar)) availableTypes.add('grand');
  fillChoices($('library-type'), [option('', '全部类型'), ...[...typeFilters].filter(([id]) => availableTypes.has(id)).map(([id, label]) => option(id, label))], $('library-type').value);
  const wars = new Map(libraryOrder.map((quest) => [quest.war, warName(quest)]));
  fillChoices($('library-war'), [option('', '全部章节 / 活动'), ...[...wars].map(([id, label]) => option(id, label))], $('library-war').value);
}

function installData(kind, pack) {
  dataVersions[kind] = pack.timestamp;
  if (kind === 'team') {
    installTeamData(pack);
    return;
  }
  const merged = new Map(builtIns.index.quests.map((q) => [q.id, q]));
  for (const quest of pack.index.quests) merged.set(quest.id, quest);
  questIndex = {wars: {...builtIns.index.wars, ...pack.index.wars}, quests: [...merged.values()]};
  for (const phase of pack.phases) {
    const key = questKey(phase);
    const before = presets.get(key);
    const fields = questProfiles.get(key)?.fields;
    if (fields && before) {
      if (fields['quest-ap'] === String(before.ap ?? '')) fields['quest-ap'] = String(phase.ap ?? '');
      if (fields['quest-bond'] === String(before.bond ?? '')) fields['quest-bond'] = String(phase.bond ?? '');
    }
    presets.set(key, phase);
  }
  questClasses.phases = {...globalThis.BOND_QUEST_CLASSES.phases, ...pack.classes};
  libraryOrder = orderQuests(questIndex.quests.filter((quest) => repeatablePhase(quest) != null));
  byQuest = new Map(libraryOrder.map((quest) => [quest.id, quest]));
}

async function updateData(kind) {
  if (updatingGameData || worker) return;
  updatingGameData = true;
  const status = $(kind === 'quests' ? 'quest-update-status' : 'team-update-status');
  updateRunButton();
  status.hidden = false;
  status.textContent = '正在连接 Chaldea 资料源…';
  try {
    const pack = await plannerData.download(kind, (done, total) => {
      status.textContent = total ? `正在下载资料 ${done}/${total}…` : '正在整理资料…';
    }, dataVersions[kind], builtIns);
    if (!pack) {
      status.textContent = '当前已是最新关卡资料。';
      return;
    }
    await plannerData.save(kind, pack);
    const activeKey = $('quest').value;
    savePlannerCache();
    cancelWork();
    if ($('card-picker').open) $('card-picker').close();
    installData(kind, pack);
    if (kind === 'quests') {
      renderLibraryFilters();
      refreshLibrary();
    } else {
      $('version').textContent = `游戏资料 ${catalog.version}`;
      $('cost').max = catalog.maxCost;
    }
    const [id, phase] = activeKey.split('/').map(Number);
    const quest = byQuest.get(id);
    if (quest && repeatablePhase(quest) === phase) presets.set(activeKey, phasePreset(quest, phase));
    openQuestProfile(activeKey);
    renderRoute();
    await loadQuestResult(activeKey, {openResultsTab: activePlannerTab === 'results'});
    status.textContent = kind === 'quests' ? `关卡已更新 · ${pack.version} · ${fmt(pack.phases.length)} 个可重复阶段` :
      `编成已更新 · ${pack.version} · ${fmt(pack.servants.length)} 位从者 · ${fmt(pack.ces.length)} 张羁绊礼装`;
  } catch (error) {
    status.textContent = `更新失败，已保留现有资料。 ${error.message || '连接失败'}`;
  } finally {
    updatingGameData = false;
    updateRunButton();
  }
}

$('library-search').addEventListener('input', refreshLibrary);
$('library-type').addEventListener('change', refreshLibrary);
$('library-war').addEventListener('change', refreshLibrary);
$('library-more').addEventListener('click', appendQuests);
$('manual-planner').addEventListener('click', () => browse('#/planner'));
$('update-quests').addEventListener('click', () => updateData('quests'));
$('update-team').addEventListener('click', () => updateData('team'));
$('navigate-back').addEventListener('click', () => {
  if (history.state?.bondEntry) browse('#/quests');
  else history.back();
});
async function initializeLibrary() {
  const cached = await Promise.allSettled(['quests', 'team'].map((kind) => plannerData.read(kind)));
  cached.forEach((entry, i) => {
    if (entry.status === 'fulfilled' && entry.value) installData(i === 0 ? 'quests' : 'team', entry.value);
  });
  renderLibraryFilters();
  const savedPlanner = readPlannerCache();
  restorePlannerCache(savedPlanner);
  const savedRoute = /^#\/(?:quests|quest\/\d+|planner(?:\/\d+\/\d+)?)$/.test(savedPlanner.route) ? savedPlanner.route : '#/quests';
  const initialRoute = location.hash || savedRoute;
  const [, routeName, routeId, routePhaseId] = initialRoute.split('/');
  const routeQuest = routeName === 'planner' && routeId ? byQuest.get(Number(routeId)) : null;
  const routePhase = Number(routePhaseId);
  const [savedId, savedPhase] = typeof savedPlanner.quest === 'string' ? savedPlanner.quest.split('/').map(Number) : [];
  const savedQuest = byQuest.get(savedId);
  if (routeName === 'planner' && !routeId) {
    plannerKey = 'custom';
  } else if (routeQuest && repeatablePhase(routeQuest) === routePhase) {
    plannerKey = `${routeQuest.id}/${routePhase}`;
    presets.set(plannerKey, phasePreset(routeQuest, routePhase));
  } else if (savedQuest && repeatablePhase(savedQuest) === savedPhase) {
    plannerKey = `${savedId}/${savedPhase}`;
    presets.set(plannerKey, phasePreset(savedQuest, savedPhase));
  } else {
    plannerKey = 'custom';
  }
  openQuestProfile(plannerKey);
  const restored = await loadQuestResult(plannerKey, {openResultsTab: activePlannerTab === 'results'});
  if (!restored) activePlannerTab = 'team';
  history.replaceState({bondEntry: true}, '', initialRoute);
  window.addEventListener('popstate', renderRoute);
  refreshLibrary();
  cacheReady = true;
  renderRoute();
  $('cost').max = catalog.maxCost;
  $('version').textContent = `游戏资料 ${catalog.version}`;
  updateRunButton();
}
initializeLibrary();
