/* BondDesk, Windows 桌面版。新增本机同步和周回联动。基于 fgo-bond-planner 1.14.9，AGPL-3.0。 */
/* bond-rotation-link v1 */
/* SPDX-License-Identifier: AGPL-3.0-or-later */
'use strict';

const engine = createBondEngine();
const catalog = {...globalThis.BOND_CATALOG, ces: globalThis.BOND_CATALOG.ces.filter(engine.isSelectableCE)};
const $ = (id) => document.getElementById(id);
const nf = new Intl.NumberFormat('zh-CN');
const fmt = (number) => nf.format(number);
const numberIn = (id) => $(id).value === '' ? null : Number($(id).value);
const recommendedLevel = (level, noBattle = false) => level && level !== '0' ? `推荐 Lv.${level}` : noBattle ? '无推荐等级' : '推荐等级未标注';
const personInfo = new Map(catalog.servants.map((person) => [person.id, person]));
const ceInfo = new Map(catalog.ces.map((ce) => [ce.id, ce]));
const otherCEByKey = new Map(engine.otherCEs.map((ce) => [`${ce.id}:0`, ce]));
const questKey = (quest) => `${quest.id}/${quest.phase}`;
const presets = new Map(catalog.quests.map((quest) => [questKey(quest), quest]));
function installTeamData(pack) {
  for (const person of pack.servants) personInfo.set(person.id, person);
  for (const ce of pack.ces.filter(engine.isSelectableCE)) ceInfo.set(ce.id, ce);
  Object.assign(catalog, {servants: [...personInfo.values()], ces: [...ceInfo.values()],
    rateCap: pack.rateCap, maxCost: pack.maxCost, version: pack.version});
  initialQuestFields.cost = String(pack.maxCost);
}
const blankSlot = () => ({servant: null, form: null, ce: '', grand: false, rewardCe: '', support: false});
let locked = Array.from({length: 6}, blankSlot);
let formations = [{locked}];
let activeFormation = 0;
const manualPeople = new Map();
const excludedServants = new Set();
const exclusionRarities = new Set();
const exclusionClasses = new Set();
const exclusionClassId = (classId) => [33, 38, 40].includes(classId) ? 33 : classId;
const supplementedCEs = new Set();
const excludedCEIds = new Set();
let cePriorityKeys = [];
const fixed15Ids = new Set();
const manualLanterns = new Map();
const lanternCatchUpIds = new Set();
const legacyCacheKey = 'fgo-bond-planner.settings.v1';
const cacheKey = 'fgo-bond-planner.settings.v2';
const questFields = ['custom-quest-name', 'quest-ap', 'quest-bond', 'mode', 'level', 'runs', 'ap', 'tea', 'multiplier', 'lantern', 'optimize-quartz',
  'cost', 'size', 'support', 'region', 'grand-max', 'grand-mode', 'front', 'event', 'exact', 'fewer-switches', 'switch-extra-runs',
  'filter-query', 'auto-lanterns', 'auto-lanterns-finish', 'auto-lanterns-strategy', 'lantern-target', 'force-grouping', 'ordered-runs'];
const libraryFields = ['library-search', 'library-type', 'library-war'];
const phaseDefaults = new Set(['quest-ap', 'quest-bond', 'support', 'grand-mode', 'grand-max']);
const questProfiles = new Map();
let cacheReady = false;
let account = null;
let accountDemo = false;
let result = null;
let showingFewer = false;
let resultConfig = null;
let resultFingerprint = '';
let rotationCache = null;
let restoredPreview = false;

// Upstream's compact result is for display. Keep the identifiers and budgets used by the desktop runner.
function desktopResultConfig(config) {
  const {id, phase, bond, ap, singleRun} = config.quest ?? {};
  const packed = plannerData.packResultConfig(config);
  Object.assign(packed.quest, {id, phase, bond, ap, singleRun});
  const {orderedRuns, apBudget, runLimit, multiplier} = config;
  return {...packed, orderedRuns, apBudget, runLimit, multiplier, frontBonus:!!config.frontBonus, advanced:config.advanced};
}
let resultLoadToken = 0;
let activePlannerTab = 'team';
let worker = null;
let updatingGameData = false;

function element(tag, text = '', className = '') {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

function cardPortrait(src) {
  const preview = element('span', '', 'card-portrait');
  const portrait = element('img');
  portrait.alt = '';
  portrait.loading = 'lazy';
  portrait.decoding = 'async';
  portrait.addEventListener('error', () => portrait.remove(), {once: true});
  portrait.src = src;
  preview.append(portrait);
  return preview;
}

function stagePortrait(key) {
  const preview = cardPortrait(`portraits/${key}.png`);
  preview.classList.add('stage-portrait');
  preview.dataset.portraitKey = key;
  preview.firstElementChild.addEventListener('error', () => preview.remove(), {once: true});
  return preview;
}

function syncResultAvatars() {
  $('result').classList.toggle('hide-result-avatars', !$('show-result-avatars').checked);
}

function classImage(classId, className = '') {
  const info = globalThis.BOND_QUEST_CLASSES.icons[classId];
  if (!info) return null;
  const icon = element('img', '', className);
  icon.src = `class-icons/${info.file}`;
  icon.alt = info.label;
  icon.title = info.label;
  icon.loading = 'lazy';
  return icon;
}

function option(value, title) {
  const node = element('option', title);
  node.value = value;
  return node;
}

function fillChoices(node, options, value) {
  node.replaceChildren(...options);
  if (Array.from(node.options).some((entry) => entry.value === String(value))) node.value = value;
}

function setError(message) {
  $('error').hidden = !message;
  $('error').textContent = message;
}

function readPlannerCache() {
  try {
    const current = localStorage.getItem(cacheKey);
    if (current !== null) return JSON.parse(current) ?? {};
    const legacy = JSON.parse(localStorage.getItem(legacyCacheKey));
    if (!legacy) return {};
    const {route, quest, fields, account, accountDemo, manualPeople, locked, fixed15Ids, excludedServants, supplementedCEs} = legacy;
    const library = Object.fromEntries(libraryFields.map((id) => [id, fields?.[id]]));
    const profiles = quest === 'custom' || /^\d+\/\d+$/.test(quest)
      ? {[quest]: {fields, locked, fixed15Ids, excludedServants, supplementedCEs}} : {};
    return {route, quest, library, account, accountDemo, manualPeople, profiles};
  } catch (error) {
    if (!(error instanceof SyntaxError)) $('cache-warning').hidden = false;
    return {};
  }
}

function readFields(ids) {
  return Object.fromEntries(ids.map((id) => {
    const node = $(id);
    return [id, node.type === 'checkbox' ? node.checked : node.value];
  }));
}

function restoreFields(ids, fields) {
  for (const id of ids) {
    const node = $(id);
    const value = fields?.[id];
    if (node.type === 'checkbox' && typeof value === 'boolean' && (id !== 'grand-mode' || !$('grand-mode-row').hidden)) {
      node.checked = value;
    } else if (typeof value === 'string' && !node.readOnly && id !== 'support' &&
        (!node.options || Array.from(node.options).some((option) => option.value === value))) {
      node.value = value;
    }
  }
}

function savePlannerCache(saveQuest = true) {
  if (!cacheReady) return;
  try {
    const quest = $('quest').value;
    if (saveQuest) {
      questProfiles.set(quest, {fields: readFields(questFields), formations: formationDrafts().map((draft) =>
        ({...draft, locked: draft.locked.map((slot) => ({...slot}))})), activeFormation,
        recollectionGrandDefaults: presets.get(quest)?.mashPaladin ? true : undefined,
        fixed15Ids: [...fixed15Ids], excludedServants: [...excludedServants], supplementedCEs: [...supplementedCEs],
        excludedCEIds: [...excludedCEIds],
        exclusionRarities: [...exclusionRarities], exclusionClasses: [...exclusionClasses],
        manualLanterns: [...manualLanterns.values()], lanternCatchUpIds: [...lanternCatchUpIds]});
    }
    localStorage.setItem(cacheKey, JSON.stringify({route: location.hash, quest, library: readFields(libraryFields),
      showResultAvatars: $('show-result-avatars').checked, activeTab: activePlannerTab, account, accountDemo, cePriorityKeys,
      manualPeople: [...manualPeople.values()], profiles: Object.fromEntries(questProfiles)}));
    $('cache-warning').hidden = true;
    $('active-cache-badge').hidden = !questProfiles.has(quest);
  } catch {
    $('cache-warning').hidden = false;
  }
}

const list = (value) => Array.isArray(value) ? value : [];

function restorePlannerCache(saved) {
  cePriorityKeys = [...new Set(list(saved.cePriorityKeys).filter((key) => typeof key === 'string' && isPriorityCE(key)))];
  for (const [key, profile] of Object.entries(saved.profiles ?? {})) {
    if ((key === 'custom' || /^\d+\/\d+$/.test(key)) && profile && typeof profile === 'object') questProfiles.set(key, profile);
  }
  for (const person of list(saved.manualPeople)) if (personInfo.has(person?.id)) manualPeople.set(person.id, person);
  if (Array.isArray(saved.account?.servants) && Array.isArray(saved.account?.inventory)) {
    acceptAccount({servants: saved.account.servants.filter(({id}) => personInfo.has(id)),
      inventory: saved.account.inventory.filter(({id}) => ceInfo.has(id)),
      ownedCEIds: saved.account.ownedCEIds?.filter((id) => ceInfo.has(id)), ignored: saved.account.ignored ?? {}, rotation: saved.account.rotation},
    Boolean(saved.accountDemo));
  }
  restoreFields(libraryFields, saved.library);
  if (typeof saved.showResultAvatars === 'boolean') $('show-result-avatars').checked = saved.showResultAvatars;
  activePlannerTab = saved.activeTab === 'results' ? 'results' : 'team';
  syncResultAvatars();
}

function openQuestProfile(key) {
  const saved = questProfiles.get(key) ?? {};
  const realCEExists = (key) => typeof key === 'string' && /^[0-9]+:[01]$/.test(key) && ceInfo.has(Number(key.split(':')[0]));
  const ceExists = (key) => otherCEByKey.has(key) || realCEExists(key);
  locked = Array.from({length: 6}, blankSlot);
  formations = [{locked}];
  activeFormation = 0;
  fixed15Ids.clear();
  manualLanterns.clear();
  lanternCatchUpIds.clear();
  supplementedCEs.clear();
  excludedCEIds.clear();
  $('ce-ex-query').value = '';
  $('ce-ex-scope').value = 'all';
  excludedServants.clear();
  exclusionRarities.clear();
  exclusionClasses.clear();
  $('quest').value = key;
  restoreFields(questFields.filter((id) => !phaseDefaults.has(id)), initialQuestFields);
  updateQuest();
  // Before these stages had Grand data, an untouched profile saved false/0.
  const oldRecollectionDefault = presets.get(key)?.mashPaladin && !saved.recollectionGrandDefaults &&
    saved.fields?.['grand-mode'] === false && saved.fields['grand-max'] === '0';
  restoreFields(oldRecollectionDefault ? questFields.filter((id) => id !== 'grand-mode' && id !== 'grand-max') : questFields,
    saved.fields);
  for (const id of list(saved.fixed15Ids)) if (personInfo.has(id)) fixed15Ids.add(id);
  for (const id of list(saved.lanternCatchUpIds)) if (personInfo.has(id)) lanternCatchUpIds.add(id);
  for (const entry of list(saved.manualLanterns)) {
    if (!personInfo.has(entry?.id)) continue;
    const person = account?.servants.find(({id}) => id === entry.id) ?? manualPeople.get(entry.id);
    const maxLevel = entry.maxLevel ?? Math.min(15, Math.max(11, (person?.maxRank ?? 10) + (entry.count ?? 1)));
    manualLanterns.set(entry.id, {id: entry.id, maxLevel, mustFinish: Boolean(entry.mustFinish)});
    if (maxLevel < 15) fixed15Ids.delete(entry.id);
  }
  for (const key of list(saved.supplementedCEs)) if (realCEExists(key)) supplementedCEs.add(key);
  for (const id of list(saved.excludedCEIds)) if (ceInfo.has(id)) excludedCEIds.add(id);
  for (const id of importedCardIds()) supplementedCEs.delete(`${id}:1`);
  for (const id of list(saved.excludedServants)) if (personInfo.has(id)) excludedServants.add(id);
  for (const rank of list(saved.exclusionRarities)) if (Number.isInteger(rank) && rank >= 0 && rank <= 5) exclusionRarities.add(rank);
  for (const id of list(saved.exclusionClasses).map(exclusionClassId)) {
    if (catalog.servants.some((person) => exclusionClassId(person.classId) === id)) exclusionClasses.add(id);
  }
  const defaultSize = Number($('size').value);
  const defaultSupport = Number(saved.fields?.support ?? availableSupport(presets.get(key)));
  const savedFormations = list(saved.formations).filter((draft) => Array.isArray(draft?.locked));
  formations = (savedFormations.length ? savedFormations : [{locked: list(saved.locked)}]).map((draft) => ({
    size: Number.isInteger(draft.size) && draft.size >= 1 && draft.size <= 6 ? draft.size : defaultSize,
    support: Number.isInteger(draft.support) && draft.support >= 0 && draft.support <= 6 ? draft.support : defaultSupport,
    locked: Array.from({length: 6}, (_, i) => {
      const item = draft.locked[i] ?? {};
      return {servant: personInfo.has(item.servant) ? item.servant : null,
        form: Number.isSafeInteger(item.form) ? item.form : null,
        support: Boolean(item.support), ce: ceExists(item.ce) ? item.ce : '',
        grand: Boolean(item.grand), rewardCe: ceExists(item.rewardCe) ? item.rewardCe : ''};
    }),
  }));
  $('grand-max').disabled = !$('grand-mode').checked;
  const active = saved.activeFormation;
  showFormation(Number.isInteger(active) && active >= 0 && active < formations.length ? active : 0);
  syncMode();
  updateExclusionCount();
  renderExclusions();
  renderCEPool();
  renderLanternSettings();
  updateRunButton();
  $('active-cache-badge').hidden = !questProfiles.has(key);
}

function runBudget(config) {
  const ordered = String(config.orderedRuns || '').trim();
  const counts = ordered ? ordered.split(/[,，]/).map(s => /^\d+$/.test(s.trim()) ? Number(s) : 0) : [];
  const total = counts.reduce((a, b) => a + b, 0);
  const validOrder = counts.length === (config.formations?.length ?? config.formationCount) && counts.every(x => x > 0 && Number.isSafeInteger(x)) && Number.isSafeInteger(total);
  const ap = config.quest.ap > 0 && config.apBudget != null ? Math.floor(config.apBudget / config.quest.ap) : Infinity;
  const max = Math.min(config.mode === 'runs' ? config.runLimit ?? Infinity : Infinity, ap, config.quest.singleRun ? 1 : Infinity);
  const bound = config.quest.singleRun && max === 1 ? '本关只能打 1 局' :
    max === ap && Number.isFinite(ap) ? '按每局 ' + fmt(config.quest.ap) + ' AP，现有 AP 预算最多可打 ' + fmt(ap) + ' 局' :
    Number.isFinite(max) ? '局数上限为 ' + fmt(max) + ' 局' : '';
  const sum = counts.length <= 5 && counts.length > 1 ? counts.map(fmt).join(' + ') + ' = ' : '';
  const manual = '手动分配 ' + sum + fmt(total) + ' 局';
  return {ordered, total, validOrder, max, bound, manual, ap};
}

function updateBudgetNote() {
  const mode = $('mode').value;
  const b = runBudget({mode, formations, orderedRuns: $('ordered-runs').value,
    quest: {ap: numberIn('quest-ap'), singleRun: presets.get($('quest').value)?.singleRun},
    runLimit: numberIn('runs'), apBudget: numberIn('ap')});
  let note = '';
  if (b.ordered) {
    if (mode !== 'runs') note = '已指定各队局数。请改用按局数规划，或切回自动分配。';
    else if (!b.validOrder) note = '当前有 ' + formations.length + ' 套编队，请为每队填一个正整数，用逗号隔开。';
    else if (b.total > b.max) note = b.manual + '，超出预算。' + b.bound + '。';
    else note = b.manual + '。提高局数上限不会自动增加各队局数。';
  } else if (mode === 'runs' && b.bound) {
    note = '自动分配 · ' + b.bound + '。实际局数以计算结果为准。';
  }
  $('run-budget-note').textContent = note;
  $('run-budget').hidden = !note;
  $('run-budget').classList.toggle('limited', !!b.ordered || b.ap < (numberIn('runs') ?? Infinity));
  $('run-order-tools').hidden = !b.ordered;
}

function activeStageSlot() {
  return (showingFewer ? 'fewer' : 'baseline') + (selectedPlan()?.forceGrouping?.grouped ? 'Grouped' : '');
}

function currentPlanFingerprint() {
  return plannerData.hashFingerprint({
    plannerRevision: 2,
    questKey: $('quest').value,
    config: configFromForm(),
    account: accountForPlan(),
    profile: account?.rotation?.profile,
    stamp: account?.rotation?.stamp,
    demo: accountDemo,
    catalogVersion: catalog.version,
  });
}

function syncResultStaleState() {
  updateBudgetNote();
  $('result-stale').hidden = !result || !resultFingerprint || resultFingerprint === currentPlanFingerprint();
  globalThis.rotationUI?.stale(!$('result-stale').hidden);
}

function persistResultCache(key = $('quest').value) {
  if (!result || !resultConfig || !rotationCache) return;
  const record = plannerData.packResultRecord({
    result,
    config: resultConfig,
    showingFewer,
    stages: {},
    fingerprint: resultFingerprint,
  });
  record.config = resultConfig;
  record.rotationCache = {...rotationCache};
  plannerData.saveResult(key, record).catch(() => {});
}

function resetResultView() {
  updateBudgetNote();
  rotationCache = null;
  restoredPreview = false;
  result = null;
  showingFewer = false;
  resultConfig = null;
  resultFingerprint = '';
  $('result').hidden = true;
  $('result-stale').hidden = true;
  $('results-tab').disabled = true;
  showPlannerTab(false, false, false);
  setError('');
  if (!worker) $('working').textContent = '';
}

function clearResult(deleteCache = false) {
  resultLoadToken++;
  resetResultView();
  if (deleteCache) {
    activePlannerTab = 'team';
    plannerData.deleteResult($('quest').value).catch(() => {});
    savePlannerCache(false);
  }
}

async function loadQuestResult(key, {openResultsTab = false} = {}) {
  const token = ++resultLoadToken;
  let record;
  try {
    record = await plannerData.readResult(key);
  } catch {
    return false;
  }
  if (token !== resultLoadToken || $('quest').value !== key || worker || !plannerData.isValidResultRecord(record)) {
    return false;
  }
  // Cache restoration can race a manual resume or a different quest selection.
  await globalThis.rotationUI?.ready;
  if (token !== resultLoadToken || $('quest').value !== key || worker) return false;
  if (!record.fingerprint || !record.rotationCache || !record.config.quest) return false;
  result = record.result;
  restoredPreview = true;
  rotationCache = record.rotationCache ?? {};
  resultConfig = desktopResultConfig(record.config);
  showingFewer = Boolean(record.showingFewer && result.switchSearch?.alternative);
  resultFingerprint = record.fingerprint ?? '';
  try {
    renderResult({switchTab: openResultsTab, scroll: false});
  } catch {
    resetResultView();
    setError('上次结果无法读取，请重新计算。已结算的周回记录仍保留。');
    return false;
  }
  return true;
}

function canPlan() {
  return Boolean(account || allOwnSlots().some((slot) => manualPeople.has(slot.servant)));
}

function currentOwnSlots() {
  return locked.slice(0, Number($('size').value)).filter((_, index) => index + 1 !== Number($('support').value));
}

function formationDrafts() {
  const current = {locked, size: Number($('size').value), support: Number($('support').value)};
  return formations.map((draft, i) => i === activeFormation ? current : draft);
}

function allOwnSlots() {
  return formationDrafts().flatMap(({locked, size, support}) => locked.slice(0, size).filter((_, i) => i + 1 !== support));
}

function showFormation(index) {
  activeFormation = index;
  const draft = formations[index];
  locked = draft.locked;
  $('size').value = draft.size;
  refreshSupport(draft.support);
  $('formation-select').replaceChildren(...formations.map((_, i) => option(i, `编队 ${i + 1}`)));
  $('formation-select').value = index;
  $('formation-remove').disabled = formations.length < 2;
}

function editFormation(action) {
  formations = formationDrafts();
  let next = activeFormation;
  if (action === 'copy') {
    const draft = formations[activeFormation];
    next = formations.length;
    formations.push({...draft, locked: draft.locked.map((slot) => ({...slot}))});
  } else if (action === 'remove') {
    if (formations.length < 2) return;
    formations.splice(activeFormation, 1);
    next = Math.min(activeFormation, formations.length - 1);
  }
  showFormation(next);
  updateSlot();
}

function updateRunButton() {
  const busy = Boolean(worker) || updatingGameData;
  const issue = formationCEConflict();
  $('ce-conflict').textContent = issue;
  $('ce-conflict').hidden = !issue;
  $('run').disabled = busy || !canPlan() || !!issue;
  $('update-quests').disabled = $('update-team').disabled = busy || !cacheReady;
}

function availableSupport(quest) {
  if (quest?.supportPosition < 0) return 0;
  return Math.min($('size').value, quest?.supportPosition || 3);
}

function updateQuest() {
  const preset = presets.get($('quest').value);
  $('custom-quest-label').hidden=Boolean(preset);
  $('quest-ap').value = preset ? preset.ap ?? '' : 40;
  $('quest-bond').value = preset ? preset.bond ?? '' : 1000;
  const lockedValues = Boolean(preset && !preset.summaryOnly);
  $('quest-ap').readOnly = lockedValues;
  $('quest-bond').readOnly = lockedValues;
  $('grand-max').value = preset?.grandMax ?? 0;
  $('grand-mode').checked = Boolean(preset?.grand);
  $('grand-mode-row').hidden = Boolean(preset && !preset.summaryOnly);
  $('grand-max').disabled = !$('grand-mode').checked;
  const parts = [];
  if (preset?.summaryOnly) parts.push('该条目只有基础资料，关卡限制和活动加成需另行核对。');
  if (preset && preset.bond == null) parts.push('缺少本阶段的基础羁绊，请手动填写。');
  if (preset?.singleRun) parts.push('本阶段按最多 1 局规划。');
  if (preset?.noBattle) parts.push('本阶段没有战斗羁绊。');
  if (preset?.bp) parts.push(`本阶段每局另消耗 ${preset.bp} BP。`);
  if (preset?.extraCost) parts.push('此关卡另有入场道具，AP 预算只计算 AP。');
  if (preset?.grand) parts.push(preset.summaryOnly ? '已按冠位战启用冠位编成，请核对本阶段的实战限制。' : '已加载冠位编成位置。');
  if (preset?.classLabel) parts.push(`仅可编入 ${preset.classLabel}。`);
  if (preset?.mashPaladin) parts.push('编入玛修时固定为圣骑士（COST 16）。「占星的旅途」生效时全队羁绊 +20%。');
  $('quest-note').textContent = parts.join(' ');
  $('active-quest').replaceChildren(element('h2', preset?.name ?? '自定义关卡'),
    element('p', preset ? `关卡 ${preset.id} · 进度 ${preset.phase} · ${recommendedLevel(preset.level, preset.noBattle)}` : '填写每局消耗和基础羁绊。', 'note'));
  const badge = element('span', '有缓存', 'quest-cache-badge');
  badge.id = 'active-cache-badge';
  badge.hidden = !questProfiles.has($('quest').value);
  $('active-quest').firstElementChild.append(badge);
  refreshSupport(availableSupport(preset));
  updateRunButton();
  resetResultView();
}

function refreshSupport(value = $('support').value) {
  const size = Number($('size').value);
  const quest = presets.get($('quest').value);
  const positions = Array.from({length: size}, (_, i) => i + 1);
  if (quest?.fixedSupport && quest.supportPosition > 0 && quest.supportPosition <= size) {
    fillChoices($('support'), [option(quest.supportPosition, `第 ${quest.supportPosition} 位`)], quest.supportPosition);
  } else {
    fillChoices($('support'), [option(0, '无'), ...(quest?.supportPosition < 0 ? [] : positions.map((pos) => option(pos, `第 ${pos} 位`)))], value);
  }
  renderSlots();
}

function variantText(level) { return level ? ' · 满破' : ''; }

function ceQuest() { return presets.get($('quest').value) ?? {}; }

function supportCards() {
  const quest = ceQuest();
  return catalog.ces.filter((ce) => $('region').value !== 'CN' || ce.cn).flatMap((ce) =>
    ce.variants.flatMap((_, level) => engine.ceEffectsForQuest(ce, level, quest, true).length ? [{ce, level}] : []));
}

function importedCardKeys() {
  return new Set((account?.inventory ?? []).flatMap(({id, levels}) => levels.map((level) => `${id}:${level}`)));
}

function importedCardIds() {
  return new Set(account?.ownedCEIds ?? (account?.inventory ?? []).map(({id}) => id));
}

function ownCards() {
  const quest = ceQuest();
  return [...new Set([...importedCardKeys(), ...supplementedCEs])].map((key) => {
    const [id, level] = key.split(':').map(Number);
    return {ce: ceInfo.get(id), level};
  }).filter(({ce, level}) => ce && engine.ceEffectsForQuest(ce, level, quest).length);
}

function anyOwnCards() {
  const quest = ceQuest();
  return catalog.ces.flatMap((ce) => ce.variants.flatMap((_, level) =>
    engine.ceEffectsForQuest(ce, level, quest).length ? [{ce, level}] : []));
}

function cardName(key) {
  if (!key) return '';
  const other = otherCEByKey.get(key);
  if (other) return other.name;
  const [id, level] = key.split(':').map(Number);
  return `${ceInfo.get(id).name}${variantText(level)}`;
}

function crownAllowed(index) {
  const position = presets.get($('quest').value)?.grandPositions;
  return $('grand-mode').checked && (!position?.length || position.includes(index + 1));
}

function updateSlot() {
  cancelWork();
  renderSlots();
  renderLanternSettings();
  updateRunButton();
  syncResultStaleState();
  savePlannerCache();
}

function chooseCard(title, automaticText, selected, initialCatalog, sources, onChoice) {
  const dialog = $('card-picker');
  const content = $('picker-content');
  $('picker-title').textContent = title;
  const search = element('input');
  search.type = 'search';
  search.placeholder = '名称、编号或 ID';
  search.setAttribute('aria-label', '搜索候选');
  const list = element('div', '', 'picker-list');
  const filters = element('div', '', 'picker-filters');
  const source = sources.length > 1 ? element('select') : null;
  if (source) {
    source.setAttribute('aria-label', '候选范围');
    fillChoices(source, sources.map(({name}, i) => option(i, name)), initialCatalog);
    filters.append(source);
  }
  filters.append(search);
  function renderChoices() {
    const query = search.value.trim().toLowerCase();
    const entries = sources[Number(source?.value ?? 0)].cards.filter((card) =>
      `${card.name} ${card.id} ${card.search ?? ''}`.toLowerCase().includes(query));
    const auto = element('button', automaticText, 'picker-option');
    auto.onclick = () => { dialog.close(); onChoice(null); };
    const rows = entries.slice(0, 80).map((card) => {
      const button = element('button', '', 'picker-option');
      button.setAttribute('aria-pressed', String(card.key === selected));
      if (card.portrait) button.append(cardPortrait(card.portrait));
      const text = element('span');
      text.append(element('strong', card.name), element('small', card.detail));
      button.append(text);
      if (card.blocked) {
        button.disabled = true;
        button.title = card.blocked;
        text.append(element('small', card.blocked));
      } else button.onclick = () => onChoice(card);
      return button;
    });
    list.replaceChildren(...(automaticText ? [auto] : []), ...rows);
    if (!entries.length) list.append(element('p', '没有符合条件的项目。', 'note'));
    if (entries.length > rows.length) list.append(element('p', `显示 ${rows.length} / ${entries.length}，可继续输入名称缩小范围。`, 'note'));
  }
  content.replaceChildren(filters, list);
  renderChoices();
  search.addEventListener('input', renderChoices);
  source?.addEventListener('change', renderChoices);
  dialog.showModal();
  $('picker-close').focus();
}

function editManualPerson(person, onSave) {
  const previous = manualPeople.get(person.id);
  const picker = $('card-picker');
  const content = $('picker-content');
  $('picker-title').textContent = person.name;
  const form = element('form', '', 'manual-form');
  const pointsLabel = element('label', '累计羁绊点数');
  const points = element('input');
  points.type = 'number';
  points.min = '0';
  points.required = true;
  points.value = previous?.points ?? 0;
  pointsLabel.append(points);
  const levelLabel = element('label', '当前已解锁上限');
  const level = element('select');
  const minimum = person.id === 800100 ? 5 : 10;
  fillChoices(level, person.growth.slice(minimum - 1).map((_, i) => option(i + minimum, `Lv.${i + minimum}`)), previous?.maxRank ?? minimum);
  levelLabel.append(level);
  const ascensionLabel = element('label', '最高已解锁战斗形象');
  const ascension = element('select');
  fillChoices(ascension, [0, 2, 4].map((value, i) => option(value, `第 ${i + 1} 形象`)), previous?.ascension ?? 4);
  ascensionLabel.append(ascension);
  const costumes = element('details', '', 'manual-costumes');
  costumes.append(element('summary', '已解锁灵衣'));
  const now = Date.now();
  const costumeOptions = Object.entries(person.variants).filter(([, variant]) =>
    !variant.storyOnly && engine.costumeReleasedInCn(variant, now));
  for (const [form, variant] of costumeOptions) {
    const label = element('label', '', 'check');
    const checkbox = element('input');
    checkbox.type = 'checkbox';
    checkbox.value = variant.costumeId;
    checkbox.checked = previous?.availableForms?.includes(Number(form)) ?? false;
    label.append(checkbox, variant.name);
    costumes.append(label);
  }
  const error = element('p', '', 'error');
  error.hidden = true;
  const confirm = element('button', '锁定从者', 'primary');
  confirm.type = 'submit';
  form.append(element('p', '手动录入的从者仅用于锁定位置。填写游戏中的累计点数。', 'note'), pointsLabel, levelLabel, ascensionLabel);
  if (costumeOptions.length) form.append(costumes);
  form.append(error, confirm);
  form.onsubmit = (event) => {
    event.preventDefault();
    const amount = Number(points.value);
    const cap = Number(level.value);
    if (!Number.isSafeInteger(amount) || amount < 0 || amount > person.growth[cap - 1]) {
      error.textContent = '累计点数应介于 0 和该已解锁等级的点数上限之间。';
      error.hidden = false;
      return;
    }
    const selected = Number(ascension.value);
    const unlockedCostumes = [...costumes.querySelectorAll('input:checked')].map((input) => Number(input.value));
    manualPeople.set(person.id, {id: person.id, points: amount, rank: person.growth.filter((threshold) => threshold <= amount).length,
      maxRank: cap, ascension: selected, availableForms: engine.unlockedForms(person, selected, unlockedCostumes), grand: false});
    picker.close();
    onSave(person.id);
  };
  content.replaceChildren(form);
}

function pickServant(slot, index) {
  const captured = new Map((account?.servants ?? []).map((person) => [person.id, person]));
  const quest = presets.get($('quest').value) ?? {};
  const createEntry = (person, data) => ({id: person.id, key: person.id, name: person.name, search: `No.${person.no}`,
    detail: data ? `Lv.${data.rank}/${data.maxRank} · ${fmt(data.points)} 点` : `No.${person.no} · 手动输入点数`,
    portrait: `portraits/svt-${person.id}.png`, person});
  const imported = [...captured.values()].filter((person) => engine.canDeploy(quest, personInfo.get(person.id), person))
    .map((person) => createEntry(personInfo.get(person.id), person));
  const all = catalog.servants.filter((person) => person.growth.length >= (person.id === 800100 ? 5 : 10))
    .filter((person) => engine.canDeploy(quest, person, captured.get(person.id) ?? {
      ascension: 4, availableForms: Object.keys(person.variants).filter((form) => !person.variants[form].storyOnly).map(Number),
    }))
    .map((person) => createEntry(person, captured.get(person.id) ?? manualPeople.get(person.id)));
  const save = (id) => {
    if (slot.servant !== id) { slot.form = null; slot.grand = false; slot.rewardCe = ''; }
    slot.servant = id;
    updateSlot();
  };
  chooseCard(`第 ${index + 1} 位 · 从者`, '取消锁定，自动选择', slot.servant, account ? 0 : 1, [
    {name: '抓包持有从者', cards: imported}, {name: '全图鉴 / 手动录入', cards: all},
  ], (card) => {
    if (!card) { save(null); return; }
    if (captured.has(card.id)) { $('card-picker').close(); save(card.id); }
    else editManualPerson(card.person, save);
  });
}

function formationCELocks(stock, draft, editIndex, editField) {
  const check = stock.reservations();
  let issue = '';
  for (const [i, slot] of draft.locked.slice(0, draft.size).entries()) {
    for (const field of slot.grand ? ['ce', 'rewardCe'] : ['ce']) {
      if (i === editIndex && field === editField) continue;
      const key = slot[field];
      if (!key || otherCEByKey.has(key) || excludedCE(key)) continue;
      const [id, level] = key.split(':').map(Number);
      const ce = ceInfo.get(id);
      if (!ce) continue;
      const conflict = check(ce, level, i + 1 === draft.support, i, field === 'rewardCe');
      if (conflict && !issue) issue = conflict.message;
    }
  }
  return {check, issue};
}

function lineupCEInventory() {
  return engine.availableCEInventory(catalog.ces, account, supplementedCEs);
}

function formationCEConflict() {
  const stock = engine.ceStock(catalog.ces, lineupCEInventory(), supplementedCEs);
  for (const [i, draft] of formationDrafts().entries()) {
    const {issue} = formationCELocks(stock, draft);
    if (issue) return `编队 ${i + 1} · ${issue}。请更换礼装或取消锁定。`;
  }
  return '';
}

function pickCE(slot, index, isSupport, reward) {
  const field = reward ? 'rewardCe' : 'ce';
  const {check} = formationCELocks(engine.ceStock(catalog.ces, lineupCEInventory(), supplementedCEs), formationDrafts()[activeFormation], index, field);
  const placeholders = [...otherCEByKey].map(([key, ce]) => ({id: ce.id, key, name: ce.name,
    detail: `占用礼装位 · COST ${isSupport || reward ? 0 : ce.cost} · 无羁绊加成`}));
  const options = (cards) => [...placeholders, ...cards.filter(({ce}) => !excludedCEIds.has(ce.id)).map(({ce, level}) => ({id: ce.id, key: `${ce.id}:${level}`,
    blocked: check(ce, level, isSupport)?.message,
    name: ce.name + variantText(level), detail: ceDescription(ce, level, isSupport, reward), portrait: `portraits/ce-${ce.id}.png`}))];
  const sources = isSupport ? [{name: '助战礼装', cards: options(supportCards())}] : [
    {name: '自有候选礼装', cards: options(ownCards())}, {name: '图鉴 / 仅锁定此位置', cards: options(anyOwnCards())},
  ];
  chooseCard(`第 ${index + 1} 位 · ${reward ? '报酬提升 · 0 COST · ' : '普通'}礼装`, '取消锁定，自动选择', slot[field],
    isSupport || account ? 0 : 1, sources, (card) => {
      if ($('card-picker').open) $('card-picker').close();
      slot[field] = card?.key ?? '';
      updateSlot();
    });
}

function excludedCE(key) {
  return !!key && !otherCEByKey.has(key) && excludedCEIds.has(Number(key.split(':')[0]));
}

function renderCEExclusions() {
  const container = $('ce-ex-list');
  const scope = $('ce-ex-scope').value;
  const owned = importedCardIds();
  const added = new Set([...supplementedCEs].map(k => Number(k.split(':')[0])));
  const mine = id => owned.has(id) || added.has(id);
  const norm = s => s.normalize('NFKC').toLowerCase().replace(/[\s·・]+/g, '');
  const term = norm($('ce-ex-query').value);
  const matches = [...ceInfo.values()].filter(({id,name}) =>
    (scope === 'all' || (scope === 'out' ? excludedCEIds.has(id) : mine(id))) &&
    norm(name + ' ' + id).includes(term));
  matches.sort((a,b) => Number(mine(b.id)) - Number(mine(a.id)) || Number(b.cn) - Number(a.cn));
  const stats = () => {
    $('ce-exclude-count').textContent = '已排除 ' + excludedCEIds.size + ' 种';
    $('ce-ex-clear').disabled = !excludedCEIds.size;
  };
  stats();
  container.replaceChildren(...matches.map(({id,name,cn,cost}) => {
    const row = element('label', '', 'ce-ex-row');
    const input = element('input');
    input.type = 'checkbox';
    input.value = String(id);
    input.checked = excludedCEIds.has(id);
    input.setAttribute('aria-label', '排除' + name);
    const pic = element('img');
    pic.alt = '';
    pic.loading = 'lazy';
    pic.onerror = () => { pic.hidden = true; };
    pic.src = 'portraits/ce-' + id + '.png';
    const title = element('span', name);
    const source = owned.has(id) ? '已持有' : added.has(id) ? '手动附加' : cn ? '图鉴' : '日服图鉴';
    title.append(element('small', source + ' · COST ' + cost));
    row.append(input, pic, title);
    input.onchange = () => {
      if (input.checked) excludedCEIds.add(id);
      else excludedCEIds.delete(id);
      if (scope === 'out') renderCEExclusions();
      else stats();
      renderCEPriority();
      updateSlot();
    };
    return row;
  }));
  if (!matches.length) container.append(element('p',scope === 'out' && !excludedCEIds.size ? '当前没有排除的礼装。' : '没有匹配的礼装。','note'));
}

function renderCEPool() {
  renderCEExclusions();
  const captured = importedCardKeys();
  $('ce-pool-count').textContent = `抓包持有 ${captured.size} 项 · 手动附加 ${supplementedCEs.size} 项`;
  $('supplemented-ces').replaceChildren(...[...supplementedCEs].map((key) => {
    const row = element('div', '', 'section-top filter-row');
    const remove = element('button', '移除');
    remove.type = 'button';
    remove.setAttribute('aria-label', `移除附加礼装 ${cardName(key)}`);
    remove.onclick = () => { supplementedCEs.delete(key); renderCEPool(); updateSlot(); };
    row.append(element('span', cardName(key)), remove);
    return row;
  }));
  renderCEPriority();
}

function isPriorityCE(key) {
  const [id, level] = key.split(':').map(Number);
  return ceInfo.get(id)?.variants[level]?.own?.some((effect) => effect.rate === 50);
}

function orderedCEPriorityKeys() {
  const available = new Set([...importedCardKeys(), ...supplementedCEs].filter(key => !excludedCE(key) && isPriorityCE(key)).sort());
  const ranked = cePriorityKeys.filter((key) => available.delete(key));
  return [...ranked, ...available];
}

function moveCEPriority(key, targetKey) {
  const ordered = orderedCEPriorityKeys();
  const from = ordered.indexOf(key), to = ordered.indexOf(targetKey);
  if (from < 0 || to < 0 || from === to) return;
  const visible = new Set(ordered);
  const saved = new Set(cePriorityKeys);
  const all = [...saved, ...ordered.filter((item) => !saved.has(item))];
  ordered.splice(from, 1);
  ordered.splice(to, 0, key);
  // Keep the positions of cards that are absent from this quest's list.
  let index = 0;
  cePriorityKeys = all.map((item) => visible.has(item) ? ordered[index++] : item);
  cancelWork();
  syncResultStaleState();
  renderCEPriority(key);
  savePlannerCache(false);
}

function renderCEPriority(focusKey) {
  const rows = $('ce-priority-list');
  const captured = importedCardKeys();
  const keys = orderedCEPriorityKeys();
  rows.hidden = keys.length === 0;
  $('ce-priority-empty').hidden = keys.length !== 0;
  rows.replaceChildren(...keys.map((key, index) => {
    const row = element('li');
    row.dataset.ceKey = key;
    const card = element('div', '', 'ce-priority-card');
    const name = cardName(key);
    const label = element('span', name);
    label.append(element('small', captured.has(key) ? '账号持有' : '手动附加'));
    const handle = element('button', '拖动', 'ce-priority-handle');
    handle.type = 'button';
    handle.disabled = keys.length < 2;
    handle.setAttribute('aria-label', `调整${name}的优先级`);
    handle.onkeydown = (event) => {
      if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return;
      event.preventDefault();
      moveCEPriority(key, keys[index + (event.key === 'ArrowUp' ? -1 : 1)]);
    };
    let target = null;
    function targetAt(event) {
      const item = document.elementFromPoint(event.clientX, event.clientY)?.closest('li[data-ce-key]');
      return item?.parentElement === rows && item !== row ? item : null;
    }
    handle.onpointerdown = (event) => {
      if (event.button !== 0 || !event.isPrimary) return;
      handle.setPointerCapture(event.pointerId);
      row.classList.add('ce-priority-dragging');
    };
    handle.onpointermove = (event) => {
      if (!handle.hasPointerCapture(event.pointerId)) return;
      target?.classList.remove('ce-priority-target');
      target = targetAt(event);
      target?.classList.add('ce-priority-target');
    };
    handle.onpointerup = (event) => {
      if (handle.hasPointerCapture(event.pointerId)) moveCEPriority(key, targetAt(event)?.dataset.ceKey);
    };
    handle.onlostpointercapture = () => {
      row.classList.remove('ce-priority-dragging');
      target?.classList.remove('ce-priority-target');
      target = null;
    };
    card.append(cardPortrait(`portraits/ce-${key.split(':')[0]}.png`), label, handle);
    row.append(card);
    return row;
  }));
  if (focusKey) rows.children[keys.indexOf(focusKey)]?.querySelector('button').focus({preventScroll: true});
}

function addCE() {
  const captured = importedCardIds();
  const quest = ceQuest();
  const cards = catalog.ces.filter((ce) => !excludedCEIds.has(ce.id) && engine.ceEffectsForQuest(ce, 1, quest).length &&
    !captured.has(ce.id) && !supplementedCEs.has(`${ce.id}:1`)).map((ce) => ({
      id: ce.id, key: `${ce.id}:1`, name: `${ce.name} · 满破`, jpOnly: !ce.cn,
      detail: `${ceDescription(ce, 1)}${ce.cn ? '' : ' · 日服资料'}`, portrait: `portraits/ce-${ce.id}.png`,
    }));
  chooseCard('附加自有礼装', null, null, 0, [
    {name: '全部未持有 · 满破', cards},
    {name: '国服未收录的日服礼装', cards: cards.filter((card) => card.jpOnly)},
  ], (card) => {
    $('card-picker').close();
    supplementedCEs.add(card.key);
    renderCEPool();
    updateSlot();
  });
}

function lanternRecipients() {
  const pinned = new Set(allOwnSlots().map((slot) => slot.servant));
  const quest = ceQuest();
  return accountForPlan().servants.filter((row) => row.maxRank >= 10 && row.maxRank < 15 &&
    (!excludedServants.has(row.id) || pinned.has(row.id)) && personInfo.get(row.id)?.growth[14] != null &&
    engine.canDeploy(quest, personInfo.get(row.id), row));
}

function pickLanternServant() {
  const cards = lanternRecipients().filter(({id}) => !manualLanterns.has(id)).map(({id, rank, maxRank}) => ({
    id, key: id, maxRank, name: personName(id), portrait: `portraits/svt-${id}.png`,
    detail: `羁绊 Lv.${rank} / 已解锁 Lv.${maxRank} · 最多可喂 ${15 - maxRank} 个`,
  }));
  chooseCard('指定梦火从者', null, null, 0, [{name: '可规划梦火的从者', cards}], (card) => {
    $('card-picker').close();
    const maxLevel = fixed15Ids.has(card.id) ? 15 : Math.min(15, card.maxRank + 1);
    manualLanterns.set(card.id, {id: card.id, maxLevel, mustFinish: false});
    updateSlot();
  });
}

function pendingLanterns() {
  return (account?.servants ?? []).filter(({id, maxRank, points}) =>
    maxRank > 10 && points < personInfo.get(id)?.growth[maxRank - 1]);
}

function deployablePendingLanterns() {
  const quest = ceQuest();
  return pendingLanterns().filter((row) => engine.canDeploy(quest, personInfo.get(row.id), row));
}

function renderLanternCatchUp() {
  const candidates = deployablePendingLanterns();
  const selectAll = $('lantern-catch-up-select-all');
  const updateSelectAll = () => { selectAll.disabled = candidates.every(({id}) => lanternCatchUpIds.has(id)); };
  const rows = candidates.map(({id, rank, maxRank, points}) => {
    const label = element('label', '', 'check filter-row');
    const checkbox = element('input');
    checkbox.type = 'checkbox';
    checkbox.checked = lanternCatchUpIds.has(id);
    checkbox.oninput = () => {
      if (checkbox.checked) lanternCatchUpIds.add(id);
      else lanternCatchUpIds.delete(id);
      updateSelectAll();
    };
    const name = element('span', personName(id));
    const gap = personInfo.get(id).growth[maxRank - 1] - points;
    name.append(element('small', `羁绊 Lv.${rank}/${maxRank} · 还差 ${fmt(gap)} 点`));
    label.append(checkbox, name, cardPortrait(`portraits/svt-${id}.png`));
    return label;
  });
  const empty = account ? '当前关卡没有可上阵且需要补刷梦火的从者。' : '导入账号后显示可补刷的从者。';
  $('lantern-catch-up-list').replaceChildren(...(rows.length ? rows : [element('p', empty, 'note')]));
  updateSelectAll();
}

function selectAllLanternCatchUp() {
  for (const {id} of deployablePendingLanterns()) lanternCatchUpIds.add(id);
  cancelWork();
  renderLanternCatchUp();
  syncResultStaleState();
  savePlannerCache();
}

function renderLanternSettings() {
  renderLanternCatchUp();
  const eligible = new Map(lanternRecipients().map((row) => [row.id, row]));
  const owned = new Map(accountForPlan().servants.map((row) => [row.id, row]));
  const quest = ceQuest();
  const pinned = new Set(allOwnSlots().map((slot) => slot.servant));
  $('add-lantern-servant').disabled = ![...eligible.keys()].some((id) => !manualLanterns.has(id));
  $('manual-lanterns').replaceChildren(...[...manualLanterns.values()].map((entry) => {
    const row = element('div', '', 'manual-lantern-row');
    const person = owned.get(entry.id);
    const available = person && person.maxRank >= 10 && (!excludedServants.has(entry.id) || pinned.has(entry.id)) &&
      engine.canDeploy(quest, personInfo.get(entry.id), person);
    const name = element('strong', personName(entry.id));
    const target = element('label', '最高羁绊等级');
    const level = element('select');
    fillChoices(level, [11, 12, 13, 14, 15].map((n) => option(n, `Lv.${n}`)), entry.maxLevel);
    level.onchange = () => {
      entry.maxLevel = Number(level.value);
      if (entry.maxLevel < 15) fixed15Ids.delete(entry.id);
      updateSlot();
    };
    target.append(level);
    const complete = element('label', '', 'check');
    const must = element('input');
    must.type = 'checkbox';
    must.checked = entry.mustFinish;
    must.onchange = () => { entry.mustFinish = must.checked; savePlannerCache(); };
    complete.append(must, element('span', '必须全部喂完并刷满'));
    const remove = element('button', '移除');
    remove.type = 'button';
    remove.onclick = () => { manualLanterns.delete(entry.id); updateSlot(); };
    row.append(name, target, complete, remove);
    const description = available ? `已解锁 Lv.${person.maxRank} · 到 Lv.${entry.maxLevel} 还需 ${Math.max(0, entry.maxLevel - person.maxRank)} 个梦火`
      : '当前关卡或账号下无法为该从者规划梦火。';
    row.append(element('small', description, 'note manual-lantern-warning'));
    return row;
  }));
}

function formSelector(slot, index, forms) {
  const selector = element('div', '', 'slot-form');
  selector.setAttribute('role', 'group');
  selector.setAttribute('aria-label', `第 ${index + 1} 位 · 战斗形象`);
  const formText = ({name, cost}) => slot.servant === 800100 ? `${name} · COST ${cost}` : name;
  if (forms[0].forced) {
    selector.append(element('span', `${formText(forms[0])}（固定）`));
    return selector;
  }
  const choices = [{form: null, label: '自动选择形象'}, ...forms.map((form) => ({form: form.form, label: formText(form)}))];
  const selected = choices.findIndex(({form}) => form === slot.form);
  const value = element('span', choices[selected].label);
  const arrow = (direction, symbol, label) => {
    const button = element('button', symbol);
    button.id = `slot-form-${index}-${direction}`;
    button.type = 'button';
    button.setAttribute('aria-label', `${label}战斗形象，当前：${value.textContent}`);
    button.onclick = () => {
      slot.form = choices[(selected + direction + choices.length) % choices.length].form;
      updateSlot();
      $(button.id)?.focus();
    };
    return button;
  };
  selector.append(arrow(-1, '‹', '上一个'), value, arrow(1, '›', '下一个'));
  return selector;
}

function renderSlots() {
  const size = Number($('size').value);
  const supportPos = Number($('support').value);
  const allowedGear = (list) => new Set(list.map(({ce, level}) => `${ce.id}:${level}`));
  const own = anyOwnCards();
  const ownKeys = allowedGear(own);
  const quest = ceQuest();
  const effects = own.flatMap(({ce, level}) => [
    ...engine.ceEffectsForQuest(ce, level, quest),
    ...engine.ceEffectsForQuest(ce, level, quest, true),
  ]);
  const captured = new Map((account?.servants ?? []).map((person) => [person.id, person]));
  const formsById = new Map();
  const drafts = formationDrafts();
  const supportKeys = drafts.some(({support}) => support > 0) ? allowedGear(supportCards()) : new Set();
  for (const draft of drafts) for (let i = 0; i < draft.size; i++) {
    const slot = draft.locked[i];
    const isSupport = i + 1 === draft.support;
    if (!crownAllowed(i)) { slot.grand = false; slot.rewardCe = ''; }
    if (Boolean(slot.support) !== isSupport) { slot.ce = ''; slot.grand = false; slot.rewardCe = ''; }
    if (!isSupport && slot.servant) {
      const person = captured.get(slot.servant) ?? manualPeople.get(slot.servant);
      if (!formsById.has(slot.servant)) formsById.set(slot.servant,
        person ? engine.manualFormChoices(quest, personInfo.get(slot.servant), person, effects) : []);
      if (!formsById.get(slot.servant).some(({form, forced}) => !forced && form === slot.form)) slot.form = null;
    }
    const allowed = isSupport ? supportKeys : ownKeys;
    for (const field of ['ce', 'rewardCe']) {
      if (slot[field] && !otherCEByKey.has(slot[field]) && !allowed.has(slot[field])) slot[field] = '';
    }
    slot.support = isSupport;
  }
  const rows = [];
  for (let i = 0; i < size; i++) {
    const slot = locked[i];
    const isSupport = i + 1 === supportPos;
    const allowCrown = crownAllowed(i);
    const row = element('div', '', `slot${isSupport ? ' support' : ''}${allowCrown ? ' crown-position' : ''}${slot.grand ? ' crowned' : ''}`);
    const position = element('span', isSupport ? '助战' : String(i + 1));
    const servant = element('button', isSupport ? '借用助战' : slot.servant ? personName(slot.servant) : '选择从者', 'slot-choice');
    servant.type = 'button';
    servant.disabled = isSupport;
    servant.setAttribute('aria-label', `第 ${i + 1} 位 · ${servant.textContent}`);
    servant.onclick = () => pickServant(slot, i);
    const gear = element('div', '', 'slot-gear');
    const ce = element('button', excludedCE(slot.ce) ? '自动选择 · 原礼装已排除' : slot.ce ? cardName(slot.ce) : slot.grand ? '① 通常礼装' : '普通礼装', 'slot-choice');
    ce.type = 'button';
    ce.onclick = () => pickCE(slot, i, isSupport, false);
    gear.append(ce);
    if (slot.grand) {
      const bond = element('span', '② 牵绊礼装 · 0 COST', 'bond-static');
      bond.title = '游戏只允许装备该从者自身的牵绊礼装。本栏保留游戏当前设置。';
      gear.append(bond);
      const extra = element('button', excludedCE(slot.rewardCe) ? '③ 自动选择 · 原礼装已排除' : slot.rewardCe ? cardName(slot.rewardCe) + ' · 0 COST' : '③ 报酬提升 · 0 COST', 'slot-choice crown-choice');
      extra.type = 'button';
      extra.title = '报酬提升礼装 · COST 0';
      extra.onclick = () => pickCE(slot, i, isSupport, true);
      gear.append(extra);
    }
    row.append(position, servant, gear);
    if (allowCrown) {
      const crown = element('button', slot.grand ? '已冠位' : '设冠位', 'crown-toggle');
      crown.type = 'button';
      crown.disabled = !isSupport && (!slot.servant || (!slot.grand && currentOwnSlots().filter((position) => position.grand).length >= 5));
      crown.setAttribute('aria-pressed', String(slot.grand));
      crown.onclick = () => {
        slot.grand = !slot.grand;
        if (!slot.grand) slot.rewardCe = '';
        const count = currentOwnSlots().filter((position) => position.grand).length;
        if (count > Number($('grand-max').value)) $('grand-max').value = count;
        updateSlot();
      };
      row.append(crown);
    }
    if (!isSupport && slot.servant) {
      const forms = formsById.get(slot.servant);
      if (forms.length > 1 || forms[0]?.forced || (forms.length && slot.form != null)) row.append(formSelector(slot, i, forms));
      const label = element('label', '', 'check slot-bond15');
      const toggle = element('input');
      toggle.type = 'checkbox';
      const id = slot.servant;
      toggle.checked = fixed15Ids.has(id);
      toggle.setAttribute('aria-label', `${personName(id)}：允许刷到羁绊 Lv.15`);
      toggle.onchange = () => {
        if (toggle.checked) {
          fixed15Ids.add(id);
          const entry = manualLanterns.get(id);
          if (entry) entry.maxLevel = 15;
        } else {
          fixed15Ids.delete(id);
        }
        updateSlot();
      };
      label.append(toggle, element('span', '允许刷到羁绊 Lv.15'));
      row.append(label);
    }
    if (i === 0 || i === 3) rows.push(element('div', i === 0 ? '前排' : '后排', 'slot-heading'));
    rows.push(row);
  }
  $('slots').replaceChildren(...rows);
  $('crown-note').textContent = $('grand-mode').checked
    ? '冠位从者只计算第 1 栏通常礼装的 COST。第 2 栏保留自身牵绊礼装，第 3 栏可锁定报酬提升礼装或自动分配，均为 0 COST。'
    : '所选关卡未启用冠位礼装位。';
}

function ceDescription(ce, level, support = false, reward = false) {
  const effects = engine.ceEffectsForQuest(ce, level, ceQuest(), support);
  const text = [...new Set(effects.map((e) => [e.rate ? `+${e.rate / 10}%` : '', e.flat ? `+${e.flat}` : ''].filter(Boolean).join(' ')))];
  const targeted = effects.some((effect) => effect.target?.length || effect.groups?.length || effect.wearer?.length || !effect.team);
  const outfit = effects.some((effect) => effect.target?.includes(2780) || effect.groups?.some((group) => group.includes(2780)));
  return `${targeted ? '定向' : '通用'} · ${text.length ? `${support ? '助战 ' : ''}${text.join(' / ')}` : '无羁绊加成'}${reward ? ' · COST 0' : support ? '' : ` · COST ${ce.cost}`}${outfit ? ' · 灵衣按简中服实装计算' : ''}`;
}

const exclusionRows = new Map();

function buildExclusionFilters() {
  const classIds = [...new Set(catalog.servants.map(({classId}) => exclusionClassId(classId)))].sort((a, b) => a - b);
  for (const [id, values, selection, labelFor] of [
    ['exclusion-rarity', [5, 4, 3, 2, 1, 0], exclusionRarities, (rank) => `${rank}★`],
    ['exclusion-class', classIds, exclusionClasses, (id) => globalThis.BOND_QUEST_CLASSES.icons[id]?.label ?? `职阶 ${id}`],
  ]) {
    $(id).replaceChildren(...[null, ...values].map((value) => {
      const label = value == null ? '全部' : labelFor(value);
      const button = element('button', label);
      button.type = 'button';
      button.dataset.filterValue = value ?? '';
      if (id === 'exclusion-class' && value != null) {
        const icon = classImage(value, 'exclusion-class-icon');
        if (icon) {
          button.setAttribute('aria-label', label);
          button.replaceChildren(icon);
        }
      }
      button.addEventListener('click', () => {
        if (value == null) selection.clear();
        else if (selection.has(value)) selection.delete(value);
        else selection.add(value);
        renderExclusions();
        savePlannerCache();
      });
      return button;
    }));
  }
}

function visibleExclusions() {
  const query = $('filter-query').value.trim().toLowerCase();
  return (account?.servants ?? []).flatMap((person) => {
    const data = personInfo.get(person.id);
    if (!data) return [];
    const rarity = engine.servantRarity(data);
    const classId = exclusionClassId(data.classId);
    if ((exclusionRarities.size && !exclusionRarities.has(rarity)) ||
        (exclusionClasses.size && !exclusionClasses.has(classId))) return [];
    const detail = `Lv.${person.rank}/${person.maxRank} · ${fmt(person.points)} 点`;
    return `${data.name} ${person.id} ${detail}`.toLowerCase().includes(query)
      ? [{id: person.id, name: data.name, detail, rarity, classId}] : [];
  }).sort((a, b) => Number(excludedServants.has(b.id)) - Number(excludedServants.has(a.id)));
}

function setExclusions(ids, exclude) {
  if (!ids.some((id) => excludedServants.has(id) !== exclude)) return;
  cancelWork();
  for (const id of ids) {
    if (exclude) excludedServants.add(id);
    else excludedServants.delete(id);
  }
  updateExclusionCount();
  renderExclusions(true);
  renderLanternSettings();
  syncResultStaleState();
  savePlannerCache();
}

function renderExclusions(preserveScroll = false) {
  const container = $('exclusions');
  const scrollTop = preserveScroll ? container.scrollTop : 0;
  const active = container.contains(document.activeElement) && document.activeElement.matches(':focus-visible')
    ? document.activeElement : null;
  for (const [id, selection] of [['exclusion-rarity', exclusionRarities], ['exclusion-class', exclusionClasses]]) {
    for (const button of $(id).children) {
      const value = button.dataset.filterValue;
      button.setAttribute('aria-pressed', String(value === '' ? !selection.size : selection.has(Number(value))));
    }
  }
  const list = visibleExclusions();
  $('exclude-visible').disabled = $('include-visible').disabled = !list.length;
  $('exclusion-matches').textContent = `显示 ${list.length} 位 · 已选 ${list.filter(({id}) => excludedServants.has(id)).length} 位`;
  const rows = list.map((entry) => {
    let label = exclusionRows.get(entry.id);
    const text = element('span', entry.name);
    const icon = classImage(entry.classId, 'servant-class-icon');
    if (icon) text.prepend(icon);
    text.append(element('small', entry.rarity == null ? entry.detail : `${entry.rarity}★ · ${entry.detail}`));
    if (!label) {
      label = element('label', '', 'check filter-row');
      const checkbox = element('input');
      checkbox.type = 'checkbox';
      checkbox.addEventListener('change', () => setExclusions([entry.id], checkbox.checked));
      label.append(checkbox, text, cardPortrait(`portraits/svt-${entry.id}.png`));
      exclusionRows.set(entry.id, label);
    } else {
      label.children[1].replaceWith(text);
    }
    label.firstElementChild.checked = excludedServants.has(entry.id);
    return label;
  });
  container.replaceChildren(...(rows.length ? rows : [element('p', '暂无匹配项目。', 'note')]));
  if (active?.isConnected) active.focus({preventScroll: true});
  container.scrollTop = scrollTop;
}

function updateExclusionCount() {
  $('exclude-count').textContent = `已排除 ${excludedServants.size} 位`;
}

function acceptAccount(parsed, demo = false) {
  cancelWork();
  // 旧缓存可能同时记有同名五星的两档。候选列表、优先级和求解器使用同一份库存。
  account = {...parsed, inventory: engine.normalizeCEInventory(catalog.ces, parsed.inventory)};
  accountDemo = demo;
  globalThis.bondAdvanced?.reload();
  for (const id of importedCardIds()) supplementedCEs.delete(`${id}:1`);
  account.servants.sort((a, b) => personInfo.get(a.id).no - personInfo.get(b.id).no);
  const pending = pendingLanterns().length;
  const details = [`${account.servants.length} 位可用从者`, `${account.inventory.length} 种持有羁绊礼装`, `${pending} 位梦火未满`];
  if (parsed.ignored.storage) details.push(`灵基保管室 ${parsed.ignored.storage} 位未计入`);
  if (parsed.ignored.unknown) details.push(`资料未收录 ${parsed.ignored.unknown} 位`);
  if (parsed.ignored.missing) details.push(`缺少点数字段 ${parsed.ignored.missing} 位`);
  $('import-status').textContent = `${demo ? '示例账号' : '已导入精确点数'} · ${details.join(' · ')}`;
  const importedIds = new Set(account.servants.map((person) => person.id));
  for (const {locked} of formations) for (const slot of locked) {
    if (slot.servant && !importedIds.has(slot.servant) && !manualPeople.has(slot.servant)) {
      slot.servant = null;
      slot.form = null;
      slot.grand = false;
      slot.rewardCe = '';
    }
  }
  updateExclusionCount();
  renderSlots();
  renderExclusions();
  renderCEPool();
  renderLanternSettings();
  updateRunButton();
  syncResultStaleState();
  savePlannerCache(questProfiles.has($('quest').value));
}

async function importFile(file) {
  if (!file) return;
  try {
    await globalThis.rotationUI.importLocal(file);
  } catch (error) {
    setError(error.message);
  }
}

function demoAccount() {
  const people = catalog.servants.filter((p) => p.id !== 800100 && p.growth.length >= 12).slice(0, 7);
  const inventory = catalog.ces.filter((ce) => ce.cn && ce.variants[1].own.some((e) => e.team && !e.target?.length && !e.groups?.length && !e.field?.length && !e.event && (e.rate === 50 || e.flat > 0)))
    .slice(0, 7).map((ce) => ({id: ce.id, levels: [1]}));
  return {servants: people.map((p, i) => ({id: p.id, rank: i === 0 ? 10 : 9, maxRank: i === 0 ? 11 : 10,
    points: i === 0 ? p.growth[10] - 21000 : p.growth[9] - 19000 - i * 2000, ascension: 4, grand: false})),
    inventory, ignored: {storage: 0, unknown: 0, missing: 0}};
}

function syncMode() {
  const mode = $('mode').value;
  const all = mode === 'all';
  const lanterns = mode === 'lanterns';
  $('run-label').hidden = mode !== 'runs';
  $('lantern-exception-label').hidden = lanterns;
  $('lantern-target-label').hidden = !lanterns;
  $('lantern-target-note').hidden = !lanterns;
  $('lantern-target').disabled = !lanterns;
  $('optimize-quartz-label').hidden = mode !== 'runs';
  $('optimize-quartz').disabled = mode !== 'runs';
  $('level-label').firstChild.textContent = all ? '全员目标等级' : lanterns ? '自动换人羁绊上限' : '羁绊计分上限';
  syncSwitchSettings();
  syncResultStaleState();
}

function syncSwitchSettings() {
  const enabled = $('fewer-switches').checked;
  $('switch-extra-runs-row').hidden = !enabled;
  $('switch-extra-runs').disabled = !enabled;
}

function configFromForm() {
  const base = presets.get($('quest').value);
  const mode = $('mode').value;
  const templates = formationDrafts().map(({locked, size, support}) => locked.slice(0, size).map((slot, i) => {
    const isSupport = i + 1 === support;
    const grand = slot.grand && crownAllowed(i);
    return {support: isSupport, servant: isSupport ? null : slot.servant, form: isSupport ? null : slot.form, ce: excludedCE(slot.ce) ? null : slot.ce || null, grand,
      rewardCe: grand && !excludedCE(slot.rewardCe) ? slot.rewardCe || null : null, allowFixed15: !isSupport && fixed15Ids.has(slot.servant)};
  }));
  return {
    quest: {...base, grand: $('grand-mode').checked, name: base?.name ?? ($('custom-quest-name').value.trim() || '自定义关卡'), ap: numberIn('quest-ap'), bond: numberIn('quest-bond')},
    mode, level: numberIn('level'), maxCost: numberIn('cost'), apBudget: numberIn('ap'),
    runLimit: mode === 'runs' ? numberIn('runs') : null, teaCount: numberIn('tea'), multiplier: numberIn('multiplier'),
    finishLanterns: mode !== 'lanterns' && $('lantern').checked,
    ...globalThis.bondAdvanced?.config(),
    optimizeQuartz: mode === 'runs' && $('optimize-quartz').checked,
    lanternTarget: mode === 'lanterns' ? numberIn('lantern-target') : null,
    autoLanterns: numberIn('auto-lanterns') ?? 0, mustFinishAuto: $('auto-lanterns-finish').checked,
    autoLanternStrategy: $('auto-lanterns-strategy').value,
    manualLanterns: [...manualLanterns.values()],
    lanternCatchUpIds: deployablePendingLanterns().filter(({id}) => lanternCatchUpIds.has(id)).map(({id}) => id),
    eventBonus: $('event').checked, frontBonus: $('front').checked,
    onlyCnSupport: $('region').value === 'CN', grandMax: $('grand-mode').checked ? numberIn('grand-max') ?? 0 : 0,
    exact: $('exact').checked, switchExtraRuns: $('fewer-switches').checked ? numberIn('switch-extra-runs') : null,
    orderedRuns: $('ordered-runs').value.trim(),
    forceGrouping: $('force-grouping').checked,
    supplementedCEs: [...supplementedCEs], excludedServants: [...excludedServants],
    ...(excludedCEIds.size ? {excludedCEIds: [...excludedCEIds].sort((a,b) => a-b)} : {}),
    cePriorityKeys,
    declaredCEs: templates.flatMap((slots) => slots.flatMap((slot) => slot.support ? [] : [slot.ce, slot.rewardCe].filter(Boolean))),
    slots: templates[activeFormation],
    formations: templates,
  };
}

function accountForPlan() {
  const servants = new Map((account?.servants ?? []).map((person) => [person.id, person]));
  for (const slot of allOwnSlots()) {
    if (!servants.has(slot.servant) && manualPeople.has(slot.servant)) servants.set(slot.servant, manualPeople.get(slot.servant));
  }
  return {servants: [...servants.values()], inventory: account?.inventory ?? [], ownedCEIds: account?.ownedCEIds};
}

function cancelWork() {
  if (!worker) return;
  worker.terminate();
  worker = null;
  $('cancel').hidden = true;
  $('search-progress').hidden = true;
  updateRunButton();
}

function searchMemoryMode() {
  const availableMb = globalThis.AndroidPlanner?.availableMemoryMb?.();
  if (Number.isFinite(availableMb) && availableMb >= 0) {
    return availableMb <= 512 ? 'low' : availableMb <= 1024 ? 'balanced' : 'normal';
  }
  const totalGiB = navigator.deviceMemory;
  if (!Number.isFinite(totalGiB)) return 'balanced';
  return totalGiB <= 2 ? 'low' : totalGiB <= 4 ? 'balanced' : 'normal';
}

function calculate(event) {
  event.preventDefault();
  if (globalThis.rotationUI?.busy()) { setError('请先等待当前周回或账号同步结束。'); return; }
  if (!canPlan() || worker || updatingGameData) return;
  const issue = formationCEConflict();
  if (issue) { setError(issue); return; }
  setError('');
  runCalculation({...configFromForm(), memoryMode: searchMemoryMode()});
}

function runCalculation(config) {
  const script = `const createBondEngine = ${createBondEngine.toString()};
    self.onmessage = ({data:{catalog,account,config}}) => {
      try { postMessage({result: createBondEngine().plan(catalog, account, config, (progress) => postMessage({progress}))}); }
      catch(error) { postMessage({error:error.message}); }
    };`;
  const url = URL.createObjectURL(new Blob([script], {type: 'text/javascript'}));
  try {
    worker = new Worker(url);
  } catch (error) {
    setError('无法启动计算线程。请使用 Edge 或 Chrome 打开本地应用。');
    return;
  } finally {
    URL.revokeObjectURL(url);
  }
  updateRunButton();
  $('cancel').hidden = false;
  const progressBar = $('search-progress');
  progressBar.removeAttribute('value');
  progressBar.hidden = false;
  $('working').textContent = config.memoryMode === 'low' ? '正在以节省内存模式计算…' : '正在计算编成…';
  const rotationStages = {
    seeds: '正在尝试不同的起手排法…', swaps: '正在跨队调整从者和礼装…', reorder: '正在重排已有编队…',
    durations: '正在重新分配各队局数…', lanterns: '正在搜索包含梦火的轮换方案…', budget: '正在复核 AP 上限内的编队…',
  };
  worker.onmessage = ({data}) => {
    if (data.progress) {
      const p = data.progress;
      if (p.searchProgress == null) progressBar.removeAttribute('value');
      else progressBar.value = p.searchProgress;
      const status = p.reducingSwitches ? '正在搜索更少换队的方案…'
        : p.rotationSearch ? rotationStages[p.rotationSearch]
        : p.verifying && config.exact ? '已找到方案，正在检查最优性…' : `已规划 ${fmt(p.runs)} 局…`;
      if ($('working').textContent !== status) $('working').textContent = status;
      return;
    }
    cancelWork();
    $('working').textContent = '';
    if (data.error) { setError(data.error); return; }
    resultLoadToken++;
    result = data.result;
    showingFewer = Boolean(result.switchSearch?.alternative);
    resultConfig = desktopResultConfig(config);
    restoredPreview = false;
    rotationCache = {};
    resultFingerprint = currentPlanFingerprint();
    renderResult({switchTab: true, scroll: true});
    persistResultCache();
  };
  worker.onerror = (event) => {
    event.preventDefault();
    cancelWork();
    if (config.memoryMode !== 'low') {
      runCalculation({...config, memoryMode: 'low'});
      return;
    }
    $('working').textContent = '';
    setError('计算线程中断。请减少同时规划的从者或编队后重试。');
  };
  const player = accountForPlan();
  const servants = player.servants.map(({id}) => personInfo.get(id)).filter(Boolean);
  worker.postMessage({catalog: {servants, ces: catalog.ces, rateCap: catalog.rateCap}, account: player, config});
}

const personName = (id) => personInfo.get(id)?.name ?? `${id}`;

function syncBackToTop() {
  $('back-to-top').hidden = $('result').hidden || window.scrollY <= 0;
}

function showPlannerTab(results, scroll = false, persist = true) {
  const showResults = Boolean(results && result);
  $('planner-input').hidden = showResults;
  $('result').hidden = !showResults;
  $('team-tab').setAttribute('aria-pressed', String(!showResults));
  $('results-tab').setAttribute('aria-pressed', String(showResults));
  if (scroll) window.scrollTo(0, 0);
  syncBackToTop();
  if (persist) {
    activePlannerTab = showResults ? 'results' : 'team';
    savePlannerCache(false);
  }
}

function selectedPlan() { return showingFewer ? result?.switchSearch?.alternative : result; }

function visiblePlan() {
  const plan = selectedPlan();
  return plan?.forceGrouping?.grouped ?? plan;
}

function renderSwitchComparison(baseline) {
  const search = baseline.switchSearch;
  const choices = $('plan-choice');
  const status = $('switch-search-note');
  choices.hidden = !search?.alternative;
  status.hidden = !search;
  if (!search) return;
  const all = resultConfig.mode === 'all';
  const alternative = search.alternative;
  if (alternative) {
    choices.replaceChildren(...[[baseline, '原方案', false], [alternative, '少换队方案', true]].map(([base, title, selected]) => {
      const plan = base.forceGrouping?.grouped ?? base;
      const button = element('button', '', 'plan-tab');
      button.type = 'button';
      button.setAttribute('aria-pressed', String(showingFewer === selected));
      button.append(element('strong', title), element('span', `${fmt(plan.runs)} 局 · ${fmt(plan.ap)} AP · 换队 ${fmt(plan.switches)} 次`),
        element('small', `${fmt(plan.total)} 有效羁绊`));
      button.onclick = () => { showingFewer = selected; renderResult({switchTab: true, scroll: false}); persistResultCache(); };
      return button;
    }));
  }
  const outcome = alternative ? search.provenSwitches ? '按当前模型已证明换队次数最少。' : ''
    : search.goalUnavailable ? '目标羁绊受当前已解锁上限限制。'
    : search.baselineSwitches === 0 && search.provenSwitches ? '原方案已无需换队。'
    : search.provenSwitches ? '按当前模型，原方案已达到最少换队次数。'
    : '本次搜索未找到满足目标且换队更少的方案。';
  const goal = resultConfig.mode === 'lanterns' ? `刷满至少 ${fmt(resultConfig.lanternTarget)} 个梦火`
    : all ? '让全员达标' : '保留原方案给每位从者的有效羁绊';
  const tradeoff = alternative && alternative.runs > baseline.runs && alternative.switches < baseline.switches
    ? `多打 ${fmt(alternative.runs - baseline.runs)} 局，少换队 ${fmt(baseline.switches - alternative.switches)} 次。` : '';
  const scope = resultConfig.forceGrouping ? '聚合前的少换队搜索。' : '';
  status.textContent = `${scope}最多 ${fmt(search.ceiling)} 局，${goal}。${tradeoff}${outcome}`;
}

function renderResult({switchTab = true, scroll = true} = {}) {
  $('export-status').hidden = true;
  renderSwitchComparison(result);
  renderGroupingComparison(selectedPlan());
  renderSelectedPlan(visiblePlan(), {switchTab, scroll});
  syncResultStaleState();
}

function renderGroupingComparison(base) {
  const grouping = base.forceGrouping;
  const summary = $('force-grouping-summary');
  const details = $('force-grouping-details');
  summary.hidden = !grouping;
  details.hidden = !grouping?.losses?.length;
  details.open = false;
  const grouped = grouping?.grouped;
  if (!grouped) {
    summary.textContent = grouping?.status === 'alreadyGrouped' ? '相同编队已连续安排。'
      : '本次未能完成强制聚合，当前显示聚合前的方案。';
    $('force-grouping-losses').replaceChildren();
    return;
  }
  const signed = (value) => value > 0 ? `+${fmt(value)}` : value < 0 ? `−${fmt(-value)}` : '±0';
  const differences = [`少换 ${fmt(base.switches - grouped.switches)} 次队`,
    `有效羁绊 ${signed(grouped.total - base.total)}`, `圣晶石 ${signed(grouped.quartz - base.quartz)}`];
  if (base.lanternPlan) differences.push(`刷满梦火 ${signed(grouped.lanternPlan.filled - base.lanternPlan.filled)}`);
  summary.textContent = `强制聚合后 · ${differences.join(' · ')}`;
  $('force-grouping-losses').replaceChildren(...[...grouping.losses].sort((a, b) => b.lost - a.lost).map(({id, lost, levels}) => {
    const missed = levels.length ? ` · 未达到 ${levels.map((level) => `Lv.${level}`).join('、')}` : '';
    return element('p', `${personName(id)} · −${fmt(lost)} 点${missed}`, 'filter-row note');
  }));
}

function stageValue(node, changed) {
  if (changed) node.classList.add('stage-change');
  return node;
}

function stageMilestones(step, lanternMode) {
  const byLevel = new Map();
  for (const {id, levels} of step.milestones) {
    for (const level of levels) {
      if (!byLevel.has(level)) byLevel.set(level, []);
      byLevel.get(level).push(personName(id));
    }
  }
  return [...byLevel].sort(([a], [b]) => a - b).map(([level, people]) => {
    const label = level === resultConfig.level ? (lanternMode ? '本段达到羁绊上限' : '本段达标') : '本段升至';
    const note = element('p', '', 'note stage-note stage-milestone');
    note.append(element('strong', `${label} Lv.${level}`), document.createTextNode(people.join('、')));
    return note;
  });
}

function renderSelectedPlan(result, {switchTab = true, scroll = true} = {}) {
  globalThis.bondAdvanced?.report(result,resultConfig);
  const custom = result.customTeams;
  $('results-title').textContent = custom ? '自定义 · '+custom.name : '轮换方案';
  $('adv-edit').hidden=!!custom;
  document.querySelector('.result-rewards').hidden=!!custom;
  $('result-quest').textContent = resultConfig.quest.name+(custom?'　按指定站位换队，每段对应一套 BBC 编队。请核对 COST 与形象，不自动规划羁绊或梦火。':'');
  const all = resultConfig.mode === 'all';
  const lanternMode = resultConfig.mode === 'lanterns';
  const lantern = result.lanternPlan;
  const feeds = result.feeds ?? [];
  const values = [[result.runs, '计划局数'], [result.ap, '消耗 AP'], [result.total, '有效羁绊'], [result.switches, '换队次数'],
    [result.steps.reduce((n, step) => n + (step.tea ? step.runs : 0), 0), '使用茶壶']];
  if (custom) values[2]=[result.steps.length,'编队段数'];
  if (lanternMode) values.push([lantern.filled, `刷满梦火 / 目标 ${fmt(lantern.target)} 个`]);
  $('metrics').classList.toggle('with-six-metrics', values.length === 6);
  $('metrics').replaceChildren(...values.map(([value, label]) => {
    const tile = element('div', '', 'metric');
    tile.append(element('strong', fmt(value)), document.createTextNode(label));
    return tile;
  }));
  const notes = [];
  if (all && resultConfig.quest.classLabel) notes.push(`达标范围：${result.eligible} 位可上阵的 ${resultConfig.quest.classLabel}。`);
  if (selectedPlan()?.forceGrouping?.grouped) notes.push('当前显示强制聚合后的回放结果。');
  else if (showingFewer) notes.push('当前找到的少换队方案。');
  else if (result.proven) notes.push('按当前模型已证明全局最优。');
  else if (result.noGoalWithinBudget) notes.push('已证明当前预算无法让全员达标。');
  else notes.push('当前找到的轮换方案。尚未证明全局最优。');
  if (resultConfig.orderedRuns) notes.push('已按编队顺序分配局数（' + resultConfig.orderedRuns + '）。');
  if (resultConfig.memoryMode === 'low') notes.push('已采用节省内存的搜索范围。');
  if (result.segmentLimitReached) notes.push('已达到本次可保留的编队段数上限，结果包含已完成的规划。');
  if (!result.proven && !result.unsupported.length && !result.missingThresholds.length) {
    if (all && result.bounds.lowerBound != null) notes.push(`理论最少 ${fmt(result.bounds.lowerBound)} 局。`);
    if (!all && result.bounds.upperBound != null) notes.push(`理论上限 ${fmt(result.bounds.upperBound)} 点。`);
  }
  if (!all && result.limit > result.runs) notes.push(`剩余预算 ${fmt(result.limit - result.runs)} 局。`);
  if (result.stalled) notes.push('未找到还能得分的可行编成。');
  if (!result.eligible) notes.push('当前筛选和编成下没有可纳入的从者。');
  if (result.unsupported.length) notes.push(`存在未计算的关卡限制（${result.unsupported.join('、')}）。`);
  if (result.missingThresholds.length) notes.push(`${result.missingThresholds.length} 位从者缺少目标等级或解锁等级点数。`);
  if (lantern) {
    notes.push(`梦火使用：指定 ${lantern.manualSpent}/${lantern.manualBudget}，自动 ${lantern.autoSpent}/${lantern.autoBudget}。`);
    if (lanternMode && lantern.filled < lantern.target) notes.push(`梦火目标还差 ${fmt(lantern.target - lantern.filled)} 个。`);
    if (!lantern.complete && (!lanternMode || lantern.unmet.length || resultConfig.mustFinishAuto && lantern.autoSpent < lantern.autoBudget)) {
      notes.push('当前方案还有必须喂完或刷满的梦火目标。');
    }
  }
  $('lantern-shortfall-section').hidden = !lantern?.unmet.length;
  $('lantern-shortfalls').replaceChildren(...(lantern?.unmet ?? []).map(({id, gap, catchUpLevel, unavailable}) =>
    element('p', `${personName(id)} · ${catchUpLevel ? `补刷至 Lv.${catchUpLevel}` : '指定上限'}还差 ${fmt(gap)} 点${unavailable ? ' · 当前编成无法上阵' : ''}`, 'filter-row note')));
  $('proof').textContent = custom?'自定义队伍按指定区间执行。继续旧任务请用「上次周回」。':notes.join(' ');
  $('shortfall-section').hidden = result.shortfalls.length === 0;
  $('shortfall-section').open = false;
  $('shortfall-title').textContent = `${result.shortfalls.length} 位距设定等级尚有缺口`;
  $('shortfalls').replaceChildren(...[...result.shortfalls].sort((a, b) => b.gap - a.gap).map((p) =>
    element('p', `${personName(p.id)} · ${fmt(p.gap)} 点${p.lockedCap ? ' · 需解锁羁绊上限' : ''}`, 'filter-row note')));
  let runs = 0;
  const feedNotes = new Map();
  const feedTimes = new Map();
  for (const feed of feeds) {
    if (!feedNotes.has(feed.afterRun)) feedNotes.set(feed.afterRun, []);
    const when = feed.afterRun === 0 ? '开打前' : `第 ${fmt(feed.afterRun)} 局后`;
    feedNotes.get(feed.afterRun).push(element('p', `${when}，给${personName(feed.id)}喂 1 个梦火（解锁 Lv.${feed.level}）`, 'note stage-note lantern-feed'));
    if (!feedTimes.has(feed.id)) feedTimes.set(feed.id, []);
    feedTimes.get(feed.id).push(when);
  }
  $('result-lantern-total').textContent = `${fmt(feeds.length)}（${fmt(lantern?.filled ?? 0)}）`;
  $('result-quartz-total').textContent = fmt(result.quartz);
  $('result-lantern-servants').textContent = [...feedTimes].map(([id, times]) => `${personName(id)}（${times.join('、')}）`).join('\n') || '无';
  if (lanternMode) for (const feed of feeds) {
    if (feed.filledAfter == null) continue;
    if (!feedNotes.has(feed.filledAfter)) feedNotes.set(feed.filledAfter, []);
    feedNotes.get(feed.filledAfter).unshift(element('p', `${personName(feed.id)}刷满 Lv.${feed.level}，完成 1 个梦火`, 'note stage-note lantern-fill'));
  }
  const stages = result.steps.map((step, i) => {
    const start = runs + 1;
    runs += step.runs;
    const previous = result.steps[i - 1];
    const detail = element('details', '', 'stage');
    detail.open = i < 3;
    const range = !step.runs ? '参考编成' : start === runs ? `第 ${fmt(start)} 局` : `第 ${fmt(start)}–${fmt(runs)} 局`;
    const label = element('summary', step.runs ? `${range}（共 ${fmt(step.runs)} 局）` : range);
    if ((resultConfig.formationCount ?? resultConfig.formations?.length ?? 1) > 1) label.append(stageValue(element('span', `编队 ${step.formationIndex + 1}`),
      previous && previous.formationIndex !== step.formationIndex));
    const credited = step.gains.reduce((n, [, gain]) => n + gain, 0);
    if (!result.customTeams) label.append(element('span', step.fillOnly ? `COST ${step.cost} · 每局理论羁绊 ${fmt(step.rawBond)} 点`
      : `COST ${step.cost} · ${fmt(credited)} 点`));
    if (step.tea || previous?.tea) label.append(stageValue(element('span', step.tea ? '茶壶' : '不使用茶壶'),
      previous && previous.tea !== step.tea));
    const currentLabel = element('span', '当前进度', 'stage-current-label');
    currentLabel.hidden = true;
    label.append(currentLabel);
    const table = element('table');
    const head = element('thead');
    const header = element('tr');
    for (const name of ['位置', '从者', '礼装', '计入羁绊']) header.append(element('th', name));
    head.append(header);
    const body = element('tbody');
    const gains = new Map(step.gains);
    const slotCount = Math.max(step.members.length, previous?.members.length ?? 0);
    for (let pos = 0; pos < slotCount; pos++) {
      const id = step.members[pos] ?? null;
      const isSupport = step.supportIndex === pos;
      const wasSupport = previous?.supportIndex === pos;
      const priorId = previous?.members[pos] ?? null;
      if (id == null && !isSupport && priorId == null && !wasSupport) continue;
      const grand = step.grand.includes(pos);
      const row = element('tr');
      const cardCell = element('td');
      for (let index = 0; index < 2; index++) {
        if (index === 1 && !grand) continue;
        const ce = step.cards[pos]?.[index];
        const prior = previous?.cards[pos]?.[index];
        if (!ce && !prior) continue;
        const changed = previous && (ce?.id !== prior?.id || ce?.level !== prior?.level);
        const effects = ce ? ceInfo.get(ce.id)?.variants[ce.level].support ?? [] : [];
        const rate = isSupport && effects.length && effects.every((e) => e.team && !e.event && !e.field?.length && !e.target?.length && !e.groups?.length && !e.wearer?.length && !e.wearerTrait)
          ? effects.reduce((total, effect) => total + effect.rate, 0) : 0;
        const card = ce ? `${ce.name}${variantText(ce.level)}${rate ? ` · 助战 +${rate / 10}%` : ''}` : '—';
        const cardRow = element('div', '', 'stage-card-row');
        cardRow.append(stageValue(element('span', `${index ? '报酬提升 · 0 COST · ' : ''}${card}`, 'stage-card'), changed));
        if (ce && ce.id > 0 && !ce.other && ceInfo.has(ce.id)) cardRow.append(stagePortrait(`ce-${ce.id}`));
        cardCell.append(cardRow);
      }
      if (!cardCell.childNodes.length) cardCell.textContent = '—';
      const wearer = `${isSupport ? '助战' : id == null ? '空位' : personName(id)}${grand ? '〔冠位〕' : ''}`;
      const nameCell = element('td');
      const entry = element('div', '', 'stage-entry');
      const entryText = element('div', '', 'stage-entry-text');
      const name = stageValue(element('span'), previous && (id !== priorId || isSupport !== wasSupport || grand !== previous.grand.includes(pos)));
      const icon = !isSupport && classImage(personInfo.get(id)?.classId, 'servant-class-icon');
      if (icon) name.append(icon);
      name.append(document.createTextNode(wearer));
      entryText.append(name);
      if (step.formLabels[pos]) {
        entryText.append(stageValue(element('span', `${step.formLabels[pos]} · COST ${step.servantCosts[pos]}`, 'stage-form'),
          previous && step.forms[pos] !== previous.forms[pos]));
      }
      for (const {card, level, role, forms} of step.formCoverage[pos] ?? []) {
        const line = element('span', '', 'stage-coverage');
        line.append(element('span', `${card}${variantText(level)} · ${role === 'wearer' ? '佩戴条件' : '受益形象'}`, 'stage-coverage-source'));
        for (const {name, unlocked} of forms) {
          const item = element('span', unlocked ? name : `${name}（未解锁）`, 'stage-coverage-form');
          if (!unlocked) item.classList.add('stage-form-locked');
          line.append(item);
        }
        entryText.append(line);
      }
      entry.append(entryText);
      if (!isSupport && id != null) entry.append(stagePortrait(`svt-${id}`));
      nameCell.append(entry);
      row.append(element('td', String(pos + 1)), nameCell, cardCell,
        element('td', gains.has(id) ? `+${fmt(gains.get(id))}` : '—'));
      body.append(row);
    }
    table.append(head, body);
    detail.append(label, table);
    if (step.mashStargazing) detail.append(element('p', '玛修「占星的旅途」 · 全队羁绊 +20%（含后排）', 'note stage-note'));
    if (step.bond15.length) {
      detail.append(element('p', `本段梦火的指引 +${step.bond15.length * 25}% · ${step.bond15.map(personName).join('、')}`, 'note stage-note'));
    }
    detail.append(...stageMilestones(step, lanternMode));
    if (step.runs && feedNotes.has(runs)) detail.append(...feedNotes.get(runs));
    return {detail, currentLabel};
  });
  // 当前段由当前方案的结算存档驱动，展开、收起和浏览卡片均不写进度。
  function setCurrentStage(index) {
    stages.forEach(({detail, currentLabel}, i) => {
      detail.classList.toggle('stage-current', i === index);
      currentLabel.hidden = i !== index;
    });
  }
  $('stages').replaceChildren(...(feedNotes.get(0) ?? []), ...stages.map(({detail}) => detail));
  $('results-tab').disabled = false;
  if (switchTab) showPlannerTab(true, scroll, true);
  else syncBackToTop();
  globalThis.rotationUI?.render(result, setCurrentStage, stages, activeStageSlot());
}

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = element('a');
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function saveCsv() {
  const result = visiblePlan();
  if (!result) return;
  const csvCell = (value) => {
    const cell = String(value);
    const safe = /^[=+\-@\t\r]/.test(cell) ? `'${cell}` : cell;
    return `"${safe.replaceAll('"', '""')}"`;
  };
  const rows = [['起始局', '结束局', '位置', '从者', '普通礼装', '冠位礼装', '有效羁绊', '茶壶', '本段达标', '本段升至 Lv.15', '编队', '本段到达等级', '战斗形象', '礼装形象条件', '从者ID', '职阶']];
  let end = 0;
  for (const step of result.steps) {
    const start = end + 1;
    end += step.runs;
    const gains = new Map(step.gains);
    const milestones = new Map(step.milestones.map(({id, levels}) => [id, levels]));
    step.members.forEach((id, i) => {
      const isSupport = step.supportIndex === i;
      if (id == null && !isSupport) return;
      const classId = !isSupport ? personInfo.get(id)?.classId : null;
      const classLabel = classId != null ? (globalThis.BOND_QUEST_CLASSES?.icons?.[classId]?.label ?? '') : '';
      rows.push([step.runs ? start : '', step.runs ? end : '', i + 1, isSupport ? '助战' : personName(id), ...step.cards[i].map((ce) =>
        ce ? `${ce.name}${variantText(ce.level)}` : ''), gains.get(id) ?? 0, step.tea ? '使用' : '',
        step.reached.includes(id) ? `Lv.${resultConfig.level}` : '', step.reached15.includes(id) ? 'Lv.15' : '', `编队 ${step.formationIndex + 1}`,
        (milestones.get(id) ?? []).map((level) => `Lv.${level}`).join(' / '), step.formLabels[i],
        step.formCoverage[i].map(({card, level, role, forms}) => `${card}${variantText(level)} · ${role === 'wearer' ? '佩戴条件' : '受益形象'} · ${forms
          .map(({name, unlocked}) => unlocked ? name : `${name}（未解锁）`).join('、')}`).join(' / '),
        isSupport ? '' : (id ?? ''), classLabel]);
    });
  }
  const csv = '\uFEFF' + rows.map((row) => row.map(csvCell).join(',')).join('\r\n');
  if (globalThis.AndroidPlanner?.saveCsv) {
    globalThis.AndroidPlanner.saveCsv(csv);
    return;
  }
  downloadBlob(new Blob([csv], {type: 'text/csv;charset=utf-8'}), '羁绊轮换.csv');
}

const portraitDataCache = new Map();
let portraitCanvasTainted = false;
let portraitBundlePromise = null;

function loadPortraitBundle() {
  if (globalThis.BOND_PORTRAIT_DATA) return Promise.resolve(globalThis.BOND_PORTRAIT_DATA);
  if (!portraitBundlePromise) {
    portraitBundlePromise = new Promise((resolve) => {
      const script = element('script');
      script.src = 'portrait-data.js';
      script.onload = () => resolve(globalThis.BOND_PORTRAIT_DATA ?? null);
      script.onerror = () => resolve(null);
      document.head.append(script);
    });
  }
  return portraitBundlePromise;
}

async function encodePortraitFromFile(key) {
  const image = new Image();
  image.src = `portraits/${key}.png`;
  await image.decode();
  const size = 64;
  const canvas = element('canvas');
  canvas.width = size;
  canvas.height = size;
  canvas.getContext('2d').drawImage(image, 0, 0, size, size);
  return canvas.toDataURL('image/jpeg', 0.88);
}

async function resolvePortraitData(keys) {
  const resolved = new Map();
  const pending = [];
  for (const key of keys) {
    if (portraitDataCache.has(key)) {
      const cached = portraitDataCache.get(key);
      if (cached) resolved.set(key, cached);
    } else {
      pending.push(key);
    }
  }
  if (!pending.length) return resolved;

  const remaining = [];
  if (!portraitCanvasTainted) {
    await Promise.all(pending.map(async (key) => {
      if (portraitCanvasTainted) { remaining.push(key); return; }
      try {
        const dataUrl = await encodePortraitFromFile(key);
        portraitDataCache.set(key, dataUrl);
        resolved.set(key, dataUrl);
      } catch (error) {
        if (error?.name === 'SecurityError') {
          portraitCanvasTainted = true;
          remaining.push(key);
        } else {
          portraitDataCache.set(key, null);
        }
      }
    }));
  } else {
    remaining.push(...pending);
  }

  if (remaining.length) {
    const bundle = await loadPortraitBundle();
    for (const key of remaining) {
      const b64 = bundle?.[key];
      const dataUrl = b64 ? `data:image/jpeg;base64,${b64}` : null;
      portraitDataCache.set(key, dataUrl);
      if (dataUrl) resolved.set(key, dataUrl);
    }
  }
  return resolved;
}

for (const id of ['about-open', 'desk-author']) {
  $(id).addEventListener('click', () => $('desk-about').showModal());
}
$('about-close').addEventListener('click', () => $('desk-about').close());

async function captureResult() {
  const snapshot = $('result').cloneNode(true);
  snapshot.classList.add('results-snapshot');
  snapshot.append(element('p', '羁绊手帐 · 桌面版开发与维护 ' + $('author-name').textContent +
    '　｜　B 站 ' + $('author-video').pathname.split('/')[2], 'snapshot-credit'));
  snapshot.querySelector('#rot-box')?.remove();
  snapshot.querySelectorAll('[hidden], .result-export-actions, #export-status, #result-stale, .stage-mark').forEach((node) => node.remove());
  snapshot.querySelectorAll('details').forEach((node) => { node.open = true; });
  const portraitUrls = new Map();
  if ($('show-result-avatars').checked) {
    const portraitNodes = [...snapshot.querySelectorAll('.stage-portrait[data-portrait-key]')];
    const resolved = await resolvePortraitData(new Set(portraitNodes.map((node) => node.dataset.portraitKey)));
    for (const node of portraitNodes) {
      const dataUrl = resolved.get(node.dataset.portraitKey);
      if (dataUrl) {
        node.replaceChildren();
        portraitUrls.set(node, dataUrl);
      } else {
        node.remove();
      }
    }
  } else {
    snapshot.querySelectorAll('.stage-portrait').forEach((node) => node.remove());
  }
  // SVG images cannot load external assets; replace remaining class icons with text labels.
  snapshot.querySelectorAll('img').forEach((image) => image.replaceWith(element('span', image.alt, 'snapshot-class')));

  const staging = element('div');
  staging.setAttribute('aria-hidden', 'true');
  staging.inert = true;
  staging.style.position = 'fixed';
  staging.style.left = '-10000px';
  staging.append(snapshot);
  document.body.append(staging);
  try {
    const {width, height} = snapshot.getBoundingClientRect();
    const copy = snapshot.cloneNode(true);
    const originalElements = [snapshot, ...snapshot.querySelectorAll('*')];
    const copiedElements = [copy, ...copy.querySelectorAll('*')];
    const rules = new Map();
    const portraitRules = new Map();
    const properties = ['display', 'box-sizing', 'width', 'min-width', 'max-width', 'min-height', 'margin', 'padding',
      'background-color', 'border-top', 'border-right', 'border-bottom', 'border-left', 'border-radius', 'box-shadow',
      'color', 'font-family', 'font-size', 'font-weight', 'font-variant-numeric', 'line-height',
      'text-align', 'white-space', 'vertical-align', 'overflow-wrap', 'border-collapse', 'table-layout', 'list-style-type',
      'grid-template-columns', 'flex-wrap', 'flex-grow', 'flex-shrink', 'flex-basis', 'gap', 'align-items', 'justify-content', 'justify-items'];
    originalElements.forEach((node, i) => {
      const computed = getComputedStyle(node);
      const parts = properties.flatMap((property) => {
        const value = computed.getPropertyValue(property);
        return value ? [`${property}:${value}`] : [];
      });
      const dataUrl = portraitUrls.get(node);
      if (dataUrl) {
        const computedHeight = computed.getPropertyValue('height');
        if (computedHeight) parts.push(`height:${computedHeight}`);
        parts.push('overflow:hidden');
      }
      const rule = parts.join(';');
      if (!rules.has(rule)) rules.set(rule, `s${rules.size}`);
      let className = rules.get(rule);
      if (dataUrl) {
        if (!portraitRules.has(dataUrl)) portraitRules.set(dataUrl, `p${portraitRules.size}`);
        className += ` ${portraitRules.get(dataUrl)}`;
      }
      copiedElements[i].className = className;
      copiedElements[i].removeAttribute('id');
      copiedElements[i].removeAttribute('data-portrait-key');
    });
    const style = [...rules].map(([rule, name]) => `.${name}{${rule}}`).join('') +
      [...portraitRules].map(([dataUrl, name]) => `.${name}{background-image:url("${dataUrl}");background-size:contain;background-position:center;background-repeat:no-repeat}`).join('');
    const markup = new XMLSerializer().serializeToString(copy);
    const content = `<foreignObject width="${width}" height="${height}">
      <div xmlns="http://www.w3.org/1999/xhtml"><style>${style}</style>${markup}</div></foreignObject>`;
    return {content, width, height};
  } finally {
    staging.remove();
  }
}

async function saveScreenshot() {
  if (!visiblePlan()) return;
  const button = $('export-screenshot');
  const status = $('export-status');
  button.disabled = true;
  status.hidden = false;
  status.textContent = '正在生成截图…';
  try {
    const {content, width, height} = await captureResult();
    // Keep long plans within typical WebView canvas dimension and memory limits.
    const scale = Math.min(1.5, 16384 / height, Math.sqrt(16000000 / (width * height)));
    const canvas = element('canvas');
    canvas.width = Math.ceil(width * scale);
    canvas.height = Math.ceil(height * scale);
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${canvas.width}" height="${canvas.height}" viewBox="0 0 ${width} ${height}">${content}</svg>`;
    const image = new Image();
    image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
    await image.decode();
    canvas.getContext('2d').drawImage(image, 0, 0);
    if (globalThis.AndroidPlanner?.saveScreenshot) {
      const png = canvas.toDataURL('image/png');
      if (png === 'data:,') throw new Error('Empty result image');
      globalThis.AndroidPlanner.saveScreenshot(png.slice('data:image/png;base64,'.length));
    } else {
      const png = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
      if (!png) throw new Error('Empty result image');
      downloadBlob(png, '羁绊轮换.png');
    }
    status.hidden = true;
  } catch {
    status.hidden = false;
    status.textContent = '无法生成截图，请重试。';
  } finally {
    button.disabled = false;
  }
}

$('version').textContent = '正在加载资料…';
$('cost').value = catalog.maxCost;
fillChoices($('size'), Array.from({length: 6}, (_, i) => option(i + 1, `${i + 1} 位`)), 6);
fillChoices($('level'), Array.from({length: 16}, (_, i) => option(i + 1, `Lv.${i + 1}`)), 10);
syncSwitchSettings();
syncResultAvatars();
updateQuest();
const initialQuestFields = readFields(questFields);
buildExclusionFilters();
updateExclusionCount();
renderExclusions();
renderCEPool();
renderLanternSettings();
$('file').addEventListener('change', (event) => { importFile(event.target.files[0]); event.target.value = ''; });
$('sample').addEventListener('click', () => acceptAccount(demoAccount(), true));
for (const name of ['dragover', 'dragleave', 'drop']) $('drop').addEventListener(name, (event) => {
  event.preventDefault();
  $('drop').classList.toggle('drag', name === 'dragover');
  if (name === 'drop') importFile(event.dataTransfer.files[0]);
});
$('team-tab').addEventListener('click', () => showPlannerTab(false, true));
$('results-tab').addEventListener('click', () => showPlannerTab(true, true));
window.addEventListener('scroll', syncBackToTop, {passive: true});
$('back-to-top').addEventListener('click', () => {
  $('results-tab').focus({preventScroll: true});
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  window.scrollTo({top: 0, behavior: reduceMotion ? 'auto' : 'smooth'});
});
$('mode').addEventListener('change', syncMode);
$('fewer-switches').addEventListener('change', syncSwitchSettings);
$('formation-select').addEventListener('change', () => {
  formations = formationDrafts();
  showFormation(Number($('formation-select').value));
  savePlannerCache();
});
$('formation-copy').addEventListener('click', () => editFormation('copy'));
$('formation-remove').addEventListener('click', () => editFormation('remove'));
$('size').addEventListener('change', () => { refreshSupport(availableSupport(presets.get($('quest').value))); updateRunButton(); syncResultStaleState(); savePlannerCache(); });
$('support').addEventListener('change', updateSlot);
$('region').addEventListener('change', updateSlot);
$('grand-mode').addEventListener('change', () => {
  $('grand-max').disabled = !$('grand-mode').checked;
  if ($('grand-mode').checked && !Number($('grand-max').value)) $('grand-max').value = presets.get($('quest').value)?.grandMax || 1;
  updateSlot();
});
$('picker-close').addEventListener('click', () => $('card-picker').close());
$('add-ce').addEventListener('click', addCE);
$('ce-ex-query').addEventListener('input', renderCEExclusions);
$('ce-ex-query').addEventListener('keydown', e => { if (e.key === 'Enter') e.preventDefault(); });
$('ce-ex-scope').addEventListener('change', renderCEExclusions);
$('ce-ex-clear').addEventListener('click', () => {
  excludedCEIds.clear();
  renderCEExclusions();
  renderCEPriority();
  updateSlot();
});
$('add-lantern-servant').addEventListener('click', pickLanternServant);
$('lantern-catch-up-select-all').addEventListener('click', selectAllLanternCatchUp);
$('filter-query').addEventListener('input', () => { renderExclusions(); savePlannerCache(); });
$('exclude-visible').addEventListener('click', () => setExclusions(visibleExclusions().map(({id}) => id), true));
$('include-visible').addEventListener('click', () => setExclusions(visibleExclusions().map(({id}) => id), false));
$('run-auto').addEventListener('click', () => {
  if (globalThis.rotationUI?.busy()) return;
  $('ordered-runs').value = '';
  $('ordered-runs').dispatchEvent(new Event('input', {bubbles: true}));
  ($('mode').value === 'runs' ? $('runs') : $('mode')).focus({preventScroll: true});
});
$('run-edit').addEventListener('click', () => {
  $('ordered-runs').scrollIntoView({block: 'center'});
  $('ordered-runs').focus({preventScroll: true});
});
$('planner').addEventListener('submit', calculate);
$('planner').addEventListener('input', (event) => {
  if (event.target.id === 'filter-query' || event.target.id === 'formation-select' || $('exclusions').contains(event.target)) return;
  if (worker) { cancelWork(); $('working').textContent = '设置已变更，请重新计算。'; }
  syncResultStaleState();
  savePlannerCache();
});
$('cancel').addEventListener('click', () => { cancelWork(); $('working').textContent = '已停止计算。'; });
$('show-result-avatars').addEventListener('change', () => { syncResultAvatars(); savePlannerCache(false); });
$('export').addEventListener('click', saveCsv);
$('export-screenshot').addEventListener('click', saveScreenshot);
$('clear-result').addEventListener('click', () => clearResult(true));
