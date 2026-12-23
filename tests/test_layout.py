"""Focused layout/dialog checks; always use a disposable Explorer database."""
import json
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import sqlite3
import uuid
import shutil
import unittest
import threading
import time
from unittest.mock import patch
from pathlib import Path
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QDialog, QPushButton, QLineEdit, QTabWidget, QTableWidget, QProgressBar, QLabel, QListView
from app import create_window


class LayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_subtabs_and_editor_cancel_never_save(self):
        folder = Path(__file__).resolve().parents[1] / '.layout-validation' / ('test-' + uuid.uuid4().hex)
        folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, folder)
        path = Path(folder) / 'opportunity_explorer.sqlite3'
        window = create_window(path)
        window.explorer_select(json.loads((Path(__file__).resolve().parents[1]/'universes/solana_ecosystem.json').read_text()),Path(__file__).resolve().parents[1])
        window.show()
        self.qt.processEvents()
        deadline=time.monotonic()+3
        while window.explorer_state['future'] is not None and time.monotonic()<deadline:
            self.qt.processEvents();time.sleep(.01)
        self.assertIsNone(window.explorer_state['future'])
        expected = {
            1: ['Indexed performance', 'Relative wealth', 'Return heatmap', 'Correlations'],
            2: ['Rank chart', 'Metrics', 'Historical heatmap'],
            3: ['Drawdown chart', 'Recovery metrics'],
        }
        for index, names in expected.items():
            sub = window.explorer_tabs.widget(index).findChild(QTabWidget)
            self.assertEqual([sub.tabText(i) for i in range(sub.count())], names)
        dialog = window.findChild(QDialog)
        dialog.show();self.qt.processEvents()
        instruments = dialog.findChild(QTableWidget)
        initial_height = instruments.height()
        self.assertGreater(initial_height, 180)
        dialog.resize(dialog.width(), dialog.height()+180)
        self.qt.processEvents()
        self.assertGreater(instruments.height(), initial_height)
        dialog.hide()
        chart_buttons = [b for b in window.findChildren(QPushButton) if b.text() == 'Choose assets']
        self.assertEqual(len(chart_buttons), 0)
        self.assertIsNotNone(window.findChild(QListView,'recovery_asset_list'))
        views=[view for view in window.findChildren(QListView) if view.objectName().startswith('performance_asset_list_')]
        self.assertEqual(len(views),2)
        self.assertIs(views[0].selectionModel(),views[1].selectionModel())
        cutoff = dialog.findChildren(QLineEdit)[0]
        original = cutoff.text()
        buttons = {b.text(): b for b in window.findChildren(QPushButton)}
        def cancel():
            cutoff.setText('discard this edit')
            dialog.reject()
        QTimer.singleShot(0, cancel)
        buttons['Edit portfolio'].click()
        self.assertEqual(cutoff.text(), original)
        QTimer.singleShot(0, buttons['Use definition and cutoff'].click)
        buttons['Edit portfolio'].click()
        deadline=time.monotonic()+3
        while window.explorer_state['future'] is not None and time.monotonic()<deadline:
            self.qt.processEvents();time.sleep(.01)
        with sqlite3.connect(path) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM universe_revisions').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM observations').fetchone()[0], 0)
        db.close()
        window.close()
        self.qt.aboutToQuit.emit();self.qt.aboutToQuit.disconnect()
        window.deleteLater()
        self.qt.processEvents()

    def test_manual_progress_stages_and_failure(self):
        folder=Path(__file__).resolve().parents[1]/'.layout-validation'/('progress-'+uuid.uuid4().hex)
        folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree,folder)
        window=create_window(folder/'opportunity_explorer.sqlite3');window.explorer_select(json.loads((Path(__file__).resolve().parents[1]/'universes/solana_ecosystem.json').read_text()),Path(__file__).resolve().parents[1]);window.show()
        acquisition=threading.Event();analysis=threading.Event()
        def load(*args,**kwargs):
            acquisition.wait(5)
            return None,None,None
        def observe(*args,**kwargs):
            analysis.wait(5)
            raise RuntimeError('Test provider failure')
        def wait_for(predicate):
            deadline=time.monotonic()+3
            while not predicate() and time.monotonic()<deadline:
                self.qt.processEvents();time.sleep(.01)
            self.assertTrue(predicate())
        wait_for(lambda:window.explorer_state['future'] is None)
        labels=lambda:' '.join(label.text() for label in window.statusBar().findChildren(QLabel))
        with patch('app.load_data',side_effect=load),patch('app.observe',side_effect=observe),patch('app.QMessageBox.warning'):
            try:
                window.explorer_run(True)
                bar=window.findChild(QProgressBar,'analysisProgress')
                self.assertEqual((bar.minimum(),bar.maximum()),(0,0))
                self.assertIn('Acquiring live data',labels())
                acquisition.set()
                wait_for(lambda:'Analysing data' in labels())
                self.assertIn('elapsed',labels())
                analysis.set()
                wait_for(lambda:window.explorer_state['future'] is None)
                self.assertIn('Observation failed',labels())
                self.assertEqual(bar.maximum(),1)
                live=next(b for b in window.findChildren(QPushButton) if b.text()=='Acquire data && analyse')
                self.assertTrue(live.isEnabled())
            finally:
                acquisition.set();analysis.set()
                window.close();self.qt.aboutToQuit.emit();self.qt.aboutToQuit.disconnect()
                window.deleteLater();self.qt.processEvents()


if __name__ == '__main__':
    unittest.main()
