#!/usr/bin/python3
# Ansible managed, do not edit directly
"""Take today's snapshot of the prodtestes cluster, then delete old ones"""
import json
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone

ES_URL = "http://10.0.2.21:9200"
REPOSITORY = "test_es_snapshot"
RETENTION_DAYS = 3
STATUS_CHECKS = 4
STATUS_CHECK_INTERVAL = 300


def request(method, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(
        ES_URL + path, data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=3600) as response:
        return json.load(response)


def snapshot_name(day):
    return f"{REPOSITORY}_{day.year}_{day.month}_{day.day}"


def create_snapshot_repo():
    request("PUT", f"/_snapshot/{REPOSITORY}", {"type": "fs", "settings": {"location": REPOSITORY}})


def create_snapshot(name):
    request("PUT", f"/_snapshot/{REPOSITORY}/{name}")


def snapshot_state(name):
    status = request("GET", f"/_snapshot/{REPOSITORY}/{name}/_status")
    return status["snapshots"][0]["state"]


def delete_old_snapshots():
    cutoff = datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)
    cutoff_millis = cutoff.timestamp() * 1000
    snapshots = request("GET", f"/_snapshot/{REPOSITORY}/_all")["snapshots"]
    for snapshot in snapshots:
        if snapshot["start_time_in_millis"] < cutoff_millis:
            request("DELETE", f"/_snapshot/{REPOSITORY}/{snapshot['snapshot']}")


def main():
    create_snapshot_repo()
    name = snapshot_name(date.today())
    create_snapshot(name)
    for _ in range(STATUS_CHECKS):
        if snapshot_state(name) == "SUCCESS":
            delete_old_snapshots()
            return 0
        time.sleep(STATUS_CHECK_INTERVAL)
    print("Old snapshots not deleted, because the current snapshot did not complete.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
