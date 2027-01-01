"""Overlapping DTCC refreshes must not truncate observations before the active window."""
import importlib.util
from copy import deepcopy
from pathlib import Path
spec = importlib.util.spec_from_file_location('refresh', Path(__file__).with_name('refresh-dtcc.py'))
refresh = importlib.util.module_from_spec(spec)
spec.loader.exec_module(refresh)

def series(entity, *days):
    return {'entityId': entity, 'rows': [{'asOf': day} for day in days]}

prior = {'from':'2026-09-21','series':[series('AVGO','2026-09-21','2026-09-22'),series('META','2026-09-21')]}
fresh = {'from':'2026-09-22','series':[series('AVGO','2026-09-23')]}
merged = deepcopy(fresh)
refresh.preserve_history(merged,prior)
assert merged['historyFrom']=='2026-09-21'
assert merged['series']==[series('AVGO','2026-09-21','2026-09-23'),series('META','2026-09-21')]
retry = deepcopy(fresh)
refresh.preserve_history(retry,merged)
assert retry == merged
refresh.preserve_history(retry,merged)
assert retry == merged
print('PASS: archive retained across repeated DTCC refreshes, corrected window replaced.')
