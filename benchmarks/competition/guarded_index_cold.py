import sys
import time
from types import ModuleType

sys.modules.setdefault('pyperf', ModuleType('pyperf'))

from richards_source import Task, taskWorkArea

mode = sys.argv[1]
now = time.perf_counter_ns
token = object()
taskWorkArea.taskTab[-1] = token
before_import = now()
if mode == "psyco":
    import psyco
    after_import = now()
    dis_before = "dis" in sys.modules
    before = psyco._psyco.native_stats()[1]
    target = psyco.proxy(Task.findtcb)
else:
    after_import = now()
    target = Task.findtcb
    dis_before = "dis" in sys.modules
first_start = now()
found = target(None, -1)
first_end = now()
assert found is token
loaded_dis = "dis" in sys.modules
import json

print(json.dumps({
    "import_psyco_ns": after_import - before_import if mode == "psyco" else None,
    "first_result_including_setup_ns": first_end - after_import,
    "first_call_ns": first_end - first_start,
    "dis_loaded_before_target_setup": dis_before,
    "loaded_dis": loaded_dis,
    "native_calls": psyco._psyco.native_stats()[1] - before if mode == "psyco" else None,
}))
