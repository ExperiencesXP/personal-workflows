"""Offline tests: a simulated GitHub and simulated providers. Run:
python3 -m unittest discover -s pr-review -v
"""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import review as R

OWNER, OTHER = 113293259, 42
HUB = "ExperiencesXP/personal-workflows"
UP = "yapfast/yapfast"
SHA = lambda c: c * 40  # noqa: E731


class FakeGitHub:
    def __init__(self):
        self.hub_private = False
        self.issues = {}            # (repo, n) -> {"title","body","user","comments":[...]}
        self.pulls = {}             # (repo, n) -> pull dict
        self.next_id = 1000
        self.reactions = []
        self.fail_post = False
        self.requests = []

    def comment(self, repo, n, body, user=OWNER):
        self.next_id += 1
        c = {"id": self.next_id, "body": body, "user": {"id": user, "login": "x"}}
        self.issues.setdefault((repo, n), {"comments": []})["comments"].append(c)
        return c

    def add_pr(self, repo, n, head, user=OWNER, draft=False, private=False):
        self.pulls[(repo, n)] = {"number": n, "state": "open", "draft": draft, "user": {"id": user},
                                 "base": {"sha": SHA("b"), "repo": {"private": private}},
                                 "head": {"sha": head}}
        self.issues.setdefault((repo, n), {"comments": []})

    def settings(self):
        for (repo, n), i in self.issues.items():
            if repo == HUB and i.get("title") == R.SETTINGS_TITLE:
                return n, i
        return None, None

    def reviews(self, repo, n):
        return [c for c in self.issues[(repo, n)]["comments"] if R.REVIEW_MARK.search(c["body"])]

    def request(self, url, token="", body=None, method=None, accept="", headers=None, limit=0, timeout=0):
        self.requests.append((method or ("POST" if body is not None else "GET"), url, token))
        path = url.replace(R.API + "/", "").split("?")[0]
        verb = method or ("POST" if body is not None else "GET")
        h = {}
        def ok(obj):
            return json.dumps(obj), h
        if path == f"repos/{HUB}":
            return ok({"private": self.hub_private, "owner": {"id": OWNER}})
        if path == "search/issues":
            items = [{"repository_url": f"{R.API}/repos/{r}", "number": n}
                     for (r, n), p in self.pulls.items() if p["user"]["id"] == OWNER and p["state"] == "open"]
            return ok({"items": items})
        if path == f"repos/{HUB}/issues" and verb == "GET":
            return ok([{"number": n, "title": i["title"], "body": i["body"], "user": i["user"]}
                       for (r, n), i in self.issues.items() if r == HUB and "title" in i])
        if path == f"repos/{HUB}/issues" and verb == "POST":
            n = 1 + max([n for (r, n) in self.issues if r == HUB] or [0])
            self.issues[(HUB, n)] = {"title": body["title"], "body": body["body"],
                                     "user": {"login": "github-actions[bot]", "id": 41898282}, "comments": []}
            return ok({"number": n})
        if "/compare/" in path:
            return "diff --git a/x b/x\n+code\n", h
        if path.endswith("/reactions"):
            self.reactions.append((path, body["content"], token))
            return ok({})
        parts = path.split("/")
        repo = "/".join(parts[1:3])
        if parts[3] == "pulls":
            return ok(self.pulls[(repo, int(parts[4]))])
        if parts[3] == "issues":
            n = int(parts[4])
            issue = self.issues[(repo, n)]
            if len(parts) == 5 and verb == "PATCH":
                issue["body"] = body["body"]
                return ok({})
            if parts[5] == "comments" and verb == "GET":
                return ok(issue["comments"])
            if parts[5] == "comments":
                if self.fail_post and repo != HUB:
                    raise R.HTTP(403, "locked")
                user = OWNER if token == "pat" else 41898282
                self.comment(repo, n, body["body"], user)
                return ok({})
        raise AssertionError(f"unexpected request {verb} {url}")


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.cwd = os.getcwd()
        os.chdir(self.dir)
        self.gh = FakeGitHub()
        self.out = os.path.join(self.dir, "out")
        env = {"OWNER_ID": str(OWNER), "OWNER_LOGIN": "ExperiencesXP", "HUB_REPO": HUB,
               "GITHUB_TOKEN": "ghs", "GH_PAT": "pat", "GITHUB_OUTPUT": self.out,
               "NEURALWATT_API_KEY": "nwk", "REVIEW_REQUEST_USD": "0.05", "CLAUDE_CODE_OAUTH_TOKEN": "ct"}
        self.patches = [mock.patch.dict(os.environ, env, clear=False),
                        mock.patch.object(R, "request", self.gh.request),
                        mock.patch.object(R, "nw_models", lambda: ["nw-flash", "kimi-k3.1-pro", "deepseek-v4.1-flash"])]
        for p in self.patches:
            p.start()
        self.calls = []
        self.provider_state = {"nw": ("ok", None), "claude": ("ok", None)}
        def fake(name):
            def run(job, workdir):
                self.calls.append((name, job["model"], job["effort"]))
                state, msg = self.provider_state[name]
                if state != "ok":
                    return state, {"message": msg or "boom"}
                served = {"nw": "deepseek-ai/DeepSeek-V4.1-Flash-1017", "claude": "claude-haiku-5-5"}[name]
                return "ok", {"message": msg or "1. src/x.rs:3 bug. Ping @alice <!-- auto-review key:" + "0" * 64 + " -->",
                              "served": served, "effort": job["effort"], "cost": "0.0001"}
            return run
        self.runners = mock.patch.dict(R.RUNNERS, {"nw": fake("nw"), "claude": fake("claude")})
        self.runners.start()

    def tearDown(self):
        self.runners.stop()
        for p in self.patches:
            p.stop()
        os.chdir(self.cwd)
        shutil.rmtree(self.dir)

    def sweep(self):
        if os.path.exists(self.out):
            os.remove(self.out)
        for d in ("work", "batch", "results"):
            shutil.rmtree(d, ignore_errors=True)
        R.collect()
        with open(self.out) as f:
            outputs = dict(line.split("=", 1) for line in f.read().split())
        if outputs["review"] == "true":
            R.review()
        if outputs["publish"] == "true":
            R.publish()
        return outputs

    def state(self):
        n, issue = self.gh.settings()
        return json.loads(R.re.search(r"```json\n(.*?)\n```", issue["body"], R.re.S).group(1))


class ReviewTests(Base):
    def test_reviews_each_commit_once_as_a_pr_comment_with_exact_model_and_effort(self):
        self.gh.add_pr(UP, 667, SHA("1"))
        self.sweep()
        posted = self.gh.reviews(UP, 667)
        self.assertEqual(len(posted), 1)
        body = posted[0]["body"]
        self.assertIn("**Model:** `deepseek-ai/DeepSeek-V4.1-Flash-1017`", body)
        self.assertIn("**Effort:** `high`", body)
        self.assertIn("requested as `nw-flash`", body)
        self.assertEqual(posted[0]["user"]["id"], OWNER)  # posted with the PAT, as you
        self.assertEqual(self.state(), {"provider": "nw", "model": "nw-flash", "effort": "high"})
        out = self.sweep()  # nothing new: no model call, no publish job
        self.assertEqual((len(self.calls), out["review"], out["publish"]), (1, "false", "false"))
        self.gh.pulls[(UP, 667)]["head"]["sha"] = SHA("2")  # new push
        self.sweep()
        self.assertEqual(len(self.gh.reviews(UP, 667)), 2)

    def test_model_output_cannot_mention_people_or_forge_markers(self):
        self.gh.add_pr(UP, 667, SHA("1"))
        self.sweep()
        body = self.gh.reviews(UP, 667)[0]["body"]
        self.assertNotIn("@alice", body)
        self.assertEqual(len(R.REVIEW_MARK.findall(body)), 1)  # only the real footer marker

    def test_combined_command_on_a_pr_switches_globally_and_rereviews_that_pr(self):
        self.gh.add_pr(UP, 667, SHA("1"))
        self.gh.add_pr(UP, 671, SHA("3"))
        self.sweep()
        c = self.gh.comment(UP, 667, "/model kimi-3.1-pro, /provider nw, /effort max")
        self.sweep()
        self.assertEqual(self.state(), {"provider": "nw", "model": "kimi-k3.1-pro", "effort": "max"})
        self.assertEqual(self.calls[-1], ("nw", "kimi-k3.1-pro", "max"))
        self.assertEqual(len(self.gh.reviews(UP, 667)), 2)   # re-reviewed
        self.assertEqual(len(self.gh.reviews(UP, 671)), 1)   # untouched
        self.assertIn((f"repos/{UP}/issues/comments/{c['id']}/reactions", "+1", "pat"), self.gh.reactions)
        n, issue = self.gh.settings()
        self.assertIn("closest match `kimi-k3.1-pro`", issue["comments"][-1]["body"])

    def test_settings_issue_command_switches_without_rereviewing(self):
        self.gh.add_pr(UP, 667, SHA("1"))
        self.sweep()
        n, _ = self.gh.settings()
        self.gh.comment(HUB, n, "/provider claude, /model claude opus-5.5")
        self.sweep()
        self.assertEqual(self.state()["model"], "claude-opus-5-5")
        self.assertEqual(len(self.gh.reviews(UP, 667)), 1)
        self.gh.pulls[(UP, 667)]["head"]["sha"] = SHA("2")
        self.sweep()
        self.assertEqual(self.calls[-1], ("claude", "claude-opus-5-5", "high"))
        self.assertIn("`claude-haiku-5-5`", self.gh.reviews(UP, 667)[-1]["body"])  # exact served ID

    def test_commands_are_not_replayed_and_bad_ones_keep_settings(self):
        self.gh.add_pr(UP, 667, SHA("1"))
        self.sweep()
        n, _ = self.gh.settings()
        self.gh.comment(HUB, n, "/provider foo")
        self.gh.comment(HUB, n, "/effort turbo")
        self.sweep()
        self.assertEqual(self.state(), {"provider": "nw", "model": "nw-flash", "effort": "high"})
        acks = len(self.gh.settings()[1]["comments"])
        self.sweep()
        self.assertEqual(len(self.gh.settings()[1]["comments"]), acks)

    def test_only_the_owner_is_obeyed(self):
        self.gh.add_pr(UP, 667, SHA("1"))
        self.sweep()
        self.gh.comment(UP, 667, "/provider claude, /review", user=OTHER)
        self.sweep()
        self.assertEqual(self.state()["provider"], "nw")
        self.assertEqual(len(self.gh.reviews(UP, 667)), 1)

    def test_review_off_and_on(self):
        self.gh.add_pr(UP, 667, SHA("1"))
        self.gh.comment(UP, 667, "/review off")
        self.sweep()
        self.assertEqual(self.gh.reviews(UP, 667), [])
        self.gh.comment(UP, 667, "/review on")
        self.sweep()
        self.assertEqual(len(self.gh.reviews(UP, 667)), 1)

    def test_skips_drafts_others_private_repos_and_the_hub(self):
        self.gh.add_pr(UP, 1, SHA("1"), draft=True)
        self.gh.add_pr(UP, 2, SHA("1"), user=OTHER)
        self.gh.add_pr("me/secret", 3, SHA("1"), private=True)
        self.gh.add_pr(HUB, 4, SHA("1"))
        self.sweep()
        self.assertEqual(self.calls, [])

    def test_refuses_a_private_hub(self):
        self.gh.hub_private = True
        with self.assertRaises(SystemExit):
            R.collect()

    def test_head_moved_before_publish_is_not_posted(self):
        self.gh.add_pr(UP, 667, SHA("1"))
        R.collect()
        R.review()
        self.gh.pulls[(UP, 667)]["head"]["sha"] = SHA("2")
        R.publish()
        self.assertEqual(self.gh.reviews(UP, 667), [])

    def test_budget_block_waits_for_epoch_change_and_reports_once(self):
        self.gh.add_pr(UP, 667, SHA("1"))
        self.provider_state["nw"] = ("blocked", "HTTP 402")
        self.sweep()
        self.sweep()
        self.assertEqual(len(self.calls), 1)
        n, issue = self.gh.settings()
        self.assertEqual(sum("blocked" in c["body"] for c in issue["comments"]), 1)
        self.provider_state["nw"] = ("ok", None)
        with mock.patch.dict(os.environ, {"REVIEW_BUDGET_EPOCH": "2"}):
            self.sweep()
        self.assertEqual(len(self.gh.reviews(UP, 667)), 1)

    def test_transient_failure_backs_off_then_gives_up_after_three(self):
        self.gh.add_pr(UP, 667, SHA("1"))
        self.provider_state["nw"] = ("retry", "HTTP 503")
        clock = [1_000_000]
        with mock.patch.object(R.time, "time", lambda: clock[0]):
            self.sweep()
            self.sweep()                       # still backing off
            self.assertEqual(len(self.calls), 1)
            for _ in range(4):
                clock[0] += R.BACKOFF + 1
                self.sweep()
        self.assertEqual(len(self.calls), 3)
        n, issue = self.gh.settings()
        self.assertTrue(any("Gave up after 3 attempts" in c["body"] for c in issue["comments"]))

    def test_failed_post_is_retried_not_lost(self):
        self.gh.add_pr(UP, 667, SHA("1"))
        self.gh.fail_post = True
        clock = [1_000_000]
        with mock.patch.object(R.time, "time", lambda: clock[0]):
            self.sweep()
            self.gh.fail_post = False
            clock[0] += R.BACKOFF + 1
            self.sweep()
        self.assertEqual(len(self.gh.reviews(UP, 667)), 1)

    def test_reads_use_github_token_and_only_publish_uses_pat(self):
        self.gh.add_pr(UP, 667, SHA("1"))
        self.sweep()
        pat_reqs = [(m, u) for m, u, t in self.gh.requests if t == "pat"]
        self.assertTrue(pat_reqs)
        self.assertTrue(all(m != "GET" and f"/repos/{UP}/" in u for m, u in pat_reqs))
        anon = [u for m, u, t in self.gh.requests if not t]
        self.assertEqual(anon, [])

    def test_invalid_pr_command_does_not_trigger_rereview(self):
        self.gh.add_pr(UP, 667, SHA("1"))
        self.sweep()
        self.gh.comment(UP, 667, "/provider foo")
        self.gh.comment(UP, 667, "/review off.")
        self.sweep()
        self.sweep()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(self.gh.reviews(UP, 667)), 1)
        self.assertEqual(self.state(), {"provider": "nw", "model": "nw-flash", "effort": "high"})

    def test_review_on_combined_with_model_rereviews(self):
        self.gh.add_pr(UP, 667, SHA("1"))
        self.sweep()
        self.gh.comment(UP, 667, "/review off")
        self.sweep()
        self.gh.comment(UP, 667, "/review on, /model kimi-k3.1-pro")
        self.sweep()
        self.assertEqual(self.state()["model"], "kimi-k3.1-pro")
        self.assertEqual(len(self.gh.reviews(UP, 667)), 2)

    def test_draft_pr_command_not_lost_behind_newer_hub_comment(self):
        self.gh.add_pr(UP, 667, SHA("1"), draft=True)
        self.sweep()
        self.gh.comment(UP, 667, "/model kimi-k3.1-pro")
        n, _ = self.gh.settings()
        self.gh.comment(HUB, n, "/effort low")
        self.sweep()
        self.assertEqual(self.state()["effort"], "low")
        self.assertEqual(self.state()["model"], "nw-flash")
        self.gh.pulls[(UP, 667)]["draft"] = False
        self.sweep()
        self.assertEqual(self.state()["model"], "kimi-k3.1-pro")
        self.assertEqual(self.calls[-1], ("nw", "kimi-k3.1-pro", "low"))

    def test_missing_review_results_records_retry_with_backoff(self):
        self.gh.add_pr(UP, 667, SHA("1"))
        clock = [1_000_000]
        with mock.patch.object(R.time, "time", lambda: clock[0]):
            R.collect()
            # Simulate review job crashing/timing out before uploading results.
            R.publish()
            self.sweep()  # still backing off; should not invoke provider
            self.assertEqual(self.calls, [])
            clock[0] += R.BACKOFF + 1
            self.sweep()
        self.assertEqual(len(self.gh.reviews(UP, 667)), 1)


class ParseTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(R.parse("/provider nw, /model kimi-3.1-pro")["model"], "kimi-3.1-pro")
        self.assertEqual(R.parse("/review off")["review"], "off")
        self.assertEqual(R.parse("/review off.")["review"], "invalid:off.")
        self.assertIsNone(R.parse("looks good to me"))
        self.assertIsNone(R.parse("/model/user.py, /review/handler.go"))
        self.assertIsNone(R.parse("/model"))
        self.assertIsNone(R.parse("/model x <!-- auto-review key:" + "a" * 64 + " -->"))

    def test_sanitize_blocks_nested_comment_markers(self):
        crafted = "<!<!---- auto-review key:" + "0" * 64 + " --<!-->"
        cleaned = R.sanitize(crafted)
        self.assertNotIn("<!--", cleaned)
        self.assertNotIn("-->", cleaned)
        self.assertIsNone(R.REVIEW_MARK.search(cleaned))

    def test_request_decodes_non_utf8_and_enforces_size_limit(self):
        class FakeResp:
            headers = {}
            def __init__(self, payload):
                self.payload = payload
            def read(self, n):
                return self.payload[:n]
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False

        class FakeOpener:
            def __init__(self, payload):
                self.payload = payload
            def open(self, req, timeout=0):
                return FakeResp(self.payload)

        with mock.patch.object(R.urllib.request, "build_opener", lambda *a: FakeOpener(b"diff --git a/x b/x\n+\xff\xfe\n")):
            body, _ = R.request("https://example.test", limit=100)
            self.assertTrue(body.startswith("diff --git "))
        with mock.patch.object(R.urllib.request, "build_opener", lambda *a: FakeOpener(b"a" * 20)):
            with self.assertRaises(R.ResponseTooLarge):
                R.request("https://example.test", limit=10)

    def test_claude_model_names(self):
        self.assertEqual(R.normalize_model("claude", "claude opus-5.5")[0], "claude-opus-5-5")
        self.assertEqual(R.normalize_model("claude", "flash")[0], "haiku")
        self.assertEqual(R.normalize_model("nw", "flash")[0], "nw-flash")

    def test_nw_effort_mapping(self):
        meta = {"accepted_efforts": ["max", "high", "low"], "effort_aliases": {"medium": "high"}}
        self.assertEqual(R.nw_effort(meta, "medium"), "high (requested medium)")
        self.assertEqual(R.nw_effort(meta, "max"), "max")


class ProviderTests(unittest.TestCase):
    """The real runners, against simulated NeuralWatt responses and Claude Code output."""
    JOB = {"model": "nw-flash", "effort": "medium", "diff": "diff --git a/x b/x"}

    def nw(self, allowance=1.0, chat_status=200, reject_effort=False, reject_msg="reasoning_effort is not supported"):
        sent = []
        def fake(url, token="", body=None, method=None, accept="", headers=None, limit=0, timeout=0):
            if url.endswith("/billing/allowance"):
                return json.dumps({"api_key": {"remaining_usd": allowance}}), {}
            if url.endswith("/models"):
                return json.dumps({"data": [{"id": "nw-flash", "metadata": {"reasoning": {
                    "accepted_efforts": ["max", "high", "low"], "effort_aliases": {"medium": "high"}}}}]}), {}
            sent.append((dict(body), dict(headers or {})))
            if reject_effort and "reasoning_effort" in body:
                raise R.HTTP(400, reject_msg)
            if chat_status != 200:
                raise R.HTTP(chat_status)
            return json.dumps({"choices": [{"message": {"content": "1. bug"}}]}), \
                {"X-NW-Resolved-Model": "deepseek-ai/DeepSeek-V4.1-Flash-1017", "X-Request-Cost-USD": "0.000120"}
        env = {"NEURALWATT_API_KEY": "k", "REVIEW_REQUEST_USD": "0.05"}
        with mock.patch.object(R, "request", fake), mock.patch.dict(os.environ, env):
            return R.run_nw(dict(self.JOB), "/tmp"), sent

    def test_nw_reports_served_model_and_applied_effort_and_sends_the_cap(self):
        (state, data), sent = self.nw()
        self.assertEqual(state, "ok")
        self.assertEqual(data["served"], "deepseek-ai/DeepSeek-V4.1-Flash-1017")
        self.assertEqual(data["effort"], "high (requested medium)")
        self.assertEqual(sent[0][1]["X-Request-Allowance-USD"], "0.05")

    def test_nw_fails_closed_without_a_key_allowance(self):
        (state, _), sent = self.nw(allowance=None)
        self.assertEqual((state, sent), ("blocked", []))
        (state, _), sent = self.nw(allowance=0.01)   # below the per-request cap
        self.assertEqual((state, sent), ("blocked", []))

    def test_nw_status_mapping(self):
        self.assertEqual(self.nw(chat_status=402)[0][0], "blocked")
        self.assertEqual(self.nw(chat_status=503)[0][0], "retry")
        self.assertEqual(self.nw(chat_status=404)[0][0], "failed")

    def test_nw_model_without_effort_control(self):
        (state, data), sent = self.nw(reject_effort=True)
        self.assertEqual((state, data["effort"]), ("ok", "none (model has no effort control)"))
        self.assertNotIn("reasoning_effort", sent[-1][0])

    def test_nw_rejected_effort_value_reports_default(self):
        (state, data), sent = self.nw(reject_effort=True, reject_msg="invalid reasoning_effort value")
        self.assertEqual((state, data["effort"]), ("ok", "default (model rejected medium)"))
        self.assertNotIn("reasoning_effort", sent[-1][0])

    def claude(self, lines, rc=0, effort="high"):
        class P:
            stdout, stderr, returncode = "\n".join(json.dumps(x) for x in lines), "", rc
        seen = []
        def run(cmd, **k):
            seen.append((cmd, k.get("env") or {}))
            return P()
        with mock.patch.object(R.subprocess, "run", run), \
                mock.patch.dict(os.environ, {"CLAUDE_CODE_OAUTH_TOKEN": "t", "NEURALWATT_API_KEY": "secret"}):
            return R.run_claude({"model": "haiku", "effort": effort, "diff": "d"}, "/tmp"), seen

    def test_claude_reports_the_session_model_and_passes_effort(self):
        (state, data), seen = self.claude([
            {"type": "system", "subtype": "init", "model": "claude-haiku-5-5"},
            {"type": "result", "is_error": False, "result": "1. bug"}])
        cmd, sub_env = seen[0]
        self.assertEqual((state, data["served"], data["effort"]), ("ok", "claude-haiku-5-5", "high"))
        self.assertIn("--effort", cmd)
        self.assertEqual(cmd[cmd.index("--effort") + 1], "high")
        self.assertEqual(cmd[cmd.index("--disallowedTools") + 1], "*")
        self.assertEqual(cmd[cmd.index("--max-turns") + 1], "1")
        self.assertIn("--no-session-persistence", cmd)
        self.assertIn("--disable-slash-commands", cmd)
        self.assertEqual(cmd[cmd.index("--permission-prompts") + 1], "none")
        self.assertIn("CLAUDE_CODE_OAUTH_TOKEN", sub_env)
        self.assertNotIn("NEURALWATT_API_KEY", sub_env)

    def test_claude_maps_unsupported_efforts(self):
        (state, data), seen = self.claude([
            {"type": "system", "subtype": "init", "model": "claude-haiku-5-5"},
            {"type": "result", "is_error": False, "result": "1. bug"}], effort="minimal")
        cmd, _ = seen[0]
        self.assertEqual((state, data["effort"]), ("ok", "low (requested minimal)"))
        self.assertEqual(cmd[cmd.index("--effort") + 1], "low")

    def test_claude_errors(self):
        (state, data), _ = self.claude([{"type": "result", "is_error": True, "result": "model not available"}], rc=1)
        self.assertEqual(state, "failed")
        (state, _), _ = self.claude([{"type": "result", "is_error": True, "result": "rate limit reached"}], rc=1)
        self.assertEqual(state, "retry")

    def test_google_explains_why_it_cannot_run_here(self):
        self.assertEqual(R.run_google({}, "/tmp")[0], "failed")


if __name__ == "__main__":
    unittest.main()
