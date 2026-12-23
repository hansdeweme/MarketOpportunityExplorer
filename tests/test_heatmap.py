"""Heatmap presentation preserves stored comparisons, precision and eligibility."""
import copy
import unittest
from app import heatmap_labels,heatmap_cell,heatmap_order


def observation():
    own={'available_observations':8,'expected_observations':8,'minimum_observations':8,'status':'ELIGIBLE',
        'window_start':'2026-12-14','window_end':'2026-12-21','partial_coverage':False,'exclusion_reason':None}
    paired=dict(own,available_observations=16,expected_observations=16,minimum_observations=16)
    return {'universe':{'benchmark':'SOL','primary_horizon':7,'horizons':[1,7,30,90],'analytical_currency':'USD',
        'instruments':[{'metadata':{'asset_class':'crypto','quote_currency':'USD'}}]},
        'analytics':{'metrics':{'TOKEN':{'returns_pct':{'7':16.82879},'relative_pp':{'7':13.01389}},
            'SOL':{'returns_pct':{'7':3.8149},'relative_pp':{'7':0.0}}},
            'metric_eligibility':{s:{'returns_pct':{'7':copy.deepcopy(own)},'relative_pp':{'7':copy.deepcopy(paired)}} for s in ['TOKEN','SOL']}},
        'provenance':{'metadata':{'TOKEN':{},'SOL':{}}}}


class HeatmapTests(unittest.TestCase):
    def test_short_headers_sort_and_direction_legend(self):
        headings,measure,sorting,key=heatmap_labels(observation())
        self.assertEqual(headings,['1 day','7 days','30 days','90 days'])
        self.assertEqual(measure,'Return minus SOL · percentage points')
        self.assertIn('Sorted by 7-day outperformance of SOL',sorting)
        self.assertIn('Green = ahead of SOL',key);self.assertIn('not magnitude',key)

    def test_signed_rounding_full_precision_and_all_existing_evidence(self):
        record=observation();original=copy.deepcopy(record)
        text,colour,tip=heatmap_cell(record,'TOKEN',7)
        self.assertEqual(text,'+13.01');self.assertEqual(colour,'#19443b')
        for value in ['16.82879%','3.8149%','13.01389 pp','8/8 session closes','16/16 session closes','2026-12-14','ELIGIBLE','Partial coverage: False']:
            self.assertIn(value,tip)
        self.assertEqual(record,original)
        record['analytics']['metrics']['TOKEN']['relative_pp']['7']=-.0451
        self.assertEqual(heatmap_cell(record,'TOKEN',7)[0],'−0.05')
        record['analytics']['metrics']['TOKEN']['relative_pp']['7']=-.000001
        tiny=heatmap_cell(record,'TOKEN',7)
        self.assertEqual(tiny[0],'−0.00');self.assertEqual(tiny[1],'#512d38')
        self.assertIn('-1e-06 pp',tiny[2])

    def test_missing_zero_and_neutral_benchmark(self):
        record=observation();cell=heatmap_cell(record,'SOL',7)
        self.assertEqual(cell[:2],('0.00','#252d3b'));self.assertIn('Benchmark row: reference only',cell[2])
        record['analytics']['metrics']['TOKEN']['relative_pp']['7']=None
        record['analytics']['metric_eligibility']['TOKEN']['relative_pp']['7'].update(status='UNAVAILABLE',exclusion_reason='Missing required historical observations')
        cell=heatmap_cell(record,'TOKEN',7)
        self.assertEqual(cell[0],'—');self.assertIn('Missing required historical observations',cell[2])
        record['analytics']['metrics']['SOL']['relative_pp']['7']=None
        self.assertEqual(heatmap_cell(record,'SOL',7)[:2],('—','#252d3b'))

    def test_numeric_sort_keeps_missing_last_and_benchmark_pinned(self):
        record=observation();metrics=record['analytics']['metrics'];metrics.pop('TOKEN')
        for symbol,value in [('TEN',10.),('TWO',2.),('NEGATIVE',-.05),('MISSING',None),('CLOSE_A',2.00001),('CLOSE_B',2.00002)]:
            metrics[symbol]={'relative_pp':{'7':value},'returns_pct':{'7':value}}
        original=copy.deepcopy(record)
        self.assertEqual(heatmap_order(record,7,True),['TEN','CLOSE_B','CLOSE_A','TWO','NEGATIVE','MISSING','SOL'])
        self.assertEqual(heatmap_order(record,7,False),['NEGATIVE','TWO','CLOSE_A','CLOSE_B','TEN','MISSING','SOL'])
        self.assertEqual(record,original)
        label=heatmap_labels(record,30,False)[2]
        self.assertIn('30-day outperformance of SOL',label);self.assertIn('lowest first',label)

    def test_equity_and_no_benchmark_wording(self):
        record=observation();u=record['universe'];u.update(benchmark='SPY',primary_horizon=5,horizons=[1,5,20])
        u['instruments'][0]['metadata']['asset_class']='equity'
        labels=heatmap_labels(record)
        self.assertEqual(labels[0],['1 session','5 sessions','20 sessions']);self.assertIn('5-session outperformance of SPY',labels[2])
        u.update(benchmark=None,primary_horizon=7,horizons=[1,7,30,90])
        self.assertIn('Absolute return · percent',heatmap_labels(record)[1])
        self.assertIn('Green = gain',heatmap_labels(record)[3])
        self.assertIn('No benchmark configured',heatmap_cell(record,'TOKEN',7)[2])


if __name__=='__main__':unittest.main()
