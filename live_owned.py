"""自定义编队按需读取最近一次登录的可用卡片。仅返回图鉴 ID、显示等级和礼装数量。"""
import live_plan
import local_data


def _integer(value):
    if isinstance(value, str):
        value = value.strip()
        if not (value.isascii() and value.isdigit() and len(value) <= 16):
            return None
        value = int(value)
    if type(value) is int and 0 <= value <= 9007199254740991:
        return value
    return None


def _index(data):
    """沿用 web/engine.js 的 readCapture 和自定义编队的满破筛选规则。"""
    people, cards, _ = live_plan._tables()
    active = data['userSvt']
    collection = data['userSvtCollection']
    if not isinstance(active, list) or not active or not isinstance(collection, list):
        return None
    levels, owned, unmerged = {}, {}, {}
    for card in active:
        sid = _integer(card.get('svtId'))
        if (_integer(card.get('status')) or 0) & 4:
            continue
        limit = _integer(card.get('limitCount'))
        if sid in people.ids:
            level = _integer(card.get('lv')) or 0
            if sid not in levels or level > levels[sid][0]:
                levels[sid] = (level, limit)
        elif sid in cards.ids and sid != 9408810 and limit is not None:
            counts = owned if limit >= 4 else unmerged
            counts[sid] = counts.get(sid, 0) + 1

    # 满破优先，避免异常或合并的抓包同时开放同名五星的两种状态。
    for sid in owned.keys() | unmerged.keys():
        if live_plan.card_stars(cards.ids[sid]) == 5:
            if sid in owned:
                owned[sid] = 1
                unmerged.pop(sid, None)
            else:
                unmerged[sid] = min(5, unmerged[sid])

    servants = {}
    for row in collection:
        sid = _integer(row.get('svtId'))
        if sid not in people.ids or _integer(row.get('status')) != 2:
            continue
        # 与正式版一致，玛修的形象可能变化，即使活动名单缺少本体也保留图鉴记录。
        if sid not in levels and sid != 800100:
            continue
        if any(_integer(row.get(k)) is None for k in ('friendship', 'friendshipRank', 'friendshipExceedCount')):
            continue
        level, limit = levels.get(sid, (0, None))
        servants[sid] = level if limit is not None and level <= 120 else 0
    return {'servant': servants, 'ce': owned, 'ce_unmerged': unmerged, 'ce_complete': True} if servants else None


def read():
    """仅在用户主动读取时检查同步目录，避免携带登录内容或底层异常信息。"""
    try:
        snapshot = local_data.Captures().latest()
        if snapshot is None:
            message = '没有找到登录数据，请在手帐中设置同步目录并重新登录游戏。'
        else:
            result = _index(snapshot['data'])
            if result is not None:
                return result
            message = '最近的登录数据中没有可用从者，请同步完整的国服登录数据。'
    except Exception:
        message = '无法读取持有清单，请检查手帐的同步目录和最近的国服登录数据。'
    raise ValueError(message)
