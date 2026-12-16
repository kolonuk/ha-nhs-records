"""Work out the next release version. Versions look like MAJOR.MM (for example 0.01, 0.99, 1.00).

Used by the release workflow: with no version requested, the next minor after the latest release is
used; a version can also be requested by hand, which is how a new major version is started.
"""
from __future__ import annotations

import re
import sys

PATTERN = re.compile(r"^(0|[1-9]\d*)\.(\d{2})$")


class VersionError(Exception):
    pass


def _parse(text: str) -> tuple[int, int]:
    m = PATTERN.match(text.removeprefix("v"))
    if not m:
        raise VersionError(f"{text!r} is not a version like 0.01 or 1.00 (MAJOR.MM, two-digit minor)")
    return int(m[1]), int(m[2])


def next_version(latest_tag: str | None, requested: str = "") -> str:
    latest = _parse(latest_tag) if latest_tag else None
    if requested.strip():
        major, minor = _parse(requested.strip())
        if latest and (major, minor) <= latest:
            raise VersionError(f"{major}.{minor:02d} is not newer than the latest release {latest[0]}.{latest[1]:02d}")
    elif latest is None:
        major, minor = 0, 1
    elif latest[1] >= 99:
        raise VersionError("minor version 99 reached; run the workflow with a new major version, for example 1.00")
    else:
        major, minor = latest[0], latest[1] + 1
    return f"{major}.{minor:02d}"


if __name__ == "__main__":
    try:
        print(next_version(sys.argv[1] or None, sys.argv[2] if len(sys.argv) > 2 else ""))
    except VersionError as err:
        print(f"::error::{err}", file=sys.stderr)
        sys.exit(1)
