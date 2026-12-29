#!/usr/bin/env python3
"""Update README.md with a stats table for a hand-picked list of repos.

Unlike contribution-graph-based tools, this reads an explicit list of
"owner/repo" entries (see .github/stats/repos.txt), so it also works for
repos the account contributes to but does not own, or contributed to under
a different GitHub account.
"""

import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parents[2]
REPOS_FILE = REPO_ROOT / ".github" / "stats" / "repos.txt"
README_FILE = REPO_ROOT / "README.md"

START_MARKER = "<!-- STATS:START -->"
END_MARKER = "<!-- STATS:END -->"

API_BASE = "https://api.github.com"
# Dates on the profile are shown in US Pacific time.
LOCAL_TZ = ZoneInfo("America/Los_Angeles")
# Every account whose commits and PRs count as mine (lowercase).
MY_LOGINS = ("jacobhuang91", "xinghaohuang91")
# Leading title tags that are safe to hide. Others, such as [WIP], stay.
HIDDEN_TAGS = ("Bugfix", "Feature", "Feat", "Fix", "Docs")
TOKEN = os.environ.get("GITHUB_TOKEN") or os.environ.get("ACCESS_TOKEN")


def read_repo_list():
    """Returns a list of (full_name, role), role being "creator" or "contributor"."""
    repos = []
    for line in REPOS_FILE.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        full_name = parts[0]
        role = parts[1] if len(parts) > 1 else "creator"
        repos.append((full_name, role))
    return repos


def api_get(path):
    req = urllib.request.Request(f"{API_BASE}{path}")
    req.add_header("Accept", "application/vnd.github+json")
    if TOKEN:
        req.add_header("Authorization", f"Bearer {TOKEN}")
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read())


def fetch_commit_stats(full_name):
    """Returns (my commits on the default branch, my rank by commits)."""
    contributors = api_get(f"/repos/{full_name}/contributors?per_page=100")
    mine = 0
    others = []
    for c in contributors:
        if c.get("login", "").lower() in MY_LOGINS:
            mine += c["contributions"]
        elif c.get("type") != "Bot":
            others.append(c["contributions"])
    # A tie counts against me, so "Top 1" means strictly the most.
    rank = 1 + sum(n >= mine for n in others) if mine else None
    return mine, rank


def fetch_repo_stats(full_name, role):
    info = api_get(f"/repos/{full_name}")
    return {
        "full_name": full_name,
        "name": info.get("name", full_name.split("/")[-1]),
        "url": info.get("html_url", f"https://github.com/{full_name}"),
        "stars": info.get("stargazers_count", 0),
        "archived": info.get("archived", False),
        "description": (info.get("description") or "").strip(),
        "role": role,
    }


def local_date(timestamp):
    """Converts an API timestamp such as 2026-01-02T01:00:00Z to a local date."""
    moment = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    return moment.astimezone(LOCAL_TZ).strftime("%Y-%m-%d")


def fetch_pull_requests(full_name):
    """Returns my open and merged PRs in a repo, newest first."""
    items = []
    for login in MY_LOGINS:
        query = f"repo:{full_name}+type:pr+author:{login}"
        result = api_get(f"/search/issues?q={query}&per_page=100")
        items += result["items"]

    prs = []
    for item in sorted(items, key=lambda i: i["created_at"], reverse=True):
        merged_at = item["pull_request"].get("merged_at")
        if item["state"] == "closed" and not merged_at:
            continue
        prs.append(
            {
                "title": item["title"],
                "url": item["html_url"],
                "status": "merged" if merged_at else "open",
                "merged_on": local_date(merged_at) if merged_at else "",
            }
        )
    return prs


def status_badge(pr):
    """A badge in GitHub's PR colors; a merged one carries its date."""
    if pr["status"] == "open":
        return "![Open](https://img.shields.io/badge/Open-1a7f37)"
    day = datetime.strptime(pr["merged_on"], "%Y-%m-%d")
    text = f"Merged {day:%b} {day.day}, {day.year}"
    return f"![{text}](https://img.shields.io/badge/{urllib.parse.quote(text)}-8250df)"


def format_title(title):
    """Hides routine leading tags and escapes what Markdown would eat."""
    tags = "|".join(HIDDEN_TAGS)
    short = re.sub(rf"^(\[(?:{tags})\]\s*)+", "", title, flags=re.IGNORECASE)
    title = short or title
    title = title.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    for char in "[]|":
        title = title.replace(char, "\\" + char)
    return title


def render_contributions(repos):
    """One table across all contributor repos, a row per PR."""
    lines = [
        "| Repository | Pull Request | Status |",
        "| --- | --- | --- |",
    ]
    for r in sorted(repos, key=lambda r: (r["archived"], -r["stars"])):
        name = f"[{r['name']}]({r['url']})"
        # Open PRs first, merged after; newest first within each group.
        for pr in sorted(r["pull_requests"], key=lambda p: p["status"] == "merged"):
            title = format_title(pr["title"])
            link = f"[{title}]({pr['url']})"
            lines.append(f"| {name} | {link} | {status_badge(pr)} |")
            name = ""  # name the repo only on its first row
    return lines


# Gold, silver, bronze. Ranks below third get no badge.
RANK_COLORS = {1: "bf8700", 2: "8c959f", 3: "a0522d"}


def format_commits(repo):
    commits = f"{repo['commits']:,}"
    rank = repo["rank"]
    if rank not in RANK_COLORS:
        return commits
    badge = f"![Top {rank}](https://img.shields.io/badge/Top%20{rank}-{RANK_COLORS[rank]})"
    return f"{badge} {commits}"


def render_table(repos):
    lines = [
        "| Repository | Stars | My Commits |",
        "| --- | ---: | ---: |",
    ]
    for r in sorted(repos, key=lambda r: (r["archived"], -r["stars"])):
        name = f"[{r['name']}]({r['url']})"
        if r["archived"]:
            name += " _(archived)_"
        lines.append(f"| {name} | {r['stars']:,} | {format_commits(r)} |")
    return lines


def render_repositories(repo_stats):
    creator_repos = [r for r in repo_stats if r["role"] == "creator"]
    contributor_repos = [r for r in repo_stats if r["role"] == "contributor"]
    # Totals cover creator repos only: an upstream project's stars aren't ours.
    total_stars = sum(r["stars"] for r in creator_repos)

    updated = datetime.now(LOCAL_TZ).strftime("%Y-%m-%d")
    lines = [
        f"**{total_stars:,}** stars · **{len(creator_repos)}** repositories "
        f"_(last updated {updated})_",
    ]

    if creator_repos:
        lines += ["", "**Maintainer**", ""]
        lines += render_table(creator_repos)

    if any(r["pull_requests"] for r in contributor_repos):
        lines += ["", "**Open Source Contributions**", ""]
        lines += render_contributions(contributor_repos)

    return "\n".join(lines)


def update_readme(table_markdown):
    content = README_FILE.read_text()
    if START_MARKER not in content or END_MARKER not in content:
        print(
            f"README.md is missing {START_MARKER} / {END_MARKER} markers",
            file=sys.stderr,
        )
        sys.exit(1)

    pattern = re.compile(
        re.escape(START_MARKER) + r".*?" + re.escape(END_MARKER), re.DOTALL
    )
    replacement = f"{START_MARKER}\n{table_markdown}\n{END_MARKER}"
    README_FILE.write_text(pattern.sub(replacement, content))


def main():
    repos = read_repo_list()
    if not repos:
        print("No repos listed in .github/stats/repos.txt", file=sys.stderr)
        sys.exit(1)

    repo_stats = []
    for full_name, role in repos:
        print(f"Fetching {full_name}...", file=sys.stderr)
        stats = fetch_repo_stats(full_name, role)
        if role == "creator":
            stats["commits"], stats["rank"] = fetch_commit_stats(full_name)
        else:
            stats["pull_requests"] = fetch_pull_requests(full_name)
        repo_stats.append(stats)

    update_readme(render_repositories(repo_stats))
    print(f"Updated README.md with stats for {len(repo_stats)} repos", file=sys.stderr)


if __name__ == "__main__":
    main()
