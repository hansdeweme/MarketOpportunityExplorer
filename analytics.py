"""Explorer adapter; all generic formulas live in installed hdw_market_data."""
import hashlib
from pathlib import Path
from hdw_market_data.analytics import CALCULATION_VERSION, keltner_evidence, session_context
from hdw_market_data.analytics import calculate as _calculate, rolling_rankings as _rolling

def _context(universe):
    return {'candle_reconstruction':universe.get('candle_reconstruction'),'explorer_data_source_sha256':hashlib.sha256(Path(__file__).with_name('data.py').read_bytes()).hexdigest()}

def calculate(universe,dataset,bars,previous=None):
    return _calculate(universe,dataset,bars,previous,supporting_evidence=keltner_evidence(universe,dataset,bars),implementation_context=_context(universe))

def rolling_rankings(universe,dataset,bars,**settings):
    return _rolling(universe,dataset,bars,implementation_context=_context(universe),**settings)
