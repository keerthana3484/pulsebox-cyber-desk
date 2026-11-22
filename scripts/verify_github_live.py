#!/usr/bin/env python3
"""
PulseBox Cyber Desk - Real GitHub Verification Script (Stage 1)

Verifies real read-only GitHub API connectivity, workflow runs, commit history,
and author-filtered streak calculations strictly in Asia/Kolkata (IST) timezone.

Security Guardrails:
- Strictly read-only GET requests (Contents: Read, Actions: Read).
- Token is NEVER printed, logged, or echoed.
- Uses python-dotenv to read .env configuration safely.
"""

import os
import sys
import argparse
from datetime import datetime, timezone, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from typing import Optional, List, Dict, Any, Tuple

# Ensure backend directory is in sys.path
backend_dir = Path(__file__).resolve().parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

# Attempt to load .env safely
try:
    from dotenv import load_dotenv
    root_env = Path(__file__).resolve().parent.parent / ".env"
    if root_env.exists():
        load_dotenv(root_env)
except ImportError:
    pass

from providers.github_provider import GitHubRealProvider
from projects_config import ProjectConfig
from models import ProjectType, ProjectStatus, MascotMood


def mask_token(token: Optional[str]) -> str:
    """Masks a token for safe terminal output."""
    if not token:
        return "<none>"
    if len(token) <= 8:
        return "***"
    return f"{token[:4]}...{token[-4:]} ({len(token)} chars)"


def print_step(title: str):
    print(f"\n{'='*70}\n[STEP] {title}\n{'='*70}")


def main():
    parser = argparse.ArgumentParser(description="Verify Real GitHub API & Asia/Kolkata Streak Math")
    parser.add_argument("--repo", type=str, help="Repository in 'owner/repo' format (e.g. octocat/Hello-World)")
    parser.add_argument("--author", type=str, help="GitHub username to filter streak commits")
    parser.add_argument("--branch", type=str, default="main", help="Default branch (default: main)")
    args = parser.parse_args()

    print_step("1. Environment & Configuration Check")
    use_mocks = os.getenv("USE_MOCKS", "true").lower() in ("true", "1", "yes")
    token = os.getenv("GITHUB_READ_TOKEN", "").strip()
    author = args.author or os.getenv("GITHUB_AUTHOR", "").strip()
    repo_owner = os.getenv("GITHUB_REPO_OWNER", "").strip()
    repo_name = os.getenv("GITHUB_REPO_NAME", "").strip()
    tz_name = os.getenv("GITHUB_TIMEZONE", "Asia/Kolkata").strip()

    # Determine target repo
    target_repo = args.repo or ""
    if not target_repo and repo_owner and repo_name:
        target_repo = f"{repo_owner}/{repo_name}"

    print(f"  USE_MOCKS:           {use_mocks}")
    print(f"  GITHUB_READ_TOKEN:   {mask_token(token)}")
    print(f"  Target Repository:   {target_repo or '<not configured>'}")
    print(f"  Target Author:       {author or '<not configured>'}")
    print(f"  Timezone:            {tz_name}")

    if use_mocks:
        print("\n[!] WARNING: USE_MOCKS is currently 'true' in your environment.")
        print("    To run real live verification, pass USE_MOCKS=false:")
        print("    PowerShell:  $env:USE_MOCKS=\"false\"; python scripts/verify_github_live.py")
        print("    Bash:        USE_MOCKS=false python scripts/verify_github_live.py\n")

    if not token or token.startswith("ghp_example") or token.startswith("<"):
        print("\n[ERROR] Missing or placeholder GITHUB_READ_TOKEN.")
        print("\nHow to create a Fine-Grained Personal Access Token (Read-Only):")
        print("  1. In GitHub, go to: Settings -> Developer Settings -> Personal access tokens -> Fine-grained tokens.")
        print("  2. Click 'Generate new token'.")
        print("  3. Set Repository Access to 'Only select repositories' and select your project.")
        print("  4. Set Permissions (Read-Only):")
        print("     - Actions: Read-only (required to check workflow status)")
        print("     - Contents: Read-only (required to read commit history)")
        print("     - Metadata: Read-only (default)")
        print("  5. Copy the generated token into your .env file:")
        print("     GITHUB_READ_TOKEN=github_pat_...")
        sys.exit(1)

    if not target_repo or "/" not in target_repo:
        print("\n[ERROR] Missing or invalid target repository.")
        print("  Provide via argument:  python scripts/verify_github_live.py --repo owner/repo")
        print("  Or configure in .env:  GITHUB_REPO_OWNER=... and GITHUB_REPO_NAME=...")
        sys.exit(1)

    print_step("2. Querying Live GitHub API (Read-Only)")
    owner, name = target_repo.split("/", 1)
    test_proj = ProjectConfig(
        id="live-verify",
        name=name[:14],
        repo=target_repo,
        default_branch=args.branch,
        type=ProjectType.GITHUB_ONLY,
        monthly_budget=100.0
    )

    provider = GitHubRealProvider(
        token=token,
        author=author,
        timezone_name=tz_name,
        projects=[test_proj],
        auto_start_poller=False
    )

    print(f"  Connecting to GitHub API for repo '{target_repo}' on branch '{args.branch}'...")
    try:
        results = provider.poll_once()
        project_model = results.get("live-verify")
        if not project_model:
            print("\n[ERROR] Polling returned no data for project.")
            if provider.last_error_reason:
                print(f"  Provider Error: {provider.last_error_reason}")
            sys.exit(1)
    except Exception as e:
        print(f"\n[ERROR] Failed to query GitHub API: {e}")
        print("\nLikely Causes:")
        print("  1. Token permissions: Fine-grained token lacks 'Contents: Read' or 'Actions: Read' on this repository.")
        print("  2. Branch name: The branch might be 'master' instead of 'main'. (Use --branch master).")
        print("  3. Repository privacy/name: The repository name or owner might be misspelled or private without token access.")
        sys.exit(1)

    # Fetch commits directly to present the detailed IST tables
    try:
        ist_tz = ZoneInfo("Asia/Kolkata")
    except Exception:
        ist_tz = timezone(timedelta(hours=5, minutes=30))

    now_dt = datetime.now(timezone.utc)
    since_iso = (now_dt - timedelta(days=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
    commits_url = (
        f"{provider.base_url}/repos/{target_repo}/commits"
        f"?sha={args.branch}&since={since_iso}&per_page=100"
    )
    commits, _ = provider._fetch_paginated_commits(commits_url)

    now_ist = datetime.now(timezone.utc).astimezone(ist_tz)
    today_ist = now_ist.date()
    yesterday_ist = today_ist - timedelta(days=1)

    print_step("3. Asia/Kolkata (IST) Streak Math & Breakdown")
    print(f"  Reference Server Time (IST): {now_ist.strftime('%Y-%m-%d %H:%M:%S %Z')}")
    print(f"  Today (IST):                 {today_ist}")
    print(f"  Yesterday (IST):             {yesterday_ist}")
    print(f"  Filtered Author:             {author or '<all authors>'}")
    print(f"  Total Recent Commits Read:   {len(commits)}")

    # Parse and group author commits by IST date
    author_commits_by_date: Dict[Any, int] = {}
    other_commits_by_date: Dict[Any, int] = {}
    target_author_clean = author.lower() if author else ""

    for c in commits:
        if not isinstance(c, dict):
            continue
        c_author = c.get("author", {}).get("login", "") if c.get("author") else ""
        c_committer = c.get("committer", {}).get("login", "") if c.get("committer") else ""
        c_name = c.get("commit", {}).get("author", {}).get("name", "") if c.get("commit") else ""

        is_author_match = True
        if target_author_clean:
            is_author_match = (
                c_author.lower() == target_author_clean or
                c_committer.lower() == target_author_clean or
                c_name.lower() == target_author_clean
            )

        c_info = c.get("commit", {})
        d_str = c_info.get("author", {}).get("date") or c_info.get("committer", {}).get("date")
        if d_str:
            d_ist = provider._parse_iso_to_ist_date(d_str)
            if d_ist:
                if is_author_match:
                    author_commits_by_date[d_ist] = author_commits_by_date.get(d_ist, 0) + 1
                else:
                    other_commits_by_date[d_ist] = other_commits_by_date.get(d_ist, 0) + 1

    print("\n  Daily Commit Distribution in Asia/Kolkata (Last 14 Days):")
    print("  " + "-" * 62)
    print(f"  {'Date (IST)':<14} | {'Author Commits':<16} | {'Other Commits':<14} | {'Status'}")
    print("  " + "-" * 62)

    for i in range(14):
        d_check = today_ist - timedelta(days=i)
        a_cnt = author_commits_by_date.get(d_check, 0)
        o_cnt = other_commits_by_date.get(d_check, 0)
        status_label = "ACTIVE" if a_cnt > 0 else "EMPTY"
        tag = ""
        if d_check == today_ist:
            tag = " [TODAY]"
        elif d_check == yesterday_ist:
            tag = " [YESTERDAY]"
        print(f"  {str(d_check):<14} | {a_cnt:<16} | {o_cnt:<14} | {status_label}{tag}")
    print("  " + "-" * 62)

    # Calculate streak
    calculated_streak = provider.calculate_streak(commits, args.branch, now_dt=now_ist)
    print(f"\n  Streak Calculation Rule:")
    if today_ist in author_commits_by_date:
        print(f"  -> Author committed TODAY in IST ({author_commits_by_date[today_ist]} commit(s)).")
        print(f"  -> Streak counts consecutive days backward starting from TODAY.")
    elif yesterday_ist in author_commits_by_date:
        print(f"  -> Author has not yet committed today, but committed YESTERDAY in IST.")
        print(f"  -> Streak is preserved and counts consecutive days backward starting from YESTERDAY.")
    else:
        print(f"  -> Neither today nor yesterday has author commits in IST. Streak resets to 0.")

    print(f"\n  => RESULTING CALCULATED STREAK: {calculated_streak} DAY(S)")

    print_step("4. Workflow Runs & 5-Dot Deploy Strip (Default Branch Only, Excl. PRs & Dependabot)")
    runs_url = f"{provider.base_url}/repos/{target_repo}/actions/runs?branch={args.branch}&per_page=30"
    runs_resp = provider._get_conditional(runs_url)
    workflow_runs = []
    if runs_resp.status_code in (200, 304):
        runs_data = provider._get_response_data(runs_url, runs_resp)
        workflow_runs = runs_data.get("workflow_runs", [])

    filtered_runs = provider.filter_workflow_runs(workflow_runs, default_branch=args.branch)
    ci_status, deploy_history = provider.determine_ci_status(filtered_runs, default_branch=args.branch)
    print(f"  Total Recent Runs Queried: {len(workflow_runs)}")
    print(f"  Qualifying Runs on '{args.branch}' (excl. PRs & Dependabot): {len(filtered_runs)}")
    print(f"  CI Status: {ci_status.value}")
    print(f"  Deploy History (Oldest -> Newest, 5 slots):")
    for idx, dot in enumerate(deploy_history):
        symbol = "[OK]" if dot == "success" else ("[FAIL]" if dot == "failure" else "[-]")
        print(f"    Slot {idx+1}: {symbol:<6} ({dot})")

    print_step("5. Overall Real Project Model for Physical Device")
    print(f"  Project ID:     {project_model.id}")
    print(f"  Display Name:   {project_model.name}")
    print(f"  Status:         {project_model.status.value}")
    print(f"  Mascot Mood:    {project_model.mascot_mood.value}")
    print(f"  Streak (Flame): {project_model.streak}")
    print(f"  Deploy History: {project_model.deploy_history}")
    print(f"  Uncommitted:    {project_model.has_uncommitted}")

    print_step("6. Last 10 Commits in Asia/Kolkata (IST)")
    last_10 = commits[:10]
    if not last_10:
        print("  No commits found on branch.")
    else:
        for idx, c in enumerate(last_10, 1):
            sha = c.get("sha", "")[:8]
            c_info = c.get("commit", {})
            msg = (c_info.get("message") or "").splitlines()[0][:50]
            d_raw = c_info.get("author", {}).get("date") or c_info.get("committer", {}).get("date") or ""
            
            # Format IST
            ist_str = "Unknown"
            if d_raw:
                try:
                    dt_utc = datetime.fromisoformat(d_raw.replace("Z", "+00:00"))
                    dt_ist = dt_utc.astimezone(ist_tz)
                    ist_str = dt_ist.strftime("%Y-%m-%d %H:%M:%S IST")
                except Exception:
                    ist_str = d_raw

            c_author_login = c.get("author", {}).get("login", "") if c.get("author") else ""
            c_git_name = c_info.get("author", {}).get("name", "")
            author_display = c_author_login or c_git_name or "Unknown"

            is_match = (
                not target_author_clean or
                c_author_login.lower() == target_author_clean or
                c_git_name.lower() == target_author_clean
            )
            match_tag = "[COUNTS]" if is_match else "[SKIPPED - OTHER AUTHOR]"

            print(f"  {idx:>2}. {sha} | {ist_str:<23} | {author_display:<16} | {match_tag:<24} | {msg}")

    print("\n" + "=" * 70)
    print("[SUCCESS] Live GitHub verification complete.")
    print("Compare the streak and commit counts above with your GitHub profile.")
    print("=" * 70)


if __name__ == "__main__":
    main()
