#!/usr/bin/python3
# Ansible managed, do not edit directly
"""Print the state of the prodtestes cluster's latest snapshot

The exit code is 0 for SUCCESS, 1 for IN_PROGRESS, 2 for PARTIAL, 3 for FAILED
and 4 for any other state.
"""
import argparse
import json
import sys
import urllib.request

ES_URL = "http://10.0.2.21:9200"
REPOSITORY = "test_es_snapshot"
EXIT_CODES = {
    "SUCCESS": 0,
    "IN_PROGRESS": 1,
    "PARTIAL": 2,
    "FAILED": 3,
}


def get_snapshots():
    url = f"{ES_URL}/_snapshot/{REPOSITORY}/_all"
    with urllib.request.urlopen(url, timeout=3600) as response:
        snapshots = json.load(response)["snapshots"]
    return sorted(snapshots, key=lambda s: s["start_time_in_millis"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", help="show the state of all snapshots", action="store_true")
    args = parser.parse_args()

    snapshots = get_snapshots()
    if not snapshots:
        print("No snapshots")
        return 4
    for snapshot in snapshots if args.all else snapshots[-1:]:
        print(f"\t{snapshot['snapshot']} - {snapshot['state']}")
    if args.all:
        return 0
    return EXIT_CODES.get(snapshots[-1]["state"], 4)


if __name__ == "__main__":
    sys.exit(main())
