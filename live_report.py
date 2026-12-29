"""静态实机反馈报告。只引用打包器写入的 PNG，日志与路径均按外部输入处理。"""
import html
from itertools import groupby
import re


_IMAGE = re.compile(r'frames/[0-9a-f]{64}\.png')
_STAMP = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?')
_INVALID = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]')
_TAGS = {'error', 'action', 'frame', 'good', 'device'}
_HEAD = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>羁绊手帐 · 实机测试报告</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#eff4f4;color:#18323b;font:15px/1.65 "Microsoft YaHei UI",sans-serif;overflow-wrap:anywhere}
main{max-width:1110px;margin:auto;padding:30px 22px 54px}
header,nav,details{border:1px solid #d8e5e4;border-radius:14px;background:white;overflow:hidden}
header{padding:24px 28px;background:#114d49;color:#fff;border:none}
header p{color:#c5e6de;margin:2px 0;font-size:14px}
h1,h2,p{margin:0}h1{font-size:26px;line-height:1.4;margin:6px 0 12px}h2{font-size:19px;margin:20px 0 8px}
a{color:#10635e;text-decoration:underline;text-underline-offset:3px}
a:hover{color:#99370e}a:focus-visible,summary:focus-visible{outline:3px solid #dd8e1c;outline-offset:-3px}
.counts{display:flex;flex-wrap:wrap;gap:6px 32px;margin-top:18px;border-top:1px solid #ffffff33;padding-top:12px}
.counts span{color:#cee8e2}.counts b{color:#fff;font-size:22px;font-variant-numeric:tabular-nums;margin-right:6px}
.counts .alert{color:#ffda9e}
.note,.missing{font-size:14px;color:#576d78;margin-top:9px}
.missing{color:#903219;background:#fff1e7;padding:9px 14px;border-radius:8px}
nav{max-height:48vh;overflow:auto;scroll-padding:6px}
.issue{display:grid;grid-template-columns:155px minmax(0,1fr) 6em;gap:12px;padding:13px 18px;color:#18323b;text-decoration:none}
.issue:hover,.issue:target{background:#fff8ec;color:#803414}
.issue+.issue,article+article{border-top:1px solid #e5eded}
.issue span{align-self:center}.issue em{display:block;color:#9a371b;font-weight:bold;font-style:normal}
.issue small{color:#516971;font-size:13px}.issue strong{color:#10635e;text-align:right;align-self:center;font-size:14px}
.issue time{color:#536c76;font-size:13px;font-variant-numeric:tabular-nums}
details{margin-top:12px}
summary{padding:13px 17px;background:#deece9;color:#154943;font-weight:600;cursor:pointer}
summary small{font-size:13px;color:#486863;margin-left:12px;font-weight:400}
summary .bad{color:#933d18;font-weight:600}
article{display:grid;grid-template-columns:176px minmax(0,1fr);gap:14px;padding:9px 18px;scroll-margin-top:25vh}
article:target{background:#fff6dc;box-shadow:inset 5px 0 #dd800d}
article time{color:#527078;font-size:13px;font-variant-numeric:tabular-nums}
article time small{display:block;font-size:12px;color:#5e727c}
article p{white-space:pre-wrap}
.error{color:#943111;background:#fff5ef}.action{color:#934100}.frame{color:#4f666f}
.device{color:#215884}.good{color:#115c55;font-weight:bold}
.flag{font-size:13px;display:inline-block;background:#9c351b;color:#fff;padding:2px 9px;border-radius:6px;margin-bottom:6px}
.context{display:flex;flex-wrap:wrap;gap:2px 14px;margin-top:5px;color:#51646f;font-size:13px}
.absent{color:#933617;font-weight:600}
.shot{display:block;width:min(100%,380px);font-size:13px;margin:6px 0}
img{width:100%;display:block;max-height:245px;object-fit:contain;object-position:left;border-radius:6px;margin-top:4px}
footer{margin:16px 2px;color:#566e72;font-size:13px}footer a{margin-right:16px}
@media(max-width:680px){
main{padding:12px}header{padding:18px}.counts{gap:4px 14px}h1{font-size:21px}
article,.issue{display:block;padding:10px 12px}article time,article time small{display:inline-block;margin-right:6px}
.issue span,.issue small,article p{display:block}.issue em,.issue strong{display:inline-block;margin-right:8px}
summary small{display:block;margin-left:0}.flag{margin-top:5px}}
</style></head><body><main id="top">"""


def _text(value, fallback=''):
    return _INVALID.sub('�', value) if isinstance(value, str) else fallback


def _safe(value):
    return html.escape(_text(value), quote=True)


def _number(value, fallback=0):
    return value if type(value) is int and 0 <= value < 10**15 else fallback


def _task(item):
    return _number(item.get('task'), -1)


def _stamp(item):
    value = item.get('time')
    return value[:23].replace('T', ' ') if isinstance(value, str) and _STAMP.fullmatch(value) else '时间未记录'


def _picture(item, attach):
    path = item.get('file')
    if attach and isinstance(path, str) and _IMAGE.fullmatch(path):
        return path
    return ''


def _absent(item, pic, attach):
    if not attach:
        return 0
    count = _number(item.get('missing'))
    if not pic and ('file' in item or 'image' in item):
        return max(1, count)
    return count


def _link(index, label):
    return f'<a href="#e{index}">{label}</a>'


def _short_message(row):
    text = ' '.join(row.split())
    return _safe(text[:130]) + ('…' if len(text) > 130 else '')


def _group(items, start, attach, pictures, issues):
    """相邻画面只在一项测试中查找，避免把其他测试的截图挂在当前问题下。"""
    module = _safe(items[0].get('module')) or '测试记录'
    files = [_picture(item, attach) for item in items]
    pictures.update(filter(None, files))
    rows = []
    count = lost = 0
    nearby = []
    next_frame = None
    for offset in reversed(range(len(items))):
        nearby.append(next_frame)
        if files[offset]:
            next_frame = start + offset
    previous = None
    for i, (item, pic, following) in enumerate(zip(items, files, reversed(nearby)), start):
        message = _text(item.get('message'))
        stamp = _stamp(item)
        elapsed = _number(item.get('elapsedMs'), -1)
        duration = f'　+{elapsed / 1000:.3f} 秒' if elapsed >= 0 else ''
        style = _text(item.get('style'))
        if style not in _TAGS:
            style = ''
        incident = _text(item.get('incident')).strip()
        missing = _absent(item, pic, attach)
        lost += missing
        if incident:
            style = 'error'
            count += 1
            issues.append(
                f'<a class="issue" id="i{i}" href="#e{i}">'
                f'<span><em>{_safe(incident)}</em><time>{stamp}</time></span>'
                f'<span><small>{module}　·　记录 #{i}</small><br>{_short_message(message)}</span>'
                '<strong>查看现场 →</strong></a>')
        rows.append(f'<article id="e{i}" class="{style}"><time>{stamp}'
                    f'<small>#{i}{duration}</small></time><div>')
        if incident:
            rows.append(f'<b class="flag">{_safe(incident)}</b>')
        rows.append(f'<p>{_safe(message)}</p>')
        if pic:
            rows.append(f'<a class="shot" href="{pic}">关联画面 · 查看原图'
                        f'<img loading="lazy" decoding="async" alt="记录 #{i} 的关联画面" src="{pic}"></a>')
        if incident or missing:
            rows.append('<div class="context">')
            if missing:
                rows.append(f'<span class="absent">关联截图缺失 {missing} 张</span>')
            if incident:
                if not attach:
                    rows.append('<span class="absent">未附游戏截图</span>')
                elif not pic and not missing:
                    rows.append('<span class="absent">本条没有直接关联的画面</span>')
                if previous is not None:
                    rows.append(_link(previous, '前一画面'))
                if following is not None:
                    rows.append(_link(following, '后一画面'))
                rows.append(f'<a href="#i{i}">返回问题索引 ↑</a>')
            rows.append('</div>')
        rows.append('</div></article>')
        if pic:
            previous = i
    summary = f'<summary>{module}<small>{_stamp(items[0])}　·　{len(items)} 条记录</small>'
    if count:
        summary += f'<small class="bad">{count} 处问题</small>'
    opening = '<details open>' if count or lost or start == 1 else '<details>'
    return opening + summary + '</summary>' + ''.join(rows) + '</details>', lost


def render(events, attach, version):
    """返回独立 UTF-8 HTML 文本，图片仅指向反馈包中按摘要命名的相对路径。"""
    attach = attach is True
    groups, issues, pictures = [], [], set()
    total = lost = 0
    for _, batch in groupby((e for e in events if isinstance(e, dict)), key=_task):
        items = list(batch)
        group, missing = _group(items, total + 1, attach, pictures, issues)
        groups.append(group)
        total += len(items)
        lost += missing
    counts = (f'<span><b class="alert">{len(issues)}</b>处问题</span>'
              f'<span><b>{len(groups)}</b>项测试</span><span><b>{total}</b>条记录</span>'
              f'<span><b>{len(pictures)}</b>张去重截图</span>')
    page = [_HEAD, '<header><p>羁绊手帐　·　实机模块测试器　' + _safe(version)
            + '</p><h1>实机测试报告</h1><p>donkey　/　请完整解压反馈包后打开本页。</p>'
            + '<div class="counts">' + counts + '</div></header>']
    if not attach:
        page.append('<p class="missing">本次导出未附游戏截图，仅包含日志和操作时间线。</p>')
    elif lost:
        page.append(f'<p class="missing">共缺少 {lost} 张关联截图，已在对应记录标出。</p>')
    elif not pictures:
        page.append('<p class="missing">本次没有可用的游戏截图。</p>')
    else:
        page.append('<p class="note">点击缩略图查看原图。关联画面可能是异常前最后一次成功截图，请对照取帧和操作时间。</p>')
    if issues:
        page.append('<h2>问题索引</h2><p class="note">最新记录在前。点选一条可跳到发生位置，查看同项测试的前后操作。</p><nav>')
        page.extend(reversed(issues))
        page.append('</nav>')
    else:
        page.append('<p class="note">没有标记为卡顿或报错的记录。</p>')
    page.append('<h2>操作时间线</h2><p class="note">点击测试名称展开或收起。每项测试的耗时独立计算。</p>')
    page.extend(groups)
    return ''.join(page) + '<footer><a href="#top">返回顶部 ↑</a>分享前请检查游戏画面和个人信息。</footer></main></body></html>'
