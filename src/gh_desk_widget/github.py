"""Fetch recent commits and open pull requests from the GitHub search API."""

from __future__ import annotations

import json
import os
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone

API = "https://api.github.com"
PAGE_SIZE = 100


class GitHubError(Exception):
    """A failure with a message short enough to show in the widget."""


@dataclass(frozen=True)
class Commit:
    sha: str
    message: str
    repo: str
    at: datetime
    url: str


@dataclass(frozen=True)
class PullRequest:
    number: int
    title: str
    repo: str
    author: str
    is_bot: bool
    draft: bool
    updated: datetime
    url: str


@dataclass(frozen=True)
class Snapshot:
    commits: list[Commit]
    prs: list[PullRequest]
    pr_total: int  # can exceed len(prs) when there are more than one page
    signed_in: bool
    fetched: datetime


def find_token() -> str | None:
    """Use GH_TOKEN or GITHUB_TOKEN, else the GitHub CLI's sign-in, else nothing."""
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):
        if token := os.environ.get(name, "").strip():
            return token
    try:
        result = subprocess.run(
            ["gh", "auth", "token", "--hostname", "github.com"],
            capture_output=True,
            text=True,
            timeout=10,
            # Without this, a console window flashes up on Windows at every refresh.
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() or None if result.returncode == 0 else None


def _get(path: str, params: dict[str, object], token: str | None) -> dict:
    request = urllib.request.Request(f"{API}{path}?{urllib.parse.urlencode(params)}")
    request.add_header("Accept", "application/vnd.github+json")
    request.add_header("User-Agent", "gh-desk-widget")
    if token:
        # "Unredirected" keeps the token from following a redirect to another host.
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 401:
            raise GitHubError("GitHub sign-in expired. Run: gh auth login") from error
        if error.code in (403, 429):
            raise GitHubError("GitHub rate limit reached, will retry") from error
        if error.code == 422:
            raise GitHubError("GitHub doesn't know that user") from error
        raise GitHubError(f"GitHub returned an error ({error.code})") from error
    except (OSError, ValueError) as error:
        raise GitHubError("Can't reach GitHub, will retry") from error


def _when(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(timezone.utc)


def parse_commit(item: dict) -> Commit:
    commit = item["commit"]
    lines = commit["message"].strip().splitlines()
    return Commit(
        sha=item["sha"][:7],
        message=lines[0] if lines else "(no message)",
        repo=item["repository"]["name"],
        at=_when(commit["author"]["date"]),
        url=item["html_url"],
    )


def parse_pr(item: dict) -> PullRequest:
    user = item.get("user") or {}  # null when the author deleted their account
    login = user.get("login", "ghost")
    return PullRequest(
        number=item["number"],
        title=item["title"],
        repo=item["repository_url"].rsplit("/", 1)[-1],
        author=login.removesuffix("[bot]"),
        is_bot=user.get("type") == "Bot" or login.endswith("[bot]"),
        draft=bool(item.get("draft")),
        updated=_when(item["updated_at"]),
        url=item["html_url"],
    )


def fetch(user: str, commit_count: int) -> Snapshot:
    token = find_token()
    commits = _get(
        "/search/commits",
        {"q": f"author:{user}", "sort": "author-date", "order": "desc", "per_page": commit_count},
        token,
    )

    # PRs in the user's own repos (from anyone), plus PRs the user opened elsewhere.
    in_own_repos, elsewhere = (
        _get(
            "/search/issues",
            {"q": f"is:pr is:open archived:false {scope}", "sort": "updated", "order": "desc", "per_page": PAGE_SIZE},
            token,
        )
        for scope in (f"user:{user}", f"author:{user} -user:{user}")
    )
    prs = [parse_pr(item) for item in in_own_repos["items"] + elsewhere["items"]]
    prs.sort(key=lambda pr: pr.updated, reverse=True)

    return Snapshot(
        commits=[parse_commit(item) for item in commits["items"]],
        prs=prs,
        pr_total=in_own_repos["total_count"] + elsewhere["total_count"],
        signed_in=token is not None,
        fetched=datetime.now(timezone.utc),
    )


def ago(at: datetime, now: datetime) -> str:
    minutes = max(0, int((now - at).total_seconds() // 60))
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return f"{minutes}m ago"
    if minutes < 24 * 60:
        return f"{minutes // 60}h ago"
    return f"{minutes // (24 * 60)}d ago"
