"""Background progress, responsiveness and evidence integrity; no operational store."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import json
from pathlib import Path
import shutil
import sqlite3
import threading
import time
import unittest
import uuid
from unittest.mock import patch
import numpy as np
import pandas as pd
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication,QPushButton,QProgressBar,QLabel,QTableWidget,QComboBox
import app
from data import load_data,validate_universe
from memory import connect,observe
from hdw_market_data import CandleSeries


class BackgroundTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.qt=QApplication.instance() or QApplication([])

    def wait_for(self,predicate):
        deadline=time.monotonic()+5
        while not predicate() and time.monotonic()<deadline:
            self.qt.processEvents();time.sleep(.01)
        self.assertTrue(predicate())

    def test_background_jobs_progress_responsiveness_and_failure(self):
        folder=Path(__file__).resolve().parents[1]/'.layout-validation'/('jobs-'+uuid.uuid4().hex)
        folder.mkdir(parents=True);self.addCleanup(shutil.rmtree,folder)
        database=folder/'opportunity_explorer.sqlite3'
        u=validate_universe({'id':'test','name':'Test','benchmark':'SOL','horizons':[1,7],
            'primary_horizon':7,'lookback_days':10,'instruments':[
                {'symbol':s,'provider':'coinbase','market':s+'-USD','metadata':{'asset_class':'crypto',
                    'quote_currency':'USD','price_basis':'raw','calendar':'24/7-UTC'}} for s in ['SOL','HNT']]})
        index=pd.date_range('2026-12-12',periods=240,freq='h',tz='UTC');cutoff=pd.Timestamp('2026-12-22T00:00:00Z')
        movement=np.arange(240)*.1+np.sin(np.arange(240)/5)
        frame=pd.DataFrame({'open':100+movement,'high':102+movement,'low':99+movement,'close':101+movement,'volume':10.},index=index)
        sources={s:CandleSeries(s,s+'-USD','coinbase','1h',frame.copy(),cutoff) for s in ['SOL','HNT']}
        dataset,bars,provenance=load_data(u,folder,cutoff,sources=sources)
        db=connect(database);record=observe(db,u,dataset,bars,provenance,origin='RECORDED');db.close()
        w=app.create_window(database);w.explorer_select(u,folder);w.show()
        self.addCleanup(self.close_window,w)
        self.wait_for(lambda:w.explorer_state['future'] is None)
        self.assertEqual(w.explorer_state['record'],record)
        buttons={b.text():b for b in w.findChildren(QPushButton)}
        progress=w.findChild(QProgressBar,'analysisProgress')
        labels=lambda:' '.join(l.text() for l in w.statusBar().findChildren(QLabel))
        beats=[];heartbeat=QTimer();heartbeat.setInterval(10);heartbeat.timeout.connect(lambda:beats.append(1));heartbeat.start()
        self.addCleanup(heartbeat.stop)
        main_thread=threading.get_ident()
        def exercise(target,trigger,label):
            entered=threading.Event();release=threading.Event();original=getattr(app,target);threads=[]
            def delayed(*args,**kwargs):
                threads.append(threading.get_ident());entered.set();release.wait(5)
                return original(*args,**kwargs)
            with patch('app.'+target,side_effect=delayed),patch('app.load_data') as acquire:
                try:
                    trigger();self.wait_for(entered.is_set)
                    initial=len(beats)
                    self.wait_for(lambda:progress.isVisible())
                    self.assertGreater(len(beats),initial+2)
                    self.assertIn(label,labels())
                    self.assertFalse(buttons['Acquire data && analyse'].isEnabled())
                    self.assertFalse(buttons['Export these results'].isEnabled())
                    pending=w.explorer_state['future'];w.explorer_run(True)
                    self.assertIs(w.explorer_state['future'],pending)
                    acquire.assert_not_called()
                finally:release.set()
                self.wait_for(lambda:w.explorer_state['future'] is None)
            self.assertTrue(all(t!=main_thread for t in threads))
            self.assertIn('complete',labels())
            self.assertTrue(buttons['Acquire data && analyse'].isEnabled())
        selector=w.findChildren(QComboBox)[0]
        exercise('history',lambda:selector.activated.emit(selector.currentIndex()),'portfolio observation history')
        self.assertEqual(w.explorer_state['record'],record)
        exercise('rolling_rankings',w.explorer_rolling,'retained-history rankings')
        self.assertIn('rolling',w.explorer_state)
        history_table=next(t for t in w.explorer_tabs.widget(4).findChildren(QTableWidget))
        exercise('history',buttons['&Open observation'].click,'stored observation')
        self.assertEqual(w.explorer_state['record'],record)
        with patch('app.QFileDialog.getExistingDirectory',return_value=str(folder/'exports')):
            exercise('export_observation',buttons['Export these results'].click,'Writing observation')
        payload=json.loads((folder/'exports'/record['id']/'observation.json').read_text(encoding='utf-8'))
        self.assertEqual(payload,record)
        with patch('app.QFileDialog.getExistingDirectory',return_value=''):
            buttons['Export these results'].click();self.assertIsNone(w.explorer_state['future'])
        with patch('app.QFileDialog.getExistingDirectory',return_value=str(folder)),patch('app.export_observation',side_effect=OSError('Test write failure')),patch('app.QMessageBox.warning'):
            buttons['Export these results'].click()
            self.wait_for(lambda:w.explorer_state['future'] is None)
            self.assertIn('Export failed',labels());self.assertTrue(buttons['Export these results'].isEnabled())
        with sqlite3.connect(database) as check:
            rows=check.execute('select payload_json from observations').fetchall()
            self.assertEqual(len(rows),1);self.assertEqual(json.loads(rows[0][0]),record)
        check.close()

    def close_window(self,window):
        window.close();self.qt.aboutToQuit.emit();self.qt.aboutToQuit.disconnect()
        window.deleteLater();self.qt.processEvents()


if __name__=='__main__':unittest.main()
