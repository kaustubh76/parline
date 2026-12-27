"""tools/preflight.py: each check's verdict, and that no secret is ever printed."""

import importlib.util
import json
import sys
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.unit
_tools = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(_tools))
_spec = importlib.util.spec_from_file_location("preflight", _tools / "preflight.py")
pf = importlib.util.module_from_spec(_spec)
sys.modules["preflight"] = pf
_spec.loader.exec_module(pf)

TOKEN, LLM_KEY = "ghp_SECRET_TOKEN_VALUE_123", "sk-or-SECRET-KEY-456"
MAIN, WIRING = "https://main@o1.ingest.sentry.io/1", "https://wiring@o1.ingest.sentry.io/2"
ENV = {"SENTRY_DSN": MAIN, "SENTRY_DSN_WIRING": WIRING, "SENTRY_ENVIRONMENT": "challenge",
       "LLM_BASE_URL": "https://openrouter.test/api/v1", "LLM_MODEL": "qwen/qwen3.8-27b",
       "LLM_PROVIDER": "openrouter", "LLM_API_KEY": LLM_KEY, "GITHUB_TOKEN": TOKEN}
NOW = "2026-12-22T12:00:00+00:00"


def status(rows, check):
    return next(r.status for r in rows if r.check == check)


# ------------------------------------------------------------------------- keys
def test_keys_all_set_pass_and_show_only_lengths():
    rows = pf.key_rows(ENV)
    assert {r.status for r in rows} == {"PASS"}
    out = pf.render(rows)
    assert LLM_KEY not in out and MAIN not in out and f"set ({len(LLM_KEY)} chars)" in out


@pytest.mark.parametrize("change, check, verdict", [
    ({"LLM_API_KEY": ""}, "LLM_API_KEY", "FAIL"),
    ({"SENTRY_DSN": ""}, "SENTRY_DSN", "FAIL"),
    ({"SENTRY_DSN_WIRING": MAIN}, "SENTRY_DSN_WIRING", "FAIL"),
    ({"SENTRY_DSN_WIRING": ""}, "SENTRY_DSN_WIRING", "WARN"),
    ({"SENTRY_ENVIRONMENT": "pilot"}, "SENTRY_ENVIRONMENT", "WARN"),
])
def test_key_problems(change, check, verdict):
    assert status(pf.key_rows(ENV | change), check) == verdict


# ----------------------------------------------------------------------- github
RATE = {"resources": {"core": {"limit": 5000, "remaining": 4990}, "search": {"limit": 30}}}


@pytest.mark.parametrize("token_set, code, body, verdict", [
    (True, 200, RATE, "PASS"),
    (False, 200, RATE, "FAIL"),                                    # no token at all
    (True, 401, {}, "FAIL"),                                       # rejected
    (True, None, {}, "FAIL"),                                      # unreachable
    (True, 200, {"resources": {"core": {"limit": 60}}}, "FAIL"),   # token ignored: anonymous
])
def test_github_auth(token_set, code, body, verdict):
    assert pf.github_auth_row(token_set, code, body).status == verdict


@pytest.mark.parametrize("ok, verdict", [([True] * 10, "PASS"), ([True] * 8 + [False] * 2, "WARN"),
                                         ([False] * 10, "FAIL")])
def test_reachability(ok, verdict):
    assert pf.reachability_row(ok).status == verdict


def test_truth_needs_a_version_the_grader_can_match():
    rows = pf.truth_rows({"a/one": "bun-v1.5.0", "a/two": "nightly", "a/three": None},
                         {"a/four": True, "a/five": False})
    got = {r.check: r.status for r in rows}
    assert got == {"a/one (release)": "PASS", "a/two (release)": "WARN",
                   "a/three (release)": "WARN", "a/four (issues)": "PASS",
                   "a/five (issues)": "FAIL"}


# ------------------------------------------------------------------------ model
HOSTS = (200, {"endpoints": [{}] * 24})


@pytest.mark.parametrize("key, verdict", [
    ((200, {"limit_remaining": 4.97, "expires_at": None}), "PASS"),
    ((200, {"limit_remaining": None}), "PASS"),                      # no limit on the key
    ((200, {"limit_remaining": 0.40}), "WARN"),                      # under the spec budget
    ((200, {"limit_remaining": 0.02}), "FAIL"),
    ((200, {"limit_remaining": 5.0, "expires_at": "2026-12-01T00:00:00Z"}), "FAIL"),
    ((401, {}), "FAIL"),
])
def test_model_key(key, verdict):
    rows = pf.model_rows("openrouter", "m", key, HOSTS, NOW)
    assert status(rows, "key") == verdict and status(rows, "m") == "PASS"


def test_model_without_hosts_fails_and_other_providers_warn():
    rows = pf.model_rows("vllm-local", "m", (None, {}), (404, {}), NOW)
    assert status(rows, "provider") == "WARN" and status(rows, "m") == "FAIL"


# ----------------------------------------------------------------------- sentry
def alert(name, enabled=True, env="challenge"):
    return {"name": name, "enabled": enabled, "if": [f"environment eq {env}"]}


def test_sentry_ready():
    rows = pf.sentry_rows("o/p", [alert(n) for n in pf.ALERTS], [])
    assert {r.status for r in rows} == {"PASS"}


def test_sentry_problems():
    rows = pf.sentry_rows("o/p", [alert(pf.ALERTS[0], enabled=False)], None)
    assert [r.status for r in rows] == ["FAIL", "FAIL", "WARN"]   # disabled, missing, no dashboard
    rows = pf.sentry_rows("o/p", [alert(n, env="wiring") for n in pf.ALERTS], ["environment []"])
    assert [r.status for r in rows] == ["WARN", "WARN", "WARN"]


def test_local_state():
    rows = pf.local_rows({"out/pilot/runs.jsonl": {"repo-scout@v1": 0},
                          "out/runs.jsonl": {"repo-scout@v1": 40, "repo-scout@v2": 0}})
    assert [r.status for r in rows] == ["PASS", "WARN"] and "40 runs of repo-scout@v1" in rows[1].detail


def test_local_checks_look_at_the_folders_make_will_use(tmp_path):
    """`make pilot PILOT=out/pilot-2` refuses a folder with runs, so pre-flight must check the
    folder that will be used, and say how to pick a fresh one."""
    used = tmp_path / "out" / "pilot"
    used.mkdir(parents=True)
    used.joinpath("runs.jsonl").write_text(json.dumps({"release": "repo-scout@v1"}) + "\n")
    rows = pf.local_checks(tmp_path, {"PILOT": "out/pilot", "COLLECT": "out"})
    assert [(r.check, r.status) for r in rows] == [("out/pilot/runs.jsonl", "WARN"),
                                                   ("out/runs.jsonl", "PASS")]
    assert "PILOT=" in rows[0].detail and "--append" not in rows[0].detail
    rows = pf.local_checks(tmp_path, {"PILOT": "out/pilot-2", "COLLECT": "out"})
    assert [(r.check, r.status) for r in rows] == [("out/pilot-2/runs.jsonl", "PASS"),
                                                   ("out/runs.jsonl", "PASS")]


# ------------------------------------------------------------- network layer (mocked)
def github(drop_probes=0, tag="v1.2.3"):
    seen, drops = [], {"n": drop_probes}

    def handler(request):
        seen.append(request)
        path = request.url.path
        if path == "/rate_limit":
            if drops["n"] and "probe" in request.url.params:      # drop probes, never auth
                drops["n"] -= 1
                raise httpx.ConnectTimeout("no SYN-ACK", request=request)
            return httpx.Response(200, json=RATE)
        if path.endswith("/releases/latest"):
            return httpx.Response(200, json={"tag_name": tag})
        return httpx.Response(200, json={"full_name": path})

    return httpx.Client(transport=httpx.MockTransport(handler),
                        headers={"Authorization": f"Bearer {TOKEN}"}), seen


def test_github_checks_against_a_mock():
    client, seen = github(drop_probes=3)
    rows = pf.github_checks(client, token_set=True)
    assert status(rows, "token") == "PASS" and status(rows, "reachable") == "WARN"
    assert "3/10 connections dropped" in next(r.detail for r in rows if r.check == "reachable")
    releases = [r for r in rows if r.check.endswith("(release)")]
    assert len(releases) == 9 and {r.status for r in releases} == {"PASS"}
    assert all(r.headers["authorization"] == f"Bearer {TOKEN}" for r in seen)   # token used...
    assert TOKEN not in pf.render(rows)                                        # ...never shown


def _model_api(bought, used):
    def handler(request):
        if request.url.path.endswith("/key"):
            return httpx.Response(200, json={"data": {"limit_remaining": 4.91}})
        if request.url.path.endswith("/credits"):
            return httpx.Response(200, json={"data": {"total_credits": bought, "total_usage": used}})
        return httpx.Response(200, json={"data": {"endpoints": [{}] * 24}})
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_model_checks_against_a_mock():
    rows = pf.model_checks(_model_api(10.0, 0.09), ENV, NOW)
    assert [r.status for r in rows] == ["PASS", "PASS", "PASS"] and LLM_KEY not in pf.render(rows)
    assert status(rows, "account") == "PASS"


def test_a_key_limit_is_not_credit():
    """2026-12-26: the key said $4.91 left under its $5 limit while the account had bought
    nothing (free tier, $0.09 used); the model refused calls with HTTP 402. Pre-flight must
    fail on the account, whatever the key's limit says."""
    rows = pf.model_checks(_model_api(0, 0.088), ENV, NOW)
    assert status(rows, "key") == "PASS" and status(rows, "account") == "FAIL"
    detail = next(r.detail for r in rows if r.check == "account")
    assert "$-0.09 of credit (bought $0.00, used $0.09)" in detail and "402" in detail


@pytest.mark.parametrize("credits, verdict", [
    ((200, {"total_credits": 0.5, "total_usage": 0.1}), "WARN"),     # under the spec 8.6 budget
    ((200, {"total_credits": 5, "total_usage": 0.1}), "PASS"),
    ((403, {}), "WARN"),                                             # unreadable: say so
    ((200, {"total_credits": None}), "WARN"),
])
def test_account_credit(credits, verdict):
    assert pf.account_row(*credits).status == verdict


FREE = "nvidia/nemotron-3.5-lightning:free"
FREE_ENV = {**ENV, "LLM_MODEL": FREE}


def _free_api(left=48, bought=0, used=0.093, paid_hosts=5):
    """OpenRouter for a free model: its one free endpoint, the paid model's hosts."""
    seen = []

    def handler(request):
        seen.append(request.url.path)
        path = request.url.path
        if path.endswith("/key"):
            return httpx.Response(200, json={"data": {
                "limit_remaining": 4.91, "free_model_daily_requests":
                    {"used": 50 - left, "limit": 50, "remaining": left}}})
        if path.endswith("/credits"):
            return httpx.Response(200, json={"data": {"total_credits": bought, "total_usage": used}})
        if path.endswith(f"/models/{FREE}/endpoints"):
            return httpx.Response(200, json={"data": {"endpoints": [
                {"provider_name": "Nvidia", "pricing": {"prompt": "0", "completion": "0"}}]}})
        return httpx.Response(200, json={"data": {"endpoints": [
            {"provider_name": f"Host{i}", "pricing": {"prompt": "0.00000002",
                                                      "completion": "0.000000096"}}
            for i in range(paid_hosts)]}})
    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def test_a_free_model_needs_free_calls_not_credit():
    """2026-12-27: the account had bought nothing ($-0.09) and the free model answered. The
    credit is no longer a FAIL; today's free calls are what a run needs."""
    client, seen = _free_api()
    rows = pf.model_checks(client, FREE_ENV, NOW)
    assert status(rows, "account") == "WARN" and status(rows, "free calls") == "PASS"
    assert "may get HTTP 402" in next(r.detail for r in rows if r.check == "account")
    assert "48 of 50 free calls left today, about 16 runs" in next(
        r.detail for r in rows if r.check == "free calls")
    row = next(r for r in rows if r.check == FREE)
    assert row.status == "PASS" and "free on Nvidia" in row.detail
    assert ("priced as nvidia/nemotron-3.5-lightning from the bundled snapshot (its catalog "
            "price, spec 14.1); 5 paid hosts serve it live") in row.detail
    assert "/api/v1/models/nvidia/nemotron-3.5-lightning/endpoints" in seen
    assert LLM_KEY not in pf.render(rows)


@pytest.mark.parametrize("left, verdict", [(50, "PASS"), (8, "PASS"), (7, "FAIL"), (0, "FAIL")])
def test_too_few_free_calls_for_one_run_fails(left, verdict):
    client, _ = _free_api(left=left)
    assert status(pf.model_checks(client, FREE_ENV, NOW), "free calls") == verdict


def test_a_free_model_with_credit_in_hand_passes_the_account():
    client, _ = _free_api(bought=10, used=0.1)
    assert status(pf.model_checks(client, FREE_ENV, NOW), "account") == "PASS"


def test_a_free_model_the_snapshot_cannot_price_fails():
    """Its calls would all be unpriced: no par, no verdicts, nothing to measure."""
    row = pf.free_model_row("acme/house-model:free", (200, {"endpoints": [
        {"provider_name": "Acme"}]}), None, pf.snapshot_pricing("acme/house-model:free"))
    assert row.status == "FAIL" and "unpriced" in row.detail


def test_the_snapshot_prices_a_free_model_as_its_paid_namesake():
    assert pf.snapshot_pricing(FREE) == ("nvidia/nemotron-3.5-lightning", 1)
    model, venues = pf.snapshot_pricing("qwen/qwen3.8-27b:free")
    assert model == "qwen/qwen3.8-27b" and venues > 10


def test_the_free_router_is_refused_for_a_collection():
    client, _ = _free_api()
    rows = pf.model_checks(client, {**ENV, "LLM_MODEL": "openrouter/free"}, NOW)
    row = next(r for r in rows if r.check == "openrouter/free")
    assert row.status == "FAIL" and "can't be compared" in row.detail


def test_a_paid_model_shows_no_free_rows():
    rows = pf.model_checks(_model_api(10.0, 0.09), ENV, NOW)
    assert not [r for r in rows if r.check == "free calls"]


class FakeCli:
    issues: list = []

    def __init__(self, fail=False):
        self.fail = fail

    def json(self, *args):
        if self.fail:
            raise pf.CliError("sentry alert exited 10: not authenticated")
        if args[:3] == ("alert", "issues", "list"):
            return [{"id": "1", "name": n, "enabled": True, "config": {"frequency": 30},
                     "triggers": {"conditions": []},
                     "actionFilters": [{"conditions": [{"type": "tagged_event", "comparison": {
                         "key": "environment", "match": "eq", "value": "challenge"}}],
                                        "actions": []}]} for n in pf.ALERTS]
        if args[:2] == ("dashboard", "list"):
            return [{"id": "11", "title": "Parline: agent spend quality"}]
        if args[:2] == ("project", "view"):
            return [{"id": "7"}]
        if args[:2] == ("issue", "list"):
            assert "logger:parline" in args
            return {"data": self.issues, "hasMore": False}
        raise AssertionError(args)

    def api(self, path, method="GET", data=None):
        assert method == "GET"                                   # pre-flight never writes
        return {"projects": [7], "environment": ["challenge"], "widgets": [{}] * 9}


def test_sentry_checks_with_the_existing_helpers():
    rows = pf.sentry_checks(FakeCli, "o/p")
    assert [r.status for r in rows] == ["PASS", "PASS", "PASS", "PASS"]


def test_issues_left_from_earlier_runs_are_named_before_the_collection(monkeypatch):
    """The collection's issues must hold only its own events: issues group by agent, task and
    cause (never environment), so a pilot's issue would absorb them."""
    left = [{"shortId": "PARLINE-2", "count": "12", "title": "blind spend"},
            {"shortId": "PARLINE-1", "count": "1", "title": "spike"}]
    monkeypatch.setattr(FakeCli, "issues", left)
    row = pf.sentry_checks(FakeCli, "o/p")[-1]
    assert row.status == "WARN" and row.check == "issues"
    assert "PARLINE-2 (12 events), PARLINE-1 (1 events)" in row.detail
    assert "delete them before make collect" in row.detail


def test_many_issues_are_summarised():
    many = [{"shortId": f"P-{i}", "count": "1"} for i in range(9)]
    [row] = pf.issue_rows("o/p", many)
    assert "P-5" in row.detail and "P-6" not in row.detail and "and 3 more" in row.detail


def test_sentry_checks_report_cli_and_project_problems():
    assert [r.status for r in pf.sentry_checks(lambda: FakeCli(fail=True), "o/p")] == ["FAIL"]
    assert [r.status for r in pf.sentry_checks(FakeCli, None)] == ["WARN"]


def test_exit_code_and_summary():
    rows = [pf.Row("a", "x", "PASS", ""), pf.Row("a", "y", "WARN", "")]
    assert pf.exit_code(rows) == 0 and "0 FAIL, 1 WARN, 1 PASS: ready" in pf.render(rows)
    rows.append(pf.Row("a", "z", "FAIL", ""))
    assert pf.exit_code(rows) == 1


def test_dropped_probes_are_counted_exactly_whatever_the_order(monkeypatch):
    """Regression (flaky 1 run in 3 on a loaded machine): the auth call and the probes hit
    the same URL concurrently, so when a probe reached GitHub first the auth call's retries
    were counted as dropped probes ("2/10" instead of "3/10"). Force that order."""
    import threading

    client, seen = github(drop_probes=3)
    first_probe = threading.Event()
    real_get = pf._get

    def ordered_get(c, url, attempts=pf.net.CONNECT_ATTEMPTS):
        if url.endswith("/rate_limit") and attempts != 1:           # the auth call...
            first_probe.wait(2)                                      # ...goes after a probe
        else:
            first_probe.set()
        return real_get(c, url, attempts)

    monkeypatch.setattr(pf, "_get", ordered_get)
    rows = pf.github_checks(client, token_set=True)
    assert status(rows, "token") == "PASS"
    assert "3/10 connections dropped" in next(r.detail for r in rows if r.check == "reachable")
