/* SPDX-License-Identifier: AGPL-3.0-or-later */
'use strict';

const plannerData = (() => {
  const dataHosts = ['https://data-cn.chaldea.center', 'https://data.chaldea.center'];
  const atlasHosts = ['https://api.atlas.chaldea.center', 'https://api.atlasacademy.io'];
  const requested = {
    quests: ['wars', 'questPhases', 'questPhaseDetails', 'mappingData', 'mappingPatch'],
    team: ['servants', 'craftEssences', 'baseSkills', 'baseFunctions', 'constData', 'mappingData', 'mappingPatch'],
  };
  const fullParty = [1, 2, 3, 4, 5, 6];
  const transformIds = new Set([600710, 2501500, 1002100, 505700]);
  const ceFamilies = [
    [9400970, 9400980, 9400990, 9401000, 9401010, 9401020, 9401030, 9401040, 9401050, 9401060],
    [9308100, 9308110, 9308120, 9308130, 9308140, 9308150, 9308160],
  ];
  const byId = (rows) => new Map(rows.map((row) => [row.id, row]));
  const keyOf = (id, phase) => `${id}/${phase}`;
  const signed = (rows = []) => rows.map((row) => typeof row === 'number' ? row : row.negative ? -row.id : row.id);
  const list = (data, key) => data[key].flat();
  const traitGroups = (rows) => (rows ?? []).filter((row) => row.length).map(signed);

  function translations(data) {
    const tables = [...data.mappingData, ...data.mappingPatch].reverse();
    return (key, name, fallback = name) => {
      for (const table of tables) {
        const value = table[key]?.[name]?.CN;
        if (typeof value === 'string' && value) return value;
      }
      return fallback;
    };
  }

  function releaseTable(data, key) {
    const tables = [...data.mappingData, ...data.mappingPatch];
    return tables.reverse().map((entry) => key(entry)).find(Array.isArray);
  }

  function effectReader(data) {
    const skills = byId(list(data, 'baseSkills'));
    const functions = new Map(list(data, 'baseFunctions').map((f) => [f.funcId, f]));
    return (entries, support = false, portrait = false) => entries.flatMap((entry) => {
      const skill = {...skills.get(entry.id), ...entry};
      const wearer = signed(skill.actIndividuality);
      return (skill.functions ?? []).flatMap((instance) => {
        const func = {...functions.get(instance.funcId), ...instance};
        if (func.funcType !== 'servantFriendshipUp' || !['self', 'ptFull'].includes(func.funcTargetType)) return [];
        const values = (support ? func.followerVals?.[0] : null) ?? func.svals?.[0];
        if (!values || support && values.ApplySupportSvt === 0 || !(values.RateCount || values.AddCount)) return [];
        let groups = traitGroups(func.overWriteTvalsList);
        if (!groups.length) groups = traitGroups(func.script?.overwriteTvals);
        const target = signed(func.functvals);
        const field = signed(func.funcquestTvals);
        return [{
          team: portrait || func.funcTargetType === 'ptFull', rate: values.RateCount ?? 0, flat: values.AddCount ?? 0,
          ...(values.EventId ? {event: values.EventId} : {}), ...(values.Individuality ? {wearerTrait: values.Individuality} : {}),
          ...(wearer.length ? {wearer} : {}), ...(field.length ? {field} : {}),
          ...(target.length ? {target} : {}), ...(groups.length ? {groups} : {}),
        }];
      });
    });
  }

  function compileTeam(data, cnCostumes, version) {
    if (!Array.isArray(cnCostumes) || !cnCostumes.some((row) => row.svtId === 800100 && row.id === 11)) {
      throw new Error('国服灵衣资料格式不符');
    }
    const name = translations(data);
    const effects = effectReader(data);
    const cnEntities = new Set(releaseTable(data, (map) => map.entity_release?.CN));
    const costumeTrait = releaseTable(data, (map) => map.svt_trait_release?.[2780]?.CN);
    const opensAt = new Map(cnCostumes.map((row) => [`${row.svtId}/${row.id}`, row.openedAt]));
    const attributeTraits = {sky: 200, earth: 201, human: 202, star: 203, beast: 204};
    const servants = list(data, 'servants').filter((p) => p.collectionNo > 0 &&
      (p.type == null || ['normal', 'heroine'].includes(p.type) || transformIds.has(p.id))).map((p) => {
      const cnCostumeTrait = costumeTrait?.includes(p.collectionNo) ?? true;
      const costumes = p.profile?.costume ?? {};
      const additions = p.traitAdd ?? [];
      const ascended = (data, form, costume) => data?.ascension?.[form] ?? data?.costume?.[form] ?? data?.costume?.[costume?.id];
      const variants = {};
      const attrs = p.ascensionAdd;
      for (const form of [0, 1, 2, 3, 4, ...Object.keys(costumes).map(Number)]) {
        const costume = costumes[form];
        const limit = costume?.id ?? form;
        const specific = ascended(attrs?.individuality, form, costume);
        const traits = new Set(signed(specific?.length ? specific : p.traits));
        const attribute = attributeTraits[ascended(attrs?.attribute, form, costume)];
        if (specific && attribute && !traits.has(attribute)) {
          for (const id of traits) if (id >= 200 && id < 210) traits.delete(id);
          traits.add(attribute);
        }
        for (const add of additions) {
          if (!add.eventId && (add.limitCount == null || add.limitCount === -1 || add.limitCount === limit)) {
            for (const trait of signed(add.trait)) traits.add(trait);
          }
        }
        if (!cnCostumeTrait) traits.delete(2780);
        variants[form] = {
          cost: ascended(attrs?.overwriteCost, form, costume) ?? p.cost ?? 0, traits: [...traits],
          ...(costume ? {costumeId: costume.id, name: name('costume_names', costume.name),
            cnOpensAt: opensAt.get(`${p.id}/${costume.id}`) ?? null, ...(costume.costumeCollectionNo ? {} : {storyOnly: true})} : {}),
        };
      }
      const eventTraits = additions.filter((add) => add.eventId).map((add) => ({
        event: add.eventId, limit: add.limitCount ?? -1, traits: signed(add.trait),
      }));
      const eventPassives = (p.extraPassive ?? []).filter((skill) => skill.id !== 970663).flatMap((skill) => {
        const bonuses = effects([skill]);
        return bonuses.length ? (skill.extraPassive ?? []).map((rule) => ({
          group: rule.num, priority: rule.priority, start: rule.startedAt, end: rule.endedAt,
          events: [rule.eventId, rule.script?.otherValidEventId].filter(Boolean), effects: bonuses,
        })) : [];
      });
      return {id: p.id, no: p.collectionNo, name: name('svt_names', p.name), classId: p.classId, rarity: p.rarity, cnCostumeTrait,
        growth: p.bondGrowth ?? [], variants, eventTraits, ...(eventPassives.length ? {eventPassives} : {})};
    });
    const ces = list(data, 'craftEssences').filter((ce) => ce.collectionNo > 0 && ce.id !== 9408810).flatMap((ce) => {
      const groups = new Map();
      for (const skill of ce.skills ?? []) {
        const group = groups.get(skill.num) ?? [];
        group.push(skill);
        groups.set(skill.num, group);
      }
      const variants = [0, 4].map((limit) => {
        const skills = [...groups.values()].flatMap((group) => {
          group.sort((a, b) => a.priority - b.priority);
          const exact = group.filter((skill) => (skill.condLimitCount ?? 0) === limit);
          return exact.length ? exact : group;
        });
        return {own: effects(skills, false, ce.id === 9401060), support: effects(skills, true, ce.id === 9401060)};
      });
      if (!variants.some((v) => v.own.length || v.support.length)) return [];
      return [{id: ce.id, name: name('ce_names', ce.name), cost: ce.cost ?? 0,
        identity: ceFamilies.find((group) => group.includes(ce.id))?.[0] ?? ce.id, cn: cnEntities.has(ce.id), variants}];
    });
    const constants = data.constData[0];
    const rateCap = constants.constants?.MAX_FRIEND_SHIP_UP_RATIO;
    const maxCost = Math.max(...Object.values(constants.userLevel ?? {}).map((level) => level.maxCost ?? 0));
    if (servants.length < 300 || ces.length < 30 || !Number.isSafeInteger(rateCap) || !(maxCost > 0) || !cnEntities.size) {
      throw new Error('编成资料不完整');
    }
    return {version, servants, ces, rateCap, maxCost};
  }

  function compileQuests(data, version, builtInIndex, builtInPhases) {
    const name = translations(data);
    const wars = {};
    const questRows = new Map();
    const previousQuests = byId(builtInIndex.quests);
    const previousPhases = new Map(builtInPhases.map((q) => [keyOf(q.id, q.phase), q]));
    const details = new Map(list(data, 'questPhaseDetails').map((q) => [keyOf(q.questId, q.phase), q]));
    const fullPhases = new Map(list(data, 'questPhases').map((q) => [keyOf(q.id, q.phase), q]));
    const phases = [];
    const classes = {};
    for (const war of list(data, 'wars')) {
      wars[war.id] = name('war_names', war.longName || war.name, builtInIndex.wars[war.id] || war.longName || war.name);
      for (const q of (war.spots ?? []).flatMap((spot) => spot.quests ?? [])) {
        const previous = previousQuests.get(q.id);
        const main = (war.id >= 100 && war.id < 1000) || war.flags?.includes('mainScenario');
        const event = (main ? 0 : war.eventId) || q.groups?.find((group) => group.type === 'eventQuest')?.groupId || previous?.event || 0;
        const questPhases = q.phases ?? [];
        const noBattle = q.flags?.includes('noBattle') ? questPhases : q.phasesNoBattle ?? [];
        const quest = {id: q.id, name: name('quest_names', q.name, previous?.name ?? q.name), jp: q.name, type: q.type ?? 'event',
          war: war.id, order: questRows.size, event, level: q.recommendLv, phases: questPhases, noBattle, cost: q.consume ?? 0,
          costType: q.consumeType ?? 'ap', afterClear: q.afterClear, grandBoardWar: war.id === 8395 || war.parentWarId === 8395};
        questRows.set(q.id, quest);
        const phase = q.afterClear === 'repeatFirst' ? questPhases[0] : q.afterClear === 'repeatLast' ? questPhases.at(-1) : null;
        if (phase == null || noBattle.includes(phase)) continue;
        const key = keyOf(q.id, phase);
        const detail = details.get(key);
        const full = fullPhases.get(key);
        const old = previousPhases.get(key);
        const type = full?.consumeType ?? detail?.consumeType2 ?? quest.costType;
        const cost = full?.consume ?? detail?.actConsume ?? quest.cost;
        const row = {...old, id: q.id, phase, name: quest.name, bond: full?.bond ?? detail?.bond ?? old?.bond ?? null,
          level: full?.recommendLv ?? detail?.recommendLv ?? quest.level, event, openedAt: q.openedAt, closedAt: q.closedAt,
          ap: ['ap', 'apAndItem'].includes(type) ? cost : 0, bp: type === 'rp' ? cost : 0,
          extraCost: ['item', 'apAndItem'].includes(type), summaryOnly: !full && (old?.summaryOnly ?? true), singleRun: false};
        if (full) {
          const phaseTraits = signed(full.phaseIndividuality);
          row.field = Array.isArray(full.phaseIndividuality)
            ? [...new Set([...signed(full.battleBg?.individuality), ...phaseTraits.filter((id) => id >= 0)])].filter((id) => !phaseTraits.includes(-id))
            : signed(full.individuality);
          row.noBattle = Array.isArray(full.stages) && full.stages.length === 0;
          row.restrictions = (full.restrictions ?? []).map(({restriction: r}) => ({type: r.type, range: r.rangeType, values: r.targetVals}));
          const extra = full.extraDetail ?? {};
          row.supportPosition = extra.eventDeckIndex ?? (full.flags?.includes('eventDeckNoSupport') ? -1 : full.flags?.includes('supportSvtMultipleSet') ? 6 : 3);
          row.fixedSupport = extra.eventDeckIndex != null || row.restrictions.some((r) => r.type === 'fixedSupportPosition');
          const limits = row.restrictions.filter((r) => r.type === 'activeGrandBoard');
          row.grand = extra.isUseGrandBoard === 1 || limits.length > 0;
          row.grandPositions = extra.isUseGrandBoardInitPos ?? (limits.length ? fullParty.filter((pos) =>
            limits.every((r) => r.range === 'equal' ? r.values?.includes(pos) : !r.values?.includes(pos))) : []);
          row.grandMax = row.grand ? row.grandPositions.length ? Math.min(5, row.grandPositions.filter((pos) => pos !== row.supportPosition).length) : 1 : 0;
        }
        if (q.id >= 4000801 && q.id <= 4000848) Object.assign(row, {
          mashPaladin: true, grand: true, grandPositions: fullParty, grandMax: 5,
          field: [...new Set([...(row.field ?? []), 2878, 94000081, 94000180])],
          eventEffects: {...row.eventEffects, 800100: [{team: true, rate: 200, flat: 0, field: [94000081]}]},
        });
        phases.push(row);
        if (detail?.classIds?.length) classes[key] = detail.classIds;
      }
    }
    if (questRows.size < 5000 || phases.length < 300) throw new Error('关卡资料不完整');
    return {version, index: {wars, quests: [...questRows.values()]}, phases, classes};
  }

  function questEventEffects(quest, servants) {
    if (!Number.isSafeInteger(quest.openedAt) || !Number.isSafeInteger(quest.closedAt)) return quest.eventEffects;
    const result = {...quest.eventEffects};
    for (const person of servants) {
      if (!person.eventPassives?.length) continue;
      const chosen = new Map();
      for (const rule of person.eventPassives) {
        if (rule.start > quest.closedAt || rule.end < quest.openedAt || rule.events.length && !rule.events.includes(quest.event)) continue;
        if (!chosen.has(rule.group) || chosen.get(rule.group).priority <= rule.priority) chosen.set(rule.group, rule);
      }
      const effects = [...chosen.values()].flatMap((rule) => rule.effects);
      if (effects.length) result[person.id] = effects;
    }
    return result;
  }

  async function request(url, raw = false) {
    const response = await fetch(url, {credentials: 'omit', cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(30000)});
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return raw ? response.arrayBuffer() : response.json();
  }

  async function tryHosts(hosts, load) {
    for (const host of hosts) {
      try { return await load(host); } catch (error) {
        if (host === hosts.at(-1)) throw error;
      }
    }
  }

  async function download(kind, progress, cachedVersion, builtIns) {
    const remote = await tryHosts(dataHosts, async (host) => {
      const manifest = await request(`${host}/version.json`);
      if (!Number.isSafeInteger(manifest.timestamp) || !manifest.files) throw new Error('资料版本清单格式不符');
      if (cachedVersion && manifest.timestamp < cachedVersion) throw new Error('数据源版本较旧');
      if (kind === 'quests' && manifest.timestamp === cachedVersion) return {unchanged: true};
      const entries = Object.values(manifest.files).filter((file) => requested[kind].includes(file.key));
      if (!requested[kind].every((key) => entries.some((file) => file.key === key))) throw new Error('资料分片不完整');
      const data = {};
      for (let i = 0; i < entries.length; i += 5) {
        progress(i, entries.length);
        const group = entries.slice(i, i + 5);
        const parts = await Promise.all(group.map(async (file) => {
          if (!/^[A-Za-z][A-Za-z0-9]*(?:\.\d+)?\.json$/.test(file.filename)) throw new Error('资料文件名无效');
          const bytes = await request(`${host}/${file.filename}`, true);
          if (![file.minSize, file.size].includes(bytes.byteLength)) throw new Error(`${file.filename} 大小与清单不符`);
          return JSON.parse(new TextDecoder().decode(bytes));
        }));
        group.forEach((file, j) => (data[file.key] ??= []).push(parts[j]));
      }
      const confirmed = await request(`${host}/version.json`);
      if (confirmed.timestamp !== manifest.timestamp) throw new Error('资料版本在下载期间发生变化');
      return {data, timestamp: manifest.timestamp, version: manifest.utc?.slice(0, 10) ?? new Date(manifest.timestamp * 1000).toISOString().slice(0, 10)};
    });
    if (remote.unchanged) return null;
    const {data, timestamp, version} = remote;
    progress();
    const result = kind === 'quests' ? compileQuests(data, version, builtIns.index, builtIns.phases) :
      compileTeam(data, await tryHosts(atlasHosts, (host) => request(`${host}/repo/CN/master/mstSvtCostume.json`)), version);
    return {...result, timestamp};
  }

  const stageSlotKeys = ['baseline', 'baselineGrouped', 'fewer', 'fewerGrouped'];

  function packResultConfig(config) {
    return {
      quest: {
        name: config?.quest?.name ?? '自定义关卡',
        classLabel: config?.quest?.classLabel || '',
      },
      mode: config?.mode ?? 'runs',
      level: config?.level ?? 10,
      lanternTarget: config?.lanternTarget ?? null,
      mustFinishAuto: Boolean(config?.mustFinishAuto),
      forceGrouping: Boolean(config?.forceGrouping),
      memoryMode: config?.memoryMode ?? 'balanced',
      formationCount: config?.formations?.length ?? config?.formationCount ?? 1,
    };
  }

  function normalizeStages(stages) {
    const clean = {};
    if (!stages || typeof stages !== 'object') return clean;
    for (const key of stageSlotKeys) {
      const value = stages[key];
      if (Number.isInteger(value) && value >= 0) clean[key] = value;
    }
    return clean;
  }

  function packResultRecord({result, config, showingFewer, stages, fingerprint, savedAt = Date.now()}) {
    return {
      version: 1,
      savedAt,
      result,
      config: packResultConfig(config),
      showingFewer: Boolean(showingFewer),
      stages: normalizeStages(stages),
      fingerprint: typeof fingerprint === 'string' ? fingerprint : '',
    };
  }

  function isValidResultRecord(record) {
    return Boolean(record && typeof record === 'object' && record.result && Array.isArray(record.result.steps) &&
      record.config && typeof record.config === 'object');
  }

  function hashFingerprint(value) {
    try {
      const text = JSON.stringify(value);
      if (typeof text !== 'string') return '';
      let h1 = 0x811c9dc5;
      let h2 = 0x01000193;
      for (let i = 0; i < text.length; i++) {
        const ch = text.charCodeAt(i);
        h1 = Math.imul(h1 ^ ch, 0x01000193);
        h2 = Math.imul(h2 ^ ch, 0x85ebca6b);
      }
      return (h1 >>> 0).toString(16).padStart(8, '0') + (h2 >>> 0).toString(16).padStart(8, '0');
    } catch {
      return '';
    }
  }

  function database() {
    return new Promise((resolve, reject) => {
      const request = indexedDB.open('fgo-bond-planner.data', 2);
      request.onupgradeneeded = () => {
        const db = request.result;
        if (!db.objectStoreNames.contains('updates')) db.createObjectStore('updates');
        if (!db.objectStoreNames.contains('results')) db.createObjectStore('results');
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
  }

  async function useStore(storeName, mode, operation) {
    const db = await database();
    try {
      return await new Promise((resolve, reject) => {
        const tx = db.transaction(storeName, mode);
        const request = operation(tx.objectStore(storeName));
        tx.oncomplete = () => resolve(request.result);
        tx.onabort = () => reject(tx.error ?? new Error('资料缓存读写失败'));
      });
    } finally {
      db.close();
    }
  }

  return {download, compileTeam, compileQuests, questEventEffects,
    packResultConfig, normalizeStages, packResultRecord, isValidResultRecord, hashFingerprint,
    read: (key) => useStore('updates', 'readonly', (store) => store.get(key)),
    save: (key, value) => useStore('updates', 'readwrite', (store) => {
      const current = store.get(key);
      current.onsuccess = () => {
        if (current.result?.timestamp > value.timestamp) store.transaction.abort();
        else store.put(value, key);
      };
      return current;
    }),
    readResult: (key) => useStore('results', 'readonly', (store) => store.get(key)),
    clearResults: () => useStore('results', 'readwrite', (store) => store.clear()),
    saveResult: (key, value) => useStore('results', 'readwrite', (store) => store.put(value, key)),
    deleteResult: (key) => useStore('results', 'readwrite', (store) => store.delete(key))};
})();

if (typeof module !== 'undefined') module.exports = plannerData;
