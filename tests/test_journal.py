"""Research-journal filtering and opening preserve saved identity and active inputs."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import copy,json,shutil,sqlite3,time,unittest,uuid
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pandas as pd
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication,QComboBox,QTableWidget,QPushButton,QPlainTextEdit,QLineEdit,QLabel,QTextBrowser
import app
from data import load_data,validate_universe
from memory import connect,observe
from hdw_market_data import CandleSeries


def minimal(identity,cutoff='2026-12-22T13:00:00.000001+00:00',origin='RECONSTRUCTED',revision='rev'):
    return {'id':identity,'origin':origin,'revision':revision,'cutoff_utc':cutoff,'recorded_at_utc':'2026-12-22T14:00:00+00:00',
        'universe':{'benchmark':'SOL','primary_horizon':7,'instruments':[{'metadata':{'asset_class':'crypto'}}]},
        'analytics':{'effective_session':'2026-12-21','ranking':['BMT'],'breadth':{'eligible':11,'configured':11},'metrics':{},'comparable_prior_observations':2},
        'provenance':{'metadata':{'BMT':{}}}}


class JournalFactsTests(unittest.TestCase):
    def test_repeated_cutoffs_keep_identities_and_full_precision_order(self):
        a=minimal('a');b=minimal('b',origin='RECORDED');c=minimal('c',cutoff='2026-12-22T13:00:00.000002+00:00',revision='other')
        records=[a,b,c];before=copy.deepcopy(records)
        self.assertEqual(len(app.journal_records(records)),3)
        self.assertEqual(app.journal_records(records)[0]['id'],'c')
        self.assertEqual(app.journal_timestamp(a['cutoff_utc']),app.journal_timestamp(c['cutoff_utc']))
        self.assertEqual(app.journal_records(records,origin='RECORDED'),[b])
        self.assertEqual(len(app.journal_records(records,revision='rev')),2)
        c.pop('recorded_at_utc')
        self.assertEqual(app.journal_records(records,column=3,descending=False)[-1]['id'],'c')
        self.assertEqual(records[:2],before[:2])

    def test_summary_separates_origin_estimates_and_unavailable_legacy_fields(self):
        record=minimal('saved');text=app.journal_summary(record)
        self.assertIn('RECONSTRUCTED',text);self.assertIn('No source candle estimates documented',text)
        self.assertIn('Leader: BMT',text);self.assertIn('11 / 11 (benchmark excluded)',text)
        self.assertIn('Earlier comparable observations: 2',text)
        self.assertIn('Unavailable (metric eligibility not retained)',text)
        record['origin']='RECORDED';record['provenance']['metadata']['BMT']={'provenance':{'reconstruction':[{'label':'Missing candle <estimate>'}]}}
        text=app.journal_summary(record)
        self.assertIn('Estimates used: BMT',text);self.assertIn('&lt;estimate&gt;',text)
        legacy={'id':'old','universe':{},'analytics':{}}
        self.assertIn('Unavailable',app.journal_summary(legacy))
        self.assertEqual(app.journal_timestamp(None),'Unavailable')


class JournalInteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.qt=QApplication.instance() or QApplication([])

    def wait(self,w):
        deadline=time.monotonic()+10
        while w.explorer_state['future'] is not None and time.monotonic()<deadline:self.qt.processEvents();time.sleep(.01)
        self.assertIsNone(w.explorer_state['future'])

    def test_preview_filters_and_keyboard_open_do_not_adopt_definition_or_calculate(self):
        folder=Path(__file__).resolve().parents[1]/'.layout-validation'/('journal-test-'+uuid.uuid4().hex)
        folder.mkdir(parents=True);self.addCleanup(shutil.rmtree,folder)
        database=folder/'opportunity_explorer.sqlite3'
        u=validate_universe({'id':'test','name':'Current definition','benchmark':'SOL','horizons':[1,7],
            'primary_horizon':7,'lookback_days':10,'instruments':[{'symbol':s,'provider':'coinbase','market':s+'-USD',
                'metadata':{'asset_class':'crypto','quote_currency':'USD','price_basis':'raw','calendar':'24/7-UTC'}} for s in ['SOL','HNT']]})
        index=pd.date_range('2026-12-12',periods=240,freq='h',tz='UTC');cutoff=pd.Timestamp('2026-12-22T00:00:00Z')
        movement=np.arange(240)*.1+np.sin(np.arange(240)/5)
        frame=pd.DataFrame({'open':100+movement,'high':102+movement,'low':99+movement,'close':101+movement,'volume':10.},index=index)
        sources={s:CandleSeries(s,s+'-USD','coinbase','1h',frame.copy(),cutoff) for s in ['SOL','HNT']}
        dataset,bars,provenance=load_data(u,folder,cutoff,sources=sources)
        old=copy.deepcopy(u);old['name']='Earlier definition';old['primary_horizon']=1
        db=connect(database)
        previous=observe(db,old,dataset,bars,provenance,origin='RECORDED')
        observe(db,u,dataset,bars,provenance,origin='RECORDED')
        current=observe(db,u,dataset,bars,provenance,origin='RECONSTRUCTED')
        before=list(db.execute('select id,payload_json from observations order by id'));db.close()
        w=app.create_window(database);w.explorer_select(u,folder);w.show();self.addCleanup(self.close,w);self.wait(w)
        w.explorer_tabs.setCurrentIndex(4);self.qt.processEvents()
        table=w.findChild(QTableWidget,'journal_history_table');editor=w.findChild(QPlainTextEdit,'universe_definition_editor')
        cutoff_edit=w.findChild(QLineEdit,'active_definition_cutoff');active=(editor.toPlainText(),cutoff_edit.text())
        self.assertEqual(table.rowCount(),3)
        self.assertEqual(len({table.item(i,0).data(Qt.ItemDataRole.UserRole) for i in range(3)}),3)
        self.assertEqual(w.explorer_state['record'],current)
        with patch('app.load_data') as acquire,patch('app.observe') as calculate:
            row=next(i for i in range(3) if table.item(i,0).data(Qt.ItemDataRole.UserRole)==previous['id'])
            table.setCurrentCell(row,0);self.qt.processEvents()
            self.assertEqual(w.explorer_state['record'],current)
            self.assertIn('preview only',w.findChild(QLabel,'journal_preview_caption').text())
            self.assertIn('Primary horizon: 1',w.findChild(QTextBrowser,'journal_summary').toPlainText())
            with patch('app.QFileDialog.getExistingDirectory',return_value=str(folder/'preview-export')):
                next(b for b in w.findChildren(QPushButton) if b.text()=='Export these results').click();self.wait(w)
            exported=json.loads((folder/'preview-export'/current['id']/'observation.json').read_text(encoding='utf-8'))
            self.assertEqual(exported,current)
            table.setFocus();QTest.keyClick(table,Qt.Key.Key_Return);self.wait(w)
            self.assertEqual(w.explorer_state['record'],previous)
            self.assertEqual((editor.toPlainText(),cutoff_edit.text()),active)
            self.assertTrue(w.findChild(QLabel,'displayed_definition_notice').isVisible())
            origin=w.findChild(QComboBox,'journal_origin_filter');origin.setCurrentIndex(origin.findData('RECONSTRUCTED'));self.qt.processEvents()
            self.assertEqual(table.rowCount(),1);self.assertEqual(w.explorer_state['record'],previous)
            self.assertIn('hidden by the active filters',w.findChild(QLabel,'journal_displayed').text())
            revision=w.findChild(QComboBox,'journal_revision_filter');revision.setCurrentIndex(revision.findData(previous['revision']));self.qt.processEvents()
            self.assertEqual(table.rowCount(),0);self.assertFalse(w.findChild(QPushButton,'journal_open_observation').isEnabled())
            w.findChild(QPushButton,'journal_clear_filters').click();self.qt.processEvents();self.assertEqual(table.rowCount(),3)
            acquire.assert_not_called();calculate.assert_not_called()
        with sqlite3.connect(database) as check:
            self.assertEqual(list(check.execute('select id,payload_json from observations order by id')),[tuple(row) for row in before])
        check.close()

    def close(self,w):
        w.close();self.qt.aboutToQuit.emit();self.qt.aboutToQuit.disconnect();w.deleteLater();self.qt.processEvents()


if __name__=='__main__':unittest.main()
