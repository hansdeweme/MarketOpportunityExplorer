"""Manually operated Market Opportunity Explorer. Run python app.py."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import threading
import sqlite3
import time
import math
import bisect
import uuid
from html import escape
from queue import SimpleQueue, Empty

import pandas as pd
from PyQt6.QtCore import QTimer, Qt, QDateTime, QSize, QObject, QEvent, QPointF, QPoint
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QCursor, QIcon, QPixmap, QPainter, QBrush, QShortcut, QKeySequence
from PyQt6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QTabWidget, QTableWidget, QTableWidgetItem, QFileDialog,
    QPlainTextEdit, QTextBrowser, QComboBox, QSplitter, QLineEdit, QMessageBox, QGroupBox,
    QSpinBox, QListWidget, QAbstractItemView, QFormLayout, QDialog, QScrollArea, QInputDialog, QMenu, QToolTip, QProgressBar, QSizePolicy, QToolButton, QListView, QDateTimeEdit, QStyledItemDelegate, QStyleOptionViewItem, QStyle, QGridLayout, QStackedWidget)
import pyqtgraph as pg

from data import load_data, validate_universe, plain, retained_data, COINBASE_RECONSTRUCTION
from analytics import rolling_rankings, CALCULATION_VERSION
from memory import connect, save_universe, history, observe

from explorer_theme import apply_theme, style_plot, ASSET_COLORS, EvidenceDelegate, OVERVIEW_TOOLTIP_STYLE

HERE = Path(__file__).resolve().parent


class OverviewCard(QGroupBox):
    """A focusable summary with bounded help in a separate tooltip window."""
    def __init__(self):
        super().__init__()
        self.explanation='';self.help_popup=None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def setExplanation(self,text):
        self.explanation=text;self.setAccessibleDescription(text)
        self.setToolTip(text)
        for label in self.findChildren(QLabel):
            label.setToolTip(text);label.installEventFilter(self)
        if self.help_popup:self.help_popup.hide()

    def showExplanation(self,position):
        if not self.explanation:return
        QToolTip.hideText()
        # A new target supersedes old help even if a scaled-screen leave event
        # arrives late or the next target was reached through keyboard focus.
        for popup in self.window().findChildren(QLabel,'overviewCardTooltip'):
            if popup is not self.help_popup:popup.hide()
        if self.help_popup is None:
            popup=QLabel(self.window(),Qt.WindowType.ToolTip)
            popup.setObjectName('overviewCardTooltip')
            popup.setTextFormat(Qt.TextFormat.PlainText);popup.setWordWrap(True)
            popup.setSizePolicy(QSizePolicy.Policy.Maximum,QSizePolicy.Policy.Preferred)
            popup.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            popup.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            popup.setStyleSheet(OVERVIEW_TOOLTIP_STYLE)
            self.help_popup=popup
        popup=self.help_popup
        popup.setText(self.explanation)
        popup.ensurePolished()  # Measure with the final tooltip font and padding.
        available=self.screen().availableGeometry()
        width=min(360,available.width(),popup.fontMetrics().horizontalAdvance(self.explanation)+14)
        popup.setMaximumWidth(width)
        popup.resize(width,popup.heightForWidth(width))
        position.setX(max(available.left(),min(position.x(),available.right()-popup.width()+1)))
        position.setY(max(available.top(),min(position.y(),available.bottom()-popup.height()+1)))
        popup.move(position);popup.show()

    def eventFilter(self,watched,event):
        if event.type()==QEvent.Type.ToolTip:
            self.showExplanation(event.globalPos()+QPoint(12,16));return True
        if event.type()==QEvent.Type.Leave and self.help_popup:self.help_popup.hide()
        return super().eventFilter(watched,event)

    def event(self,event):
        if event.type()==QEvent.Type.ToolTip:
            self.showExplanation(event.globalPos()+QPoint(12,16));return True
        if event.type()==QEvent.Type.FocusIn and hasattr(self,'explanation'):
            self.showExplanation(self.mapToGlobal(self.rect().bottomLeft()+QPoint(0,4)))
        if event.type() in [QEvent.Type.FocusOut,QEvent.Type.Leave,QEvent.Type.Hide,QEvent.Type.WindowDeactivate] and getattr(self,'help_popup',None):
            self.help_popup.hide()
        if event.type()==QEvent.Type.KeyPress and event.key()==Qt.Key.Key_Escape:
            if self.help_popup:self.help_popup.hide()
            return True
        return super().event(event)


class UTCDateAxis(pg.AxisItem):
    """One adaptive UTC tick level prevents overlapping month/day labels."""
    def tickValues(self,minVal,maxVal,size):
        if not math.isfinite(minVal+maxVal) or maxVal<=minVal or size<=0:return []
        try:self.show_year=datetime.fromtimestamp(minVal,timezone.utc).year!=datetime.fromtimestamp(maxVal,timezone.utc).year
        except (OverflowError,ValueError,OSError):return []
        required=(maxVal-minVal)/max(1,size/(110 if self.show_year else 85))
        steps=[1,5,15,30,60,300,900,1800,3600,10800,21600,43200,86400,172800,604800,1209600,1814400,2592000,7776000,15552000,31536000]
        step=next((v for v in steps if v>=required),steps[-1]*math.ceil(required/steps[-1]))
        start=math.ceil(minVal/step)*step
        return [(step,[start+i*step for i in range(max(0,int((maxVal-start)/step)+1))])]

    def tickStrings(self,values,scale,spacing):
        if spacing>=31536000:pattern='%Y'
        elif spacing>=86400:pattern='%d %b %Y' if getattr(self,'show_year',False) else '%d %b'
        else:pattern=('%d %b %Y' if getattr(self,'show_year',False) else '%d %b')+('\n%H:%M:%S' if spacing<60 else '\n%H:%M')
        return [datetime.fromtimestamp(value,timezone.utc).strftime(pattern) for value in values]


class IntegerRankAxis(pg.AxisItem):
    def tickValues(self,minVal,maxVal,size):
        minVal,maxVal=sorted((minVal,maxVal))
        step=max(1,math.ceil((maxVal-minVal)/max(1,size/26)))
        start=max(1,math.ceil(minVal))
        return [(step,list(range(start,math.floor(maxVal)+1,step)))]

    def tickStrings(self,values,scale,spacing):return [str(int(value)) for value in values]


class HoverLeaveFilter(QObject):
    def __init__(self,parent,clear):
        super().__init__(parent);self.clear=clear

    def eventFilter(self,watched,event):
        if event.type()==QEvent.Type.Leave:self.clear()
        return False


class CorrelationHoverDelegate(QStyledItemDelegate):
    def __init__(self,parent):
        super().__init__(parent);self.row=-1;self.column=-1

    def paint(self,painter,option,index):
        # Preserve the coefficient colour rather than replacing it with selection blue.
        option=QStyleOptionViewItem(option);option.state &= ~QStyle.StateFlag.State_Selected
        super().paint(painter,option,index)
        if self.row>=0 and (index.row()==self.row or index.column()==self.column):
            painter.save();active=index.row()==self.row and index.column()==self.column
            painter.setPen(pg.mkPen('#e2e8f0' if active else '#90cdf4',width=2 if active else 1))
            painter.drawRect(option.rect.adjusted(1,1,-1,-1));painter.restore()


class AssetSelectionDelegate(QStyledItemDelegate):
    """Paint checkboxes from the existing selection model, with no second state."""
    def initStyleOption(self,option,index):
        super().initStyleOption(option,index)
        option.features |= QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        option.checkState=Qt.CheckState.Checked if self.parent().selectionModel().isSelected(index) else Qt.CheckState.Unchecked


def viewing_summary(record,limits):
    data=record['analytics'];sessions=data.get('sessions',[]);closes=data.get('session_closes_utc',[])
    base=data.get('index_base_session')
    base_close=pd.Timestamp(closes[sessions.index(base)]) if base in sessions and sessions.index(base)<len(closes) else None
    try:bounds=[pd.Timestamp(value,unit='s',tz='UTC') for value in limits]
    except (ValueError,OverflowError,TypeError):return 'Viewing range unavailable'
    years={stamp.year for stamp in bounds+([base_close] if base_close is not None else [])}
    pattern='%d %b %Y' if len(years)>1 else '%d %b'
    dates=[stamp.strftime(pattern).lstrip('0') for stamp in bounds]
    base_text=f'Values remain indexed to {base_close.strftime(pattern).lstrip("0")} = 100' if base_close is not None else 'Index base unavailable'
    return f'Viewing {dates[0]}–{dates[1]} · {base_text}'


def recovery_summary(record):
    """Describe the displayed stored drawdowns without deriving new peaks."""
    u=record['universe'];data=record['analytics'];meta=u['instruments'][0]['metadata']
    benchmark=u.get('benchmark');currency=u.get('analytical_currency') or meta.get('quote_currency') or 'Unavailable'
    dates=data.get('session_closes_utc',[])
    stamp=lambda value:pd.Timestamp(value).strftime('%d %b %Y %H:%M')
    period=f'{stamp(dates[0])}–{stamp(dates[-1])} UTC' if dates else 'Unavailable'
    basis=', '.join(dict.fromkeys(i['metadata'].get('price_basis') or 'Unavailable' for i in u['instruments']))
    explanation=('See how far each asset’s session-close price is below its highest earlier close within the loaded history. '
        'Zero means it is at that running peak; −40% means it is 40% below it. A rising line means a narrowing drawdown'
        +(f', not necessarily outperformance of {benchmark}.' if benchmark else ', not necessarily outperformance of other assets.'))
    context=f'Loaded session closes: {period} · Analytical currency: {currency} · Price basis: {basis} closes'
    details=('Stored drawdown = (session-close price / running maximum session-close price − 1) × 100. '
        'The running maximum includes the current close. Peaks and values remain those calculated from the original loaded history when zooming or hiding assets. '
        'Missing samples remain gaps; hover snaps to an actual finite stored sample, without interpolation. '
        +('Session closes complete UTC days.' if meta['asset_class']=='crypto' else 'Session closes follow the supplied trading-session schedule, including shortened sessions.')
        +f"\nObservation cutoff (UTC): {record.get('cutoff_utc','Unavailable')} · Latest completed analytical session: {data.get('effective_session','Unavailable')} · Origin: {record['origin']}"
        +'\nDrawdown coverage and exclusions by instrument:\n'+json.dumps({s:entries.get('drawdown','Legacy evidence not stored; inspect the original observation.') for s,entries in data.get('metric_eligibility',{}).items()},indent=2))
    affected=[s for s in data.get('drawdowns',{}) if reconstruction_note(record,s)]
    coverage='Missing samples remain gaps; hover an asset name for its drawdown coverage and exclusions.'
    unavailable=[s for s,values in data.get('drawdowns',{}).items() if not any(v is not None and pd.notna(v) for v in values)]
    if unavailable:coverage+=' Unavailable drawdowns: '+', '.join(unavailable)+'.'
    if affected:coverage+=' Contains reconstructed candle estimates: '+', '.join(affected)+'.'
    return explanation,context,details,coverage


def reconstruction_note(record,symbol):
    if not record:return ''
    entries=record['provenance']['metadata'].get(symbol,{}).get('provenance',{}).get('reconstruction',[])
    return '\n'.join(e['label'] for e in entries)


RECOVERY_NUMERIC_FIELDS={1:'drawdown_pct',2:'max_drawdown_pct',3:'recovery_fraction',4:'relative_recovery_pp'}


def journal_timestamp(value,date_only=False):
    if value is None:return 'Unavailable'
    try:
        stamp=pd.Timestamp(value)
        if pd.isna(stamp):return 'Unavailable'
        stamp=stamp.tz_localize('UTC') if stamp.tzinfo is None else stamp.tz_convert('UTC')
        return stamp.strftime('%d %b %Y' if date_only else '%d %b %Y %H:%M:%S')
    except (ValueError,TypeError,OverflowError):return 'Unavailable'


def journal_records(records,origin=None,revision=None,column=1,descending=True):
    """Filter and order retained identities, never coalescing repeated cutoffs."""
    def field(record,key):return record.get(key) if record.get(key) is not None else '__missing__'
    candidates=[r for r in records if (origin is None or field(r,'origin')==origin) and (revision is None or field(r,'revision')==revision)]
    def date_key(value):
        if journal_timestamp(value)=='Unavailable':return None
        stamp=pd.Timestamp(value)
        return (stamp.tz_localize('UTC') if stamp.tzinfo is None else stamp.tz_convert('UTC')).value
    def value(r):
        if column in [1,2,3]:return date_key(r.get('cutoff_utc') if column==1 else r.get('recorded_at_utc') if column==3 else r.get('analytics',{}).get('effective_session'))
        if column==5:return r.get('analytics',{}).get('comparable_prior_observations')
        return r.get('origin' if column==0 else 'revision')
    available=[r for r in candidates if value(r) is not None];missing=[r for r in candidates if value(r) is None]
    available.sort(key=lambda r:(value(r),date_key(r.get('recorded_at_utc')) or 0,r['id']),reverse=descending)
    return available+sorted(missing,key=lambda r:r['id'])


def journal_summary(record):
    """Readable retained facts only; all historical omissions stay explicit."""
    data=record.get('analytics',{});u=record.get('universe',{});evidence=data.get('metric_eligibility',{})
    text=lambda v:escape(str(v)) if v is not None else 'Unavailable'
    def section(title,lines):return '<p><b>'+title+'</b><br>'+'<br>'.join(lines)+'</p>'
    def identity(value):return '<span title="'+escape(str(value),quote=True)+'">'+text(str(value)[:16])+('…' if len(str(value))>16 else '')+'</span>' if value else 'Unavailable'
    benchmark=u.get('benchmark');h=u.get('primary_horizon');breadth=data.get('breadth',{})
    kind=(u.get('instruments') or [{}])[0].get('metadata',{}).get('asset_class')
    units='completed UTC days' if kind=='crypto' else 'completed trading sessions' if kind=='equity' else 'completed sessions'
    leader=(data['ranking'][0] if data.get('ranking') else 'Unavailable (no eligible constituents)' if data.get('ranking')==[] else None)
    coverage=[];exclusions=[]
    def reasons(value):
        found=set()
        if isinstance(value,dict):
            if value.get('exclusion_reason'):found.add(value['exclusion_reason'])
            for entry in value.values():found.update(reasons(entry))
        return found
    for symbol in data.get('metrics',{}):
        primary=evidence.get(symbol,{}).get('ranking') or evidence.get(symbol,{}).get('relative_pp',{}).get(str(h))
        if primary:
            a,b=primary.get('available_observations'),primary.get('expected_observations')
            coverage.append(text(symbol)+': '+(f'{a}/{b} session closes' if a is not None and b is not None else 'Unavailable')+' · '+text(primary.get('status')))
        else:coverage.append(text(symbol)+': Unavailable (primary coverage not retained)')
        excluded=reasons(evidence.get(symbol,{}))
        if excluded:exclusions.append(text(symbol)+': '+text('; '.join(sorted(excluded))))
    metadata=record.get('provenance',{}).get('metadata')
    estimates=[text(s)+': '+text(reconstruction_note(record,s)) for s in (metadata or {}) if reconstruction_note(record,s)]
    estimate_text='Estimates used: '+'; '.join(estimates) if estimates else 'No source candle estimates documented in retained evidence.' if metadata else 'Unavailable (source candle provenance not retained).'
    quality=data.get('quality')
    quality_text='; '.join(text(s)+': '+text(q.get('status'))+((' · '+text(q['error'])) if q.get('error') else '') for s,q in (quality or {}).items()) or 'Unavailable'
    implementation=data.get('implementation_identity') or {}
    return ''.join([
        section('Identity',[f"Origin: {text(record.get('origin'))} · Effective cutoff (UTC): {journal_timestamp(record.get('cutoff_utc'))}",
            f"Effective session: {journal_timestamp(data.get('effective_session'),True)} · Saved at (UTC): {journal_timestamp(record.get('recorded_at_utc'))}"]),
        section('Results',[f"Benchmark: {text(benchmark) if benchmark else 'Not configured' if 'benchmark' in u else 'Unavailable'} · Primary horizon: {text(h)} {units}",
            f"Leader: {text(leader)} · Eligible/configured constituents: {text(breadth.get('eligible'))} / {text(breadth.get('configured'))}"+(' (benchmark excluded)' if benchmark else '')]),
        section('Evidence quality',[quality_text,'Source candle estimates: '+estimate_text,'Observation origin and source candle estimation are separate facts.',
            'Primary comparison coverage: '+('; '.join(coverage) or 'Unavailable'),
            'Exclusions across stored metric windows: '+('; '.join(exclusions) if exclusions else 'None documented.' if evidence else 'Unavailable (metric eligibility not retained).')]),
        section('Comparability',[f"Earlier comparable observations: {text(data.get('comparable_prior_observations'))} · Status: {text(data.get('memory_status'))}",
            'Portfolio revision: '+identity(record.get('revision'))+' · Calculation policy: '+text(record.get('calculation_version')),
            'Calculation comparison identity: '+identity(record.get('comparison_key'))+' · Implementation: '+text(implementation.get('package'))+' '+text(implementation.get('version')),
            'Observation ID: '+text(record.get('id'))+' · Full identities, precision and detailed evidence are retained in Raw evidence.'])])


def recovery_unavailable_notice(record):
    metrics=record['analytics']['metrics']
    if not metrics or any(m.get(field) is not None and math.isfinite(float(m[field])) for m in metrics.values() for field in RECOVERY_NUMERIC_FIELDS.values()):return '',''
    eligibility=record['analytics'].get('metric_eligibility',{})
    keys=['drawdown','max_drawdown','recovery_fraction']+(['relative_recovery'] if record['universe'].get('benchmark') else [])
    reasons=set();details=[]
    for symbol in metrics:
        for key in keys:
            evidence=eligibility.get(symbol,{}).get(key) or {}
            reason=evidence.get('exclusion_reason')
            if reason:reasons.add(reason)
            details.append(f"{symbol} · {key}: {reason or 'No exclusion reason stored'} (status: {evidence.get('status','Unknown')})")
    summary='; '.join(sorted(reasons)) if reasons else 'No exclusion reason stored'
    return 'Recovery metrics unavailable: '+summary+'. Inspect evidence for details.','\n'.join(details)


def recovery_metrics_order(record,column=3,descending=True):
    metrics=record['analytics']['metrics'];benchmark=record['universe'].get('benchmark')
    symbols=[s for s in metrics if s!=benchmark]
    if column==0:symbols.sort(reverse=descending)
    else:
        field=RECOVERY_NUMERIC_FIELDS[column]
        available=[s for s in symbols if not (column==4 and not benchmark) and metrics[s].get(field) is not None and math.isfinite(float(metrics[s][field]))]
        missing=[s for s in symbols if s not in available]
        available.sort(key=lambda s:((-1 if descending else 1)*metrics[s][field],s))
        symbols=available+sorted(missing)
    return symbols+([benchmark] if benchmark in metrics else [])


def recovery_metric_cell(record,symbol,column):
    data=record['analytics'];metric=data['metrics'][symbol];benchmark=record['universe'].get('benchmark')
    evidence=data.get('metric_eligibility',{}).get(symbol,{})
    if column in RECOVERY_NUMERIC_FIELDS:
        field=RECOVERY_NUMERIC_FIELDS[column];value=metric.get(field)
        valid=not (column==4 and not benchmark) and value is not None and math.isfinite(float(value))
        text=(f'{value*100:.1f}%' if column==3 else f'{value:+.2f}'.replace('-','−') if column==4 else f'{value:.2f}'.replace('-','−')) if valid else '—'
        name={1:'drawdown',2:'max_drawdown',3:'recovery_fraction',4:'relative_recovery'}[column]
        definition={1:'Current session-close price versus its running peak within loaded history, in percent.',
            2:'Most negative drawdown within loaded history, in percent.',
            3:'Fraction of the price gap at the worst drawdown that has been recovered, displayed as a percentage. Not the price return from the trough.',
            4:f'Asset recovery percentage minus {benchmark} recovery percentage, in percentage points; each uses its own history.' if benchmark else 'Not applicable: no benchmark configured.'}[column]
        tip=definition+f'\nStored full-precision {field}: {value!r}\nEligibility:\n'+json.dumps(evidence.get(name,'Legacy evidence not stored'),indent=2)
        if column==4 and benchmark:
            tip+=f"\n{benchmark} recovery fraction: {data['metrics'].get(benchmark,{}).get('recovery_fraction')!r}\nBenchmark recovery eligibility:\n"+json.dumps(data.get('metric_eligibility',{}).get(benchmark,{}).get('recovery_fraction','Unavailable'),indent=2)
        return text,tip,not valid
    if column==5:
        value=metric.get('keltner_reentry');valid=type(value) is bool
        return ('Met' if value else 'Not met') if valid else 'Unavailable',('Independent latest-session condition, not a recommendation; can coexist with a deep drawdown.'
            +f"\nStored condition: {value!r}\nIndicator currency: {metric.get('technical_currency') or 'Unavailable'}\nNative OHLC coverage:\n"+json.dumps(evidence.get('keltner_reentry','Legacy evidence not stored'),indent=2)),not valid
    if column==7:
        currency=metric.get('technical_currency')
        return currency or 'Unavailable','Native currency used for the Keltner indicator; recovery and drawdowns use the analytical currency.',not bool(currency)
    # Recovery coverage counts analytical session closes; provider gaps refer to source candles.
    window=evidence.get('recovery_fraction');text='Unavailable'
    if window:
        a,b=window.get('available_observations'),window.get('expected_observations')
        text=(f'{a}/{b} session closes' if a is not None and b is not None else 'Coverage unavailable')+' · '+window.get('status','Unknown').capitalize()
        if window.get('exclusion_reason'):text+=' · '+window['exclusion_reason']
    metadata=record.get('provenance',{}).get('metadata',{}).get(symbol,{})
    provenance=metadata.get('provenance',{});estimates=provenance.get('reconstruction',[])
    original=provenance.get('upstream_status',metadata.get('status',{}))
    if estimates:text+=' · Estimates used'
    tip=('Recovery eligibility counts available/expected analytical session closes, not source candles. '
        'Original missing provider candles and any estimates used are separate evidence; estimates are not recovered exchange candles.\n'
        +json.dumps({'recovery_window':window or 'Legacy evidence not stored','original_source_status':original,
            'retained_input_status':metadata.get('status'),'source_candle_estimates_used':estimates,
            'analytical_quality':data.get('quality',{}).get(symbol)},indent=2))
    return text,tip,not bool(window)


def overview_summary(record):
    """Format the displayed evidence; preserve stored breadth/eligibility semantics."""
    u=record['universe'];data=record['analytics'];breadth=data['breadth']
    metadata=u['instruments'][0]['metadata'];crypto=metadata['asset_class']=='crypto'
    noun='Tokens' if crypto else 'Stocks';benchmark=u.get('benchmark')
    currency=u.get('analytical_currency') or metadata.get('quote_currency') or 'analytical currency'
    horizon=str(u['primary_horizon']);eligible=breadth.get('eligible')
    value=data['metrics'].get(benchmark,{}).get('returns_pct',{}).get(horizon) if benchmark else None
    benchmark_value=(f'{value:+.2f}%' if value is not None and pd.notna(value) else 'Unavailable') if benchmark else 'Not applicable'
    def participation(numerator):
        if eligible is None or eligible<=0 or numerator is None or pd.isna(numerator):return 'Unavailable'
        return f'{numerator} of {eligible}'
    cards=[
        (f'{benchmark} return' if benchmark else 'Benchmark return',benchmark_value,
            f'Over the primary period, in {currency}.' if benchmark else 'No benchmark configured.'),
        (f'{noun} gaining in {currency}',participation(breadth.get('positive')),
            'Eligible constituents with a positive return.'),
        (f'{noun} beating {benchmark}' if benchmark else f'{noun} beating benchmark',
            participation(breadth.get('outperforming')) if benchmark else 'Not applicable',
            'Outperformance can occur even with a negative return.' if benchmark else 'No benchmark configured.')]
    session=data.get('effective_session')
    through=pd.Timestamp(session).strftime('%d %B %Y').lstrip('0') if session is not None and pd.notna(session) else 'Unavailable'
    configured=breadth.get('configured')
    coverage=f'{eligible} of {configured} {noun.lower()}' if eligible is not None and configured is not None and configured>0 else 'Unavailable'
    units='completed UTC days' if crypto else 'completed trading sessions'
    period=f"Period: {u['primary_horizon']} {units} · Through {through} · Coverage: {coverage}"
    help_text='Coverage uses the stored primary-horizon eligible and configured constituent counts. The benchmark is excluded from constituent counts. Overall GAPPED status can coexist with eligible metric windows. Select an instrument and inspect metric windows / exclusions for full evidence.'
    exclusions=[]
    for symbol in data['metrics']:
        if symbol==benchmark:continue
        evidence=data.get('metric_eligibility',{}).get(symbol,{}).get('ranking',{})
        if evidence.get('exclusion_reason'):exclusions.append(symbol+': '+evidence['exclusion_reason'])
    if exclusions:help_text+='\n\n'+'\n'.join(exclusions)
    affected={symbol:reconstruction_note(record,symbol) for symbol in record['provenance']['metadata'] if reconstruction_note(record,symbol)}
    return {'cards':cards,'period':period,'coverage_help':help_text,'affected':affected,
        'details':f"Configured horizons: {u['horizons']} completed sessions · Analytical currency: {currency} · Price basis: {metadata['price_basis']} closes"}


def performance_summary(record):
    """Describe stored performance results and their own periods, without recalculation."""
    u=record['universe'];data=record['analytics'];meta=u['instruments'][0]['metadata']
    crypto=meta['asset_class']=='crypto';noun='token' if crypto else 'stock'
    units='completed UTC days' if crypto else 'completed trading sessions'
    currency=u.get('analytical_currency') or meta.get('quote_currency') or 'Unavailable'
    benchmark=u.get('benchmark');reference=benchmark or 'None (absolute returns)'
    def date(value,with_time=False):
        if value is None or pd.isna(value):return 'Unavailable'
        stamp=pd.Timestamp(value)
        if with_time:
            stamp=stamp.tz_localize('UTC') if stamp.tzinfo is None else stamp.tz_convert('UTC')
        return stamp.strftime('%d %b %Y %H:%M' if with_time else '%d %B %Y').lstrip('0')
    def chart_context(key):
        dates=data.get('session_closes_utc',[]);values=list(data.get(key,{}).values())
        valid=[i for i in range(len(dates)) if any(i<len(points) and points[i] is not None and pd.notna(points[i]) for points in values)]
        period=f"{date(dates[valid[0]],True)} – {date(dates[valid[-1]],True)}" if valid else 'Unavailable'
        base=data.get('index_base_session');sessions=data.get('sessions',[])
        base_close=dates[sessions.index(base)] if base in sessions and sessions.index(base)<len(dates) else None
        return (f'Session-close timestamps (UTC): {period} · Benchmark: {reference} · Currency: {currency}\n'
            f'Index base session: {date(base)} (close {date(base_close,True)} UTC) · Latest completed analytical session: {date(data.get("effective_session"))} · Observation cutoff: {date(record.get("cutoff_utc"),True)} UTC')
    horizons=[str(v) for v in u['horizons']]
    windows=', '.join(horizons[:-1])+' and '+horizons[-1] if len(horizons)>1 else horizons[0]
    common='Missing sessions remain gaps; the chart uses the retained data period rather than only the primary horizon. Viewing a shorter range does not rebase the index.'
    if crypto and data.get('sessions') and data.get('session_closes_utc'):
        common+=f' A close at {date(data["session_closes_utc"][-1],True)} UTC completes the {date(data["sessions"][-1])} UTC session.'
    elif not crypto:
        common+=f' Equity close timestamps follow the supplied {meta.get("calendar","trading")} session schedule, including shortened sessions.'
    indexed=(f'Compare {noun} price performance from a common starting value of 100. '
        f'A value of 120 means a 20% gain since that starting point, not the {noun}’s price.')
    if benchmark:
        wealth=(f'Compare each {noun}’s performance with {benchmark} from a common starting value of 100. '
            f'Above 100 means it has outperformed {benchmark} since that point; a rising line means it is gaining ground against {benchmark}. '
            f'Relative gains can occur while the asset’s {currency} price falls.')
        heat=(f'Compare {noun} returns against {benchmark} over {windows} {units}. '
            f'Values are percentage-point differences: +5 means the {noun}’s return exceeded {benchmark}’s by 5 percentage points; — indicates an unavailable comparison.')
        wealth_formula=f'Asset indexed wealth / {benchmark} indexed wealth × 100. '+common
        heat_formula=f'Asset return minus {benchmark} return for each column’s horizon, in percentage points. Both required return windows must be eligible; hover cells for the preserved coverage and exclusion reason.'
    else:
        wealth=(f'With no benchmark configured, this chart shows each {noun}’s indexed performance from a common starting value of 100. '
            'Above 100 means a gain since that point; a rising line means a gain rather than benchmark outperformance.')
        heat=(f'With no benchmark configured, compare absolute {noun} returns over {windows} {units}. '
            'Values are percentages: +5 means a 5% gain over that column’s period; — indicates an unavailable return.')
        wealth_formula='No benchmark comparison applies; the chart repeats indexed performance. '+common
        heat_formula='Absolute asset return for each column’s horizon, in percent. Hover cells for the preserved required-window coverage and exclusion reason.'
    correlation=('See how closely assets’ session returns moved together over the stored window. '
        'Values near +1 indicate similar movement, near 0 little linear relationship, and near −1 opposite movement; marked cells show incomplete or unknown pair coverage, with full counts in tooltips.')
    cw=data.get('correlation_window')
    window=f'{cw} {units}' if isinstance(cw,int) else 'Full retained window (legacy observation)'
    correlation_period=f'Window: {window} · Through {date(data.get("effective_session"))} · Benchmark: {reference} · Currency: {currency}'
    return [
        (indexed,f'Benchmark: {reference} · Currency: {currency}','Analytical-currency session close / the same asset’s close at the common base × 100. '+common+'\n\n'+chart_context('indexed')),
        (wealth,f'Benchmark: {reference} · Currency: {currency}',wealth_formula+'\n\n'+chart_context('relative_indexed')),
        (heat,f'Horizons: {windows} {units} · Through {date(data.get("effective_session"))} · Benchmark: {reference} · Currency: {currency}',heat_formula),
        (correlation,correlation_period,'Pearson correlation of session returns within the stored window, using available paired values without filling gaps. Each cell retains its own paired-return eligibility; detailed instrument evidence remains available on Portfolio overview.')]


def heatmap_labels(record,sort_horizon=None,descending=True):
    u=record['universe'];benchmark=u.get('benchmark');crypto=u['instruments'][0]['metadata']['asset_class']=='crypto'
    h=u['primary_horizon'] if sort_horizon is None else sort_horizon;sort_unit='day' if crypto else 'session'
    headings=[f"{v} {'day' if crypto else 'session'}{'' if v==1 else 's'}" for v in u['horizons']]
    measure=f'Return minus {benchmark} · percentage points' if benchmark else 'Absolute return · percent (no benchmark configured)'
    sorting=f'Sorted by {h}-{sort_unit} '+(f'outperformance of {benchmark}' if benchmark else 'absolute return')+(' · highest first' if descending else ' · lowest first')
    key=(f'Green = ahead of {benchmark}; red = behind; neutral = equal; — = unavailable. ' if benchmark else
        'Green = gain; red = loss; neutral = unchanged; — = unavailable. ')
    return headings,measure,sorting,key+'Colours show direction only, not magnitude; signs use unrounded values.'


def heatmap_order(record,horizon,descending=True):
    metrics=record['analytics']['metrics'];benchmark=record['universe'].get('benchmark');h=str(horizon)
    available=[];missing=[]
    for symbol,row in metrics.items():
        if symbol==benchmark:continue
        value=row['relative_pp'].get(h)
        if value is None or not math.isfinite(float(value)):missing.append(symbol)
        else:available.append(symbol)
    available.sort(key=lambda symbol:((-1 if descending else 1)*metrics[symbol]['relative_pp'][h],symbol))
    return available+sorted(missing)+([benchmark] if benchmark in metrics else [])


def heatmap_cell(record,symbol,horizon):
    data=record['analytics'];u=record['universe'];benchmark=u.get('benchmark');h=str(horizon)
    currency=u.get('analytical_currency') or u['instruments'][0]['metadata']['quote_currency']
    metrics=data['metrics'];value=metrics[symbol]['relative_pp'].get(h)
    available=value is not None and math.isfinite(float(value))
    text=('0.00' if value==0 else f'{value:+.2f}'.replace('-','−')) if available else '—'
    colour='#252d3b' if symbol==benchmark or not available or value==0 else '#19443b' if value>0 else '#512d38'
    def precise(value,unit):
        return repr(float(value))+unit if value is not None and math.isfinite(float(value)) else 'Unavailable'
    own=metrics[symbol]['returns_pct'].get(h)
    lines=[f'{symbol} return ({currency}): '+precise(own,'%')]
    if benchmark:
        lines+=[f'{benchmark} benchmark return ({currency}): '+precise(metrics.get(benchmark,{}).get('returns_pct',{}).get(h),'%'),
            f'Difference ({symbol} minus {benchmark}): '+precise(value,' pp')]
    else:lines+=['No benchmark configured; this cell shows the absolute return: '+precise(value,'%')]
    units='completed UTC days' if u['instruments'][0]['metadata']['asset_class']=='crypto' else 'completed trading sessions'
    lines+=[f'Horizon: {horizon} {units}. Values above are stored at full precision.',
        'Colour indicates the unrounded sign, not the size of the difference.']
    def evidence(label,metric):
        if not metric:return [label+': Legacy evidence not stored; inspect the original observation.']
        return [f"{label}: {metric['available_observations']}/{metric['expected_observations']} session closes · {metric['status']} (minimum {metric['minimum_observations']})",
            f"Window: {metric['window_start']} – {metric['window_end']} · Partial coverage: {metric['partial_coverage']}",
            'Exclusion: '+(metric.get('exclusion_reason') or 'None')]
    eligibility=data.get('metric_eligibility',{})
    lines+=evidence('Instrument eligibility',eligibility.get(symbol,{}).get('returns_pct',{}).get(h))
    if benchmark:lines+=evidence('Benchmark eligibility',eligibility.get(benchmark,{}).get('returns_pct',{}).get(h))
    lines+=evidence('Comparison eligibility',eligibility.get(symbol,{}).get('relative_pp',{}).get(h))
    for who in dict.fromkeys([symbol]+([benchmark] if benchmark else [])):
        note=reconstruction_note(record,who)
        if note:lines.append(who+': '+note)
    if symbol==benchmark:lines.append('Benchmark row: reference only, excluded from constituent ranking; neutral colour.')
    return text,colour,'\n'.join(lines)


def historical_heatmap_summary(record,result,selected):
    """Describe the original sampled cohorts; selection only changes visibility."""
    rows=result['rows'];names=list(result['persistence']);h=result['horizon']
    benchmark=result.get('benchmark');relative=result['relative'] and bool(benchmark)
    crypto=record['universe']['instruments'][0]['metadata']['asset_class']=='crypto'
    horizon='seven' if h==7 else str(h)
    title=f'Historical {horizon}-session returns'+(f' versus {benchmark}' if relative else ' · absolute returns')
    date=lambda value:pd.Timestamp(value).strftime('%d %b %Y')
    bounds=f"{date(rows[0]['session'])}–{date(rows[-1]['session'])}" if rows else 'No sampled sessions'
    context=f"{len(rows)} {result['sampling']} samples · {bounds} · Reconstructed from retained prices"
    leaders=[(r['ranking'][0] if r['ranking'] else None) for r in rows]
    labels=[s+(' (hidden)' if s not in selected else '') if s else 'Unavailable' for s in leaders]
    sequence='Sampled leaders: '+(' → '.join(labels) if labels else 'Unavailable')
    dates='\n'.join(f"{date(r['session'])} · {r['cutoff_utc']} · {label}" for r,label in zip(rows,labels))
    measure=f'Return minus {benchmark} · percentage points' if relative else 'Absolute return · percent'
    key=(f'Green = ahead of {benchmark}; red = behind; neutral = equal; — = unavailable. ' if relative else
        'Green = gain; red = loss; neutral = unchanged; — = unavailable. ')
    key+='Colours show direction only, not magnitude; signs use unrounded values.'
    unit='completed UTC days' if crypto else 'completed trading sessions'
    explanation=f'Cells show {h}-session returns ending at each sampled session, not ranks or necessarily returns between adjacent rows.'
    details=(f'Each row uses {h} {unit} ending at its sampled session, requiring {h+1} eligible session closes. '
        +('Asset return minus '+benchmark+' return, in percentage points.' if relative else 'Asset return, in percent.')
        +' Weekly sampling uses seven-calendar-day weeks ending on the latest completed session weekday; each week uses its last available analytical session. Daily sampling uses each candidate analytical session. '
        +'The original leader and eligible cohort are retained when assets are hidden; bold marks the original winning cell when visible. Eligibility is eligible constituents versus configured exploration targets, excluding its benchmark. '
        +f"Analytical currency: {record['universe'].get('analytical_currency') or record['universe']['instruments'][0]['metadata'].get('quote_currency','Unavailable')}. Stored observation benchmark: {record['universe'].get('benchmark') or 'None'}. "
        +'Reconstructed from retained prices describes this exploration, not whether individual source candles were estimated. Hover cells for full precision and sample evidence; View rank evidence on Rank chart retains all samples.')
    return {'title':title,'context':context,'leaders':sequence,'dates':dates,'measure':measure,'key':key,
        'explanation':explanation,'details':details,'leader_labels':labels,'names':names}


def correlation_cell(record,symbol,other):
    data=record['analytics'];value=data['correlations'].get(symbol,{}).get(other)
    valid=value is not None and math.isfinite(float(value))
    evidence=data.get('metric_eligibility',{}).get(symbol,{}).get('correlations',{}).get(other)
    available=evidence.get('available_observations') if evidence else None
    expected=evidence.get('expected_observations') if evidence else None
    full=available is not None and expected is not None and expected>0 and available==expected
    badge='' if full else f'[{available}/{expected}]' if available is not None and expected is not None else '[?]'
    text=f'{value:.2f}'.replace('-','−') if valid else '—'
    if badge:text+='\n'+badge
    if not valid:colour='#303b4a'
    elif symbol==other:colour='#252d3b'
    else:
        t=min(1.,abs(float(value)));end=(102,80,128) if value<0 else (35,89,117);zero=(37,45,59)
        colour='#'+''.join(f'{round(a+(b-a)*t):02x}' for a,b in zip(zero,end))
    lines=[f'Pair: {symbol} / {other}', 'Correlation (full precision): '+(repr(float(value)) if valid else 'Unavailable'),
        f'Valid / expected return pairs: {available if available is not None else "Unknown"}/{expected if expected is not None else "Unknown"}']
    if evidence:
        lines += [f"Window: {evidence.get('window_start')} – {evidence.get('window_end')}",
            f"Eligibility: {evidence.get('status')} · Minimum paired returns: {evidence.get('minimum_observations')}",
            'Exclusion: '+(evidence.get('exclusion_reason') or 'None'),f"Partial coverage: {evidence.get('partial_coverage')}"]
    else:lines.append('Legacy observation: detailed paired-return eligibility was not stored.')
    for who in dict.fromkeys([symbol,other]):
        note=reconstruction_note(record,who)
        if note:lines.append(who+': '+note)
    if symbol==other:lines.append('Self-correlation: diagonal muted to emphasise comparisons between different assets.')
    return {'text':text,'colour':colour,'tooltip':'\n'.join(lines),'full':full,'available':available,'expected':expected,'valid':valid,'value':value,'badge':badge}


def correlation_coverage(record,symbols):
    cells=[correlation_cell(record,s,t) for s in symbols for t in symbols]
    if not cells:return 'No pair coverage available'
    if all(cell['full'] for cell in cells):
        counts={cell['expected'] for cell in cells}
        return f'All pairs: {next(iter(counts))}/{next(iter(counts))} valid returns' if len(counts)==1 else 'All pairs have full coverage; counts vary (see tooltips)'
    return 'Incomplete pair coverage · badges = valid/expected returns · [?] = unknown'


def correlation_order(record,reference):
    metrics=record['analytics']['metrics'];values=record['analytics']['correlations']
    valid=[];missing=[]
    for symbol in metrics:
        if symbol==reference:continue
        value=values.get(symbol,{}).get(reference)
        if value is not None and math.isfinite(float(value)):valid.append(symbol)
        else:missing.append(symbol)
    return sorted(valid,key=lambda s:(-values[s][reference],s))+sorted(missing)


def compatible_rank_records(record,records):
    if not record:return []
    return [r for r in records if r['universe']['id']==record['universe']['id'] and r['origin']==record['origin']
        and r['comparison_key']==record['comparison_key'] and r['cutoff_utc']<=record['cutoff_utc']]


def rank_history_samples(record,records=None,result=None):
    if result is not None:
        return [{'cutoff_utc':row['cutoff_utc'],'session':row['session'],'ranks':row['ranks'],
            'eligibility':row['eligibility'],'cohort':row['eligible_cohort'],'cohort_note':row['cohort_note'],
            'rank_changes':row['rank_changes'],'origin':'RECONSTRUCTED'} for row in result['rows']]
    return [{'cutoff_utc':r['cutoff_utc'],'session':r['analytics'].get('effective_session'),
        'ranks':{s:metric['rank'] for s,metric in r['analytics']['metrics'].items()},
        'eligibility':{s:e.get('ranking') for s,e in r['analytics'].get('metric_eligibility',{}).items()},
        'cohort':r['analytics']['ranking'],'cohort_note':r['analytics']['memory_status'],
        'origin':r['origin'],'observation_id':r['id'],'comparison_key':r['comparison_key'],'revision':r['revision']}
        for r in compatible_rank_records(record,records or [])]


def samples_without_eligible_ranks(samples):
    # Use the generated sample's original eligible cohort, never the displayed subset.
    return [sample for sample in samples if sample.get('cohort')==[]
        and not any(rank is not None for rank in sample.get('ranks',{}).values())]


def rank_history_summary(record,samples,retained=False,result=None):
    mode='Explore retained history' if retained else 'Saved observation ranks'
    if not record:
        explanation='Ranks reconstructed from retained prices; rank 1 is strongest.' if retained else 'Ranks from saved observations; rank 1 is strongest.'
        return explanation+' Select an observation to inspect its evidence.',mode+(' · 0 samples' if retained else ' · 0 observations')+' · 0 effective sessions','No displayed observation to explore.' if retained else 'No saved rank observations to display.'
    u=record['universe'];horizon=result['horizon'] if result else u['primary_horizon']
    benchmark=result['benchmark'] if result else u.get('benchmark')
    relative=result['relative'] if result else bool(benchmark)
    comparison=f'Benchmark-relative to {benchmark}' if relative and benchmark else 'Absolute comparison'
    units='completed UTC days' if u['instruments'][0]['metadata']['asset_class']=='crypto' else 'completed trading sessions'
    basis=f'returns relative to {benchmark}' if relative and benchmark else 'absolute returns'
    if retained:
        sampling=result['sampling'] if result else 'selected'
        explanation=f'Ranks reconstructed at {sampling} historical session cutoffs using a {horizon}-session horizon ({basis}); rank 1 is strongest. Ranks describe position within each eligible portfolio, not necessarily positive returns; connecting lines are guides between samples.'
    else:
        explanation=f'Ranks from saved observations: rank 1 is strongest; flat lines mean unchanged ranks at the available observation cutoffs. Ranks compare {basis} within the eligible portfolio, not necessarily positive returns; lines are visual guides between samples.'
    sessions={s['session'] for s in samples if s.get('session') is not None};unknown=sum(s.get('session') is None for s in samples)
    depth=f'{len(sessions)}'+(' known' if unknown else '')
    origin='RECONSTRUCTED' if retained else record['origin']
    count_label=('sample' if retained else 'observation')+('s' if len(samples)!=1 else '')
    session_label='distinct effective session'+('s' if len(sessions)!=1 else '')
    context=f"{mode} · {origin} · Horizon: {horizon} {units} · {comparison}\n{len(samples)} {count_label} · {depth} {session_label} · Portfolio: {len(u['instruments'])} configured instruments"
    if unknown:context+=f' · Missing session identifiers: {unknown} observations'
    targets=len(result['persistence']) if result else record['analytics'].get('breadth',{}).get('configured')
    context+=f' · Ranking targets: {targets if targets is not None else "Unavailable"}'
    def cutoff(value):return pd.Timestamp(value).tz_convert('UTC').strftime('%d %b %Y %H:%M:%S')
    if len(samples)==1:context+=' · Actual cutoff (UTC): '+cutoff(samples[0]['cutoff_utc'])
    elif samples:context+=' · First / last cutoffs (UTC): '+cutoff(samples[0]['cutoff_utc'])+' – '+cutoff(samples[-1]['cutoff_utc'])
    else:context+=' · Cutoffs: unavailable'
    notice=('No reconstructed samples displayed. Choose settings and run exploration.' if retained else 'No saved observations in this compatible comparison chain.') if not samples else ''
    if not retained and len(sessions)==1 and not unknown:notice='Insufficient session history to assess persistence.'
    if unknown:notice='Effective-session identifiers are unavailable for some observations; session depth is incomplete.'
    empty=samples_without_eligible_ranks(samples) if retained else []
    if empty:
        notice+=('\n' if notice else '')+f'Some sampled cutoffs have no eligible ranks ({len(empty)} of {len(samples)}); hover this notice or inspect evidence for reasons.'
    return explanation,context,notice


def metric_history_support(record,records):
    """Identify the saved calculation's supporting cutoffs, or report uncertainty."""
    data=record['analytics'];reason='';priors=[]
    if record.get('calculation_version')!=CALCULATION_VERSION:reason='Supporting-cutoff rules cannot be verified for this calculation version.'
    elif not record.get('recorded_at_utc'):reason='The original recording timestamp is unavailable.'
    else:
        cutoff=pd.Timestamp(record['cutoff_utc']);recorded=pd.Timestamp(record['recorded_at_utc'])
        candidates=[r for r in compatible_rank_records(record,records) if r['id']!=record['id'] and r.get('recorded_at_utc')
            and pd.Timestamp(r['cutoff_utc'])<cutoff and pd.Timestamp(r['recorded_at_utc'])<=recorded]
        candidates.sort(key=lambda r:(r['cutoff_utc'],r['recorded_at_utc'],r['id']),reverse=True)
        unique={}
        for r in candidates:unique.setdefault(r['cutoff_utc'],r)
        priors=list(unique.values())[:5]  # Existing pinned calculation's saved-history rule.
        if len(priors)!=data.get('comparable_prior_observations'):reason='Retained cutoffs do not establish the saved supporting count.'
        elif any(set(r['analytics']['ranking'])!=set(data['ranking']) for r in priors):reason='Supporting eligible-cohort evidence is inconsistent.'
    return {'verified':not reason,'priors':priors,'reason':reason}


def quartile_cell(record,symbol,support):
    data=record['analytics'];fraction=data['metrics'][symbol]['previous_top_quartile_fraction']
    if fraction is None or not math.isfinite(float(fraction)):return '—','No earlier top-quarter fraction is available in this saved observation.'
    percentage=f'{fraction*100:.1f}'.rstrip('0').rstrip('.')+'%'
    prior=support['priors'];threshold=max(1,math.ceil(len(data['ranking'])/4))
    ranks=[r['analytics']['metrics'].get(symbol,{}).get('rank') for r in prior]
    verified=support['verified'] and bool(prior) and symbol in data['ranking'] and all(rank is not None for rank in ranks)
    hits=sum(rank<=threshold for rank in ranks) if verified else None
    if verified:verified=math.isclose(fraction,hits/len(prior),rel_tol=0,abs_tol=1e-12)
    text=percentage+(f' ({hits} of {len(prior)})' if verified else ' (support unverified)')
    lines=['Saved fraction (full precision): '+repr(float(fraction)),
        'This summarizes earlier observations, not a persistence score or a trading signal.']
    if verified:
        sessions={r['analytics'].get('effective_session') for r in prior};known=sessions-{None}
        lines += [f'Support: {hits} of {len(prior)} earlier comparable observations in the top quarter (rank 1–{threshold} of {len(data["ranking"])} eligible constituents).',
            f'Earlier effective sessions: {len(known)} known'+(' · some session identifiers unavailable' if None in sessions else ''),
            'Effective-session span: '+(' – '.join([min(known),max(known)]) if known else 'Unavailable'),
            'Supporting UTC cutoffs (latest first):']
        lines += [r['cutoff_utc']+' · effective session '+str(r['analytics'].get('effective_session') or 'Unknown') for r in prior]
    else:lines.append('Supporting counts/session span unverified: '+(support['reason'] or 'The available ranks do not confirm this saved fraction.'))
    return text,'\n'.join(lines)


def recent_matrix_correlation_same(record):
    data=record['analytics'];benchmark=record['universe'].get('benchmark')
    if not benchmark:return True
    window=data.get('correlation_window')
    if window is None:return False
    for symbol in data['metrics']:
        if symbol==benchmark:continue
        recent=data.get('divergence',{}).get(symbol,{})
        if recent.get('window_sessions')!=window:return False
        if recent.get('recent_correlation')!=data['correlations'].get(symbol,{}).get(benchmark):return False
    return True


def export_observation(record, directory):
    directory = Path(directory) / record['id']
    directory.mkdir(parents=True, exist_ok=False)
    (directory/'observation.json').write_text(json.dumps(plain(record), indent=2, allow_nan=False), encoding='utf-8')
    with (directory/'comparisons.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.writer(stream)
        writer.writerow(['instrument', 'rank', 'rank_change', 'relative_pp', 'relative_momentum_pp_per_session', 'drawdown_pct', 'recovery_fraction', 'quality', 'reconstruction'])
        h = str(record['universe']['primary_horizon'])
        for symbol, row in record['analytics']['metrics'].items():
            writer.writerow([symbol, row['rank'], row['rank_change'], row['relative_pp'][h], row['relative_momentum_pp_per_session'], row['drawdown_pct'], row['recovery_fraction'], record['analytics']['quality'][symbol]['status'], reconstruction_note(record,symbol)])
    (directory/'summary.md').write_text(f"# {record['universe']['name']}\n\nOrigin: {record['origin']}\n\nRecorded: {record['recorded_at_utc']}\n\nCutoff: {record['cutoff_utc']}\n\nRanking: {', '.join(record['analytics']['ranking']) or 'No comparable ranking'}\n\nPrimary horizon: {h} completed sessions.\n\nCalculation: {record['calculation_version']}\n", encoding='utf-8')
    estimates=[symbol+': '+reconstruction_note(record,symbol) for symbol in record['analytics']['metrics'] if reconstruction_note(record,symbol)]
    if estimates:
        with (directory/'summary.md').open('a',encoding='utf-8') as stream:
            stream.write('\n## Reconstructed candle estimates\n\nLinear midpoint OHLC estimates; volume unknown. Original provider inputs are retained in observation.json.\n\n'+'\n'.join(estimates)+'\n')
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
    apply_theme(window)
    container = QWidget();layout = QVBoxLayout(container);window.setCentralWidget(container)
    layout.setSpacing(6)
    toolbar = QHBoxLayout();layout.addLayout(toolbar)
    toolbar.addWidget(QLabel('Research portfolio'))
    choices = QComboBox();choices.setObjectName('portfolio_selector');choices.setMinimumContentsLength(22)
    choices.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    choices.setToolTip('A group of crypto assets or stocks to compare. You do not need to own the assets.')
    toolbar.addWidget(choices, 1)
    header_new=QPushButton('New portfolio');header_open=QPushButton('Open file')
    edit_button = QPushButton('Edit portfolio')
    for button in [header_new,edit_button,header_open]:toolbar.addWidget(button)
    observation_actions=QHBoxLayout();layout.addLayout(observation_actions)
    observation_actions.addWidget(QLabel('Observation'))
    csv_button = QPushButton('Analyse saved CSV');live_button = QPushButton('Acquire data && analyse');export_button = QPushButton('Export these results')
    live_button.setProperty('themeRole','primary')
    browse_button=QPushButton('Browse observations')
    for button in [live_button,csv_button,browse_button]:observation_actions.addWidget(button)
    observation_actions.addStretch(1)
    observation_hint='An observation saves market data and analytical results at a stated cutoff. You can reopen it later.'
    for button in [live_button,csv_button,browse_button]:button.setToolTip(observation_hint)
    result_actions=QHBoxLayout();layout.addLayout(result_actions)
    context = QLabel('Displayed results: none');context.setWordWrap(True);result_actions.addWidget(context,1)
    result_details_button=QToolButton();result_details_button.setText('Details');result_details_button.setCheckable(True)
    result_details_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    result_details_button.setArrowType(Qt.ArrowType.RightArrow)
    result_actions.addWidget(result_details_button);result_actions.addWidget(export_button)
    result_details=QLabel();result_details.setWordWrap(True);result_details.setTextFormat(Qt.TextFormat.PlainText)
    layout.addWidget(result_details);result_details.hide()
    result_details_button.toggled.connect(result_details.setVisible)
    result_details_button.toggled.connect(lambda checked:result_details_button.setArrowType(Qt.ArrowType.DownArrow if checked else Qt.ArrowType.RightArrow))
    status = QLabel('Choose a research portfolio to begin.');status.setWordWrap(True);layout.addWidget(status)
    definition_notice=QLabel();definition_notice.setWordWrap(True);definition_notice.setObjectName('displayed_definition_notice')
    definition_notice.setTextFormat(Qt.TextFormat.PlainText)
    definition_notice.setStyleSheet('color:#fbd38d;background:#382f22;padding:5px;');layout.addWidget(definition_notice);definition_notice.hide()
    setup = QDialog(window);setup.setWindowTitle('Research portfolio / offline cutoff');setup.resize(900, 720)
    setup_layout = QVBoxLayout(setup)
    editor_toolbar=QHBoxLayout();setup_layout.addLayout(editor_toolbar)
    save_button=QPushButton('Save definition');editor_toolbar.addWidget(save_button)
    cutoff_edit = QLineEdit();cutoff_edit.setPlaceholderText('ISO UTC timestamp')
    cutoff_edit.setObjectName('active_definition_cutoff')
    cutoff_form=QFormLayout();cutoff_form.addRow('Offline cutoff for saved CSV',cutoff_edit);setup_layout.addLayout(cutoff_form)
    editor_tabs=QTabWidget();setup_layout.addWidget(editor_tabs,1)
    editor = QPlainTextEdit();editor.setObjectName('universe_definition_editor');editor_tabs.addTab(editor,'Advanced JSON')
    form_widget=QWidget();form=QFormLayout(form_widget)
    form_scroll=QScrollArea();form_scroll.setWidgetResizable(True);form_scroll.setWidget(form_widget)
    definition_page=QWidget();definition_layout=QVBoxLayout(definition_page)
    definition_layout.setContentsMargins(0,0,0,0)
    definition_splitter=QSplitter(Qt.Orientation.Vertical)
    definition_splitter.addWidget(form_scroll);definition_layout.addWidget(definition_splitter)
    editor_tabs.insertTab(0,definition_page,'Portfolio definition');editor_tabs.setCurrentIndex(0)
    dialog_actions=QHBoxLayout();setup_layout.addLayout(dialog_actions)
    use_button=QPushButton('Use definition and cutoff');cancel_button=QPushButton('Cancel')
    dialog_actions.addWidget(use_button);dialog_actions.addWidget(cancel_button)
    fields={key:QLineEdit() for key in ['id','name','horizons','primary_horizon','analytical_currency','lookback_days','correlation_window']}
    asset_kind=QComboBox();asset_kind.addItem('Crypto','crypto');asset_kind.addItem('Stocks','equity');form.addRow('Asset class',asset_kind)
    for key,field in fields.items():form.addRow(key.replace('_',' ').capitalize(),field)
    benchmark_choice=QComboBox();benchmark_choice.setEditable(True);form.addRow('Benchmark (blank = absolute)',benchmark_choice)
    instruments_table=QTableWidget(0,5);instruments_table.setHorizontalHeaderLabels(['Symbol','Provider','Market','Native quote','Retained CSV (optional for live)'])
    instruments_panel=QGroupBox('Instruments');instruments_layout=QVBoxLayout(instruments_panel)
    instruments_table.setMinimumHeight(180);instruments_table.horizontalHeader().setStretchLastSection(True)
    instruments_layout.addWidget(instruments_table,1)
    definition_splitter.addWidget(instruments_panel)
    definition_splitter.setStretchFactor(0,1);definition_splitter.setStretchFactor(1,2)
    definition_splitter.setSizes([220,340])
    instrument_buttons=QHBoxLayout();add_instrument=QPushButton('Add instrument');remove_instrument=QPushButton('Remove selected instrument')
    instrument_buttons.addWidget(add_instrument);instrument_buttons.addWidget(remove_instrument);instruments_layout.addLayout(instrument_buttons)
    calendar_choice=QComboBox();calendar_choice.addItem('Continuous UTC (crypto)',None)
    calendars_path=HERE/'calendars/definitions.json'
    if calendars_path.exists():
        for item in json.loads(calendars_path.read_text()):calendar_choice.addItem(item['name'],item)
    form.addRow('Verified calendar',calendar_choice)
    calendar_preview=QLabel();calendar_preview.setWordWrap(True);form.addRow(calendar_preview)
    import_calendar=QPushButton('Import session calendar CSV');form.addRow(import_calendar)
    apply_fields=QPushButton('Apply fields to definition JSON');form.addRow(apply_fields)
    form.addRow(QLabel('The Advanced JSON tab retains explicit conversion-series mappings. Apply fields before saving or analysing.'))
    pages=QStackedWidget();layout.addWidget(pages,1)
    welcome=QWidget();welcome_box=QVBoxLayout(welcome);welcome_box.setContentsMargins(40,24,40,24)
    welcome_box.addStretch(1)
    welcome_heading=QLabel('Choose a research portfolio');welcome_heading.setObjectName('startup_heading')
    welcome_box.addWidget(welcome_heading)
    welcome_box.addWidget(QLabel('Explore a crypto ecosystem or stock sector, or create your own portfolio.'))
    welcome_box.addWidget(QLabel('A group of crypto assets or stocks to compare. You do not need to own the assets.'))
    example_actions=QVBoxLayout();welcome_box.addLayout(example_actions)
    welcome_actions=QHBoxLayout();welcome_box.addLayout(welcome_actions)
    welcome_new=QPushButton('New portfolio');welcome_open=QPushButton('Open portfolio file')
    welcome_actions.addWidget(welcome_new);welcome_actions.addWidget(welcome_open);welcome_actions.addStretch(1)
    welcome_observation=QLabel(observation_hint);welcome_observation.setWordWrap(True);welcome_box.addWidget(welcome_observation)
    welcome_box.addStretch(2);pages.addWidget(welcome)
    empty=QWidget();empty_box=QVBoxLayout(empty);empty_box.setContentsMargins(40,24,40,24);empty_box.addStretch(1)
    empty_title=QLabel('No observations yet');empty_title.setObjectName('startup_heading');empty_box.addWidget(empty_title)
    empty_text=QLabel('Analytical results need market data. Acquire data & analyse, or analyse saved CSV using the offline cutoff in Edit portfolio.')
    empty_text.setWordWrap(True);empty_box.addWidget(empty_text)
    empty_box.addWidget(QLabel(observation_hint));empty_box.addStretch(2);pages.addWidget(empty)
    tabs = QTabWidget();tabs.setObjectName('mainTabs');pages.addWidget(tabs)

    widgets = {}
    titles = ['Portfolio overview', 'Performance comparison', 'Rotation explorer', 'Recovery explorer', 'Analytical history']
    for title in titles:
        page = QWidget();box = QVBoxLayout(page);tabs.addTab(page, title);widgets[title] = box
    summary_cards=QHBoxLayout();widgets[titles[0]].addLayout(summary_cards)
    card_widgets=[]
    for key in ['benchmark','gaining','outperforming']:
        card=OverviewCard();card.setObjectName('overview_'+key+'_card')
        card.setStyleSheet('QGroupBox#overview_'+key+'_card{background:#1a202c;border:1px solid #2d3748;border-radius:6px;margin:0;padding:0;} QGroupBox#overview_'+key+'_card:focus{border-color:#90cdf4;}')
        card.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Preferred)
        card_box=QVBoxLayout(card);card_box.setContentsMargins(12,2,12,2);card_box.setSpacing(0)
        labels=[]
        for part,size,color in [('label',15,'#e2e8f0'),('value',26,'#e2e8f0'),('description',13,'#a0aec0')]:
            label=QLabel('Unavailable' if part=='value' else '')
            label.setObjectName('overview_'+key+'_'+part);label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True);label.setMinimumWidth(0)
            label.setStyleSheet(f'QLabel#overview_{key}_{part}{{font-size:{size}px;color:{color};'+('font-weight:600;' if part=='value' else '')+'}')
            card_box.addWidget(label);labels.append(label)
        summary_cards.addWidget(card,1);card_widgets.append(labels)
    overview_period=QLabel('No observation displayed');overview_period.setObjectName('overview_period')
    overview_period.setWordWrap(True);overview_period.setStyleSheet('font-size:14px;padding:4px 0;')
    widgets[titles[0]].addWidget(overview_period)
    reconstruction_notice=QWidget();reconstruction_notice.setObjectName('overview_reconstruction_notice')
    notice_box=QHBoxLayout(reconstruction_notice);notice_box.setContentsMargins(0,0,0,0)
    notice_label=QLabel('Contains reconstructed candle estimates');notice_label.setWordWrap(True)
    notice_label.setStyleSheet('font-size:14px;font-weight:600;color:#fbd38d;')
    affected_button=QPushButton('View affected instruments');notice_box.addWidget(notice_label,1);notice_box.addWidget(affected_button)
    widgets[titles[0]].addWidget(reconstruction_notice);reconstruction_notice.hide()
    analysis_details=QToolButton();analysis_details.setText('Analysis details');analysis_details.setCheckable(True)
    analysis_details.setAutoRaise(True);analysis_details.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    analysis_details.setArrowType(Qt.ArrowType.RightArrow);analysis_details.setObjectName('overview_analysis_details')
    widgets[titles[0]].addWidget(analysis_details,0,Qt.AlignmentFlag.AlignLeft)
    overview_details=QLabel();overview_details.setWordWrap(True);overview_details.setObjectName('overview_details_text')
    widgets[titles[0]].addWidget(overview_details);overview_details.hide()
    analysis_details.toggled.connect(overview_details.setVisible)
    analysis_details.toggled.connect(lambda expanded:analysis_details.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow))
    rank_table = QTableWidget();widgets[titles[0]].addWidget(rank_table)
    evidence_button=QPushButton('Inspect selected instrument metric windows / exclusions');widgets[titles[0]].addWidget(evidence_button)
    reconstruct_button=QPushButton('Reconstruct isolated Coinbase gaps')
    reconstruct_button.setToolTip('Create a separate RECONSTRUCTED observation from retained inputs. Estimate one missing hour between two real completed Coinbase candles; no acquisition.')
    reconstruct_button.setEnabled(False);widgets[titles[0]].addWidget(reconstruct_button)

    def chart(title,external=False,rank=False):
        axis=UTCDateAxis(orientation='bottom') if external else pg.DateAxisItem(orientation='bottom',utcOffset=0)
        axis.setStyle(tickTextOffset=8)
        if external:axis.enableAutoSIPrefix(False)
        axes={'bottom':axis}
        if rank:axes['left']=IntegerRankAxis(orientation='left')
        plot = pg.PlotWidget(title=title, axisItems=axes)
        style_plot(plot)
        if not external:plot.addLegend()
        if external:plot.setObjectName('performance_indexed_plot' if title.startswith('Indexed') else 'performance_relative_plot')
        plot.rank_chart=rank
        plot.external_assets=external;plot.asset_curves={};plot.names_with_data=set()
        plot.asset_menu=QMenu(plot)
        plot.asset_button=QPushButton('Choose assets');plot.asset_button.setMenu(plot.asset_menu)
        plot.asset_label=QLabel('Click a line to identify its asset');plot.asset_label.setWordWrap(True)
        return plot
    indexed_plot = chart('Indexed performance · 100 at common window start',external=True)
    relative_plot = chart('Benchmark-relative wealth index · 100 at common window start',external=True)
    heatmap = QTableWidget()
    heatmap.setMinimumHeight(140)
    def subpages(parent, entries):
        subtabs=QTabWidget();parent.addWidget(subtabs,1)
        boxes=[]
        for name,widget in entries:
            page=QWidget();box=QVBoxLayout(page);box.setContentsMargins(0,4,0,0)
            if isinstance(widget,pg.PlotWidget):
                controls=QHBoxLayout();widget.chart_controls=controls;controls.addWidget(widget.asset_button);controls.addWidget(widget.asset_label,1)
                box.addLayout(controls)
            if widget is not None:box.addWidget(widget,1)
            subtabs.addTab(page,name);boxes.append(box)
        return subtabs,boxes

    correlation_table=QTableWidget()
    performance_tabs,performance_boxes=subpages(widgets[titles[1]],[
        ('Indexed performance',indexed_plot),('Relative wealth',relative_plot),
        ('Return heatmap',heatmap),('Correlations',correlation_table)])
    performance_help=[]
    for index,box in enumerate(performance_boxes):
        explanation=QLabel('No observation displayed');explanation.setWordWrap(True)
        explanation.setTextFormat(Qt.TextFormat.PlainText);explanation.setObjectName(f'performance_explanation_{index}')
        explanation.setStyleSheet('font-size:14px;color:#e2e8f0;')
        period=QLabel();period.setWordWrap(True);period.setObjectName(f'performance_context_{index}')
        period.setTextFormat(Qt.TextFormat.PlainText);period.setStyleSheet('color:#a0aec0;')
        calculation=QLabel();calculation.setWordWrap(True);calculation.setTextFormat(Qt.TextFormat.PlainText)
        calculation.setObjectName(f'performance_calculation_{index}')
        more=QToolButton();more.setText('How this is calculated');more.setCheckable(True);more.setAutoRaise(True)
        more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon);more.setArrowType(Qt.ArrowType.RightArrow)
        more.toggled.connect(calculation.setVisible)
        more.toggled.connect(lambda expanded,button=more:button.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow))
        box.insertWidget(0,explanation);box.insertWidget(1,period)
        box.insertWidget(2,more,0,Qt.AlignmentFlag.AlignLeft);box.insertWidget(3,calculation);calculation.hide()
        performance_help.append((explanation,period,calculation))
    heatmap_measure=QLabel();heatmap_measure.setObjectName('heatmap_measure')
    heatmap_sort=QLabel();heatmap_sort.setObjectName('heatmap_sort')
    heatmap_key=QLabel();heatmap_key.setObjectName('heatmap_colour_key')
    heatmap_measure.setStyleSheet('font-size:14px;font-weight:600;color:#e2e8f0;')
    for label in [heatmap_measure,heatmap_sort,heatmap_key]:
        label.setWordWrap(True);label.setTextFormat(Qt.TextFormat.PlainText)
        performance_boxes[2].insertWidget(performance_boxes[2].indexOf(heatmap),label)
    correlation_controls=QHBoxLayout()
    correlation_controls.addWidget(QLabel('Compare with'))
    correlation_choice=QComboBox();correlation_choice.setObjectName('correlation_compare_with')
    correlation_choice.setMinimumContentsLength(8);correlation_choice.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    correlation_controls.addWidget(correlation_choice)
    show_correlations=QToolButton();show_correlations.setObjectName('correlation_show_list');show_correlations.setText('Show sorted list');show_correlations.setCheckable(True)
    show_correlations.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon);show_correlations.setArrowType(Qt.ArrowType.RightArrow)
    correlation_controls.addWidget(show_correlations)
    correlation_coverage_label=QLabel();correlation_coverage_label.setWordWrap(True);correlation_coverage_label.setObjectName('correlation_coverage')
    correlation_coverage_label.setToolTip('Counts refer to paired session returns. Complete coverage can still produce an undefined correlation, for example for constant returns.')
    correlation_coverage_label.setStyleSheet('background:#253244;color:#e2e8f0;padding:4px;border-radius:4px;')
    correlation_controls.addWidget(correlation_coverage_label,1)
    corr_box=performance_boxes[3];corr_box.insertLayout(corr_box.indexOf(correlation_table),correlation_controls)
    correlation_scale=QWidget();correlation_scale.setObjectName('correlation_scale')
    correlation_scale.setStyleSheet('#correlation_scale{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #665080,stop:0.5 #252d3b,stop:1 #235975);} QLabel{color:#e2e8f0;background:transparent;}')
    scale_layout=QHBoxLayout(correlation_scale);scale_layout.setContentsMargins(6,5,6,5)
    for text,alignment in [('−1 · opposite movement',Qt.AlignmentFlag.AlignLeft),('0 · little linear relationship',Qt.AlignmentFlag.AlignCenter),('+1 · similar movement',Qt.AlignmentFlag.AlignRight)]:
        label=QLabel(text);label.setWordWrap(True);label.setAlignment(alignment);scale_layout.addWidget(label,1)
    corr_box.insertWidget(corr_box.indexOf(correlation_table),correlation_scale)
    correlation_key=QLabel('Fixed scale: −1 to +1 · Diagonal muted · — = unavailable (hatched grey), not zero · Hover to trace a pair')
    correlation_key.setWordWrap(True);corr_box.insertWidget(corr_box.indexOf(correlation_table),correlation_key)
    corr_box.removeWidget(correlation_table)
    correlation_splitter=QSplitter(Qt.Orientation.Horizontal);correlation_splitter.addWidget(correlation_table)
    correlation_list=QTableWidget();correlation_list.setObjectName('correlation_sorted_list')
    correlation_list.setMinimumWidth(220);correlation_splitter.addWidget(correlation_list);correlation_list.hide()
    correlation_splitter.setStretchFactor(0,1);correlation_splitter.setStretchFactor(1,0);corr_box.addWidget(correlation_splitter,1)
    def show_correlation_list(visible):
        correlation_list.setVisible(visible)
        show_correlations.setArrowType(Qt.ArrowType.DownArrow if visible else Qt.ArrowType.RightArrow)
        show_correlations.setText('Hide sorted list' if visible else 'Show sorted list')
        if visible:correlation_splitter.setSizes([max(300,correlation_splitter.width()-250),250])
    show_correlations.toggled.connect(show_correlation_list)
    correlation_table.setObjectName('correlation_matrix');correlation_table.setMouseTracking(True);correlation_table.viewport().setMouseTracking(True)
    correlation_hover=CorrelationHoverDelegate(correlation_table);correlation_table.setItemDelegate(correlation_hover)
    def highlight_pair(row,column):
        correlation_hover.row=row;correlation_hover.column=column;correlation_table.viewport().update()
    correlation_table.cellEntered.connect(highlight_pair)
    correlation_table.hover_leave=HoverLeaveFilter(correlation_table,lambda:highlight_pair(-1,-1))
    correlation_table.viewport().installEventFilter(correlation_table.hover_leave)
    rotation_label=QLabel();rotation_label.setWordWrap(True)
    rotation_table=QTableWidget();rotation_plot=chart('Saved observation ranks · rank 1 is strongest',external=True,rank=True)
    rotation_plot.setObjectName('rotation_rank_plot');rotation_plot.getViewBox().invertY(True)
    rotation_plot.getAxis('bottom').setLabel('Observation / sample cutoff (UTC)')
    rotation_plot.getAxis('bottom').setHeight(max(72,window.fontMetrics().lineSpacing()*2+rotation_plot.getAxis('bottom').label.boundingRect().height()+16))
    # Hidden canonical owner; the same selection model backs every external panel.
    asset_selection=QListWidget(window);asset_selection.hide();asset_selection.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
    mode_row=QHBoxLayout();widgets[titles[2]].addLayout(mode_row)
    mode_row.addWidget(QLabel('Rank history mode'))
    rank_mode=QComboBox();rank_mode.setObjectName('rotation_history_mode')
    rank_mode.addItems(['Saved observation ranks','Explore retained history']);mode_row.addWidget(rank_mode)
    rank_mode_note=QLabel('Saved results; no recalculation.');rank_mode_note.setWordWrap(True);mode_row.addWidget(rank_mode_note,1)
    history_controls=QGroupBox('Retained history settings · changes apply only when exploration is run')
    history_controls.setObjectName('rotation_history_settings')
    controls_form=QGridLayout(history_controls);widgets[titles[2]].addWidget(history_controls);history_controls.hide()
    rolling_horizon=QSpinBox();rolling_horizon.setRange(1,365)
    rolling_period=QSpinBox();rolling_period.setRange(1,365);rolling_period.setValue(35)
    rolling_sampling=QComboBox();rolling_sampling.addItems(['weekly','daily'])
    rolling_benchmark=QComboBox();rolling_mode=QComboBox();rolling_mode.addItems(['Benchmark-relative','Absolute'])
    for i,(label,control) in enumerate([('Rank horizon',rolling_horizon),('History sessions',rolling_period),('Sampling',rolling_sampling),('Reconstruction benchmark',rolling_benchmark),('Comparison',rolling_mode)]):
        row=i//3;column=(i%3)*2;controls_form.addWidget(QLabel(label),row,column);controls_form.addWidget(control,row,column+1)
    for column in [1,3,5]:controls_form.setColumnStretch(column,1)
    rolling_button=QPushButton('Explore retained history');controls_form.addWidget(rolling_button,1,4,1,2)
    rotation_content=QVBoxLayout();widgets[titles[2]].addLayout(rotation_content,1)
    rolling_heatmap=QTableWidget()
    rotation_tabs,rotation_boxes=subpages(rotation_content,[('Rank chart',rotation_plot),('Metrics',rotation_table),('Historical heatmap',rolling_heatmap)])
    metrics_heading=QLabel('Saved observation metrics');metrics_heading.setObjectName('rotation_metrics_heading')
    metrics_heading.setStyleSheet('font-size:18px;font-weight:600;color:#e2e8f0;')
    rotation_label.setObjectName('rotation_metrics_context')
    metrics_explanation=QLabel();metrics_explanation.setWordWrap(True);metrics_explanation.setObjectName('rotation_metrics_explanation')
    metrics_notice=QLabel();metrics_notice.setWordWrap(True);metrics_notice.setObjectName('rotation_metrics_notice')
    metrics_notice.setStyleSheet('font-weight:600;color:#fbd38d;background:#382f22;padding:5px;');metrics_notice.hide()
    metrics_calculation=QLabel();metrics_calculation.setWordWrap(True);metrics_calculation.setObjectName('rotation_metrics_calculation')
    metrics_more=QToolButton();metrics_more.setText('How this is calculated');metrics_more.setCheckable(True);metrics_more.setAutoRaise(True)
    metrics_more.setObjectName('rotation_metrics_more');metrics_more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    metrics_more.setArrowType(Qt.ArrowType.RightArrow)
    metrics_more.toggled.connect(metrics_calculation.setVisible)
    metrics_more.toggled.connect(lambda expanded:metrics_more.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow))
    for i,widget in enumerate([metrics_heading,rotation_label,metrics_explanation,metrics_notice,metrics_more,metrics_calculation]):rotation_boxes[1].insertWidget(i,widget)
    rotation_boxes[1].setAlignment(metrics_more,Qt.AlignmentFlag.AlignLeft);metrics_calculation.hide()
    rotation_table.setObjectName('rotation_metrics_table')
    rank_explanation=QLabel();rank_explanation.setWordWrap(True);rank_explanation.setObjectName('rotation_rank_explanation')
    rank_context=QLabel();rank_context.setWordWrap(True);rank_context.setObjectName('rotation_rank_context')
    rank_notice=QLabel();rank_notice.setWordWrap(True);rank_notice.setObjectName('rotation_rank_notice')
    rank_notice.setStyleSheet('font-weight:600;color:#fbd38d;background:#382f22;padding:5px;')
    for i,label in enumerate([rank_explanation,rank_context,rank_notice]):rotation_boxes[0].insertWidget(i,label)
    rolling_note=QLabel();rolling_note.setWordWrap(True);rolling_note.setObjectName('historical_heatmap_context')
    rolling_heading=QLabel('Historical returns');rolling_heading.setObjectName('historical_heatmap_heading')
    rolling_heading.setStyleSheet('font-size:18px;font-weight:600;color:#e2e8f0;')
    rolling_explanation=QLabel();rolling_leaders=QLabel();rolling_measure=QLabel();rolling_key=QLabel();rolling_calculation=QLabel()
    for label,name in [(rolling_explanation,'explanation'),(rolling_leaders,'leaders'),(rolling_measure,'measure'),(rolling_key,'key'),(rolling_calculation,'calculation')]:
        label.setWordWrap(True);label.setTextFormat(Qt.TextFormat.PlainText);label.setObjectName('historical_heatmap_'+name)
    rolling_leaders.setStyleSheet('font-size:14px;font-weight:600;color:#e2e8f0;')
    rolling_measure.setStyleSheet('font-weight:600;color:#e2e8f0;')
    rolling_more=QToolButton();rolling_more.setText('How this is calculated');rolling_more.setCheckable(True);rolling_more.setAutoRaise(True)
    rolling_more.setObjectName('historical_heatmap_more');rolling_more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    rolling_more.setArrowType(Qt.ArrowType.RightArrow);rolling_more.toggled.connect(rolling_calculation.setVisible)
    rolling_more.toggled.connect(lambda expanded:rolling_more.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow))
    for i,widget in enumerate([rolling_heading,rolling_note,rolling_explanation,rolling_leaders,rolling_measure,rolling_key,rolling_more,rolling_calculation]):rotation_boxes[2].insertWidget(i,widget)
    rotation_boxes[2].setAlignment(rolling_more,Qt.AlignmentFlag.AlignLeft);rolling_calculation.hide()
    rolling_heatmap.setObjectName('historical_heatmap_table')
    rolling_heatmap.setStyleSheet('QTableWidget{font-size:14px;}')
    rolling_heatmap.verticalHeader().setDefaultSectionSize(34)
    rank_evidence=QPushButton('View rank evidence');rotation_plot.chart_controls.insertWidget(1,rank_evidence)
    rotation_plot.rank_readout=QLabel('Hover a marker for its actual cutoff, rank, session and eligibility.');rotation_plot.rank_readout.setWordWrap(True)
    rotation_plot.rank_readout.setObjectName('rotation_rank_hover')
    rotation_plot.rank_readout.setFixedHeight(rotation_plot.rank_readout.fontMetrics().lineSpacing()*2+4)
    rotation_boxes[0].addWidget(rotation_plot.rank_readout)
    recovery_plot = chart('Drawdown from running peak (%)',external=True);recovery_plot.setObjectName('recovery_drawdown_plot')
    recovery_plot.setLabel('left','Drawdown (%)');recovery_table = QTableWidget()
    recovery_tabs,recovery_boxes=subpages(widgets[titles[3]],[('Drawdown chart',recovery_plot),('Recovery metrics',recovery_table)])
    recovery_explanation=QLabel('No observation displayed');recovery_context=QLabel();recovery_coverage=QLabel();recovery_calculation=QLabel()
    for label,name in [(recovery_explanation,'explanation'),(recovery_context,'context'),(recovery_coverage,'coverage'),(recovery_calculation,'calculation')]:
        label.setObjectName('recovery_'+name);label.setWordWrap(True);label.setTextFormat(Qt.TextFormat.PlainText)
    recovery_explanation.setStyleSheet('font-size:14px;color:#e2e8f0;')
    recovery_peak_notice=QLabel('Peaks measured within loaded history—not all-time highs.');recovery_peak_notice.setWordWrap(True)
    recovery_peak_notice.setStyleSheet('font-weight:600;color:#e2e8f0;');recovery_peak_notice.setObjectName('recovery_peak_notice')
    recovery_more=QToolButton();recovery_more.setText('How this is calculated');recovery_more.setCheckable(True);recovery_more.setAutoRaise(True)
    recovery_more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon);recovery_more.setArrowType(Qt.ArrowType.RightArrow)
    recovery_more.toggled.connect(recovery_calculation.setVisible)
    recovery_more.toggled.connect(lambda expanded:recovery_more.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow))
    for i,widget in enumerate([recovery_explanation,recovery_context,recovery_peak_notice,recovery_coverage,recovery_more,recovery_calculation]):recovery_boxes[0].insertWidget(i,widget)
    recovery_boxes[0].setAlignment(recovery_more,Qt.AlignmentFlag.AlignLeft);recovery_calculation.hide()
    recovery_metrics_context=QLabel();recovery_hint=QLabel('Recovery measures how much of the worst drawdown has been closed. It is not the price return from the trough. Each asset is measured against its own history.')
    recovery_keltner_hint=QLabel('Keltner is a separate latest-session condition in the indicator currency; “Met” is not a recommendation and can coexist with a deep drawdown.')
    recovery_metrics_sort=QLabel();recovery_metrics_calculation=QLabel();recovery_metrics_notice=QLabel()
    recovery_unavailable=QLabel();recovery_unavailable.setWordWrap(True);recovery_unavailable.setTextFormat(Qt.TextFormat.PlainText)
    recovery_unavailable.setObjectName('recovery_metrics_unavailable');recovery_unavailable.setStyleSheet('color:#fbd38d;background:#382f22;padding:5px;');recovery_unavailable.hide()
    for label,name in [(recovery_metrics_context,'context'),(recovery_hint,'explanation'),(recovery_keltner_hint,'keltner_explanation'),(recovery_metrics_sort,'sort'),(recovery_metrics_calculation,'calculation'),(recovery_metrics_notice,'notice')]:
        label.setWordWrap(True);label.setTextFormat(Qt.TextFormat.PlainText);label.setObjectName('recovery_metrics_'+name)
    recovery_hint.setStyleSheet('font-size:14px;color:#e2e8f0;')
    recovery_metrics_more=QToolButton();recovery_metrics_more.setText('How this is calculated');recovery_metrics_more.setCheckable(True);recovery_metrics_more.setAutoRaise(True)
    recovery_metrics_more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon);recovery_metrics_more.setArrowType(Qt.ArrowType.RightArrow)
    recovery_metrics_more.toggled.connect(recovery_metrics_calculation.setVisible)
    recovery_metrics_more.toggled.connect(lambda expanded:recovery_metrics_more.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow))
    for i,widget in enumerate([recovery_metrics_context,recovery_hint,recovery_keltner_hint,recovery_unavailable,recovery_metrics_notice,recovery_metrics_sort,recovery_metrics_more,recovery_metrics_calculation]):recovery_boxes[1].insertWidget(i,widget)
    recovery_boxes[1].setAlignment(recovery_metrics_more,Qt.AlignmentFlag.AlignLeft);recovery_metrics_calculation.hide()
    recovery_evidence_button=QPushButton('Inspect selected recovery evidence');recovery_boxes[1].addWidget(recovery_evidence_button)
    recovery_table.setObjectName('recovery_metrics_table')
    recovery_table.verticalHeader().setDefaultSectionSize(26)
    journal_explanation=QLabel('Browse saved observations. Opening one displays its original results without acquiring data or recalculating.')
    journal_explanation.setWordWrap(True);widgets[titles[4]].addWidget(journal_explanation)
    journal_filters=QHBoxLayout();widgets[titles[4]].addLayout(journal_filters)
    journal_origin=QComboBox();journal_revision=QComboBox()
    for combo,name in [(journal_origin,'origin'),(journal_revision,'revision')]:
        combo.setObjectName('journal_'+name+'_filter');combo.addItem('All '+('origins' if name=='origin' else 'revisions'),None)
        combo.setMinimumContentsLength(16);combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    journal_filters.addWidget(QLabel('Origin'));journal_filters.addWidget(journal_origin)
    journal_filters.addWidget(QLabel('Revision'));journal_filters.addWidget(journal_revision)
    journal_clear=QPushButton('Clear filters');journal_clear.setObjectName('journal_clear_filters');journal_filters.addWidget(journal_clear)
    journal_filters.addStretch(1)
    journal_open=QPushButton('&Open observation');journal_open.setObjectName('journal_open_observation');journal_open.setEnabled(False)
    journal_open.setToolTip('Open the selected saved observation. Enter or double-click a row also opens it; Alt+O activates this button.')
    journal_filters.addWidget(journal_open)
    journal_sort=QLabel();journal_sort.setWordWrap(True);journal_sort.setObjectName('journal_sort');widgets[titles[4]].addWidget(journal_sort)
    journal_displayed=QLabel();journal_displayed.setWordWrap(True);journal_displayed.setObjectName('journal_displayed');widgets[titles[4]].addWidget(journal_displayed)
    history_table = QTableWidget();history_table.setObjectName('journal_history_table')
    history_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);history_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    history_table.verticalHeader().setDefaultSectionSize(26)
    details = QPlainTextEdit();details.setReadOnly(True);details.setObjectName('journal_raw_evidence')
    journal_summary_view=QTextBrowser();journal_summary_view.setObjectName('journal_summary');journal_summary_view.setOpenExternalLinks(False)
    journal_evidence_tabs=QTabWidget();journal_evidence_tabs.setObjectName('journal_evidence_tabs')
    journal_evidence_tabs.addTab(journal_summary_view,'Summary');journal_evidence_tabs.addTab(details,'Raw evidence')
    journal_caption=QLabel('Select an observation to preview its retained evidence.');journal_caption.setWordWrap(True);journal_caption.setObjectName('journal_preview_caption')
    journal_evidence_panel=QWidget();journal_evidence_box=QVBoxLayout(journal_evidence_panel);journal_evidence_box.setContentsMargins(0,0,0,0)
    journal_evidence_box.addWidget(journal_caption);journal_evidence_box.addWidget(journal_evidence_tabs,1)
    history_splitter=QSplitter(Qt.Orientation.Vertical);history_splitter.setObjectName('journal_splitter')
    history_splitter.addWidget(history_table);history_splitter.addWidget(journal_evidence_panel)
    history_splitter.setSizes([250,300]);history_splitter.setStretchFactor(0,1);history_splitter.setStretchFactor(1,1)
    widgets[titles[4]].addWidget(history_splitter,1)
    progress_label=QLabel('Ready');progress_label.setWordWrap(True)
    progress_bar=QProgressBar();progress_bar.setObjectName('analysisProgress')
    progress_bar.setFixedWidth(200);progress_bar.setRange(0,1);progress_bar.setValue(0)
    progress_bar.setTextVisible(False);progress_bar.hide()
    window.statusBar().addWidget(progress_label,1);window.statusBar().addPermanentWidget(progress_bar)
    progress_events=SimpleQueue()
    chart_panels=[]
    for index,plot,box in [(0,indexed_plot,performance_boxes[0]),(1,relative_plot,performance_boxes[1]),(2,rotation_plot,rotation_boxes[0]),(3,recovery_plot,recovery_boxes[0])]:
        box.removeWidget(plot)
        body=QWidget();body_box=QHBoxLayout(body);body_box.setContentsMargins(0,0,0,0)
        body_box.addWidget(plot,1)
        prefix='recovery' if plot is recovery_plot else 'rotation' if plot.rank_chart else 'performance'
        panel=QWidget();panel.setObjectName(f'{prefix}_assets' if prefix!='performance' else f'performance_assets_{index}');panel.setFixedWidth(185)
        panel_box=QVBoxLayout(panel);panel_box.setContentsMargins(4,0,0,0)
        count=QLabel();count.setWordWrap(True);count.setObjectName('rotation_selected' if plot.rank_chart else f'performance_selected_{index}')
        heading=QHBoxLayout();heading.addWidget(count,1)
        plot.clear_selection=QPushButton('Clear');plot.clear_selection.setStyleSheet('padding:4px;')
        plot.clear_selection.clicked.connect(asset_selection.clearSelection);heading.addWidget(plot.clear_selection);panel_box.addLayout(heading)
        actions=QHBoxLayout();all_button=QPushButton('Select all')
        all_button.setStyleSheet('padding:4px;');actions.addWidget(all_button)
        panel_box.addLayout(actions)
        view=QListView();view.setObjectName(f'{prefix}_asset_list' if prefix!='performance' else f'performance_asset_list_{index}')
        view.setModel(asset_selection.model());view.setSelectionModel(asset_selection.selectionModel())
        view.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection);view.setIconSize(QSize(34,16))
        view.setItemDelegate(AssetSelectionDelegate(view))
        view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        view.setStyleSheet('QListView::item{padding:3px 0;} QListView::item:selected{background:#253244;color:#e2e8f0;}')
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.setToolTip('Click names to show or hide lines across charts. Benchmark selection is optional. Rankings and index bases stay unchanged.')
        panel_box.addWidget(view,1);body_box.addWidget(panel)
        plot.view_summary=QLabel();plot.view_summary.setObjectName(f'performance_view_summary_{index}')
        plot.view_summary.setWordWrap(True);plot.view_summary.setTextFormat(Qt.TextFormat.PlainText)
        plot.view_summary.setStyleSheet('font-size:15px;font-weight:600;color:#e2e8f0;background:#253244;padding:6px;')
        all_button.clicked.connect(asset_selection.selectAll)
        if not plot.rank_chart:
            if plot in [relative_plot,recovery_plot]:
                plot.hover_readout=QLabel();plot.hover_readout.setWordWrap(True);plot.hover_readout.setTextFormat(Qt.TextFormat.PlainText)
                plot.hover_readout.setObjectName('recovery_drawdown_hover' if plot is recovery_plot else 'relative_wealth_hover');plot.hover_readout.setStyleSheet('color:#e2e8f0;')
                box.addWidget(plot.hover_readout)
            box.addWidget(plot.view_summary);box.addWidget(body,1)
            plot.calculation_label=recovery_calculation if plot is recovery_plot else performance_help[index][2];plot.calculation_text=''
            plot.asset_button.setMenu(None);plot.asset_button.setCheckable(True);plot.asset_button.setChecked(True)
            plot.asset_button.toggled.connect(panel.setVisible)
            plot.full_x_range=None
            plot.getViewBox().setAutoVisible(y=True)
            plot.range_from=QDateTimeEdit();plot.range_to=QDateTimeEdit()
            for edit in [plot.range_from,plot.range_to]:
                edit.setTimeSpec(Qt.TimeSpec.UTC);edit.setCalendarPopup(True);edit.setDisplayFormat('dd MMM yy HH:mm');edit.setFixedWidth(145)
            apply_range=QPushButton('View range');full_range=QPushButton('Show full history')
            apply_range.setToolTip('Zoom the time viewport only; retain peaks calculated from the original loaded history.' if plot is recovery_plot else 'Zoom the time viewport only; keep the original index base and values.')
            controls=plot.chart_controls
            controls.removeWidget(plot.asset_label)
            for widget in [QLabel('View (UTC)'),plot.range_from,QLabel('to'),plot.range_to,apply_range,full_range]:controls.addWidget(widget)
            controls.addWidget(plot.asset_label,1)
            apply_range.clicked.connect(lambda checked=False,p=plot:view_range(p))
            full_range.clicked.connect(lambda checked=False,p=plot:show_full_history(p))
            plot.getViewBox().sigXRangeChanged.connect(lambda view,limits,p=plot:sync_range_inputs(p,limits))
        else:box.addWidget(body,1)
        chart_panels.append((plot,view,count,all_button))

    state = {'record':None, 'history':[], 'base':HERE, 'future':None, 'history_records':[], 'selected':False}
    db = connect(database)
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='manual-exploration')
    cancelled = threading.Event()
    palette = ASSET_COLORS

    def table(widget, headers, rows, color_columns=()):
        widget.clear();widget.setColumnCount(len(headers));widget.setHorizontalHeaderLabels(headers);widget.setRowCount(len(rows))
        widget.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                text = '—' if value is None else f'{value:.3f}' if isinstance(value, float) else str(value)
                item = QTableWidgetItem(text);item.setForeground(QColor('#e2e8f0'));item.setToolTip(text)
                if row and isinstance(row[0],str):
                    note=reconstruction_note(state.get('record'),row[0])
                    if note:item.setToolTip(text+'\n'+note)
                if j in color_columns and isinstance(value, (float, int)):
                    item.setBackground(QColor('#19443b' if value > 0 else '#512d38' if value < 0 else '#252d3b'))
                widget.setItem(i, j, item)
        widget.resizeColumnsToContents()
        for column in range(widget.columnCount()):
            widget.setColumnWidth(column,min(widget.columnWidth(column),300))

    def line_pen(name):
        names=state.get('style_names',[]);i=names.index(name) if name in names else 0
        benchmark=state['record']['universe'].get('benchmark') if state['record'] else None
        return pg.mkPen(palette[i % len(palette)],width=3 if name==benchmark else 2,
            style=Qt.PenStyle.SolidLine if name==benchmark or i%2==0 else Qt.PenStyle.DashLine)

    def sync_range_inputs(plot,limits):
        if state.get('record'):
            if plot is recovery_plot:
                dates=[pd.Timestamp(value,unit='s',tz='UTC').strftime('%d %b %Y') for value in limits]
                plot.view_summary.setText(f'Viewing {dates[0]}–{dates[1]} · Peaks retained from original loaded history')
            else:plot.view_summary.setText(viewing_summary(state['record'],limits))
            timestamps=[pd.Timestamp(value,unit='s',tz='UTC').strftime('%d %b %Y %H:%M:%S') for value in limits]
            plot.calculation_label.setText(plot.calculation_text+'\n\nVisible close-timestamp viewport (UTC): '+' – '.join(timestamps))
        for edit,value in zip([plot.range_from,plot.range_to],limits):
            edit.setDateTime(QDateTime.fromMSecsSinceEpoch(round(value*1000),Qt.TimeSpec.UTC))

    def show_full_history(plot):
        if plot.full_x_range:
            plot.setXRange(*plot.full_x_range,padding=0)
            plot.enableAutoRange(y=True);plot.getViewBox().updateAutoRange()

    def view_range(plot):
        left=plot.range_from.dateTime().toMSecsSinceEpoch()/1000
        right=plot.range_to.dateTime().toMSecsSinceEpoch()/1000
        if left>=right:
            plot.asset_label.setText('Choose an end after the start.');return
        plot.setXRange(left,right,padding=0);plot.enableAutoRange(y=True);plot.getViewBox().updateAutoRange()

    def clear_wealth_hover():
        clear_value_hover(relative_plot)

    def clear_value_hover(plot):
        if hasattr(plot,'hover_marker'):plot.hover_marker.hide()
        plot.hover_readout.setText('Hover a line for its asset, UTC session close and '+('drawdown percentage.' if plot is recovery_plot else 'wealth value.'))

    def hover_value(events,plot):
        position=events[0];view=plot.getViewBox()
        if not view.sceneBoundingRect().contains(position):
            clear_value_hover(plot);return
        timestamp=view.mapSceneToView(position).x();closest=None
        # Hit-test actual finite line segments, then snap to a stored sample.
        # Never interpolate a readout or bridge missing observations.
        for name,line in plot.asset_curves.items():
            if not line.isVisible() or not line.curve.mouseShape().contains(line.curve.mapFromScene(position)):continue
            x,y=line.getData()
            if x is None or not len(x):continue
            i=bisect.bisect_left(x,timestamp)
            candidates=[j for j in [i-1,i] if 0<=j<len(x) and math.isfinite(float(y[j]))]
            if not candidates:continue
            j=min(candidates,key=lambda j:abs(float(x[j])-timestamp))
            sample=view.mapViewToScene(QPointF(float(x[j]),float(y[j])))
            distance=(sample.x()-position.x())**2+(sample.y()-position.y())**2
            if closest is None or distance<closest[0]:closest=(distance,name,float(x[j]),float(y[j]))
        if closest is None:clear_value_hover(plot);return
        _,name,stamp,value=closest
        benchmark=state['record']['universe'].get('benchmark') if state['record'] else None
        metric='Drawdown' if plot is recovery_plot else 'Relative wealth' if benchmark else 'Indexed wealth'
        plot.hover_readout.setText(f'{name} · Session close (UTC): {pd.Timestamp(stamp,unit="s",tz="UTC").strftime("%d %b %Y %H:%M")} · {metric}: {value:.6f}'+('%' if plot is recovery_plot else ''))
        plot.hover_marker.setData([stamp],[value],pen=line_pen(name));plot.hover_marker.show()

    def curves(plot, values, dates):
        plot.clear();plot.asset_curves.clear();plot.asset_menu.clear();plot.names_with_data.clear()
        x = [pd.Timestamp(v).timestamp() for v in dates]
        def identify(name):
            note=reconstruction_note(state.get('record'),name)
            plot.asset_label.setText('Selected asset: '+name+(' · Reconstructed' if note else ''))
            QToolTip.showText(QCursor.pos(),name,plot)
        for name,points in values.items():
            options={'symbol':'o','symbolSize':6,'symbolBrush':line_pen(name).color(),'symbolPen':line_pen(name)} if plot.rank_chart and any(v is not None and pd.notna(v) for v in points) else {}
            pen=None if plot.rank_chart and len(x)<=1 else line_pen(name)
            line=plot.plot(x,[float('nan') if v is None else v for v in points],pen=pen,name=name,connect='finite',**options)
            if plot.rank_chart:line.sigPointsClicked.connect(lambda item,points,event,n=name:identify(n))
            line.setCurveClickable(True,width=10);line.sigClicked.connect(lambda item,event,n=name:identify(n))
            plot.asset_curves[name]=line
            if any(v is not None and pd.notna(v) for v in points):plot.names_with_data.add(name)
        if plot.external_assets and not plot.rank_chart:
            valid=[i for i in range(len(x)) if any(i<len(points) and points[i] is not None and pd.notna(points[i]) for points in values.values())]
            plot.full_x_range=(x[valid[0]],x[valid[-1]]) if valid else ((x[0],x[-1]) if x else None)
            if plot.full_x_range and plot.full_x_range[0]==plot.full_x_range[1]:
                point=plot.full_x_range[0];plot.full_x_range=(point-3600,point+3600)
            show_full_history(plot)
        elif not plot.external_assets:
            plot.asset_menu.addAction('Show all',asset_selection.selectAll)
            plot.asset_menu.addAction('Hide all',asset_selection.clearSelection)
            plot.asset_menu.addSeparator()
            for i in range(asset_selection.count()):
                item=asset_selection.item(i)
                if item.text() not in values:continue
                action=plot.asset_menu.addAction(item.text());action.setCheckable(True)
                action.setData(item.text());action.setChecked(item.isSelected())
                action.toggled.connect(lambda checked,item=item:item.setSelected(checked))
        if plot is recovery_plot:
            plot.zero_line=pg.InfiniteLine(pos=0,angle=0,pen=pg.mkPen('#a0aec0',width=1,style=Qt.PenStyle.DashLine),
                label='0% · running peak',labelOpts={'position':.14,'color':'#e2e8f0','fill':'#1a202c'})
            plot.addItem(plot.zero_line)
        if plot in [relative_plot,recovery_plot]:
            plot.hover_marker=pg.ScatterPlotItem(size=8,brush='w',symbol='o')
            plot.addItem(plot.hover_marker,ignoreBounds=True);clear_value_hover(plot)
        focus_charts()

    def coverage_text(data,symbol,metric,horizon=None):
        value=data.get('metric_eligibility',{}).get(symbol,{}).get(metric)
        if horizon is not None and value is not None:value=value.get(horizon)
        note=reconstruction_note(state['record'],symbol)
        suffix=(' · '+note.replace('\n','; ')) if note else ''
        if not value:return (data['quality'][symbol].get('error') or 'Legacy policy: inspect preserved observation')+suffix
        return f"{value['available_observations']}/{value['expected_observations']} · {value['status']}"+(f" · {value['exclusion_reason']}" if value['exclusion_reason'] else '')+suffix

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
        symbol=item.text()
        show_evidence(symbol+' · metric eligibility and evidence',{'instrument':symbol,'quality':record['analytics']['quality'][symbol],
          'metric_windows':record['analytics'].get('metric_eligibility',{}).get(symbol,'Legacy observation; original policy retained'),
          'metadata':record['provenance']['metadata'][symbol]})

    def show_evidence(title,evidence):
        dialog=QDialog(window);dialog.setWindowTitle(title);dialog.resize(850,650)
        box=QVBoxLayout(dialog);text=QPlainTextEdit();text.setReadOnly(True)
        text.setPlainText(json.dumps(evidence,indent=2));box.addWidget(text);dialog.exec()

    def inspect_reconstruction():
        record=state['record']
        if not record:return
        affected=overview_summary(record)['affected']
        show_evidence('Reconstructed candle estimates · affected instruments',{
            'observation_id':record['id'],'origin':record['origin'],
            'reconstruction':record['provenance'].get('reconstruction'),
            'affected_instruments':{symbol:record['provenance']['metadata'][symbol] for symbol in affected}})

    affected_button.clicked.connect(inspect_reconstruction)

    def inspect_recovery_evidence():
        record=state.get('record');item=recovery_table.item(max(0,recovery_table.currentRow()),0)
        if not record or item is None:return
        symbol=item.data(Qt.ItemDataRole.UserRole)
        metadata=record.get('provenance',{}).get('metadata',{}).get(symbol,{})
        show_evidence(symbol+' · recovery, Keltner and source-candle evidence',{
            'saved_metrics':record['analytics']['metrics'][symbol],
            'metric_windows':record['analytics'].get('metric_eligibility',{}).get(symbol,'Legacy evidence not stored'),
            'source_metadata':{k:v for k,v in metadata.items() if k!='bars'},
            'observation_id':record['id'],'origin':record['origin'],
            'implementation_identity':record['analytics'].get('implementation_identity')})

    recovery_evidence_button.clicked.connect(inspect_recovery_evidence)

    def explore_history():
        record=state['record']
        if state['future'] is not None or not record:return
        rank_mode.blockSignals(True);rank_mode.setCurrentIndex(1);rank_mode.blockSignals(False);switch_rank_mode()
        selected=[s for s in record['analytics']['metrics'] if s!=record['universe'].get('benchmark')]
        settings={'horizon':rolling_horizon.value(),'period':rolling_period.value(),
            'sampling':rolling_sampling.currentText(),'symbols':selected,
            'benchmark':rolling_benchmark.currentText(),'relative':rolling_mode.currentIndex()==0}
        def work():
            dataset,bars=retained_data(record)
            progress_events.put('Calculating retained-history rankings')
            return rolling_rankings(record['universe'],dataset,bars,**settings)
        def display(result):
            display_rolling(record,selected,result)
        start_task('Retained history','Loading retained historical inputs',work,display,'Displaying rankings and heatmap')

    def display_rolling(record,selected,result):
        state['rolling']=result;state['rolling_record_id']=record['id']
        rotation_tabs.setCurrentIndex(0)
        draw_rank_history(True)
        # Visibility is shared; reconstructed ranks retain their complete analytical cohort.
        focus_charts()

    def render_historical_heatmap(selected):
        record=state.get('record');result=state.get('rolling')
        labels=[rolling_explanation,rolling_leaders,rolling_measure,rolling_key,rolling_more]
        if rank_mode.currentIndex()!=1 or not record or not result or state.get('rolling_record_id')!=record['id']:
            rolling_heading.setText('Historical returns')
            for label in labels:label.hide()
            rolling_calculation.hide();rolling_heatmap.setRowCount(0)
            return
        summary=historical_heatmap_summary(record,result,selected)
        for label in labels:label.show()
        rolling_calculation.setVisible(rolling_more.isChecked())
        rolling_heading.setText(summary['title']);rolling_note.setText(summary['context'])
        rolling_explanation.setText(summary['explanation']);rolling_leaders.setText(summary['leaders']);rolling_leaders.setToolTip(summary['dates'])
        rolling_measure.setText(summary['measure']+' · Bold = original row leader · Asset visibility shared with Rank chart')
        rolling_key.setText(summary['key']);rolling_calculation.setText(summary['details'])
        rolling_calculation.setToolTip(json.dumps({'identity':result.get('identity'),'persistence':result['persistence']},indent=2))
        names=summary['names'];rows=result['rows'];key='relative_pp' if result['relative'] else 'returns_pct'
        table(rolling_heatmap,['Session','Leader','Eligibility']+names,[[r['session'],leader,f"Eligible: {len(r['eligible_cohort'])} of {len(names)}"]+[r[key].get(s) for s in names] for r,leader in zip(rows,summary['leader_labels'])])
        for i,r in enumerate(rows):
            original=r['ranking'][0] if r['ranking'] else None
            evidence=json.dumps({'sample_cutoff_utc':r['cutoff_utc'],'session':r['session'],'original_leader':original,
                'eligible_cohort':r['eligible_cohort'],'configured_targets':names,'cohort_note':r['cohort_note'],'eligibility':r['eligibility']},indent=2)
            for col in range(3):rolling_heatmap.item(i,col).setToolTip(evidence)
            for j,s in enumerate(names,3):
                value=r[key].get(s);available=value is not None and math.isfinite(float(value))
                item=rolling_heatmap.item(i,j)
                item.setText(('0.00' if value==0 else f'{value:+.2f}'.replace('-','−')) if available else '—')
                item.setBackground(QBrush(QColor('#252d3b'),Qt.BrushStyle.BDiagPattern) if not available else QBrush(QColor('#19443b' if value>0 else '#512d38' if value<0 else '#252d3b')))
                font=item.font();font.setBold(s==original);item.setFont(font)
                item.setToolTip(f"{s} · {summary['measure']}\nStored full-precision value: {value!r}\nRank: {r['ranks'].get(s)}\n"+evidence+('\n'+reconstruction_note(record,s) if reconstruction_note(record,s) else ''))
        rolling_heatmap.resizeColumnsToContents()
        for j,s in enumerate(names,3):rolling_heatmap.setColumnHidden(j,s not in selected)

    def clear_rank_hover():
        rotation_plot.rank_readout.setText('Hover a marker for its actual cutoff, rank, session and eligibility.')
        rotation_plot.rank_readout.setToolTip('')

    def hover_rank(events):
        position=events[0];view=rotation_plot.getViewBox();closest=None
        if not view.sceneBoundingRect().contains(position):clear_rank_hover();return
        for name,line in rotation_plot.asset_curves.items():
            if not line.isVisible():continue
            x,y=line.getData()
            if x is None:continue
            for i,(stamp,rank) in enumerate(zip(x,y)):
                if not math.isfinite(float(rank)):continue
                point=view.mapViewToScene(QPointF(float(stamp),float(rank)))
                distance=(point.x()-position.x())**2+(point.y()-position.y())**2
                if distance<=144 and (closest is None or distance<closest[0]):closest=(distance,name,i,int(rank))
        if closest is None:clear_rank_hover();return
        _,name,index,rank=closest;samples=state.get('rank_samples',[])
        if index>=len(samples):return
        sample=samples[index];eligibility=sample.get('eligibility',{}).get(name)
        stamp=pd.Timestamp(sample['cutoff_utc']).tz_convert('UTC').isoformat()
        status=eligibility.get('status','Unknown') if eligibility else 'Legacy / unknown'
        coverage=f" · Coverage: {eligibility['available_observations']}/{eligibility['expected_observations']} session closes" if eligibility and 'available_observations' in eligibility and 'expected_observations' in eligibility else ''
        rotation_plot.rank_readout.setText(f"{name} · Rank: {rank} · UTC cutoff: {stamp}\nEffective session: {sample.get('session') or 'Unknown'} · Eligible cohort: {len(sample['cohort'])} · Eligibility: {status}"+coverage)
        evidence={'asset':name,'rank':rank,**sample,'eligibility':eligibility or 'Legacy evidence; original policy preserved'}
        rotation_plot.rank_readout.setToolTip(json.dumps(evidence,indent=2))
        QToolTip.showText(QCursor.pos(),json.dumps({'asset':name,'rank':rank,'cutoff_utc':sample['cutoff_utc'],'effective_session':sample.get('session'),
            'cohort':sample['cohort'],'cohort_note':sample['cohort_note'],'eligibility':eligibility},indent=2),rotation_plot)

    def draw_rank_history(retained):
        record=state['record'];result=state.get('rolling') if retained and state.get('rolling_record_id')==(record['id'] if record else None) else None
        samples=rank_history_samples(record,result=result) if result is not None else ([] if retained else rank_history_samples(record,state.get('saved_rank_records',[])))
        targets=list(result['persistence']) if result is not None else ([s for s in record['analytics']['metrics'] if s!=record['universe'].get('benchmark')] if record else [])
        state['rank_samples']=samples;state['rank_targets']=targets
        explanation,context,notice=rank_history_summary(record,samples,retained,result)
        rank_explanation.setText(explanation);rank_context.setText(context);rank_notice.setText(notice);rank_notice.setVisible(bool(notice))
        empty=samples_without_eligible_ranks(samples) if retained else []
        reasons=[]
        for sample in empty:
            evidence=sample.get('eligibility',{})
            exclusions=sorted({e.get('exclusion_reason') or e.get('status','Unknown') for e in evidence.values() if e})
            reasons.append(f"UTC cutoff: {sample['cutoff_utc']} · Effective session: {sample.get('session') or 'Unknown'}\n"+('; '.join(exclusions) or 'Inspect the original sample eligibility evidence.'))
        rank_notice.setToolTip('\n\n'.join(reasons))
        rank_context.setToolTip('Distinct sessions use the stored effective-session identifiers, not acquisition dates. View rank evidence for exact cutoffs, original ranks, cohort membership and per-asset eligibility.')
        curves(rotation_plot,{name:[sample['ranks'].get(name) for sample in samples] for name in targets},[sample['cutoff_utc'] for sample in samples])
        for name in ['bottom','left']:rotation_plot.getAxis(name).setVisible(bool(samples))
        rotation_plot.showGrid(x=bool(samples),y=bool(samples),alpha=.12)
        axis=rotation_plot.getAxis('bottom');cutoffs=[pd.Timestamp(sample['cutoff_utc']).timestamp() for sample in samples]
        if len(set(cutoffs))==1:
            axis.setTicks([[(cutoffs[0],pd.Timestamp(samples[0]['cutoff_utc']).tz_convert('UTC').strftime('%d %b %Y\n%H:%M:%S'))]])
            rotation_plot.autoRange()
        else:
            axis.setTicks(None)
            if cutoffs:rotation_plot.setXRange(min(cutoffs),max(cutoffs),padding=.03)
        rotation_plot.setYRange(.5,max(1,len(targets))+.5,padding=0);rotation_plot.enableAutoRange(x=False,y=False)
        rotation_plot.setTitle(('Reconstructed sampled ranks' if retained else 'Saved observation ranks')+' · rank 1 is strongest')
        rank_evidence.setEnabled(bool(samples));clear_rank_hover()

    def update_history_settings(ignored=None):
        history_controls.setVisible(rank_mode.currentIndex()==1 and rotation_tabs.currentIndex()!=1)

    def switch_rank_mode(ignored=None):
        retained=rank_mode.currentIndex()==1
        update_history_settings()
        rank_mode_note.setText('Reconstructed from retained prices; no acquisition or observation writes.' if retained else 'Saved results; no recalculation.')
        rolling_heatmap.setVisible(retained)
        if not retained:rolling_note.setText('Historical heatmaps belong to Explore retained history mode; saved ranks remain a separate comparison chain.')
        elif state.get('rolling_record_id')!=(state['record']['id'] if state['record'] else None):rolling_note.setText('Choose settings and run Explore retained history explicitly.')
        else:rolling_note.setText(historical_heatmap_summary(state['record'],state['rolling'],set())['context'])
        draw_rank_history(retained)

    def inspect_rank_history():
        record=state['record']
        if not record:return
        show_evidence('Rank history · sample, cohort and eligibility evidence',{'mode':rank_mode.currentText(),'displayed_observation_id':record['id'],
            'saved_origin':record['origin'],'saved_comparison_key':record['comparison_key'],
            'reconstruction_identity':state.get('rolling',{}).get('identity') if rank_mode.currentIndex()==1 else None,
            'configured_instruments':[entry['symbol'] for entry in record['universe']['instruments']],
            'ranking_targets':state.get('rank_targets',[]),'samples':state.get('rank_samples',[])})

    def focus_charts():
        clear_wealth_hover()
        clear_value_hover(recovery_plot)
        selected={item.text() for item in asset_selection.selectedItems()}
        render_historical_heatmap(selected)
        total=asset_selection.count()
        for plot in [indexed_plot,relative_plot,recovery_plot,rotation_plot]:
            for name,line in plot.asset_curves.items():line.setVisible(name in selected)
            if not selected:plot.asset_label.setText('No assets selected — select names in Assets.')
            elif not (selected & plot.names_with_data):plot.asset_label.setText('Selected assets have no available values.')
            else:plot.asset_label.setText('Click a line to identify its asset')
            if plot.external_assets:
                plot.asset_button.setText(f'Assets ({len(selected)}/{total})')
                plot.getViewBox().updateAutoRange()
            else:
                for action in plot.asset_menu.actions():
                    if action.isCheckable():
                        action.blockSignals(True);action.setChecked(action.data() in selected);action.blockSignals(False)
        for plot,view,count,all_button in chart_panels:
            if plot.rank_chart:
                targets=set(state.get('rank_targets',[]));selected_count=len(selected & targets)
                for i in range(asset_selection.count()):view.setRowHidden(i,asset_selection.item(i).text() not in targets)
                count.setText(f'{selected_count} of {len(targets)} selected');plot.asset_button.setText(f'Assets ({selected_count}/{len(targets)})')
            else:count.setText(f'{len(selected)} of {total} selected')

    asset_selection.itemSelectionChanged.connect(focus_charts)

    def read_history(universe_id):
        connection=sqlite3.connect(Path(database).resolve().as_uri()+'?mode=ro',uri=True)
        try:return history(connection,universe_id)
        finally:connection.close()

    def record_evidence(record):
        data=record['analytics']
        return json.dumps({'quality':data['quality'],'metric_eligibility':data.get('metric_eligibility','Legacy v1 policy (preserved)'),
            'correlations':data['correlations'],
            'provenance':{s:{k:v for k,v in m.items() if k!='bars'} for s,m in record['provenance']['metadata'].items()},
            'observation_id':record['id'],'origin':record['origin'],'universe':record['universe'],'revision':record['revision'],
            'comparison_key':record['comparison_key'],'calculation':record['calculation_version'],
            'input_hash':record['input_hash'],'packages':record['packages'],
            'identity':{k:record.get(k) for k in ['id','origin','cutoff_utc','recorded_at_utc','revision','comparison_key','calculation_version']},
            'stored_metrics':data['metrics'],'stored_ranking':data.get('ranking'),'stored_breadth':data.get('breadth'),
            'implementation_identity':data.get('implementation_identity')},indent=2)

    def prepare_record(record,records=None):
        records=read_history(record['universe']['id']) if records is None else records
        return {'records':records,'evidence':record_evidence(record)}

    def load_observation(record):
        if state['future'] is not None or not record:return
        start_task('History loading','Loading stored observation and evidence',
            lambda:(record,prepare_record(record)),lambda payload:render(*payload), 'Displaying stored results')

    def preview_history():
        item=history_table.item(history_table.currentRow(),0)
        selected=item.data(Qt.ItemDataRole.UserRole) if item else None
        record=next((r for r in state.get('journal_all',[]) if r['id']==selected),None)
        state['journal_preview_id']=selected;journal_open.setEnabled(record is not None)
        if not record:
            journal_caption.setText('No observations match the filters.' if state.get('journal_all') else 'No saved observations for this portfolio.')
            journal_summary_view.clear();details.clear();return
        current=state.get('record');displayed=current is not None and current['id']==record['id']
        journal_caption.setText('Selected observation · '+('currently displayed across the application' if displayed else 'preview only — choose Open observation to display these results'))
        journal_summary_view.setHtml(journal_summary(record));details.setPlainText(record_evidence(record))

    def render_journal(records=None,prefer_id=None):
        if records is not None:
            state['journal_all']=list(records)
            for combo,key in [(journal_origin,'origin'),(journal_revision,'revision')]:
                previous=combo.currentData();combo.blockSignals(True);combo.clear()
                combo.addItem('All '+('origins' if key=='origin' else 'revisions'),None)
                values=sorted({r.get(key) for r in records if r.get(key) is not None})
                if any(r.get(key) is None for r in records):values.append('__missing__')
                for value in values:
                    combo.addItem('Unavailable' if value=='__missing__' else value[:16] if key=='revision' else value,value)
                    combo.setItemData(combo.count()-1,value,Qt.ItemDataRole.ToolTipRole)
                index=combo.findData(previous);combo.setCurrentIndex(max(0,index));combo.blockSignals(False)
        all_records=state.get('journal_all',[]);column,descending=state.get('journal_sort',(1,True))
        records=journal_records(all_records,journal_origin.currentData(),journal_revision.currentData(),column,descending)
        state['history_records']=records
        headers=['Origin','Effective cutoff\n(UTC)','Effective session','Saved at (UTC)','Portfolio revision','Earlier comparable\nobservations']
        journal_sort.setText('Sorted by '+headers[column].replace('\n',' ')+(' · newest first' if column in [1,2,3] and descending else ' · oldest first' if column in [1,2,3] else ' · descending' if descending else ' · ascending')+' · unavailable last')
        journal_sort.setToolTip('Timestamps sort at full retained precision; saved time and observation ID break ties. Repeated cutoffs remain separate identities. Click a heading to change the sort.')
        current=state.get('record');displayed_id=current['id'] if current else None
        target=prefer_id or state.get('journal_preview_id')
        visible_ids={r['id'] for r in records}
        if target not in visible_ids:target=displayed_id if displayed_id in visible_ids else records[0]['id'] if records else None
        history_table.blockSignals(True)
        table(history_table,headers,[[r.get('origin') or 'Unavailable',journal_timestamp(r.get('cutoff_utc')),
            journal_timestamp(r.get('analytics',{}).get('effective_session'),True),journal_timestamp(r.get('recorded_at_utc')),
            (r.get('revision') or 'Unavailable')[:16],r.get('analytics',{}).get('comparable_prior_observations')] for r in records])
        for i,r in enumerate(records):
            first=history_table.item(i,0);first.setData(Qt.ItemDataRole.UserRole,r['id'])
            for col in range(6):
                item=history_table.item(i,col)
                full={1:r.get('cutoff_utc'),2:r.get('analytics',{}).get('effective_session'),3:r.get('recorded_at_utc'),4:r.get('revision')}.get(col)
                item.setToolTip((str(full)+'\n' if full is not None else '')+'Observation ID: '+r['id']+('\nCurrently displayed across the application.' if r['id']==displayed_id else '\nPreview this row; open explicitly to display its results.'))
                if r['id']==displayed_id:
                    item.setBackground(QColor('#29445d'));font=item.font();font.setBold(True);item.setFont(font)
            if r['id']==target:history_table.setCurrentCell(i,0)
        history_table.resizeColumnsToContents()
        history_table.horizontalHeader().setSortIndicatorShown(True)
        history_table.horizontalHeader().setSortIndicator(column,Qt.SortOrder.DescendingOrder if descending else Qt.SortOrder.AscendingOrder)
        history_table.horizontalHeaderItem(5).setToolTip('Count retained in this saved observation; not recalculated against later history. Multiple observations may cover one effective session.')
        history_table.blockSignals(False)
        journal_displayed.setText(f'{len(records)} of {len(all_records)} observations shown · '+('Displayed observation is highlighted.' if displayed_id in visible_ids else 'Displayed observation is hidden by the active filters.' if displayed_id else 'No observation is currently displayed.'))
        preview_history()

    def sort_journal(column):
        old,descending=state.get('journal_sort',(1,True))
        state['journal_sort']=(column,not descending if column==old else column in [1,2,3,5])
        render_journal()

    def clear_journal_filters():
        for combo in [journal_origin,journal_revision]:combo.blockSignals(True);combo.setCurrentIndex(0);combo.blockSignals(False)
        render_journal()

    def open_journal_observation():
        item=history_table.item(history_table.currentRow(),0)
        selected=item.data(Qt.ItemDataRole.UserRole) if item else None
        record=next((r for r in state.get('journal_all',[]) if r['id']==selected),None)
        if record:load_observation(record)

    journal_origin.currentIndexChanged.connect(lambda:render_journal())
    journal_revision.currentIndexChanged.connect(lambda:render_journal())
    journal_clear.clicked.connect(clear_journal_filters);journal_open.clicked.connect(open_journal_observation)
    history_table.currentCellChanged.connect(lambda *args:preview_history())
    history_table.horizontalHeader().sectionClicked.connect(sort_journal)
    history_table.cellDoubleClicked.connect(lambda *args:open_journal_observation())
    history_table.open_shortcuts=[]
    for key in [Qt.Key.Key_Return,Qt.Key.Key_Enter]:
        shortcut=QShortcut(QKeySequence(key),history_table);shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        shortcut.activated.connect(open_journal_observation);history_table.open_shortcuts.append(shortcut)

    def render_heatmap(record,horizon,descending):
        u=record['universe'];data=record['analytics']
        state['heatmap_sort']=(horizon,descending)
        headings,measure,sorting,key=heatmap_labels(record,horizon,descending)
        units=('day' if u['instruments'][0]['metadata']['asset_class']=='crypto' else 'session')+('s' if u['primary_horizon']!=1 else '')
        heatmap_measure.setText(measure+f" · Primary horizon: {u['primary_horizon']} {units} (bold column)")
        heatmap_sort.setText(sorting+' · unavailable last · benchmark shown separately');heatmap_key.setText(key)
        heat_symbols=heatmap_order(record,horizon,descending)
        table(heatmap,['Instrument']+headings,
            [[s+(' (benchmark)' if s==u.get('benchmark') else '')]+[data['metrics'][s]['relative_pp'][str(v)] for v in u['horizons']] for s in heat_symbols])
        primary_column=u['horizons'].index(u['primary_horizon'])+1
        heatmap.horizontalHeader().setSortIndicatorShown(True)
        heatmap.horizontalHeader().setSortIndicator(u['horizons'].index(horizon)+1,Qt.SortOrder.DescendingOrder if descending else Qt.SortOrder.AscendingOrder)
        header=heatmap.horizontalHeaderItem(primary_column);font=header.font();font.setBold(True);header.setFont(font)
        header.setForeground(QColor('#e2e8f0'));header.setToolTip('Primary analytical horizon (bold column). Click any horizon to sort numerically; the arrow marks the active display sort, independently of this primary-period highlight.')
        for i,symbol in enumerate(heat_symbols):
            benchmark_row=symbol==u.get('benchmark')
            for j in range(heatmap.columnCount()):
                item=heatmap.item(i,j);font=item.font();font.setBold(benchmark_row or j==primary_column);item.setFont(font)
                if benchmark_row:item.setBackground(QColor('#252d3b'))
            for j,horizon in enumerate(u['horizons'],1):
                item=heatmap.item(i,j);text,colour,tip=heatmap_cell(record,symbol,horizon)
                item.setText(text);item.setBackground(QColor(colour));item.setForeground(QColor('#e2e8f0'));item.setToolTip(tip)
                if text=='—':item.setBackground(QBrush(QColor(colour),Qt.BrushStyle.BDiagPattern))
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
        for column in range(1,heatmap.columnCount()):
            if column!=primary_column:heatmap.horizontalHeaderItem(column).setToolTip('Click to sort by the unrounded numeric comparison. Click again to reverse; unavailable values stay last and the benchmark remains separate.')
        heatmap.resizeColumnsToContents()

    def sort_heatmap(column):
        record=state['record']
        if not record:return
        u=record['universe'];current,descending=state.get('heatmap_sort',(u['primary_horizon'],True))
        if not 1<=column<=len(u['horizons']):
            heatmap.horizontalHeader().setSortIndicator(u['horizons'].index(current)+1,Qt.SortOrder.DescendingOrder if descending else Qt.SortOrder.AscendingOrder)
            return
        horizon=u['horizons'][column-1]
        render_heatmap(record,horizon,not descending if horizon==current else True)

    heatmap.horizontalHeader().setSectionsClickable(True)
    heatmap.horizontalHeader().sectionClicked.connect(sort_heatmap)

    def decorate_correlation(item,record,symbol,other):
        presentation=correlation_cell(record,symbol,other)
        text=presentation['text']
        item.setText(text);item.setToolTip(presentation['tooltip']);item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        brush=QBrush(QColor(presentation['colour']))
        if not presentation['valid']:brush.setStyle(Qt.BrushStyle.BDiagPattern)
        item.setBackground(brush)
        item.setForeground(QColor('#a0aec0' if symbol==other else '#e2e8f0'))

    def render_correlation_list(ignored=None):
        record=state['record'];reference=correlation_choice.currentText()
        if not record or reference not in record['analytics']['metrics']:
            correlation_list.setRowCount(0);return
        names=correlation_order(record,reference)
        table(correlation_list,['Asset',f'With {reference}'],[[s,None] for s in names])
        for row,symbol in enumerate(names):
            presentation=correlation_cell(record,symbol,reference)
            decorate_correlation(correlation_list.item(row,1),record,symbol,reference)
            correlation_list.setRowHeight(row,46 if presentation['badge'] else 30)
            if symbol==record['universe'].get('benchmark'):
                item=correlation_list.item(row,0);font=item.font();font.setBold(True);item.setFont(font)
        correlation_list.resizeColumnsToContents()
        correlation_list.horizontalHeader().setSortIndicatorShown(True);correlation_list.horizontalHeader().setSortIndicator(1,Qt.SortOrder.DescendingOrder)
        correlation_list.horizontalHeaderItem(1).setToolTip('Sorted using full-precision values. Highest correlation first; displayed values are rounded to two decimals, so equal-looking values may have different positions. Self-correlation is excluded; unavailable values follow numeric correlations.')

    def render_correlations(record,symbols):
        benchmark=record['universe'].get('benchmark')
        table(correlation_table,['Instrument']+symbols,[[s]+[None]*len(symbols) for s in symbols])
        for row,symbol in enumerate(symbols):
            if symbol==benchmark:
                label=correlation_table.item(row,0);font=label.font();font.setBold(True);label.setFont(font)
                label.setToolTip(symbol+' · benchmark')
            incomplete=False
            for col,other in enumerate(symbols,1):
                decorate_correlation(correlation_table.item(row,col),record,symbol,other)
                incomplete |= bool(correlation_cell(record,symbol,other)['badge'])
            correlation_table.setRowHeight(row,46 if incomplete else 30)
        for col,symbol in enumerate(symbols,1):
            label=correlation_table.horizontalHeaderItem(col);font=label.font();font.setBold(symbol==benchmark);label.setFont(font)
            label.setToolTip(symbol+(' · benchmark' if symbol==benchmark else ''))
            correlation_table.setColumnWidth(col,max(66,min(90,correlation_table.horizontalHeader().sectionSizeHint(col))))
        correlation_table.setColumnWidth(0,120);highlight_pair(-1,-1)
        correlation_coverage_label.setText(correlation_coverage(record,symbols));correlation_coverage_label.show()
        correlation_choice.blockSignals(True);correlation_choice.clear();correlation_choice.addItems(list(record['analytics']['metrics']))
        correlation_choice.setCurrentText(benchmark or next(iter(record['analytics']['metrics']),''));correlation_choice.blockSignals(False)
        render_correlation_list()

    correlation_choice.currentTextChanged.connect(render_correlation_list)

    def render_recovery_metrics(record,column=3,descending=True):
        state['recovery_sort']=(column,descending)
        benchmark=record['universe'].get('benchmark');data=record['analytics']
        headers=['Instrument','Current\ndrawdown (%)','Worst drawdown\nin history (%)','Worst drawdown\nrecovered (%)',
            f'Recovery versus\n{benchmark} (pp)' if benchmark else 'Benchmark recovery\n(not applicable)',
            'Keltner re-entry\ncondition','Recovery coverage / reason','Indicator\ncurrency']
        context=recovery_summary(record)[1]
        recovery_metrics_context.setText(context+f" · Effective session: {data.get('effective_session') or 'Unavailable'}")
        notice='Coverage counts available/expected analytical session closes; hover for full reasons or inspect selected recovery evidence.'
        affected=[s for s in data['metrics'] if reconstruction_note(record,s)]
        if affected:notice+=' Contains reconstructed candle estimates: '+', '.join(affected)+'.'
        recovery_metrics_notice.setText(notice)
        unavailable,unavailable_details=recovery_unavailable_notice(record)
        recovery_unavailable.setText(unavailable);recovery_unavailable.setToolTip(unavailable_details);recovery_unavailable.setVisible(bool(unavailable))
        recovery_metrics_sort.setText('Sorted by '+headers[column].replace('\n',' ')+(' · highest first' if descending and column else ' · lowest first' if column else ' · Z–A' if descending else ' · A–Z')
            +' · unavailable last'+(f' · {benchmark} benchmark shown separately' if benchmark else ''))
        recovery_metrics_sort.setToolTip('Sorted using full-precision values. Click a numeric heading to sort, then click again to reverse; unavailable values stay last in both directions. Instrument names can also be sorted.')
        recovery_metrics_calculation.setText(
            'Recovery (%) = 100 × clip((latest close − close at the worst-drawdown session) / (running peak at that session − close at that session), 0, 1). '
            'The worst-drawdown session is the first minimum of the stored drawdown series; its associated peak defines the recovered price gap. '
            'This is not the price return from the trough. Current drawdown uses the latest running peak, which may have changed after that session. No prior drawdown means recovery is unavailable, not zero.\n'
            +(f'Recovery versus {benchmark} (pp) = (asset recovery fraction − {benchmark} recovery fraction) × 100; both recovery windows must be eligible. Each asset uses its own history.\n' if benchmark else 'Benchmark recovery comparison is not applicable: no benchmark configured.\n')
            +'Keltner re-entry condition: previous native session close < previous lower band AND latest native session close ≥ latest lower band, with both closes and both upper/lower bands available at both sessions. '
            +'Channels use native session OHLC: EMA(20) centre ± 2 × ATR(10). EMA uses span 20, adjust=False, minimum 20 observations; ATR uses alpha 1/10, adjust=False, minimum 10. '
            +'True range is max(high − low, |high − previous close|, |low − previous close|). Recursive state consumes the loaded native history; eligibility requires max(20, loaded session count) valid native OHLC observations. '
            +'“Not met” is a valid false condition; “Unavailable” means no usable stored condition. This independent condition is not a recommendation.\n'
            +'Recovery and drawdowns use the analytical currency; Keltner uses the separately listed indicator currency. Coverage counts analytical session closes, while original provider gaps refer to source candles. '
            +'Estimated candles remain estimates, with their timestamps, neighbours and methods in the evidence. Saved values are never recalculated here; these formulas describe the current implementation, with original saved implementation identities available in the evidence dialog.')
        recovery_metrics_calculation.setToolTip(json.dumps(data.get('implementation_identity','Legacy implementation identity unavailable'),indent=2))
        current=recovery_table.item(recovery_table.currentRow(),0)
        selected=current.data(Qt.ItemDataRole.UserRole) if current else None
        names=recovery_metrics_order(record,column,descending)
        table(recovery_table,headers,[[s]+[None]*7 for s in names])
        for i,symbol in enumerate(names):
            first=recovery_table.item(i,0);first.setText(symbol+(' (benchmark)' if symbol==benchmark else ''));first.setData(Qt.ItemDataRole.UserRole,symbol)
            first.setToolTip(symbol+(' · Benchmark reference; excluded from constituent sorting.' if symbol==benchmark else ''))
            for col in range(1,8):
                text,tip,missing=recovery_metric_cell(record,symbol,col);item=recovery_table.item(i,col)
                item.setText(text);item.setToolTip(tip)
                if col in RECOVERY_NUMERIC_FIELDS:item.setTextAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
                if missing:item.setBackground(QBrush(QColor('#252d3b'),Qt.BrushStyle.BDiagPattern))
            if symbol==benchmark:
                for col in range(8):
                    item=recovery_table.item(i,col);font=item.font();font.setBold(True);item.setFont(font)
                    if item.background().style()!=Qt.BrushStyle.BDiagPattern:item.setBackground(QColor('#252d3b'))
            if symbol==selected:recovery_table.setCurrentCell(i,0)
        for col in range(8):
            tip={1:'Current session-close price versus its running peak within loaded history, in percent.',
                2:'Most negative drawdown within loaded history, in percent.',3:'Recovered fraction of the price gap at the worst drawdown, shown as a percentage; not the price return from the trough.',
                4:f'Asset recovery percentage minus {benchmark} recovery percentage, in percentage points.' if benchmark else 'Not applicable: no benchmark configured.',
                5:'Independent native-currency latest-session Keltner condition. Met is not a recommendation; Not met is a valid false result; Unavailable is distinct from both.'}.get(col,
                'Hover cells or inspect selected recovery evidence for full precision, eligibility, original source gaps and estimates used.')
            if col in [0,1,2,3,4]:tip+=' Click to sort by full-precision values (names for Instrument); unavailable values remain last and the benchmark stays separate.'
            recovery_table.horizontalHeaderItem(col).setToolTip(tip)
        recovery_table.horizontalHeader().setSortIndicatorShown(True)
        recovery_table.horizontalHeader().setSortIndicator(column,Qt.SortOrder.DescendingOrder if descending else Qt.SortOrder.AscendingOrder)
        recovery_table.resizeColumnsToContents()
        for col,maximum in enumerate([140,120,150,150,150,150,210,110]):recovery_table.setColumnWidth(col,min(maximum,recovery_table.columnWidth(col)))
        recovery_table.setColumnWidth(0,140)  # Keep the bold benchmark suffix readable.

    def sort_recovery_metrics(column):
        if not state.get('record') or column not in [0,1,2,3,4]:return
        previous,descending=state.get('recovery_sort',(3,True))
        render_recovery_metrics(state['record'],column,not descending if previous==column else column!=0)

    recovery_table.horizontalHeader().sectionClicked.connect(sort_recovery_metrics)

    def render_rotation_metrics(record,records,symbols):
        data=record['analytics'];u=record['universe'];h=str(u['primary_horizon']);benchmark=u.get('benchmark')
        support=metric_history_support(record,records);priors=support['priors']
        units='completed UTC days' if u['instruments'][0]['metadata']['asset_class']=='crypto' else 'completed trading sessions'
        rotation_label.setText(f"{record['origin']} · Cutoff: {record['cutoff_utc']} · Effective session: {data['effective_session']} · Primary horizon: {h} {units} · Benchmark: {benchmark or 'None (absolute returns)'}\n"
            +f"{data['memory_status']} · {data['comparable_prior_observations']} saved earlier comparable cutoffs · Correlation window: {data.get('correlation_window','legacy full history')} sessions")
        rotation_label.setToolTip('These metrics always belong to the displayed saved observation, regardless of the rank-history mode. Membership, basis, calendar, policy or eligible-coverage changes reset comparisons. '+(support['reason'] or 'Supporting cutoffs use the saved calculation’s latest five-or-fewer distinct earlier compatible observations available when it was recorded; later backfills are excluded.'))
        short,long=u['horizons'][0],u['horizons'][-1]
        momentum_basis='relative returns' if benchmark else 'absolute returns (no benchmark configured)'
        metrics_explanation.setText('Rank, momentum and correlation describe different aspects of this saved observation; they are not trading signals.')
        metrics_calculation.setText(f'Rank describes current position; positive rank change means moving toward rank 1. Earlier top-quarter percentages summarize observations, not sustained session persistence. Relative momentum compares average {momentum_basis} over {short} versus {long} sessions, not measured acceleration through time. Correlation change is recent minus preceding window; neither sign is inherently good or bad. These are descriptive measures, not trading signals.')
        chain=compatible_rank_records(record,records);sessions={r['analytics'].get('effective_session') for r in chain}
        earlier_sessions={r['analytics'].get('effective_session') for r in priors}
        warning='Insufficient session history to assess persistence.' if sessions and None not in sessions and len(sessions)==1 else ''
        if not warning and support['verified'] and priors and None not in earlier_sessions and len(earlier_sessions)==1:
            warning='Earlier-observation support covers one effective session; insufficient session history to assess persistence.'
        if not support['verified']:warning+=('\n' if warning else '')+'Earlier supporting counts and session span could not be verified; saved percentages are preserved.'
        metrics_notice.setText(warning);metrics_notice.setVisible(bool(warning))
        merged=recent_matrix_correlation_same(record)
        headers=['Instrument','Rank','Rank change vs\nprevious observation','Earlier observations\nin top quarter','Relative momentum\n(pp/session)',f'Correlation with\n{benchmark}' if benchmark else 'Benchmark correlation\n(not applicable)','Correlation change']
        if not benchmark:headers[4]='Return momentum\n(pp/session)'
        if not merged:headers.append(f'Matrix correlation\nwith {benchmark}')
        if not merged:headers[5]=f'Recent correlation\nwith {benchmark}'
        rows=[]
        for symbol in symbols:
            metric=data['metrics'][symbol];divergence=data.get('divergence',{}).get(symbol,{})
            recent=data['correlations'].get(symbol,{}).get(benchmark) if merged else divergence.get('recent_correlation')
            row=[symbol,metric['rank'],metric['rank_change'],None,metric['relative_momentum_pp_per_session'],recent,divergence.get('correlation_change')]
            if not merged:row.append(data['correlations'].get(symbol,{}).get(benchmark))
            rows.append(row)
        table(rotation_table,headers,rows,[2,4])  # Correlation change is deliberately neutral.
        momentum_help=(f'Relative momentum = ({short}-session relative return / {short}) minus ({long}-session relative return / {long}), in percentage points per session. '
            +('Relative return means asset return minus '+benchmark+' return.' if benchmark else 'Without a benchmark, relative-return fields contain absolute asset returns.')
            +' Positive means stronger average relative performance over the shorter window, not a measured acceleration through time.')
        metrics_calculation.setText(metrics_calculation.text()+'\n'+momentum_help+'\nEarlier top-quarter support uses up to five distinct earlier compatible cutoffs; hover the percentage for verified counts, cutoffs and session span. Correlation coverage counts valid versus expected paired returns; hover its value for window bounds and eligibility evidence.')
        for col,tip in {1:f'Current rank among eligible constituents by the saved {h}-session comparison; rank 1 is strongest.',
            2:'Saved rank change versus the latest earlier compatible observation. Positive means moving toward rank 1; each row tooltip identifies its previous cutoff when verified.',
            3:'Percentage of supporting earlier comparable observations in the top quarter. Counts and effective-session span are verified against retained evidence before being shown; several cutoffs in one session do not establish sustained persistence.',
            4:momentum_help,5:'Saved benchmark correlation and valid/expected paired return counts. Detailed window bounds and full precision are in each cell tooltip.',
            6:'Recent window minus preceding window. Positive means greater correlation, not an inherently better outcome; negative is not inherently worse.'}.items():rotation_table.horizontalHeaderItem(col).setToolTip(tip)
        for row,symbol in enumerate(symbols):
            metric=data['metrics'][symbol];divergence=data.get('divergence',{}).get(symbol,{})
            change=rotation_table.item(row,2)
            if metric['rank_change'] is not None:change.setText(f"{metric['rank_change']:+g}".replace('-','−') if metric['rank_change'] else '0')
            previous=priors[0] if support['verified'] and priors else None
            previous_rank=previous['analytics']['metrics'].get(symbol,{}).get('rank') if previous else None
            tip='Positive rank change means moving toward rank 1.\nSaved change: '+str(metric['rank_change'])
            if previous_rank is not None and metric['rank'] is not None and previous_rank-metric['rank']==metric['rank_change']:
                tip+=f"\nPrevious cutoff (UTC): {previous['cutoff_utc']}\nPrevious effective session: {previous['analytics'].get('effective_session')}\nPrevious rank: {previous_rank} · Current rank: {metric['rank']}"
            else:tip+='\nThe previous supporting cutoff could not be verified for this metric.'
            change.setToolTip(tip)
            text,tip=quartile_cell(record,symbol,support);item=rotation_table.item(row,3);item.setText(text);item.setToolTip(tip)
            item=rotation_table.item(row,4);item.setToolTip(momentum_help+'\nStored full-precision momentum: '+repr(metric['relative_momentum_pp_per_session']))
            if benchmark and merged:
                cell=correlation_cell(record,symbol,benchmark);text=cell['text'].split('\n')[0]
                if cell['available'] is not None and cell['expected'] is not None:text+=f" [{cell['available']}/{cell['expected']}]"
                item=rotation_table.item(row,5);item.setText(text);item.setToolTip(cell['tooltip']+('\nSelf-correlation of the benchmark reference.' if symbol==benchmark else '\nThis recent value and the matrix value share the same saved window and coefficient, so they are combined.'))
            elif benchmark:
                item=rotation_table.item(row,5);value=divergence.get('recent_correlation');item.setText('—' if value is None else f'{value:.2f}'.replace('-','−'))
                item.setToolTip('Recent correlation (full precision): '+repr(value)+f"\nStored recent window: {divergence.get('window_sessions','Unknown')} sessions. Recent and matrix semantics differ or cannot be verified; both saved columns are retained.")
                if not merged:
                    cell=correlation_cell(record,symbol,benchmark);item=rotation_table.item(row,7);item.setText(cell['text']);item.setToolTip(cell['tooltip'])
            else:rotation_table.item(row,5).setText('Not applicable')
            item=rotation_table.item(row,6)
            item.setToolTip('Recent window minus preceding window; neither direction is inherently good or bad.\n'
                +f"Saved change (full precision): {divergence.get('correlation_change')!r}\nRecent correlation: {divergence.get('recent_correlation')!r}\nPreceding correlation: {divergence.get('previous_correlation')!r}\n"
                +json.dumps({'recent_window':(data.get('metric_eligibility',{}).get(symbol,{}).get('correlations',{}).get(benchmark) if merged else data.get('metric_eligibility',{}).get(symbol,{}).get('recent_correlation')),
                    'preceding_window':data.get('metric_eligibility',{}).get(symbol,{}).get('previous_correlation'),
                    'comparison':data.get('metric_eligibility',{}).get(symbol,{}).get('correlation_change')},indent=2))
        rotation_table.resizeColumnsToContents()

    def render(record,prepared=None):
        prepared=prepare_record(record) if prepared is None else prepared
        state['record'] = record
        pages.setCurrentWidget(tabs);export_button.setEnabled(True);result_details_button.setEnabled(True)
        reconstruct_button.setEnabled(not record['universe'].get('candle_reconstruction') and any(e['provider']=='coinbase' for e in record['universe']['instruments']))
        data=record['analytics']
        state['style_names']=list(data['metrics'])+(['Portfolio'] if data.get('portfolio_index') else [])
        asset_selection.blockSignals(True);asset_selection.clear()
        for name in state['style_names']:
            asset_selection.addItem(name);item=asset_selection.item(asset_selection.count()-1)
            pixmap=QPixmap(34,16);pixmap.fill(Qt.GlobalColor.transparent)
            painter=QPainter(pixmap);painter.setPen(line_pen(name));painter.drawLine(1,8,33,8);painter.end();item.setIcon(QIcon(pixmap))
            font=item.font();font.setBold(name==record['universe'].get('benchmark'));item.setFont(font)
            item.setToolTip(name+(' · benchmark (optional visibility)' if font.bold() else '')+'\n'+reconstruction_note(record,name))
            item.setSelected(True)
        asset_selection.blockSignals(False)
        data = record['analytics'];u = record['universe'];h = str(u['primary_horizon']);breadth = data['breadth']
        context.setText(f"Displayed results: {u['name']} · {record['origin']} · Session {data['effective_session']} · {h}-session coverage {breadth['eligible']}/{breadth['configured']}")
        result_details.setText(f"Cutoff (UTC): {record['cutoff_utc']}\nSaved (UTC): {record['recorded_at_utc']}\nRevision: {record['revision']}\nCalculation: {record['calculation_version']}\nIdentity: {data.get('implementation_identity','Unavailable')}\nObservation: {record['id']}")
        summary=overview_summary(record)
        if summary['affected']:context.setText(context.text()+' · Contains reconstructed candle estimates')
        context.setToolTip(f"Observation {record['id']} · revision {record['revision']} · {record['calculation_version']}")
        status.setText('Saved observation loaded. '+observation_hint)
        relative_plot.setTitle(f"Wealth relative to {u['benchmark']} · 100 = matching {u['benchmark']}" if u.get('benchmark') else 'Indexed wealth · no benchmark configured')
        for labels,values in zip(card_widgets,summary['cards']):
            for label,text in zip(labels,values):label.setText(text)
            card=labels[0].parentWidget()
            card.setAccessibleName(values[0]+': '+values[1])
            count_help=('Benchmark reference; constituent counts exclude it.' if u.get('benchmark') else '') if card.objectName()=='overview_benchmark_card' else 'Counts use eligible constituents; the benchmark is excluded.'
            card.setExplanation(' '.join(part for part in [values[2],count_help,'See instrument evidence for coverage and exclusions.'] if part))
        overview_period.setText(summary['period']);overview_period.setToolTip(summary['coverage_help'])
        overview_details.setText(summary['details'])
        reconstruction_notice.setVisible(bool(summary['affected']))
        affected_button.setToolTip('\n'.join(symbol+': '+note for symbol,note in summary['affected'].items()))
        symbols = data['ranking'] + [s for s in data['metrics'] if s not in data['ranking']]
        table(rank_table, ['Instrument','Rank','Return (%)',f"vs {u['benchmark']} (pp)" if u.get('benchmark') else 'Absolute return (pp)','Relative momentum (pp/session)','Dataset quality','Primary coverage / reason'],
              [[s,data['metrics'][s]['rank'],data['metrics'][s]['returns_pct'][h],data['metrics'][s]['relative_pp'][h],data['metrics'][s]['relative_momentum_pp_per_session'],data['quality'][s]['status']+(' · Reconstructed' if reconstruction_note(record,s) else ''),coverage_text(data,s,'ranking')] for s in symbols], [2,3,4])
        short,long=u['horizons'][0],u['horizons'][-1]
        relative_basis='Asset return minus '+u['benchmark']+' return' if u.get('benchmark') else 'Absolute asset return (no benchmark configured)'
        momentum_help=(f'Relative momentum = ({short}-session relative return / {short}) minus '
            f'({long}-session relative return / {long}), in percentage points per session. '
            +relative_basis+'. Positive values mean the shorter-horizon relative return per session exceeds the longer-horizon value.')
        if short==long:momentum_help+=' Unavailable: two distinct horizons are required.'
        rank_table.horizontalHeaderItem(2).setToolTip('Return over the primary period shown above, in the analytical currency.')
        rank_table.horizontalHeaderItem(3).setToolTip(relative_basis+' over the primary period, in percentage points.')
        rank_table.horizontalHeaderItem(4).setToolTip(momentum_help)
        coverage_help=('Available / required analytical session-close observations in the primary return window. '
            'A return window includes its starting close. These counts are not hourly candles or distinct days. '
            'With a benchmark, the stored total combines instrument and benchmark contributions. '
            'Select the row and inspect metric windows / exclusions for complete evidence.')
        rank_table.horizontalHeaderItem(6).setToolTip(coverage_help)
        for row,symbol in enumerate(symbols):
            momentum_item=rank_table.item(row,4)
            momentum_item.setToolTip(momentum_help+'\n\n'+momentum_item.toolTip())
            coverage_item=rank_table.item(row,6)
            evidence=data.get('metric_eligibility',{}).get(symbol,{})
            ranking_evidence=evidence.get('ranking',{})
            parts=[coverage_item.text(),coverage_help]
            for name,who in [('Instrument',symbol)]+([('Benchmark',u['benchmark'])] if u.get('benchmark') else []):
                own=data.get('metric_eligibility',{}).get(who,{}).get('returns_pct',{}).get(h)
                if own:parts.append(f"{name} ({who}): {own['available_observations']}/{own['expected_observations']} session closes")
            if symbol==u.get('benchmark'):parts.append('For the benchmark row, the same series contributes to both sides of the stored paired count.')
            if ranking_evidence:parts.append(f"Window: {ranking_evidence.get('window_start')} through {ranking_evidence.get('window_end')}")
            coverage_item.setToolTip('\n\n'.join(parts))
        curves(indexed_plot, {**data['indexed'], **({'Portfolio':data['portfolio_index']} if data['portfolio_index'] else {})}, data['session_closes_utc'])
        curves(relative_plot, data['relative_indexed'], data['session_closes_utc'])
        render_heatmap(record,u['primary_horizon'],True)
        render_correlations(record,symbols)
        summaries=performance_summary(record)
        for labels,texts in zip(performance_help,summaries):
            for label,text in zip(labels,texts):label.setText(text)
        for plot,summary in zip([indexed_plot,relative_plot],summaries):
            plot.calculation_text=summary[2]
            sync_range_inputs(plot,plot.viewRange()[0])
        render_rotation_metrics(record,prepared['records'],symbols)
        state['saved_rank_records']=compatible_rank_records(record,prepared['records'])
        state.pop('rolling',None);state.pop('rolling_record_id',None)
        rolling_heatmap.setRowCount(0);rolling_note.setText('Choose Explore retained history mode, then run exploration explicitly.')
        rolling_horizon.setValue(u['primary_horizon']);rolling_benchmark.clear();rolling_benchmark.addItems(list(data['metrics']))
        rolling_mode.setCurrentIndex(0 if u.get('benchmark') else 1)
        rolling_benchmark.setCurrentText(u.get('benchmark') or next(iter(data['metrics'])))
        rank_mode.blockSignals(True);rank_mode.setCurrentIndex(0);rank_mode.blockSignals(False)
        rolling_button.setEnabled(True);switch_rank_mode()
        recovery_texts=recovery_summary(record)
        for label,text in zip([recovery_explanation,recovery_context,recovery_calculation,recovery_coverage],recovery_texts):label.setText(text)
        recovery_plot.calculation_text=recovery_texts[2]
        # The canonical selection model shares names; retain all coverage and reconstruction evidence in its tooltips.
        for i in range(asset_selection.count()):
            item=asset_selection.item(i);symbol=item.text()
            evidence=data.get('metric_eligibility',{}).get(symbol,{}).get('drawdown','Legacy drawdown evidence unavailable')
            item.setToolTip(item.toolTip()+'\nDrawdown coverage / exclusions:\n'+json.dumps(evidence,indent=2))
        curves(recovery_plot, data['drawdowns'], data['session_closes_utc'])
        render_recovery_metrics(record)
        render_journal(prepared['records'],prefer_id=record['id'])
        update_definition_notice()

    def definition():
        value = validate_universe(json.loads(editor.toPlainText()))
        if state['base'] != HERE:
            for entry in value['instruments']+value.get('conversions',[]):
                if entry.get('csv'):entry['csv'] = str((state['base']/entry['csv']).resolve())
            if value.get('schedule'):value['schedule']['file'] = str((state['base']/value['schedule']['file']).resolve())
        return value

    def update_definition_notice():
        record=state.get('record')
        if not record:definition_notice.hide();return
        try:
            from data import digest
            active=definition();revision=digest(active)
            different=revision!=record.get('revision') or active['id']!=record['universe']['id']
            definition_notice.setText('These results use a different portfolio definition. New observations will use your current definition.')
            definition_notice.setToolTip('Displayed revision: '+str(record.get('revision'))+'\nActive revision: '+revision+'\nOpening saved observations does not replace the editor definition or its cutoff.')
            definition_notice.setVisible(different)
        except (ValueError,KeyError,TypeError):
            definition_notice.setText('Active definition is incomplete; the displayed saved observation is unchanged.');definition_notice.show()

    def add_row(entry=None):
        entry=entry or {};row=instruments_table.rowCount();instruments_table.insertRow(row)
        metadata=entry.get('metadata',{})
        for col,text in [(0,entry.get('symbol','')),(2,entry.get('market','')),(3,metadata.get('quote_currency','USD' if asset_kind.currentData()=='equity' else 'USDT')),(4,entry.get('csv',''))]:
            instruments_table.setItem(row,col,QTableWidgetItem(text))
        provider=QComboBox();provider.addItems(['binance','coinbase','yahoo']);provider.setCurrentText(entry.get('provider','yahoo' if asset_kind.currentData()=='equity' else 'binance'))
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
        asset_kind.setCurrentIndex(asset_kind.findData(value['instruments'][0]['metadata']['asset_class']))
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
            selected=calendar_choice.currentData();kind=asset_kind.currentData();entries=[]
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
        if state['future'] is not None:return
        kind,ok=QInputDialog.getItem(window,'New portfolio','Asset class',['Crypto','Stocks'],0,False)
        if not ok:return
        template='solana_ecosystem.json' if kind=='Crypto' else 'ai_semiconductors.json'
        value=json.loads((HERE/'universes'/template).read_text(encoding='utf-8'))
        value.update(id='portfolio-'+uuid.uuid4().hex,name='New portfolio')
        value['instruments']=value['instruments'][:2]
        edit_universe(value)

    def load_definition(value, base):
        if state['future'] is not None:return
        state['selected']=True;state['base'] = Path(base)
        clear_observation();pages.setCurrentWidget(empty)
        editor.setPlainText(json.dumps(value,indent=2))
        populate_fields(value)
        choices.setToolTip(portfolio_label(value)+'\nA group of crypto assets or stocks to compare. You do not need to own the assets.')
        sync_choices(value)
        update_actions()
        cutoff_edit.setText(value.get('offline_cutoff_utc',datetime.now(timezone.utc).isoformat()))
        # Reopening/switching is a read operation, not a reason to acquire or
        # record again. Show the latest immutable result for this revision.
        state['load_generation']=state.get('load_generation',0)+1
        generation=state['load_generation']
        def work():
            from data import digest
            records=read_history(value['id'])
            saved=[r for r in records if r['revision']==digest(value)]
            if not saved:return None,{'records':records}
            latest=max(saved,key=lambda r:(r['cutoff_utc'],r['recorded_at_utc'],r['id']))
            progress_events.put('Preparing stored evidence')
            return latest,prepare_record(latest,records)
        def display(payload):
            if generation!=state['load_generation']:return
            if payload[0] is not None:
                render(*payload)
            else:
                clear_observation();render_journal(payload[1]['records'])
        start_task('Portfolio loading','Loading portfolio observation history',work,display,'Displaying portfolio results')

    def clear_observation():
        reconstruct_button.setEnabled(False)
        context.setText('Displayed results: none');result_details.clear();export_button.setEnabled(False);result_details_button.setEnabled(False)
        pages.setCurrentWidget(empty if state['selected'] else welcome)
        state['record']=None;state['history_records']=[]
        definition_notice.hide()
        for widget in [rank_table,heatmap,rotation_table,recovery_table,history_table,correlation_table,rolling_heatmap]:widget.setRowCount(0)
        for plot in [indexed_plot,relative_plot,rotation_plot,recovery_plot]:curves(plot,{},[])
        for labels in card_widgets:
            labels[0].clear();labels[1].setText('Unavailable');labels[2].clear()
            labels[0].parentWidget().setExplanation('');labels[0].parentWidget().setAccessibleName('No observation displayed')
        overview_period.setText('No observation displayed');overview_period.setToolTip('')
        overview_details.clear();reconstruction_notice.hide();affected_button.setToolTip('')
        heatmap_measure.clear();heatmap_sort.clear();heatmap_key.clear()
        correlation_coverage_label.clear();correlation_coverage_label.hide();correlation_choice.clear();correlation_list.setRowCount(0);highlight_pair(-1,-1)
        for plot in [indexed_plot,relative_plot,recovery_plot]:plot.view_summary.clear();plot.calculation_text=''
        recovery_explanation.setText('No observation displayed');recovery_context.clear();recovery_coverage.clear();recovery_calculation.clear()
        recovery_metrics_context.clear();recovery_metrics_sort.clear();recovery_metrics_calculation.clear();recovery_metrics_notice.clear()
        recovery_unavailable.clear();recovery_unavailable.hide()
        for explanation,period,calculation in performance_help:
            explanation.setText('No observation displayed');period.clear();calculation.clear()
        rotation_label.clear();metrics_explanation.clear();metrics_calculation.clear();metrics_notice.clear();metrics_notice.hide();rotation_table.setRowCount(0);details.clear();asset_selection.clear();rolling_note.clear();state.pop('rolling',None)
        state['saved_rank_records']=[];state['rank_samples']=[];state['rank_targets']=[]
        rolling_button.setEnabled(False);switch_rank_mode()
        status.setText('No observations yet for this definition. '+observation_hint)
        render_journal([])

    def portfolio_label(value):
        kind=value['instruments'][0]['metadata']['asset_class']
        return f"{value['name']} — {'Crypto' if kind=='crypto' else 'Stocks'} · {len(value['instruments'])} assets · Benchmark: {value.get('benchmark') or 'None'}"

    def sync_choices(value):
        from data import digest
        choices.blockSignals(True)
        index=next((i for i in range(1,choices.count()) if digest(choices.itemData(i))==digest(value)),None)
        if index is None:
            choices.addItem(portfolio_label(value),value);index=choices.count()-1
        choices.setCurrentIndex(index);choices.blockSignals(False)

    def refresh_choices():
        from data import digest
        choices.blockSignals(True);choices.clear();choices.addItem('Choose a research portfolio',None)
        seen=set()
        definitions=[json.loads(path.read_text(encoding='utf-8')) for path in sorted((HERE/'universes').glob('*.json'))]
        definitions += [json.loads(row[0]) for row in db.execute('SELECT definition_json FROM universe_revisions ORDER BY saved_at_utc DESC')]
        for value in definitions:
            revision=digest(value)
            if revision in seen:continue
            seen.add(revision);choices.addItem(portfolio_label(value),value)
        choices.blockSignals(False)
        if state['selected']:sync_choices(definition())

    def update_actions():
        selected=state['selected'];record=state['record']
        for button in [edit_button,csv_button,live_button,browse_button]:
            button.setEnabled(selected)
            button.setToolTip(observation_hint if selected else 'Choose a research portfolio first.')
        export_button.setEnabled(record is not None);result_details_button.setEnabled(record is not None)
        export_button.setToolTip('Export the displayed observation, independently of any history preview.' if record else 'Open or create an observation before exporting results.')
        for control in [evidence_button,recovery_evidence_button,affected_button,asset_selection,history_controls,rank_mode]:
            if control.property('availableTooltip') is None:control.setProperty('availableTooltip',control.toolTip())
            control.setEnabled(record is not None)
            control.setToolTip(control.property('availableTooltip') if record else 'Open or create an observation to explore its analytical evidence.')

    def select_portfolio(index):
        if state['future'] is not None:return
        value=choices.itemData(index)
        if value is not None:load_definition(value,HERE)
        else:
            state['selected']=False;clear_observation();update_actions()
            choices.setToolTip('A group of crypto assets or stocks to compare. You do not need to own the assets.')
            status.setText('Choose a research portfolio to begin.')

    def fail(exc):
        status.setText(str(exc));QMessageBox.warning(window,'Operation failed',str(exc))

    def open_universe():
        path,_ = QFileDialog.getOpenFileName(window,'Open portfolio file',str(HERE/'universes'),'Portfolio JSON (*.json)')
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
            refresh_choices();status.setText('Portfolio revision saved; earlier definitions are retained.')
        except Exception as exc:fail(exc)

    def run(live, reconstruct=False):
        if state['future'] is not None or not state['selected']:return
        try:
            parent=copy.deepcopy(state['record']) if reconstruct else None
            if reconstruct and parent is None:return
            value=copy.deepcopy(parent['universe']) if reconstruct else definition()
            if reconstruct:value['candle_reconstruction']=COINBASE_RECONSTRUCTION
            if live and value.get('fixture'):
                raise ValueError('This example is synthetic. Configure real instruments/calendar and remove fixture=true before live observation.')
            cutoff = parent['cutoff_utc'] if reconstruct else datetime.now(timezone.utc).isoformat() if live else cutoff_edit.text()
            cancelled.clear()
            stage='Reconstructing isolated Coinbase gaps from retained inputs' if reconstruct else 'Acquiring live data from providers' if live else 'Loading CSV data'
            def work():
                if reconstruct:
                    parent['universe']=value
                    dataset,bars=retained_data(parent)
                    provenance=copy.deepcopy(parent['provenance'])
                    provenance['metadata'].update(plain(dataset.metadata))
                    provenance['reconstruction']={'policy':COINBASE_RECONSTRUCTION,'parent_observation_id':parent['id'],
                        'description':'Linear midpoint OHLC estimates for isolated hourly gaps; volume unknown; original provider inputs retained'}
                    if not any(m.get('provenance',{}).get('reconstruction') for m in dataset.metadata.values()):
                        raise ValueError('No isolated Coinbase gaps with two real completed neighbours were found')
                else:
                    dataset,bars,provenance = load_data(value,state['base'],cutoff,live=live,cancel=cancelled)
                if cancelled.is_set():raise RuntimeError('Cancelled')
                progress_events.put('Analysing data and saving observation')
                connection = connect(database)
                try:record=observe(connection,value,dataset,bars,provenance,origin='RECORDED' if live and not value.get('candle_reconstruction') else 'RECONSTRUCTED')
                finally:connection.close()
                progress_events.put('Preparing observation evidence')
                return record,prepare_record(record)
            def display(payload):
                refresh_choices();render(*payload)
            start_task('Observation',stage,work,display)
        except Exception as exc:
            progress_bar.setRange(0,1);progress_bar.setValue(0)
            progress_label.setText('Observation failed')
            fail(exc)

    def busy_controls():
        return [header_new,header_open,welcome_new,welcome_open,browse_button]+example_buttons+[edit_button,choices,save_button,csv_button,live_button,reconstruct_button,
            export_button,rolling_button,rank_mode,rank_evidence,history_table,journal_open,journal_origin,journal_revision,journal_clear,asset_selection,history_controls,
            use_button,cancel_button,apply_fields]+[control for plot,view,count,all_button in chart_panels for control in [view,all_button,plot.clear_selection]]

    def start_task(name,stage,work,done,display_stage='Displaying results'):
        if state['future'] is not None:return
        while True:
            try:progress_events.get_nowait()
            except Empty:break
        state.update(started_at=time.monotonic(),progress_stage=stage,task_name=name,
            task_done=done,display_stage=display_stage)
        state['enabled_before']=[(control,control.isEnabled()) for control in busy_controls()]
        for control,_ in state['enabled_before']:control.setEnabled(False)
        progress_label.setText(stage+' · 0 s elapsed')
        progress_bar.setRange(0,0);progress_bar.hide()
        state['future']=executor.submit(work)
        timer.start()

    def poll():
        if state['future'] is None:return
        while True:
            try:state['progress_stage']=progress_events.get_nowait()
            except Empty:break
        elapsed=time.monotonic()-state['started_at']
        progress_label.setText(f"{state['progress_stage']} · {int(elapsed)} s elapsed")
        if not state['future'].done():
            if elapsed>=.2:progress_bar.show()
            return
        future=state['future'];timer.stop()
        for control,enabled in state['enabled_before']:control.setEnabled(enabled)
        progress_bar.setRange(0,1)
        try:
            result=future.result()
            progress_label.setText(f"{state['display_stage']} · {int(elapsed)} s elapsed")
            progress_label.repaint()
            state['task_done'](result)
            progress_bar.setValue(1)
            progress_label.setText(f"{state['task_name']} complete · {int(time.monotonic()-state['started_at'])} s elapsed")
        except Exception as exc:
            progress_bar.setValue(0)
            progress_label.setText(f"{state['task_name']} failed · {int(elapsed)} s elapsed")
            fail(exc)
        finally:
            state['future']=None;state.pop('task_done',None)
            update_actions()
            # A very short task should not leave a flashing completed bar.
            if elapsed<.2:progress_bar.hide()

    def export():
        if state['future'] is not None or not state['record']:return
        path=QFileDialog.getExistingDirectory(window,'Export observation')
        if not path:return
        record=state['record']
        start_task('Export','Writing observation JSON, CSV and Markdown',
            lambda:export_observation(record,path),lambda directory:status.setText('Exported to '+str(directory)),
            'Finishing observation export')

    def edit_universe(draft=None):
        if state['future'] is not None:return
        snapshot=(editor.toPlainText(),cutoff_edit.text(),state['base'])
        if isinstance(draft,dict):
            state['base']=HERE;editor.setPlainText(json.dumps(draft,indent=2));populate_fields(draft)
            cutoff_edit.setText(draft.get('offline_cutoff_utc',datetime.now(timezone.utc).isoformat()))
        if setup.exec()!=QDialog.DialogCode.Accepted:
            text,cutoff,base=snapshot
            state['base']=base;editor.setPlainText(text)
            if text:populate_fields(json.loads(text))
            cutoff_edit.setText(cutoff);update_definition_notice()
            refresh_choices()
            if state['selected']:choices.setToolTip(portfolio_label(definition()))

    def accept_editor():
        try:
            value=definition()
            pd.Timestamp(cutoff_edit.text()).tz_convert('UTC')
            cutoff=cutoff_edit.text();base=state['base']
            setup.accept()
            load_definition(value,base);cutoff_edit.setText(cutoff)
        except Exception as exc:fail(exc)

    edit_button.clicked.connect(edit_universe);use_button.clicked.connect(accept_editor);cancel_button.clicked.connect(setup.reject)
    rank_mode.currentIndexChanged.connect(switch_rank_mode)
    rotation_tabs.currentChanged.connect(update_history_settings)
    rank_evidence.clicked.connect(inspect_rank_history)
    timer = QTimer(window);timer.setInterval(100);timer.timeout.connect(poll)
    save_button.clicked.connect(save);apply_fields.clicked.connect(apply_form)
    add_instrument.clicked.connect(lambda:add_row());remove_instrument.clicked.connect(lambda:instruments_table.removeRow(instruments_table.currentRow()))
    calendar_choice.currentIndexChanged.connect(preview_calendar);import_calendar.clicked.connect(import_schedule)
    evidence_button.clicked.connect(inspect_evidence);rolling_button.clicked.connect(explore_history)
    reconstruct_button.clicked.connect(lambda:run(False,True))
    csv_button.clicked.connect(lambda:run(False));live_button.clicked.connect(lambda:run(True));export_button.clicked.connect(export)
    choices.activated.connect(select_portfolio)
    editor.textChanged.connect(update_definition_notice)
    def shutdown():
        cancelled.set();timer.stop();executor.shutdown(wait=True,cancel_futures=True);db.close()
    QApplication.instance().aboutToQuit.connect(shutdown)
    relative_plot.hover_proxy=pg.SignalProxy(relative_plot.scene().sigMouseMoved,rateLimit=30,slot=lambda events:hover_value(events,relative_plot))
    relative_plot.hover_leave_filter=HoverLeaveFilter(relative_plot,clear_wealth_hover)
    relative_plot.viewport().installEventFilter(relative_plot.hover_leave_filter)
    clear_wealth_hover()
    recovery_plot.hover_proxy=pg.SignalProxy(recovery_plot.scene().sigMouseMoved,rateLimit=30,slot=lambda events:hover_value(events,recovery_plot))
    recovery_plot.hover_leave_filter=HoverLeaveFilter(recovery_plot,lambda:clear_value_hover(recovery_plot))
    recovery_plot.viewport().installEventFilter(recovery_plot.hover_leave_filter)
    clear_value_hover(recovery_plot)
    rotation_plot.hover_proxy=pg.SignalProxy(rotation_plot.scene().sigMouseMoved,rateLimit=30,slot=hover_rank)
    rotation_plot.hover_leave=HoverLeaveFilter(rotation_plot,clear_rank_hover)
    rotation_plot.viewport().installEventFilter(rotation_plot.hover_leave)
    refresh_choices()
    example_buttons=[]
    for path in sorted((HERE/'universes').glob('*.json')):
        value=json.loads(path.read_text(encoding='utf-8'))
        button=QPushButton(portfolio_label(value));button.setMinimumHeight(52)
        button.clicked.connect(lambda checked=False,v=value:load_definition(v,HERE))
        example_actions.addWidget(button);example_buttons.append(button)
    for button in [header_new,welcome_new]:button.clicked.connect(new_universe)
    for button in [header_open,welcome_open]:button.clicked.connect(open_universe)
    browse_button.clicked.connect(lambda:(pages.setCurrentWidget(tabs),tabs.setCurrentIndex(4)))
    clear_observation();update_actions();status.setText('Choose a research portfolio to begin.')
    for widget in window.findChildren(QTableWidget):
        if widget is not correlation_table:widget.setItemDelegate(EvidenceDelegate(widget))
    window.explorer_select=load_definition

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
