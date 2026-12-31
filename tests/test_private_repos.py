"""The bot's run log, "Waiting on you" list and weekly digest are public. Private repositories of the owner must not
show up there, and nothing of theirs goes to an AI model unless the repository itself allows it."""
import logging

import httpx
import pytest

from sentinel import __main__ as entry
from sentinel.bot import Sentinel
from sentinel.github import GitHub

from .test_bot import CFG, NOW, RECENT, FakeGitHub


def bot(fake: FakeGitHub) -> Sentinel:
    return Sentinel(GitHub("t", transport=httpx.MockTransport(fake.handler)), CFG, now=NOW)


def test_ai_is_off_for_a_private_repository_until_it_opts_in():
    fake = FakeGitHub()
    assert bot(fake).settings(fake.repo)["ai"] is True
    fake.repo = {**fake.repo, "private": True}
    assert bot(fake).settings(fake.repo)["ai"] is False
    b = bot(fake)
    b.gh.raw_file = lambda repo, path: "ai = true\n"
    assert b.settings(fake.repo)["ai"] is True


@pytest.mark.parametrize("private", [False, True])
def test_a_private_repository_is_not_named_in_the_log_or_the_lists(private, caplog):
    fake = FakeGitHub()
    fake.repo = {**fake.repo, "private": private}
    fake.issues = [{"number": 5, "title": "App crashes with an error", "body": "secret plan: a password leaked",
                    "created_at": RECENT, "user": {"login": "ann", "type": "User"}, "labels": [], "state": "open"}]
    b = bot(fake)
    with caplog.at_level(logging.INFO, logger="sentinel"):
        report = b.run()
    b._wait(fake.repo, 5, "https://github.com/owner/app/issues/5", "Decide")
    public = "\n".join([*report.actions, *report.flagged[:-1], *report.errors, caplog.text])
    assert fake.writes and report.actions  # the issue itself is still answered
    assert ("owner/app" in public) is not private
    assert bool(b.waiting) is not private


def test_the_digest_leaves_private_repositories_out():
    fake = FakeGitHub()
    fake.repo = {**fake.repo, "private": True, "name": "hush", "full_name": "owner/hush"}
    b = bot(fake)
    b.digest()
    body = next(w[2]["body"] for w in fake.writes if w[2].get("title", "").startswith("Weekly digest"))
    assert "hush" not in body


def test_a_missing_installation_is_said_plainly_and_nothing_runs(monkeypatch, tmp_path, capsys):
    cfg = tmp_path / "s.toml"
    cfg.write_text('owner = "me"\nhome_repo = "my-org/bot"\nhome_accounts = ["my-org"]\n')
    monkeypatch.setenv("SENTINEL_CLIENT_ID", "x")
    monkeypatch.setattr(entry, "installations", lambda c: [("me", lambda: "token")])
    monkeypatch.setattr(entry, "Ledger", lambda *a, **k: pytest.fail("must stop before it reads anything"))
    assert entry.main(["--config", str(cfg)]) == 2
    assert "not installed on my-org" in capsys.readouterr().err
    assert logging.getLogger("httpx").level == logging.WARNING  # request lines name repositories and files

