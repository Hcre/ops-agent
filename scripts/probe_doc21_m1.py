#!/usr/bin/env python3
"""Emit the DOC-21 M1-P2 capability report as canonical JSON."""

from __future__ import annotations

import argparse
import json

from sandbox.probe import probe_capabilities


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--e2e",
        action="store_true",
        help="request E2E mode; M1-P2 fails closed because runtime E2E belongs to M1-P4",
    )
    args = parser.parse_args()
    report = probe_capabilities(None, e2e=args.e2e)
    print(json.dumps(report.to_dict(), sort_keys=True, separators=(",", ":")))
    return 0 if report.ready else 2


if __name__ == "__main__":
    raise SystemExit(main())
