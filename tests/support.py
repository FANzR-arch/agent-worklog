"""Synthetic-only fixtures and a frozen clock for legacy output snapshots."""
import contextlib
import importlib.util
import os
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_HOME = ROOT / "tests" / "fixtures" / "home"

class FrozenDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        value = cls(2026, 11, 8, 12, tzinfo=timezone(timedelta(hours=8)))
        return value.astimezone(tz) if tz else value.replace(tzinfo=None)

def collector():
    with patch.dict(os.environ, {"AGENT_WORKLOG_HOME": str(FIXTURE_HOME)}):
        spec = importlib.util.spec_from_file_location("collect_agent_logs", ROOT / "scripts/collect_agent_logs.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

def legacy_outputs(out, granularity):
    module = collector()
    module.datetime = FrozenDateTime
    args = ["collect_agent_logs.py", "--granularity", granularity, "--since", "30", "--out", str(out), "--csv"]
    with open(os.devnull, "w") as sink, patch.object(sys, "argv", args), patch.dict(os.environ, {"AGENT_WORKLOG_HOME": str(FIXTURE_HOME)}), contextlib.redirect_stdout(sink):
        module.main()
