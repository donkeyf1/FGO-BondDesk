"""用合成时间线检查离线反馈报告的跳转、图片范围和不可信文本处理。"""
from html.parser import HTMLParser
import unittest

from live_report import render


PNG_A = 'frames/' + '1' * 64 + '.png'
PNG_B = 'frames/' + 'a' * 64 + '.png'


def event(task=1, **fields):
    return {'task':task, 'module':'从者筛选', 'time':'2026-12-27T12:34:56.789',
            'message':'模拟日志', 'elapsedMs':674, **fields}


class Links(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.ids, self.refs, self.images, self.tags = [], [], [], set()
        self.feed(page)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag)
        attrs = dict(attrs)
        if 'id' in attrs:
            self.ids.append(attrs['id'])
        if 'href' in attrs:
            self.refs.append(attrs['href'])
        if tag == 'img':
            self.images.append(attrs['src'])


class Reports(unittest.TestCase):
    def test_context_never_crosses_tasks(self):
        events = [event(file=PNG_A), event(incident='卡顿'), event(file=PNG_B),
                  event(2,incident='执行错误',message='没有读取到画面')]
        report = render(events,True,'1.1.1-beta')
        self.assertIn('问题索引',report)
        self.assertLess(report.index('id="i4"'),report.index('id="i2"'))
        self.assertIn('href="#e1">前一画面',report)
        self.assertIn('href="#e3">后一画面',report)
        last = report.split('id="e4"')[1]
        self.assertNotIn('前一画面',last)
        self.assertNotIn('后一画面',last)
        self.assertIn('本条没有直接关联的画面',last)
        self.assertIn('+0.674 秒',last)
        parsed = Links(report)
        self.assertEqual(len(parsed.ids),len(set(parsed.ids)))
        self.assertTrue(all(target[1:] in parsed.ids for target in parsed.refs if target.startswith('#')))
        self.assertEqual(parsed.images,[PNG_A, PNG_B])

    def test_linked_frame_and_missing(self):
        report = render([event(incident='卡顿',file=PNG_A,missing=2),
                         event(file=PNG_A),event(image=9)],True,'测试版')
        self.assertIn('共缺少 3 张关联截图',report)
        self.assertIn('关联截图缺失 2 张',report)
        self.assertIn('关联画面 · 查看原图',report)
        self.assertIn('<b>1</b>张去重截图',report)
        self.assertNotIn('现场原图',report)
        self.assertEqual(Links(report).refs.count(PNG_A),2)

    def test_opt_out_never_exports_paths(self):
        report = render([event(file=PNG_A),event(incident='执行错误',file=PNG_B)],False,'测试版')
        self.assertIn('未附游戏截图',report)
        self.assertNotIn('frames/',report)
        self.assertNotIn('前一画面',report)
        self.assertNotIn('关联截图缺失',report)
        self.assertFalse(Links(report).images)

    def test_unsafe_fields_and_unlisted_paths(self):
        text = '"><script>原始文本</script>\x00\ud801'
        fields = {'style':text,'incident':text,'module':text,'message':text,'time':text,
                  'elapsedMs':'12','task':{},'missing':None}
        invalid = ['../'+PNG_A,PNG_A+'/other.png',PNG_A+'?v=2',PNG_B.upper(),PNG_B+'\n',
                   'https://example.invalid/file.png','file:///other.png','./'+PNG_A,'frames/short.png',
                   PNG_A.replace('/','\\'),None, [], True]
        report = render([event(file=path,**fields) for path in invalid],True,text)
        report.encode('utf8')
        parsed = Links(report)
        self.assertIn('&lt;script&gt;原始文本',report)
        self.assertFalse(parsed.tags.intersection({'script','iframe','form','object','img','link'}))
        self.assertTrue(all(url.startswith('#') for url in parsed.refs))
        self.assertIn("default-src 'none'",report)
        self.assertNotIn('example.invalid',report)

    def test_empty_and_long_timeline(self):
        self.assertIn('没有可用的游戏截图',render([],True,'测试版'))
        records = (event(task=1+n//1000,message=f'测试 {n}',incident='卡顿' if n%1000==0 else '')
                   for n in range(12500))
        report = render(records,True,'测试版')
        self.assertIn('<b>12500</b>条记录',report)
        self.assertEqual(report.count('<article '),12500)
        self.assertEqual(report.count('<details open>'),13)
        self.assertIn('测试 12499',report)
