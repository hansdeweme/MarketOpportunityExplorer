"""Deterministic tests for explicit synthetic Coinbase candle estimates."""
import copy
import unittest
import numpy as np
import pandas as pd
from data import reconstruct_coinbase_frame,COINBASE_RECONSTRUCTION,load_data,retained_data
from hdw_market_data import CandleSeries
from analytics import calculate


class ReconstructionTests(unittest.TestCase):
    def setUp(self):
        self.entry={'symbol':'HNT','provider':'coinbase','market':'HNT-USD',
            'metadata':{'asset_class':'crypto','quote_currency':'USD','price_basis':'raw','calendar':'24/7-UTC'}}
        self.cutoff=pd.Timestamp('2026-12-22T00:00:00Z')
        index=pd.date_range('2026-12-19',periods=24,freq='h',tz='UTC')
        self.frame=pd.DataFrame({'open':np.arange(24)+100.,'high':np.arange(24)+102.,
            'low':np.arange(24)+99.,'close':np.arange(24)+101.,'volume':10.},index=index)

    def test_isolated_midpoint_preserves_provider_rows_and_leaves_volume_unknown(self):
        gap=self.frame.index[17];raw=self.frame.drop(gap);saved=raw.copy(deep=True)
        result,evidence=reconstruct_coinbase_frame(raw,self.entry,self.cutoff,COINBASE_RECONSTRUCTION)
        pd.testing.assert_frame_equal(raw,saved)
        for field in ['open','high','low','close']:
            self.assertEqual(result.loc[gap,field],(raw.loc[gap-pd.Timedelta(hours=1),field]+raw.loc[gap+pd.Timedelta(hours=1),field])/2)
        self.assertNotIn('volume',result)
        self.assertIsNone(evidence[0]['volume'])
        self.assertEqual(evidence[0]['label'],'Missing Coinbase candle: 19 Dec, 17:00 UTC Reconstructed')
        pd.testing.assert_frame_equal(result.drop(gap),raw.drop(columns='volume'))

    def test_no_long_gaps_endpoints_other_providers_or_future_neighbours(self):
        for removed,provider,cutoff,policy in [([16,17],'coinbase',self.cutoff,COINBASE_RECONSTRUCTION),
            ([0,23],'coinbase',self.cutoff,COINBASE_RECONSTRUCTION),
            ([17],'binance',self.cutoff,COINBASE_RECONSTRUCTION),
            ([17],'coinbase',pd.Timestamp('2026-12-19T18:00:00Z'),COINBASE_RECONSTRUCTION),
            ([17],'coinbase',self.cutoff,None)]:
            raw=self.frame.drop(self.frame.index[removed]);entry=dict(self.entry,provider=provider)
            result,evidence=reconstruct_coinbase_frame(raw,entry,cutoff,policy)
            pd.testing.assert_frame_equal(result,raw);self.assertEqual(evidence,[])

    def test_metrics_and_identity_separate_from_unestimated_inputs(self):
        other=copy.deepcopy(self.entry);other.update(symbol='SOL',market='SOL-USD')
        u={'id':'test','name':'Test','benchmark':'SOL','horizons':[1,7], 'primary_horizon':7,
            'lookback_days':10,'instruments':[other,self.entry]}
        index=pd.date_range('2026-12-12',periods=240,freq='h',tz='UTC')
        frame=pd.DataFrame({'open':100.,'high':102.,'low':99.,'close':101.,'volume':10.},index=index)
        movement=np.arange(240)*.1+np.sin(np.arange(240)/5)
        for column in ['open','high','low','close']:frame[column]+=movement
        raw=frame.drop(pd.Timestamp('2026-12-19T17:00:00Z'))
        sources={s:CandleSeries(s,s+'-USD','coinbase','1h',f,self.cutoff) for s,f in [('SOL',frame),('HNT',raw)]}
        dataset,bars,provenance=load_data(u,'.',self.cutoff,sources=sources)
        baseline=calculate(u,dataset,bars)
        self.assertIsNone(baseline['metrics']['HNT']['rank'])
        estimated=dict(u,candle_reconstruction=COINBASE_RECONSTRUCTION)
        data2,bars2,p2=load_data(estimated,'.',self.cutoff,sources=sources)
        results=calculate(estimated,data2,bars2)
        self.assertIsNotNone(results['metrics']['HNT']['rank'])
        self.assertNotEqual(results['comparison_key'],baseline['comparison_key'])
        self.assertEqual(provenance['inputs'],p2['inputs'])
        replay,_=retained_data({'universe':estimated,'cutoff_utc':self.cutoff.isoformat(),'provenance':p2})
        pd.testing.assert_frame_equal(replay.histories['HNT'].frame,data2.histories['HNT'].frame)


if __name__=='__main__':unittest.main()
