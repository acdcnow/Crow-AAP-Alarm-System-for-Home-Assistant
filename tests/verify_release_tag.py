"""Fail a release build when the git tag and manifest version disagree.

The Marketplace compares the tag with `manifest.json`'s `version` and only offers an update
when the tag is newer. The `2.2.0` release showed what happens when the two drift:
the tag was moved to a fixed build without a version bump, so every install kept
the broken code and the store never offered the fix because `2.2.0` was already
installed.

This guard runs on a tag build and fails when
`custom_components/crowipmodule/manifest.json` does not carry the tagged version
(a leading `v` is accepted and ignored).

Run:  python tests/verify_release_tag.py            # uses GITHUB_REF_NAME
      python tests/verify_release_tag.py 2.4.0      # explicit tag
"""

from __future__ import annotations

import json
import os
import pathlib
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
MANIFEST = REPO / "custom_components" / "crowipmodule" / "manifest.json"


def manifest_version() -> str:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))["version"]


def normalise(tag: str) -> str:
    """Strip the `v` prefix GitHub tags commonly carry."""
    return tag.strip().lstrip("vV")


def main(argv: list[str]) -> int:
    tag = argv[1] if len(argv) > 1 else os.environ.get("GITHUB_REF_NAME", "")
    if not tag:
        print("No tag to check (set GITHUB_REF_NAME or pass the tag as an argument).")
        return 0

    version = manifest_version()
    print(f"tag={tag!r} manifest.version={version!r}")
    if normalise(tag) != version:
        print(
            "FAIL: the tag does not match manifest.version. The Marketplace compares the tag "
            "against manifest.version, so this build would never be offered as an "
            "update to installations that already run it.",
            file=sys.stderr,
        )
        return 1
    print("OK: the tag matches manifest.version.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
