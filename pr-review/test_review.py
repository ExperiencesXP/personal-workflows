import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import review as r

REPO = "yapfast/yapfast"
HEAD = "a" * 40
BASE = "b" * 40
OTHER = "c" * 40
ENV = {
    "REVIEW_REPOS": json.dumps({REPO: "post"}),
    "HUB_REPO": "ExperiencesXP/private-review",
    "HUB_TOKEN": "only-hub",
    "INBOX_ISSUE": "1",
    "REVIEW_APP_BOT": "review-app[bot]",
    "NEURALWATT_API_KEY": "only-model",
    "REVIEW_REQUEST_USD": "0.05",
}
BOX = "repos/ExperiencesXP/private-review/issues/1/comments"


def pr(head=HEAD, draft=False):
    return {"number": 7, "state": "open", "draft": draft, "user": {"id": r.OWNER},
            "head": {"sha": head}, "base": {"sha": BASE}}


def cmd(n, body, who=r.OWNER):
    return {"id": n, "body": body, "user": {"id": who}}


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.cwd = Path.cwd()
        self.workspace = tempfile.TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        os.chdir(self.workspace.name)
        self.addCleanup(os.chdir, self.cwd)
        for directory in ("batch", "routing", "results"):
            Path(directory).mkdir()
        env = patch.dict(os.environ, {**ENV, "GITHUB_OUTPUT": "output"}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def test_owner_only_per_pr_toggle(self):
        self.assertEqual(r.commands([cmd(3, "/review off", 9), cmd(2, "/review rerun")]), (True, 2))
        self.assertEqual(r.commands([cmd(1, "/review off"), cmd(2, "/review rerun")]), (False, 0))
        self.assertEqual(r.commands([cmd(1, "/review off"), cmd(2, "/review on")]), (True, 0))
        self.assertEqual(r.commands([]), (True, 0))

    def test_public_hub_rejected_before_receipts(self):
        with patch.object(r, "github", return_value=({"visibility": "public", "owner": {"id": r.OWNER}}, {})) as gh:
            with self.assertRaises(ValueError):
                r.hub()
            self.assertEqual(gh.call_count, 1)

    def test_budget_is_key_specific_and_does_not_spend(self):
        account = {"account": {"credit_balance_usd": 50}, "api_key": {"remaining_usd": 0.03}}
        with patch.object(r, "request", return_value=(json.dumps(account), {})) as network:
            status, _ = r.provider({"diff": "test"})
            self.assertEqual(status, "blocked")
            self.assertEqual(network.call_count, 1)
            self.assertIn("/billing/allowance", network.call_args.args[0])

    def test_402_does_not_retry_until_budget_epoch_changes(self):
        allowance = {"api_key": {"remaining_usd": 0.10}}
        with patch.object(r, "request", side_effect=[(json.dumps(allowance), {}), r.HTTP(402)]) as network:
            self.assertEqual(r.provider({"diff": "test"})[0], "blocked")
            self.assertEqual(network.call_args.kwargs["headers"]["X-Request-Allowance-USD"], "0.05")
        self.assertFalse(r.retry(("blocked", "Budget epoch: 1\npayload")))
        with patch.dict(os.environ, {"BUDGET_EPOCH": "2"}):
            self.assertTrue(r.retry(("blocked", "Budget epoch: 1\npayload")))

    def test_transient_retry_backs_off_and_stops(self):
        with patch.object(r.time, "time", return_value=100):
            self.assertFalse(r.retry(("retry", "Retry 1 after 101\npayload")))
            self.assertTrue(r.retry(("retry", "Retry 1 after 100\npayload")))
            self.assertFalse(r.retry(("retry", "Retry 3 after 100\npayload")))

    def test_inbox_and_publisher_retry_without_model_and_stale_head(self):
        receipt_store, published = [], []
        source_head = HEAD
        fail_publish = True

        def pages(path, _):
            if path == BOX:
                return list(receipt_store)
            if path.endswith("?state=open"):
                return [pr(source_head), {**pr(draft=True), "number": 8}]
            if path.endswith("/reviews"):
                return list(published)
            return []

        def github(path, token, body=None):
            if path == BOX:
                self.assertEqual(token, "only-hub")
                receipt_store.append({"user": {"login": r.BOT}, **body})
            elif path.endswith("/reviews"):
                self.assertEqual(token, "only-target-write")
                self.assertEqual(body["commit_id"], HEAD)
                if fail_publish:
                    raise r.HTTP(503)
                published.append({**body, "user": {"login": "review-app[bot]"}})
            elif path.endswith("/pulls/7"):
                return pr(source_head), {}
            return {}, {}

        def network(url, token, body=None, **kw):
            if "/compare/" in url:
                expected = f"/compare/{BASE}...{source_head}"
                self.assertTrue(url.endswith(expected))
                self.assertEqual(token, "only-target-read")
                return "diff --git a/a b/a\n+example", {}
            self.assertEqual(token, "only-model")
            if "/billing/allowance" in url:
                return '{"api_key":{"remaining_usd":1.0}}', {}
            self.assertEqual(url, r.NW)
            self.assertNotIn("repo", body)
            return ('{"id":"chatcmpl-not-the-id","choices":[{"message":{"content":"finding @all"}}]}',
                    {"X-Request-ID": "req-correct", "X-Request-Cost-USD": "0.01"})

        with (patch.object(r, "pages", side_effect=pages),
              patch.object(r, "github", side_effect=github),
              patch.object(r, "hub", return_value=(BOX, "only-hub")),
              patch.object(r, "app_token", side_effect=lambda _, write=False:
                           "only-target-write" if write else "only-target-read"),
              patch.object(r, "request", side_effect=lambda url, token, body=None, *_, **kw:
                           network(url, token, body, **kw)) as remote):
            r.collect()
            self.assertEqual(len(r.read("batch/batch.json")), 1)
            r.review()
            r.record()
            self.assertIn("req-correct", receipt_store[0]["body"])
            self.assertNotIn("chatcmpl", receipt_store[0]["body"])
            with self.assertRaises(r.HTTP):
                r.publish()
            r.collect()
            self.assertEqual(r.read("batch/batch.json"), [])
            source_head = OTHER
            fail_publish = False
            r.publish()
            self.assertEqual(published, [])
            source_head = HEAD
            r.publish()
            r.publish()
            self.assertEqual(len(published), 1)
            self.assertNotIn("req-correct", published[0]["body"])
            self.assertNotIn("@all", published[0]["body"])
            self.assertEqual(sum(call.args[0] == r.NW for call in remote.call_args_list), 1)


if __name__ == "__main__":
    unittest.main()
