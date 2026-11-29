import atexit
import contextlib
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "short-video" / "scripts"
sys.path.insert(0, str(SCRIPTS))
_dirs = []


def mkdtemp(prefix="sv-"):
    d = tempfile.mkdtemp(prefix=prefix)
    _dirs.append(d)
    return d


atexit.register(lambda: [shutil.rmtree(d, ignore_errors=True) for d in _dirs])


def run(main, args):
    """Run a script's main(); return (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main([str(a) for a in args])
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


def run_json(main, args):
    code, out, err = run(main, list(args) + ["--json"])
    assert code == 0, (code, err)
    return json.loads(out)
