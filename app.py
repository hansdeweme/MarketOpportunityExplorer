"""Manually operated Market Opportunity Explorer. Run python app.py."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import threading

import pandas as pd
from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QColor, QFont, QFontDatabase
from PyQt6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QTabWidget, QTableWidget, QTableWidgetItem, QFileDialog,
    QPlainTextEdit, QComboBox, QSplitter, QLineEdit, QMessageBox, QGroupBox,
    QSpinBox, QListWidget, QAbstractItemView, QFormLayout, QDialog, QScrollArea, QInputDialog)
import pyqtgraph as pg

from data import load_data, validate_universe, plain, retained_data
from analytics import rolling_rankings
from memory import connect, save_universe, history, observe

HERE = Path(__file__).resolve().parent


def export_observation(record, directory):
    directory = Path(directory) / record['id']
    directory.mkdir(parents=True, exist_ok=False)
    (directory/'observation.json').write_text(json.dumps(plain(record), indent=2, allow_nan=False), encoding='utf-8')
    with (directory/'comparisons.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.writer(stream)
        writer.writerow(['instrument', 'rank', 'rank_change', 'relative_pp', 'relative_momentum_pp_per_session', 'drawdown_pct', 'recovery_fraction', 'quality'])
        h = str(record['universe']['primary_horizon'])
        for symbol, row in record['analytics']['metrics'].items():
            writer.writerow([symbol, row['rank'], row['rank_change'], row['relative_pp'][h], row['relative_momentum_pp_per_session'], row['drawdown_pct'], row['recovery_fraction'], record['analytics']['quality'][symbol]['status']])
    (directory/'summary.md').write_text(f"# {record['universe']['name']}\n\nOrigin: {record['origin']}\n\nRecorded: {record['recorded_at_utc']}\n\nCutoff: {record['cutoff_utc']}\n\nRanking: {', '.join(record['analytics']['ranking']) or 'No comparable ranking'}\n\nPrimary horizon: {h} completed sessions.\n\nCalculation: {record['calculation_version']}\n", encoding='utf-8')
    return directory


def create_window(database):
    # Windows offscreen Qt does not enumerate installed system fonts.
    if not QFontDatabase.families():
        font_path=Path('C:/Windows/Fonts/segoeui.ttf')
        if font_path.exists():
            font_id=QFontDatabase.addApplicationFont(str(font_path))
            families=QFontDatabase.applicationFontFamilies(font_id)
            if families:QApplication.instance().setFont(QFont(families[0],10))
    window = QMainWindow()
    window.setWindowTitle('Market Opportunity Explorer')
    window.resize(1440, 960)
    window.setStyleSheet('QMainWindow{background:#f4f6fa;} QGroupBox{font-weight:600;} QPushButton{padding:7px 12px;} QTableWidget{background:white;gridline-color:#e2e8f0;} QHeaderView::section{background:#e8edf5;padding:6px;border:0;}')
    container = QWidget();layout = QVBoxLayout(container);window.setCentralWidget(container)
    heading = QLabel('Market Opportunity Explorer');heading.setStyleSheet('font-size:25px;font-weight:650;color:#18324b;')
    layout.addWidget(heading)
    layout.addWidget(QLabel('Comparative performance • leadership • recovery • recorded analytical history'))
    toolbar = QHBoxLayout();layout.addLayout(toolbar)
    choices = QComboBox();toolbar.addWidget(choices, 1)
    open_button = QPushButton('Open universe');save_button = QPushButton('Save definition')
    csv_button = QPushButton('Analyse CSV');live_button = QPushButton('Observe live');export_button = QPushButton('Export observation')
    for button in [open_button, save_button, csv_button, live_button, export_button]:toolbar.addWidget(button)
    new_button=QPushButton('New universe');toolbar.addWidget(new_button)
    status = QLabel('Open a universe; analysis runs only when requested.');status.setWordWrap(True);layout.addWidget(status)
    setup = QGroupBox('Universe definition and offline cutoff');setup.setCheckable(True);setup.setChecked(False)
    setup_layout = QVBoxLayout(setup);editor = QPlainTextEdit();editor.setMaximumHeight(220)
    cutoff_edit = QLineEdit();cutoff_edit.setPlaceholderText('Offline effective cutoff, e.g. 2026-11-25T22:00:00Z')
    setup_layout.addWidget(editor);setup_layout.addWidget(cutoff_edit);layout.addWidget(setup)
    editor.hide();cutoff_edit.hide();setup.toggled.connect(editor.setVisible);setup.toggled.connect(cutoff_edit.setVisible)
    form_widget=QWidget();form=QFormLayout(form_widget)
    form_scroll=QScrollArea();form_scroll.setWidgetResizable(True);form_scroll.setWidget(form_widget);form_scroll.setMinimumHeight(260);form_scroll.setMaximumHeight(350);setup_layout.insertWidget(0,form_scroll)
    fields={key:QLineEdit() for key in ['id','name','horizons','primary_horizon','analytical_currency','lookback_days','correlation_window']}
    for key,field in fields.items():form.addRow(key.replace('_',' ').capitalize(),field)
    asset_kind=QComboBox();asset_kind.addItems(['crypto','equity']);form.addRow('Asset class',asset_kind)
    benchmark_choice=QComboBox();benchmark_choice.setEditable(True);form.addRow('Benchmark (blank = absolute)',benchmark_choice)
    instruments_table=QTableWidget(0,5);instruments_table.setHorizontalHeaderLabels(['Symbol','Provider','Market','Native quote','Retained CSV (optional for live)'])
    instruments_table.setMaximumHeight(150);form.addRow('Instruments',instruments_table)
    instrument_buttons=QHBoxLayout();add_instrument=QPushButton('Add instrument');remove_instrument=QPushButton('Remove selected instrument')
    instrument_buttons.addWidget(add_instrument);instrument_buttons.addWidget(remove_instrument);form.addRow(instrument_buttons)
    calendar_choice=QComboBox();calendar_choice.addItem('Continuous UTC (crypto)',None)
    calendars_path=HERE/'calendars/definitions.json'
    if calendars_path.exists():
        for item in json.loads(calendars_path.read_text()):calendar_choice.addItem(item['name'],item)
    form.addRow('Verified calendar',calendar_choice)
    calendar_preview=QLabel();calendar_preview.setWordWrap(True);form.addRow(calendar_preview)
    import_calendar=QPushButton('Import session calendar CSV');form.addRow(import_calendar)
    apply_fields=QPushButton('Apply fields to definition JSON');form.addRow(apply_fields)
    form.addRow(QLabel('Advanced JSON below retains explicit conversion-series mappings. Apply fields before saving or analysing.'))
    form_scroll.hide();setup.toggled.connect(form_scroll.setVisible)
    tabs = QTabWidget();layout.addWidget(tabs, 1)
    widgets = {}
    titles = ['Universe overview', 'Performance comparison', 'Rotation explorer', 'Recovery explorer', 'Analytical history']
    for title in titles:
        page = QWidget();box = QVBoxLayout(page);tabs.addTab(page, title);widgets[title] = box
    overview = QLabel();overview.setWordWrap(True);widgets[titles[0]].addWidget(overview)
    rank_table = QTableWidget();widgets[titles[0]].addWidget(rank_table)
    evidence_button=QPushButton('Inspect selected instrument metric windows / exclusions');widgets[titles[0]].addWidget(evidence_button)

    def chart(title):
        plot = pg.PlotWidget(title=title, axisItems={'bottom':pg.DateAxisItem(orientation='bottom')})
        plot.setBackground('w');plot.showGrid(x=True, y=True, alpha=.12);plot.addLegend()
        return plot
    indexed_plot = chart('Indexed performance · 100 at common window start')
    relative_plot = chart('Benchmark-relative wealth index · 100 at common window start')
    heatmap = QTableWidget()
    heatmap.setMinimumHeight(140)
    widgets[titles[1]].addWidget(indexed_plot,2)
    widgets[titles[1]].addWidget(relative_plot,2)
    widgets[titles[1]].addWidget(heatmap,1)
    correlation_group=QGroupBox('Correlation matrix · paired observations / configured window');correlation_group.setCheckable(True);correlation_group.setChecked(False)
    correlation_table=QTableWidget();correlation_table.setMaximumHeight(180);correlation_table.hide()
    correlation_layout=QVBoxLayout(correlation_group);correlation_layout.addWidget(correlation_table)
    correlation_group.toggled.connect(correlation_table.setVisible);widgets[titles[1]].addWidget(correlation_group)
    rotation_label = QLabel();rotation_label.setWordWrap(True);widgets[titles[2]].addWidget(rotation_label)
    rotation_table = QTableWidget();rotation_plot = chart('Rank across prior comparable observations · lower is stronger')
    widgets[titles[2]].addWidget(rotation_table);widgets[titles[2]].addWidget(rotation_plot)
    rotation_plot.getViewBox().invertY(True)
    rolling_controls=QHBoxLayout();widgets[titles[2]].insertLayout(0,rolling_controls)
    rolling_horizon=QSpinBox();rolling_horizon.setRange(1,365)
    rolling_period=QSpinBox();rolling_period.setRange(1,365);rolling_period.setValue(35)
    rolling_sampling=QComboBox();rolling_sampling.addItems(['weekly','daily'])
    rolling_benchmark=QComboBox();rolling_mode=QComboBox();rolling_mode.addItems(['Benchmark-relative','Absolute'])
    for label,control in [('Rank horizon',rolling_horizon),('History sessions',rolling_period),('Sampling',rolling_sampling),('Benchmark',rolling_benchmark),('Comparison',rolling_mode)]:
        rolling_controls.addWidget(QLabel(label));rolling_controls.addWidget(control)
    rolling_button=QPushButton('Explore retained history');rolling_controls.addWidget(rolling_button)
    asset_selection=QListWidget();asset_selection.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection);asset_selection.setMaximumHeight(65)
    widgets[titles[2]].insertWidget(1,QLabel('Focused constituents (select multiple); selection also focuses performance and recovery charts.'))
    widgets[titles[2]].insertWidget(2,asset_selection)
    rolling_note=QLabel();rolling_note.setWordWrap(True);widgets[titles[2]].addWidget(rolling_note)
    rolling_heatmap=QTableWidget();rolling_heatmap.setMaximumHeight(175);widgets[titles[2]].addWidget(rolling_heatmap)
    widgets[titles[3]].addWidget(QLabel('Recovery from the worst drawdown in the loaded window; technical re-entry is supporting evidence.'))
    recovery_plot = chart('Drawdown from running peak (%)');recovery_table = QTableWidget()
    widgets[titles[3]].addWidget(recovery_plot);widgets[titles[3]].addWidget(recovery_table)
    history_table = QTableWidget();details = QPlainTextEdit();details.setReadOnly(True)
    widgets[titles[4]].addWidget(history_table);widgets[titles[4]].addWidget(details)
    state = {'record':None, 'history':[], 'base':HERE, 'future':None, 'history_records':[]}
    db = connect(database)
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='manual-exploration')
    cancelled = threading.Event()
    palette = ['#176B9A','#D36A28','#288363','#9656A0','#B34560','#665D38','#007F86','#BA398C','#687E18','#4437A0','#A45114','#416470']

    def table(widget, headers, rows, color_columns=()):
        widget.clear();widget.setColumnCount(len(headers));widget.setHorizontalHeaderLabels(headers);widget.setRowCount(len(rows))
        widget.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                text = '—' if value is None else f'{value:.3f}' if isinstance(value, float) else str(value)
                item = QTableWidgetItem(text)
                if j in color_columns and isinstance(value, (float, int)):
                    item.setBackground(QColor('#dcefe4' if value > 0 else '#f7e0df' if value < 0 else '#edf0f4'))
                widget.setItem(i, j, item)
        widget.resizeColumnsToContents()

    def curves(plot, values, dates):
        plot.clear()
        x = [pd.Timestamp(v).timestamp() for v in dates]
        for i, (name, points) in enumerate(values.items()):
            plot.plot(x, [float('nan') if v is None else v for v in points], pen=pg.mkPen(palette[i % len(palette)], width=2,style=Qt.PenStyle.SolidLine if i%2==0 else Qt.PenStyle.DashLine), name=name, connect='finite')

    def coverage_text(data,symbol,metric,horizon=None):
        value=data.get('metric_eligibility',{}).get(symbol,{}).get(metric)
        if horizon is not None and value is not None:value=value.get(horizon)
        if not value:return data['quality'][symbol].get('error') or 'Legacy policy: inspect preserved observation'
        return f"{value['available_observations']}/{value['expected_observations']} · {value['status']}"+(f" · {value['exclusion_reason']}" if value['exclusion_reason'] else '')

    def correlation_text(data,symbol,other):
        value=data['correlations'].get(symbol,{}).get(other)
        evidence=data.get('metric_eligibility',{}).get(symbol,{}).get('correlations',{}).get(other)
        text=f'{value:.3f}' if value is not None else 'unavailable'
        return text+(f" [{evidence['available_observations']}/{evidence['expected_observations']}]" if evidence else '')

    def inspect_evidence():
        record=state['record']
        if not record:return
        row=max(0,rank_table.currentRow());item=rank_table.item(row,0)
        if item is None:return
        symbol=item.text();dialog=QDialog(window);dialog.setWindowTitle(symbol+' · metric eligibility and evidence');dialog.resize(850,650)
        box=QVBoxLayout(dialog);text=QPlainTextEdit();text.setReadOnly(True)
        text.setPlainText(json.dumps({'instrument':symbol,'quality':record['analytics']['quality'][symbol],
          'metric_windows':record['analytics'].get('metric_eligibility',{}).get(symbol,'Legacy observation; original policy retained'),
          'metadata':record['provenance']['metadata'][symbol]},indent=2));box.addWidget(text);dialog.exec()

    def explore_history():
        record=state['record']
        if not record:return
        try:
            dataset,bars=retained_data(record)
            selected=[item.text() for item in asset_selection.selectedItems()]
            result=rolling_rankings(record['universe'],dataset,bars,horizon=rolling_horizon.value(),period=rolling_period.value(),
              sampling=rolling_sampling.currentText(),symbols=selected,benchmark=rolling_benchmark.currentText(),relative=rolling_mode.currentIndex()==0)
            state['rolling']=result
            names=list(result['persistence']);rows=result['rows']
            curves(rotation_plot,{s:[r['ranks'][s] for r in rows] for s in names},[r['cutoff_utc'] for r in rows])
            rotation_plot.setTitle(f"RECONSTRUCTED · {result['horizon']}-session {rolling_mode.currentText()} ranks · benchmark {result['benchmark']} · rank 1 at top")
            key='relative_pp' if result['relative'] else 'returns_pct'
            table(rolling_heatmap,['Session','Leader','Eligible']+names,[[r['session'],r['ranking'][0] if r['ranking'] else 'unavailable',len(r['ranking'])]+[r[key].get(s) for s in names] for r in rows],range(3,len(names)+3))
            for i,r in enumerate(rows):
                for j,s in enumerate(names,3):rolling_heatmap.item(i,j).setToolTip(json.dumps({'rank':r['ranks'][s],'rank_change':r['rank_changes'][s],'cohort':r['cohort_note'],'eligibility':r['eligibility'][s]},indent=2))
            leaders=' → '.join(r['ranking'][0] if r['ranking'] else 'unavailable' for r in rows)
            persistence='; '.join(f"{s}: first {v['first_place_samples']}/{v['eligible_samples']} eligible samples" for s,v in result['persistence'].items())
            rolling_note.setText('RECONSTRUCTED from retained inputs · no acquisition or memory writes. Heatmap: '+('excess return pp' if result['relative'] else 'absolute return %')+'. Weekly samples end on latest completed session weekday.\nLeaders: '+leaders+'\n'+persistence+'\nMissing ranks stay missing. Hover cells for cohort changes, rank changes and required-window evidence.')
            data=record['analytics'];focus=set(selected)|{result['benchmark']}
            curves(indexed_plot,{s:v for s,v in data['indexed'].items() if s in focus},data['session_closes_utc'])
            curves(relative_plot,{s:v for s,v in data['relative_indexed'].items() if s in focus},data['session_closes_utc'])
            curves(recovery_plot,{s:v for s,v in data['drawdowns'].items() if s in focus},data['session_closes_utc'])
            # These curves remain the stored observation's benchmark; the separate
            # reconstructed ranking can deliberately select another benchmark.
            relative_plot.setTitle(f"Stored wealth index · benchmark {record['universe'].get('benchmark')} · selected assets")
        except Exception as exc:fail(exc)

    def render(record):
        state['record'] = record
        data = record['analytics'];u = record['universe'];h = str(u['primary_horizon']);breadth = data['breadth']
        status.setText(f"{u['name']} • {record['origin']} • revision {record['revision'][:10]} • {record['calculation_version']} • cutoff {record['cutoff_utc']}")
        breadth_text=f"Positive: {breadth['positive']}/{breadth['eligible']} | Outperforming reference: {breadth['outperforming']}/{breadth['eligible']}" if breadth['eligible'] else 'Breadth unavailable: zero eligible constituents'
        overview.setText(f"Latest closed session: {data['effective_session']} | {h}-session comparison coverage: {breadth['eligible']}/{breadth['configured']} | {breadth_text}\nBenchmark: {u.get('benchmark') or 'None (absolute returns)'} | Horizons: {u['horizons']} completed sessions | Analytical currency: {u.get('analytical_currency',u['instruments'][0]['metadata']['quote_currency'])} · {u['instruments'][0]['metadata']['price_basis']} closes\nLeader: {data['ranking'][0] if data['ranking'] else 'unavailable'} | Laggard: {data['ranking'][-1] if data['ranking'] else 'unavailable'} | GAPPED dataset status can coexist with eligible metric windows.")
        symbols = data['ranking'] + [s for s in data['metrics'] if s not in data['ranking']]
        table(rank_table, ['Instrument','Rank',f'{h}-session return %',f'Relative {h} (pp)','Momentum pp/session','Dataset quality','Primary coverage / reason'],
              [[s,data['metrics'][s]['rank'],data['metrics'][s]['returns_pct'][h],data['metrics'][s]['relative_pp'][h],data['metrics'][s]['relative_momentum_pp_per_session'],data['quality'][s]['status'],coverage_text(data,s,'ranking')] for s in symbols], [2,3,4])
        curves(indexed_plot, {**data['indexed'], **({'Portfolio':data['portfolio_index']} if data['portfolio_index'] else {})}, data['session_closes_utc'])
        curves(relative_plot, data['relative_indexed'], data['session_closes_utc'])
        table(heatmap, ['Instrument']+[f'{v} sessions (relative pp)' for v in u['horizons']],
              [[s]+[data['metrics'][s]['relative_pp'][str(v)] for v in u['horizons']] for s in symbols], range(1,len(u['horizons'])+1))
        for i,s in enumerate(symbols):
            for j,horizon in enumerate(u['horizons'],1):heatmap.item(i,j).setToolTip(coverage_text(data,s,'relative_pp',str(horizon)))
        table(correlation_table,['Instrument']+symbols,[[s]+[correlation_text(data,s,t) for t in symbols] for s in symbols])
        correlation_group.setTitle(f"Correlation matrix · {data.get('correlation_window','legacy full')} sessions · value [valid pairs/expected]")
        rotation_label.setText(f"{data['memory_status']} · {data['comparable_prior_observations']} distinct earlier comparable cutoffs. Positive rank change means rising leadership. Membership, basis, calendar, policy or eligible-coverage changes reset comparisons.")
        table(rotation_table, ['Instrument','Rank','Rank change','Earlier top-quartile fraction','Momentum pp/session','Recent correlation','Correlation change','Matrix correlation [valid/expected pairs]'],
              [[s,data['metrics'][s]['rank'],data['metrics'][s]['rank_change'],data['metrics'][s]['previous_top_quartile_fraction'],data['metrics'][s]['relative_momentum_pp_per_session'],data['divergence'].get(s,{}).get('recent_correlation'),data['divergence'].get(s,{}).get('correlation_change'),correlation_text(data,s,u.get('benchmark'))] for s in symbols], [2,4,6])
        records = [r for r in history(db,u['id'],record['origin']) if r['comparison_key']==record['comparison_key'] and r['cutoff_utc']<=record['cutoff_utc']]
        curves(rotation_plot, {s:[r['analytics']['metrics'][s]['rank'] for r in records] for s in data['ranking']}, [r['cutoff_utc'] for r in records])
        rotation_plot.setTitle('Stored observation ranks · rank 1 at top (Explore retained history reconstructs directly)')
        rolling_heatmap.setRowCount(0);rolling_note.setText('Historical controls use retained prices only, create no observations and never acquire data.')
        rolling_horizon.setValue(u['primary_horizon']);rolling_benchmark.clear();rolling_benchmark.addItems(list(data['metrics']))
        rolling_mode.setCurrentIndex(0 if u.get('benchmark') else 1)
        rolling_benchmark.setCurrentText(u.get('benchmark') or next(iter(data['metrics'])))
        asset_selection.clear()
        for s in data['metrics']:
            asset_selection.addItem(s);asset_selection.item(asset_selection.count()-1).setSelected(s!=u.get('benchmark'))
        curves(recovery_plot, data['drawdowns'], data['session_closes_utc'])
        table(recovery_table, ['Instrument','Drawdown %','Worst drawdown %','Recovery fraction','Relative recovery pp','Native Keltner re-entry','Recovery coverage / reason','Technical quote'],
              [[s,data['metrics'][s]['drawdown_pct'],data['metrics'][s]['max_drawdown_pct'],data['metrics'][s]['recovery_fraction'],data['metrics'][s].get('relative_recovery_pp'),data['metrics'][s]['keltner_reentry'],coverage_text(data,s,'recovery_fraction'),data['metrics'][s].get('technical_currency',u['instruments'][0]['metadata']['quote_currency'])] for s in symbols], [1,4])
        state['history_records'] = list(reversed(history(db,u['id'])))
        table(history_table, ['Origin','Recorded UTC','Effective cutoff','Universe revision','Calculation policy','Comparable priors'],
              [[r['origin'],r['recorded_at_utc'],r['cutoff_utc'],r['revision'][:12],r['calculation_version'],r['analytics']['comparable_prior_observations']] for r in state['history_records']])
        details.setPlainText(json.dumps({'quality':data['quality'],'metric_eligibility':data.get('metric_eligibility','Legacy v1 policy (preserved)'), 'correlations':data['correlations'],
            'provenance':{s:{k:v for k,v in m.items() if k!='bars'} for s,m in record['provenance']['metadata'].items()},
            'calculation':record['calculation_version'],'input_hash':record['input_hash'],'packages':record['packages']},indent=2))

    def definition():
        value = validate_universe(json.loads(editor.toPlainText()))
        if state['base'] != HERE:
            for entry in value['instruments']+value.get('conversions',[]):
                if entry.get('csv'):entry['csv'] = str((state['base']/entry['csv']).resolve())
            if value.get('schedule'):value['schedule']['file'] = str((state['base']/value['schedule']['file']).resolve())
        return value

    def add_row(entry=None):
        entry=entry or {};row=instruments_table.rowCount();instruments_table.insertRow(row)
        metadata=entry.get('metadata',{})
        for col,text in [(0,entry.get('symbol','')),(2,entry.get('market','')),(3,metadata.get('quote_currency','USD' if asset_kind.currentText()=='equity' else 'USDT')),(4,entry.get('csv',''))]:
            instruments_table.setItem(row,col,QTableWidgetItem(text))
        provider=QComboBox();provider.addItems(['binance','coinbase','yahoo']);provider.setCurrentText(entry.get('provider','yahoo' if asset_kind.currentText()=='equity' else 'binance'))
        instruments_table.setCellWidget(row,1,provider)

    def preview_calendar():
        selected=calendar_choice.currentData()
        if not selected:calendar_preview.setText('Continuous UTC: 24 completed hourly bars per day.');return
        try:
            frame=pd.read_csv(Path(state['base'])/selected['file']);counts=frame.groupby('session').size()
            shortened=list(counts[counts<7].index)
            sample=frame.groupby('session').agg({'open_utc':'first','close_utc':'last'}).tail(3).to_string()
            calendar_preview.setText(f"Coverage {selected['coverage_start_utc']} to {selected['coverage_end_utc']} (expiry)\n{len(counts)} sessions; shortened sessions: {shortened}\n{sample}\nSource: {selected['source']}\nNo bars are generated on declared holidays. Cutoffs outside coverage are rejected.")
        except Exception as exc:calendar_preview.setText('Calendar unavailable: '+str(exc))

    def populate_fields(value):
        for key,field in fields.items():
            field.setText(', '.join(map(str,value.get(key,[]))) if key=='horizons' else str(value.get(key,value['instruments'][0]['metadata']['quote_currency'] if key=='analytical_currency' else 20 if key=='correlation_window' else '')))
        asset_kind.setCurrentText(value['instruments'][0]['metadata']['asset_class'])
        benchmark_choice.clear();benchmark_choice.addItem('');benchmark_choice.addItems([v['symbol'] for v in value['instruments']]);benchmark_choice.setCurrentText(value.get('benchmark') or '')
        instruments_table.setRowCount(0)
        for entry in value['instruments']:add_row(entry)
        calendar_choice.setCurrentIndex(0)
        if value.get('schedule'):
            selected=next((i for i in range(1,calendar_choice.count()) if calendar_choice.itemData(i)['file']==value['schedule']['file']),None)
            if selected is None:
                calendar_choice.addItem(value['instruments'][0]['metadata']['calendar'],dict(value['schedule'],calendar=value['instruments'][0]['metadata']['calendar']))
                selected=calendar_choice.count()-1
            calendar_choice.setCurrentIndex(selected)
        preview_calendar()

    def apply_form():
        try:
            value=json.loads(editor.toPlainText());original={v['symbol']:v for v in value['instruments']}
            for key,field in fields.items():
                text=field.text().strip()
                value[key]=[int(v.strip()) for v in text.split(',')] if key=='horizons' else int(text) if key in ['primary_horizon','lookback_days','correlation_window'] else text
            value['benchmark']=benchmark_choice.currentText().strip().upper() or None
            selected=calendar_choice.currentData();kind=asset_kind.currentText();entries=[]
            if kind=='equity' and not selected:raise ValueError('Select or import a verified equity calendar')
            for row in range(instruments_table.rowCount()):
                texts=[instruments_table.item(row,c).text().strip() if instruments_table.item(row,c) else '' for c in [0,2,3,4]]
                symbol,market,currency,path=texts;symbol=symbol.upper();provider=instruments_table.cellWidget(row,1).currentText()
                entry=json.loads(json.dumps(original.get(symbol,{})));meta=entry.setdefault('metadata',{})
                meta.update(asset_class=kind,quote_currency=currency.upper(),price_basis='raw',calendar=selected['calendar'] if kind=='equity' else '24/7-UTC',volume_denomination='shares' if kind=='equity' else 'base_asset')
                entry.update(symbol=symbol,provider=provider,market=market)
                if path:entry['csv']=path
                else:entry.pop('csv',None)
                entries.append(entry)
            value['instruments']=entries
            if kind=='equity':
                value['schedule']={k:v for k,v in selected.items() if k not in ['calendar','name']}
                value['calendar_coverage_policy']='require_requested_window'
            else:value.pop('schedule',None);value.pop('calendar_coverage_policy',None)
            value=validate_universe(value);editor.setPlainText(json.dumps(value,indent=2));populate_fields(value)
            status.setText('Fields applied. Save definition to append a revision; analysis remains manual.')
        except Exception as exc:fail(exc)

    def import_schedule():
        path,_=QFileDialog.getOpenFileName(window,'Import explicit hourly session calendar',str(HERE/'universes'),'CSV (*.csv)')
        if not path:return
        try:
            source,ok=QInputDialog.getText(window,'Calendar provenance','Authoritative schedule source URL / verification note')
            if not ok:return
            if not source.strip():raise ValueError('Calendar source provenance is required')
            frame=pd.read_csv(path);start=pd.to_datetime(frame.open_utc,utc=True).min().normalize();end=pd.to_datetime(frame.close_utc,utc=True).max().ceil('D')
            item={'calendar':Path(path).stem,'file':path,'source':source,'coverage_start_utc':start.isoformat(),'coverage_end_utc':end.isoformat()}
            calendar_choice.addItem(Path(path).stem+' · imported (verify coverage)',item);calendar_choice.setCurrentIndex(calendar_choice.count()-1)
        except Exception as exc:fail(exc)

    def new_universe():
        value={'id':'new-universe','name':'New universe','benchmark':'BTC','horizons':[1,7,30,90], 'primary_horizon':7,'lookback_days':180,
          'instruments':[{'symbol':s,'provider':'binance','market':s+'USDT','metadata':{'asset_class':'crypto','quote_currency':'USDT','price_basis':'raw','calendar':'24/7-UTC'}} for s in ['BTC','ETH']]}
        load_definition(value,HERE);setup.setChecked(True)

    def load_definition(value, base):
        state['base'] = Path(base)
        editor.setPlainText(json.dumps(value,indent=2))
        populate_fields(value)
        cutoff_edit.setText(value.get('offline_cutoff_utc',datetime.now(timezone.utc).isoformat()))
        # Reopening/switching is a read operation, not a reason to acquire or
        # record again. Show the latest immutable result for this revision.
        from data import digest
        saved = [r for r in history(db,value['id']) if r['revision']==digest(value)]
        if saved:
            latest=max(saved,key=lambda r:(r['cutoff_utc'],r['recorded_at_utc'],r['id']))
            cutoff_edit.setText(latest['cutoff_utc'])
            render(latest)
        else:
            state['record']=None;state['history_records']=[]
            for widget in [rank_table,heatmap,rotation_table,recovery_table,history_table,correlation_table,rolling_heatmap]:widget.setRowCount(0)
            for plot in [indexed_plot,relative_plot,rotation_plot,recovery_plot]:plot.clear()
            overview.clear();rotation_label.clear();details.clear();asset_selection.clear();rolling_note.clear();state.pop('rolling',None)
            status.setText('Definition loaded; no saved observation for this revision. Run analysis explicitly when ready.')

    def refresh_choices():
        choices.blockSignals(True);choices.clear()
        for row in db.execute('SELECT definition_json FROM universe_revisions ORDER BY saved_at_utc DESC'):
            from data import digest
            value = json.loads(row[0]);choices.addItem(value['name']+' · '+value['id']+' · rev '+digest(value)[:10],value)
        choices.blockSignals(False)

    def fail(exc):
        status.setText(str(exc));QMessageBox.warning(window,'Observation unavailable',str(exc))

    def open_universe():
        path,_ = QFileDialog.getOpenFileName(window,'Open universe',str(HERE/'universes'),'Universe JSON (*.json)')
        if path:
            try:
                value=validate_universe(json.loads(Path(path).read_text(encoding='utf-8')))
                if Path(path).resolve().parent != HERE/'universes':
                    for entry in value['instruments']+value.get('conversions',[]):
                        if entry.get('csv'):entry['csv']=str((Path(path).parent/entry['csv']).resolve())
                    if value.get('schedule'):value['schedule']['file']=str((Path(path).parent/value['schedule']['file']).resolve())
                load_definition(value,HERE)
            except Exception as exc:fail(exc)

    def save():
        try:
            with db:save_universe(db,definition())
            refresh_choices();status.setText('Universe revision saved; earlier membership definitions are retained.')
        except Exception as exc:fail(exc)

    def run(live):
        if state['future'] is not None:return
        try:
            value = definition()
            if live and value.get('fixture'):
                raise ValueError('This example is synthetic. Configure real instruments/calendar and remove fixture=true before live observation.')
            cutoff = datetime.now(timezone.utc).isoformat() if live else cutoff_edit.text()
            cancelled.clear()
            def work():
                dataset,bars,provenance = load_data(value,state['base'],cutoff,live=live,cancel=cancelled)
                if cancelled.is_set():raise RuntimeError('Cancelled')
                connection = connect(database)
                try:return observe(connection,value,dataset,bars,provenance,origin='RECORDED' if live else 'RECONSTRUCTED')
                finally:connection.close()
            state['future'] = executor.submit(work)
            for b in [open_button,save_button,csv_button,live_button]:b.setEnabled(False)
            status.setText('Acquiring and analysing this manual observation…');timer.start()
        except Exception as exc:fail(exc)

    def poll():
        if state['future'] is None or not state['future'].done():return
        future = state['future'];state['future']=None;timer.stop()
        for b in [open_button,save_button,csv_button,live_button]:b.setEnabled(True)
        try:refresh_choices();render(future.result())
        except Exception as exc:fail(exc)

    def export():
        if not state['record']:return
        path = QFileDialog.getExistingDirectory(window,'Export observation')
        if path:
            try:status.setText('Exported to '+str(export_observation(state['record'],path)))
            except Exception as exc:fail(exc)

    timer = QTimer(window);timer.setInterval(100);timer.timeout.connect(poll)
    open_button.clicked.connect(open_universe);save_button.clicked.connect(save)
    new_button.clicked.connect(new_universe);apply_fields.clicked.connect(apply_form)
    add_instrument.clicked.connect(lambda:add_row());remove_instrument.clicked.connect(lambda:instruments_table.removeRow(instruments_table.currentRow()))
    calendar_choice.currentIndexChanged.connect(preview_calendar);import_calendar.clicked.connect(import_schedule)
    evidence_button.clicked.connect(inspect_evidence);rolling_button.clicked.connect(explore_history)
    csv_button.clicked.connect(lambda:run(False));live_button.clicked.connect(lambda:run(True));export_button.clicked.connect(export)
    choices.activated.connect(lambda i:load_definition(choices.itemData(i),HERE))
    history_table.cellClicked.connect(lambda row,col:render(state['history_records'][row]))
    def shutdown():
        cancelled.set();timer.stop();executor.shutdown(wait=True,cancel_futures=True);db.close()
    QApplication.instance().aboutToQuit.connect(shutdown)
    refresh_choices()
    if choices.count():load_definition(choices.itemData(0),HERE)
    else:load_definition(json.loads((HERE/'universes/solana_ecosystem.json').read_text()),HERE)
    window.explorer_state = state;window.explorer_render = render;window.explorer_tabs = tabs;window.explorer_run = run
    window.explorer_rolling=explore_history;window.explorer_rolling_controls={'horizon':rolling_horizon,'period':rolling_period,'sampling':rolling_sampling,'benchmark':rolling_benchmark,'mode':rolling_mode,'assets':asset_selection}
    return window


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',type=Path,default=HERE/'data/opportunity_explorer.sqlite3')
    args = parser.parse_args()
    app = QApplication([]);window = create_window(args.db);window.show()
    return app.exec()


if __name__=='__main__':
    raise SystemExit(main())
