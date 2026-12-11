#!/usr/bin/env python3
"""Reorder the GitHub Releases listing into descending build-number order.

GitHub sorts the Releases page by each release's ``created_at`` (the committer
date of the commit its tag points at), newest first. The mirror creates each
release against whatever ``main`` HEAD is current when it runs, so builds that
are backfilled in a later run get a newer ``created_at`` and float above newer
builds that were mirrored earlier. This is purely a sort-key problem: the
release assets, notes, download counts and published dates are all correct.

This script fixes the order without deleting or recreating anything. For every
release it points the git tag at an *anchor commit* whose committer date is a
strict function of the build number (base epoch + build * STEP seconds), so
``created_at`` increases monotonically with the build number and the listing is
always in descending build order -- independent of when a build was mirrored.

GitHub only re-derives a release's ``created_at`` from its tag's commit when the
release's ``target_commitish`` is a commit SHA. The mirror creates releases with
``target_commitish`` set to the ``main`` branch, so the script does two things
per release: it moves the tag to the anchor commit (a git push) and sets the
release's ``target_commitish`` to that same anchor SHA (``gh release edit``),
which triggers the ``created_at`` recompute.

Run it once after each backfill. It is idempotent: anchor commits are fully
deterministic, so re-running only moves the tags that are not already correct.

Nothing is downloaded; only tag refs are moved (asset bytes, release bodies,
published_at and download counts are untouched). ``make_latest`` flags are not
changed; because the highest build gets the newest anchor date, the newest
build remains the computed "Latest" release.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys

REPO = os.environ.get("GITHUB_REPOSITORY", "LOVECHEN/surge-release")
TAG_RE = re.compile(r"^surge-(\d{8})-(?:rls|beta)-v")

# Anchor date = BASE_EPOCH + build_number * STEP_SECONDS (UTC).
# BASE_EPOCH is 2000-01-01T00:00:00Z; these dates are a hidden sort key only
# (the Releases UI shows published_at, not created_at), so their absolute value
# does not matter -- only that they rise strictly with the build number.
BASE_EPOCH = 946_684_800
STEP_SECONDS = 60

# Fixed identity so anchor commits are byte-for-byte reproducible across runs.
ANCHOR_NAME = "surge-release-sort"
ANCHOR_EMAIL = "noreply@users.noreply.github.com"

# Anchor commits reuse one pinned tree (the repo's tree at the time this script
# was written) so their SHAs never change when ``main`` later gains commits --
# the script stays idempotent forever. The tree object is kept alive by the
# anchor commits that reference it. "HEAD" falls back to the current tree.
ANCHOR_TREE = os.environ.get(
    "SURGE_ANCHOR_TREE", "dc186a85948a067d566daba0c3133333bd2bded0"
)


def list_releases() -> list[tuple[int, str, str]]:
    """Return (build_number, tag_name, target_commitish) for each surge release."""
    out = subprocess.check_output(
        ["gh", "api", "--paginate", f"repos/{REPO}/releases",
         "--jq", ".[] | [.tag_name, .target_commitish] | @tsv"],
        text=True,
    )
    builds: list[tuple[int, str, str]] = []
    for line in out.splitlines():
        if not line.strip():
            continue
        tag, _, target = line.partition("\t")
        if match := TAG_RE.match(tag):
            builds.append((int(match.group(1)), tag, target))
    return builds


def remote_tag_targets() -> dict[str, str]:
    out = subprocess.check_output(["git", "ls-remote", "--tags", "origin"], text=True)
    targets: dict[str, str] = {}
    for line in out.splitlines():
        sha, _, ref = line.partition("\t")
        if ref.startswith("refs/tags/") and not ref.endswith("^{}"):
            targets[ref[len("refs/tags/"):]] = sha
    return targets


def anchor_commit(tree: str, build: int) -> str:
    timestamp = BASE_EPOCH + build * STEP_SECONDS
    date = f"{timestamp} +0000"
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": ANCHOR_NAME,
        "GIT_AUTHOR_EMAIL": ANCHOR_EMAIL,
        "GIT_AUTHOR_DATE": date,
        "GIT_COMMITTER_NAME": ANCHOR_NAME,
        "GIT_COMMITTER_EMAIL": ANCHOR_EMAIL,
        "GIT_COMMITTER_DATE": date,
    }
    sha = subprocess.check_output(
        ["git", "commit-tree", tree, "-m", f"release order anchor: build {build}"],
        text=True,
        env=env,
    ).strip()
    return sha


def main() -> int:
    dry_run = "--dry-run" in sys.argv[1:]
    tree = ANCHOR_TREE
    if tree == "HEAD":
        tree = subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], text=True).strip()
    releases = list_releases()
    if not releases:
        print("No releases found", file=sys.stderr)
        return 1
    current = remote_tag_targets()

    refspecs: list[str] = []
    retarget: list[tuple[str, str]] = []  # (tag, anchor_sha)
    for build, tag, target in sorted(releases):
        sha = anchor_commit(tree, build)
        if current.get(tag) != sha:
            refspecs.append(f"+{sha}:refs/tags/{tag}")
        if target != sha:
            retarget.append((tag, sha))
        if current.get(tag) != sha or target != sha:
            print(f"fix  {tag:<32} build {build:>8} -> {sha[:12]} (created_at {BASE_EPOCH + build * STEP_SECONDS})")

    print(f"\n{len(releases)} releases; {len(refspecs)} tag(s) to move, {len(retarget)} target(s) to retarget")
    if dry_run or (not refspecs and not retarget):
        return 0

    # 1) One atomic push for every tag that changed.
    if refspecs:
        subprocess.run(["git", "push", "origin", *refspecs], check=True)
    # 2) Point target_commitish at the anchor SHA so GitHub recomputes created_at.
    for tag, sha in retarget:
        subprocess.run(
            ["gh", "release", "edit", tag, "--repo", REPO, "--target", sha],
            check=True, stdout=subprocess.DEVNULL,
        )
    print("Done. Releases page now lists builds in descending order.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
