"""Disposable offline visual validation; never opens the operational store."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import json
import time
import uuid
from pathlib import Path
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication,QDialog,QTabWidget,QPushButton,QToolTip
from app import create_window,HERE
from memory import connect,observe
from data import load_data,validate_universe

qt=QApplication([])
folder=HERE/'.layout-validation'/('visual-'+uuid.uuid4().hex)
folder.mkdir(parents=True,exist_ok=True)
database=folder/'opportunity_explorer.sqlite3'
screens=HERE/'docs'/'screenshots'/os.environ.get('EXPLORER_SCREENSHOT_FOLDER','restyle');screens.mkdir(parents=True,exist_ok=True)
w=create_window(database);w.show()
def wait():
    deadline=time.monotonic()+60
    while w.explorer_state['future'] is not None and time.monotonic()<deadline:
        qt.processEvents();time.sleep(.01)
    assert w.explorer_state['future'] is None
    qt.processEvents()
def shot(name):
    for width,height in [(1280,800),(1440,960)]:
        w.resize(width,height);qt.processEvents()
        assert w.width()==width,(name,w.width(),width)
        w.grab().save(str(screens/f'{name}-{width}x{height}.png'))
shot('startup')
empty=json.loads((HERE/'universes/solana_ecosystem.json').read_text(encoding='utf-8'));empty['id']='empty-visual-portfolio'
w.explorer_select(empty,HERE);wait();shot('no-observations')
records=[]
for name in ['solana_ecosystem','ai_semiconductors']:
    u=validate_universe(json.loads((HERE/'universes'/f'{name}.json').read_text(encoding='utf-8')))
    dataset,bars,provenance=load_data(u,HERE,u['offline_cutoff_utc'],live=False)
    db=connect(database)
    record=observe(db,u,dataset,bars,provenance,origin='RECONSTRUCTED');db.close();records.append(record)
    with patch('app.load_data',side_effect=AssertionError('Selection must never acquire')):
        w.explorer_select(u,HERE);wait()
    assert w.explorer_state['record']==record
    w.explorer_tabs.setCurrentIndex(0);shot(name+'-overview')
    if name=='solana_ecosystem':
        w.explorer_tabs.setCurrentIndex(1);shot('performance')
    print(name,'rendered',flush=True)
if os.environ.get('PILOT_ONLY')!='1':
    u=records[0]['universe'];w.explorer_select(u,HERE);wait()
    w.explorer_rolling();wait()
    for index,name in [(1,'performance'),(2,'rotation'),(3,'recovery'),(4,'history')]:
        w.explorer_tabs.setCurrentIndex(index)
        sub=w.explorer_tabs.widget(index).findChild(QTabWidget)
        if sub:
            for i in range(sub.count()):
                sub.setCurrentIndex(i);shot(name+'-'+str(i))
        else:shot(name)
    current=json.loads(json.dumps(u));current['name']='Current research definition'
    w.explorer_select(current,HERE);wait();w.explorer_render(records[0]);w.explorer_tabs.setCurrentIndex(0);shot('historical-definition')
    dialog=w.findChild(QDialog);dialog.show();qt.processEvents();dialog.grab().save(str(screens/'portfolio-editor.png'));dialog.hide()
    for template in ['solana_ecosystem','ai_semiconductors']:
        value=json.loads((HERE/'universes'/f'{template}.json').read_text(encoding='utf-8'));w.explorer_select(value,HERE);wait()
        dialog.show();qt.processEvents();dialog.grab().save(str(screens/f'{template}-editor.png'));dialog.hide()
    w.explorer_tabs.setCurrentIndex(0)
    def capture_evidence():
        dialog=qt.activeModalWidget()
        if dialog:
            dialog.grab().save(str(screens/'instrument-evidence.png'));dialog.accept()
    QTimer.singleShot(100,capture_evidence)
    next(b for b in w.findChildren(QPushButton) if b.text()=='Inspect selected instrument metric windows / exclusions').click()
w.close();qt.aboutToQuit.emit();qt.aboutToQuit.disconnect();w.deleteLater();qt.processEvents()
print('Screenshots:',screens,flush=True)
