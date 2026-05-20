"""
creator_pool.py

This module loads the auto-generated creator pool data from the
`templates/influencer_funnel/creator_pool.py` file so the app imports a real
CREATORS list instead of the placeholder stub.
"""

from __future__ import annotations

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

_data_path = Path(__file__).resolve().parent / 'templates' / 'influencer_funnel' / 'creator_pool.py'
_spec = spec_from_file_location('influencer_funnel._creator_pool_data', _data_path)
if _spec is None or _spec.loader is None:
    raise ImportError(f'Could not load creator pool data from {_data_path}')

_module = module_from_spec(_spec)
_spec.loader.exec_module(_module)

CREATORS = getattr(_module, 'CREATORS', [])
CREATOR_BY_ID = getattr(_module, 'CREATOR_BY_ID', {})

if not CREATORS or not CREATOR_BY_ID:
    raise ImportError(f'Creator pool data is empty or incomplete in {_data_path}')
