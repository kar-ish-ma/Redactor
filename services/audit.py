"""Structured audit log: one JSON object per line, one line per redaction run.

Records hold metadata only. Never add document content, matched values, detected text or the
uploaded filename here (AUDIT.md C8): only fixed field names and numbers/booleans/enums go in.
Destination: the file named by REDACTOR_AUDIT_LOG, or stderr when it is unset."""
import json
import os
import sys
import time
from datetime import datetime, timezone


class Stages:
    """Collects per-stage durations in milliseconds."""

    def __init__(self):
        self.ms = {}
        self._name, self._start = None, None

    def start(self, name):
        self.stop()
        self._name, self._start = name, time.perf_counter()

    def stop(self):
        if self._name:
            self.ms[self._name] = round((time.perf_counter() - self._start) * 1000, 1)
            self._name = None


def emit(run_id, ext, size, options, counts, stages, success, error_id=None):
    record = {
        'run_id': run_id,
        'timestamp': datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z'),
        'file_extension': ext,
        'file_size_bytes': size,
        'options': sorted(options),
        'detection_counts': {k: int(v) for k, v in (counts or {}).items()},
        'stage_durations_ms': stages.ms,
        'success': success,
        'error_id': error_id,
    }
    line = json.dumps(record, separators=(',', ':')) + '\n'
    try:
        path = os.environ.get('REDACTOR_AUDIT_LOG')
        if path:
            with open(path, 'a', encoding='utf-8') as f:
                f.write(line)
        else:
            sys.stderr.write(line)
            sys.stderr.flush()
    except OSError:
        pass  # auditing must never break a redaction run
