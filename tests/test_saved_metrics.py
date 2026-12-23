"""Saved metric support is reported only when retained evidence confirms it."""
import copy
import unittest
from app import metric_history_support,quartile_cell,recent_matrix_correlation_same,CALCULATION_VERSION


def observation(hour,priors):
    symbols=['SOL','FARTCOIN','RAY','PUMP','BMT']
    return {'id':str(hour),'origin':'RECONSTRUCTED','comparison_key':'key','revision':'rev',
        'calculation_version':CALCULATION_VERSION,'cutoff_utc':f'2026-12-22T{hour:02d}:00:00+00:00',
        'recorded_at_utc':f'2026-12-22T{hour:02d}:01:00+00:00',
        'universe':{'id':'test','benchmark':'SOL','instruments':[{'symbol':s} for s in symbols]},
        'analytics':{'effective_session':'2026-12-21','ranking':symbols[1:],'comparable_prior_observations':priors,
            'metrics':{s:{'rank':None if s=='SOL' else i,'rank_change':0 if s!='SOL' else None,
                'previous_top_quartile_fraction':None if not priors or s=='SOL' else 1. if s=='FARTCOIN' else 0.} for i,s in enumerate(symbols)},
            'correlation_window':20,'correlations':{s:{'SOL':1. if s=='SOL' else .81234} for s in symbols},
            'divergence':{s:{'recent_correlation':.81234,'window_sessions':20} for s in symbols[1:]}}}


class SavedMetricsTests(unittest.TestCase):
    def test_verified_counts_percentages_and_single_session_span(self):
        a,b,current=observation(10,0),observation(11,1),observation(13,2)
        records=[a,b,current];original=copy.deepcopy(records)
        support=metric_history_support(current,records)
        self.assertTrue(support['verified']);self.assertEqual([r['id'] for r in support['priors']],['11','10'])
        text,tip=quartile_cell(current,'FARTCOIN',support)
        self.assertEqual(text,'100% (2 of 2)');self.assertIn('Earlier effective sessions: 1 known',tip)
        self.assertIn(b['cutoff_utc'],tip);self.assertEqual(quartile_cell(current,'BMT',support)[0],'0% (0 of 2)')
        self.assertEqual(records,original)

    def test_later_backfills_and_other_origins_do_not_manufacture_support(self):
        a,b,current=observation(10,0),observation(11,1),observation(13,2)
        backfill=copy.deepcopy(b);backfill['id']='later';backfill['recorded_at_utc']='2027-01-01T00:00:00+00:00'
        wrong_origin=copy.deepcopy(b);wrong_origin['origin']='RECORDED'
        support=metric_history_support(current,[a,backfill,wrong_origin,current])
        self.assertFalse(support['verified'])
        text,tip=quartile_cell(current,'FARTCOIN',support)
        self.assertEqual(text,'100% (support unverified)');self.assertNotIn('Support: 2 of 2',tip)
        current['calculation_version']='legacy-unknown'
        self.assertFalse(metric_history_support(current,[a,b,current])['verified'])

    def test_duplicate_cutoffs_latest_five_and_inconsistent_fraction(self):
        rows=[observation(hour,hour-1) for hour in range(1,8)];current=observation(9,5)
        duplicate=copy.deepcopy(rows[-1]);duplicate['id']='duplicate';duplicate['recorded_at_utc']='2026-12-22T07:02:00+00:00'
        support=metric_history_support(current,rows+[duplicate,current])
        self.assertTrue(support['verified']);self.assertEqual(len(support['priors']),5)
        self.assertEqual(support['priors'][0]['id'],'duplicate')
        current['analytics']['metrics']['FARTCOIN']['previous_top_quartile_fraction']=.4
        self.assertEqual(quartile_cell(current,'FARTCOIN',support)[0],'40% (support unverified)')
        current['analytics']['metrics']['FARTCOIN']['previous_top_quartile_fraction']=None
        self.assertEqual(quartile_cell(current,'FARTCOIN',support)[0],'—')

    def test_merge_requires_same_coefficient_and_declared_window(self):
        record=observation(13,2);self.assertTrue(recent_matrix_correlation_same(record))
        record['analytics']['divergence']['RAY']['window_sessions']=10
        self.assertFalse(recent_matrix_correlation_same(record))
        record['analytics']['divergence']['RAY']['window_sessions']=20
        record['analytics']['divergence']['RAY']['recent_correlation']=.7
        self.assertFalse(recent_matrix_correlation_same(record))
        record['universe']['benchmark']=None
        self.assertTrue(recent_matrix_correlation_same(record))


if __name__=='__main__':unittest.main()
