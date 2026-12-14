"""Build, release and publish tools for the KarabinerKeyboard app.

They share the app's names (src/app_identity.py) and version
(src/versions/version.py), so the repository root must be importable. Running
`python -m` from the root does that, but the `bundle-app` script does not.
"""
import sys
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)
