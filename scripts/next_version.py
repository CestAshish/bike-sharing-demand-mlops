"""Compute the next semantic version tag for a release.

Minor bump by default; the merged pull request's labels can ask for a
``major`` or ``patch`` bump instead. Used by .github/workflows/release.yml.

    python -m scripts.next_version --last v1.0.0 --labels "patch,docs"
    v1.0.1
"""
from __future__ import annotations

import argparse
import re

TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
FIRST_VERSION = "v1.0.0"


def next_version(last_tag: str | None, labels: list[str] = ()) -> str:
    if not last_tag:
        return FIRST_VERSION
    match = TAG.match(last_tag.strip())
    if not match:
        raise ValueError(f"Not a vMAJOR.MINOR.PATCH tag: {last_tag!r}")
    major, minor, patch = map(int, match.groups())
    names = {label.strip().lower() for label in labels}
    if "major" in names:
        return f"v{major + 1}.0.0"
    if "patch" in names:
        return f"v{major}.{minor}.{patch + 1}"
    return f"v{major}.{minor + 1}.0"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--last", default="", help="latest v* tag, if any")
    parser.add_argument("--labels", default="",
                        help="comma-separated pull request labels")
    args = parser.parse_args()
    print(next_version(args.last, [x for x in args.labels.split(",") if x]))
