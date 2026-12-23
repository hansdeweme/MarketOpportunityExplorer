"""Caller-owned universes and acquisition using installed market-data contracts."""
import copy
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from hdw_market_data import CandleSeries, ResearchDataset, validate_candle_grid
from hdw_market_data.assets import AssetSpec
from hdw_market_data.models import utc_timestamp
from hdw_market_data.analytics import normalize_currency


def plain(value):
    if isinstance(value, dict) or hasattr(value, 'items'):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [plain(v) for v in value]
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    if isinstance(value, np.generic):
        return plain(value.item())
    if isinstance(value, float) and not np.isfinite(value):
        return None
    return value


def digest(value):
    return hashlib.sha256(json.dumps(plain(value), sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def validate_universe(value):
    value = json.loads(json.dumps(value))
    if not value.get('id') or not value.get('name'):
        raise ValueError('Universe id and name are required')
    instruments = value.get('instruments', [])
    if not 2 <= len(instruments) <= 50:
        raise ValueError('Configure 2–50 instruments, including any benchmark')
    keys = [v['symbol'] for v in instruments]
    if len(set(keys)) != len(keys) or any(k != k.upper() for k in keys):
        raise ValueError('Instrument symbols must be unique uppercase identities')
    if value.get('benchmark') is not None and value['benchmark'] not in keys:
        raise ValueError('Benchmark must be a configured instrument or null')
    horizons = value.get('horizons', [5, 20, 60])
    if not horizons or any(type(h) is not int or not 1 <= h <= 365 for h in horizons):
        raise ValueError('Horizons must be positive session counts, up to 365')
    value['horizons'] = sorted(set(horizons))
    value.setdefault('primary_horizon', value['horizons'][0])
    if value['primary_horizon'] not in horizons:
        raise ValueError('Primary horizon must be one of the configured horizons')
    value.setdefault('lookback_days', 180)
    if type(value['lookback_days']) is not int or not 1 <= value['lookback_days'] <= 365:
        raise ValueError('Lookback must be 1–365 calendar days')
    correlation_window=value.get('correlation_window',20)
    if type(correlation_window) is not int or not 5 <= correlation_window <= 365:
        raise ValueError('Correlation window must be 5–365 completed sessions')
    if value.get('candle_reconstruction') not in [None,COINBASE_RECONSTRUCTION]:
        raise ValueError('Unknown candle reconstruction policy')
    conversions=value.get('conversions',[])
    if conversions and not value.get('analytical_currency'):
        raise ValueError('Currency conversion requires an explicit analytical_currency')
    if len({v['symbol'] for v in instruments+conversions})!=len(instruments+conversions):
        raise ValueError('Conversion identities must be unique and separate from members')
    groups = set()
    for instrument in instruments+conversions:
        metadata = instrument.get('metadata', {})
        for field in ['asset_class', 'quote_currency', 'price_basis', 'calendar']:
            if not metadata.get(field):
                raise ValueError(f'{instrument["symbol"]}: metadata.{field} is required')
        kind = metadata['asset_class']
        if kind not in ['crypto', 'equity']:
            raise ValueError('Supported asset classes are crypto and equity')
        if (kind == 'crypto' and instrument['provider'] not in ['binance', 'coinbase']) or (kind == 'equity' and instrument['provider'] != 'yahoo'):
            raise ValueError('Use binance/coinbase for crypto, yahoo for equity')
        if kind == 'crypto' and (metadata['calendar'] != '24/7-UTC' or metadata['price_basis'] != 'raw'):
            raise ValueError('Crypto uses UTC daily sessions and raw prices')
        if kind == 'equity' and not value.get('schedule'):
            raise ValueError('Equities require an explicit session schedule')
        groups.add((kind, metadata['calendar'], metadata['price_basis']))
        AssetSpec(instrument['symbol'], instrument['provider'], instrument['market'], metadata=metadata)
    if len(groups) != 1:
        raise ValueError('A comparison universe must share asset class, calendar and price basis')
    target=value.get('analytical_currency',instruments[0]['metadata']['quote_currency'])
    for currency in {v['metadata']['quote_currency'] for v in instruments}:
        if currency!=target:
            matches=[v for v in conversions if v.get('from_currency')==currency and v['metadata']['quote_currency']==target and v['metadata'].get('base_asset')==currency]
            if len(matches)!=1:
                raise ValueError(f'Currency conversion unavailable: configure one explicit {currency}/{target} conversion series')
    if any(v.get('from_currency')==target or v['metadata']['quote_currency']!=target for v in conversions):
        raise ValueError('Conversion must quote the analytical currency directly; no implicit inversion')
    weights = value.get('weights')
    if weights is not None:
        if set(weights) != set(keys) or any(type(w) not in [int, float] or not np.isfinite(w) or w < 0 for w in weights.values()) or not np.isclose(sum(weights.values()), 1):
            raise ValueError('Optional nonnegative weights must cover every member and sum to 1')
    return value


def read_schedule(universe, base, cutoff):
    start = cutoff.normalize() - pd.Timedelta(days=universe['lookback_days'])
    if universe['instruments'][0]['metadata']['asset_class'] == 'crypto':
        opens = pd.date_range(start, cutoff.ceil('D'), freq='h', inclusive='left')
        bars = pd.DataFrame({'close_utc': opens + pd.Timedelta(hours=1),
                             'session': opens.strftime('%Y-%m-%d')}, index=opens)
        return bars, {'calendar': '24/7-UTC', 'source': 'UTC arithmetic', 'interval': '1h',
                      'coverage_start_utc': start, 'coverage_end_utc': cutoff.ceil('D'), 'bars': bars}
    definition = universe['schedule']
    path = (Path(base) / definition['file']).resolve()
    bars = pd.read_csv(path)
    bars.index = pd.DatetimeIndex([utc_timestamp(v) for v in bars.pop('open_utc')])
    bars['close_utc'] = pd.DatetimeIndex([utc_timestamp(v) for v in bars['close_utc']])
    if 'session' not in bars or not bars.index.is_unique or not bars.index.is_monotonic_increasing:
        raise ValueError('Schedule requires ordered unique opens, close_utc and session labels')
    if not (bars.close_utc > bars.index).all() or not (bars.close_utc <= bars.index + pd.Timedelta(hours=1)).all():
        raise ValueError('Hourly schedule bounds must include actual shortened final bars')
    # Each session occupies one contiguous ordered group; labels are dates.
    labels = bars.session.astype(str)
    if not labels.equals(labels.sort_values(ignore_index=True).set_axis(labels.index)):
        raise ValueError('Session groups must be chronologically ordered')
    for label in labels.unique():
        pd.Timestamp(label)
    calendar = universe['instruments'][0]['metadata']['calendar']
    schedule = {'calendar': calendar, 'source': definition['source'], 'interval': '1h',
                'coverage_start_utc': utc_timestamp(definition['coverage_start_utc']),
                'coverage_end_utc': utc_timestamp(definition['coverage_end_utc']), 'bars': bars}
    if not schedule['coverage_start_utc'] <= cutoff <= schedule['coverage_end_utc']:
        raise ValueError('Calendar coverage exceeded: the explicit schedule must cover the requested cutoff, including holidays/closures')
    if start < schedule['coverage_start_utc'] and universe.get('calendar_coverage_policy')=='require_requested_window':
        raise ValueError(f'Calendar coverage exceeded: requested lookback starts {start.isoformat()}, calendar starts {schedule["coverage_start_utc"].isoformat()}')
    if not definition['source'] or (bars.index < schedule['coverage_start_utc']).any() or (bars.close_utc > schedule['coverage_end_utc']).any():
        raise ValueError('Schedule needs provenance and all bars within its declared coverage')
    # Validate the authoritative file first, then select the requested window.
    # A reusable full-year calendar must not expand a rolling lookback to January.
    window_start = max(start, schedule['coverage_start_utc'])
    bars = bars.loc[bars.index >= window_start].copy()
    if bars.empty:
        raise ValueError('No scheduled bars in the requested lookback')
    schedule.update(coverage_start_utc=window_start, bars=bars)
    return bars, schedule


COINBASE_RECONSTRUCTION = 'coinbase-isolated-hour-linear-ohlc-v1'


def reconstruct_coinbase_frame(frame, entry, cutoff, policy):
    """Estimate isolated internal hourly gaps only; never invent trading volume."""
    if policy != COINBASE_RECONSTRUCTION or entry['provider'] != 'coinbase' or frame.empty:
        return frame, []
    step=pd.Timedelta(hours=1);original=frame.copy();evidence=[]
    missing=pd.date_range(original.index.min(),original.index.max(),freq='h').difference(original.index)
    for stamp in missing:
        left,right=stamp-step,stamp+step
        if left not in original.index or right not in original.index or right+step>utc_timestamp(cutoff):continue
        if left.normalize()!=stamp.normalize() or right.normalize()!=stamp.normalize():continue
        prices=original.loc[[left,right],['open','high','low','close']]
        if not np.isfinite(prices.to_numpy(dtype=float)).all() or not (prices>0).all().all():continue
        values=prices.mean()
        frame=frame.copy();frame.loc[stamp,['open','high','low','close']]=values
        evidence.append({'timestamp_utc':stamp.isoformat(),'left_utc':left.isoformat(),'right_utc':right.isoformat(),
            'method':COINBASE_RECONSTRUCTION,'estimated_ohlc':plain(values.to_dict()),'volume':None,
            'label':'Missing Coinbase candle: '+stamp.strftime('%d %b, %H:%M UTC')+' Reconstructed'})
    if evidence:
        # Analytics use OHLC only. Real provider volumes remain in raw inputs;
        # omit volume from this analytical series rather than fabricate it.
        frame=frame.sort_index().drop(columns=['volume'],errors='ignore')
    return frame,evidence


def load_data(universe, base, cutoff, *, live=False, cancel=None, sources=None):
    """One explicit acquisition; no timers, threads, stores or provider fallbacks."""
    universe = validate_universe(universe)
    cutoff = utc_timestamp(cutoff)
    bars, schedule = read_schedule(universe, base, cutoff)
    entries=universe['instruments']+universe.get('conversions',[])
    registry = {v['symbol']: AssetSpec(v['symbol'], v['provider'], v['market'], metadata=v['metadata']) for v in entries}
    histories, statuses, metadata, inputs = {}, {}, {}, {}
    for entry in entries:
        if cancel is not None and cancel.is_set():
            raise RuntimeError('Acquisition cancelled')
        symbol = entry['symbol']
        spec = registry[symbol]
        retrieved = pd.Timestamp(datetime.now(timezone.utc))
        provenance = {'mode': 'LIVE_ROLLING' if live else 'OFFLINE_RECONSTRUCTION', 'provider_final': None,
                      'historical_availability': None, 'retrieved_at_utc': retrieved.isoformat()}
        try:
            if sources is not None:
                series = sources[symbol]
                raw = series.frame
                provenance['source'] = 'injected deterministic CandleSeries'
                actual_metadata = dict(series.frame.attrs.get('market_metadata', {}))
            elif not live:
                path = (Path(base) / entry['csv']).resolve()
                raw = pd.read_csv(path)
                raw.index = pd.DatetimeIndex([utc_timestamp(v) for v in raw.pop('open_utc')])
                provenance.update(source=str(path), file_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
                actual_metadata = {}
            else:
                if spec.metadata['price_basis'] != 'raw':
                    raise ValueError('Current live backends provide raw prices only, not adjusted or total returns')
                if spec.provider == 'binance':
                    from hdw_market_data.live import BinanceCandleSource
                    source = BinanceCandleSource(asset_registry=registry, request_timeout=8, retries=1)
                    try:
                        series = source.load(symbol, interval='1h', start_utc=bars.index[0], as_of_utc=cutoff)
                    finally:
                        source.client.session.close()
                elif spec.provider == 'coinbase':
                    from hdw_market_data import HdwCoinbaseCandleSource
                    series = HdwCoinbaseCandleSource(asset_registry=registry, max_attempts=1).load(
                        symbol, interval='1h', start_utc=bars.index[0], as_of_utc=cutoff)
                else:
                    from hdw_market_data import YahooStockSource
                    from hdw_stock_data import YahooStockLoader
                    from hdw_stock_data.yahoo_client import YahooClient
                    client = YahooClient(timeout=8, max_retries=1)
                    try:
                        series = YahooStockSource(asset_registry=registry, loader=YahooStockLoader(client)).load(
                            symbol, days=universe['lookback_days'])
                    finally:
                        client.session.close()
                raw = series.frame
                actual_metadata = dict(raw.attrs.get('market_metadata', {}))
                provenance['source'] = actual_metadata
            upstream_status = raw.attrs.get('data_status')
            if hasattr(upstream_status,'status'):
                provenance['upstream_status'] = plain(asdict(upstream_status))
                if upstream_status.status in ['ERROR','MISSING','INVALID_DATA']:
                    raise ValueError(f'Instrument unavailable on selected provider {spec.provider}/{spec.market}: {upstream_status.error or upstream_status.status}')
            if raw.empty:
                raise ValueError(f'Instrument unavailable on selected provider {spec.provider}/{spec.market}: no observations returned')
            if not isinstance(raw.index, pd.DatetimeIndex) or raw.index.tz is None or raw.index.hasnans or not raw.index.is_unique or not raw.index.is_monotonic_increasing:
                raise ValueError('Input timestamps must be aware, ordered and unique; no repair is performed')
            if not {'open', 'high', 'low', 'close', 'volume'} <= set(raw.columns) or not raw.columns.is_unique:
                raise ValueError('Input requires unique OHLCV columns')
            prices = raw[['open', 'high', 'low', 'close']].apply(pd.to_numeric, errors='coerce')
            if not np.isfinite(prices.to_numpy()).all() or not (prices > 0).all().all():
                raise ValueError('Prices must be finite and positive')
            if (prices.high < prices.max(axis=1)).any() or (prices.low > prices.min(axis=1)).any():
                raise ValueError('Malformed OHLC bounds')
            raw = raw.copy()
            raw[['open', 'high', 'low', 'close']] = prices
            if live and len(raw) and raw.index.max() > pd.Timestamp(datetime.now(timezone.utc)):
                raise ValueError('Provider returned future bar opens')
            currency = actual_metadata.get('trading_currency') or actual_metadata.get('quote_currency')
            if currency is not None and currency != spec.metadata['quote_currency']:
                raise ValueError('Provider currency contradicts the configured universe')
            if entry.get('from_currency') and (live or actual_metadata.get('base_asset') is not None) and actual_metadata.get('base_asset')!=entry['from_currency']:
                raise ValueError('Currency conversion unavailable: provider base asset contradicts the declared conversion currency')
            if spec.provider == 'yahoo' and live and currency is None:
                raise ValueError('Yahoo did not supply a currency; comparability is unverified')
            if actual_metadata.get('adjusted') is True and spec.metadata['price_basis'] == 'raw':
                raise ValueError('Provider price-adjustment basis contradicts configuration')
            # Preserve the normalized raw input before excluding known out-of-window/incomplete bars.
            inputs[symbol] = {'open_utc': [v.isoformat() for v in raw.index],
                              'ohlcv': plain(raw[['open', 'high', 'low', 'close', 'volume']].to_dict('list'))}
            provenance['normalized_input_sha256'] = digest(inputs[symbol])
            inside = raw.loc[(raw.index >= bars.index[0]) & (raw.index < schedule['coverage_end_utc'])]
            if spec.metadata['asset_class'] == 'equity':
                # Yahoo can append zero-volume quote/snapshot rows at the exact
                # regular-session close. They are not hourly bar opens. Preserve
                # them in raw evidence, exclude only this declared boundary case.
                closes = pd.DatetimeIndex(bars.groupby('session').close_utc.max())
                boundary = inside.index.isin(closes) & ~inside.index.isin(bars.index) & (pd.to_numeric(inside.volume,errors='coerce') == 0)
                if boundary.any():
                    provenance['excluded_zero_volume_session_close_rows'] = [t.isoformat() for t in inside.index[boundary]]
                    inside = inside.loc[~boundary]
            if not inside.index.isin(bars.index).all():
                raise ValueError('Input contains observations outside the declared session schedule')
            completed = bars.index[bars.close_utc <= cutoff]
            frame = inside.loc[inside.index.isin(completed)].copy()
            provenance['excluded_outside_window_or_incomplete_rows'] = len(raw) - len(frame)
            frame,reconstruction=reconstruct_coinbase_frame(frame,entry,cutoff,universe.get('candle_reconstruction'))
            if reconstruction:provenance['reconstruction']=reconstruction
            status = validate_candle_grid(frame, interval='1h', as_of=cutoff, provider=spec.provider,
                market_metadata={**spec.metadata, 'timestamp_meaning': 'bar_open'},
                expected_schedule=schedule if spec.metadata['asset_class'] == 'equity' else None)
            if hasattr(upstream_status,'status') and upstream_status.status in ['ERROR','MISSING','INVALID_DATA']:
                status = upstream_status
        except Exception as exc:
            from hdw_market_data.models import DataSourceStatus
            frame = pd.DataFrame(columns=['open', 'high', 'low', 'close', 'volume'], index=pd.DatetimeIndex([], tz='UTC'))
            status = DataSourceStatus(spec.provider, 'ERROR', '1h', error=str(exc))
            provenance['error'] = str(exc)
        histories[symbol] = CandleSeries(symbol, spec.market, spec.provider, '1h', frame, cutoff)
        statuses[symbol] = status
        metadata[symbol] = {**spec.metadata, 'provenance': provenance, 'status': plain(asdict(status))}
    dataset=normalize_currency(universe,ResearchDataset(cutoff,histories,statuses,metadata))
    metadata.update({s:plain(m) for s,m in dataset.metadata.items()})
    return dataset, bars, {'inputs': inputs, 'metadata': plain(metadata), 'schedule': {
        **{k: plain(v) for k, v in schedule.items() if k != 'bars'},
        'bars': [{'open_utc': t.isoformat(), 'close_utc': r.close_utc.isoformat(), 'session': r.session} for t, r in bars.iterrows()]}}


def retained_data(record):
    """Rehydrate recorded raw inputs and exact calendar without provider/file reads."""
    from hdw_market_data.models import DataSourceStatus
    u=record['universe'];cutoff=utc_timestamp(record['cutoff_utc'])
    provenance=record['provenance'];histories={};statuses={};metadata=copy.deepcopy(provenance['metadata'])
    all_frames={}
    for symbol,raw in provenance['inputs'].items():
        frame=pd.DataFrame(raw['ohlcv'],index=pd.DatetimeIndex([utc_timestamp(t) for t in raw['open_utc']]))
        if frame.empty:frame.index=pd.DatetimeIndex([],tz='UTC')
        all_frames[symbol]=frame
    schedule=pd.DataFrame(provenance['schedule']['bars'])
    schedule.index=pd.DatetimeIndex([utc_timestamp(t) for t in schedule.pop('open_utc')])
    schedule['close_utc']=pd.DatetimeIndex([utc_timestamp(t) for t in schedule.close_utc])
    completed=schedule.index[schedule.close_utc<=cutoff]
    for entry in u['instruments']+u.get('conversions',[]):
        s=entry['symbol'];m=metadata[s];status=m['status']
        frame=all_frames.get(s,pd.DataFrame(columns=['open','high','low','close','volume'],index=pd.DatetimeIndex([],tz='UTC'))).copy()
        frame=frame.loc[frame.index.isin(completed)]
        if status['status'] in ['ERROR','MISSING','INVALID_DATA']:frame=frame.iloc[:0]
        frame,reconstruction=reconstruct_coinbase_frame(frame,entry,cutoff,u.get('candle_reconstruction'))
        if reconstruction:
            metadata[s].setdefault('provenance',{})['reconstruction']=reconstruction
            status=plain(asdict(validate_candle_grid(frame,interval='1h',as_of=cutoff,provider=entry['provider'],
                market_metadata=entry['metadata'])))
            metadata[s]['status']=status
        histories[s]=CandleSeries(s,entry['market'],entry['provider'],'1h',frame,cutoff)
        # Preserve provider status and original diagnostic; no reclassification of old payloads.
        statuses[s]=DataSourceStatus(**status)
    dataset=ResearchDataset(cutoff,histories,statuses,{s:metadata[s] for s in histories})
    return (normalize_currency(u,dataset) if u.get('conversions') else dataset),schedule
