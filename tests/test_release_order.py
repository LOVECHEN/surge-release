import unittest
from unittest.mock import patch

from scripts.mirror import create_order_anchor, order_timestamp, repair_release_order


REPO = "owner/mirror"
BETA = "surge-00013110-beta-v6.13.1"
PARENT = {"sha": "previous", "tree": "original-tree", "date": "2026-12-13T18:36:23Z"}


class ReleaseOrderTests(unittest.TestCase):
    def test_adjacent_builds_are_in_distinct_utc_days(self):
        self.assertEqual(order_timestamp(13100), "2005-11-13T00:00:00Z")
        self.assertEqual(order_timestamp(13101), "2005-11-14T00:00:00Z")
        self.assertGreater(order_timestamp(13110), order_timestamp(13100))

    @patch("scripts.mirror.github_api", return_value={"sha": "anchor"})
    def test_anchor_reuses_original_tree_and_descends_from_previous_commit(self, api):
        self.assertEqual(create_order_anchor(REPO, 13110, PARENT), "anchor")
        args = api.call_args.args
        self.assertIn("tree=original-tree", args)
        self.assertIn("parents[]=previous", args)
        self.assertIn("author[date]=2005-11-23T00:00:00Z", args)
        self.assertIn("committer[date]=2005-11-23T00:00:00Z", args)

    @patch("scripts.mirror.github_api")
    @patch("scripts.mirror.list_releases")
    def test_repair_dry_run_skips_correct_dates_drafts_and_other_tags(self, releases, api):
        releases.return_value = [
            {"tag_name": BETA, "created_at": PARENT["date"]},
            {"tag_name": "surge-00013100-rls-v6.13.0", "created_at": order_timestamp(13100)},
            {"tag_name": "surge-00013120-beta-v6.13.1", "draft": True},
            {"tag_name": "other-project"},
        ]
        self.assertEqual(repair_release_order(REPO, dry_run=True), 1)
        api.assert_not_called()

    @patch("scripts.mirror.subprocess.run")
    @patch("scripts.mirror.create_order_anchor", return_value="anchor")
    @patch("scripts.mirror.release_commit", return_value=PARENT)
    @patch("scripts.mirror.github_api")
    @patch("scripts.mirror.list_releases")
    def test_repair_fast_forwards_tag_and_only_edits_release_target(self, releases, api, commit, anchor, run):
        releases.return_value = [{"tag_name": BETA, "created_at": PARENT["date"]}]
        api.return_value = {"object": {"sha": "previous", "type": "commit"}}
        self.assertEqual(repair_release_order(REPO, dry_run=False), 1)
        commit.assert_called_once_with(REPO, "previous")
        anchor.assert_called_once_with(REPO, 13110, PARENT)
        api.assert_called_with(f"repos/{REPO}/git/refs/tags/{BETA}", "-X", "PATCH",
                               "-f", "sha=anchor", "-F", "force=false")
        self.assertEqual(run.call_args.args[0], ["gh", "release", "edit", BETA, "--repo", REPO, "--target", "anchor"])
