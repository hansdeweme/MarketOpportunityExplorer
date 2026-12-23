"""Historical heatmap labels preserve original sampled cohorts and leaders."""
import copy
import unittest
from app import historical_heatmap_summary

class HistoricalHeatmapTests(unittest.TestCase):
    def fixture(self):
        record={'universe':{'benchmark':'SOL','analytical_currency':'USD','instruments':[{'metadata':{'asset_class':'crypto'}}]}}
        result={'horizon':7,'benchmark':'SOL','relative':True,'sampling':'weekly','persistence':{'BMT':{},'WIF':{}},
            'rows':[{'session':'2026-11-23','cutoff_utc':'2026-11-24T00:00:00+00:00','ranking':['BMT','WIF'],'eligible_cohort':['BMT','WIF']},
                {'session':'2026-11-30','cutoff_utc':'2026-12-01T00:00:00+00:00','ranking':[],'eligible_cohort':[]}]}
        return record,result

    def test_hidden_leader_is_not_promoted_and_empty_samples_remain(self):
        record,result=self.fixture();original=copy.deepcopy(result)
        summary=historical_heatmap_summary(record,result,{'WIF'})
        self.assertEqual(summary['leader_labels'],['BMT (hidden)','Unavailable'])
        self.assertEqual(summary['title'],'Historical seven-session returns versus SOL')
        self.assertIn('2 weekly samples',summary['context']);self.assertIn('Reconstructed from retained prices',summary['context'])
        self.assertIn('2026-11-24T00:00:00+00:00',summary['dates'])
        self.assertIn('not ranks',summary['explanation']);self.assertIn('between adjacent rows',summary['explanation'])
        self.assertEqual(result,original)

    def test_equity_absolute_and_alternate_benchmark_follow_exploration(self):
        record,result=self.fixture();record['universe']['instruments'][0]['metadata']['asset_class']='equity'
        record['universe']['benchmark']='SPY';result['benchmark']='QQQ';result['horizon']=5
        summary=historical_heatmap_summary(record,result,{'BMT','WIF'})
        self.assertIn('versus QQQ',summary['title']);self.assertIn('completed trading sessions',summary['details'])
        self.assertEqual(summary['measure'],'Return minus QQQ · percentage points')
        self.assertIn('Stored observation benchmark: SPY',summary['details'])
        result['relative']=False
        summary=historical_heatmap_summary(record,result,set())
        self.assertIn('absolute returns',summary['title']);self.assertEqual(summary['measure'],'Absolute return · percent')
        self.assertIn('Green = gain',summary['key'])
        result['rows']=[]
        self.assertIn('No sampled sessions',historical_heatmap_summary(record,result,set())['context'])
        result['relative']=True;result['benchmark']=None
        self.assertIn('absolute returns',historical_heatmap_summary(record,result,set())['title'])

if __name__=='__main__':unittest.main()
