"""真实小窗渲染与结算快照，使用虚拟时钟，不连接模拟器。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from PIL import Image, ImageChops

import widget_loot as loot
import widget_render as view
from widget_status import RunDisplay


def state(q=0, c=0, **changes):
    return dict(dict(phase='running', job='a', key='plan', completed=3, total=22,
                     quartz=q, cards=c, elapsed=831), **changes)


class Shield(TestCase):
    def test_switch_hides_only_overflow_even_with_a_stale_frame(self):
        spill = loot.Spill()
        spill.observe(state(12,6),0.)
        spill.observe(state(30,11),1.)
        moving = spill.frame(1.2)
        self.assertIsNotNone(moving)
        for phase in loot.MINING:
            for q,c in ((0,0),(1,0),(30,1),(0,25),(120,40),(10**12,10**12)):
                full = state(q,c,phase=phase)
                tray = state(*loot.tray((q,c)),phase=phase)
                disabled = dict(full,lootDrops=False)
                expected = view.render(tray,1.25)
                with patch.object(loot,'ground',side_effect=AssertionError):
                    self.assertEqual(view.render(disabled,1.25,drop=moving).tobytes(),expected.tobytes())
                self.assertEqual(view.render(full).tobytes(),view.render(dict(full,lootDrops=True)).tobytes())
        full = state(120,40)
        self.assertNotEqual(view.render(full).tobytes(),view.render(dict(full,lootDrops=False)).tobytes())
        self.assertEqual(view.render_details(full).tobytes(),
                         view.render_details(dict(full,lootDrops=False)).tobytes())

    def test_switch_cancels_in_flight_and_only_plays_future_gains(self):
        spill = loot.Spill()
        spill.observe(state(12,6),0.)
        spill.observe(state(30,11),1.)
        self.assertIsNotNone(spill.frame(1.1))
        order = spill.order
        spill.observe(state(30,11,lootDrops=False),1.2)
        self.assertIsNone(spill.active)
        self.assertIsNone(spill.scene(1.3))
        self.assertEqual(spill.order,order)
        spill.observe(state(30,12,lootDrops=False),2.)
        spill.observe(state(32,12,lootDrops=False),3.)
        self.assertIsNone(spill.scene(3.1))
        spill.observe(state(32,12,lootDrops=True),4.)
        self.assertIsNone(spill.active)
        self.assertEqual(spill.scene(4.).resting,(20,6))
        self.assertEqual(spill.scene(4.).order[-2:],((1,6),(0,20)))
        spill.observe(state(33,12,lootDrops=True),5.)
        self.assertEqual(spill.frame(5.1).falling,(1,0))
        spill.observe(state(33,12,lootDrops=False),5.2)
        spill.observe(state(0,0,key='new',lootDrops=False),6.)
        spill.observe(state(0,0,key='new',lootDrops=True),7.)
        self.assertIsNone(spill.scene(7.))
        self.assertEqual(spill.order,())

    def test_new_plan_has_an_empty_tray_and_targets_are_ignored(self):
        with Image.open(view._ART/'running.png') as original:
            self.assertEqual(original.size, (1822, 863))
        empty = view.render(state()).tobytes()
        for s in (state(None, None), state(-1,True), state('5', [1]),
                  state(quartzTarget=300, cardsTarget=7, apples={'stones':5})):
            self.assertEqual(view.render(s).tobytes(), empty)
        for q,c in ((0,1),(1,0),(1,1),(90,3)):
            self.assertNotEqual(view.render(state(q,c)).tobytes(), empty)
        self.assertEqual(view.render(state()).tobytes(), empty)

    def test_full_values_are_only_in_details_and_main_panel_does_not_move(self):
        many = state(999999, 456)
        for scale in (.5, 1, 1.25, 1.5, 2, 4):
            blank = view.render(state(),scale)
            full = view.render(many,scale)
            self.assertEqual(blank.size,full.size)
            delta = ImageChops.difference(blank,full).getbbox(alpha_only=False)
            self.assertIsNotNone(delta)
            self.assertGreaterEqual(delta[0],round(10*scale))
            self.assertLessEqual(delta[3],round((view.HEIGHT-view.PANEL_HEIGHT)*scale))
            self.assertNotEqual(full.tobytes(),view.render(state(21,11),scale).tobytes())
        with patch.object(view,'_text',wraps=view._text) as draws:
            view.render_details(many)
        values = [args[3] for args,_ in draws.call_args_list]
        self.assertIn('999999', values)
        self.assertIn('456', values)

    def test_only_mining_poses_and_only_when_characters_are_visible(self):
        for phase in view._STATES:
            for people in (True, False):
                first = state(phase=phase,characters=people)
                last = dict(first, quartz=91, cards=3)
                self.assertEqual(view.render(first).tobytes()!=view.render(last).tobytes(),
                                 people and phase in loot.MINING,(phase,people))

    def test_sweat_tracks_current_load_and_disappears_after_corrections(self):
        box = (735,224,759,252)
        def cheek(q,c,**changes):
            return view.render(state(q,c,**changes),4).crop(box)
        dry = cheek(0,0)
        wet = cheek(12,6)
        self.assertGreater(dry.getextrema()[0][0],230)
        self.assertLess(wet.getextrema()[0][0],30)
        for q,c in ((12,0),(0,6),(6,3),(10,1),(10**8,0),(0,100)):
            self.assertEqual(cheek(q,c).tobytes(),wet.tobytes())
        for q,c in ((11,0),(0,5),(5,3),(9,1),(0,0)):
            self.assertEqual(cheek(q,c,quartzTarget=200,cardsTarget=8).tobytes(),dry.tobytes())

    def test_display_keeps_changing_after_tray_and_first_layers_fill(self):
        sample = [*range(56), 119,120, 299,300, 678,679, 999999,10**6,10**12-1,10**12]
        for steps in ([(i,6) for i in sample], [(12,i) for i in sample]):
            frames = {view.render(state(q,c)).tobytes() for q,c in steps}
            self.assertEqual(len(frames),len(steps))

    def test_settlement_reward_celebrations_corrections_and_new_plan(self):
        now = 0.
        display = RunDisplay(Path(self.enterContext(TemporaryDirectory())), clock=lambda:now)
        display.begin('j','a',50,{},1,50,dict(completed=0,cards=0,quartz=0))
        spill = loot.Spill()
        spill.observe(display.snapshot(),now)
        display.advance(number=1)
        reward = dict(job='j',key='a',completed=1,quartz=30,cards=7)
        self.assertFalse(display.update_rewards(dict(reward,job='old')))
        self.assertTrue(display.update_rewards(reward))
        for now, phase in ((1,'cards'),(9,'quartz'),(17,'running')):
            snapshot = display.snapshot()
            self.assertEqual(snapshot['phase'], phase)
            spill.observe(snapshot, now)
            self.assertEqual(spill.frame(now) is not None, phase=='running')
        self.assertEqual(spill.frame(now).falling,(18,1))
        self.assertIsNone(spill.frame(19))
        self.assertTrue(display.update_rewards(reward))
        spill.observe(display.snapshot(),20)
        self.assertIsNone(spill.frame(20))
        self.assertTrue(display.update_rewards(dict(reward, quartz=2,cards=0)))
        spill.observe(display.snapshot(),21)
        self.assertIsNone(spill.frame(21))
        self.assertEqual(loot.totals(display.snapshot()),(2,0))
        self.assertEqual(display.snapshot()['completed'],1)
        display.begin('j2','b',20,{},1,20,None)
        self.assertEqual(loot.totals(display.snapshot()),(0,0))

    def test_overflow_motion_cannot_replay_on_resume_or_switch(self):
        spill = loot.Spill()
        for previous in [state(13,7,job='old'),state(21,11,key='old'),state(None,None),
                         state(10,1,characters=False),state(4,2,phase='paused')]:
            spill.observe(previous, 0)
            spill.observe(state(60,13), 1)
            self.assertIsNone(spill.frame(1))
        spill.observe(state(90,13),2)
        self.assertEqual(spill.frame(2).falling,(30,0))
        spill.observe(state(90,13,phase='loading'),2.25)
        self.assertAlmostEqual(spill.frame(2.25).elapsed,.25)
        spill.observe(state(90,13,characters=False),2.5)
        self.assertIsNone(spill.frame(2.5))

    def test_existing_piles_do_not_disappear_and_settle_exactly(self):
        for old, new in [((12,6),(15,9)),((13,7),(30,12)),((30,12),(60,13))]:
            spill = loot.Spill()
            spill.observe(state(*old),0)
            spill.observe(state(*new),1)
            first = view.render(state(*new),drop=spill.scene(1)).tobytes()
            middle = view.render(state(*new),drop=spill.scene(1.32)).tobytes()
            final = view.render(state(*new),drop=spill.scene(3.3)).tobytes()
            self.assertEqual(first,view.render(state(*old)).tobytes())
            self.assertNotEqual(first,middle)
            self.assertEqual(final,view.render(state(*new),drop=spill.scene(60)).tobytes())
            self.assertIsNone(spill.active)

    def test_quartz_lands_above_card_and_undo_reveals_same_card(self):
        spill = loot.Spill()
        start, end = state(36,7), state(37,7)
        spill.observe(start,0.)
        before = view.render(start,4,drop=spill.scene(0.))
        spill.observe(end,1.)
        last_moving = view.render(end,4,drop=spill.scene(1.73999))
        still = view.render(end,4,drop=spill.scene(1.741))
        # 第 25 颗落在第 1 张礼装上，结束前后只容许合成取整造成的色差。
        self.assertEqual(spill.order,((0,24),(1,1),(0,25)))
        self.assertLessEqual(max(hi for lo,hi in ImageChops.difference(
            last_moving,still).getextrema()),1)
        self.assertNotEqual(still.tobytes(),view.render(end,4).tobytes())
        self.assertNotEqual(still.tobytes(),before.tobytes())
        for phase in ('loading','quartz','running','paused','running'):
            spill.observe(dict(end,phase=phase),3.)
        spill.suspend()
        spill.observe(end,4.)
        self.assertIsNone(spill.active)
        self.assertEqual(still.tobytes(),view.render(end,4,drop=spill.scene(4.)).tobytes())
        spill.observe(start,5.)
        self.assertEqual(before.tobytes(),view.render(start,4,drop=spill.scene(5.)).tobytes())
        spill.observe(end,6.)
        spill.observe(dict(end,key='other'),7.)
        self.assertEqual(spill.order,((0,25),(1,1)))
        self.assertIsNone(spill.active)

    def test_mixed_flight_order_follows_arrivals_not_type_or_launch_order(self):
        # 第 7 颗石头和第 11 张礼装的落点重合。只改变两次发奖的间隔。
        frames = []
        for delay in (.1,.5):
            spill = loot.Spill()
            spill.observe(state(18,16),0.)
            spill.observe(state(18,17),1.)
            spill.observe(state(19,17),1.+delay)
            s = state(19,17)
            last = 1 if delay<.3 else 0
            self.assertEqual(spill.order[-1][0],last)
            end = max(2.04,1.+delay+.74)
            moving = view.render(s,4,drop=spill.scene(end-.00001))
            still = view.render(s,4,drop=spill.scene(end+.00001))
            self.assertLessEqual(max(hi for lo,hi in ImageChops.difference(
                moving,still).getextrema()),1)
            frames.append(still.crop((590,395,610,415)).tobytes())
            self.assertIsNone(spill.active)
        self.assertNotEqual(*frames)

    def test_large_mixed_history_is_drawn_once_in_chronological_order(self):
        counts = (10**12,10**10)
        order = ((1,12),(0,counts[0]-1),(1,counts[1]),(0,counts[0]))
        items = list(loot._visible_items(order,counts))
        self.assertLess(len(items),5000)
        self.assertEqual(items[-2:],[(1,counts[1]-1),(0,counts[0]-1)])
        self.assertEqual(items[:12],[(1,i) for i in range(12)])
        for k,count in enumerate(counts):
            self.assertEqual([i for kind,i in items if k==kind],
                             list(loot._visible_indices(k,count)))
        self.assertEqual(loot._stack(order,(counts[0],0)),((0,counts[0]),))

    def test_card_pyramid_has_a_centered_tip_at_every_complete_row(self):
        for depth in range(loot._DEPTHS):
            rows = {}
            for i, (x, y) in enumerate(loot._tier(1, depth)):
                rows.setdefault(y, []).append(x)
                if i+1 != len(rows)*(len(rows)+1)//2:
                    continue
                center = (min(rows[max(rows)])+max(rows[max(rows)]))/2
                for n, height in enumerate(sorted(rows), 1):
                    line = rows[height]
                    self.assertEqual(len(line), n)
                    self.assertAlmostEqual((min(line)+max(line))/2, center, delta=1)
            self.assertEqual(sum(map(len,rows.values())),len(loot._SURFACE[1]))
            self.assertEqual(len(rows[min(rows)]),1)

    def test_quartz_alone_fills_both_slopes_and_the_right_foot(self):
        for depth in range(loot._DEPTHS):
            rows = {}
            for x,y in loot._tier(0,depth):
                line = rows.setdefault(y,[])
                line.append(x)
                # 同一高度两侧同步生长，差距最多一颗。
                self.assertLessEqual(abs(sum((p>1070)-(p<1070) for p in line)),1)
            lengths = [len(rows[y]) for y in sorted(rows)]
            self.assertEqual(lengths[0],1)
            self.assertTrue(all(a<b for a,b in zip(lengths,lengths[1:])))
            for line in rows.values():
                self.assertAlmostEqual((min(line)+max(line))/2,1070,delta=1)
        for cards in (0,1,6):
            image = view.render(state(120,cards),4)
            empty = view.render(state(12,cards),4)
            right = ImageChops.difference(image,empty).crop((738,359,837,425))
            self.assertGreater(sum(right.getchannel('R').histogram()[31:]),1800)

    def test_rendered_piles_have_two_slopes_even_when_heavily_layered(self):
        for kind in (0,1):
            for count in (15,28,45,78,108,190,900,10**12):
                counts = (0,count) if kind else (count,0)
                alpha = loot._settled(view._asset,(),counts,912/1822,12,432).getchannel('A')
                l,top,r,bottom = alpha.getbbox()
                def span(f):
                    y = round(top+(bottom-top)*f)
                    return alpha.crop((0,y-2,912,y+2)).getbbox()[::2]
                tip, mid, base = map(span,(.12,.50,.88))
                self.assertLess(base[0],mid[0],(kind,count))
                self.assertLess(mid[0],tip[0],(kind,count))
                self.assertGreater(base[1],mid[1],(kind,count))
                self.assertGreater(mid[1],tip[1],(kind,count))
                self.assertLess(abs(sum(tip)-sum(base))/2, (r-l)*.14)

    def test_every_drop_starts_on_a_real_piece_in_the_basin(self):
        for k, source in enumerate((loot._STONES, loot._CARDS)):
            for paired in (True, False):
                offset = 0 if paired else (loot._CARD_SHIFT if k else loot._SOLO_SHIFT)
                starts = [(x+offset,y,a,112 if k else 115) for x,y,a in source]
                for i in (*range(len(loot._SURFACE[k])*loot._DEPTHS), 902, 10**12):
                    launch = loot.Launch(0.,paired,i)
                    x,y,a,w = loot._landing(k,i)
                    origin = loot._pose(k,launch,y,0.)
                    self.assertIn(origin,starts)
                    self.assertLess(origin[1],y)
                    for v, target in zip(loot._pose(k,launch,y,1.), (x,y,a,w)):
                        self.assertAlmostEqual(v,target)
                    points = [loot._pose(k,launch,y,j/100) for j in range(101)]
                    xs = [p[0] for p in points]
                    ys = [p[1] for p in points]
                    self.assertGreaterEqual(min(ys),origin[1])
                    # 落到最外侧时仍在往下掉，不允许单独的水平滑行段。
                    for j in range(1,len(points)):
                        self.assertLessEqual(abs(xs[j]-xs[j-1]),
                                             1.45*max(0,ys[j]-ys[j-1])+1e-7)
                    if k:
                        self.assertEqual(ys,sorted(ys))
                        # 以起点和落点连线为基准，两侧都要有轻微飘动。
                        drift = [px-origin[0]-(x-origin[0])*(py-origin[1])/(y-origin[1])
                                 for px,py,*_ in points]
                        self.assertGreater(max(drift),2)
                        self.assertLess(min(drift),-2)
                    else:
                        self.assertGreater(ys[40]-ys[20],ys[20]-ys[0])
                        hit = round(loot._STONE_IMPACT*100)
                        self.assertEqual(ys[:hit+1], sorted(ys[:hit+1]))
                        self.assertEqual(set(ys[hit:hit+5]),{y})
                        self.assertLess(ys[84],ys[hit])
                        self.assertGreater(ys[-1],ys[84])
                        self.assertEqual(set(xs[hit:]), {x})

    def test_large_piles_stay_under_the_basin_and_keep_two_peaks(self):
        for layer in range(loot._DEPTHS):
            stones, cards = (loot._tier(k,layer) for k in (0,1))
            self.assertTrue(440<min(x for x,y in stones)<510)
            self.assertTrue(1620<max(x for x,y in stones)<1700)
            self.assertLess(max(x for x,y in cards),1600)
            self.assertLess(abs(min(stones,key=lambda p:p[1])[0]-loot._STONES[-1][0]),35)
            self.assertGreater(cards[-1][0],1250)
            for kind, sites in enumerate((stones,cards)):
                for i in range(len(sites)):
                    index = layer*len(sites)+i
                    x,y,_,_ = loot._landing(kind,index)
                    for paired in (True,False):
                        sx,sy,_,_ = loot._origin(kind,index,paired)
                        self.assertGreater(y-sy,65)
                        limit = (1 if paired else 1.15) if kind else (1.25 if paired else 1.42)
                        self.assertLess(abs(x-sx), limit*(y-sy))

    def test_motion_never_overlaps_status_or_leaves_widget(self):
        class Track:
            def alpha_composite(self, icon, pos):
                l,t,r,b = icon.getbbox()
                self.bounds = (pos[0]+l,pos[1]+t,pos[0]+r,pos[1]+b)
        frame = Track()
        for zoom in (.5,1,1.25,2,4):
            width,edge = round(228*zoom),round((view.HEIGHT-view.PANEL_HEIGHT)*zoom)
            for kind in (0,1):
                for i in (*range(60),174,239,352,353,508,799,10**12):
                    for paired in (True,False):
                        launch = loot.Launch(0.,paired,i)
                        for tick in (0,.15,.4,.65,.8,.91,1.):
                            loot._paint_item(frame,view._asset,kind,i,width/1822,round(3*zoom),edge,launch,tick)
                            l,t,r,b = frame.bounds
                            self.assertTrue(l>=0 and t>=0 and r<=width and b<=edge,
                                            (kind,i,zoom,tick,frame.bounds))

    def test_followup_awards_keep_origin_and_clock(self):
        spill = loot.Spill()
        spill.observe(state(12),0)
        spill.observe(state(13),.01)
        moving = view.render(state(13),drop=spill.frame(.28))
        spill.observe(state(14),.28)
        self.assertEqual(moving.tobytes(),view.render(state(14),drop=spill.frame(.28)).tobytes())
        spill.observe(state(15,7),.31)
        drop = spill.frame(.31)
        self.assertEqual(drop.falling,(3,1))
        self.assertEqual([x.paired for x in drop.launches[0]], [False,False,True])
        self.assertAlmostEqual(-drop.launches[0][0].start,.30)
        self.assertIsNone(spill.frame(2.6))

    def test_huge_awards_and_bursts_preserve_total_without_long_queue(self):
        spill = loot.Spill()
        spill.observe(state(12,6),0)
        for j in range(200):
            spill.observe(state(13+j,7+j),j*.003)
        total = 10**12
        spill.observe(state(total,total),.6)
        drop = spill.frame(.6)
        for k, seq in enumerate(drop.launches):
            self.assertLessEqual(len(seq), 70)
            self.assertLessEqual(seq[-1].start, loot._BURST + .001)
            self.assertEqual(seq[-1].index+1+loot._CAP[k],total)
            levels,start = loot._strata(k,total-loot._CAP[k])
            self.assertLess(len(levels),50)
            self.assertLess(total-loot._CAP[k]-start, 3*len(loot._SURFACE[k]))
        self.assertIsNone(spill.frame(2.8))
        spill.observe(state(total+1,total+1),3)
        self.assertEqual(spill.frame(3).falling,(1,1))
        self.assertEqual(spill.frame(3).resting,(total-12,total-6))
        spill.observe(state(2,1),3.1)
        self.assertIsNone(spill.frame(3.1))
