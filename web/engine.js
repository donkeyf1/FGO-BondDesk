/* BondDesk, Windows 桌面版。新增本机同步和周回联动。基于 fgo-bond-planner 1.14.9，AGPL-3.0。 */
/* bond-rotation-link v1 */
/* SPDX-License-Identifier: AGPL-3.0-or-later */
'use strict';

function createBondEngine() {
  const integer = (value) => value === '' || value == null ? NaN : Number(value);
  const valid = (value) => Number.isSafeInteger(value) && value >= 0;
  const sum = (values) => values.reduce((a, b) => a + b, 0);
  const threshold = (person, level) => level === 0 ? 0 : person.growth[level - 1];
  const isSelectableCE = ({id}) => id !== 9408810; // 越过大洪水
  const mashId = 800100;
  const angraId = 1100100;
  const servantFamilies = [[2300700, 2300800]]; // 岸波白野（男/女）不能同队编成
  const servantIdentityById = new Map(servantFamilies.flatMap((group) => group.map((id) => [id, group[0]])));
  const servantIdentity = (personOrId) => {
    if (personOrId && typeof personOrId === 'object') {
      return personOrId.identity ?? servantIdentityById.get(personOrId.id) ?? personOrId.id;
    }
    return servantIdentityById.get(personOrId) ?? personOrId;
  };
  const rarityByCost = {3: 1, 4: 2, 7: 3, 12: 4, 16: 5};
  const quartzByRarity = [[2, 2, 2, 2], [0, 0, 0, 1], [0, 0, 1, 1],
    [1, 1, 1, 1], [2, 2, 2, 2], [3, 3, 3, 3]];
  const paladinForm = 800190;
  const stargazingField = 94000081;
  const stargazingRate = 200;

  function servantRarity(person) {
    if (person.id === angraId) return 0;
    // Older bundled catalogs only store the base form's COST.
    return person.rarity ?? (person.id === mashId ? 4 : rarityByCost[person.variants?.[0]?.cost]);
  }

  function quartzRewards(person, rank, points) {
    const early = quartzByRarity[servantRarity(person)] ?? [];
    const rewards = [];
    let previous = points;
    for (let level = Math.max(6, rank + 1); level <= 15; level++) {
      const payout = level >= 11 ? 30 : early[level - 6];
      const mark = threshold(person, level);
      if (!payout || !valid(mark) || mark <= previous) continue;
      rewards.push({mark, payout, rate: payout / (mark - previous)});
      previous = mark;
    }
    return rewards;
  }

  function quartzEarned(person, start, end) {
    let total = 0;
    for (const {mark, payout} of person.quartzRewards) {
      if (mark > end) break;
      if (mark > start) total += payout;
    }
    return total;
  }

  // Use the exact same reward thresholds in the live panel and the planner.
  function bondQuartz(person, before, end) {
    if (!person?.growth || !valid(before?.points) || !valid(end) || end <= before.points) return 0;
    return quartzEarned({quartzRewards: quartzRewards(person, before.rank, before.points)}, before.points, end);
  }

  function planQuartz(ctx, remaining) {
    return ctx.people.reduce((total, person, i) => total +
      quartzEarned(person, person.points, person.points + gained(ctx, remaining, i)), 0);
  }

  const memoryLimits = {
    normal: {beam: 24, teams: 12000, memoCells: 1800000, rotationTeams: 1200, rotationRows: 1500, rows: 6000},
    balanced: {beam: 20, teams: 6000, memoCells: 640000, rotationTeams: 400, rotationRows: 600, rows: 3000},
    low: {beam: 12, teams: 1800, memoCells: 160000, rotationTeams: 120, rotationRows: 200, rows: 1500},
  };
  const ascensionForms = [[0, 0], [2, 1], [4, 3]];
  const formName = (person, form) => person.variants[form]?.name ?? ({0: '第 1 形象', 2: '第 2 形象', 4: '第 3 形象'}[form] ?? `灵衣 ${form}`);
  const costumeReleasedInCn = (variant, now = Date.now()) =>
    Number.isSafeInteger(variant.cnOpensAt) && variant.cnOpensAt * 1000 <= now;

  function unlockedForms(person, maxLimit, costumeIds = []) {
    const unlocked = new Set(costumeIds.map(integer));
    return [...ascensionForms.filter(([, min]) => maxLimit >= min).map(([form]) => form),
      ...Object.entries(person.variants).filter(([, variant]) => unlocked.has(variant.costumeId)).map(([form]) => Number(form))]
      .filter((form) => person.variants[form]);
  }

  function captureCostumeIds(value) {
    try {
      if (typeof value === 'string') value = JSON.parse(value);
      return Array.isArray(value) ? value : [];
    } catch {
      return [];
    }
  }

  function readResources(body) {
    const asCount = v => (typeof v==='number'||typeof v==='string'&&/^\d{1,9}$/.test(v)) &&
      valid(Number(v)) && Number(v)<=999999999 ? Number(v) : null;
    const games=body?.userGame;
    if(!Array.isArray(games)||games.length!==1||!games[0])return null;
    const g=games[0], owner=g.userId??body?.userSvtCollection?.[0]?.userId;
    const items=new Map();
    // 103 是树苗。前端显示顺序与道具编号顺序不同。
    const ids=[100,101,104,102];
    for(const r of Array.isArray(body.userItem)?body.userItem:[]){
      if(r?.userId!=null&&String(r.userId)!==String(owner))continue;
      const id=asCount(r?.itemId);
      if(ids.includes(id)||id===1000)items.set(id,items.has(id)?null:asCount(r.num));
    }
    const apples=ids.map(id=>items.get(id)??null);
    const level=asCount(g.lv)||null, max=asCount(g.actMax)||null;
    const free=asCount(g.freeStone), paid=asCount(g.chargeStone);
    const sum=free!=null&&paid!=null?free+paid:null;
    const quartz=asCount(g.stone)??sum;
    const lanterns=items.get(1000)??null;
    if(!level&&!max&&quartz==null&&lanterns==null&&apples.every(n=>n==null))return null;
    const state={level,max,quartz,free:sum===quartz?free:null,paid:sum===quartz?paid:null,apples,lanterns};
    const at=g.actRecoverAt;
    if((typeof at==='string'&&/^\d{10}$/.test(at)||Number.isSafeInteger(at))&&+at>1400000000&&+at<4102444800)
      state.actRecoverAt=+at;
    return state;
  }

  function readCaptureText(text, catalog, metadata) {
    let raw;
    try {
      const content = text.trim();
      if (content.startsWith('{') || content.startsWith('[')) {
        raw = JSON.parse(content);
      } else {
        const decoded = content.includes('%') ? decodeURIComponent(content) : content;
        const base64 = decoded.replace(/\s/g, '').replace(/-/g, '+').replace(/_/g, '/');
        const binary = atob(base64);
        const bytes = new Uint8Array(binary.length);
        for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
        raw = JSON.parse(new TextDecoder('utf-8', {fatal: true}).decode(bytes));
      }
    } catch {
      throw new SyntaxError('无法解析此文件。请选择明文或 Base64 编码的完整 toplogin JSON。');
    }
    if(metadata){
      const record=Array.isArray(raw)?raw[0]:raw;
      const body=record?.cache?.replaced??record?.mstData??record;
      const game=body?.userGame?.[0]??{};
      metadata.resources=readResources(body);
      metadata.stamp=Number(game.lasttime);
      metadata.owner=String(game.userId||body?.userSvtCollection?.[0]?.userId||'');
      const rows=body?.userSvtCollection;
      if(Array.isArray(rows)&&rows.some(row=>row?.userId!=null&&String(row.userId)!==metadata.owner)){
        throw new Error('文件含有多个账号的数据，已保留当前进度。');
      }
    }
    return readCapture(raw, catalog);
  }

  function readCapture(raw, catalog) {
    if (Array.isArray(raw) && raw.length === 1) raw = raw[0];
    const body = raw?.cache?.replaced ?? raw?.mstData ?? raw;
    const collection = body?.userSvtCollection;
    if (!Array.isArray(collection)) throw new Error('没有找到 userSvtCollection，请选择完整、已解密的 toplogin JSON。');
    const active = Array.isArray(body.userSvt) ? body.userSvt : [];
    const activeById = new Map();
    for (const card of active) {
      const id = integer(card.svtId);
      if (!valid(id) || (integer(card.status) & 4) !== 0) continue;
      const previous = activeById.get(id);
      if (!previous || integer(card.lv) > integer(previous.lv)) activeById.set(id, card);
    }
    const grand = new Set((Array.isArray(body.userSvtGrand) ? body.userSvtGrand : []).map((card) => integer(card.svtId)));
    const knownServants = new Map(catalog.servants.map((person) => [person.id, person]));
    const knownCEs = new Map(catalog.ces.filter(isSelectableCE).map((ce) => [ce.id, ce]));
    const servants = new Map();
    const ignored = {storage: 0, missing: 0, unknown: 0};
    for (const row of collection) {
      const id = integer(row.svtId);
      if (integer(row.status) !== 2 || !valid(id)) continue;
      const person = knownServants.get(id);
      if (!person) {
        if (id < 9000000 && activeById.has(id)) ignored.unknown++;
        continue;
      }
      if (active.length && !activeById.has(id) && id !== 800100) {
        ignored.storage++;
        continue;
      }
      const points = integer(row.friendship);
      const rank = integer(row.friendshipRank);
      const exceed = integer(row.friendshipExceedCount);
      if (![points, rank, exceed].every(valid)) {
        ignored.missing++;
        continue;
      }
      const maxRank = Math.max(rank, (id === 800100 ? 5 : 10) + exceed);
      const card = activeById.get(id);
      const limit = integer(integer(card?.transformVal) === 1 ? card.dispLimitCount2 ?? card.dispLimitCount : card?.dispLimitCount);
      const maxLimit = integer(card?.limitCount ?? row.maxLimitCount);
      const costumeForm = Object.keys(person.variants).find((form) => person.variants[form].costumeId === limit);
      const selected = valid(limit) ? ([0, 0, 2, 4, 4][limit] ?? Number(costumeForm ?? limit))
        : maxLimit >= 3 ? 4 : maxLimit >= 1 ? 2 : 0;
      const ascension = person.variants[selected] ? selected : (person.variants[4] ? 4 : 0);
      const availableForms = unlockedForms(person, valid(maxLimit) ? maxLimit : 0, captureCostumeIds(row.costumeIds));
      if (!availableForms.includes(ascension)) availableForms.push(ascension);
      const trainingCard=card&&valid(integer(card.lv))&&valid(integer(card.limitCount)) ? {level:integer(card.lv),limit:integer(card.limitCount),grails:integer(card.exceedCount)||0} : null;
      servants.set(id, {id, points, rank, maxRank, ...(trainingCard?{trainingCard}:{}), grand: grand.has(id), ascension,
        ...(availableForms.length > 1 ? {availableForms} : {})});
    }
    if (!servants.size) throw new Error('没有找到可用从者的精确羁绊点数。需要包含 friendship 的完整登录抓包。');
    const inventory = new Map();
    const ownedCEIds = new Set();
    for (const card of active) {
      const id = integer(card.svtId);
      if (!knownCEs.has(id) || (integer(card.status) & 4) !== 0) continue;
      ownedCEIds.add(id);
      const level = integer(card.limitCount);
      if (!valid(level)) continue;
      if (!inventory.has(id)) inventory.set(id, [0, 0]);
      inventory.get(id)[level >= 4 ? 1 : 0]++;
    }
    for (const card of Array.isArray(body.userSvtStorage) ? body.userSvtStorage : []) {
      const id = integer(card.svtId);
      if (knownCEs.has(id) && (integer(card.status) & 4) === 0) ownedCEIds.add(id);
    }
    const rows = [...inventory].map(([id, counts]) => ({id, counts, levels: [0, 1].filter(level => counts[level] > 0)}));
    return {servants: [...servants.values()], inventory: normalizeCEInventory(catalog.ces, rows),
      ownedCEIds: [...ownedCEIds], ignored};
  }

  const signed = (traits, value) => value < 0 ? !traits.has(-value) : traits.has(value);
  const partial = (traits, values) => !values?.length || values.some((value) => signed(traits, value));
  const fieldMatches = (effect, quest) => (!effect.event || effect.event === quest.event) &&
    (!effect.field?.length || (!quest.summaryOnly || Array.isArray(quest.field)) && partial(quest.fieldSet, effect.field));
  const wearerMatches = (effect, person) => partial(person, effect.wearer) && (!effect.wearerTrait || signed(person, effect.wearerTrait));
  const targetMatches = (effect, person) => effect.groups?.length
    ? effect.groups.some((group) => group.every((value) => signed(person, value))) : partial(person, effect.target);
  const ceKey = (item) => `${item.id}:${item.level}`;
  const fiveStarCE = ce => ce.rarity != null ? ce.rarity === 5 : ce.cost === 12;

  // 五星羁绊礼装的两种突破档位互斥。保留旧缓存缺少张数的状态，以便从原登录文件补齐。
  function normalizeCEInventory(ces, inventory = []) {
    const five = new Set(ces.filter(fiveStarCE).map(ce => ce.id));
    const rows = new Map();
    for (const item of inventory) {
      if (!five.has(item.id)) {
        rows.set(item.id, item);
        continue;
      }
      const known = [0, 1].every(i => Number.isSafeInteger(item.counts?.[i]) && item.counts[i] >= 0);
      const full = known ? item.counts[1] > 0 : item.levels?.includes(1);
      const loose = known ? Math.min(5, item.counts[0]) : Number(item.levels?.includes(0));
      const levels = full ? [1] : loose ? [0] : [];
      const previous = rows.get(item.id);
      if (previous?.levels.includes(1) && !full) continue;
      const row = {...item, levels};
      if (known) row.counts = full ? [0, 1] : [loose, 0];
      else delete row.counts;
      rows.set(item.id, row);
    }
    return [...rows.values()];
  }

  // 完整登录数据未列出的五星是 0 张。没有导入账号时仍允许图鉴手动编成。
  // 显式附加的卡由 ceStock 处理，缺卡占位只用于检查，不写回账号。
  function availableCEInventory(ces, account, supplementedCEs = []) {
    const inventory = account?.inventory ?? [];
    if (!Array.isArray(account?.ownedCEIds)) return inventory;
    const seen = new Set(inventory.map(row => row.id));
    const extras = new Set(supplementedCEs);
    const missing = ces.filter(ce => fiveStarCE(ce) && !seen.has(ce.id) && !extras.has(`${ce.id}:1`));
    return inventory.concat(missing.map(ce => ({id: ce.id, levels: [], counts: [0, 0]})));
  }

  // 每套编队独立计数。保管室不计入库存，旧缓存只有 levels，不能推断同档只有一张。
  function ceStock(ces, inventory = [], supplementedCEs = []) {
    const restricted = new Set(ces.filter(c => c.identity != null && c.identity !== c.id).map(c => c.identity));
    const captured = new Set(inventory.map(item => item.id));
    const extras = new Set(supplementedCEs);
    const additional = ces.filter(ce => fiveStarCE(ce) && !captured.has(ce.id) && extras.has(`${ce.id}:1`))
      .map(ce => ({id: ce.id, levels: [1]}));
    const normalized = normalizeCEInventory(ces, [...inventory, ...additional]);
    const byId = new Map(normalized.map(item => [item.id, item]));
    function describe(ce, level, support = false) {
      const family = ce.identity ?? ce.id;
      const shared = restricted.has(family);
      const five = fiveStarCE(ce);
      const identity = shared || support || five ? family : `${family}:${level}`;
      const row = support ? null : byId.get(ce.id);
      const count = five && row && !row.levels.includes(level) ? 0 : row?.counts?.[level];
      const cap = shared || support ? 1 : five ? (level ? 1 : 5) : Infinity;
      const known = Number.isSafeInteger(count) && count >= 0;
      const copies = known ? Math.min(count, cap) : cap;
      return {identity, copies, autoCopies: known ? copies : 1};
    }
    function reservations() {
      const used = new Map();
      // 传入位置时登记已有锁定，省略位置时只查询候选可用性。
      function check(ce, level, support = false, index = null, reward = false) {
        const {identity, copies} = describe(ce, level, support);
        const key = (support ? 's:' : 'o:') + identity;
        const prior = used.get(key) ?? [];
        const position = `第 ${index + 1} 位${reward ? '报酬提升' : '通常'}栏`;
        const mixed = prior.length && prior[0].level !== level;
        if (mixed || prior.length >= copies) {
          const positions = prior.map(p => p.position).join('、');
          const reason = mixed ? `与${positions}冲突，满破和未满破不能同时装备` :
            copies ? `与${positions}重复使用，最多 ${copies} 张` : '当前没有可用库存';
          return {index: prior[0]?.index, message: (index == null ? '' : position) + `「${ce.name}」${reason}`};
        }
        if (index != null) {
          prior.push({index, position, level});
          used.set(key, prior);
        }
        return null;
      }
      return check;
    }
    return {describe, reservations, inventory: normalized};
  }
  const otherCEs = [
    ['五星', 12], ['四星', 9], ['三星', 5], ['二星', 3], ['一星', 1],
  ].map(([rarity, cost], index) => ({id: index - 5, level: 0, name: `其它${rarity}`, cost, effects: [], other: true}));
  const otherCEByKey = new Map(otherCEs.map((card) => [ceKey(card), card]));
  const noTraits = new Set();

  function ceEffectsForQuest(ce, level, quest, support = false) {
    if (quest.noBattle) return [];
    const context = quest.fieldSet ? quest : {...quest, fieldSet: new Set(quest.field ?? [])};
    const effects = ce.variants?.[level]?.[support ? 'support' : 'own'] ?? [];
    return effects.filter((effect) => fieldMatches(effect, context) &&
      (!support || effect.team && wearerMatches(effect, noTraits)));
  }

  function deploymentTraits(person, ascension, quest) {
    const variant = person.variants[ascension] ?? person.variants[4] ?? person.variants[0];
    const traits = new Set(variant.traits);
    for (const entry of person.eventTraits ?? []) {
      if (quest.event === entry.event && (entry.limit === -1 || entry.limit === ascension || entry.limit === variant.costumeId)) {
        for (const trait of entry.traits) traits.add(trait);
      }
    }
    if (person.cnCostumeTrait === false) traits.delete(2780);
    return traits;
  }

  function allowsTraits(quest, person, traits) {
    if (quest.allowedClassIds?.length && !quest.allowedClassIds.includes(person.classId)) return false;
    return (quest.restrictions ?? []).every((r) => {
      if (r.type !== 'individuality' || !r.values?.length || r.values.length === 1 && r.values[0] === 0) return true;
      const has = r.values.some((trait) => traits.has(trait));
      return r.range === 'equal' ? has : r.range === 'notEqual' ? !has : true;
    });
  }

  function battleForms(quest, person, row, now = Date.now()) {
    if (!person) return [];
    const selected = person.variants[row.ascension] ? row.ascension : (person.variants[4] ? 4 : 0);
    const forced = quest.mashPaladin && person.id === mashId;
    const available = new Set([selected, ...(row.availableForms ?? unlockedForms(person, selected <= 4 ? selected : 0))]);
    const forms = forced ? [paladinForm] : [...new Set([...available, ...ascensionForms.map(([form]) => form),
      ...Object.keys(person.variants).map(Number).filter((form) => form > 4 && !person.variants[form].storyOnly)])];
    return forms.filter((form) => {
      const variant = person.variants[form];
      return variant && (forced || form <= 4 || costumeReleasedInCn(variant, now));
    }).flatMap((form) => {
      const traits = deploymentTraits(person, form, quest);
      return allowsTraits(quest, person, traits)
        ? [{form, name: formName(person, form), traits, cost: person.variants[form].cost, forced, unlocked: forced || available.has(form),
          manual: person.id === mashId && form === paladinForm}] : [];
    });
  }

  const canDeploy = (quest, person, row) => battleForms(quest, person, row).some((form) => form.unlocked);

  function battleProfiles(quest, person, forms, relevantEffects, eventBonus, distinguishCosts = false) {
    const profiles = new Map();
    const eventEffects = eventBonus ? (quest.eventEffects?.[person.id] ?? []).filter((effect) => fieldMatches(effect, quest)) : [];
    const hasStargazing = (e) => e.team && e.rate === stargazingRate && e.field?.includes(stargazingField);
    const coverage = (traits) => relevantEffects.map((e) => `${Number(wearerMatches(e, traits))}${Number(targetMatches(e, traits))}`).join('');
    for (const variant of forms) {
      const effects = eventEffects.filter((effect) => wearerMatches(effect, variant.traits));
      const signature = `${coverage(variant.traits)}|${effectKey(effects)}${distinguishCosts ? `|${variant.cost}` : ''}`;
      const previous = profiles.get(signature);
      if (!previous || variant.cost < previous.cost) profiles.set(signature, {...variant, effects, stargazing: person.id === mashId && effects.some(hasStargazing)});
    }
    return [...profiles.values()];
  }

  function manualFormChoices(quest, person, row, effects) {
    const forms = battleForms(quest, person, row).filter((form) => form.unlocked || form.manual)
      .sort((a, b) => a.cost - b.cost || a.form - b.form);
    if (forms.length < 2) return forms;
    const context = {...quest, fieldSet: new Set(quest.field ?? [])};
    const relevantEffects = effects.concat(Object.values(quest.eventEffects ?? {}).flat()
      .filter((effect) => fieldMatches(effect, context)));
    const different = battleProfiles(context, person, forms, relevantEffects, true, true);
    if (person.id === mashId) return different;
    return different.length > 1 ? forms : [];
  }

  const profilesAt = (slot, person) => slot.formProfile ? [slot.formProfile] : person.profiles;

  function effectKey(effects) {
    return JSON.stringify(effects.map((e) => [e.team, e.rate, e.flat, e.wearerTrait ?? 0,
      e.wearer ?? [], e.target ?? [], e.groups ?? []]).map((v) => JSON.stringify(v)).sort());
  }

  function groupCEs(items, freeCost, priorities = new Map()) {
    const groups = new Map();
    for (const item of items) {
      const key = `${freeCost ? 0 : item.cost}|${effectKey(item.effects)}`;
      if (!groups.has(key)) groups.set(key, {cost: freeCost ? 0 : item.cost, effects: item.effects, items: []});
      groups.get(key).items.push(item);
    }
    const rank = (item) => priorities.get(ceKey(item)) ?? Number.MAX_SAFE_INTEGER;
    for (const group of groups.values()) group.items.sort((a, b) => rank(a) - rank(b) || a.id - b.id || b.level - a.level);
    return [...groups.values()];
  }

  function advancedConfig(catalog, account, config) {
    const input=config.advanced;
    if(!input || input.enabled===false)return {...config,advanced:null};
    const mode=config.mode==='runs';
    const goal=mode?(input.goal??'normal'):'normal';
    const switching=mode?(input.switching??'normal'):'normal';
    const ratio=input.ratio??50, keep=input.keep??100, minEarners=mode?(input.minEarners??0):0;
    if(!['normal','ten','nine','fifteen','quartz','bond'].includes(goal)||
       !['normal','fewer','lazy'].includes(switching)||![30,50,100].includes(ratio)||
       ![75,80,85,90,100].includes(keep)||!valid(minEarners)||minEarners>5){
      throw new Error('进阶规划参数无效，请检查目标、比例和最低有效人数。');
    }
    const policy=new Map(), required=new Map();
    const manual=new Map((config.manualLanterns??[]).map(f=>[f.id,{...f}]));
    const excluded=new Set(config.excludedServants);
    const locked=new Set((config.formations??[config.slots]).flatMap(slots=>
      slots.filter(s=>!s.support&&s.servant).map(s=>s.servant)));
    const notes=[];
    for(const [key,value] of Object.entries(input.policy??{})){
      const id=Number(key), rule=value?.mode??'auto', level=value?.level||15;
      if(!valid(id)||!id||!['auto','prefer','must','never','exclude'].includes(rule)||
         !valid(level)||level<10||level>15)throw new Error('从者进阶规则无效，请重新选择。');
      if(rule==='auto'&&level===15)continue;
      const base=catalog.servants.find(p=>p.id===id), row=account.servants.find(p=>p.id===id);
      const name=base?.name??'从者 '+id;
      if(rule==='exclude'){
        if(locked.has(id))throw new Error(name+' 同时锁定并禁止登场，请先解除站位锁定。');
        excluded.add(id);
      }
      const limit=['never','exclude'].includes(rule)?10:level;
      policy.set(id,{rule,limit});
      const selection=manual.get(id);
      if(selection&&selection.maxLevel>limit){
        if(limit<=10||limit<=(row?.maxRank??10))manual.delete(id);
        else selection.maxLevel=limit;
        notes.push(name+' 的手动梦火已按进阶上限调整');
      }
      if(rule!=='must')continue;
      if(!base||!row||!valid(threshold(base,level)))throw new Error(name+' 缺少账号或羁绊等级数据，无法核实必达目标。');
      if(row.rank>=level||row.points>=threshold(base,level))continue;
      if(excluded.has(id)&&!locked.has(id))throw new Error(name+' 已被排除，无法满足必达目标，请先解除排除。');
      required.set(id,level);
      if(level>row.maxRank){
        if(row.maxRank<10)throw new Error(name+' 尚未开放至 10 绊，不能安排梦火。');
        manual.set(id,{id,maxLevel:level,mustFinish:true});
      }
    }
    return {...config,excludedServants:[...excluded],manualLanterns:[...manual.values()],
      lanternCatchUpIds:(config.lanternCatchUpIds??[]).filter(id=>policy.get(id)?.rule!=='exclude'),
      optimizeQuartz:goal==='quartz'||goal==='normal'&&config.optimizeQuartz,
      advanced:{policy,required,goal,switching,ratio,keep,minEarners,notes}};
  }

  function prepare(catalog, account, config) {
    const optimizeQuartz = config.mode === 'runs' && Boolean(config.optimizeQuartz);
    const {level, mode, maxCost, apBudget, runLimit, teaCount, multiplier} = config;
    const quest = {...config.quest, fieldSet: new Set(config.quest.field ?? [])};
    const cap = catalog.rateCap;
    if (![quest.bond, quest.ap, level, maxCost, teaCount, multiplier].every(valid) ||
        level < 1 || level > 16 || multiplier < 1 || multiplier > 3) throw new Error('请检查关卡、羁绊等级、COST 和茶壶设置。');
    if ((apBudget != null && (!valid(apBudget) || !apBudget)) ||
        (runLimit != null && (!valid(runLimit) || !runLimit))) throw new Error('AP 上限和指定局数须为正整数。');
    if (mode === 'runs' && runLimit == null && !quest.singleRun && (apBudget == null || quest.ap === 0)) {
      throw new Error(quest.ap === 0 ? '本关卡每局消耗 0 AP，请填写局数上限。' : '请填写局数上限或 AP 上限。');
    }
    const apRuns = apBudget != null && quest.ap > 0 ? Math.floor(apBudget / quest.ap) : Infinity;
    const hardRunLimit = Math.min(apRuns, quest.singleRun ? 1 : Infinity);
    const maxRuns = Math.min(hardRunLimit, mode === 'runs' ? (runLimit ?? Infinity) : Infinity);
    const lockedIds = new Set();
    const fixed15Ids = new Set();
    const grandMax = config.grandMax ?? (quest.grand ? quest.grandMax ?? 0 : 0);
    const formations = config.formations ?? [config.slots];
    if (!Array.isArray(formations) || !formations.length) throw new Error('至少需要一套编队。');
    const formationError = (index, message) => new Error(formations.length > 1 ? `编队 ${index + 1}：${message}` : message);
    const templates = formations.map((formation, formationIndex) => {
      if (!Array.isArray(formation)) throw formationError(formationIndex, '请检查队伍位置。');
      const slots = formation.map((slot, index) => ({...slot, index, servant: slot.support ? null : slot.servant}));
      const locked = new Set();
      const lockedIdentities = new Set();
      const support = slots.filter((slot) => slot.support);
      const error = (message) => formationError(formationIndex, message);
      if (slots.length < 1 || slots.length > 6 || support.length > 1) throw error('请检查队伍位置。');
      if (quest.fixedSupport && quest.supportPosition > 0 && support[0]?.index !== quest.supportPosition - 1) {
        throw error(`该关卡的助战位置是第 ${quest.supportPosition} 位。`);
      }
      if (quest.supportPosition < 0 && support.length) throw error('该关卡禁止配置助战。');
      const lockedGrandCount = slots.filter((slot) => slot.grand && !slot.support).length;
      if (!valid(grandMax) || grandMax > 5 || lockedGrandCount > grandMax) throw error('锁定冠位人数超过自有冠位上限。');
      for (const slot of slots) {
        if (slot.grand && !grandAllowed({quest}, slot.index)) throw error(`第 ${slot.index + 1} 位不支持冠位编成。`);
        if (slot.grand && !slot.support && !slot.servant) throw error(`请先为第 ${slot.index + 1} 位锁定冠位从者。`);
        if (slot.rewardCe && !slot.grand) throw error(`请先为第 ${slot.index + 1} 位开启冠位。`);
        if (!slot.servant) continue;
        if (locked.has(slot.servant)) throw error('锁定从者不能重复。');
        const identity = servantIdentity(slot.servant);
        if (lockedIdentities.has(identity)) throw error('锁定从者不能重复，或属于不能同队编成的从者。');
        locked.add(slot.servant);
        lockedIdentities.add(identity);
        lockedIds.add(slot.servant);
        if (slot.allowFixed15) fixed15Ids.add(slot.servant);
      }
      return {formationIndex, slots, locked, lockedIdentities, lockedGrandCount, ownSlots: slots.length - support.length,
        supportIndex: support[0]?.index ?? -1, supportFront: support.length > 0 && support[0].index < 3};
    });
    const stock = ceStock(catalog.ces, availableCEInventory(catalog.ces, account, config.supplementedCEs), config.supplementedCEs);
    const owned = new Set(stock.inventory.flatMap((item) => item.levels.map((level) => ceKey({...item, level}))));
    for (const key of config.supplementedCEs ?? []) owned.add(key);
    const cePriorities = new Map((config.cePriorityKeys ?? []).map((key, i) => [key, i]));
    const declared = new Set(config.declaredCEs ?? []);
    const excludedCEIds = new Set(config.excludedCEIds ?? []);
    const ownItems = [];
    const supportItems = [];
    for (const ce of catalog.ces) {
      if (!isSelectableCE(ce) || excludedCEIds.has(ce.id)) continue;
      for (const levelIndex of [0, 1]) {
        const variant = ce.variants[levelIndex];
        if (!variant) continue;
        const item = {id: ce.id, level: levelIndex, name: ce.name, cost: ce.cost};
        const own = ceEffectsForQuest(ce, levelIndex, quest);
        const support = ceEffectsForQuest(ce, levelIndex, quest, true);
        const isOwned = owned.has(ceKey(item));
        if (own.length && (isOwned || declared.has(ceKey(item)))) ownItems.push({...item, ...stock.describe(ce,levelIndex), effects: own, isOwned});
        if ((!config.onlyCnSupport || ce.cn) && support.length) supportItems.push({...item, ...stock.describe(ce,levelIndex,true), effects: support});
      }
    }
    const ownMap = new Map(ownItems.map((i) => [ceKey(i), i]));
    const supportMap = new Map(supportItems.map((i) => [ceKey(i), i]));
    const supportGroups = groupCEs(supportItems, true);
    const relevantEffects = [...ownItems, ...(templates.some((t) => t.supportIndex >= 0) ? supportItems : [])]
      .flatMap((item) => item.effects).concat(config.eventBonus ? Object.values(quest.eventEffects ?? {}).flat() : [])
      .filter((effect) => effect.wearer?.length || effect.wearerTrait || effect.target?.length || effect.groups?.length);
    const excludedServants = new Set(config.excludedServants);
    const catchUpIds = new Set(config.lanternCatchUpIds);
    const catchUpGoals = new Map();
    const catalogPeople = new Map(catalog.servants.map((p) => [p.id, p]));
    const people = [];
    const missingThresholds = [];
    const unsupported = [];
    for (const restriction of quest.restrictions ?? []) {
      if (!['individuality', 'activeGrandBoard', 'fixedSupportPosition', 'none'].includes(restriction.type)) unsupported.push(restriction.type);
    }
    if (quest.summaryOnly) unsupported.push('关卡仅有基础资料');
    const now = Date.now();
    for (const row of account.servants) {
      const base = catalogPeople.get(row.id);
      if (!base) continue;
      const unlocked = threshold(base, row.maxRank);
      const lantern = row.maxRank > 10 && valid(unlocked) && row.points < unlocked;
      if (lantern && catchUpIds.has(row.id)) {
        catchUpGoals.set(row.id, {id: row.id, gap: unlocked - row.points, catchUpLevel: row.maxRank});
      }
      const locked = lockedIds.has(row.id);
      if (!locked && excludedServants.has(row.id)) continue;
      const formOptions = battleForms(quest, base, row, now);
      const profiles = battleProfiles(quest, base, formOptions.filter((form) => form.unlocked), relevantEffects, config.eventBonus);
      if (!profiles.length && !templates.some(({slots}) => slots.some((slot) => slot.servant === row.id &&
          formOptions.some((form) => form.manual && form.form === slot.form)))) {
        if (locked) throw formationError(templates.findIndex((template) => template.locked.has(row.id)),
          `${base.name} 不符合该关卡的${quest.classLabel ? `编成限制（限 ${quest.classLabel}）` : '编成限制'}。`);
        continue;
      }
      const goal = threshold(base, level);
      if (!valid(goal) || !valid(unlocked)) missingThresholds.push(base.name);
      const bond15 = threshold(base, 15);
      const bond15Gap = row.rank >= 15 ? 0 : valid(bond15) ? Math.max(0, bond15 - row.points) : Infinity;
      const allowFixed15 = fixed15Ids.has(row.id);
      let normalCap = config.finishLanterns && lantern ? unlocked : Math.min(goal ?? 0, unlocked ?? 0);
      if(config.advanced && ['ten','nine','fifteen'].includes(config.advanced.goal) && valid(unlocked)) {
        normalCap=Math.max(normalCap,Math.min(threshold(base,15)??0,unlocked));
      }
      if (locked && !allowFixed15 && config.level < 15 && bond15Gap > 0 && normalCap >= bond15) {
        normalCap = threshold(base, 14);
      }
      const locked15Cap = allowFixed15 && valid(bond15) ? Math.min(bond15, unlocked ?? 0) : 0;
      const requestedCap = Math.max(normalCap, locked15Cap);
      people.push({...base, ...row, identity: servantIdentity(base), profiles, formOptions, cost: Math.min(...profiles.map((p) => p.cost)), locked, lantern, bond15Gap, allowFixed15,
        quartzRewards: quartzRewards(base, row.rank, row.points),
        gap: Math.max(0, (goal ?? 0) - row.points), room: Math.max(0, requestedCap - row.points)});
    }
    const personById = new Map(people.map((p, i) => [p.id, i]));

    for (const template of templates) {
      const {slots, locked, formationIndex} = template;
      const error = (message) => formationError(formationIndex, message);
      let fixedCost = 0;
      const fixedIds = new Map();
      const fixedSupportIds = new Set();
      for (const slot of slots) {
        if (slot.servant) {
          const person = people[personById.get(slot.servant)];
          if (!person) throw error('锁定从者当前不可上阵。');
          if (slot.form != null && !(quest.mashPaladin && person.id === mashId)) {
            const form = person.formOptions.find((option) => option.form === slot.form && (option.unlocked || option.manual));
            if (!form) throw error(`第 ${slot.index + 1} 位的战斗形象不可用。`);
            [slot.formProfile] = battleProfiles(quest, person, [form], relevantEffects, config.eventBonus);
          }
          const cost = slot.formProfile?.cost ?? person.cost;
          if (!Number.isFinite(cost)) throw error('锁定从者当前不可上阵。');
          fixedCost += cost;
        }
        for (const [field, key, reward] of [['lock', slot.ce, false], ['rewardLock', slot.rewardCe, true]]) {
          if (!key) continue;
          if (!otherCEByKey.has(key) && excludedCEIds.has(Number(key.split(':')[0]))) {
            slot[reward ? 'rewardCe' : 'ce'] = null;
            continue;
          }
          const card = otherCEByKey.get(key) ?? (slot.support ? supportMap : ownMap).get(key);
          if (!card) throw error(`第 ${slot.index + 1} 位锁定的礼装不可用。`);
          if (!card.other) {
            const prior = slot.support ? null : fixedIds.get(card.identity);
            const count = slot.support ? Number(fixedSupportIds.has(card.identity)) : prior?.count ?? 0;
            if (prior && prior.level !== card.level) throw error(`第 ${slot.index + 1} 位「${card.name}」满破和未满破不能同时装备。`);
            if (count >= card.copies) throw error(`第 ${slot.index + 1} 位「${card.name}」超出可用数量，或属于同一受限系列。`);
            if (slot.support) fixedSupportIds.add(card.identity);
            else fixedIds.set(card.identity, {count: count + 1, level: card.level});
          }
          slot[field] = card;
          if (!slot.support && !reward) fixedCost += card.cost;
        }
      }
      if (fixedCost > maxCost) throw error(`锁定编成的 COST 已达到 ${fixedCost}，超过上限。`);
      // 数量未知可由玩家手动锁定多张，自动补位只用确认存在的份数。
      const freeItems = ownItems.filter(item => {
        const prior = fixedIds.get(item.identity);
        return item.isOwned && (!prior || prior.level === item.level) && (prior?.count ?? 0) < item.autoCopies;
      }).map(item => item.autoCopies === item.copies ? item : {...item, copies: item.autoCopies});
      template.ownGroups = groupCEs(freeItems, false, cePriorities);
      template.freeGroups = groupCEs(freeItems, true, cePriorities);
      // Locked party effects stack independently of the remaining automatic slots.
      const lockedEffects = [];
      let ownSlots = 0, supportSlots = 0;
      for (const slot of slots) {
        const wearers = slot.formProfile ? [slot.formProfile] : slot.servant
          ? people[personById.get(slot.servant)].profiles : null;
        for (const card of slot.grand ? [slot.lock, slot.rewardLock] : [slot.lock]) {
          if (!card) {
            if (slot.support) supportSlots++;
            else ownSlots++;
            continue;
          }
          for (const effect of card.effects) {
            if (effect.team && (!wearers || wearers.some((p) => wearerMatches(effect, p.traits)))) lockedEffects.push(effect);
          }
        }
      }
      template.supportGroups = fixedSupportIds.size
        ? groupCEs(supportItems.filter((item) => !fixedSupportIds.has(item.identity)), true) : supportGroups;
      template.estimateGear = {lockedEffects, ownSlots, supportSlots, own: template.ownGroups,
        support: supportSlots ? template.supportGroups : [], estimates: new Map()};
      const hasOpenSlot = slots.some((slot) => !slot.support && !slot.servant);
      template.eligible = people.map((p) => locked.has(p.id) ||
        hasOpenSlot && !template.lockedIdentities.has(p.identity) && !excludedServants.has(p.id) && p.cost + fixedCost <= maxCost);
      template.fixedCost = fixedCost;
    }
    const eligible = people.map((_, i) => templates.some((template) => template.eligible[i]));
    for(const [id,level] of config.advanced?.required??[]){
      const i=personById.get(id);
      if(!eligible[i])throw new Error(catalogPeople.get(id).name+' 无法达到 Lv.'+level+'，请检查关卡限制、固定位置和 COST。');
    }
    const initial = people.map((p, i) => eligible[i] ? p.room : 0);
    const targets = people.map((p, i) => eligible[i] ? p.gap : 0);
    const memory = Object.hasOwn(memoryLimits, config.memoryMode) ? memoryLimits[config.memoryMode] : memoryLimits.normal;
    // At most one servant effect bundle and two CE bundles per position.
    const maxFlat = (items) => items.reduce((max, item) =>
      Math.max(max, sum(item.effects.map((e) => Math.max(0, e.flat)))), 0);
    const profiles = people.flatMap((p) => p.profiles).concat(templates.flatMap((t) =>
      t.slots.flatMap((slot) => slot.formProfile ?? [])));
    const gainCeiling = Math.ceil(Math.ceil(quest.bond * 1240 / 1000) * (1000 + cap) / 1000) +
      6 * (maxFlat(profiles) + 2 * maxFlat([...ownItems, ...supportItems]));
    return {config, quest, cap, maxRuns, hardRunLimit, templates, people, personById, initial, targets, eligible, grandMax, memory, optimizeQuartz,
      gearCache: new Map(), gainCeiling,
      ownMap, supportMap, supportGroups, missingThresholds, unsupported, catchUpGoals};
  }

  function contribution(effects, wearer, recipients, wearerIndex) {
    return recipients.map((target, index) => {
      let rate = 0, flat = 0;
      if (target) for (const effect of effects) {
        if ((!effect.team && index !== wearerIndex) || !wearerMatches(effect, wearer) || !targetMatches(effect, target.traits)) continue;
        rate += effect.rate;
        flat += effect.flat;
      }
      return [rate, flat];
    });
  }

  const bond15Rate = 250;

  function gained(ctx, remaining, member) {
    return ctx.initial[member] - remaining[member];
  }

  function activeBond15(ctx, remaining, member) {
    return gained(ctx, remaining, member) >= ctx.people[member].bond15Gap;
  }

  function bond15Members(ctx, team, remaining) {
    return team.filter((member) => member != null && activeBond15(ctx, remaining, member));
  }

  function resultFor(ctx, team, rates, flats, bonus, supportFront = ctx.supportFront) {
    return team.map((member, i) => {
      if (member == null || ctx.quest.noBattle || ctx.quest.bond === 0) return 0;
      const front = ctx.config.frontBonus ? (i < 3 ? 200 : 0) + (supportFront ? 40 : 0) : 0;
      const steppedBase = Math.floor(ctx.quest.bond * (1000 + front) / 1000);
      return Math.max(0, Math.floor(steppedBase * (1000 + Math.min(ctx.cap, rates[i] + bonus)) / 1000) + flats[i]);
    });
  }

  // 自定义编队只回放指定的站位和礼装，不搜索更高收益的组合。助战由 BBC 选择，
  // 仅计已知站位，未知助战礼装不参与估算。实际结算读数由周回面板优先采用。
  function customBondRates(catalog, account, quest, stage, frontBonus, eventBonus = true) {
    if (!valid(quest?.bond) || !Array.isArray(stage?.members) || !account?.servants?.length) return [];
    const context = {...quest, fieldSet: new Set(quest.field ?? [])};
    const people = new Map(catalog.servants.map(p => [p.id, p]));
    const roster = new Map(account.servants.map(p => [p.id, p]));
    const equipment = new Map(catalog.ces.map(ce => [ce.id, ce]));
    let bonus = 0;
    const profiles = stage.members.map((id, i) => {
      const person = people.get(id), row = roster.get(id);
      if (i === stage.supportIndex || !row || !person) return null;
      const max = person.growth?.[14];
      if (row.rank >= 15 || (valid(max) && max > 0 && row.points >= max)) bonus += bond15Rate;
      const selected = quest.mashPaladin && id === mashId ? paladinForm : stage.forms?.[i] ?? row.ascension;
      const form = person.variants[selected] ? selected : person.variants[4] ? 4 : 0;
      const traits = deploymentTraits(person, form, context);
      return battleProfiles(context, person, [{form, traits}], [], eventBonus)[0];
    });
    const rates = profiles.map(() => 0), flats = profiles.map(() => 0);
    profiles.forEach((profile, i) => {
      if (!profile) return;
      const effects = [...profile.effects];
      for (const card of stage.cards?.[i] ?? []) {
        const ce = card && equipment.get(card.id);
        if (ce) effects.push(...ceEffectsForQuest(ce, card.level, context));
      }
      contribution(effects, profile.traits, profiles, i).forEach(([rate, flat], pos) => {
        rates[pos] += rate;
        flats[pos] += flat;
      });
    });
    const ctx = {quest: context, config: {frontBonus}, cap: catalog.rateCap};
    const raw = resultFor(ctx, stage.members, rates, flats, bonus, stage.supportIndex >= 0 && stage.supportIndex < 3);
    return profiles.flatMap((profile, i) => profile ? [[stage.members[i], raw[i]]] : []);
  }

  function credits(team, raw, remaining, multiplier, scoreRoom = remaining) {
    return sum(team.map((member, i) => member == null ? 0 : Math.min(scoreRoom[member], raw[i] * multiplier)));
  }

  const earningRoom = (ctx, remaining) => ctx.stepRoom ?? remaining;
  const activeMember = (ctx, member, remaining, fillOnly) => member != null && (fillOnly || earningRoom(ctx, remaining)[member] > 0);
  const activeRaw = (ctx, team, raw, remaining, fillOnly) => sum(team.map((member, i) =>
    activeMember(ctx, member, remaining, fillOnly) ? raw[i] : 0));

  function rewardProgress(person, start, end, cap) {
    // Use fractional progress to rank partial plans and count only completed rewards in the result.
    let value = 0;
    let previous = person.points;
    for (const {mark, payout, rate} of person.quartzRewards) {
      if (mark > cap || previous >= end) break;
      if (mark > start) {
        value += (Math.min(end, mark) - Math.max(start, previous)) * rate;
        if (end >= mark) value += payout;
      }
      previous = mark;
    }
    return value;
  }

  function quartzProgress(ctx, team, raw, remaining, multiplier, room) {
    if (!ctx.optimizeQuartz) return 0;
    let value = 0;
    for (const [position, i] of team.entries()) {
      if (i == null || !room[i] || !raw[position]) continue;
      const person = ctx.people[i];
      const start = person.points + gained(ctx, remaining, i);
      const end = start + Math.min(room[i], raw[position] * multiplier);
      value += rewardProgress(person, start, end, person.points + ctx.initial[i]);
    }
    return value;
  }

  function runsToQuartz(ctx, member, remaining, room, gainPerRun) {
    if (!ctx.optimizeQuartz) return Infinity;
    const person = ctx.people[member];
    const start = person.points + gained(ctx, remaining, member);
    const reward = person.quartzRewards.find(({mark}) => mark > start && mark <= start + room);
    return reward ? Math.ceil((reward.mark - start) / gainPerRun) : Infinity;
  }

  function canKeepTeam(ctx, current, selected, remaining, multiplier, room, keep) {
    const selectedQuartz = quartzProgress(ctx, selected.members, selected.raw, remaining, multiplier, room);
    const currentQuartz = quartzProgress(ctx, current.members, current.raw, remaining, multiplier, room);
    if (selectedQuartz || currentQuartz) return currentQuartz > 0 && currentQuartz >= keep * selectedQuartz;
    const available = credits(current.members, current.raw, remaining, multiplier, room);
    return available > 0 && available >= keep * credits(selected.members, selected.raw, remaining, multiplier, room);
  }

  function matchGear(choices) {
    const assigned = Array(choices.length).fill(null);
    const used = new Map();
    const indices = choices.map((choice, index) => ({choice, index}))
      .filter(({choice}) => choice).sort((a, b) => a.choice.items.length - b.choice.items.length);
    function assign(pos) {
      if (pos === indices.length) return true;
      const {choice, index} = indices[pos];
      for (const card of choice.items) {
        const key = card.other ? null : `${choice.support ? 's' : 'o'}:${card.identity}`;
        const prior = used.get(key);
        const count = prior?.count ?? 0;
        if (key !== null && (count >= card.copies || prior && prior.level !== card.level)) continue;
        if (key !== null) used.set(key, {count: count + 1, level: card.level});
        assigned[index] = card;
        if (assign(pos + 1)) return true;
        if (key !== null) used.set(key, prior);
      }
      return false;
    }
    if (!assign(0)) return null;
    return assigned;
  }

  function grandAllowed(ctx, i) {
    return ctx.quest.grand && (!ctx.quest.grandPositions?.length || ctx.quest.grandPositions.includes(i + 1));
  }

  function* teamProfiles(ctx, team, pos = 0, selected = [], cost = 0) {
    if (pos === team.length) {
      yield [...selected];
      return;
    }
    const member = team[pos];
    for (const profile of member == null ? [null] : profilesAt(ctx.slots[pos], ctx.people[member])) {
      const nextCost = cost + (profile?.cost ?? 0) + (ctx.slots[pos].support ? 0 : ctx.slots[pos].lock?.cost ?? 0);
      if (nextCost > ctx.config.maxCost) continue;
      selected[pos] = profile;
      yield* teamProfiles(ctx, team, pos + 1, selected, nextCost);
    }
  }

  function buildLoadout(ctx, recipients, grandSlots, active) {
    const base = recipients.map(() => [0, 0]);
    const gear = [];
    for (const [i, slot] of ctx.slots.entries()) {
      const wearer = recipients[i];
      if (!wearer && !slot.support) continue;
      const traits = wearer?.traits ?? new Set();
      for (const [p, pair] of contribution(wearer?.effects ?? [], traits, recipients, i).entries()) {
        base[p][0] += pair[0];
        base[p][1] += pair[1];
      }
      function position(groups, lock, reward) {
        const pool = lock ? [{...lock, cost: slot.support || reward ? 0 : lock.cost, items: [lock]}] : groups;
        const options = pool.map((group) => ({cost: group.cost, items: group.items, support: slot.support,
          vector: contribution(group.effects, traits, recipients, i)}))
          .filter((option) => lock || option.vector.some(([rate, flat], pos) => (!active || active[pos]) && (rate > 0 || flat > 0)));
        if (!lock) options.push(null);
        gear.push({i, reward, options, locked: Boolean(lock)});
      }
      position(slot.support ? ctx.supportGroups : ctx.ownGroups, slot.lock, false);
      if (grandSlots.has(i)) position(slot.support ? ctx.supportGroups : ctx.freeGroups, slot.rewardLock, true);
    }
    const cost = sum(recipients.map((wearer) => wearer?.cost ?? 0));
    return {gear, base, cost};
  }

  const nextGear = (state, option) => option ? {
    cost: state.cost + option.cost,
    rates: state.rates.map((value, i) => value + option.vector[i][0]),
    flats: state.flats.map((value, i) => value + option.vector[i][1]),
    choices: [...state.choices, option],
  } : {...state, choices: [...state.choices, null]};

  function concreteTeam(ctx, team, profiles, gear, state, cards) {
    const equipped = ctx.slots.map(() => [null, null]);
    const automaticGear = [];
    gear.forEach(({i, reward, locked}, index) => {
      const position = Number(reward);
      equipped[i][position] = cards[index];
      if (!locked && cards[index]) {
        const {vector, cost} = state.choices[index];
        automaticGear.push({i, position, vector, cost});
      }
    });
    return {members: team, profiles, equipped, grand: gear.filter((slot) => slot.reward).map((slot) => slot.i),
      formationIndex: ctx.formationIndex, supportIndex: ctx.supportIndex, supportFront: ctx.supportFront,
      cost: state.cost, rates: state.rates, flats: state.flats, automaticGear,
      filledServants: team.filter((member) => member != null).length, filledCEs: cards.filter(Boolean).length,
      servantCostRank: profiles.filter(Boolean).map((p) => p.cost).sort((a, b) => b - a)};
  }

  function scoreTeam(ctx, team, remaining) {
    const bond15 = bond15Members(ctx, team.members, remaining);
    return {...team, bond15, raw: resultFor(ctx, team.members, team.rates, team.flats, bond15.length * bond15Rate, team.supportFront)};
  }

  function optimizeGear(ctx, team, grand, remaining, scoreRoom, multiplier, fillOnly) {
    // Only reuse within this plan. Beyond the ceiling neither cap can affect
    // equipment scoring. Quartz progress also depends on absolute points.
    const cache = ctx.gearCache;
    let key;
    if (!ctx.optimizeQuartz && Number.isFinite(ctx.gainCeiling)) {
      const limit = ctx.gainCeiling * multiplier;
      const capKey = (n) => n >= limit ? '*' : n === 0 ? 0 : n + '/' + multiplier;
      const state = team.map((i) => i == null ? '-' :
        [i, +activeBond15(ctx, remaining, i), +activeMember(ctx, i, remaining, fillOnly),
          capKey(remaining[i]), capKey(scoreRoom[i])].join(','));
      key = [ctx.formationIndex, [...grand].join(','), +fillOnly, ...state].join('|');
      if (cache.has(key)) return cache.get(key);
    }
    let best = null;
    for (const profiles of teamProfiles(ctx, team)) {
      const candidate = optimizeProfileGear(ctx, team, profiles, grand, remaining, scoreRoom, multiplier, fillOnly);
      if (!candidate) continue;
      const quartz = (draft) => fillOnly ? 0 : quartzProgress(ctx, team, draft.raw, remaining, multiplier, scoreRoom);
      const score = (draft) => fillOnly ? 0 : credits(team, draft.raw, remaining, multiplier, scoreRoom);
      const extra = (draft) => fillOnly ? 0 : credits(team, draft.raw, remaining, multiplier);
      if (!best || (quartz(candidate) - quartz(best) || score(candidate) - score(best) || extra(candidate) - extra(best) ||
          activeRaw(ctx, team, candidate.raw, remaining, fillOnly) - activeRaw(ctx, team, best.raw, remaining, fillOnly) ||
          candidate.filledCEs - best.filledCEs) > 0) best = candidate;
    }
    if (key) {
      if (cache.size >= Math.min(512, ctx.memory.rotationTeams)) cache.delete(cache.keys().next().value);
      cache.set(key, best);
    }
    return best;
  }

  function optimizeProfileGear(ctx, team, profiles, grand, remaining, scoreRoom, multiplier, fillOnly) {
    const active = fillOnly ? null : team.map((member) => activeMember(ctx, member, remaining, false));
    const {gear, base, cost} = buildLoadout(ctx, profiles, grand, active);
    let reserved = sum(gear.map((slot) => slot.locked ? slot.options[0].cost : 0));
    if (cost + reserved > ctx.config.maxCost) return null;
    const bonus = bond15Members(ctx, team, remaining).length * bond15Rate;
    let states = [{cost, rates: base.map((v) => v[0]), flats: base.map((v) => v[1]), choices: [], score: 0}];
    for (const [index, slot] of gear.entries()) {
      if (slot.locked) reserved -= slot.options[0].cost;
      const final = index === gear.length - 1;
      const compare = (a, b) => b.quartz - a.quartz || b.score - a.score || b.extra - a.extra || b.rawScore - a.rawScore || b.filled - a.filled ||
        (final ? b.cost - a.cost : a.cost - b.cost);
      const next = [];
      for (const state of states) for (const option of slot.options) {
        if (state.cost + (option?.cost ?? 0) + reserved > ctx.config.maxCost) continue;
        if (option?.items.length === 1 && option.items[0].copies === 1 &&
            state.choices.some((c) => c?.support === option.support && c?.items.length === 1 &&
              !c.items[0].other && c.items[0].identity === option.items[0].identity)) continue;
        const draft = nextGear(state, option);
        const raw = resultFor(ctx, team, draft.rates, draft.flats, bonus);
        draft.quartz = fillOnly ? 0 : quartzProgress(ctx, team, raw, remaining, multiplier, scoreRoom);
        draft.score = fillOnly ? 0 : credits(team, raw, remaining, multiplier, scoreRoom);
        draft.extra = fillOnly ? 0 : credits(team, raw, remaining, multiplier);
        draft.rawScore = activeRaw(ctx, team, raw, remaining, fillOnly);
        draft.filled = draft.choices.filter(Boolean).length;
        if (next.length === ctx.memory.beam && compare(draft, next.at(-1)) >= 0) continue;
        const chosen = draft.choices.filter(Boolean).map((c) => ceKey(c.items[0]) + (c.support ? 's' : 'o')).sort();
        draft.key = `${draft.cost}|${draft.rates}|${draft.flats}|${chosen}`;
        const duplicate = next.findIndex((item) => item.key === draft.key);
        if (duplicate >= 0 && compare(draft, next[duplicate]) >= 0 || !matchGear(draft.choices)) continue;
        if (duplicate >= 0) next.splice(duplicate, 1);
        const index = next.findIndex((item) => compare(draft, item) < 0);
        next.splice(index < 0 ? next.length : index, 0, draft);
        if (next.length > ctx.memory.beam) next.pop();
      }
      states = next;
    }
    if (!states.length) return null;
    return scoreTeam(ctx, concreteTeam(ctx, team, profiles, gear, states[0], matchGear(states[0].choices)), remaining);
  }

  function targetRoom(ctx, remaining) {
    const targets = ctx.rotationGoals ?? ctx.targets;
    return remaining.map((room, i) => Math.min(room, Math.max(0, targets[i] - ctx.initial[i] + room)));
  }

  function planningRoom(ctx, remaining) {
    return ctx.config.mode === 'all' ? targetRoom(ctx, remaining) : remaining;
  }

  function estimateBondPerRun(person, questBond, gear) {
    if (gear.estimates.has(person.id)) return gear.estimates.get(person.id);
    const base = Math.max(questBond, 1);
    const estimate = Math.max(...person.profiles.map(({traits, effects}) => {
      const value = (effect) => targetMatches(effect, traits) ? effect.rate + effect.flat * 1000 / base : 0;
      const bestRates = (groups, slots) => slots ? sum(groups.map((group) => sum(group.effects.map(value)))
        .sort((a, b) => b - a).slice(0, slots)) : 0;
      const gearRate = sum(gear.lockedEffects.map(value)) + bestRates(gear.own, gear.ownSlots) +
        bestRates(gear.support, gear.supportSlots);
      const eventRate = sum(effects.map((effect) => effect.rate + effect.flat * 1000 / base));
      return questBond * (1.4 + (gearRate + eventRate) / 1000);
    }));
    gear.estimates.set(person.id, estimate);
    return estimate;
  }

  function teamTemplates(ctx, remaining, scoreRoom, multiplier, fillOnly) {
    const fixed = ctx.slots.map((s) => ctx.personById.get(s.servant) ?? null);
    const open = ctx.slots.filter((s) => !s.support && !s.servant).map((s) => s.index);
    if (!open.length) return [fixed];
    const pool = ctx.people.map((person, i) => ({person, i}))
      .filter(({person, i}) => !ctx.locked.has(person.id) && ctx.eligible[i] && (!ctx.autoEligible || ctx.autoEligible[i]));
    const fixedCost = ctx.fixedCost;
    const quartz = new Map();
    const estimates = new Map(pool.map(({person, i}) => {
      const estimate = estimateBondPerRun(person, ctx.quest.bond, ctx.estimateGear);
      if (ctx.optimizeQuartz && !fillOnly) {
        const start = person.points + gained(ctx, remaining, i);
        quartz.set(i, rewardProgress(person, start, start + Math.min(scoreRoom[i], estimate * multiplier),
          person.points + ctx.initial[i]));
      }
      const partyRate = (activeBond15(ctx, remaining, i) ? bond15Rate : 0) +
        (person.profiles.some((p) => p.stargazing) ? stargazingRate * Math.max(0, ctx.ownSlots - 1) : 0);
      const partyBoost = ctx.quest.bond * partyRate / 1000;
      return [i, (fillOnly ? estimate : Math.min(scoreRoom[i], estimate) + 0.015 * Math.min(remaining[i], estimate)) + partyBoost];
    }));
    const templates = new Map();
    const cheapest = (a, b) => a.person.cost - b.person.cost;
    const largestGap = (a, b) => scoreRoom[b.i] - scoreRoom[a.i];
    const priorities = ctx.config.mode === 'all' && !fillOnly ? ['cost', 'gap', 'earning'] : ['cost', 'gap'];
    if((ctx.advancedGap||ctx.minEarners)&&!fillOnly)priorities.push('advanced');
    if (quartz.size) priorities.push('quartz');
    const preferExpensive = ctx.teamFocus === 'expensive';
    const slots = [...open].sort((a, b) => Number(!!ctx.slots[b].lock) - Number(!!ctx.slots[a].lock) || a - b);
    const mandatoryCount = slots.filter((i) => ctx.slots[i].lock).length;
    const reserves = [];
    if (mandatoryCount > 1) {
      const reserveIdentities = new Set();
      for (const entry of [...pool].sort(cheapest)) {
        if (reserveIdentities.has(entry.person.identity)) continue;
        reserveIdentities.add(entry.person.identity);
        reserves.push(entry);
        if (reserves.length === mandatoryCount) break;
      }
    }
    for (const costBias of [0, 0.012, 0.045, 0.1, 0.25]) for (const priority of priorities) {
      const order = [...pool].sort((a, b) =>
        (priority==='advanced'?(Number(scoreRoom[b.i]>0)-Number(scoreRoom[a.i]>0)||
          (ctx.advancedGap?.[a.i]||Infinity)-(ctx.advancedGap?.[b.i]||Infinity)||
          Number(ctx.stepRoom[b.i]>0)-Number(ctx.stepRoom[a.i]>0)||cheapest(a,b)):0)||
        (priority === 'earning' ? Number(remaining[b.i] > 0) - Number(remaining[a.i] > 0) : 0) ||
        (priority === 'quartz' ? quartz.get(b.i) / (1 + costBias * b.person.cost) -
          quartz.get(a.i) / (1 + costBias * a.person.cost) : 0) ||
        (ctx.teamFocus === 'gap' && priority === 'gap' ? largestGap(a, b) : 0) ||
        estimates.get(b.i) / (1 + costBias * b.person.cost) - estimates.get(a.i) / (1 + costBias * a.person.cost) ||
        (priority === 'cost' ? cheapest(a, b) * (preferExpensive ? -1 : 1) : largestGap(a, b)) || a.person.id - b.person.id);
      const team = [...fixed];
      const used = new Set(ctx.lockedIdentities);
      let cost = fixedCost;
      for (const [n, pos] of slots.entries()) {
        const mandatory = Math.max(0, mandatoryCount - n - 1);
        const chosen = order.find(({person}) => {
          if (used.has(person.identity) || cost + person.cost > ctx.config.maxCost) return false;
          if (!mandatory) return true;
          const rest = reserves.filter((entry) => entry.person.identity !== person.identity && !used.has(entry.person.identity)).slice(0, mandatory);
          return rest.length === mandatory && cost + person.cost + sum(rest.map((r) => r.person.cost)) <= ctx.config.maxCost;
        });
        if (!chosen) continue;
        team[pos] = chosen.i;
        cost += chosen.person.cost;
        used.add(chosen.person.identity);
      }
      if (open.some((pos) => ctx.slots[pos].lock && team[pos] == null)) continue;
      templates.set(team.join(','), team);
    }
    for (const team of [...templates.values()]) {
      const removable = open.filter((pos) => !ctx.slots[pos].lock && team[pos] != null)
        .sort((a, b) => estimates.get(team[a]) - estimates.get(team[b]));
      for (const pos of removable.slice(0, 2)) {
        const smaller = [...team];
        smaller[pos] = null;
        templates.set(smaller.join(','), smaller);
      }
    }
    // Small rosters can afford to compare pairs that no individual ranking
    // proposes, including pairs sharing the same automatic party cards.
    if (ctx.comparePairs && pool.length <= 7 && open.length <= 2 &&
        ctx.ownGroups.length + ctx.estimateGear.support.length <= 6) {
      const team = [...fixed];
      const used = new Set(ctx.lockedIdentities);
      function addTeams(n, cost) {
        if (n === slots.length) {
          templates.set(team.join(','), [...team]);
          return;
        }
        const pos = slots[n];
        if (!ctx.slots[pos].lock) addTeams(n + 1, cost);
        for (const {i, person} of pool) {
          if (used.has(person.identity) || cost + person.cost > ctx.config.maxCost) continue;
          used.add(person.identity);
          team[pos] = i;
          addTeams(n + 1, cost + person.cost);
          team[pos] = null;
          used.delete(person.identity);
        }
      }
      addTeams(0, fixedCost);
    }
    return [...templates.values()];
  }

  function automaticGrandSlots(ctx, team) {
    const grand = new Set(ctx.slots.filter((slot) => slot.grand).map((slot) => slot.index));
    let grandCount = ctx.lockedGrandCount;
    for (const [i, slot] of ctx.slots.entries()) {
      if (slot.grand || slot.support || slot.servant || !grandAllowed(ctx, i)) continue;
      const member = team[i];
      if (member != null && ctx.people[member].grand && grandCount < ctx.grandMax) {
        grand.add(i);
        grandCount++;
      }
    }
    return grand;
  }

  function teamMetrics(ctx, candidate, remaining, scoreRoom, multiplier, fillOnly) {
    const quartz = fillOnly ? 0 : quartzProgress(ctx, candidate.members, candidate.raw, remaining, multiplier, scoreRoom);
    let score = credits(candidate.members, candidate.raw, remaining, multiplier, scoreRoom);
    if (ctx.lastTarget) {
      const {member, tea} = ctx.lastTarget;
      const perRun = candidate.raw[candidate.members.indexOf(member)];
      if (!perRun) return null;
      const unboosted = Math.ceil(scoreRoom[member] / perRun);
      score = -Math.max(Math.ceil(unboosted / multiplier), unboosted - tea * (multiplier - 1));
    }
    const extra = fillOnly ? 0 : credits(candidate.members, candidate.raw, remaining, multiplier);
    const earning = ctx.config.mode === 'all' && !fillOnly
      ? candidate.members.filter((member, pos) => member != null && remaining[member] > 0 && candidate.raw[pos] > 0).length : 0;
    let earns=0, toward=0;
    if(!fillOnly&&(ctx.minEarners||ctx.advancedGap)){
      candidate.members.forEach((i,pos)=>{
        if(i==null||candidate.raw[pos]<=0||!ctx.stepRoom[i])return;
        earns++;
        const gap=ctx.advancedGap?.[i];
        if(gap&&scoreRoom[i])toward+=Math.min(1,Math.min(scoreRoom[i],candidate.raw[pos]*multiplier)/gap);
      });
    }
    return {enough:score>0?Math.min(earns,ctx.minEarners||0):0,toward,
      quartz, score, earning, extra, rawSum: activeRaw(ctx, candidate.members, candidate.raw, remaining, fillOnly)};
  }

  function metricsDiff(a, b) {
    return a.enough-b.enough||a.toward-b.toward||a.quartz - b.quartz || a.score - b.score || a.earning - b.earning || a.extra - b.extra || a.rawSum - b.rawSum;
  }

  function fastSwapDraft(local, current, replacements, remaining) {
    const nextMembers = [...current.members];
    const nextProfiles = [...current.profiles];
    let deltaCost = 0;
    for (const [pos, memberIndex, profile] of replacements) {
      if (current.grand.includes(pos) && !local.slots[pos].grand && !local.people[memberIndex].grand &&
          current.equipped[pos][1]) {
        return null;
      }
      deltaCost += profile.cost - (current.profiles[pos]?.cost ?? 0);
      nextMembers[pos] = memberIndex;
      nextProfiles[pos] = profile;
    }
    // With unchanged party effects only the replaced recipients need rescoring.
    const localOnly = replacements.every(([pos, , profile]) => !profile.effects.length &&
      !current.profiles[pos]?.effects.length && !current.equipped[pos].some((card) =>
        card?.effects.some((e) => e.team && (e.wearerTrait || e.wearer?.length))));
    const rates = localOnly ? [...current.rates] : nextProfiles.map(() => 0);
    const flats = localOnly ? [...current.flats] : nextProfiles.map(() => 0);
    const targets = localOnly ? replacements.map(([pos]) => pos) : nextProfiles.map((_, i) => i);
    for (const pos of targets) rates[pos] = flats[pos] = 0;
    function apply(effects, traits, wearer) {
      for (const effect of effects) {
        if (!wearerMatches(effect, traits)) continue;
        for (const pos of targets) {
          if ((!effect.team && pos !== wearer) || !nextProfiles[pos] || !targetMatches(effect, nextProfiles[pos].traits)) continue;
          rates[pos] += effect.rate;
          flats[pos] += effect.flat;
        }
      }
    }
    for (const [wIdx, slot] of local.slots.entries()) {
      const wearer = nextProfiles[wIdx];
      if (!wearer && !slot.support) continue;
      const traits = wearer?.traits ?? noTraits;
      if (wearer) apply(wearer.effects, traits, wIdx);
      for (const card of current.equipped[wIdx]) if (card) apply(card.effects, traits, wIdx);
    }
    return scoreTeam(local, {
      ...current,
      members: nextMembers,
      profiles: nextProfiles,
      cost: current.cost + deltaCost,
      rates,
      flats,
      filledServants: nextMembers.filter((member) => member != null).length,
      servantCostRank: nextProfiles.filter(Boolean).map((p) => p.cost).sort((a, b) => b - a),
    }, remaining);
  }

  function upgradeTeamCost(ctx, best, remaining, scoreRoom, multiplier, fillOnly) {
    if (!best || ctx.skipCostUpgrade) return best;
    const template = ctx.templates[best.formationIndex];
    const local = {...ctx, ...template};
    const openPositions = local.slots.filter((s) => !s.support && !s.servant).map((s) => s.index);
    if (!openPositions.length) return best;
    let current = best;
    let currentMetrics = teamMetrics(local, current, remaining, scoreRoom, multiplier, fillOnly);

    const tryAccept = (nextMembers) => {
      const full = optimizeGear(local, nextMembers, automaticGrandSlots(local, nextMembers), remaining, scoreRoom, multiplier, fillOnly);
      if (!full) return false;
      const metrics = teamMetrics(local, full, remaining, scoreRoom, multiplier, fillOnly);
      if (!metrics) return false;
      const diff = metricsDiff(metrics, currentMetrics);
      if (diff > 0 || diff === 0 && compareFill(full, current) > 0) {
        current = full;
        currentMetrics = metrics;
        return true;
      }
      return false;
    };

    const availablePool = (used) => ctx.people
      .map((person, i) => ({person, i}))
      .filter(({person, i}) => !used.has(person.identity) && local.eligible[i] && (!ctx.autoEligible || ctx.autoEligible[i]))
      .sort((a, b) => b.person.cost - a.person.cost || a.person.id - b.person.id);

    // Pass 1: single-slot cost/rarity upgrades while keeping efficiency >= current
    let improved = true;
    while (improved && current.cost < ctx.config.maxCost) {
      improved = false;
      const spare = ctx.config.maxCost - current.cost;
      const used = new Set(current.members.filter((m) => m != null).map((m) => ctx.people[m].identity));
      const pool = availablePool(used);
      const positions = [...openPositions].sort((a, b) => (current.profiles[a]?.cost ?? -1) - (current.profiles[b]?.cost ?? -1));
      for (const pos of positions) {
        const curCost = current.profiles[pos]?.cost ?? 0;
        for (const {person, i} of pool) {
          if (person.cost <= curCost) break;
          if (person.cost - curCost > spare) continue;
          for (const profile of person.profiles) {
            if (profile.cost <= curCost || profile.cost - curCost > spare) continue;
            const draft = fastSwapDraft(local, current, [[pos, i, profile]], remaining);
            const metrics = draft && teamMetrics(local, draft, remaining, scoreRoom, multiplier, fillOnly);
            if (!metrics) continue;
            const diff = metricsDiff(metrics, currentMetrics);
            if ((diff > 0 || diff === 0 && compareFill(draft, current) > 0) && tryAccept(draft.members)) {
              improved = true;
              break;
            }
          }
          if (improved) break;
        }
        if (improved) break;
      }
    }

    // Pass 2: two-slot cost/rarity rebalancing (e.g. [7, 7] -> [12, 4], or [12, 7] -> [16, 3])
    if (openPositions.length >= 2 && best.cost < ctx.config.maxCost) {
      let pairImproved = true;
      while (pairImproved) {
        pairImproved = false;
        const spare = ctx.config.maxCost - current.cost;
        const used = new Set(current.members.filter((m) => m != null).map((m) => ctx.people[m].identity));
        const pool = availablePool(used);
        if (pool.length < 2) break;
        const maxPoolCost = pool[0].person.cost;
        let checks = 0;
        for (let aIdx = 0; aIdx < openPositions.length && !pairImproved && checks < 1500; aIdx++) {
          for (let bIdx = aIdx + 1; bIdx < openPositions.length && !pairImproved && checks < 1500; bIdx++) {
            const posA = openPositions[aIdx];
            const posB = openPositions[bIdx];
            const costA = current.profiles[posA]?.cost ?? 0;
            const costB = current.profiles[posB]?.cost ?? 0;
            const curPairCost = costA + costB;
            const pairCap = curPairCost + spare;
            const curHigh = Math.max(costA, costB);
            for (const candA of pool) {
              if (candA.person.cost + maxPoolCost < curPairCost) break;
              if (candA.person.cost > pairCap) continue;
              const profileA = candA.person.profiles[0];
              if (!profileA) continue;
              for (const candB of pool) {
                if (candB.i === candA.i || candB.person.identity === candA.person.identity) continue;
                const nextPairCost = profileA.cost + candB.person.cost;
                if (nextPairCost < curPairCost) break;
                if (nextPairCost > pairCap) continue;
                if (nextPairCost === curPairCost && Math.max(profileA.cost, candB.person.cost) <= curHigh) continue;
                const profileB = candB.person.profiles[0];
                if (!profileB || profileA.cost + profileB.cost > pairCap) continue;
                checks++;
                if (checks > 1500) break;
                const draft = fastSwapDraft(local, current, [[posA, candA.i, profileA], [posB, candB.i, profileB]], remaining);
                const metrics = draft && teamMetrics(local, draft, remaining, scoreRoom, multiplier, fillOnly);
                if (!metrics) continue;
                const diff = metricsDiff(metrics, currentMetrics);
                if ((diff > 0 || diff === 0 && compareFill(draft, current) > 0) && tryAccept(draft.members)) {
                  pairImproved = true;
                  break;
                }
              }
              if (pairImproved || checks >= 1500) break;
            }
          }
        }
      }
    }
    // Check actual coverage even at full COST. Rank with the current cards, then
    // validate the winning swap with fresh forms, grand slots and equipment.
    if (!current.equipped.some((cards) => cards.some((card) => card?.effects.some((effect) =>
      effect.target?.length || effect.groups?.length)))) return current;
    for (const pos of openPositions) {
      if (current.members[pos] == null) continue;
      const used = new Set(current.members.filter((m, idx) => idx !== pos && m != null).map((m) => ctx.people[m].identity));
      const budget = ctx.config.maxCost - current.cost + current.profiles[pos].cost;
      let winner = null, winnerMetrics = currentMetrics;
      for (const [i, person] of ctx.people.entries()) {
        if (i === current.members[pos] || used.has(person.identity) || !local.eligible[i] || (ctx.autoEligible && !ctx.autoEligible[i]) || person.cost > budget) continue;
        for (const profile of person.profiles) {
          if (profile.cost > budget) continue;
          const draft = fastSwapDraft(local, current, [[pos, i, profile]], remaining);
          const metrics = draft && teamMetrics(local, draft, remaining, scoreRoom, multiplier, fillOnly);
          if (!metrics) continue;
          const diff = metricsDiff(metrics, winnerMetrics);
          if (diff > 0 || (diff === 0 && winner && compareFill(draft, winner) > 0)) {
            winner = draft;
            winnerMetrics = metrics;
          }
        }
      }
      if (winner) tryAccept(winner.members);
    }
    return current;
  }

  function selectTeam(ctx, remaining, scoreRoom, multiplier, fillOnly = false) {
    let best = null;
    let bestMetrics = null;
    for (const template of ctx.templates) {
      if (ctx.orderedIndex != null && template.formationIndex !== ctx.orderedIndex) continue;
      const local = {...ctx, ...template};
      for (const team of teamTemplates(local, remaining, scoreRoom, multiplier, fillOnly)) {
        const grand = automaticGrandSlots(local, team);
        const candidate = optimizeGear(local, team, grand, remaining, scoreRoom, multiplier, fillOnly);
        if (!candidate) continue;
        const metrics = teamMetrics(local, candidate, remaining, scoreRoom, multiplier, fillOnly);
        if (!metrics) continue;
        const diff = bestMetrics ? metricsDiff(metrics, bestMetrics) : 1;
        if (!best || diff > 0 || diff === 0 && compareFill(candidate, best) > 0) {
          best = candidate;
          bestMetrics = metrics;
        }
      }
    }
    return upgradeTeamCost(ctx, best, remaining, scoreRoom, multiplier, fillOnly);
  }

  function compareRarity(a, b) {
    const ar = a.servantCostRank ?? [];
    const br = b.servantCostRank ?? [];
    for (let i = 0; i < ar.length && i < br.length; i++) {
      if (ar[i] !== br[i]) return ar[i] - br[i];
    }
    return 0;
  }

  function compareFill(a, b) {
    return a.filledServants - b.filledServants || a.filledCEs - b.filledCEs || a.cost - b.cost || compareRarity(a, b);
  }

  function play(ctx, team, remaining, multiplier, repeats, room = remaining) {
    const next = [...remaining];
    const gains = [];
    team.members.forEach((member, i) => {
      if (member == null) return;
      const gain = Math.min(room[member], team.raw[i] * multiplier * repeats);
      next[member] -= gain;
      if (gain) gains.push([ctx.people[member].id, gain]);
    });
    return {next, gains};
  }

  function rowEquipment(ctx, team, keepGear, earningIds) {
    const cards = team.equipped.map((pair) => pair.map((ce) => ce ? {id: ce.id, name: ce.name, level: ce.level} : null));
    const totals = raw => ({
      rawBond: sum(raw),
      rotationRaw: team.members.flatMap((i, j) => i == null ? [] : [[ctx.people[i].id, raw[j]]]),
    });
    if (keepGear) return {cards, cost: team.cost, ...totals(team.raw)};
    let {cost, rates, flats, raw} = team;
    const bonus = team.bond15.length * bond15Rate;
    for (const gear of [...team.automaticGear].sort((a, b) => b.cost - a.cost)) {
      const nextRates = rates.map((value, i) => value - gear.vector[i][0]);
      const nextFlats = flats.map((value, i) => value - gear.vector[i][1]);
      const without = resultFor(ctx, team.members, nextRates, nextFlats, bonus, team.supportFront);
      if (!without.every((value, i) =>
        (earningIds && (team.members[i] == null || !earningIds.has(ctx.people[team.members[i]].id))) || value === raw[i])) continue;
      cards[gear.i][gear.position] = null;
      rates = nextRates;
      flats = nextFlats;
      raw = without;
      cost -= gear.cost;
    }
    return {cards, cost, ...totals(raw)};
  }

  function formationCoverage(ctx, team, cards) {
    const coverage = team.members.map(() => []);
    for (const [wearer, pair] of cards.entries()) {
      for (const [slot, card] of pair.entries()) {
        if (!card) continue;
        const effects = team.equipped[wearer][slot].effects;
        const wearerTraits = team.profiles[wearer]?.traits ?? noTraits;
        for (const [pos, member] of team.members.entries()) {
          if (member == null) continue;
          const options = ctx.people[member].formOptions;
          if (options.length < 2) continue;
          const distinct = new Map();
          const add = (matches, role) => {
            const forms = options.filter(matches);
            if (!forms.length || forms.length === options.length) return;
            const isUnlocked = (form) => form.unlocked || (form.manual && form.form === team.profiles[pos]?.form);
            const unlocked = forms.filter(isUnlocked);
            const shown = unlocked.length ? unlocked : forms;
            const key = `${role}:${shown.map((v) => v.form).join(',')}`;
            distinct.set(key, {card: card.name, level: card.level, role,
              forms: shown.map((form) => ({form: form.form, name: form.name, unlocked: isUnlocked(form)}))});
          };
          for (const effect of effects) {
            if (!effect.team && pos !== wearer) continue;
            const hasWearerCondition = effect.wearer?.length || effect.wearerTrait;
            if (effect.target?.length || effect.groups?.length || (pos === wearer && hasWearerCondition)) {
              add(({traits}) => wearerMatches(effect, pos === wearer ? traits : wearerTraits) &&
                targetMatches(effect, traits), 'target');
            }
            if (pos === wearer && effect.team && hasWearerCondition &&
                team.profiles.some((p, i) => i !== pos && p && targetMatches(effect, p.traits))) {
              add(({traits}) => wearerMatches(effect, traits), 'wearer');
            }
          }
          coverage[pos].push(...distinct.values());
        }
      }
    }
    return coverage;
  }

  function rowFormDetails(ctx, team, cards) {
    const formCoverage = formationCoverage(ctx, team, cards);
    const formLabels = team.profiles.map((profile, i) => {
      if (!profile) return '';
      const person = ctx.people[team.members[i]];
      const selectedCost = person.variants[person.ascension]?.cost;
      const fixedForm = ctx.templates[team.formationIndex].slots[i].formProfile;
      return fixedForm || profile.forced || formCoverage[i].length || (person.id === mashId && profile.cost > 0) ||
        (selectedCost != null && selectedCost !== profile.cost) ? profile.name : '';
    });
    return {formCoverage, formLabels};
  }

  function rowFor(ctx, team, played, before, runs, tea, keepGear) {
    const earningIds = runs > 0 ? new Set(played.gains.map(([id]) => id)) : null;
    const equipment = rowEquipment(ctx, team, keepGear, earningIds);
    const reached = [];
    const reached15 = [];
    for (const member of team.members) {
      if (member == null) continue;
      const previous = gained(ctx, before, member);
      const current = gained(ctx, played.next, member);
      if (previous < ctx.targets[member] && current >= ctx.targets[member]) reached.push(ctx.people[member].id);
      const {bond15Gap, id} = ctx.people[member];
      if (previous < bond15Gap && current >= bond15Gap) reached15.push(id);
    }
    return {runs, tea, ...equipment, gains: played.gains, grand: team.grand, reached, reached15,
      formationIndex: team.formationIndex, supportIndex: team.supportIndex,
      forms: team.profiles.map((profile) => profile?.form ?? null),
      ...rowFormDetails(ctx, team, equipment.cards),
      servantCosts: team.profiles.map((profile) => profile?.cost ?? null),
      mashStargazing: team.profiles.some((profile) => profile?.stargazing),
      bond15: team.bond15.map((i) => ctx.people[i].id),
      members: team.members.map((i) => i == null ? null : ctx.people[i].id)};
  }

  function greedy(ctx, progress, policy) {
    const selection = policy?.focus ? {...ctx, teamFocus: policy.focus} : ctx;
    let remaining = [...ctx.initial];
    let tea = ctx.config.teaCount;
    let runs = 0;
    let total = 0;
    let stalled = false;
    let segmentLimitReached = false;
    const steps = [];
    let previousTeam = null;
    while (runs < ctx.maxRuns) {
      if (policy && Date.now() >= policy.deadline) return null;
      const room = planningRoom(ctx, remaining);
      if (!room.some(Boolean)) break;
      if (steps.length >= ctx.memory.rows) {
        if (policy) return null;
        stalled = segmentLimitReached = true;
        break;
      }
      let useTea = tea > 0 && ctx.config.multiplier > 1;
      let multiplier = useTea ? ctx.config.multiplier : 1;
      const horizon = policy ? Math.min(policy.block, ctx.maxRuns - runs, useTea ? tea : Infinity) : 1;
      const lastTarget = !policy && ctx.config.mode === 'all' && room.filter(Boolean).length === 1
        ? {member: room.findIndex(Boolean), tea} : null;
      let team = selectTeam(lastTarget ? {...selection, lastTarget} : selection, remaining, room, multiplier * horizon);
      if (policy && previousTeam && team) {
        const continued = scoreTeam(ctx, previousTeam, remaining);
        if (canKeepTeam(ctx, continued, team, remaining, multiplier * horizon, room, policy.keep)) team = continued;
      }
      if (!team || credits(team.members, team.raw, remaining, multiplier, room) <= 0) { stalled = true; break; }
      if (useTea && credits(team.members, team.raw, remaining, multiplier, room) === credits(team.members, team.raw, remaining, 1, room)) {
        useTea = false;
        multiplier = 1;
      }
      let repeats = Math.min(ctx.maxRuns - runs, useTea ? tea : Infinity, policy?.block ?? Infinity);
      let usefulRuns = 0;
      team.members.forEach((member, i) => {
        if (member == null || !team.raw[i] || !remaining[member]) return;
        const activeRoom = room[member] || remaining[member];
        const gainPerRun = team.raw[i] * multiplier;
        repeats = Math.min(repeats, runsToQuartz(ctx, member, remaining, activeRoom, gainPerRun));
        if (policy) usefulRuns = Math.max(usefulRuns, Math.ceil(room[member] / gainPerRun));
        else repeats = Math.min(repeats, Math.max(1, Math.floor(activeRoom / gainPerRun)));
        const until15 = ctx.people[member].bond15Gap - gained(ctx, remaining, member);
        if (until15 > 0 && until15 <= remaining[member]) repeats = Math.min(repeats, Math.ceil(until15 / gainPerRun));
      });
      if (policy) repeats = Math.min(repeats, usefulRuns);
      const played = play(ctx, team, remaining, multiplier, repeats);
      steps.push(rowFor(ctx, team, played, remaining, repeats, useTea));
      remaining = played.next;
      previousTeam = team;
      if (useTea) tea -= repeats;
      runs += repeats;
      total += sum(played.gains.map((gain) => gain[1]));
      if (steps.length % 4 === 0) progress?.({runs, total, segments: steps.length});
    }
    return {steps, runs, total, remaining, stalled, segmentLimitReached};
  }

  function formationKey(row) {
    const members = [...row.members];
    while (members.length && members.at(-1) == null && members.length - 1 !== row.supportIndex) members.pop();
    return JSON.stringify([members, row.forms.slice(0, members.length), row.supportIndex, row.grand,
      row.cards.slice(0, members.length).map((slot) => slot.map((ce) => ce ? [ce.id, ce.level] : null))]);
  }

  function countSwitches(steps) {
    let previous = null;
    let switches = 0;
    for (const row of steps) {
      if (!row.runs) continue;
      const team = formationKey(row);
      if (previous !== null && previous !== team) switches++;
      previous = team;
    }
    return switches;
  }

  function bestSlotAssignment(slots, keys, previous, next, keyAt, canMove) {
    const neighbors = [previous, next].map((step) => slots.map((i) =>
      !step || step.supportIndex === i ? undefined : keyAt(step, i)));
    const weight = slots.length + 1;
    const scores = keys.map((key, source) => slots.map((_, target) => {
      if (!canMove(source, target)) return -Infinity;
      const before = Number(neighbors[0][target] === key);
      const after = Number(neighbors[1][target] === key);
      // Prefer fewer changes across both transitions, then favor the preceding row and the original slot.
      return ((before + after) * weight + before) * weight + Number(target === source);
    }));
    const full = (1 << slots.length) - 1;
    const best = Array(full + 1);
    const choices = Array(full);
    best[full] = 0;
    function assign(target, used) {
      if (best[used] !== undefined) return best[used];
      let score = -Infinity;
      for (const [source, options] of scores.entries()) {
        const bit = 1 << source;
        if (used & bit || options[target] === -Infinity) continue;
        const value = options[target] + assign(target + 1, used | bit);
        if (value <= score) continue;
        choices[used] = source;
        score = value;
      }
      return best[used] = score;
    }
    assign(0, 0);
    let used = 0;
    return slots.map(() => {
      const source = choices[used];
      used |= 1 << source;
      return source;
    });
  }

  function alignCardSlots(ctx, cards, profiles, slots, column, previous, next) {
    if (slots.length < 2 || !slots.some((i) => cards[i][column])) return;
    const selected = slots.map((i) => cards[i][column]);
    const keyOf = (card) => card ? ceKey(card) : null;
    const keys = selected.map(keyOf);
    const vectors = selected.map((card, source) => {
      const effects = card ? ctx.ownMap.get(keys[source]).effects : [];
      return slots.map((i) => JSON.stringify(contribution(effects, profiles[i].traits, profiles, i)));
    });
    const assignment = bestSlotAssignment(slots, keys, previous, next, (step, i) => keyOf(step.cards[i]?.[column]),
      (source, target) => vectors[source][target] === vectors[source][source]);
    assignment.forEach((source, target) => { cards[slots[target]][column] = selected[source]; });
  }

  function rearSlotOrder(ctx, row, templates, previous, next) {
    const order = row.members.map((_, i) => i);
    const slots = order.filter((i) => i >= 3 && templates.every(({slots}) => {
      const slot = slots[i];
      return slot && !slot.support && !slot.servant && !slot.lock && !slot.rewardLock;
    }));
    if (slots.length < 2) return order;
    const assignment = bestSlotAssignment(slots, slots.map((i) => row.members[i]), previous, next,
      (step, i) => step.members[i] ?? null,
      (source, target) => !row.grand.includes(slots[source]) || grandAllowed(ctx, slots[target]));
    assignment.forEach((source, target) => { order[slots[target]] = slots[source]; });
    return order;
  }

  function reorderRearSlots(row, order) {
    // Move the servant, battle form and equipment together. Rear slots all have the same base bond.
    const from = row.members.map((_, i) => order[i] ?? i);
    return {...row, members: from.map((i) => row.members[i]), forms: from.map((i) => row.forms[i]),
      cards: from.map((i) => row.cards[i]), servantCosts: from.map((i) => row.servantCosts[i]),
      grand: from.flatMap((source, pos) => row.grand.includes(source) ? [pos] : [])};
  }

  function replayRowEquipment(ctx, row) {
    const {members, profiles} = rowProfiles(ctx, row);
    const rates = members.map(() => 0);
    const flats = members.map(() => 0);
    let cost = sum(profiles.map((profile) => profile?.cost ?? 0));
    function addEffects(effects, i) {
      contribution(effects, profiles[i]?.traits ?? noTraits, profiles, i).forEach(([rate, flat], pos) => {
        rates[pos] += rate;
        flats[pos] += flat;
      });
    }
    const equipped = row.cards.map((pair, i) => {
      addEffects(profiles[i]?.effects ?? [], i);
      const support = i === row.supportIndex;
      const pool = support ? ctx.supportMap : ctx.ownMap;
      return pair.map((card, column) => {
        if (!card) return null;
        const item = otherCEByKey.get(ceKey(card)) ?? pool.get(ceKey(card));
        addEffects(item.effects, i);
        if (!support && !column) cost += item.cost;
        return item;
      });
    });
    const raw = resultFor(ctx, members, rates, flats, row.bond15.length * bond15Rate, row.supportIndex >= 0 && row.supportIndex < 3);
    const bond = new Map(members.flatMap((member, i) => member == null ? [] : [[member, raw[i]]]));
    return {cost, bond, team: {members, profiles, equipped, formationIndex: row.formationIndex}};
  }

  function alignFormations(ctx, steps) {
    if (steps.length < 2) return steps;
    const aligned = [...steps];
    const keys = steps.map(formationKey);
    for (let start = 0; start < steps.length;) {
      // Keep adjacent rows of the same formation together, even across tea or formation templates.
      let end = start + 1;
      while (keys[end] === keys[start]) end++;
      const templates = [...new Set(steps.slice(start, end).map((step) => ctx.templates[step.formationIndex]))];
      const previous = aligned[start - 1], next = steps[end];
      const order = rearSlotOrder(ctx, steps[start], templates, previous, next);
      const moved = order.some((source, target) => source !== target);
      const row = moved ? reorderRearSlots(steps[start], order) : steps[start];
      const {profiles} = rowProfiles(ctx, row);
      const cards = row.cards.map((pair) => [...pair]);
      for (const column of [0, 1]) {
        const lock = column ? 'rewardLock' : 'lock';
        const slots = row.members.flatMap((id, i) => id != null && (!column || row.grand.includes(i)) &&
          templates.every((template) => !template.slots[i][lock]) ? [i] : []);
        alignCardSlots(ctx, cards, profiles, slots, column, previous, next);
      }
      if (moved || cards.some((pair, i) => pair.some((card, column) => card !== row.cards[i][column]))) {
        const block = [];
        for (let i = start; i < end; i++) {
          const original = moved ? reorderRearSlots(steps[i], order) : steps[i];
          const updated = {...original, cards: original.cards.map((pair, pos) => cards[pos] ?? pair)};
          const before = replayRowEquipment(ctx, steps[i]);
          const after = replayRowEquipment(ctx, updated);
          if (after.cost !== updated.cost || before.bond.size !== after.bond.size || sum([...after.bond.values()]) !== updated.rawBond ||
              [...before.bond].some(([member, bond]) => after.bond.get(member) !== bond)) break;
          block.push({...updated, ...rowFormDetails(ctx, after.team, updated.cards)});
        }
        if (block.length === end - start) block.forEach((row, i) => { aligned[start + i] = row; });
      }
      start = end;
    }
    return aligned;
  }

  function completed(ctx, result) {
    return (ctx.rotationGoals ?? ctx.targets).every((target, i) => target <= gained(ctx, result.remaining, i));
  }

  function rowProfiles(ctx, row) {
    const {slots} = ctx.templates[row.formationIndex];
    const members = row.members.map((id) => ctx.personById.get(id) ?? null);
    const profiles = members.map((member, i) => member == null ? null :
      profilesAt(slots[i], ctx.people[member]).find((p) => p.form === row.forms[i]));
    return {members, profiles};
  }

  function loadSavedFormation(ctx, row) {
    ctx = {...ctx, ...ctx.templates[row.formationIndex]};
    const {members, profiles} = rowProfiles(ctx, row);
    if (profiles.includes(undefined)) return null;
    const {gear, base, cost} = buildLoadout(ctx, profiles, new Set(row.grand));
    let state = {cost, rates: base.map(([rate]) => rate), flats: base.map(([, flat]) => flat), choices: []};
    const cards = [];
    for (const {i, reward, options} of gear) {
      const card = row.cards[i][Number(reward)];
      const option = card && options.find((choice) => choice?.items.some((item) => item.id === card.id && item.level === card.level));
      if (card && !option) return null;
      state = nextGear(state, option);
      cards.push(option?.items.find((item) => item.id === card.id && item.level === card.level) ?? null);
    }
    return concreteTeam(ctx, members, profiles, gear, state, cards);
  }

  // A row has fixed rates and no unlock within it. Its last run therefore has
  // the fewest earners. A gain ending exactly on the previous run is excluded.
  function enoughEarners(row, minimum, multiplier) {
    if (!minimum || !row.runs) return true;
    const rates = new Map(row.rotationRaw);
    const previous = (row.runs - 1) * (row.tea ? multiplier : 1);
    let count = 0;
    for (const [id, gain] of row.gains) {
      const raw = rates.get(id);
      if (raw > 0 && gain > previous * raw && ++count >= minimum) return true;
    }
    return false;
  }

  function addScheduledRuns(ctx, state, entry, deadline, caps, milestones) {
    let left = entry.runs;
    let added = 0;
    while (left > 0 && state.runs < ctx.maxRuns) {
      if (state.steps.length >= ctx.memory.rows || Date.now() >= deadline) return -1;
      const useTea = entry.tea && state.tea > 0;
      if (caps && useTea !== entry.tea) return -1;
      const multiplier = useTea ? ctx.config.multiplier : 1;
      const room = caps ? state.remaining.map((n, i) => Math.min(n, Math.max(0, caps[i] - gained(ctx, state.remaining, i))))
        : planningRoom(ctx, state.remaining);
      const team = scoreTeam(ctx, entry.team, state.remaining);
      let useful = 0;
      let batch = Math.min(left, ctx.maxRuns - state.runs, useTea ? state.tea : Infinity);
      team.members.forEach((member, i) => {
        if (member == null || !team.raw[i]) return;
        const perRun = team.raw[i] * multiplier;
        if (!caps) useful = Math.max(useful, Math.ceil(room[member] / perRun));
        const until15 = ctx.people[member].bond15Gap - gained(ctx, state.remaining, member);
        if (until15 > 0 && until15 <= (caps ? room[member] : state.remaining[member])) {
          batch = Math.min(batch, Math.ceil(until15 / perRun));
        }
        if (milestones?.has(member)) {
          const until = milestones.get(member) - gained(ctx, state.remaining, member);
          if (until > 0 && until <= room[member]) batch = Math.min(batch, Math.ceil(until / perRun));
        }
      });
      if (!caps) batch = Math.min(batch, useful);
      if (!batch) break;
      const played = play(ctx, team, state.remaining, multiplier, batch, caps ? room : state.remaining);
      const row = rowFor(ctx, team, played, state.remaining, batch, useTea, Boolean(caps));
      if (!enoughEarners(row, ctx.config.advanced?.minEarners, ctx.config.multiplier)) return -1;
      state.steps.push(row);
      state.remaining = played.next;
      state.lastTeam = entry.team;
      state.runs += batch;
      state.total += sum(played.gains.map(([, gain]) => gain));
      if (useTea) state.tea -= batch;
      left -= batch;
      added += batch;
      if (milestones?.size) break;
    }
    return added;
  }

  function newScheduleState(ctx) {
    return {steps: [], remaining: [...ctx.initial], total: 0, runs: 0, tea: ctx.config.teaCount, lastTeam: null, stalled: false};
  }

  function replaySchedule(ctx, schedule, deadline, prefixRuns = Infinity) {
    const state = newScheduleState(ctx);
    let prefixLeft = prefixRuns;
    for (const entry of schedule) {
      if (state.runs >= ctx.maxRuns || !prefixLeft) break;
      const runs = Math.min(entry.runs, prefixLeft);
      if (addScheduledRuns(ctx, state, {...entry, runs}, deadline) < 0) return null;
      prefixLeft -= runs;
    }
    return state;
  }

  function repairSchedule(ctx, state, teams, deadline) {
    const tail = [];
    while (state.runs < ctx.maxRuns) {
      if (Date.now() >= deadline) return null;
      const room = planningRoom(ctx, state.remaining);
      if (!room.some(Boolean)) break;
      const tea = state.tea > 0 && ctx.config.multiplier > 1;
      const multiplier = tea ? ctx.config.multiplier : 1;
      const span = Math.min(ctx.maxRuns - state.runs, tea ? state.tea : Infinity);
      let best;
      let bestScore = 0;
      let bestQuartz = 0;
      for (const team of teams) {
        const scored = scoreTeam(ctx, team, state.remaining);
        const gain = credits(scored.members, scored.raw, state.remaining, multiplier * span, room);
        const quartz = quartzProgress(ctx, scored.members, scored.raw, state.remaining, multiplier * span, room);
        if (quartz > bestQuartz || quartz === bestQuartz &&
            (gain > bestScore || gain > 0 && gain === bestScore && team === state.lastTeam)) {
          best = team;
          bestScore = gain;
          bestQuartz = quartz;
        }
      }
      if (!best) break;
      const entry = {team: best, tea, runs: span};
      const added = addScheduledRuns(ctx, state, entry, deadline);
      if (added < 0) return null;
      if (!added) break;
      tail.push({...entry, runs: added});
    }
    return tail;
  }

  function joinExistingBlocks(schedule, tail) {
    const joined = [...schedule];
    for (const entry of tail) {
      const index = joined.findLastIndex((block) => block.team === entry.team && block.tea === entry.tea);
      if (index < 0) joined.push(entry);
      else joined[index] = {...joined[index], runs: joined[index].runs + entry.runs};
    }
    return joined;
  }

  function savedSchedule(ctx, baseline, deadline) {
    if (baseline.steps.length > ctx.memory.rotationRows) return;
    const teams = new Map();
    const schedule = [];
    for (const row of baseline.steps) {
      if (!row.runs) continue;
      if (Date.now() >= deadline) return;
      const key = `${row.formationIndex}:${formationKey(row)}`;
      if (!teams.has(key)) {
        if (teams.size >= ctx.memory.rotationTeams) return;
        teams.set(key, loadSavedFormation(ctx, row));
      }
      const team = teams.get(key);
      if (!team) return;
      schedule.push({team, tea: row.tea, runs: row.runs});
    }
    return {teams: [...teams.values()], schedule};
  }

  function lanternCap(ctx, i, rank) {
    const person = ctx.people[i];
    const canExceed = ctx.quotas[i] || ctx.countGoals?.[i];
    return Math.max(ctx.normalRooms[i], canExceed ? threshold(person, rank) - person.points : 0);
  }

  function replayFormationOrder(ctx, blocks, events, deadline, plannedFeeds) {
    const state = newScheduleState(ctx);
    const ranks = ctx.people.map((person) => person.maxRank);
    const caps = ctx.normalRooms ? ranks.map((rank, i) => lanternCap(ctx, i, rank)) : [...ctx.initial];
    const pending = new Map();
    for (const {id, level, source} of plannedFeeds ?? []) {
      const i = ctx.personById.get(id);
      if (!pending.has(i)) pending.set(i, []);
      pending.get(i).push({id, level, source});
    }
    const feeds = [];
    const filling = new Map();
    const milestones = new Map();
    function updateFeeds() {
      for (const [i, queue] of pending) {
        const person = ctx.people[i];
        const progress = gained(ctx, state.remaining, i);
        const gap = threshold(person, ranks[i]) - person.points;
        if (filling.has(i) && progress >= gap) {
          if (ctx.countGoals) filling.get(i).filledAfter = state.runs;
          filling.delete(i);
        }
        if (queue.length && progress >= gap && state.runs < ctx.maxRuns) {
          const feed = {...queue.shift(), afterRun: state.runs};
          ranks[i] = feed.level;
          caps[i] = lanternCap(ctx, i, feed.level);
          filling.set(i, feed);
          feeds.push(feed);
        }
        if (queue.length || filling.has(i)) milestones.set(i, threshold(person, ranks[i]) - person.points);
        else { milestones.delete(i); pending.delete(i); }
      }
    }
    let nextEvent = 0;
    function checkEvents() {
      while (events[nextEvent]?.run === state.runs) {
        const {i, level, feed, reached} = events[nextEvent++];
        const person = ctx.people[i];
        const points = person.points + gained(ctx, state.remaining, i);
        if (feed) {
          if (level !== ranks[i] + 1 || points < threshold(person, ranks[i])) return false;
          ranks[i] = level;
          caps[i] = lanternCap(ctx, i, level);
        } else if ((points >= threshold(person, level)) !== reached) return false;
      }
      return true;
    }
    for (const {key, entries} of blocks) {
      for (const entry of entries) {
        let left = entry.runs;
        while (left > 0) {
          if (!checkEvents()) return null;
          if (plannedFeeds) updateFeeds();
          const runs = Math.min(left, (events[nextEvent]?.run ?? Infinity) - state.runs);
          const start = state.steps.length;
          const added = addScheduledRuns(ctx, state, {...entry, runs}, deadline, caps, plannedFeeds ? milestones : undefined);
          if (added <= 0 || (!plannedFeeds && added !== runs)) return null;
          for (let i = start; i < state.steps.length; i++) {
            const row = state.steps[i];
            if (row.cost !== entry.cost || formationKey(row) !== key) return null;
          }
          left -= added;
        }
      }
    }
    if (plannedFeeds) {
      updateFeeds();
      return {...state, feeds, ranks, lanternPlan: summarizeLanternPlan(ctx, state.remaining, feeds, feeds.length - filling.size)};
    }
    return checkEvents() && nextEvent === events.length ? state : null;
  }

  function groupAdjacentFormations(blocks) {
    const grouped = [];
    for (const block of blocks) {
      const last = grouped.at(-1);
      if (last?.key === block.key) last.entries.push(...block.entries);
      else grouped.push({key: block.key, entries: [...block.entries]});
    }
    return grouped;
  }

  function groupRepeatedFormations(ctx, chosen) {
    if (chosen.steps.length < 3 || chosen.steps.length > ctx.memory.rotationRows) return chosen.steps;
    const rows = chosen.steps.filter((row) => row.runs);
    const keys = rows.map(formationKey);
    const distinct = new Set(keys).size;
    const blocksBefore = keys.filter((key, i) => key !== keys[i - 1]).length;
    if (blocksBefore <= distinct) return chosen.steps;

    const deadline = Date.now() + 500;
    const saved = savedSchedule(ctx, chosen, deadline);
    if (!saved) return chosen.steps;
    const entries = rows.map((row, i) =>
      ({key: keys[i], entries: [{...saved.schedule[i], cost: row.cost}]}));
    const events = (chosen.feeds ?? []).flatMap(({afterRun, filledAfter, id, level}) => {
      const i = ctx.personById.get(id);
      const feed = {run: afterRun, i, level, feed: true};
      return filledAfter == null ? [feed] : [feed,
        {run: filledAfter - 1, i, level, reached: false}, {run: filledAfter, i, level, reached: true}];
    }).sort((a, b) => a.run - b.run);
    const replayContext = {...ctx, maxRuns: chosen.runs};
    const teaRuns = sum(saved.schedule.map((entry) => entry.tea ? entry.runs : 0));
    let blocks = groupAdjacentFormations(entries);
    let steps = chosen.steps;
    let attempts = 0;
    const maxAttempts = 128;
    while (blocks.length > distinct && attempts < maxAttempts && Date.now() < deadline) {
      const positions = new Map();
      blocks.forEach(({key}, i) => {
        if (!positions.has(key)) positions.set(key, []);
        positions.get(key).push(i);
      });
      let improvement = false;
      for (const indices of positions.values()) {
        if (indices.length < 2) continue;
        // Try the whole group first, then individual pairs when a milestone blocks it.
        const groups = indices.length === 2 ? [indices] : [indices, ...indices.slice(1).map((index, i) => [indices[i], index])];
        for (const group of groups) {
          const selected = new Set(group);
          const moved = group.map((i) => blocks[i]);
          for (const anchor of [group[0], group.at(-1)]) {
            if (++attempts > maxAttempts || Date.now() >= deadline) return steps;
            const candidate = groupAdjacentFormations(blocks.flatMap((block, i) =>
              i === anchor ? moved : selected.has(i) ? [] : [block]));
            if (candidate.length >= blocks.length) continue;
            const replay = replayFormationOrder(replayContext, candidate, events, deadline);
            if (!replay || replay.runs !== chosen.runs || replay.total !== chosen.total || ctx.config.teaCount - replay.tea !== teaRuns ||
                replay.remaining.some((n, i) => n !== chosen.remaining[i])) continue;
            blocks = candidate;
            steps = replay.steps;
            improvement = true;
            break;
          }
          if (improvement) break;
        }
        if (improvement) break;
      }
      if (!improvement) break;
    }
    return steps;
  }

  function* formationOrders(groups) {
    if (groups.length <= 1) {
      yield groups;
      return;
    }
    for (const group of groups) {
      for (const rest of formationOrders(groups.filter((other) => other !== group))) yield [group, ...rest];
    }
  }

  function forceGroupFormations(ctx, chosen) {
    const rows = chosen.steps.filter((row) => row.runs);
    const keys = rows.map(formationKey);
    const distinct = new Set(keys).size;
    if (countSwitches(rows) <= Math.max(0, distinct - 1)) return {status: 'alreadyGrouped'};

    const deadline = Date.now() + 600;
    const saved = savedSchedule(ctx, chosen, deadline);
    if (!saved) return {status: 'unavailable'};
    const groups = new Map();
    rows.forEach((row, i) => {
      const key = keys[i];
      if (!groups.has(key)) groups.set(key, {key, entries: []});
      groups.get(key).entries.push({...saved.schedule[i], cost: row.cost});
      groups.get(key).last = i;
    });
    const blocks = [...groups.values()];
    const orders = [
      blocks, [...blocks].reverse(), [...blocks].sort((a, b) => a.last - b.last),
    ];
    const replayContext = {...ctx, maxRuns: chosen.runs};
    const visited = new Set();
    let best = null;
    let bestScore = null;
    function evaluate(order) {
      const key = JSON.stringify(order.map((block) => block.key));
      if (visited.has(key)) return;
      visited.add(key);
      const candidate = replayFormationOrder(replayContext, order, [], deadline, chosen.feeds);
      if (!candidate || candidate.runs !== chosen.runs) return;
      const lantern = candidate.lanternPlan;
      let missedGoals = 0;
      let goalGap = 0;
      let lost = 0;
      candidate.remaining.forEach((remaining, i) => {
        const gain = gained(ctx, candidate.remaining, i);
        const goal = Math.max(ctx.config.mode === 'all' ? ctx.targets[i] : 0, ctx.required?.[i] ?? 0);
        if (gain < goal) missedGoals++;
        goalGap += Math.max(0, goal - gain);
        lost += Math.max(0, remaining - chosen.remaining[i]);
      });
      const score = [Number(lantern?.complete ?? true), -Math.max(0, (lantern?.target ?? 0) - (lantern?.filled ?? 0)),
        -missedGoals, -goalGap, -(lantern?.targetGap ?? 0), planQuartz(ctx, candidate.remaining), -lost, candidate.total];
      const difference = bestScore ? score.findIndex((value, i) => value !== bestScore[i]) : -1;
      if (!bestScore || (difference >= 0 && score[difference] > bestScore[difference])) {
        best = candidate;
        bestScore = score;
      }
    }
    for (const order of orders) evaluate(order);
    if (blocks.length <= 5) {
      for (const order of formationOrders(blocks)) {
        if (Date.now() >= deadline) break;
        evaluate(order);
      }
    } else {
      for (let i = 1; i < Math.min(blocks.length, 16) && Date.now() < deadline; i++) {
        evaluate([...blocks.slice(i), ...blocks.slice(0, i)]);
      }
    }
    if (!best) return {status: 'unavailable'};
    const losses = ctx.people.flatMap(({id, points, growth}, i) => {
      const lost = best.remaining[i] - chosen.remaining[i];
      if (lost <= 0) return [];
      const before = points + gained(ctx, chosen.remaining, i);
      const after = before - lost;
      const levels = growth.slice(0, 15).flatMap((mark, j) => mark > after && mark <= before ? [j + 1] : []);
      return [{id, lost, levels}];
    });
    return {status: 'grouped', candidate: {...chosen, ...best}, losses};
  }

  function replaySwap(ctx, saved, state, start, replacements, deadline) {
    const teams = [...saved.teams];
    for (let i = start; i < saved.schedule.length && state.runs < ctx.maxRuns; i++) {
      if (Date.now() >= deadline) return null;
      const entry = saved.schedule[i];
      const members = replacements.get(i);
      let {team} = entry;
      if (members) {
        const local = {...ctx, ...ctx.templates[team.formationIndex]};
        const room = planningRoom(ctx, state.remaining);
        const tea = entry.tea && state.tea > 0;
        const span = Math.min(entry.runs, ctx.maxRuns - state.runs, tea ? state.tea : Infinity);
        team = optimizeGear(local, members, automaticGrandSlots(local, members), state.remaining, room,
          span * (tea ? ctx.config.multiplier : 1), false);
        if (!team) return null;
        teams.push(team);
      }
      if (addScheduledRuns(ctx, state, {...entry, team}, deadline) < 0) return null;
    }
    if (!repairSchedule(ctx, state, teams, deadline)) return null;
    const {steps, runs, total, remaining} = state;
    const stalled = runs < ctx.maxRuns && planningRoom(ctx, remaining).some(Boolean);
    return {steps, runs, total, remaining, stalled};
  }

  function improveRotation(ctx, result, compare, reachedBound, deadline, report) {
    for (let pass = 0; pass < 5 && !reachedBound(result); pass++) {
      const saved = savedSchedule(ctx, {...result, steps: mergeRows(result.steps)}, deadline);
      if (!saved || saved.schedule.length < 2) break;
      const prefix = newScheduleState(ctx);
      // Prefixes share the replayed rows and keep their own progress at each boundary.
      const prefixes = [{...prefix, stepCount: 0}];
      const ordered = saved.schedule.map(({team}, index) => {
        const template = ctx.templates[team.formationIndex];
        const open = template.slots.filter((slot) => !slot.servant && team.members[slot.index] != null);
        return {team, index, open, template};
      }).filter(({open}) => open.length).sort((a, b) => a.team.cost - b.team.cost);
      let best = result;
      // Try pairs with the greatest difference in used COST first.
      for (let i = 0; i < ordered.length - 1; i++) {
        for (let j = ordered.length - 1; j > i; j--) {
          if (Date.now() >= deadline) return best;
          report?.(best);
          const [first, second] = ordered[i].index < ordered[j].index ? [ordered[i], ordered[j]] : [ordered[j], ordered[i]];
          if (first.team === second.team) continue;
          for (const a of first.open) for (const b of second.open) {
            if (Date.now() >= deadline) return best;
            const left = first.team.members[a.index];
            const right = second.team.members[b.index];
            if (left === right ||
                first.team.members.some((m, idx) => idx !== a.index && m != null && ctx.people[m].identity === ctx.people[right].identity) ||
                second.team.members.some((m, idx) => idx !== b.index && m != null && ctx.people[m].identity === ctx.people[left].identity) ||
                !first.template.eligible[right] || !second.template.eligible[left]) continue;
            const firstMembers = [...first.team.members];
            const secondMembers = [...second.team.members];
            firstMembers[a.index] = right;
            secondMembers[b.index] = left;
            while (prefixes.length <= first.index) {
              if (addScheduledRuns(ctx, prefix, saved.schedule[prefixes.length - 1], deadline) < 0) return best;
              prefixes.push({...prefix, stepCount: prefix.steps.length});
            }
            const {stepCount, ...snapshot} = prefixes[first.index];
            const state = {...snapshot, steps: prefix.steps.slice(0, stepCount)};
            const replacements = new Map([[first.index, firstMembers], [second.index, secondMembers]]);
            const candidate = replaySwap(ctx, saved, state, first.index, replacements, deadline);
            if (candidate && compare(candidate, best) > 0) {
              best = candidate;
              if (reachedBound(best)) return best;
            }
          }
        }
      }
      if (best === result) break;
      result = best;
    }
    return result;
  }

  function planWithBlocks(ctx, teams, switchWeight, deadline, prefix, report) {
    const state = prefix ? {...prefix, steps: [...prefix.steps], remaining: [...prefix.remaining]} : newScheduleState(ctx);
    while (state.runs < ctx.maxRuns) {
      if (Date.now() >= deadline) return null;
      report?.();
      const room = planningRoom(ctx, state.remaining);
      if (!room.some(Boolean)) break;
      const tea = state.tea > 0 && ctx.config.multiplier > 1;
      const multiplier = tea ? ctx.config.multiplier : 1;
      // Rank formations by a useful block rather than the remaining allowance.
      // Applying it still respects the cap, so the same policy can be retried under tighter limits.
      const horizon = Math.min(tea ? state.tea : Infinity, ctx.config.mode === 'runs' ? ctx.maxRuns - state.runs : Infinity);
      let best;
      for (const template of teams) {
        const team = scoreTeam(ctx, template, state.remaining);
        const spans = new Set();
        team.members.forEach((member, i) => {
          if (member == null || !room[member] || !team.raw[i]) return;
          const perRun = team.raw[i] * multiplier;
          spans.add(Math.min(horizon, Math.ceil(room[member] / perRun)));
          const reward = runsToQuartz(ctx, member, state.remaining, room[member], perRun);
          if (reward < horizon) spans.add(reward);
        });
        for (const span of spans) {
          const gain = credits(team.members, team.raw, state.remaining, span * multiplier, room);
          const cost = template === state.lastTeam ? 0 : switchWeight;
          const quartz = quartzProgress(ctx, team.members, team.raw, state.remaining, span * multiplier, room) / (span + cost);
          const score = gain / (span + cost);
          if (!best || (quartz - best.quartz || score - best.score || gain - best.gain) > 0) {
            best = {team: template, runs: span, tea, quartz, score, gain};
          }
        }
      }
      if (!best) break;
      const applied = addScheduledRuns(ctx, state, best, deadline);
      if (applied < 0) return null;
      if (!applied) break;
    }
    return state;
  }

  function refineDurations(ctx, best, pool, deadline, report) {
    // Each team's gains are additive when no tea or new Bond 15 bonuses can change them.
    const teams = [...pool.values()];
    const indices = new Map([...pool.keys()].map((key, i) => [key, i]));
    const rates = teams.map((entry) => {
      const team = scoreTeam(ctx, entry, ctx.initial);
      return team.members.flatMap((member, i) => member != null && ctx.targets[member] && team.raw[i]
        ? [[member, team.raw[i]]] : []);
    });
    let counts = teams.map(() => 0);
    const order = new Set();
    for (const row of mergeRows(best.steps)) {
      const i = indices.get(`${row.formationIndex}:${formationKey(row)}`);
      if (i === undefined) return best;
      order.add(i);
      counts[i] += row.runs;
    }
    for (const i of teams.keys()) order.add(i);

    function balance(candidate) {
      const gaps = [...ctx.targets];
      rates.forEach((entries, i) => {
        if (candidate[i]) for (const [member, rate] of entries) gaps[member] -= candidate[i] * rate;
      });
      return gaps;
    }
    function trim(candidate, gaps) {
      for (const i of order) {
        if (!candidate[i]) continue;
        const removable = Math.min(candidate[i], ...rates[i].map(([member, rate]) => Math.floor(-gaps[member] / rate)));
        if (removable <= 0) continue;
        candidate[i] -= removable;
        for (const [member, rate] of rates[i]) gaps[member] += removable * rate;
      }
    }
    function fill(candidate, gaps, maxBlock, limit) {
      let runs = sum(candidate);
      while (gaps.some((gap) => gap > 0)) {
        if (runs >= limit || Date.now() >= deadline) return false;
        let next;
        for (const [i, entries] of rates.entries()) {
          const spans = new Set(entries.flatMap(([member, rate]) => gaps[member] > 0
            ? [Math.min(maxBlock, limit - runs, Math.ceil(gaps[member] / rate))] : []));
          for (const span of spans) {
            const gain = sum(entries.map(([member, rate]) => Math.min(Math.max(gaps[member], 0), rate * span)));
            const score = gain / span;
            if (!next || score > next.score || score === next.score && gain > next.gain) next = {i, span, score, gain};
          }
        }
        if (!next) return false;
        candidate[next.i] += next.span;
        runs += next.span;
        for (const [member, rate] of rates[next.i]) gaps[member] -= next.span * rate;
      }
      return true;
    }

    const initialGaps = balance(counts);
    const wasComplete = !initialGaps.some((gap) => gap > 0);
    const covered = new Set(rates.flatMap((entries) => entries.map(([member]) => member)));
    if (initialGaps.some((gap, i) => gap > 0 && !covered.has(i))) return best;
    let feasible = wasComplete;
    if (feasible) trim(counts, initialGaps);
    let seed = 123456789;
    const sample = (size) => {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
      return Math.floor(seed * size / 4294967296);
    };
    if (!counts.some(Boolean)) return best;
    for (let attempt = 0; attempt < 300 && Date.now() < deadline; attempt++) {
      report();
      const candidate = [...counts];
      const active = counts.flatMap((n, i) => n ? [i] : []);
      const changes = attempt % 5 === 0 ? Math.min(active.length, 2 + sample(8)) : 1 + sample(4);
      for (let j = 0; j < changes; j++) {
        const i = active[sample(active.length)];
        candidate[i] = Math.max(0, candidate[i] - 1 - sample(1 + Math.ceil(candidate[i] * 0.8)));
      }
      const gaps = balance(candidate);
      if (!fill(candidate, gaps, [Infinity, 4, 10, 25][attempt % 4], feasible ? sum(counts) : ctx.maxRuns)) continue;
      trim(candidate, gaps);
      if (!feasible || sum(candidate) < sum(counts)) {
        counts = candidate;
        feasible = true;
      }
    }
    if (!feasible || wasComplete && sum(counts) >= best.runs) return best;
    const schedule = [...order].flatMap((i) => counts[i] ? [{team: teams[i], runs: counts[i], tea: false}] : []);
    const checked = replaySchedule(ctx, schedule, Date.now() + 500);
    if (!checked || !completed(ctx, checked) || wasComplete && (checked.runs >= best.runs || checked.total < best.total)) return best;
    const {steps, runs, total, remaining, stalled} = checked;
    return {steps, runs, total, remaining, stalled};
  }

  function searchRotations(ctx, best, compare, reachedBound, progress) {
    const start = Date.now();
    const staticRates = ctx.config.mode === 'all' && (!ctx.config.teaCount || ctx.config.multiplier === 1) &&
      ctx.people.every(({bond15Gap}, i) => ctx.targets[i] <= ctx.initial[i] && (bond15Gap <= 0 || bond15Gap > ctx.initial[i]));
    const deadline = start + 12000;
    const budget = staticRates ? 15000 : 12000;
    const teams = new Map();
    let lastUpdate = -Infinity;
    let lastPhase;
    function report(phase, choice = best) {
      const now = Date.now();
      if (phase === lastPhase && now - lastUpdate < 125) return;
      lastUpdate = now;
      lastPhase = phase;
      progress?.({rotationSearch: phase, searchProgress: Math.min(1, (now - start) / budget), runs: choice.runs, total: choice.total});
    }
    function remember(candidate, stopAt = deadline) {
      for (const row of mergeRows(candidate.steps)) {
        if (teams.size >= ctx.memory.rotationTeams || Date.now() >= stopAt) break;
        const key = `${row.formationIndex}:${formationKey(row)}`;
        if (!teams.has(key)) {
          const team = loadSavedFormation(ctx, row);
          if (team) teams.set(key, team);
        }
      }
    }
    function accept(candidate) {
      if (!candidate || compare(candidate, best) <= 0) return;
      const {steps, runs, total, remaining, segmentLimitReached} = candidate;
      const stalled = runs < ctx.maxRuns && planningRoom(ctx, remaining).some(Boolean);
      best = {steps, runs, total, remaining, stalled, segmentLimitReached};
    }

    if (ctx.config.mode === 'runs' && ctx.people.length <= 12 && ctx.templates.some((t) =>
      t.slots.filter((s) => !s.servant && !s.support).length <= 2 && t.eligible.filter(Boolean).length - t.locked.size <= 7 &&
      t.ownGroups.length + t.estimateGear.support.length <= 6)) {
      const pairDeadline = Math.min(deadline, Date.now() + 950);
      for (const block of new Set([1, Math.min(ctx.maxRuns, 16)])) {
        const pairs = greedy({...ctx, comparePairs: true}, null, {block, keep: 1, deadline: pairDeadline});
        if (!pairs) break;
        accept(pairs);
        if (reachedBound(best)) return best;
        remember(pairs);
      }
    }
    if (ctx.templates.length > 1) {
      report('seeds');
      const legacyDeadline = start + 1200;
      for (const block of [5, 20]) {
        accept(greedy(ctx, null, {block, keep: 1, deadline: legacyDeadline}));
        if (reachedBound(best)) return best;
      }
    }
    remember(best);
    if (best.steps.length > 1) {
      report('swaps');
      best = improveRotation(ctx, best, compare, reachedBound, Math.min(deadline, Date.now() + 3000), (choice) => report('swaps', choice));
      if (reachedBound(best)) return best;
      remember(best);
    }

    const seedDeadline = Math.min(deadline, Date.now() + 3600);
    for (const [block, keep, focus] of [
      [5, 1, null], [16, 0.98, 'gap'], [8, 1, 'expensive'], [32, 0.96, null],
      [3, 1, 'gap'], [55, 0.98, 'expensive'],
    ]) {
      report('seeds');
      const candidateDeadline = Math.min(seedDeadline, Date.now() + 950);
      if (Date.now() >= candidateDeadline) break;
      const candidate = greedy(ctx, () => report('seeds'), {block, keep, focus, deadline: candidateDeadline});
      if (!candidate) continue;
      accept(candidate);
      if (reachedBound(best)) return best;
      remember(candidate);
    }

    const reorderedDeadline = Math.min(deadline, Date.now() + 2000);
    const savedRuns = best.runs;
    const saved = savedSchedule(ctx, {...best, steps: mergeRows(best.steps)}, reorderedDeadline);
    const pool = [...teams.values()];
    if (saved && pool.length > 1) {
      for (const [fraction, switchWeight, availableTeams] of [
        [0, 0, saved.teams], [0.5, 0, pool], [0, 2, pool], [0.8, 0, pool], [0, 6, saved.teams],
      ]) {
        if (Date.now() >= reorderedDeadline) break;
        report('reorder');
        const attemptDeadline = Math.min(reorderedDeadline, Date.now() + 550);
        const prefixRuns = Math.floor(savedRuns * fraction);
        const prefix = prefixRuns ? replaySchedule(ctx, saved.schedule, attemptDeadline, prefixRuns) : undefined;
        if (prefixRuns && !prefix) continue;
        accept(planWithBlocks(ctx, availableTeams, switchWeight, attemptDeadline, prefix, () => report('reorder')));
        if (reachedBound(best)) return best;
      }
    }
    if (best.steps.length > 1 && Date.now() < deadline) {
      report('swaps');
      best = improveRotation(ctx, best, compare, reachedBound, deadline, (choice) => report('swaps', choice));
    }
    if (staticRates && best.steps.length > 1 && !reachedBound(best)) {
      report('durations');
      const end = Math.min(start + budget, Date.now() + 3000);
      remember(best, end);
      best = refineDurations(ctx, best, teams, end, () => report('durations'));
    }
    return best;
  }

  function searchBlockPlans(ctx, saved, baselineRuns, accept, deadline) {
    const prefixStates = new Map();
    const policies = [
      [0, 10], [0, 22], [0.5, 10], [0.75, 12], [0.9, 18], [0, 14], [0.95, 24],
      [0.35, 7], [0.65, 18], [0.82, 24], [0, 3], [0, 16], [0, 20], [0, 18], [0, 6], [0, 28],
    ];
    for (const [fraction, weight] of policies) {
      if (Date.now() >= deadline) break;
      const runs = Math.floor(fraction * baselineRuns);
      if (runs && !prefixStates.has(runs)) {
        const state = replaySchedule(ctx, saved.schedule, deadline, runs);
        if (!state) break;
        prefixStates.set(runs, state);
      }
      const candidate = planWithBlocks(ctx, saved.teams, weight, deadline, prefixStates.get(runs));
      if (!candidate) break;
      accept(candidate);
    }
  }

  function simplifySchedule(ctx, originalSchedule, teams, accept, deadline) {
    let schedule = originalSchedule;
    for (let pass = 0; pass < 25 && Date.now() < deadline; pass++) {
      const blocks = [];
      for (const [index, entry] of schedule.entries()) {
        const last = blocks.at(-1);
        if (last?.team === entry.team) {
          last.end++;
          last.runs += entry.runs;
        } else {
          blocks.push({team: entry.team, start: index, end: index + 1, runs: entry.runs});
        }
      }
      let next;
      const byLength = blocks.map((block, index) => ({block, index})).sort((a, b) => a.block.runs - b.block.runs);
      for (const {block, index} of byLength) {
        for (const replacement of new Set([blocks[index - 1]?.team, blocks[index + 1]?.team])) {
          if (!replacement) continue;
          const candidate = schedule.map((entry, i) => i >= block.start && i < block.end ? {...entry, team: replacement} : entry);
          const replay = replaySchedule(ctx, candidate, deadline);
          if (!replay) return;
          const tail = repairSchedule(ctx, replay, teams, deadline);
          if (!tail) return;
          if (accept(replay)) next = [...candidate, ...tail];
          if (tail.length && completed(ctx, replay)) {
            const joined = joinExistingBlocks(candidate, tail);
            const compact = replaySchedule(ctx, joined, deadline);
            if (!compact) return;
            if (accept(compact)) next = joined;
          }
        }
      }
      if (!next) return;
      schedule = next;
    }
  }

  function exactFewestSwitches(ctx, deadline) {
    if (ctx.maxRuns > 20) return null;
    let work = 0;
    let interrupted = false;
    const memo = new Map();
    const memoLimit = Math.floor(ctx.memory.memoCells / (ctx.people.length + 32));
    const stop = () => interrupted ||= memo.size >= memoLimit || ++work > 120000 || Date.now() >= deadline;
    const teams = enumerateTeams(ctx, stop, true);
    if (!teams || stop()) return null;
    function search(remaining, left, tea, previous) {
      if (stop()) return null;
      if (completed(ctx, {remaining})) return {switches: 0, runs: 0, move: null};
      if (!left) return null;
      const key = `${left}|${tea}|${previous}|${remaining}`;
      if (memo.has(key)) return memo.get(key);
      let best = null;
      for (const entry of teams) {
        if (stop()) return null;
        const team = scoreTeam(ctx, entry, remaining);
        for (const useTea of tea > 0 && ctx.config.multiplier > 1 ? [false, true] : [false]) {
          const multiplier = useTea ? ctx.config.multiplier : 1;
          const played = play(ctx, team, remaining, multiplier, 1);
          if (!played.gains.length) continue;
          const row = rowFor(ctx, team, played, remaining, 1, useTea);
          const formation = formationKey(row);
          const addedSwitch = previous && previous !== formation ? 1 : 0;
          if (best && addedSwitch > best.switches) continue;
          const rest = search(played.next, left - 1, tea - Number(useTea), formation);
          if (interrupted) return null;
          if (!rest) continue;
          const switches = addedSwitch + rest.switches;
          const runs = 1 + rest.runs;
          if (!best || switches < best.switches || switches === best.switches && runs < best.runs) {
            best = {switches, runs, move: {row, played, rest}};
          }
        }
      }
      memo.set(key, best);
      return best;
    }
    const optimal = search(ctx.initial, ctx.maxRuns, Math.min(ctx.maxRuns, ctx.config.teaCount), '');
    if (interrupted) return null;
    if (!optimal) return {candidate: null};
    const steps = [];
    let remaining = ctx.initial;
    let total = 0;
    for (let move = optimal.move; move; move = move.rest.move) {
      steps.push(move.row);
      remaining = move.played.next;
      total += sum(move.played.gains.map(([, gain]) => gain));
    }
    return {candidate: {steps, remaining, total, runs: optimal.runs, stalled: false}};
  }

  function fewerSwitches(ctx, baseline, extraRuns, progress) {
    const all = ctx.config.mode === 'all';
    const ceiling = Math.min(ctx.hardRunLimit, Number.MAX_SAFE_INTEGER, baseline.runs + extraRuns);
    const rotation = {...ctx, maxRuns: ceiling, optimizeQuartz: false, config: {...ctx.config, mode: 'all'},
      rotationGoals: all ? ctx.targets : ctx.initial.map((_, i) => gained(ctx, baseline.remaining, i))};
    const baselineSwitches = countSwitches(baseline.steps);
    const baselineComplete = completed(rotation, baseline);
    const goalUnavailable = rotation.rotationGoals.some((target, i) => target > ctx.initial[i]);
    const search = {extraRuns, ceiling, baselineSwitches, goalUnavailable, provenSwitches: baselineComplete && baselineSwitches === 0, alternative: null};
    if (goalUnavailable || baselineComplete && baselineSwitches === 0) return search;
    progress?.({reducingSwitches: true});
    const deadline = Date.now() + 6000;
    function accept(candidate) {
      if (candidate.runs > ceiling || !completed(rotation, candidate)) return false;
      const steps = alignFormations(rotation, candidate.steps);
      const switches = countSwitches(steps);
      const previous = search.alternative;
      if (baselineComplete && switches >= baselineSwitches || previous && (switches > previous.switches ||
          switches === previous.switches && candidate.runs >= previous.runs)) return false;
      const {runs, total, remaining, stalled} = candidate;
      search.alternative = {steps, runs, total, remaining, stalled, switches};
      return true;
    }
    const exact = ctx.config.exact ? exactFewestSwitches(rotation, Date.now() + 1200) : null;
    if (exact) {
      if (exact.candidate) accept(exact.candidate);
      // Dynamic CE removal can change the displayed identity of equivalent outcomes.
      const noAutomaticGear = ctx.templates.every((template) => template.ownGroups.length === 0 &&
        (template.supportIndex < 0 || ctx.supportGroups.length === 0));
      if (noAutomaticGear || search.alternative?.switches === 0) {
        search.provenSwitches = Boolean(exact.candidate);
        return search;
      }
    }
    const saved = savedSchedule(rotation, baseline, deadline);
    if (saved && baseline.runs < ceiling && baselineSwitches >= 2) {
      searchBlockPlans(rotation, saved, baseline.runs, accept, Math.min(deadline, Date.now() + 3500));
    }
    if (search.alternative?.switches !== 0) {
      const polish = search.alternative ? savedSchedule(rotation, search.alternative, deadline) ?? saved : saved;
      if (polish) simplifySchedule(rotation, polish.schedule, polish.teams, accept, Math.min(deadline, Date.now() + 3100));
    }
    const options = [[2, 0.99], [5, 0.97], [12, 0.94], [30, 0.92], [80, 0.90], [180, 0.89]];
    for (const [block, keep] of options) {
      if (search.alternative?.switches === 0) break;
      const candidate = greedy(rotation, null, {block, keep, deadline});
      if (!candidate) break;
      accept(candidate);
    }
    search.provenSwitches = search.alternative?.switches === 0;
    return search;
  }

  function enumerateTeams(ctx, stop, preserveFormation = false, fillOnly = false) {
    const teams = [];
    for (const template of ctx.templates) {
      const candidates = enumerateTemplate({...ctx, ...template}, stop, preserveFormation, ctx.memory.teams - teams.length, fillOnly);
      if (!candidates || stop()) return null;
      for (const candidate of candidates) teams.push(candidate);
    }
    return teams;
  }

  function enumerateTemplate(ctx, stopSearch, preserveFormation, limit, fillOnly = false) {
    const team = ctx.slots.map((s) => ctx.personById.get(s.servant) ?? null);
    const roster = ctx.people.flatMap((person, i) => ctx.eligible[i] && !ctx.locked.has(person.id) ? [i] : []);
    const open = ctx.slots.filter((s) => !s.support && !s.servant).map((s) => s.index);
    if (roster.length > (!preserveFormation && open.length <= 2 ? 12 : 7) || ctx.slots.length > 6) return null;
    // Exact score search may canonicalize interchangeable positions. Switch
    // minimization must retain distinct placements, even with identical gains.
    const previousSlot = new Map();
    const last = new Map();
    if (!preserveFormation) for (const pos of open) {
      if (ctx.slots[pos].lock) continue;
      const group = [!!ctx.config.frontBonus && pos < 3, !!grandAllowed(ctx, pos)].join(',');
      if (last.has(group)) previousSlot.set(pos, last.get(group));
      last.set(group, pos);
    }
    const used = new Set(ctx.lockedIdentities);
    const results = new Map();
    const stop = () => results.size >= limit || stopSearch();
    function outfits(grand, profiles) {
      if (stop()) return;
      const active = fillOnly ? null : team.map((member) => member != null && ctx.initial[member] > 0);
      const {gear, base, cost} = buildLoadout(ctx, profiles, grand, active);
      function equip(i, state) {
        if (stop() || state.cost > ctx.config.maxCost) return;
        if (i === gear.length) {
          const cards = matchGear(state.choices);
          if (!cards) return;
          const candidate = concreteTeam(ctx, [...team], profiles, gear, state, cards);
          const gains = team.flatMap((member, p) => member == null ? [] :
            [`${member}:${ctx.config.frontBonus && p < 3 ? 1 : 0}:${candidate.rates[p]}:${candidate.flats[p]}`]).sort().join(';');
          const key = preserveFormation ? JSON.stringify([team, profiles.map((p) => p?.form), candidate.grand,
            cards.map((card) => card && ceKey(card))]) : gains;
          const previous = results.get(key);
          if (!previous || compareFill(candidate, previous) > 0) results.set(key, candidate);
          return;
        }
        for (const ce of gear[i].options) {
          if (state.cost + (ce?.cost ?? 0) <= ctx.config.maxCost) equip(i + 1, nextGear(state, ce));
          if (stop()) return;
        }
      }
      equip(0, {cost, choices: [], rates: base.map((v) => v[0]), flats: base.map((v) => v[1])});
    }
    function crowns(i, grand, count) {
      if (stop()) return;
      if (i === team.length) {
        for (const profiles of teamProfiles(ctx, team)) {
          outfits(grand, profiles);
          if (stop()) return;
        }
        return;
      }
      const slot = ctx.slots[i];
      const index = team[i];
      const eligible = grandAllowed(ctx, i);
      if (slot.grand) {
        crowns(i + 1, new Set([...grand, i]), count);
      } else {
        crowns(i + 1, grand, count);
        if (eligible && !slot.servant && index != null && ctx.people[index].grand && count < ctx.grandMax) {
          crowns(i + 1, new Set([...grand, i]), count + 1);
        }
      }
    }
    function compose(i) {
      if (stop()) return;
      if (i === open.length) { crowns(0, new Set(), ctx.lockedGrandCount); return; }
      const pos = open[i];
      if (!ctx.slots[pos].lock) compose(i + 1);
      const previous = previousSlot.get(pos);
      if (previous != null && team[previous] == null) return;
      for (const index of roster) {
        const identity = ctx.people[index].identity;
        if (used.has(identity) || (previous != null && index < team[previous])) continue;
        used.add(identity);
        team[pos] = index;
        compose(i + 1);
        team[pos] = null;
        used.delete(identity);
        if (stop()) return;
      }
    }
    compose(0);
    return stop() ? null : [...results.values()];
  }

  function exact(ctx, previous) {
    const all = ctx.config.mode === 'all';
    const bound = all ? (targetRoom(ctx, previous.remaining).some(Boolean) ? ctx.maxRuns : previous.runs) : ctx.maxRuns;
    if (!ctx.initial.some(Boolean) || !Number.isFinite(bound) || bound > (all ? 45 : 24) ||
        all && ctx.targets.some((n, i) => n > ctx.initial[i])) return null;
    let work = 0;
    const start = Date.now();
    const memo = new Map();
    const memoLimit = Math.floor(ctx.memory.memoCells / (ctx.people.length + 32));
    const stop = () => memo.size >= memoLimit || ++work > 175000 || Date.now() - start > 4500;
    const teams = enumerateTeams(ctx, stop);
    if (!teams || stop()) return null;
    const end = (score) => ({score, choice: null, earning: 0, effective: 0, filledServants: 0, filledCEs: 0, cost: 0});
    function search(remaining, rounds, tea) {
      if (stop()) return null;
      if (all && !targetRoom(ctx, remaining).some(Boolean)) return end(0);
      if (rounds === 0) return end(all ? Infinity : 0);
      const key = `${rounds}:${tea}:${remaining}`;
      if (memo.has(key)) return memo.get(key);
      let best = end(all ? Infinity : 0);
      for (const candidate of teams) {
        if (stop()) return null;
        if (!candidate.members.some((i) => i != null && remaining[i] > 0)) continue;
        const team = scoreTeam(ctx, candidate, remaining);
        for (const useTea of tea && ctx.config.multiplier > 1 ? [false, true] : [false]) {
          const played = play(ctx, team, remaining, useTea ? ctx.config.multiplier : 1, 1);
          if (!played.gains.length) continue;
          const rest = search(played.next, rounds - 1, tea - Number(useTea));
          if (!rest) return null;
          const effective = sum(played.gains.map(([, gain]) => gain));
          const quartz = ctx.optimizeQuartz ? sum(played.gains.map(([id, gain]) => {
            const i = ctx.personById.get(id);
            const person = ctx.people[i];
            const start = person.points + gained(ctx, remaining, i);
            return quartzEarned(person, start, start + gain);
          })) : 0;
          const score = rest.score + (all ? 1 : ctx.optimizeQuartz ? quartz : effective);
          const quality = {earning: rest.earning + played.gains.length, effective: rest.effective + effective,
            filledServants: team.filledServants + rest.filledServants,
            filledCEs: team.filledCEs + rest.filledCEs, cost: team.cost + rest.cost};
          const tie = (all ? quality.earning - best.earning : 0) ||
            ((all || ctx.optimizeQuartz) ? quality.effective - best.effective : 0) || compareFill(quality, best);
          if ((all ? score < best.score : score > best.score) ||
              Number.isFinite(score) && score === best.score && tie > 0) {
            best = {score, choice: {team, useTea, played, rest}, ...quality};
          }
        }
      }
      memo.set(key, best);
      return best;
    }
    const solution = search(ctx.initial, bound, Math.min(ctx.config.teaCount, bound));
    if (!solution || stop()) return null;
    if (all && !Number.isFinite(solution.score)) return {noGoalWithinBudget: true};
    let remaining = ctx.initial;
    let total = 0;
    const steps = [];
    for (let path = solution.choice; path; path = path.rest.choice) {
      steps.push(rowFor(ctx, path.team, path.played, remaining, 1, path.useTea));
      total += sum(path.played.gains.map((gain) => gain[1]));
      remaining = path.played.next;
    }
    return {steps, runs: steps.length, remaining, total, stalled: false};
  }

  function mergeRows(steps, splitAfter = new Set()) {
    const result = [];
    let completedRuns = 0;
    for (const row of steps) {
      const key = JSON.stringify([row.formationIndex, row.members, row.forms, row.cards, row.grand, row.bond15, row.tea, row.fillOnly]);
      const last = result.at(-1);
      const split = splitAfter.has(completedRuns);
      completedRuns += row.runs;
      if (last?.key !== key || split) { result.push({...row, key}); continue; }
      last.runs += row.runs;
      const gains = new Map(last.gains);
      for (const [id, gain] of row.gains) gains.set(id, (gains.get(id) ?? 0) + gain);
      last.gains = [...gains];
      last.reached = [...new Set([...last.reached, ...row.reached])];
      last.reached15 = [...new Set([...last.reached15, ...row.reached15])];
    }
    return result.map(({key, ...row}) => row);
  }

  function annotateMilestones(ctx, steps) {
    const levels = [...new Set([ctx.config.level, 10, 11, 12, 13, 14, 15])].sort((a, b) => a - b);
    const points = new Map(ctx.people.map((person) => [person.id, person.points]));
    for (const step of steps) {
      step.milestones = [];
      for (const [id, gain] of step.gains) {
        const person = ctx.people[ctx.personById.get(id)];
        const before = points.get(id);
        const after = before + gain;
        points.set(id, after);
        const reached = levels.filter((level) => {
          const goal = threshold(person, level);
          return level > person.rank && before < goal && goal <= after;
        });
        if (reached.length) step.milestones.push({id, levels: reached});
      }
    }
    return steps;
  }

  function templateBounds(ctx) {
    const lockedGear = (isSupport) => ctx.slots.filter((s) => Boolean(s.support) === isSupport)
      .flatMap((s) => [s.lock, s.rewardLock].filter(Boolean));
    const equipped = [...ctx.ownGroups, ...ctx.freeGroups, ...lockedGear(false)];
    const support = [...ctx.supportGroups, ...lockedGear(true)];
    const rewardCount = ctx.quest.grand ? Math.min(ctx.grandMax, ctx.ownSlots) : 0;
    const supportSlot = ctx.slots.find((s) => s.support);
    const supportCount = supportSlot ? 1 + Number(Boolean(supportSlot.grand)) : 0;
    const frontBase = Math.floor(ctx.quest.bond * (ctx.config.frontBonus ? 1240 : 1000) / 1000);
    const maxBond15 = Math.min(ctx.ownSlots, ctx.people.filter((person, i) => ctx.eligible[i] && person.bond15Gap <= ctx.initial[i]).length);
    const fixedProfiles = new Map(ctx.slots.filter((slot) => slot.formProfile).map((slot) => [slot.servant, [slot.formProfile]]));
    const event = ctx.people.flatMap((person) => fixedProfiles.get(person.id) ?? person.profiles)
      .filter((profile) => profile.effects.length);
    const maxima = ctx.people.map((person, i) => {
      if (!ctx.eligible[i] || ctx.initial[i] === 0 || ctx.quest.noBattle || ctx.quest.bond === 0) return 0;
      const custom = (choices, kind) => Math.max(0, ...choices.map((choice) =>
        Math.max(...(fixedProfiles.get(person.id) ?? person.profiles).map((profile) =>
          sum(choice.effects.filter((e) => targetMatches(e, profile.traits)).map((e) => Math.max(0, e[kind])))))));
      const upper = (kind) => (ctx.ownSlots + rewardCount) * custom(equipped, kind) +
        supportCount * custom(support, kind) + ctx.ownSlots * custom(event, kind);
      return Math.floor(frontBase * (1000 + Math.min(ctx.cap, upper('rate') + maxBond15 * bond15Rate)) / 1000) + upper('flat');
    });
    const bestByIdentity = new Map();
    ctx.people.forEach((person, i) => {
      const prev = bestByIdentity.get(person.identity) ?? 0;
      if (maxima[i] > prev) bestByIdentity.set(person.identity, maxima[i]);
    });
    return {maxima, teamMaximum: sum([...bestByIdentity.values()].sort((a, b) => b - a).slice(0, ctx.ownSlots))};
  }

  function objectiveBounds(ctx) {
    const bounds = ctx.templates.map((template) => templateBounds({...ctx, ...template}));
    const maxima = ctx.people.map((_, i) => Math.max(...bounds.map((bound) => bound.maxima[i])));
    const teamMaximum = Math.max(...bounds.map((bound) => bound.teamMaximum));
    const {teaCount, multiplier} = ctx.config;
    if (ctx.config.mode === 'runs') {
      return {upperBound: Math.min(sum(ctx.initial), teamMaximum * (ctx.maxRuns + Math.min(teaCount, ctx.maxRuns) * (multiplier - 1)))};
    }
    if (ctx.targets.some((need, i) => need > ctx.initial[i] || (need && !maxima[i]))) return {};
    function runsFor(need, perRun) {
      if (!need) return 0;
      const unboosted = Math.ceil(need / perRun);
      return unboosted <= teaCount * multiplier ? Math.ceil(unboosted / multiplier) : unboosted - teaCount * (multiplier - 1);
    }
    return {lowerBound: Math.max(runsFor(sum(ctx.targets), teamMaximum), ...ctx.targets.map((need, i) => runsFor(need, maxima[i])))};
  }

  function referenceTeam(ctx, remaining) {
    let best = selectTeam(ctx, remaining, remaining.map(() => 0), 1, true);
    if (!ctx.config.exact) return best;
    let nodes = 0;
    const deadline = Date.now() + 500;
    for (const entry of enumerateTeams(ctx, () => ++nodes > 40000 || Date.now() >= deadline, false, true) ?? []) {
      if (Date.now() >= deadline) break;
      const team = scoreTeam(ctx, entry, remaining);
      if (!best || (sum(team.raw) - sum(best.raw) || compareFill(team, best)) > 0) best = team;
    }
    return best;
  }

  function lanternAllocation(ctx, selected, budget, strategy) {
    const countMode = ctx.config.mode === 'lanterns';
    const prioritizeBond15 = Boolean(ctx.autoLanternPace);
    const policies=ctx.config.advanced?.policy;
    const maxAdditional = ctx.people.map((p, i) => {
      const limit=policies?.get(p.id)?.limit??15;
      return ctx.eligible[i] && p.maxRank >= 10 && p.maxRank < limit && valid(threshold(p, limit))
        ? limit - p.maxRank : 0;
    });
    const manual = maxAdditional.map(() => 0);
    const personalCaps = maxAdditional.map(() => null);
    const manualGoals = maxAdditional.map(() => 0);
    const normalRooms = countMode ? ctx.people.map((person, i) => ctx.eligible[i]
      ? Math.min(person.gap, Math.max(0, (threshold(person, person.maxRank) ?? 0) - person.points)) : 0) : [...ctx.initial];
    for (const preference of selected) {
      const i = ctx.personById.get(preference.id);
      const person = ctx.people[i];
      if (!person || !ctx.eligible[i] || person.maxRank < 10 || !valid(threshold(person, preference.maxLevel))) {
        throw new Error(`${person?.name ?? `从者 ${preference.id}`}无法按指定羁绊上限规划，请检查上阵条件和已解锁等级。`);
      }
      const level = preference.maxLevel;
      personalCaps[i] = level;
      manual[i] = Math.max(0, level - person.maxRank);
      if (manual[i] > maxAdditional[i]) throw new Error(`${person.name}的指定梦火超出可用范围。`);
      const personalRoom = Math.max(0, threshold(person, Math.min(level, person.maxRank)) - person.points);
      normalRooms[i] = countMode ? Math.min(normalRooms[i], personalRoom) : personalRoom;
      if (preference.mustFinish) manualGoals[i] = Math.max(0, threshold(person, level) - person.points);
    }
    for (const [i, person] of ctx.people.entries()) {
      const target=ctx.config.advanced?.required.get(person.id);
      if(target){
        manualGoals[i]=threshold(person,target)-person.points;
        normalRooms[i]=Math.max(normalRooms[i],threshold(person,Math.min(target,person.maxRank))-person.points);
      }
      if (personalCaps[i] != null || !person.allowFixed15 || !maxAdditional[i]) continue;
      personalCaps[i] = person.maxRank+maxAdditional[i];
      manual[i] = maxAdditional[i];
    }
    const automatic = manual.map(() => 0);
    let unused = budget;
    while (unused > 0) {
      let chosen = -1;
      let highestRank = prioritizeBond15 ? -1 : 0;
      let lowest = Infinity;
      for (const [i, person] of ctx.people.entries()) {
        const preferred=policies?.get(person.id)?.rule==='prefer';
        if (personalCaps[i] != null || strategy.skip === i) continue;
        const assigned = manual[i] + automatic[i];
        if (assigned >= maxAdditional[i]) continue;
        const rank = (preferred?20:0)+(prioritizeBond15 ? person.rank : 0);
        if (rank < highestRank) continue;
        const limit = threshold(person, person.maxRank + assigned);
        const distance = Math.max(0, limit - person.points);
        const neededForGoal = ctx.config.mode === 'all' && limit - person.points < ctx.targets[i];
        const nextCap = threshold(person, person.maxRank + assigned + 1);
        const demand = ctx.config.mustFinishAuto || countMode
          ? nextCap - person.points : distance + (nextCap - limit) * 0.03;
        const affinity = strategy.template?.eligible[i] ? 2 : 1;
        const priority = prioritizeBond15 ? (nextCap - person.points) / ctx.autoLanternPace[i]
          : demand / (strategy.pace?.[i] ?? 1) / affinity / (1 + (person.locked ? strategy.locked : 0)) * (neededForGoal ? 0.01 : 1)
            / (person.maxRank + assigned === 14 ? strategy.bond15 : 1);
        if (rank > highestRank || priority < lowest ||
            ((strategy.pace || ctx.autoLanternPace) && priority === lowest && person.cost > (ctx.people[chosen]?.cost ?? -1))) {
          chosen = i; highestRank = rank; lowest = priority;
        }
      }
      if (chosen < 0) break;
      automatic[chosen]++;
      unused--;
    }
    const quotas = manual.map((count, i) => count + automatic[i]);
    const catchUp = ctx.people.map(({id}, i) => ctx.eligible[i] ? ctx.catchUpGoals.get(id)?.gap ?? 0 : 0);
    for (const [i, goal] of catchUp.entries()) normalRooms[i] = Math.max(normalRooms[i], goal);
    const initial = ctx.people.map((person, i) => quotas[i] ? Math.max(normalRooms[i], threshold(person, person.maxRank + quotas[i]) - person.points) : normalRooms[i]);
    const required = ctx.people.map((person, i) => {
      const autoGoal = ctx.config.mustFinishAuto && automatic[i] ? threshold(person, person.maxRank + quotas[i]) - person.points : 0;
      return Math.max(autoGoal, manualGoals[i], catchUp[i]);
    });
    return {...ctx, initial, manual, automatic, quotas, required, unused, normalRooms, catchUp};
  }

  function lanternCountGoals(ctx, strategy) {
    const target = ctx.config.lanternTarget;
    const capacity = sum(ctx.quotas);
    if (target > capacity) throw new Error(`目标梦火数为 ${target} 个，当前编成和梦火配置最多可安排 ${capacity} 个。`);
    const goals = [...ctx.required];
    const levels = ctx.people.map((person, i) => {
      let level = person.maxRank;
      while (level < person.maxRank + ctx.quotas[i] && threshold(person, level + 1) - person.points <= goals[i]) level++;
      return level;
    });
    let count = sum(levels.map((level, i) => level - ctx.people[i].maxRank));
    while (count < target) {
      const highestAutoRank = ctx.autoLanternPace ? ctx.people.reduce((highest, person, i) =>
        ctx.automatic[i] && levels[i] < person.maxRank + ctx.quotas[i] ? Math.max(highest, person.rank) : highest, -1) : -1;
      let chosen = -1;
      let best = Infinity;
      for (const [i, person] of ctx.people.entries()) {
        const next = levels[i] + 1;
        if (next > person.maxRank + ctx.quotas[i]) continue;
        if (ctx.automatic[i] && person.rank < highestAutoRank) continue;
        const gap = Math.max(0, threshold(person, next) - person.points - goals[i]);
        const affinity = strategy.template?.eligible[i] ? 2 : 1;
        const priority = ctx.autoLanternPace ? gap / ctx.autoLanternPace[i]
          : gap / (strategy.pace?.[i] ?? 1) / affinity / (1 + (person.locked ? strategy.locked : 0)) / (next === 15 ? strategy.bond15 : 1);
        if (priority < best ||
            ((strategy.pace || ctx.autoLanternPace) && priority === best && person.cost > (ctx.people[chosen]?.cost ?? -1))) {
          chosen = i; best = priority;
        }
      }
      if (chosen < 0) break;
      goals[chosen] = threshold(ctx.people[chosen], ++levels[chosen]) - ctx.people[chosen].points;
      count++;
    }
    return goals;
  }

  function runLanternPlan(ctx, progress, deadline, block = 0, focus, keep = 0.93, pool = []) {
    const all = ctx.config.mode === 'all';
    const adv=ctx.config.advanced;
    const minEarners=adv?.minEarners??0;
    const firstLevel=adv?.goal==='nine'?9:adv?.goal==='ten'?10:0;
    const boundary=firstLevel?Math.ceil(ctx.maxRuns*adv.ratio/100):0;
    let stoppedForEarners=false;
    const hasGoals = all || Boolean(ctx.rotationGoals || ctx.countGoals);
    const remaining = [...ctx.initial];
    const ranks = ctx.people.map((p) => p.maxRank);
    const goals = ctx.rotationGoals ?? ctx.countGoals ?? ctx.targets.map((goal, i) => Math.max(all ? goal : 0, ctx.required[i]));
    const steps = [];
    const feeds = [];
    const feeding = new Map();
    let tea = ctx.config.teaCount, runs = 0, total = 0, stalled = false;
    let segmentLimitReached = false;
    let previous = null;
    while (runs < ctx.maxRuns) {
      if (Date.now() >= deadline) { stalled = true; break; }
      const needs = goals.map((goal, i) => Math.max(0, goal - gained(ctx, remaining, i)));
      if (hasGoals && !needs.some(Boolean)) break;
      if (steps.length >= ctx.memory.rows) {
        stalled = segmentLimitReached = true;
        break;
      }
      const room = (i, rank) => Math.min(remaining[i], Math.max(0, lanternCap(ctx, i, rank) - gained(ctx, remaining, i)));
      const canFeed = ctx.people.map((p, i) => ranks[i] < p.maxRank + ctx.quotas[i] &&
        gained(ctx, remaining, i) >= threshold(p, ranks[i]) - p.points &&
        (!hasGoals || needs[i] > 0 || all && !ctx.rotationGoals && p.allowFixed15));
      const available = ranks.map((rank, i) => room(i, rank + Number(canFeed[i])));
      if (!available.some(Boolean)) break;
      // Mandatory caps get first claim on slots, while other slots can still earn bond.
      const mustProgress = available.map((n, i) => Math.min(n, Math.max(0, ctx.required[i] - gained(ctx, remaining, i))));
      let scoreRoom = hasGoals ? available.map((n, i) => Math.min(n, needs[i]))
        : mustProgress.some(Boolean) ? mustProgress : available;
      let useTea = tea > 0 && ctx.config.multiplier > 1;
      let multiplier = useTea ? ctx.config.multiplier : 1;
      const autoEligible = ctx.countGoals ? available : null;
      const orderedIndex = ctx.orderedEnds?.findIndex((end) => runs < end);
      const goalLevel=runs<boundary?firstLevel:(firstLevel||adv?.goal==='fifteen'?15:0);
      const advancedGap=goalLevel?ctx.people.map((person,i)=>{
        const gap=threshold(person,goalLevel)-person.points-gained(ctx,remaining,i);
        return gap>0&&gap<=remaining[i]&&available[i]?gap:0;
      }):null;
      const teamCtx = {...ctx, autoEligible, teamFocus: focus, orderedIndex, stepRoom: available,minEarners,advancedGap};
      const teamMultiplier = multiplier * Math.min(block || 1, ctx.maxRuns - runs, useTea ? tea : Infinity);
      let selected;
      if (ctx.catchUpGoals.size) {
        const catchUpRoom = available.map((n, i) => Math.min(n, Math.max(0, ctx.catchUp[i] - gained(ctx, remaining, i))));
        if (catchUpRoom.some(Boolean)) {
          const team = selectTeam(teamCtx, remaining, catchUpRoom, teamMultiplier);
          if (team && credits(team.members, team.raw, remaining, multiplier, catchUpRoom) > 0) {
            selected = team;
            scoreRoom = catchUpRoom;
          }
        }
      }
      selected ??= selectTeam(teamCtx, remaining, scoreRoom, teamMultiplier);
      if (pool.length) {
        let metrics = selected ? teamMetrics(teamCtx, selected, remaining, scoreRoom, teamMultiplier, false) : null;
        for (const team of pool) {
          if (Date.now() >= deadline) break;
          const candidate = scoreTeam(ctx, team, remaining);
          const quality = teamMetrics(teamCtx, candidate, remaining, scoreRoom, teamMultiplier, false);
          if (quality.score > 0 && (!metrics || (advancedGap||minEarners ? metricsDiff(quality,metrics) :
              quality.quartz - metrics.quartz || quality.score - metrics.score) > 0)) {
            selected = candidate;
            metrics = quality;
          }
        }
      }
      const previousStillEligible = !autoEligible || previous?.members.every((i, pos) =>
        i == null || autoEligible[i] || ctx.templates[previous.formationIndex].slots[pos].servant);
      if (block && previous && selected && previousStillEligible && (!minEarners||
          previous.members.filter((i,pos)=>i!=null&&available[i]&&previous.raw[pos]>0).length>=minEarners)) {
        const current = scoreTeam(ctx, previous, remaining);
        if (canKeepTeam(ctx, current, selected, remaining, teamMultiplier, scoreRoom, keep)) selected = current;
      }
      if (!selected || credits(selected.members, selected.raw, remaining, multiplier, scoreRoom) <= 0) { stalled = true; break; }
      const teaRoom = ctx.countGoals ? scoreRoom : available;
      if (useTea && credits(selected.members, selected.raw, remaining, multiplier, teaRoom) === credits(selected.members, selected.raw, remaining, 1, teaRoom)) {
        useTea = false;
        multiplier = 1;
      }
      // Stop before queuing a single feed for a run that would violate the floor.
      // Repeats end at the first active cap below, so the test covers every run in this row.
      const mustNow=!hasGoals&&mustProgress.some(Boolean);
      let extraFeeds=0;
      if(minEarners){
        const earning=selected.members.filter((i,pos)=>i!=null&&selected.raw[pos]>0&&available[i]>0);
        if(earning.length<minEarners){
          stoppedForEarners=true;
          break;
        }
        if(mustNow)extraFeeds=Math.max(0,minEarners-earning.filter(i=>!canFeed[i]||mustProgress[i]).length);
      }
      for (const [position, i] of selected.members.entries()) {
        if (i == null || !canFeed[i] || !selected.raw[position]) continue;
        const p = ctx.people[i];
        const manual = ranks[i] < p.maxRank + ctx.manual[i];
        if (mustNow && !mustProgress[i]) {
          if(!extraFeeds)continue;
          extraFeeds--;
        }
        const feed = {afterRun: runs, id: p.id, level: ++ranks[i], source: manual ? 'manual' : 'auto'};
        feeds.push(feed);
        feeding.set(i, feed);
      }
      const active = ranks.map((rank, i) => room(i, rank));
      const slices = selected.members.flatMap((i, j) => i != null && selected.raw[j] && active[i] ? [{i, raw: selected.raw[j]}] : []);
      if (!slices.length) { stalled = true; break; }
      let repeats = Math.min(ctx.maxRuns - runs, useTea ? tea : Infinity, block || Infinity);
      if(runs<boundary)repeats=Math.min(repeats,boundary-runs);
      if (ctx.orderedEnds) repeats = Math.min(repeats, ctx.orderedEnds[orderedIndex] - runs);
      for (const {i, raw} of slices) {
        const perRun = raw * multiplier;
        const nextThreshold = Math.min(active[i], needs[i] || active[i]);
        repeats = Math.min(repeats, Math.max(1, Math.ceil(nextThreshold / perRun)));
        if(advancedGap?.[i])repeats=Math.min(repeats,Math.ceil(advancedGap[i]/perRun));
        repeats = Math.min(repeats, runsToQuartz(ctx, i, remaining, active[i], perRun));
        const until15 = ctx.people[i].bond15Gap - gained(ctx, remaining, i);
        if (until15 > 0 && until15 <= active[i]) repeats = Math.min(repeats, Math.ceil(until15 / perRun));
      }
      const before = [...remaining];
      const gains = [];
      for (const {i, raw} of slices) {
        const value = Math.min(raw * multiplier * repeats, active[i]);
        remaining[i] -= value;
        gains.push([ctx.people[i].id, value]);
        total += value;
        const feed = feeding.get(i);
        if (feed && gained(ctx, remaining, i) >= threshold(ctx.people[i], feed.level) - ctx.people[i].points) {
          if (ctx.countGoals) feed.filledAfter = runs + repeats;
          feeding.delete(i);
        }
      }
      steps.push(rowFor(ctx, selected, {next: remaining, gains}, before, repeats, useTea));
      runs += repeats;
      if (useTea) tea -= repeats;
      previous = selected;
      if (steps.length % 8 === 0) progress?.({runs, total, segments: steps.length});
    }
    return {steps, runs, total, remaining, stalled, segmentLimitReached, feeds, ranks,
      ...(stoppedForEarners?{stoppedForEarners}:{}),
      lanternPlan: summarizeLanternPlan(ctx, remaining, feeds, feeds.length - feeding.size, goals)};
  }

  function summarizeLanternPlan(ctx, remaining, feeds, filled, goals = ctx.countGoals) {
    const unmet = ctx.required.flatMap((goal, i) => {
      const gap = Math.max(0, goal - gained(ctx, remaining, i));
      if (!gap) return [];
      const id = ctx.people[i].id;
      return [ctx.catchUp[i] === goal ? {id, gap, catchUpLevel: ctx.catchUpGoals.get(id).catchUpLevel} : {id, gap}];
    });
    for (const [id, goal] of ctx.catchUpGoals) {
      if (!ctx.eligible[ctx.personById.get(id)]) unmet.push({...goal, unavailable: true});
    }
    const autoSpent = feeds.filter((feed) => feed.source === 'auto').length;
    const target = ctx.countGoals ? ctx.config.lanternTarget : null;
    const targetGap = ctx.countGoals ? sum(goals.map((goal, i) => Math.max(0, goal - gained(ctx, remaining, i)))) : 0;
    return {manualSpent: feeds.length - autoSpent,
      manualBudget: sum(ctx.manual), autoSpent, autoBudget: sum(ctx.automatic) + ctx.unused, unmet, filled, target, targetGap,
      complete: filled >= (target ?? 0) && !unmet.length && (!ctx.config.mustFinishAuto || autoSpent === sum(ctx.automatic) + ctx.unused)};
  }

  function advancedRankCount(ctx, result, level) {
    return ctx.people.filter((person, i)=>{
      const mark=threshold(person,level);
      return mark>person.points&&mark<=person.points+gained(ctx,result.remaining,i);
    }).length;
  }

  function advancedScore(ctx,result) {
    const level={ten:10,nine:9,fifteen:15}[ctx.config.advanced.goal];
    if(level)return advancedRankCount(ctx,result,level);
    return ctx.optimizeQuartz?planQuartz(ctx,result.remaining):result.total;
  }

  function advancedMissing(ctx,result) {
    const missing=[];
    for(const [id,level] of ctx.config.advanced?.required??[]){
      const i=ctx.personById.get(id), p=ctx.people[i];
      const gap=threshold(p,level)-p.points-gained(ctx,result.remaining,i);
      if(gap>0)missing.push({id,name:p.name,gap,level});
    }
    return missing;
  }

  function chooseLanternPlan(ctx, selected, budget, progress) {
    const adv=ctx.config.advanced;
    const fewer=adv&&adv.switching!=='normal'&&!ctx.orderedEnds;
    const options=[];
    const goalLevel={ten:10,nine:9,fifteen:15}[adv?.goal];
    const countMode = ctx.config.mode === 'lanterns';
    if (budget > 0 && ctx.config.autoLanternStrategy === 'bond15') {
      const autoLanternPace = ctx.people.map((person, i) => Math.max(1, ...ctx.templates.map((template) =>
        template.eligible[i] ? estimateBondPerRun(person, ctx.quest.bond, template.estimateGear) : 0)));
      ctx = {...ctx, autoLanternPace};
    }
    const strategies = budget > 0 || countMode ? [{locked: 0, bond15: 1}, {locked: 0.8, bond15: 1.4}, {locked: 0.2, bond15: 3}]
      : [{locked: 0, bond15: 1}];
    if (countMode && ctx.templates.length > 1) {
      for (const template of ctx.templates) strategies.push({locked: 0, bond15: 1, template});
    }
    let best = null;
    const allocations = new Map();
    const deadline = Date.now() + 12000;
    function compare(a, b) {
      if(adv?.required.size){
        const must=sum(advancedMissing(b.ctx,b).map(x=>x.gap))-sum(advancedMissing(a.ctx,a).map(x=>x.gap));
        if(must)return must;
      }
      if (a.lanternPlan.complete !== b.lanternPlan.complete) return Number(a.lanternPlan.complete) - Number(b.lanternPlan.complete);
      const missing = (choice) => sum(choice.lanternPlan.unmet.map(({gap}) => gap));
      if (!a.lanternPlan.complete) {
        const missingUses = (choice) => ctx.config.mustFinishAuto ? choice.lanternPlan.autoBudget - choice.lanternPlan.autoSpent : 0;
        const compulsory = missingUses(b) - missingUses(a) || missing(b) - missing(a);
        if (compulsory) return compulsory;
      }
      const planCost = (choice) => sum(choice.steps.map((step) => (step.runs || 1) * step.cost));
      if (countMode) return a.lanternPlan.complete ? b.runs - a.runs || a.total - b.total || planCost(a) - planCost(b)
        : a.lanternPlan.filled - b.lanternPlan.filled || b.lanternPlan.targetGap - a.lanternPlan.targetGap || b.runs - a.runs || planCost(a) - planCost(b);
      if (ctx.config.mode === 'all') {
        const rest = (choice) => sum(ctx.targets.map((goal, i) => Math.max(0, goal - gained(choice.ctx, choice.remaining, i))));
        const gap = rest(b) - rest(a);
        if (gap || !rest(a)) return gap || b.runs - a.runs || planCost(a) - planCost(b);
      }
      if(goalLevel){
        const diff=advancedRankCount(a.ctx,a,goalLevel)-advancedRankCount(b.ctx,b,goalLevel)||
          advancedRankCount(a.ctx,a,15)-advancedRankCount(b.ctx,b,15);
        if(diff)return diff;
      }
      if(adv?.policy.size){
        const preferred=r=>r.feeds.filter(f=>f.source==='auto'&&adv.policy.get(f.id)?.rule==='prefer').length;
        const diff=preferred(a)-preferred(b);
        if(diff)return diff;
      }
      const quartz = ctx.optimizeQuartz ? planQuartz(a.ctx, a.remaining) - planQuartz(b.ctx, b.remaining) : 0;
      return quartz || a.total - b.total || b.runs - a.runs || planCost(a) - planCost(b);
    }
    function allocate(strategy, maxUnused) {
      const allocation = lanternAllocation(ctx, selected, budget, strategy);
      if (allocation.unused > maxUnused || countMode && maxUnused !== Infinity && sum(allocation.quotas) < ctx.config.lanternTarget) return null;
      if (countMode) {
        allocation.countGoals = lanternCountGoals(allocation, strategy);
        allocation.initial = allocation.normalRooms.map((room, i) => Math.max(room, allocation.countGoals[i]));
      }
      const key = `${allocation.automatic}|${allocation.countGoals ?? ''}`;
      if (allocations.has(key)) return null;
      allocations.set(key, allocation);
      return allocation;
    }
    function tryPlan(allocation, report, stop, block, focus, keep, pool) {
      const candidate = {...runLanternPlan(allocation, report, stop, block, focus, keep, pool), ctx: allocation};
      if (!best || compare(candidate, best) > 0) best = candidate;
      if(fewer&&!candidate.stalled&&candidate.lanternPlan.complete&&!advancedMissing(allocation,candidate).length){
        options.push({candidate,switches:countSwitches(candidate.steps),value:advancedScore(allocation,candidate)});
      }
      return candidate;
    }
    for (const strategy of strategies) {
      if (best && Date.now() >= deadline) break;
      const allocation = allocate(strategy, Infinity);
      if (!allocation) continue;
      if (ctx.orderedEnds) return {allocated: allocation, result: runLanternPlan(allocation, progress, deadline)};
      for (const block of countMode || ctx.templates.length > 1 ? [0, 5, 20] : [0]) {
        if (best && Date.now() >= deadline) break;
        tryPlan(allocation, best ? null : progress, best ? deadline : Infinity, block);
      }
    }
    const start = Date.now();
    const extraBudget = 12000;
    const stop = start + extraBudget;
    let lastUpdate = -Infinity;
    function report() {
      const now = Date.now();
      if (now - lastUpdate < 125) return;
      lastUpdate = now;
      progress?.({rotationSearch: 'lanterns', searchProgress: Math.min(1, (now - start) / extraBudget), runs: best.runs, total: best.total});
    }
    const firstAllocation = allocations.values().next().value;
    const originalAllocations = [...allocations.values()];
    const alternate = [];
    const teams = new Map();
    if (budget && !ctx.autoLanternPace) {
      report();
      const pace = ctx.people.map((person, i) => {
        if (Date.now() >= stop || !ctx.eligible[i] || person.maxRank < 10 || person.maxRank >= 15 || firstAllocation.manual[i]) return 1;
        const room = ctx.people.map((_, j) => i === j ? Number.MAX_SAFE_INTEGER : 0);
        const team = selectTeam({...ctx, skipCostUpgrade: true}, ctx.initial, room, 1);
        return Math.max(1, team?.raw[team.members.indexOf(i)] ?? 0);
      });
      const recipients = firstAllocation.automatic.flatMap((count, i) => count ? [i] : []).slice(0, 5);
      for (const strategy of [{locked: 0, bond15: 1, pace}, {locked: 0.25, bond15: 1, pace},
        ...recipients.map((skip) => ({locked: 0, bond15: 1, pace, skip}))]) {
        if (Date.now() >= stop) break;
        const allocation = allocate(strategy, firstAllocation.unused);
        if (allocation) alternate.push(allocation);
      }
    }
    function explore(candidates, policies) {
      for (const [block, focus, keep] of policies) for (const allocation of candidates) {
        if (Date.now() >= stop) return;
        report();
        const candidate = tryPlan(allocation, report, Math.min(stop, Date.now() + 1600), block, focus, keep);
        if (ctx.config.mode === 'runs') {
          for (const row of candidate.steps) {
            if (teams.size >= ctx.memory.rotationTeams || Date.now() >= stop) break;
            const key = `${row.formationIndex}:${formationKey(row)}`;
            if (teams.has(key)) continue;
            const team = loadSavedFormation(ctx, row);
            if (team) teams.set(key, team);
          }
        }
      }
    }
    explore(alternate, [[0], [85], [5], [20]]);
    if (ctx.config.mode === 'runs') {
      explore(originalAllocations, [[5, null, 1], [20, null, 1], [0, 'expensive'], [12, 'gap', 1], [32, 'expensive', 0.98]]);
    }
    explore(originalAllocations, [[45], [85], [8, 'expensive'], [24, 'gap']]);
    explore(alternate, [[45], [8, 'expensive'], [24, 'gap']]);
    if (teams.size > 1) {
      const pool = [...teams.values()];
      for (const block of [8, 24, 0, 48]) {
        if (Date.now() >= stop) break;
        report();
        tryPlan(best.ctx, report, Math.min(stop, Date.now() + 1600), block, undefined, 1, pool);
      }
    }
    if(fewer&&adv.switching==='lazy'&&Date.now()<stop){
      tryPlan(best.ctx,report,stop,160,undefined,adv.keep/100);
    }
    if(fewer&&best.lanternPlan.complete){
      const floor=adv.floor=advancedScore(best.ctx,best)*adv.keep/100;
      const eligible=options.filter(o=>o.value>=floor&&o.candidate.runs===best.runs);
      eligible.sort((a,b)=>a.switches-b.switches||compare(b.candidate,a.candidate));
      if(eligible.length&&eligible[0].switches<countSwitches(best.steps))best=eligible[0].candidate;
    }
    const {ctx: allocated, ...result} = best;
    return {allocated, result};
  }

  function lanternSwitchSearch(ctx, baseline, extra, progress) {
    const ceiling = Math.min(ctx.hardRunLimit, Number.MAX_SAFE_INTEGER, baseline.runs + extra);
    const baselineSwitches = countSwitches(baseline.steps);
    const rotationGoals = ctx.countGoals ?? ctx.targets.map((goal, i) => Math.max(ctx.config.mode === 'all' ? goal : 0,
      gained(ctx, baseline.remaining, i), ctx.required[i]));
    const rotation = {...ctx, maxRuns: ceiling, rotationGoals, optimizeQuartz: false};
    const goalUnavailable = rotationGoals.some((goal, i) => goal > ctx.initial[i]);
    const alreadyComplete = completed(rotation, baseline) && baseline.lanternPlan.complete;
    const search = {extraRuns: extra, ceiling, baselineSwitches, goalUnavailable, alternative: null,
      provenSwitches: alreadyComplete && baselineSwitches === 0};
    if (goalUnavailable || search.provenSwitches) return search;
    progress?.({reducingSwitches: true});
    const deadline = Date.now() + 5000;
    for (const block of [5, 16, 40, 100]) {
      if (Date.now() >= deadline) break;
      const candidate = runLanternPlan(rotation, null, deadline, block);
      if (!candidate.lanternPlan.complete || !completed(rotation, candidate)) continue;
      const steps = alignFormations(rotation, candidate.steps);
      const switches = countSwitches(steps);
      const previous = search.alternative;
      if ((alreadyComplete && switches >= baselineSwitches) || previous &&
          (switches > previous.switches || switches === previous.switches && candidate.runs >= previous.runs)) continue;
      search.alternative = {...candidate, steps, switches};
      if (!switches) { search.provenSwitches = true; break; }
    }
    return search;
  }

  function plan(catalog, account, config, progress) {
    if(config.advanced)config=advancedConfig(catalog,account,config);
    if (config.switchExtraRuns != null && !valid(config.switchExtraRuns)) {
      throw new Error('允许增加的局数须为非负整数。');
    }
    const autoLanterns = config.autoLanterns ?? 0;
    const manualLanterns = config.manualLanterns ?? [];
    const countMode = config.mode === 'lanterns';
    if (countMode && (!valid(config.lanternTarget) || config.lanternTarget === 0)) throw new Error('目标梦火数须为正整数。');
    if (!valid(autoLanterns) || !Array.isArray(manualLanterns) || manualLanterns.some((entry) =>
      !entry || !valid(entry.id) || !valid(entry.maxLevel) || entry.maxLevel < 11 || entry.maxLevel > 15) ||
      new Set(manualLanterns.map(({id}) => id)).size !== manualLanterns.length) {
      throw new Error('自动梦火数量须为非负整数，指定从者的最高羁绊等级须为 Lv.11–15，且从者不可重复。');
    }
    let ctx = prepare(catalog, account, config);
    if (config.orderedRuns) {
      if (config.mode !== 'runs') throw new Error('按编队顺序分配局数仅适用于按局数规划，请切换模式或清空该项。');
      const counts = String(config.orderedRuns).split(/[,，]/).map(s => /^\d+$/.test(s.trim()) ? Number(s) : 0);
      if (counts.length !== ctx.templates.length || counts.some(n => !valid(n) || n < 1)) {
        throw new Error('请按编队顺序为每队填写一个正整数，用逗号隔开。');
      }
      if (!valid(sum(counts)) || sum(counts) > ctx.maxRuns) throw new Error('分配的总局数超过局数、AP 或关卡上限。');
      let end = 0;
      ctx.orderedEnds = counts.map(n => end += n);
      ctx.maxRuns = end;
    }
    const advanced=config.advanced;
    const lanternMode = !!(advanced&&(advanced.required.size||advanced.minEarners||
      ['nine','ten','fifteen'].includes(advanced.goal))) || !!ctx.orderedEnds || countMode || autoLanterns > 0 || manualLanterns.length > 0 || ctx.catchUpGoals.size > 0 || ctx.people.some((p) =>
      p.allowFixed15 && p.maxRank >= 10 && p.maxRank < 15 && valid(threshold(p, 15)));
    const bounds = lanternMode ? {} : objectiveBounds(ctx);
    const all = config.mode === 'all';
    const maxQuartz = ctx.optimizeQuartz && !lanternMode ? planQuartz(ctx, ctx.initial.map(() => 0)) : null;
    const reachedBound = (choice) => all ? choice.runs === bounds.lowerBound && completed(ctx, choice) :
      choice.total === bounds.upperBound && (maxQuartz == null || planQuartz(ctx, choice.remaining) === maxQuartz);
    let checked = null;
    let result;
    if (lanternMode) {
      const lantern = chooseLanternPlan(ctx, manualLanterns, autoLanterns, progress);
      ctx = lantern.allocated;
      result = lantern.result;
    } else {
      const first = greedy(ctx, progress);
      progress?.({runs: first.runs, total: first.total, segments: first.steps.length, verifying: true});
      checked = config.exact ? exact(ctx, first) : null;
      result = checked && !checked.noGoalWithinBudget ? checked : first;
      if ((!checked || checked.noGoalWithinBudget) && !reachedBound(result) && !result.segmentLimitReached) {
        const gap = (choice) => sum(ctx.targets.map((target, i) => Math.max(0, target - gained(ctx, choice.remaining, i))));
        const planCost = (choice) => sum(choice.steps.map((step) => (step.runs || 1) * step.cost));
        const compare = (candidate, best) => {
          const quartz = ctx.optimizeQuartz ? planQuartz(ctx, candidate.remaining) - planQuartz(ctx, best.remaining) : 0;
          return (all ? gap(best) - gap(candidate) : quartz || candidate.total - best.total) ||
            best.runs - candidate.runs || planCost(candidate) - planCost(best);
        };
        if (result.steps.length) result = searchRotations(ctx, result, compare, reachedBound, progress);
        if (all && ctx.memory !== memoryLimits.low && !checked?.noGoalWithinBudget &&
            Number.isFinite(ctx.maxRuns) && bounds.lowerBound <= ctx.maxRuns && !completed(ctx, result)) {
          // A hard AP limit can keep greedy seeds from reaching late targets and discovering their teams.
          const uncapped = {...ctx, maxRuns: Infinity};
          progress?.({rotationSearch: 'budget'});
          const seed = greedy(uncapped);
          const candidate = searchRotations(uncapped, seed, compare, reachedBound, (update) =>
            progress?.({...update, rotationSearch: 'budget'}));
          const stop = Date.now() + 500;
          const saved = savedSchedule(ctx, candidate, stop);
          const replay = saved && replaySchedule(ctx, saved.schedule, stop);
          if (replay && compare(replay, result) > 0) {
            const {steps, runs, total, remaining} = replay;
            result = {steps, runs, total, remaining, stalled: runs < ctx.maxRuns && !completed(ctx, replay)};
          }
        }
      }
    }
    if(advanced){
      const missed=advancedMissing(ctx,result);
      if(missed.length){
        const details=missed.map(({name,level,gap})=>name+' 至 Lv.'+level+' 还差 '+gap+' 点').join('、');
        throw new Error('未能满足必达目标，'+details+'。请检查局数、AP、编队限制和最低有效人数。');
      }
      if(advanced.minEarners&&!result.runs){
        throw new Error('没有找到满足至少 '+advanced.minEarners+' 名自有从者获得有效羁绊的编队，请检查最低人数、站位和剩余上限。');
      }
      const notes=[...advanced.notes];
      if(advanced.required.size)notes.push('已满足 '+advanced.required.size+' 位必达目标，所需梦火列入手动预算，实际使用须另行确认');
      if(advanced.minEarners){
        notes.push('每局至少 '+advanced.minEarners+' 人获得有效羁绊'+(result.runs<ctx.maxRuns?'，本次安排 '+result.runs+' 局':''));
      }
      if(['nine','ten'].includes(advanced.goal))notes.push('前 '+advanced.ratio+'% 局数优先冲 '+(advanced.goal==='ten'?10:9)+' 绊，其余优先冲 15 绊');
      if(advanced.goal==='fifteen')notes.push('优先冲 15 绊');
      if(advanced.switching!=='normal'&&!ctx.orderedEnds)notes.push('少换队候选至少保留常规候选主目标收益的 '+advanced.keep+'%');
      advanced.note=notes.length?notes.join('。')+'。':'已按进阶规则规划。';
    }
    if (ctx.quest.bond > 0 && !ctx.quest.noBattle && !result.steps.length) {
      const emptyGains = {next: result.remaining, gains: []};
      const fill = referenceTeam(ctx, result.remaining);
      if (fill && (fill.filledServants || fill.filledCEs)) {
        result.steps.push({...rowFor(ctx, fill, emptyGains, result.remaining, 0, false), fillOnly: true});
      }
    }
    function finish(chosen, exactResult, limit = ctx.maxRuns) {
      const shortfalls = countMode ? [] : ctx.people.flatMap((p, i) => {
        const gap = Math.max(0, ctx.targets[i] - ctx.initial[i] + chosen.remaining[i]);
        return gap ? [{id: p.id, gap, lockedCap: (chosen.ranks?.[i] ?? p.maxRank) < config.level}] : [];
      });
      const splitAfter = new Set(chosen.feeds?.flatMap(({afterRun, filledAfter}) => filledAfter == null ? [afterRun] : [afterRun, filledAfter]));
      return {...chosen, steps: annotateMilestones(ctx, mergeRows(chosen.steps, splitAfter)), switches: countSwitches(chosen.steps),
        quartz: planQuartz(ctx, chosen.remaining),
        ap: chosen.runs * ctx.quest.ap, limit: Number.isFinite(limit) ? limit : null,
        eligible: ctx.eligible.filter(Boolean).length, shortfalls, lanterns: ctx.people.filter((p) => p.lantern).length,
        proven: Boolean((exactResult && !exactResult.noGoalWithinBudget || reachedBound(chosen)) && !ctx.unsupported.length && !ctx.missingThresholds.length),
        noGoalWithinBudget: Boolean(exactResult?.noGoalWithinBudget && !ctx.unsupported.length && !ctx.missingThresholds.length),
        ...(advanced?{advancedNote:advanced.note}:{}),
        unsupported: ctx.unsupported, missingThresholds: ctx.missingThresholds, bounds};
    }
    function respectsAdvanced(candidate){
      if(!advanced||!candidate)return true;
      if(advancedMissing(ctx,candidate).length)return false;
      if(advanced.floor!=null&&advancedScore(ctx,candidate)<advanced.floor)return false;
      if(advanced.minEarners&&candidate.steps.some(row=>!enoughEarners(row,advanced.minEarners,config.multiplier)))return false;
      return true;
    }
    function finishWithGrouping(chosen, exactResult, limit) {
      const finished = finish(chosen, exactResult, limit);
      if (config.forceGrouping) {
        const {status, candidate, losses} = forceGroupFormations(ctx, chosen);
        const grouped = candidate && respectsAdvanced(candidate) ? finish(candidate, null, limit) : null;
        if (grouped) grouped.proven = false;
        finished.forceGrouping = {status, grouped, losses};
      }
      return finished;
    }
    if (ctx.orderedEnds) {
      if (result.runs !== ctx.maxRuns) throw new Error('无法排满指定局数，请检查各队可获得羁绊的从者、梦火上限与 COST。');
      return finish(result, null, ctx.maxRuns);
    }
    const aligned = {...result, steps: alignFormations(ctx, result.steps)};
    const preserveOrder=advanced?.minEarners||['ten','nine'].includes(advanced?.goal);
    result.steps = preserveOrder ? aligned.steps : groupRepeatedFormations(ctx, aligned);
    // Keep the original (including exact) search as the reference for non-lantern plans.
    if(advanced&&advanced.switching!=='normal'&&!lanternMode){
      advanced.floor=advancedScore(ctx,result)*advanced.keep/100;
      const deadline=Date.now()+2000;
      const blocks=advanced.switching==='lazy'?[160,60,15,6]:[10,30,5];
      for(const block of blocks){
        if(!countSwitches(result.steps)||Date.now()>=deadline)break;
        const candidate=greedy(ctx,null,{block,keep:advanced.keep/100,deadline});
        if(!candidate||candidate.runs!==result.runs||!respectsAdvanced(candidate))continue;
        candidate.steps=alignFormations(ctx,candidate.steps);
        if(countSwitches(candidate.steps)<countSwitches(result.steps)){
          result=candidate;
          checked=null;
        }
      }
    }
    const output = finishWithGrouping(result, checked);
    if (config.switchExtraRuns != null) {
      const search = lanternMode ? lanternSwitchSearch(ctx, result, config.switchExtraRuns, progress)
        : fewerSwitches(ctx, result, config.switchExtraRuns, progress);
      const alternative = search.alternative;
      if (alternative&&!preserveOrder) alternative.steps = groupRepeatedFormations(ctx, alternative);
      output.switchSearch = {...search, alternative: alternative&&respectsAdvanced(alternative) ? finishWithGrouping(alternative, null, search.ceiling) : null};
    }
    return output;
  }

  return {readCapture, readCaptureText, readResources, plan, groupCEs, canDeploy, manualFormChoices, unlockedForms, costumeReleasedInCn, isSelectableCE,
    ceEffectsForQuest, ceStock, normalizeCEInventory, availableCEInventory, otherCEs, servantRarity, bondQuartz, customBondRates};
}

if (typeof module !== 'undefined') module.exports = createBondEngine;
