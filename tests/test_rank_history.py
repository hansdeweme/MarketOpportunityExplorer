"""Saved rank-chain filtering and evidence-depth presentation are read-only."""
import copy
import unittest
from app import compatible_rank_records,rank_history_samples,rank_history_summary,samples_without_eligible_ranks


def observation(origin='RECORDED',cutoff='2026-12-22T13:00:00+00:00',session='2026-12-21'):
    return {'id':cutoff+origin,'origin':origin,'comparison_key':'compatible-key','revision':'revision','cutoff_utc':cutoff,
        'universe':{'id':'test','primary_horizon':7,'benchmark':'SOL','instruments':[{'symbol':s,'metadata':{'asset_class':'crypto'}} for s in ['SOL','A','B']]},
        'analytics':{'effective_session':session,'metrics':{'SOL':{'rank':None},'A':{'rank':1},'B':{'rank':2}},'ranking':['A','B'],
            'memory_status':'COMPARABLE','breadth':{'configured':2},'metric_eligibility':{'A':{'ranking':{'status':'ELIGIBLE'}}}}}


class RankHistoryTests(unittest.TestCase):
    def test_chains_origins_comparison_keys_and_future_observations_stay_separate(self):
        current=observation();earlier=observation(cutoff='2026-12-22T12:00:00+00:00')
        reconstructed=observation('RECONSTRUCTED');wrong_key=copy.deepcopy(earlier);wrong_key['comparison_key']='other'
        future=observation(cutoff='2026-12-22T14:00:00+00:00')
        wrong_universe=copy.deepcopy(earlier);wrong_universe['universe']['id']='other'
        rows=[earlier,reconstructed,wrong_key,wrong_universe,current,future];original=copy.deepcopy(rows)
        self.assertEqual(compatible_rank_records(current,rows),[earlier,current])
        self.assertEqual(compatible_rank_records(reconstructed,rows),[reconstructed])
        self.assertEqual(rows,original)

    def test_empty_one_intraday_and_multi_session_depth(self):
        current=observation();samples=rank_history_samples(current,[current])
        summary=rank_history_summary(current,samples)
        self.assertIn('1 observation',summary[1]);self.assertIn('1 distinct effective session',summary[1])
        self.assertEqual(summary[2],'Insufficient session history to assess persistence.')
        earlier=observation(cutoff='2026-12-22T12:00:00+00:00')
        summary=rank_history_summary(current,rank_history_samples(current,[earlier,current]))
        self.assertIn('2 observations',summary[1]);self.assertIn('1 distinct effective session',summary[1])
        earlier['analytics']['effective_session']='2026-12-20'
        summary=rank_history_summary(current,rank_history_samples(current,[earlier,current]))
        self.assertIn('2 distinct effective sessions',summary[1]);self.assertEqual(summary[2],'')
        self.assertIn('No saved observations',rank_history_summary(current,[])[2])
        self.assertIn('0 observations',rank_history_summary(None,[])[1])

    def test_session_identifiers_not_acquisition_dates_and_missing_ranks_preserved(self):
        first=observation(cutoff='2026-12-20T13:00:00+00:00',session='2026-12-18')
        current=observation(cutoff='2026-12-21T13:00:00+00:00',session='2026-12-18')
        for entry in current['universe']['instruments']:entry['metadata']['asset_class']='equity'
        current['analytics']['metrics']['B']['rank']=None;current['analytics']['ranking']=['A']
        original=copy.deepcopy(current);samples=rank_history_samples(current,[first,current])
        self.assertEqual(samples[0]['ranks']['B'],2);self.assertIsNone(samples[1]['ranks']['B'])
        summary=rank_history_summary(current,samples)
        self.assertIn('1 distinct effective session',summary[1]);self.assertIn('completed trading sessions',summary[1])
        self.assertEqual(current,original)

    def test_retained_samples_keep_actual_sessions_cohort_gaps_and_read_only_origin(self):
        record=observation();result={'origin':'RECONSTRUCTED','horizon':7,'sampling':'weekly','relative':True,'benchmark':'SOL','persistence':{'A':{},'B':{}},
            'rows':[{'cutoff_utc':'2026-12-15T00:00:00+00:00','session':'2026-12-14','ranks':{'A':1,'B':2},'eligibility':{},'eligible_cohort':['A','B'],'cohort_note':'First sample','rank_changes':{}},
                {'cutoff_utc':'2026-12-22T00:00:00+00:00','session':'2026-12-21','ranks':{'A':1,'B':None},'eligibility':{},'eligible_cohort':['A'],'cohort_note':'Cohort changed','rank_changes':{}}]}
        original=copy.deepcopy(result);samples=rank_history_samples(record,result=result)
        self.assertIsNone(samples[1]['ranks']['B']);self.assertEqual(samples[1]['cohort'],['A'])
        summary=rank_history_summary(record,samples,True,result)
        self.assertIn('weekly historical session cutoffs',summary[0]);self.assertIn('RECONSTRUCTED',summary[1])
        self.assertIn('2 samples',summary[1]);self.assertIn('2 distinct effective sessions',summary[1]);self.assertEqual(result,original)

    def test_notice_uses_generated_cohorts_not_partial_missing_ranks(self):
        record=observation()
        samples=[{'cutoff_utc':'2026-12-15T00:00:00+00:00','session':'2026-12-14','cohort':['A'],
                  'ranks':{'A':1,'B':None},'eligibility':{'A':{'status':'ELIGIBLE'}}},
                 {'cutoff_utc':'2026-12-22T00:00:00+00:00','session':'2026-12-21','cohort':[],
                  'ranks':{'A':None,'B':None},'eligibility':{'A':{'status':'UNAVAILABLE','exclusion_reason':'Missing required historical observations'}}}]
        result={'horizon':7,'benchmark':'SOL','relative':True,'sampling':'weekly','persistence':{'A':{},'B':{}}}
        original=copy.deepcopy(samples)
        self.assertEqual(samples_without_eligible_ranks(samples),[samples[1]])
        summary=rank_history_summary(record,samples,True,result)
        self.assertIn('2 samples',summary[1]);self.assertIn('no eligible ranks (1 of 2)',summary[2])
        self.assertNotIn('no eligible ranks',rank_history_summary(record,samples[:1],True,result)[2])
        self.assertEqual(samples,original)


if __name__=='__main__':unittest.main()
