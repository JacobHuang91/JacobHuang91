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
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
REPOS_FILE = REPO_ROOT / ".github" / "stats" / "repos.txt"
README_FILE = REPO_ROOT / "README.md"

START_MARKER = "<!-- STATS:START -->"
END_MARKER = "<!-- STATS:END -->"

API_BASE = "https://api.github.com"
AUTHOR = "JacobHuang91"
# GitHub's own colors for PR states.
STATUS_BADGES = {
    "merged": "![Merged](https://img.shields.io/badge/Merged-8250df)",
    "open": "![Open](https://img.shields.io/badge/Open-1a7f37)",
}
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


def fetch_repo_stats(full_name, role):
    info = api_get(f"/repos/{full_name}")
    return {
        "full_name": full_name,
        "name": info.get("name", full_name.split("/")[-1]),
        "url": info.get("html_url", f"https://github.com/{full_name}"),
        "stars": info.get("stargazers_count", 0),
        "forks": info.get("forks_count", 0),
        "archived": info.get("archived", False),
        "description": (info.get("description") or "").strip(),
        "role": role,
    }


def fetch_pull_requests(full_name):
    """Returns AUTHOR's open and merged PRs in a repo, newest first."""
    query = f"repo:{full_name}+type:pr+author:{AUTHOR}"
    result = api_get(f"/search/issues?q={query}&sort=created&order=desc&per_page=100")
    prs = []
    for item in result["items"]:
        merged_at = item["pull_request"].get("merged_at")
        if item["state"] == "closed" and not merged_at:
            continue
        prs.append(
            {
                "title": item["title"],
                "url": item["html_url"],
                "status": "merged" if merged_at else "open",
                "merged_on": merged_at[:10] if merged_at else "",
            }
        )
    return prs


def render_contributions(repos):
    """One table across all contributor repos, a row per PR."""
    lines = [
        "| Repository | Pull Request | Status | Merged On |",
        "| --- | --- | --- | --- |",
    ]
    for r in sorted(repos, key=lambda r: (r["archived"], -r["stars"])):
        name = f"[{r['name']}]({r['url']})"
        # Open PRs first, merged after; newest first within each group.
        for pr in sorted(r["pull_requests"], key=lambda p: p["status"] == "merged"):
            title = pr["title"]
            for char in "[]|":
                title = title.replace(char, "\\" + char)
            link = f"[{title}]({pr['url']})"
            lines.append(f"| {name} | {link} | {STATUS_BADGES[pr['status']]} | {pr['merged_on']} |")
            name = ""  # name the repo only on its first row
    return lines


def render_table(repos):
    lines = [
        "| Repository | Stars | Forks |",
        "| --- | ---: | ---: |",
    ]
    for r in sorted(repos, key=lambda r: (r["archived"], -r["stars"])):
        name = f"[{r['name']}]({r['url']})"
        if r["archived"]:
            name += " _(archived)_"
        lines.append(f"| {name} | {r['stars']:,} | {r['forks']:,} |")
    return lines


def render_repositories(repo_stats):
    creator_repos = [r for r in repo_stats if r["role"] == "creator"]
    contributor_repos = [r for r in repo_stats if r["role"] == "contributor"]
    # Totals cover creator repos only: an upstream project's stars aren't ours.
    total_stars = sum(r["stars"] for r in creator_repos)
    total_forks = sum(r["forks"] for r in creator_repos)

    updated = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    lines = [
        f"**{total_stars:,}** stars · **{total_forks:,}** forks · **{len(creator_repos)}** repositories "
        f"_(last updated {updated})_",
    ]

    if creator_repos:
        lines += ["", "**Created & Maintained**", ""]
        lines += render_table(creator_repos)

    if contributor_repos:
        lines += ["", "**Contributed To**", ""]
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
        if role == "contributor":
            stats["pull_requests"] = fetch_pull_requests(full_name)
        repo_stats.append(stats)

    update_readme(render_repositories(repo_stats))
    print(f"Updated README.md with stats for {len(repo_stats)} repos", file=sys.stderr)


if __name__ == "__main__":
    main()
