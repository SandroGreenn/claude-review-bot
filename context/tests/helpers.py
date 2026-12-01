import io
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "plugins" / "org-review" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import orgreview_lib as lib  # noqa: E402


class FakeResponse:
    def __init__(self, data, headers=None):
        self._raw = json.dumps(data).encode()
        self.headers = headers or {}

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeHttp:
    """Roteia (método, trecho da URL) -> resposta. Guarda todas as chamadas."""

    def __init__(self):
        self.routes = []
        self.calls = []

    def add(self, method, url_part, response=None, status=200, once=False):
        self.routes.append({"method": method, "part": url_part, "response": response, "status": status,
                            "once": once})

    def __call__(self, req, timeout=None):
        body = json.loads(req.data.decode()) if req.data else None
        self.calls.append({"method": req.get_method(), "url": req.full_url, "body": body,
                           "headers": dict(req.header_items())})
        for route in self.routes:
            if route["method"] == req.get_method() and route["part"] in req.full_url:
                if route["once"]:
                    self.routes.remove(route)
                if route["status"] >= 400:
                    raise urllib.error.HTTPError(req.full_url, route["status"], "erro", {},
                                                 io.BytesIO(json.dumps(route["response"] or {}).encode()))
                return FakeResponse(route["response"])
        raise urllib.error.URLError(f"sem rota para {req.get_method()} {req.full_url}")

    def find(self, method, part):
        return [c for c in self.calls if c["method"] == method and part in c["url"]]


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def write(cwd, path, text):
    target = Path(cwd) / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)


def commit(cwd, message):
    git(cwd, "add", "-A")
    git(cwd, "commit", "-q", "-m", message)
    return git(cwd, "rev-parse", "HEAD")


def make_repo(base_branch="main"):
    """Repo temporário com origin/<base> e uma branch de feature com um arquivo de produção."""
    tmp = tempfile.mkdtemp()
    env_setup = [("user.email", "t@example.com"), ("user.name", "t")]
    git(tmp, "init", "-q", "-b", base_branch)
    for key, value in env_setup:
        git(tmp, "config", key, value)
    write(tmp, "README.md", "base\n")
    base = commit(tmp, "base")
    git(tmp, "update-ref", f"refs/remotes/origin/{base_branch}", base)
    git(tmp, "checkout", "-q", "-b", "feature")
    write(tmp, "src/fee.py", "".join(f"line {i}\n" for i in range(1, 21)))
    write(tmp, "tests/test_fee.py", "def test(): pass\n")
    head = commit(tmp, "feature")
    return tmp, base, head


def clean_env():
    for key in ("GH_TOKEN", "GITHUB_TOKEN", "HUB_URL", "HUB_TOKEN", "CLICKUP_TOKEN", "GITHUB_OUTPUT",
                "STRUCTURED_OUTPUT"):
        os.environ.pop(key, None)
