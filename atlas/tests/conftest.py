"""Every test works in its own temporary data folder, never in the tester's real projects.

ATLAS_DATA must be set before core.py is imported (it reads it once), and pytest loads this file before any test module.
"""
import atexit
import os
import shutil
import tempfile

_TMP = tempfile.mkdtemp(prefix="atlas-test-data-")
os.environ["ATLAS_DATA"] = _TMP
atexit.register(shutil.rmtree, _TMP, ignore_errors=True)
