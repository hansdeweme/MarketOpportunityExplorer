"""Recovery presentation preserves stored precision, coverage and source provenance."""
import copy
import unittest
from app import recovery_metric_cell,recovery_metrics_order,recovery_unavailable_notice


def observation():
    metrics={s:{'drawdown_pct':-59.188898702708535,'max_drawdown_pct':-68.64607951305568,
        'recovery_fraction':fraction,'relative_recovery_pp':4.665997353180246,
        'keltner_reentry':condition,'technical_currency':'USDT'}
        for s,fraction,condition in [('SOL',.091107265,False),('BMT',.1377672385288733,False),
            ('NEAR',.13776,True),('ZERO',0.,False),('MISSING',None,None)]}
    evidence={'available_observations':126,'expected_observations':126,'status':'ELIGIBLE','exclusion_reason':None}
    return {'universe':{'benchmark':'SOL'},'analytics':{'metrics':metrics,'metric_eligibility':{'BMT':{'recovery_fraction':evidence}},'quality':{}},
        'provenance':{'metadata':{'BMT':{'status':{'status':'OK'},'provenance':{'upstream_status':{
            'status':'GAPPED','missing_internal_timestamps':['2026-12-19T17:00:00+00:00']},
            'reconstruction':[{'timestamp_utc':'2026-12-19T17:00:00+00:00','estimated_ohlc':{'close':.068},'method':'stored-method','left_utc':'2026-12-19T16:00:00+00:00','right_utc':'2026-12-19T18:00:00+00:00'}]}}}}}


class RecoveryMetricsTests(unittest.TestCase):
    def test_all_unavailable_notice_uses_actual_reasons_and_keeps_zero_available(self):
        record=observation()
        self.assertEqual(recovery_unavailable_notice(record),('',''))
        for symbol,metric in record['analytics']['metrics'].items():
            for field in ['drawdown_pct','max_drawdown_pct','recovery_fraction','relative_recovery_pp']:metric[field]=None
            record['analytics']['metric_eligibility'][symbol]={'recovery_fraction':{'status':'UNAVAILABLE','exclusion_reason':'Missing required historical observations'}}
        text,tip=recovery_unavailable_notice(record)
        self.assertIn('Recovery metrics unavailable: Missing required historical observations',text)
        self.assertIn('BMT · recovery_fraction',tip)
        record['analytics']['metric_eligibility']['BMT']['recovery_fraction']['exclusion_reason']='No drawdown in required window'
        text,_=recovery_unavailable_notice(record)
        self.assertIn('No drawdown in required window',text);self.assertIn('Missing required historical observations',text)
        record['analytics']['metric_eligibility']={}
        self.assertIn('No exclusion reason stored',recovery_unavailable_notice(record)[0])
        record['analytics']['metrics']['ZERO']['recovery_fraction']=0.
        self.assertEqual(recovery_unavailable_notice(record),('',''))

    def test_percentages_full_precision_and_distinct_false_zero_missing(self):
        record=observation();original=copy.deepcopy(record)
        self.assertEqual([recovery_metric_cell(record,'BMT',col)[0] for col in range(1,6)],['−59.19','−68.65','13.8%','+4.67','Not met'])
        self.assertIn(repr(record['analytics']['metrics']['BMT']['recovery_fraction']),recovery_metric_cell(record,'BMT',3)[1])
        self.assertEqual(recovery_metric_cell(record,'ZERO',3)[0],'0.0%')
        self.assertFalse(recovery_metric_cell(record,'ZERO',3)[2])
        self.assertEqual(recovery_metric_cell(record,'MISSING',3)[0],'—')
        self.assertTrue(recovery_metric_cell(record,'MISSING',3)[2])
        self.assertEqual(recovery_metric_cell(record,'NEAR',5)[0],'Met')
        self.assertEqual(recovery_metric_cell(record,'MISSING',5)[0],'Unavailable')
        self.assertTrue(recovery_metric_cell(record,'MISSING',5)[2])
        self.assertEqual(record,original)

    def test_numeric_sort_uses_full_precision_missing_last_and_separate_benchmark(self):
        record=observation()
        self.assertEqual(recovery_metrics_order(record),['BMT','NEAR','ZERO','MISSING','SOL'])
        self.assertEqual(recovery_metrics_order(record,3,False),['ZERO','NEAR','BMT','MISSING','SOL'])
        for col,field in [(1,'drawdown_pct'),(2,'max_drawdown_pct'),(4,'relative_recovery_pp')]:
            record['analytics']['metrics']['MISSING'][field]=None
            record['analytics']['metrics']['NEAR'][field]=-1.123456
            record['analytics']['metrics']['ZERO'][field]=0.
            for descending in [True,False]:
                order=recovery_metrics_order(record,col,descending)
                self.assertEqual(order[-2:],['MISSING','SOL'])
                values=[record['analytics']['metrics'][s][field] for s in order[:-2]]
                self.assertEqual(values,sorted(values,reverse=descending))
        record['universe']['benchmark']=None
        self.assertEqual(recovery_metric_cell(record,'BMT',4)[0],'—')
        self.assertIn('Not applicable',recovery_metric_cell(record,'BMT',4)[1])
        self.assertEqual(recovery_metrics_order(record,4),sorted(record['analytics']['metrics']))

    def test_coverage_counts_session_closes_and_keeps_original_gaps_separate_from_estimates(self):
        record=observation();text,tip,missing=recovery_metric_cell(record,'BMT',6)
        self.assertIn('126/126 session closes',text);self.assertIn('Estimates used',text)
        self.assertIn('original_source_status',tip);self.assertIn('GAPPED',tip);self.assertIn('retained_input_status',tip)
        self.assertIn('source_candle_estimates_used',tip);self.assertIn('estimated_ohlc',tip)
        self.assertIn('not recovered exchange candles',tip);self.assertIn('2026-12-19T17:00:00+00:00',tip)
        self.assertFalse(missing)
        record['provenance']['metadata']['BMT']['provenance']['reconstruction']=[]
        self.assertNotIn('Estimates used',recovery_metric_cell(record,'BMT',6)[0])
        self.assertEqual(recovery_metric_cell(record,'MISSING',6)[0],'Unavailable')


if __name__=='__main__':unittest.main()
