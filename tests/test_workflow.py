"""Explicit portfolio workflow; disposable SQLite and retained or mocked data only."""
import copy
import json
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from pathlib import Path
import shutil
import sqlite3
import threading
import time
import unittest
import uuid
from unittest.mock import patch
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication,QComboBox,QDialog,QLabel,QLineEdit,QPlainTextEdit,QPushButton,QTableWidget,QToolButton
import pyqtgraph as pg
import app
from data import load_data,validate_universe
from memory import connect,observe


class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.qt=QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder=app.HERE/'.layout-validation'/('workflow-'+uuid.uuid4().hex)
        self.folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree,self.folder)
        self.database=self.folder/'opportunity_explorer.sqlite3'
        self.w=app.create_window(self.database);self.w.show();self.qt.processEvents()
        self.addCleanup(self.close)

    def close(self):
        self.w.close();self.qt.aboutToQuit.emit();self.qt.aboutToQuit.disconnect()
        self.w.deleteLater();self.qt.processEvents()

    def wait(self):
        deadline=time.monotonic()+15
        while self.w.explorer_state['future'] is not None and time.monotonic()<deadline:
            self.qt.processEvents();time.sleep(.01)
        self.assertIsNone(self.w.explorer_state['future'])

    def button(self,text):
        return next(b for b in self.w.findChildren(QPushButton) if b.text()==text and b.isVisible())

    def example(self,name='solana_ecosystem'):
        return validate_universe(json.loads((app.HERE/'universes'/f'{name}.json').read_text(encoding='utf-8')))

    def saved(self,u,origin='RECONSTRUCTED'):
        dataset,bars,provenance=load_data(u,app.HERE,u['offline_cutoff_utc'],live=False)
        db=connect(self.database)
        try:return observe(db,u,dataset,bars,provenance,origin=origin)
        finally:db.close()

    def test_startup_explicit_examples_no_acquisition_or_writes(self):
        selector=self.w.findChild(QComboBox,'portfolio_selector')
        self.assertIsNone(selector.currentData());self.assertIsNone(self.w.explorer_state['record'])
        for name in ['solana_ecosystem','ai_semiconductors']:
            u=self.example(name)
            choice=next(selector.itemData(i) for i in range(1,selector.count()) if selector.itemData(i)['id']==u['id'])
            self.assertEqual(choice,u)
        for name in ['Acquire data && analyse','Analyse saved CSV','Edit portfolio','Browse observations','Export these results']:
            self.assertFalse(self.button(name).isEnabled())
            self.assertTrue(self.button(name).toolTip())
        with patch('app.load_data') as acquire,patch('app.observe') as calculate:
            self.w.explorer_run(True)
            for name in ['solana_ecosystem','ai_semiconductors']:
                self.w.explorer_select(self.example(name),app.HERE);self.wait()
                self.assertIsNone(self.w.explorer_state['record'])
                self.assertTrue(any(l.isVisible() and l.text()=='No observations yet' for l in self.w.findChildren(QLabel)))
                self.assertTrue(self.button('Acquire data && analyse').isEnabled())
            acquire.assert_not_called();calculate.assert_not_called()
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute('select count(*) from observations').fetchone()[0],0)
            self.assertEqual(db.execute('select count(*) from universe_revisions').fetchone()[0],0)
        db.close()

    def test_switch_clears_observation_selection_preview_and_export(self):
        u=self.example();record=self.saved(u)
        self.w.explorer_select(u,app.HERE);self.wait()
        self.assertEqual(self.w.explorer_state['record'],record)
        self.assertTrue(self.w.explorer_rolling_controls['assets'].selectedItems())
        self.w.explorer_select(self.example('ai_semiconductors'),app.HERE);self.wait()
        self.assertIsNone(self.w.explorer_state['record'])
        self.assertFalse(self.w.explorer_rolling_controls['assets'].selectedItems())
        self.assertEqual(self.w.findChild(QTableWidget,'journal_history_table').rowCount(),0)
        self.assertFalse(self.button('Export these results').isEnabled())
        for plot in self.w.findChildren(pg.PlotWidget):self.assertFalse(plot.asset_curves)

    def test_deterministic_selection_keeps_origins_and_offline_cutoff(self):
        u=self.example();a=self.saved(u,'RECORDED');b=self.saved(u,'RECONSTRUCTED')
        expected=max([a,b],key=lambda r:(r['cutoff_utc'],r['recorded_at_utc'],r['id']))
        self.close();self.w=app.create_window(self.database);self.w.show();self.qt.processEvents()
        self.assertFalse(self.w.explorer_state['selected']);self.assertIsNone(self.w.explorer_state['record'])
        with patch('app.load_data') as acquire,patch('app.observe') as calculate:
            self.w.explorer_select(u,app.HERE);self.wait()
            self.assertEqual(self.w.explorer_state['record'],expected)
            self.assertEqual(self.w.findChild(QLineEdit,'active_definition_cutoff').text(),u['offline_cutoff_utc'])
            acquire.assert_not_called();calculate.assert_not_called()

    def test_new_crypto_and_stocks_cancel_preserves_empty_startup(self):
        dialog=self.w.findChild(QDialog)
        for kind in ['Crypto','Stocks']:
            with patch('app.QInputDialog.getItem',return_value=(kind,True)):
                def cancel():
                    editor=self.w.findChild(QPlainTextEdit,'universe_definition_editor')
                    draft=validate_universe(json.loads(editor.toPlainText()))
                    self.assertEqual(draft['instruments'][0]['metadata']['asset_class'],'crypto' if kind=='Crypto' else 'equity')
                    dialog.reject()
                QTimer.singleShot(0,cancel);self.button('New portfolio').click()
            self.assertFalse(self.w.explorer_state['selected']);self.assertIsNone(self.w.explorer_state['record'])
            self.assertEqual(self.w.findChild(QPlainTextEdit,'universe_definition_editor').toPlainText(),'')
        with patch('app.QInputDialog.getItem',return_value=('Crypto',False)):
            self.button('New portfolio').click()
        self.assertFalse(self.w.explorer_state['selected'])

    def test_new_accept_and_edit_cancel_preserve_definition_and_cutoff(self):
        dialog=self.w.findChild(QDialog)
        for kind in ['Crypto','Stocks']:
            with patch('app.QInputDialog.getItem',return_value=(kind,True)):
                QTimer.singleShot(0,lambda:next(b for b in dialog.findChildren(QPushButton) if b.text()=='Use definition and cutoff').click())
                self.button('New portfolio').click();self.wait()
            self.assertTrue(self.w.explorer_state['selected'])
            editor=self.w.findChild(QPlainTextEdit,'universe_definition_editor');cutoff=self.w.findChild(QLineEdit,'active_definition_cutoff')
            before=(editor.toPlainText(),cutoff.text())
            def cancel():
                cutoff.setText('discard this');dialog.reject()
            QTimer.singleShot(0,cancel);self.button('Edit portfolio').click()
            self.assertEqual((editor.toPlainText(),cutoff.text()),before)

    def test_open_cancel_and_real_file_are_read_only(self):
        with patch('app.QFileDialog.getOpenFileName',return_value=('','')):
            self.button('Open file').click()
        self.assertFalse(self.w.explorer_state['selected'])
        with patch('app.QFileDialog.getOpenFileName',return_value=(str(app.HERE/'universes/ai_semiconductors.json'),'')),patch('app.load_data') as acquire:
            self.button('Open file').click();self.wait();acquire.assert_not_called()
        self.assertTrue(self.w.explorer_state['selected']);self.assertIsNone(self.w.explorer_state['record'])

    def test_busy_disables_all_portfolio_management_and_blocks_reentry(self):
        self.w.explorer_select(self.example(),app.HERE);self.wait()
        entered=threading.Event();release=threading.Event()
        def delayed(*args,**kwargs):
            entered.set();release.wait(5);raise RuntimeError('mock provider failure')
        with patch('app.load_data',side_effect=delayed),patch('app.QMessageBox.warning'):
            try:
                self.w.explorer_run(True)
                for name in ['New portfolio','Open file','Edit portfolio','Acquire data && analyse','Analyse saved CSV','Browse observations']:
                    self.assertFalse(self.button(name).isEnabled())
                pending=self.w.explorer_state['future'];self.w.explorer_run(False)
                self.assertIs(self.w.explorer_state['future'],pending)
            finally:release.set();self.wait()
        self.assertTrue(self.button('New portfolio').isEnabled());self.assertTrue(self.button('Acquire data && analyse').isEnabled())

    def test_historical_display_export_uses_displayed_identity_and_preserves_active(self):
        u=self.example();old=self.saved(u)
        current=copy.deepcopy(u);current['name']='Changed research portfolio'
        self.w.explorer_select(current,app.HERE);self.wait()
        editor=self.w.findChild(QPlainTextEdit,'universe_definition_editor');cutoff=self.w.findChild(QLineEdit,'active_definition_cutoff')
        cutoff.setText('2026-12-20T00:00:00+00:00');active=(editor.toPlainText(),cutoff.text())
        self.w.explorer_render(old);self.qt.processEvents()
        notice=self.w.findChild(QLabel,'displayed_definition_notice')
        self.assertTrue(notice.isVisible());self.assertIn('different portfolio definition',notice.text())
        self.assertEqual((editor.toPlainText(),cutoff.text()),active)
        with patch('app.QFileDialog.getExistingDirectory',return_value=str(self.folder/'export')):
            self.button('Export these results').click();self.wait()
        payload=json.loads((self.folder/'export'/old['id']/'observation.json').read_text(encoding='utf-8'))
        self.assertEqual(payload,old)
        with sqlite3.connect(self.database) as db:
            self.assertEqual(json.loads(db.execute('select payload_json from observations where id=?',(old['id'],)).fetchone()[0]),old)
        db.close()


if __name__=='__main__':unittest.main()
