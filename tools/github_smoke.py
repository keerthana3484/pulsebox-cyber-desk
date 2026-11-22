#!/usr/bin/env python3
"""
PulseBox Desk — GitHub Smoke Tool (tools/github_smoke.py)
Computes and prints real GitHub status, streak, 5-dot deploy history,
and rate limit remaining for all configured projects.

SECURITY GUARANTEE: Never prints or logs the raw GITHUB_READ_TOKEN.
NOT part of the automated pytest test suite.
"""

import os
import sys
from pathlib import Path
from dotenv import load_dotenv

# Ensure backend directory is in sys.path
backend_dir = Path(__file__).resolve().parent.parent / "backend"
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

# Load .env
load_dotenv()

from config import Config
from projects_config import load_projects_config
from providers.github_provider import GitHubRealProvider

def main():
    token = os.getenv("GITHUB_READ_TOKEN") or os.getenv("GITHUB_TOKEN") or ""
    author = os.getenv("GITHUB_AUTHOR") or os.getenv("GITHUB_USERNAME") or ""
    timezone_name = os.getenv("GITHUB_TIMEZONE") or "Asia/Kolkata"
    
    if not token:
        print("[ERROR] GITHUB_READ_TOKEN is not configured. Set GITHUB_READ_TOKEN in .env or environment.")
        sys.exit(1)

    projects_path = Config.get_projects_file_path()
    try:
        project_configs = load_projects_config(projects_path)
    except Exception as e:
        print(f"[ERROR] Failed to load projects configuration: {e}")
        sys.exit(1)

    print("================================================================================")
    print("📟 PULSEBOX DESK — GITHUB TELEMETRY SMOKE TEST")
    print(f"Timezone: {timezone_name} | Author Filter: {author or '(all authors)'}")
    print(f"Projects Config: {projects_path} ({len(project_configs)} tracked)")
    print("================================================================================")

    provider = GitHubRealProvider(
        token=token,
        author=author,
        timezone_name=timezone_name,
        projects=project_configs,
        auto_start_poller=False
    )

    results = []
    for cfg in project_configs:
        print(f"--> Polling {cfg.id} ({cfg.repo})...", end=" ", flush=True)
        try:
            model = provider._poll_single_project(cfg)
            history_repr = " ".join([
                "🟢" if s == "success" else ("🔴" if s == "failure" else "⚪")
                for s in model.deploy_history
            ])
            results.append({
                "id": model.id,
                "name": model.name,
                "type": model.type.value if hasattr(model.type, "value") else str(model.type),
                "status": model.status.value if hasattr(model.status, "value") else str(model.status),
                "mood": model.mascot_mood.value if hasattr(model.mascot_mood, "value") else str(model.mascot_mood),
                "streak": f"{model.streak}d",
                "history": history_repr,
                "raw_history": model.deploy_history,
                "stale": model.stale
            })
            print("OK")
        except Exception as e:
            print(f"FAILED ({e})")
            results.append({
                "id": cfg.id,
                "name": cfg.name,
                "type": cfg.type.value,
                "status": "ERROR",
                "mood": "PANIC",
                "streak": "0d",
                "history": "⚪ ⚪ ⚪ ⚪ ⚪",
                "raw_history": ["no_data"] * 5,
                "stale": True,
                "error": str(e)
            })

    print("\n" + "-" * 80)
    print(f"{'PROJECT':<14} | {'TYPE':<11} | {'STATUS':<7} | {'MOOD':<8} | {'STREAK':<6} | {'5-DOT DEPLOY HISTORY'}")
    print("-" * 80)
    for r in results:
        print(f"{r['name']:<14} | {r['type']:<11} | {r['status']:<7} | {r['mood']:<8} | {r['streak']:<6} | {r['history']} ({r['raw_history']})")
    print("-" * 80)

    # Rate Limit Report
    admin_status = provider.get_status()
    print(f"\n📊 GitHub API Rate Limit Remaining: {admin_status.get('rate_limit_remaining')} / {admin_status.get('rate_limit_limit')}")
    if admin_status.get("last_error_reason"):
        print(f"⚠️ Last Error Reason: {admin_status.get('last_error_reason')}")
    print("================================================================================\n")

if __name__ == "__main__":
    main()
