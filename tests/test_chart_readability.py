"""UI-only range/selection tests against a generated disposable observation."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import json,shutil,sqlite3,time,unittest,uuid
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pandas as pd
from PyQt6.QtCore import Qt,QDateTime,QPointF,QPoint
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication,QListView,QPushButton,QLabel,QTabWidget,QStyleOptionViewItem,QTableWidget
import pyqtgraph as pg
import app
from data import load_data,validate_universe
from memory import connect,observe
from hdw_market_data import CandleSeries


class ChartReadabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.qt=QApplication.instance() or QApplication([])

    def wait(self,window):
        deadline=time.monotonic()+10
        while window.explorer_state['future'] is not None and time.monotonic()<deadline:
            self.qt.processEvents();time.sleep(.01)
        self.assertIsNone(window.explorer_state['future'])

    def test_utc_axis_density_and_years(self):
        rank_axis=app.IntegerRankAxis(orientation='left')
        ranks=rank_axis.tickValues(11.5,.5,300)
        self.assertIn(1,ranks[0][1]);self.assertTrue(all(isinstance(value,int) for value in ranks[0][1]))
        axis=app.UTCDateAxis(orientation='bottom')
        start=pd.Timestamp('2026-08-01T00:00:00Z').timestamp();end=pd.Timestamp('2026-12-22T00:00:00Z').timestamp()
        narrow=axis.tickValues(start,end,400);wide=axis.tickValues(start,end,1000)
        self.assertEqual(len(wide),1);self.assertGreaterEqual(len(wide[0][1]),len(narrow[0][1]))
        labels=axis.tickStrings(wide[0][1],1,wide[0][0]);self.assertTrue(all(' ' in label for label in labels))
        cross=axis.tickValues(pd.Timestamp('2026-12-15T00:00:00Z').timestamp(),pd.Timestamp('2027-01-15T00:00:00Z').timestamp(),1000)
        labels=axis.tickStrings(cross[0][1],1,cross[0][0]);self.assertTrue(any('2026' in label for label in labels));self.assertTrue(any('2027' in label for label in labels))
        intraday=axis.tickValues(start,start+3600,1000)
        self.assertTrue(all(':' in label for label in axis.tickStrings(intraday[0][1],1,intraday[0][0])))

    def test_shared_visibility_and_viewport_preserve_values_cohort_and_evidence(self):
        folder=Path(__file__).resolve().parents[1]/'.layout-validation'/('chart-'+uuid.uuid4().hex)
        folder.mkdir(parents=True);self.addCleanup(shutil.rmtree,folder)
        database=folder/'opportunity_explorer.sqlite3'
        u=validate_universe({'id':'test','name':'Test','benchmark':'SOL','horizons':[1,7],
            'primary_horizon':7,'lookback_days':10,'instruments':[
                {'symbol':s,'provider':'coinbase','market':s+'-USD','metadata':{'asset_class':'crypto',
                    'quote_currency':'USD','price_basis':'raw','calendar':'24/7-UTC'}} for s in ['SOL','HNT']]})
        index=pd.date_range('2026-12-12',periods=240,freq='h',tz='UTC');cutoff=pd.Timestamp('2026-12-22T00:00:00Z')
        movement=np.arange(240)*.1+np.sin(np.arange(240)/5)
        frame=pd.DataFrame({'open':100+movement,'high':102+movement,'low':99+movement,'close':101+movement,'volume':10.},index=index)
        # Preserve a missing session in one series to exercise finite-only line connectivity.
        sources={s:CandleSeries(s,s+'-USD','coinbase','1h',frame.drop(index[100]) if s=='HNT' else frame.copy(),cutoff) for s in ['SOL','HNT']}
        dataset,bars,provenance=load_data(u,folder,cutoff,sources=sources)
        db=connect(database);record=observe(db,u,dataset,bars,provenance,origin='RECORDED');db.close()
        w=app.create_window(database);w.explorer_select(u,folder);w.show();self.addCleanup(self.close_window,w);self.wait(w)
        w.explorer_tabs.setCurrentIndex(1);w.resize(1280,800);self.qt.processEvents()
        plots=[w.findChild(pg.PlotWidget,name) for name in ['performance_indexed_plot','performance_relative_plot','recovery_drawdown_plot']]
        canonical=w.explorer_rolling_controls['assets'];views=[w.findChild(QListView,f'performance_asset_list_{i}') for i in range(2)]
        self.assertIs(views[0].selectionModel(),canonical.selectionModel());self.assertIs(views[1].selectionModel(),canonical.selectionModel())
        self.assertEqual(len(canonical.selectedItems()),2)
        snapshots=[{name:tuple(v.copy() for v in curve.getData()) for name,curve in plot.asset_curves.items()} for plot in plots]
        self.assertTrue(np.isnan(snapshots[0]['HNT'][1]).any())
        self.assertEqual(plots[0].asset_curves['HNT'].opts['connect'],'finite')
        self.assertGreater(plots[0].asset_curves['SOL'].opts['pen'].widthF(),plots[0].asset_curves['HNT'].opts['pen'].widthF())
        self.assertIsNone(plots[0].getPlotItem().legend)
        self.assertFalse(any(b.text()=='Reset selection' for b in w.findChildren(QPushButton)))
        option=QStyleOptionViewItem();index0=views[0].model().index(0,0)
        views[0].itemDelegate().initStyleOption(option,index0)
        self.assertEqual(option.checkState,Qt.CheckState.Checked)
        rectangle=views[0].visualRect(index0)
        QTest.mouseClick(views[0].viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,
            rectangle.topLeft()+QPoint(8,rectangle.height()//2))
        self.qt.processEvents();self.assertFalse(canonical.item(0).isSelected())
        views[0].itemDelegate().initStyleOption(option,index0)
        self.assertEqual(option.checkState,Qt.CheckState.Unchecked)
        self.assertTrue(all(not p.asset_curves['SOL'].isVisible() for p in plots))
        self.assertTrue(all(p.asset_curves['HNT'].isVisible() for p in plots))
        with patch('app.load_data') as acquire:
            w.explorer_rolling();self.wait(w);baseline=w.explorer_state['rolling']
            canonical.clearSelection();self.qt.processEvents()
            self.assertTrue(all('No assets selected' in p.asset_label.text() for p in plots))
            w.explorer_rolling();self.wait(w);self.assertEqual(w.explorer_state['rolling'],baseline)
            self.assertFalse(canonical.selectedItems());acquire.assert_not_called()
        page=w.explorer_tabs.widget(1).findChild(QTabWidget).widget(0)
        next(b for b in page.findChildren(QPushButton) if b.text()=='Select all').click()
        self.assertEqual(len(canonical.selectedItems()),2)
        plot=plots[0];full=plot.full_x_range;context=w.findChild(QLabel,'performance_context_0').text()
        left,right=full[0]+2*86400,full[1]-86400
        plot.range_from.setDateTime(QDateTime.fromMSecsSinceEpoch(int(left*1000),Qt.TimeSpec.UTC))
        plot.range_to.setDateTime(QDateTime.fromMSecsSinceEpoch(int(right*1000),Qt.TimeSpec.UTC))
        next(b for b in page.findChildren(QPushButton) if b.text()=='View range').click();self.qt.processEvents()
        np.testing.assert_allclose(plot.viewRange()[0],[left,right],atol=1)
        self.assertEqual(context,w.findChild(QLabel,'performance_context_0').text())
        self.assertEqual(plot.view_summary.text(),app.viewing_summary(record,[left,right]))
        self.assertIn('Values remain indexed to 13 Dec = 100',plot.view_summary.text())
        self.assertIn('Visible close-timestamp viewport',plot.calculation_label.text())
        next(b for b in page.findChildren(QPushButton) if b.text()=='Show full history').click();self.qt.processEvents()
        np.testing.assert_allclose(plot.viewRange()[0],full,atol=1)
        for p,snapshot in zip(plots,snapshots):
            for name,(x,y) in snapshot.items():
                xx,yy=p.asset_curves[name].getData();np.testing.assert_equal(xx,x);np.testing.assert_equal(yy,y)
        self.assertEqual(w.explorer_state['record'],record)
        next(b for b in page.findChildren(QPushButton) if b.text()=='Clear').click();self.assertFalse(canonical.selectedItems())
        next(b for b in page.findChildren(QPushButton) if b.text()=='Select all').click();self.assertEqual(len(canonical.selectedItems()),2)
        # Actual click on an isolated visible line must still identify the asset.
        canonical.item(1).setSelected(False);self.qt.processEvents();plot.autoRange();self.qt.processEvents()
        line=plot.asset_curves['SOL'];x,y=line.getData();i=len(x)//2
        point=plot.mapFromScene(plot.getViewBox().mapViewToScene(QPointF(x[i],y[i])))
        QTest.mouseMove(plot.viewport(),point);QTest.qWait(30)
        QTest.mouseClick(plot.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point);self.qt.processEvents()
        self.assertIn('Selected asset: SOL',plot.asset_label.text())
        relative=plots[1]
        w.explorer_tabs.widget(1).findChild(QTabWidget).setCurrentIndex(1)
        self.qt.processEvents();relative.autoRange();self.qt.processEvents()
        self.assertEqual(relative.getPlotItem().titleLabel.text,'Wealth relative to SOL · 100 = matching SOL')
        xw,yw=relative.asset_curves['SOL'].getData();j=len(xw)//2
        hover_point=relative.mapFromScene(relative.getViewBox().mapViewToScene(QPointF(xw[j],yw[j])))
        QTest.mouseMove(relative.viewport(),hover_point);QTest.qWait(120);self.qt.processEvents()
        self.assertIn('SOL · Session close (UTC):',relative.hover_readout.text())
        self.assertIn('Relative wealth: 100.000000',relative.hover_readout.text())
        self.assertIn(pd.Timestamp(xw[j],unit='s',tz='UTC').strftime('%d %b %Y %H:%M'),relative.hover_readout.text())
        self.assertTrue(relative.hover_marker.isVisible())
        self.assertAlmostEqual(relative.hover_marker.points()[0].pos().x(),float(xw[j]))
        np.testing.assert_equal(relative.asset_curves['SOL'].getData()[1],yw)
        QTest.mouseMove(relative.viewport(),QPoint(1,1));QTest.qWait(120);self.qt.processEvents()
        self.assertFalse(relative.hover_marker.isVisible())
        self.assertIn('Hover a line',relative.hover_readout.text())
        w.explorer_tabs.widget(1).findChild(QTabWidget).setCurrentIndex(0);self.qt.processEvents()
        plot.asset_button.click();self.qt.processEvents();self.assertFalse(views[0].isVisible())
        plot.asset_button.click();self.qt.processEvents();self.assertTrue(views[0].isVisible())
        # Header clicks change only the heatmap's display order and sort arrow.
        subtabs=w.explorer_tabs.widget(1).findChild(QTabWidget);subtabs.setCurrentIndex(2)
        heat=subtabs.widget(2).findChild(QTableWidget);header=heat.horizontalHeader()
        for col in [1,1,2]:
            previous=w.explorer_state['heatmap_sort'];horizon=u['horizons'][col-1]
            QTest.mouseClick(header.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,
                QPoint(header.sectionViewportPosition(col)+header.sectionSize(col)//2,header.height()//2))
            self.qt.processEvents()
            expected_direction=not previous[1] if previous[0]==horizon else True
            self.assertEqual(w.explorer_state['heatmap_sort'],(horizon,expected_direction))
            self.assertEqual(header.sortIndicatorSection(),col)
            self.assertTrue(heat.horizontalHeaderItem(2).font().bold())
            self.assertIn(str(horizon)+'-day',w.findChild(QLabel,'heatmap_sort').text())
            self.assertEqual(heat.item(heat.rowCount()-1,0).text(),'SOL (benchmark)')
        self.assertEqual(w.explorer_state['record'],record)
        subtabs.setCurrentIndex(0);self.qt.processEvents()
        # Recovery zoom keeps the original stored peaks/values and actual missing gaps.
        recovery=plots[2];w.explorer_tabs.setCurrentIndex(3);self.qt.processEvents()
        recovery_view=w.findChild(QListView,'recovery_asset_list')
        self.assertIs(recovery_view.selectionModel(),canonical.selectionModel())
        self.assertIsInstance(recovery.getAxis('bottom'),app.UTCDateAxis)
        self.assertIsNone(recovery.getPlotItem().legend)
        self.assertEqual(recovery.zero_line.value(),0)
        self.assertIn('0%',recovery.zero_line.label.toPlainText())
        self.assertIn('not necessarily outperformance of SOL',w.findChild(QLabel,'recovery_explanation').text())
        self.assertIn('Price basis: raw closes',w.findChild(QLabel,'recovery_context').text())
        recovery_page=w.explorer_tabs.widget(3).findChild(QTabWidget).widget(0)
        full=recovery.full_x_range;left,right=full[0]+2*86400,full[1]-86400
        recovery.range_from.setDateTime(QDateTime.fromMSecsSinceEpoch(int(left*1000),Qt.TimeSpec.UTC))
        recovery.range_to.setDateTime(QDateTime.fromMSecsSinceEpoch(int(right*1000),Qt.TimeSpec.UTC))
        next(b for b in recovery_page.findChildren(QPushButton) if b.text()=='View range').click();self.qt.processEvents()
        np.testing.assert_allclose(recovery.viewRange()[0],[left,right],atol=1)
        self.assertIn('Peaks retained from original loaded history',recovery.view_summary.text())
        for name,(x,y) in snapshots[2].items():
            xx,yy=recovery.asset_curves[name].getData();np.testing.assert_equal(xx,x);np.testing.assert_equal(yy,y)
            np.testing.assert_allclose(yy,np.array([np.nan if v is None else v for v in record['analytics']['drawdowns'][name]]),equal_nan=True)
        self.assertEqual(recovery.asset_curves['HNT'].opts['connect'],'finite')
        next(b for b in recovery_page.findChildren(QPushButton) if b.text()=='Show full history').click();self.qt.processEvents()
        np.testing.assert_allclose(recovery.viewRange()[0],full,atol=1)
        xr,yr=recovery.asset_curves['SOL'].getData();j=len(xr)//2
        point=recovery.mapFromScene(recovery.getViewBox().mapViewToScene(QPointF(xr[j],yr[j])))
        QTest.mouseMove(recovery.viewport(),point);QTest.qWait(120);self.qt.processEvents()
        self.assertIn('SOL · Session close (UTC):',recovery.hover_readout.text())
        self.assertIn(f'Drawdown: {yr[j]:.6f}%',recovery.hover_readout.text())
        self.assertIn(pd.Timestamp(xr[j],unit='s',tz='UTC').strftime('%d %b %Y %H:%M'),recovery.hover_readout.text())
        self.assertTrue(recovery.hover_marker.isVisible())
        QTest.mouseMove(recovery.viewport(),QPoint(1,1));QTest.qWait(120);self.qt.processEvents()
        self.assertFalse(recovery.hover_marker.isVisible())
        w.explorer_tabs.setCurrentIndex(1);self.qt.processEvents()
        # Long asset lists scroll inside the fixed panel rather than widening the window.
        panel_width=views[0].width()
        for i in range(48):canonical.addItem('EXTRA_ASSET_'+str(i))
        self.qt.processEvents()
        self.assertGreater(views[0].verticalScrollBar().maximum(),0)
        self.assertEqual(views[0].width(),panel_width)
        with sqlite3.connect(database) as check:
            rows=check.execute('select payload_json from observations').fetchall()
            self.assertEqual(len(rows),1);self.assertEqual(json.loads(rows[0][0]),record)
        check.close()

    def close_window(self,w):
        w.close();self.qt.aboutToQuit.emit();self.qt.aboutToQuit.disconnect();w.deleteLater();self.qt.processEvents()


if __name__=='__main__':unittest.main()
