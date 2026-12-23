"""Correlation colours, coverage and ordering use stored coefficients and evidence."""
import copy
import unittest
from app import correlation_cell,correlation_coverage,correlation_order


def observation():
    symbols=['SOL','RAY','ZERO','MISSING']
    evidence={'available_observations':20,'expected_observations':20,'minimum_observations':5,
        'window_start':'2026-12-02','window_end':'2026-12-21','status':'ELIGIBLE','partial_coverage':False,'exclusion_reason':None}
    data={'metrics':{s:{} for s in symbols},'correlations':{s:{t:1. if s==t else 0. for t in symbols} for s in symbols},
        'metric_eligibility':{s:{'correlations':{t:copy.deepcopy(evidence) for t in symbols}} for s in symbols}}
    data['correlations']['RAY']['SOL']=.8123456789
    data['correlations']['MISSING']['SOL']=None
    data['metric_eligibility']['MISSING']['correlations']['SOL'].update(status='UNAVAILABLE',exclusion_reason='Correlation undefined for constant paired returns')
    return {'universe':{'benchmark':'SOL'},'analytics':data,'provenance':{'metadata':{s:{} for s in symbols}}}


class CorrelationTests(unittest.TestCase):
    def test_precision_complete_coverage_and_no_repeated_counts(self):
        record=observation();original=copy.deepcopy(record);cell=correlation_cell(record,'RAY','SOL')
        self.assertEqual(cell['text'],'0.81');self.assertFalse(cell['badge'])
        for text in ['RAY / SOL','0.8123456789','20/20','2026-12-02','2026-12-21','ELIGIBLE']:
            self.assertIn(text,cell['tooltip'])
        self.assertEqual(correlation_coverage(record,list(record['analytics']['metrics'])),'All pairs: 20/20 valid returns')
        self.assertEqual(record,original)

    def test_fixed_scale_zero_unavailable_and_muted_diagonal(self):
        record=observation();zero=correlation_cell(record,'ZERO','SOL');missing=correlation_cell(record,'MISSING','SOL')
        self.assertEqual(zero['text'],'0.00');self.assertEqual(zero['colour'],'#252d3b')
        self.assertEqual(missing['text'],'—');self.assertFalse(missing['valid']);self.assertNotEqual(missing['colour'],zero['colour'])
        self.assertIn('constant paired returns',missing['tooltip'])
        self.assertEqual(correlation_cell(record,'SOL','SOL')['colour'],'#252d3b')
        record['analytics']['correlations']['RAY']['SOL']=-1.
        self.assertEqual(correlation_cell(record,'RAY','SOL')['colour'],'#665080')
        record['analytics']['correlations']['RAY']['SOL']=1.
        self.assertEqual(correlation_cell(record,'RAY','SOL')['colour'],'#235975')

    def test_partial_unknown_and_reconstruction_evidence(self):
        record=observation();e=record['analytics']['metric_eligibility']['RAY']['correlations']['SOL']
        e.update(available_observations=17,partial_coverage=True)
        cell=correlation_cell(record,'RAY','SOL');self.assertIn('[17/20]',cell['text'])
        self.assertIn('Incomplete pair coverage',correlation_coverage(record,list(record['analytics']['metrics'])))
        record['provenance']['metadata']['SOL']={'provenance':{'reconstruction':[{'label':'Missing Coinbase candle: 19 Dec, 17:00 UTC Reconstructed'}]}}
        self.assertIn('Reconstructed',correlation_cell(record,'RAY','SOL')['tooltip'])
        record['analytics']['metric_eligibility']={}
        cell=correlation_cell(record,'RAY','SOL');self.assertIn('[?]',cell['text']);self.assertIn('Legacy',cell['tooltip'])

    def test_comparison_order_excludes_self_and_keeps_unavailable_last(self):
        record=observation();self.assertEqual(correlation_order(record,'SOL'),['RAY','ZERO','MISSING'])
        record['analytics']['correlations']['ZERO']['SOL']=-.2
        self.assertEqual(correlation_order(record,'SOL'),['RAY','ZERO','MISSING'])


if __name__=='__main__':unittest.main()
