"""Opt-in accelerator for unmodified CPython JSON defaults."""
import json

enabled = False
dumps = json.dumps
try:
    from psyco._psyco import cpu_features
    from _sparse import bind, quote
    from _json import encode_basestring_ascii
except ImportError:
    pass
else:
    features = cpu_features(4096)
    enabled = (features['byte_sum'] in ('avx2', 'avx512bw')
               and 'avx2' in features['features'])
    if enabled:
        dumps = bind((json.dumps, features['byte_sum'] == 'avx512bw',
                      encode_basestring_ascii))
