"""Overview formatting uses only the displayed observation's stored measures."""
import copy
import unittest
from app import overview_summary


def observation():
    symbols=['SOL']+['TOKEN'+str(i) for i in range(11)]
    return {'origin':'RECORDED','universe':{'benchmark':'SOL','primary_horizon':7,'horizons':[1,7,30],
        'analytical_currency':'USD','instruments':[{'symbol':s,'metadata':{'asset_class':'crypto','quote_currency':'USD','price_basis':'raw'}} for s in symbols]},
        'analytics':{'breadth':{'positive':9,'outperforming':7,'eligible':11,'configured':11},
            'metrics':{s:{'returns_pct':{'7':3.8149 if s=='SOL' else None}} for s in symbols},
            'effective_session':'2026-12-21','metric_eligibility':{'TOKEN0':{'ranking':{'exclusion_reason':'Missing required historical observations'}}}},
        'provenance':{'metadata':{s:{} for s in symbols}}}


class OverviewTests(unittest.TestCase):
    def test_crypto_values_use_stored_breadth_without_counting_benchmark(self):
        record=observation();original=copy.deepcopy(record);summary=overview_summary(record)
        self.assertEqual([(c[0],c[1]) for c in summary['cards']],
            [('SOL return','+3.81%'),('Tokens gaining in USD','9 of 11'),('Tokens beating SOL','7 of 11')])
        self.assertEqual(summary['period'],'Period: 7 completed UTC days · Through 21 December 2026 · Coverage: 11 of 11 tokens')
        self.assertIn('TOKEN0: Missing required historical observations',summary['coverage_help'])
        self.assertIn('GAPPED',summary['coverage_help']);self.assertEqual(record,original)

    def test_equity_context_comes_from_displayed_observation(self):
        record=observation();u=record['universe'];u.update(benchmark='SPY',primary_horizon=5,horizons=[1,5,20],analytical_currency='EUR')
        u['instruments']=u['instruments'][:9];u['instruments'][0]['symbol']='SPY'
        for entry in u['instruments']:entry['metadata']['asset_class']='equity'
        record['analytics']['metrics']['SPY']={'returns_pct':{'5':-2.555}}
        record['analytics']['effective_session']='2025-01-02'
        record['analytics']['breadth'].update(eligible=6,configured=8,positive=0,outperforming=4)
        summary=overview_summary(record)
        self.assertEqual([(c[0],c[1]) for c in summary['cards']],
            [('SPY return','-2.56%'),('Stocks gaining in EUR','0 of 6'),('Stocks beating SPY','4 of 6')])
        self.assertEqual(summary['period'],'Period: 5 completed trading sessions · Through 2 January 2025 · Coverage: 6 of 8 stocks')
        self.assertIn('negative return',summary['cards'][2][2])

    def test_missing_and_zero_eligibility_are_not_zero_returns_or_zero_of_zero(self):
        record=observation();record['analytics']['metrics']['SOL']['returns_pct']['7']=None
        record['analytics']['breadth'].update(eligible=0,configured=11,positive=0,outperforming=0)
        summary=overview_summary(record)
        self.assertEqual([c[1] for c in summary['cards']],['Unavailable']*3)
        self.assertIn('Coverage: 0 of 11 tokens',summary['period'])
        record['analytics']['breadth']['configured']=0
        self.assertIn('Coverage: Unavailable',overview_summary(record)['period'])
        record['analytics']['breadth'].update(eligible=11,configured=11,positive=None,outperforming=None)
        self.assertEqual([c[1] for c in overview_summary(record)['cards']],['Unavailable']*3)
        record['analytics']['metrics']['SOL']['returns_pct']['7']=0
        self.assertEqual(overview_summary(record)['cards'][0][1],'+0.00%')

    def test_no_benchmark_and_reconstruction_are_separate_facts(self):
        record=observation();record['universe']['benchmark']=None
        record['origin']='RECONSTRUCTED';record['universe']['candle_reconstruction']='some-policy'
        summary=overview_summary(record)
        self.assertEqual(summary['cards'][0][1],'Not applicable')
        self.assertEqual(summary['cards'][2][1],'Not applicable')
        self.assertEqual(summary['cards'][1][1],'9 of 11')
        self.assertFalse(summary['affected'])
        record['origin']='RECORDED'
        record['provenance']['metadata']['TOKEN0']={'provenance':{'reconstruction':[{'label':'Missing Coinbase candle: 19 Dec, 17:00 UTC Reconstructed'}]}}
        self.assertIn('TOKEN0',overview_summary(record)['affected'])


if __name__=='__main__':unittest.main()
