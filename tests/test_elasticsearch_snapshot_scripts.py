"""Run the rendered Elasticsearch snapshot scripts against a fake snapshot API"""
import io
import json
import re
import threading
import time
import types
from contextlib import contextmanager, redirect_stdout
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from tests.elasticsearch_role_render import render_scenario

SCRIPTS_HOST = ("es6-production", "10.0.2.21")
DAY_MILLIS = 24 * 3600 * 1000


def test_create_snapshot_creates_todays_and_deletes_old_ones():
    today = date.today()
    name = f"test_es_snapshot_{today.year}_{today.month}_{today.day}"
    now = time.time() * 1000
    snapshots = {
        "old": {"snapshot": "old", "state": "SUCCESS", "start_time_in_millis": now - 5 * DAY_MILLIS},
        "recent": {"snapshot": "recent", "state": "SUCCESS", "start_time_in_millis": now - DAY_MILLIS},
    }
    with fake_es(snapshots) as (url, requests):
        script = load_script("create_es_snapshot.py", url)
        assert script.main() == 0
    assert requests == [
        ("PUT", "/_snapshot/test_es_snapshot", {"type": "fs", "settings": {"location": "test_es_snapshot"}}),
        ("PUT", f"/_snapshot/test_es_snapshot/{name}", None),
        ("GET", f"/_snapshot/test_es_snapshot/{name}/_status", None),
        ("GET", "/_snapshot/test_es_snapshot/_all", None),
        ("DELETE", "/_snapshot/test_es_snapshot/old", None),
    ]


def test_create_snapshot_keeps_old_ones_if_todays_does_not_complete():
    with fake_es({}, new_snapshot_state="IN_PROGRESS") as (url, requests):
        script = load_script("create_es_snapshot.py", url)
        with patch.object(script.time, "sleep") as sleep:
            assert script.main() == 1
    assert sleep.call_count == 4
    assert not [r for r in requests if r[0] == "DELETE"]


def test_check_snapshot_status_reports_the_latest_snapshot():
    snapshots = {
        "first": {"snapshot": "first", "state": "SUCCESS", "start_time_in_millis": 1},
        "second": {"snapshot": "second", "state": "FAILED", "start_time_in_millis": 2},
    }
    with fake_es(snapshots) as (url, requests):
        script = load_script("check_snapshot_status.py", url)
        with patch("sys.argv", ["check_snapshot_status.py"]), redirect_stdout(io.StringIO()) as out:
            assert script.main() == 3
    assert out.getvalue() == "\tsecond - FAILED\n"


def load_script(name, url):
    rendered = render_scenario(SCRIPTS_HOST[0])["elasticsearch"][SCRIPTS_HOST[1]]
    source = rendered[f"/usr/local/sbin/{name}"]
    assert 'ES_URL = "http://10.0.2.21:9200"' in source
    source = re.sub(r'^ES_URL = .*$', f'ES_URL = "{url}"', source, flags=re.M)
    module = types.ModuleType(name)
    exec(compile(source, name, "exec"), module.__dict__)
    return module


@contextmanager
def fake_es(snapshots, new_snapshot_state="SUCCESS"):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def _handle(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length)) if length else None
            requests.append((self.command, self.path, body))
            parts = self.path.strip("/").split("/")
            if self.command == "GET" and parts[-1] == "_all":
                response = {"snapshots": list(snapshots.values())}
            elif self.command == "GET" and parts[-1] == "_status":
                response = {"snapshots": [{"snapshot": parts[-2], "state": new_snapshot_state}]}
            else:
                response = {"acknowledged": True}
            data = json.dumps(response).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_PUT = do_DELETE = _handle

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", requests
    finally:
        server.shutdown()
        server.server_close()
