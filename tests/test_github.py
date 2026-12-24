import io
import json
import urllib.error
from datetime import datetime, timedelta, timezone

import pytest

from gh_desk_widget import github

NOW = datetime(2026, 1, 10, 12, 0, tzinfo=timezone.utc)


def pr(number, updated, login="octocat", kind="User", repo="demo"):
    return {
        "number": number,
        "title": f"PR {number}",
        "repository_url": f"https://api.github.com/repos/someone/{repo}",
        "user": {"login": login, "type": kind},
        "draft": False,
        "updated_at": updated,
        "html_url": f"https://github.com/someone/{repo}/pull/{number}",
    }


def commit(message="fix: thing\n\nlong body"):
    return {
        "sha": "0123456789abcdef",
        "html_url": "https://github.com/someone/demo/commit/0123456",
        "repository": {"name": "demo"},
        "commit": {"message": message, "author": {"date": "2026-01-10T02:00:00.000-05:00"}},
    }


@pytest.mark.parametrize(
    "delta, expected",
    [
        (timedelta(seconds=-90), "just now"),  # author clock ahead of ours
        (timedelta(minutes=59), "59m ago"),
        (timedelta(minutes=60), "1h ago"),
        (timedelta(hours=24), "1d ago"),
    ],
)
def test_ago(delta, expected):
    assert github.ago(NOW - delta, NOW) == expected


def test_commit_uses_first_line_and_converts_timezone():
    parsed = github.parse_commit(commit())
    assert (parsed.sha, parsed.message) == ("0123456", "fix: thing")
    assert parsed.at == datetime(2026, 1, 10, 7, 0, tzinfo=timezone.utc)
    assert github.parse_commit(commit("")).message == "(no message)"


def test_pr_marks_bots_and_survives_deleted_author():
    bot = github.parse_pr(pr(1, "2026-01-01T00:00:00Z", "dependabot[bot]", "Bot"))
    assert (bot.author, bot.is_bot) == ("dependabot", True)
    ghost = github.parse_pr(pr(2, "2026-01-01T00:00:00Z") | {"user": None})
    assert (ghost.author, ghost.is_bot) == ("ghost", False)


def test_fetch_merges_both_pr_searches_newest_first(monkeypatch):
    sent = []

    def fake_urlopen(request, timeout):
        sent.append(request)
        url = request.full_url
        if "/search/commits" in url:
            reply = {"total_count": 1, "items": [commit()]}
        elif "author%3A" in url:
            reply = {"total_count": 1, "items": [pr(7, "2026-01-05T00:00:00Z", repo="upstream")]}
        else:
            reply = {"total_count": 150, "items": [pr(1, "2026-01-09T00:00:00Z"), pr(2, "2026-01-01T00:00:00Z")]}
        return io.BytesIO(json.dumps(reply).encode())

    monkeypatch.setattr(github, "find_token", lambda: "secret")
    monkeypatch.setattr(github.urllib.request, "urlopen", fake_urlopen)
    snapshot = github.fetch("someone", 5)
    assert [p.number for p in snapshot.prs] == [1, 7, 2]
    assert snapshot.pr_total == 151
    assert all(r.unredirected_hdrs["Authorization"] == "Bearer secret" for r in sent)
    assert all("Authorization" not in r.headers for r in sent)


@pytest.mark.parametrize("code, text", [(401, "gh auth login"), (403, "rate limit"), (422, "know that user"), (500, "500")])
def test_http_errors_become_short_messages(monkeypatch, code, text):
    def fail(request, timeout):
        raise urllib.error.HTTPError(request.full_url, code, "x", {}, None)

    monkeypatch.setattr(github.urllib.request, "urlopen", fail)
    with pytest.raises(github.GitHubError, match=text):
        github._get("/x", {}, None)


def test_offline_is_reported(monkeypatch):
    def fail(request, timeout):
        raise urllib.error.URLError("no network")

    monkeypatch.setattr(github.urllib.request, "urlopen", fail)
    with pytest.raises(github.GitHubError, match="Can't reach"):
        github._get("/x", {}, None)
