"""Offline card geometry/hover reproducer; only a disposable database."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import json,time,uuid
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PyQt6.QtCore import QEvent,QPoint,Qt
from PyQt6.QtGui import QHelpEvent,QPainter
from PyQt6.QtWidgets import QApplication,QGroupBox,QLabel,QToolTip,QTableWidget
from PyQt6.QtTest import QTest
from app import create_window,HERE
from data import load_data,validate_universe
from memory import connect,observe

qt=QApplication([])
folder=HERE/'.layout-validation'/('cards-'+uuid.uuid4().hex);folder.mkdir(parents=True)
out=HERE/'docs'/'screenshots'/'overview-cards'/os.environ.get('CARD_PHASE','current');out.mkdir(parents=True,exist_ok=True)
database=folder/'opportunity_explorer.sqlite3'
w=create_window(database);w.show();qt.processEvents()
results=[]
def wait():
    deadline=time.monotonic()+30
    while w.explorer_state['future'] is not None and time.monotonic()<deadline:qt.processEvents();time.sleep(.01)
    assert w.explorer_state['future'] is None
    qt.processEvents()
def geometry():
    return [c.geometry().getRect() for c in cards]+[w.explorer_tabs.widget(0).findChild(QTableWidget).geometry().getRect()]
def tooltip():
    return next((v for v in qt.topLevelWidgets() if v.isVisible() and (v.objectName()=='overviewCardTooltip' or v.metaObject().className()=='QTipLabel')),None)
def hide():
    QToolTip.hideText()
    for v in qt.topLevelWidgets():
        if v.objectName()=='overviewCardTooltip':v.hide()
    QTest.qWait(20)
def capture(name,popup=None):
    pix=w.grab()
    if popup:
        painter=QPainter(pix);point=w.mapFromGlobal(popup.pos())
        painter.drawPixmap(point,popup.grab());painter.end()
    pix.save(str(out/(name+'.png')))
for name in ['solana_ecosystem','ai_semiconductors']:
    u=validate_universe(json.loads((HERE/'universes'/f'{name}.json').read_text(encoding='utf-8')))
    dataset,bars,provenance=load_data(u,HERE,u['offline_cutoff_utc'],live=False)
    db=connect(database);record=observe(db,u,dataset,bars,provenance,origin='RECONSTRUCTED');db.close()
    w.explorer_select(u,HERE);wait();w.explorer_tabs.setCurrentIndex(0)
    cards=[w.findChild(QGroupBox,'overview_'+key+'_card') for key in ['benchmark','gaining','outperforming']]
    for width,height in [(1280,800),(1440,960)]:
        w.resize(width,height);qt.processEvents();capture(f'{name}-{width}x{height}')
        baseline=geometry()
        for repeat in range(3):
            for i,card in enumerate(cards):
                for part in ['label','value','description']:
                    widget=card.findChild(QLabel,'overview_'+['benchmark','gaining','outperforming'][i]+'_'+part)
                    QTest.mouseMove(widget,widget.rect().center());qt.processEvents()
                    point=widget.rect().center()
                    qt.sendEvent(widget,QHelpEvent(QEvent.Type.ToolTip,point,widget.mapToGlobal(point)))
                    QTest.qWait(30);popup=tooltip()
                    assert geometry()==baseline,'Hover changed layout'
                    if repeat==0 and part=='value':
                        entry={'portfolio':name,'window':[width,height],'card':i,'card_height':card.height(),
                            'popup':[popup.width(),popup.height()] if popup else None,'popup_class':popup.metaObject().className() if popup else None,
                            'popup_font':popup.font().pixelSize() if popup else None,
                            'tooltip_length':len(widget.toolTip()),'geometry_stable':True}
                        results.append(entry)
                        capture(f'{name}-{width}x{height}-tooltip-{i}',popup)
                    hide();QTest.mouseMove(w,QPoint(3,3));qt.processEvents()
        if hasattr(cards[0],'setExplanation'):
            for card in cards:
                card.setFocus();qt.processEvents();assert tooltip() is not None,'Keyboard help unavailable'
                assert geometry()==baseline
                QTest.keyClick(card,Qt.Key.Key_Escape);qt.processEvents();assert tooltip() is None
    # Presentation-only stress: long wrapping labels and unavailable values.
    for key in ['benchmark','gaining','outperforming']:
        w.findChild(QLabel,'overview_'+key+'_label').setText('Long benchmark / analytical currency label for comparison')
        w.findChild(QLabel,'overview_'+key+'_value').setText('Unavailable')
    for width,height in [(1280,800),(1440,960)]:
        w.resize(width,height);qt.processEvents();capture(f'{name}-{width}x{height}-long-unavailable')
        assert len({c.height() for c in cards})==1
        for card in cards:
            for label in card.findChildren(QLabel):
                assert label.height()>=label.heightForWidth(label.width()),(label.objectName(),label.height(),label.heightForWidth(label.width()))
print(json.dumps(results,indent=2),flush=True)
(out/'measurements.json').write_text(json.dumps(results,indent=2),encoding='utf-8')
w.close();qt.aboutToQuit.emit();qt.aboutToQuit.disconnect();w.deleteLater();qt.processEvents()
