"""Every test works in its own temporary data folder, never in the tester's real projects.

ATLAS_DATA must be set before core.py is imported (it reads it once), and pytest loads this file before any test module.
"""
import atexit
import os
import shutil
import sys
import tempfile

import pytest

_TMP = tempfile.mkdtemp(prefix="atlas-test-data-")
os.environ["ATLAS_DATA"] = _TMP
atexit.register(shutil.rmtree, _TMP, ignore_errors=True)


@pytest.fixture(autouse=True)
def _never_the_real_env(monkeypatch):
    """A login a test saves stays in this process. The tester's real .env is never written (a test that wants a file points core.REPO at its own folder)."""
    import core
    real_write, real_repo = core.write_env, core.REPO

    def write(pairs):
        if core.REPO != real_repo:
            return real_write(pairs)
        for key, value in pairs.items():
            monkeypatch.setenv(key, str(value))

    monkeypatch.setattr(core, "write_env", write)
    studio = sys.modules.get("studio")
    if studio is not None:
        monkeypatch.setattr(studio, "core_write_env", write)
