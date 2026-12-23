"""Card sizing and floating mouse/keyboard help, with disposable offline evidence."""
import json,os,shutil,time,unittest,uuid
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PyQt6.QtCore import QEvent,QPoint,Qt
from PyQt6.QtGui import QHelpEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication,QLabel,QTableWidget
from app import HERE,OverviewCard,create_window,overview_summary
from data import load_data,validate_universe
from memory import connect,observe


class OverviewCardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.qt=QApplication.instance() or QApplication([])

    def test_equal_compact_cards_bounded_help_and_stable_layout(self):
        folder=HERE/'.layout-validation'/('overview-cards-'+uuid.uuid4().hex);folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree,folder)
        database=folder/'opportunity_explorer.sqlite3'
        window=create_window(database);window.show();window.activateWindow();self.qt.processEvents()
        def close():
            window.close();self.qt.aboutToQuit.emit();self.qt.aboutToQuit.disconnect();window.deleteLater();self.qt.processEvents()
        self.addCleanup(close)
        def wait():
            deadline=time.monotonic()+15
            while window.explorer_state['future'] is not None and time.monotonic()<deadline:self.qt.processEvents();time.sleep(.01)
            self.assertIsNone(window.explorer_state['future'])
        cards=[window.findChild(OverviewCard,'overview_'+key+'_card') for key in ['benchmark','gaining','outperforming']]
        table=window.explorer_tabs.widget(0).findChild(QTableWidget)
        def geometry():return [c.geometry().getRect() for c in cards]+[table.geometry().getRect()]
        for name in ['solana_ecosystem','ai_semiconductors']:
            u=validate_universe(json.loads((HERE/'universes'/f'{name}.json').read_text(encoding='utf-8')))
            dataset,bars,provenance=load_data(u,HERE,u['offline_cutoff_utc'],live=False)
            db=connect(database)
            try:record=observe(db,u,dataset,bars,provenance,origin='RECONSTRUCTED')
            finally:db.close()
            window.explorer_select(u,HERE);wait()
            for width,height in [(1280,800),(1440,960)]:
                window.resize(width,height);self.qt.processEvents();baseline=geometry()
                self.assertEqual(len({c.height() for c in cards}),1)
                # The pre-change cards measured 128 logical px at both sizes.
                self.assertTrue(72<=cards[0].height()<=82)
                for card,values in zip(cards,overview_summary(record)['cards']):
                    self.assertEqual(card.accessibleName(),values[0]+': '+values[1])
                for repeat in range(3):
                    for card in cards:
                        for label in card.findChildren(QLabel):
                            QTest.mouseMove(label,label.rect().center());point=label.rect().center()
                            self.qt.sendEvent(label,QHelpEvent(QEvent.Type.ToolTip,point,label.mapToGlobal(point)))
                            self.qt.processEvents();popup=card.help_popup
                            self.assertTrue(popup.isVisible());self.assertEqual(popup.textFormat(),Qt.TextFormat.PlainText)
                            self.assertLessEqual(popup.width(),360);self.assertLessEqual(popup.minimumHeight(),14)  # Only padding and border.
                            self.assertEqual(popup.font().pixelSize(),13)
                            self.assertEqual(popup.height(),popup.heightForWidth(popup.width()))
                            self.assertEqual(geometry(),baseline)
                            self.qt.sendEvent(label,QEvent(QEvent.Type.Leave));self.assertFalse(popup.isVisible())
                for card in cards:
                    card.setFocus(Qt.FocusReason.TabFocusReason);self.qt.processEvents()
                    self.assertIs(self.qt.focusWidget(),card);self.assertTrue(card.help_popup.isVisible())
                    self.assertEqual(geometry(),baseline)
                    QTest.keyClick(card,Qt.Key.Key_Escape);self.assertFalse(card.help_popup.isVisible())
                # Direct moves between cards, without forcibly hiding the old help.
                for card in cards*3:
                    QTest.mouseMove(card,card.rect().center());point=card.rect().center()
                    self.qt.sendEvent(card,QHelpEvent(QEvent.Type.ToolTip,point,card.mapToGlobal(point)))
                    self.qt.processEvents()
                    self.assertEqual(sum(bool(c.help_popup and c.help_popup.isVisible()) for c in cards),1)
                    self.assertEqual(geometry(),baseline)
                QTest.mouseMove(window,QPoint(3,3));self.qt.processEvents()
            # Long, wrapped presentation strings and unavailable values may grow
            # naturally, but must remain equal-height and fully visible.
            for card in cards:
                card.findChild(QLabel,card.objectName().replace('_card','_label')).setText('Long benchmark / analytical currency label for comparison')
                card.findChild(QLabel,card.objectName().replace('_card','_value')).setText('Unavailable')
            for width,height in [(1280,800),(1440,960)]:
                window.resize(width,height);self.qt.processEvents()
                self.assertEqual(len({c.height() for c in cards}),1)
                for card in cards:
                    for label in card.findChildren(QLabel):self.assertGreaterEqual(label.height(),label.heightForWidth(label.width()))
            # Rendering/clearing saved results dismisses stale floating help.
            cards[0].showExplanation(cards[0].mapToGlobal(QPoint(0,cards[0].height())))
            window.explorer_render(record);self.assertFalse(cards[0].help_popup.isVisible())


if __name__=='__main__':unittest.main()
