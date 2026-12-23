"""Performance descriptions use the displayed evidence and preserve its periods."""
import copy
import unittest
from app import performance_summary,viewing_summary,recovery_summary


def observation():
    return {'cutoff_utc':'2026-12-21T13:25:00Z','universe':{'benchmark':'SOL','analytical_currency':'USD','primary_horizon':7,'horizons':[1,7,30,90],
        'instruments':[{'metadata':{'asset_class':'crypto','quote_currency':'USDT'}}]},
        'analytics':{'index_base_session':'2026-12-19','sessions':['2026-12-18','2026-12-19','2026-12-20'],'effective_session':'2026-12-20','correlation_window':20,
            'session_closes_utc':['2026-12-19T00:00:00Z','2026-12-20T00:00:00Z','2026-12-21T00:00:00Z'],
            'indexed':{'SOL':[None,100,120]},'relative_indexed':{'SOL':[None,100,100]}}}


class PerformanceHelpTests(unittest.TestCase):
    def test_recovery_context_and_reconstruction_use_displayed_evidence(self):
        record=observation();record['origin']='RECONSTRUCTED'
        record['provenance']={'metadata':{'SOL':{}}}
        record['universe']['instruments'][0]['metadata']['price_basis']='raw'
        record['analytics']['drawdowns']={'SOL':[0,None,-40]}
        original=copy.deepcopy(record);explanation,context,details,coverage=recovery_summary(record)
        self.assertIn('outperformance of SOL',explanation)
        self.assertIn('19 Dec 2026 00:00',context);self.assertIn('21 Dec 2026 00:00',context)
        self.assertIn('Analytical currency: USD',context);self.assertIn('Price basis: raw closes',context)
        self.assertIn('original loaded history',details)
        self.assertNotIn('Contains reconstructed candle estimates',coverage)
        self.assertEqual(record,original)
        record['provenance']['metadata']['SOL']={'provenance':{'reconstruction':[{'label':'Missing candle estimate'}]}}
        self.assertIn('Contains reconstructed candle estimates: SOL',recovery_summary(record)[3])
        record['universe']['benchmark']=None
        record['universe']['instruments'][0]['metadata']['asset_class']='equity'
        record['analytics']['drawdowns']['SOL']=[None]*3
        explanation,context,details,coverage=recovery_summary(record)
        self.assertIn('other assets',explanation);self.assertNotIn('outperformance of SOL',explanation)
        self.assertIn('trading-session schedule',details);self.assertIn('Unavailable drawdowns: SOL',coverage)

    def test_crypto_periods_and_actual_missing_marker(self):
        record=observation();original=copy.deepcopy(record);help=performance_summary(record)
        self.assertEqual(len(help),4)
        self.assertIn('token price performance',help[0][0]);self.assertIn('20% gain',help[0][0])
        self.assertIn('20 Dec 2026 00:00 – 21 Dec 2026 00:00',help[0][2]);self.assertNotIn('Session-close timestamps',help[0][1])
        self.assertIn('Currency: USD',help[0][1]);self.assertIn('outperformed SOL',help[1][0]);self.assertIn('Relative gains can occur while the asset’s USD price falls.',help[1][0])
        self.assertIn('1, 7, 30 and 90 completed UTC days',help[2][0])
        self.assertIn('percentage-point differences',help[2][0]);self.assertIn('— indicates an unavailable comparison',help[2][0])
        self.assertIn('Through 20 December 2026',help[2][1]);self.assertIn('Window: 20 completed UTC days',help[3][1])
        self.assertIn('marked cells show incomplete or unknown pair coverage',help[3][0])
        self.assertIn('Index base session: 19 December 2026',help[0][2])
        self.assertIn('Observation cutoff: 21 Dec 2026 13:25 UTC',help[0][2])
        self.assertIn('21 Dec 2026 00:00 UTC completes the 20 December 2026 UTC session',help[0][2])
        self.assertEqual(record,original)

    def test_visible_range_disclosure_keeps_original_close_base(self):
        import pandas as pd
        record=observation()
        bounds=[pd.Timestamp(v).timestamp() for v in ['2026-12-21T00:00:00Z','2026-12-22T00:00:00Z']]
        self.assertEqual(viewing_summary(record,bounds),'Viewing 21 Dec–22 Dec · Values remain indexed to 20 Dec = 100')
        later=[pd.Timestamp(v).timestamp() for v in ['2027-01-01T00:00:00Z','2027-01-02T00:00:00Z']]
        self.assertEqual(viewing_summary(record,later),'Viewing 1 Jan 2027–2 Jan 2027 · Values remain indexed to 20 Dec 2026 = 100')
        record['analytics']['index_base_session']=None
        self.assertIn('Index base unavailable',viewing_summary(record,bounds))

    def test_equities_and_historical_windows(self):
        record=observation();u=record['universe'];u.update(benchmark='SPY',analytical_currency='EUR',horizons=[5,20,60])
        u['instruments'][0]['metadata']['asset_class']='equity'
        record['analytics'].update(correlation_window=10,effective_session='2024-01-05')
        help=performance_summary(record)
        self.assertIn('Equity close timestamps follow',help[0][2]);self.assertIn('stock price performance',help[0][0]);self.assertIn('Currency: EUR',help[0][1])
        self.assertIn('outperformed SPY',help[1][0]);self.assertIn('asset’s EUR price falls',help[1][0]);self.assertIn('5, 20 and 60 completed trading sessions',help[2][0])
        self.assertIn('Through 5 January 2024',help[2][1]);self.assertIn('10 completed trading sessions',help[3][1])
        self.assertNotIn('SOL',' '.join(text for entry in help for text in entry))

    def test_no_benchmark_and_unavailable_chart_dates(self):
        record=observation();record['universe']['benchmark']=None;record['universe']['horizons']=[7]
        record['analytics']['indexed']={'SOL':[None,None,None]};record['analytics']['relative_indexed']={}
        help=performance_summary(record)
        self.assertIn('Session-close timestamps (UTC): Unavailable',help[0][2]);self.assertIn('no benchmark configured',help[1][0])
        self.assertIn('absolute token returns over 7 completed UTC days',help[2][0])
        self.assertIn('5% gain',help[2][0]);self.assertNotIn('percentage-point',help[2][0])
        self.assertIn('— indicates an unavailable return',help[2][0]);self.assertIn('Benchmark: None (absolute returns)',help[2][1])
        record['analytics'].pop('correlation_window');self.assertIn('legacy observation',performance_summary(record)[3][1])


if __name__=='__main__':unittest.main()
