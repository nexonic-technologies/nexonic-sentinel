"""The bot's repository moved from Shahrukhalid to the nexonic-technologies organization on 20 Nov 2026. Every run
then failed: the ledger asked the old address, GitHub answered 301 and the redirect body was read as the issue list."""
from datetime import datetime, timezone

import httpx
import pytest

from sentinel import __main__ as entry
from sentinel import iptv, outside
from sentinel.github import GitHub, GitHubError
from sentinel.ledger import MARK, Ledger, home_accounts, home_repo

CFG = {"owner": "Shahrukhalid", "home_repo": "nexonic-technologies/nexonic-sentinel",
       "home_accounts": ["nexonic-technologies"]}


def test_home_repo_takes_a_full_path_or_a_name_under_the_owner():
    assert home_repo(CFG) == "nexonic-technologies/nexonic-sentinel"
    assert home_repo({"owner": "me", "home_repo": "bot"}) == "me/bot"
    assert home_repo({"owner": "me"}) == "me/nexonic-sentinel"
    assert home_accounts(CFG) == {"shahrukhalid", "nexonic-technologies"}


def test_moved_repository_is_followed_and_the_ledger_loads():
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.url.path)
        if req.url.path == "/repos/Shahrukhalid/nexonic-sentinel/issues":
            return httpx.Response(301, headers={"location": "https://api.github.com/repositories/1/issues?labels=ledger"},
                                  json={"message": "Moved Permanently", "url": "https://api.github.com/repositories/1"})
        if req.url.path == "/repositories/1/issues":
            return httpx.Response(200, json=[{"number": 7, "body": MARK + "\n```json\n{\"a\": 1}\n```"}])
        return httpx.Response(404)

    ledger = Ledger(GitHub("t", transport=httpx.MockTransport(handler)), "Shahrukhalid/nexonic-sentinel")
    assert seen[-1] == "/repositories/1/issues" and ledger.number == 7 and ledger.data == {"a": 1}


def test_a_page_that_is_not_a_list_is_a_clear_error():
    gh = GitHub("t", transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"message": "odd"})))
    try:
        gh.paged("/repos/a/b/issues")
    except GitHubError as exc:
        assert "expected a list" in str(exc)
    else:
        raise AssertionError("no error")


def test_the_owners_organization_is_home_and_once_a_run_jobs_run_once(monkeypatch, tmp_path):
    cfg = tmp_path / "s.toml"
    cfg.write_text('owner = "Shahrukhalid"\nhome_repo = "nexonic-technologies/nexonic-sentinel"\n'
                   'home_accounts = ["nexonic-technologies"]\n')
    minted, bots = [], []
    monkeypatch.setattr(entry, "installations", lambda c: [
        ("nexonic-technologies", lambda: minted.append("org") or "org-token"),
        ("Shahrukhalid", lambda: minted.append("me") or "me-token"),
        ("someone-else", lambda: minted.append("x") or "x-token")])
    ledgers = []

    class FakeLedger:
        def __init__(self, gh, home, dry_run=False):
            ledgers.append(home)

        def get(self, key, default=None):
            return default

        def save(self):
            pass

    class FakeBot:
        def __init__(self, gh, cfg, **kw):
            self.cfg, self.home, self.calls = cfg, kw["home"], []
            bots.append(self)
            from sentinel.bot import Report
            self.report = Report()

        def run(self):
            return self.report

        def __getattr__(self, name):
            return lambda *a, **k: self.calls.append(name)

    monkeypatch.setattr(entry, "Ledger", FakeLedger)
    monkeypatch.setattr(entry, "Sentinel", FakeBot)
    monkeypatch.setattr(entry, "Autopilot", lambda bot, env: type("A", (), {"run": lambda self: bot.calls.append("autopilot")})())
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    entry.main(["--config", str(cfg)])
    assert ledgers == ["nexonic-technologies/nexonic-sentinel"]
    assert minted.count("org") == 1  # the organization's token is minted once and used for the ledger
    org, me, other = bots
    assert org.home and me.home and not other.home
    assert org.cfg["owner"] == "Shahrukhalid" and me.cfg["owner"] == "Shahrukhalid"  # the owner's own posts are skipped
    assert "waiting_issue" in org.calls and "autopilot" in org.calls
    assert "waiting_issue" not in me.calls and "autopilot" not in me.calls


def test_own_organization_is_not_another_project():
    asked = []

    class Gh:
        def get(self, path, **params):
            asked.append(params["q"])
            return {"items": []}

    outside.find(Gh(), "Shahrukhalid", accounts=home_accounts(CFG))
    outside.find(Gh(), "me", accounts=home_accounts({"owner": "me"}))
    assert "-user:Shahrukhalid" in asked[0] and "-user:nexonic-technologies" in asked[0]
    assert asked[1].count("-user:") == 1


def test_channel_review_works_in_the_owners_organization():
    cfg = {"repo": "nexonic-technologies/nexonic-iptv", "owner_login": "Shahrukhalid"}
    now = datetime(2026, 12, 28, tzinfo=timezone.utc)
    review = iptv.ChannelReview(None, cfg, "Shahrukhalid", now, None, None, accounts=home_accounts(CFG))
    assert review.in_org
    with pytest.raises(ValueError):
        iptv.ChannelReview(None, cfg, "Shahrukhalid", now, None, None)
    # In an organization GitHub calls the owner a MEMBER; other members and bots are still ignored.
    me = {"user": {"login": "Shahrukhalid", "type": "User"}, "author_association": "MEMBER"}
    assert iptv.is_owner_comment(me, "Shahrukhalid", in_org=True)
    assert not iptv.is_owner_comment(me, "Shahrukhalid")
    assert not iptv.is_owner_comment({**me, "user": {"login": "teammate", "type": "User"}}, "Shahrukhalid", in_org=True)
    assert not iptv.is_owner_comment({**me, "user": {"login": "Shahrukhalid", "type": "Bot"}}, "Shahrukhalid", in_org=True)
