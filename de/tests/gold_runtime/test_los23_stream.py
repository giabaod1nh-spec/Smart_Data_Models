import unittest
from pathlib import Path

from de.gold.tccs import build_inventory


NET = Path(__file__).resolve().parents[3] / 'Visualize/Visualize/intersection.net.xml'


class StreamTest(unittest.TestCase):
    def test_current_network(self):
        data = build_inventory(NET)
        self.assertTrue(data['profile_matches_network'], (data['network_sha256'], data['topology_digest']))
        self.assertEqual(len(data['lanes']), 23)

    def setUp(self):
        from tempfile import TemporaryDirectory
        from shutil import copyfile
        from de.los23.minutes import MinuteCapture
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / 'run-a' / 'los23'
        self.folder.mkdir(parents=True)
        for name in ('intersection.net.xml', 'intersection.rou.xml'):
            copyfile(NET.parent / name, self.folder / name)
        self.capture = MinuteCapture(self.folder, 1.0)

    def advance(self, end, vehicles=None, bad=None):
        c = self.capture
        for t in range(c.tick + 1, end + 1):
            signals = {k: (seq[(t-1) % 60],) for k, (_, seq) in c.signals.items()}
            if t == bad:
                signals.clear()
            states, routes = vehicles(t) if vehicles else ({}, {})
            c.sample(t, states, routes, signals, {'A': 'normal' if t < 40 else 'peak',
                                                   'D': 'incident' if t >= 61 else 'normal'}, 'FIXED')

    def test_closed_minutes_and_inventory(self):
        from de.gold_runtime.los23_stream import snapshot
        c = self.capture
        (lane, outgoing), (move,) = next((k, v) for k, v in c.choices.items()
                                         if len(v)==1 and v[0]['movement_direction']=='s'
                                         and v[0]['intersection_id']=='A')
        def vehicles(t):
            if t < 10 or t > 61:
                return {}, {}
            lid = lane if t <= 60 else move['internal_lane_ids'][0]
            return {'x': dict(lane=lid, vehicle_class='car', route_index=0)}, {'x':[c.edges[lane],outgoing]}
        self.advance(59, vehicles)
        self.assertFalse(list(self.folder.glob("minute-*")))
        self.advance(300, vehicles)
        data = snapshot(self.folder, 300)
        self.assertEqual(len(data['lanes']), 23)
        self.assertEqual(len(data['windows']), 6)
        first, second = data['windows'][:2]
        self.assertEqual(first['conditions']['A'], ['normal','peak'])
        self.assertEqual(second['conditions']['D'], ['incident'])
        def pick(w):
            return next(l for l in w['lanes'] if l['id']==lane)
        self.assertGreater(pick(first)['q'], 0)
        self.assertIsNotNone(pick(first)['los'], pick(first))
        self.assertEqual(pick(second)['served'], 1)
        self.assertIn('INITIAL_QUEUE', pick(second)['reasons'])
        self.assertEqual(data['windows'][-1]['end'], 300)

    def test_empty_needs_zero_occupancy_and_no_disruption(self):
        from de.gold_runtime.los23_stream import snapshot
        c = self.capture
        for tick in range(1,61):
            signals = {k: (seq[tick-1],) for k, (_, seq) in c.signals.items()}
            occupancy = {lane: {1: 0} for lane in c.edges}
            if tick == 30:
                occupancy.clear()
            c.sample(tick, {}, {}, signals, {'A':'normal'}, 'FIXED', occupancy=occupancy, occupancy_key=1)
        self.assertFalse(any(l.get('clear') for l in snapshot(self.folder,60)['lanes']))
        for tick in range(61,121):
            signals = {k: (seq[tick-61],) for k, (_, seq) in c.signals.items()}
            c.sample(tick, {}, {}, signals, {'A':'normal','B':'construction'}, 'FIXED',
                     occupancy=occupancy, occupancy_key=1)
        rows = snapshot(self.folder,120)['windows'][1]['lanes']
        self.assertTrue(all(l.get('clear') and not l['los'] for l in rows if l['node']=='A'))
        self.assertFalse(any(l.get('clear') for l in rows if l['node']=='B'))

    def test_waiting_vehicle_and_scenario_boundary(self):
        from de.gold_runtime.los23_stream import snapshot
        c = self.capture
        (lane, outgoing), _ = next((k,v) for k,v in c.choices.items()
                                    if len(v)==1 and v[0]['movement_direction']=='s'
                                    and v[0]['intersection_id']=='A')
        route = [c.edges[lane],outgoing]
        for t in range(1,181):
            signals = {k:(seq[(t-1)%60],) for k,(_,seq) in c.signals.items()}
            states = {'waiting':dict(lane=lane,vehicle_class='car',route_index=0,time_loss=1000+t)}
            c.sample(t,states,{'waiting':route},signals,{'A':'peak' if t>120 else 'normal'},'FIXED')
        rows = [next(l for l in w['lanes'] if l['id']==lane) for w in snapshot(self.folder,180)['windows']]
        self.assertTrue(rows[0]['los'])
        self.assertNotIn('estimate', rows[0])
        self.assertEqual(rows[1]['estimate']['source'], 'expanded')
        self.assertEqual(rows[1]['estimate']['seconds'],120)
        self.assertEqual(rows[2]['estimate'],dict(source='observed',vehicles=1,seconds=60,delay=60,los='D'))
        self.assertIsNone(rows[2]['los'])

    def test_extended_candidates_are_ordered_and_gaps_block_fallback(self):
        from de.los23.operational import annotate
        records = {t:dict(errors={},seen=['lane'],conditions={'A':['normal']},losses={'lane':{'x':15}})
                   for t in range(60,301,60)}
        attempts = []
        def candidate(start,end):
            attempts.append(end-start)
            return dict(lanes=[dict(id='lane',los='B' if start==0 else None,delay=30)])
        lane = dict(id='lane',node='A',los=None,reasons=['INITIAL_QUEUE'])
        w = dict(lanes=[lane],start=240,end=300,conditions={'A':['normal']})
        annotate(w,records,candidate)
        self.assertEqual(attempts,[120,180,300])
        self.assertEqual(lane.pop('estimate')['seconds'],300)
        lane['reasons'] = ['F5_OUTSIDE_DOMAIN']
        annotate(w,records,candidate)
        self.assertEqual(lane.pop('estimate')['source'],'observed')
        self.assertEqual(attempts,[120,180,300])
        records[300]['errors']={'*':['FRAME_GAP']}
        annotate(w,records,candidate)
        self.assertNotIn('estimate',lane)

    def test_first_minute_uses_only_post_warmup_observations(self):
        from de.los23.operational import annotate
        lane = dict(id='west', node='D', los=None, reasons=['INITIAL_QUEUE'])
        window = dict(start=120, end=180, lanes=[lane], conditions={'D':['normal']})
        records = {180: dict(errors={}, seen=['west'], losses={'west':{'car':0.78}})}
        annotate(window, records, lambda *_: self.fail("crossed warm-up"), warmup_end=120)
        self.assertEqual(lane.pop('estimate'), dict(source='observed', seconds=60,
                                                   vehicles=1, delay=0.78, los='A'))
        records[180]['losses'] = {}
        annotate(window, records, lambda *_: self.fail("crossed warm-up"), warmup_end=120)
        self.assertNotIn('estimate', lane)

    def test_fault_is_window_local(self):
        from de.gold_runtime.los23_stream import snapshot
        self.advance(120, bad=20)
        first, second = snapshot(self.folder, 120)['windows']
        self.assertIn('SIGNAL_MISMATCH', first['lanes'][0]['reasons'])
        self.assertNotIn('SIGNAL_MISMATCH', second['lanes'][0]['reasons'])

    def test_gold_publishes_new_boundary_once(self):
        from unittest.mock import Mock
        from de.gold_runtime.los23_stream import MinutePublisher
        gold = Mock(database='smart_traffic')
        gold.client.query.return_value.result_rows = []
        publisher = MinutePublisher()
        for end in (59, 60, 60, 120):
            self.advance(end)
            publisher.refresh(gold, self.folder.parent, lambda: True)
        self.assertEqual(gold.client.insert.call_count, 2)
        self.assertEqual(publisher.published, {'run-a':120})
        self.assertEqual(len({call.args[1][0][0] for call in gold.client.insert.call_args_list}), 1)

    def test_changed_demand_keeps_operational_minutes(self):
        import hashlib
        import json
        from unittest.mock import patch
        from de.los23.live import finish
        self.advance(60)
        run = self.folder.parent
        (self.folder/'demand-profile.json').write_text('{}')
        (self.folder/'capture.json').write_text(json.dumps(dict(
            simulation_run_id=run.name, source_hash=hashlib.sha256(b'{}').hexdigest())))
        (run/'runtime_events.jsonl').write_text('{"event_type":"demand_profile","profile_id":"peak"}')
        (run/'demand_research_final.json').write_text('{"condition":null}')
        with patch('de.gold.los23.publish') as final:
            finish(run)
            final.assert_not_called()
        self.assertTrue((self.folder/'minute-60.json').exists())

    def test_restart_does_not_duplicate_or_replace_a_newer_row(self):
        from unittest.mock import Mock
        from de.gold_runtime.los23_stream import MinutePublisher
        self.advance(60)
        gold = Mock(database='smart_traffic')
        gold.client.query.return_value.result_rows = [(120,)]
        MinutePublisher().refresh(gold, self.folder.parent, lambda: True)
        gold.client.insert.assert_not_called()
