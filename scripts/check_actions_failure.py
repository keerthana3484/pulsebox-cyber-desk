import os
import sys
import json
import requests

# Load token from .env without printing it
token = None
if os.path.exists(".env"):
    with open(".env", "r", encoding="utf-8") as f:
        for line in f:
            if line.strip().startswith("GITHUB_READ_TOKEN="):
                token = line.strip().split("=", 1)[1].strip().strip('"').strip("'")
                break

if not token:
    print("ERROR: GITHUB_READ_TOKEN missing in .env")
    sys.exit(1)

headers = {
    "Authorization": f"Bearer {token}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "PulseBox-Inspector/1.0"
}

owner = "keerthana3484"
repo = "pulsebox-cyber-desk"

# 1. Fetch workflow runs
url = f"https://api.github.com/repos/{owner}/{repo}/actions/runs"
res = requests.get(url, headers=headers, timeout=10)
if res.status_code != 200:
    print(f"Failed to fetch workflow runs: HTTP {res.status_code} - {res.text}")
    sys.exit(1)

data = res.json()
runs = data.get("workflow_runs", [])
print(f"Total workflow runs fetched: {len(runs)}")

if not runs:
    print("No workflow runs found.")
    sys.exit(0)

# Sort runs by created_at descending
runs.sort(key=lambda r: r.get("created_at", ""), reverse=True)

latest_run = runs[0]
print(f"\n--- Latest Workflow Run ---")
print(f"ID: {latest_run.get('id')}")
print(f"Name: {latest_run.get('name')}")
print(f"Event: {latest_run.get('event')}")
print(f"Status: {latest_run.get('status')}")
print(f"Conclusion: {latest_run.get('conclusion')}")
print(f"Created At: {latest_run.get('created_at')}")
print(f"Head Branch: {latest_run.get('head_branch')}")
print(f"Head SHA: {latest_run.get('head_sha')}")
print(f"HTML URL: {latest_run.get('html_url')}")

run_id = latest_run.get("id")

# 2. Fetch jobs for latest run
jobs_url = f"https://api.github.com/repos/{owner}/{repo}/actions/runs/{run_id}/jobs"
jobs_res = requests.get(jobs_url, headers=headers, timeout=10)
if jobs_res.status_code == 200:
    jobs_data = jobs_res.json()
    jobs = jobs_data.get("jobs", [])
    print(f"\nTotal jobs in this run: {len(jobs)}")
    for j in jobs:
        print(f"\nJob ID: {j.get('id')} | Name: {j.get('name')} | Conclusion: {j.get('conclusion')}")
        steps = j.get("steps", [])
        for s in steps:
            print(f"  Step [{s.get('number')}]: {s.get('name')} -> {s.get('conclusion')}")
            if s.get("conclusion") == "failure":
                print(f"    *** FAILED STEP: {s.get('name')} ***")
else:
    print(f"Failed to fetch jobs: HTTP {jobs_res.status_code}")

