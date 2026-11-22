import os
import sys
import json
import requests

token = None
with open(".env", "r", encoding="utf-8") as f:
    for line in f:
        if line.strip().startswith("GITHUB_READ_TOKEN="):
            token = line.strip().split("=", 1)[1].strip().strip('"').strip("'")
            break

headers = {
    "Authorization": f"Bearer {token}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "PulseBox-Inspector/1.0"
}

owner = "keerthana3484"
repo = "pulsebox-cyber-desk"

# 1. Fetch failing step logs from Job 134279919191
job_id = 134279919191
log_url = f"https://api.github.com/repos/{owner}/{repo}/actions/jobs/{job_id}/logs"
res = requests.get(log_url, headers=headers)
if res.status_code == 200:
    lines = res.text.splitlines()
    print(f"Total log lines: {len(lines)}")
    # Print the last 60 lines or lines around npm audit failure
    print("\n=== Job Log Output (Tail) ===")
    for line in lines[-60:]:
        print(line)
else:
    print(f"Logs request returned: {res.status_code}")

# 2. Fetch the workflow file definition
wf_url = f"https://api.github.com/repos/{owner}/{repo}/contents/.github/workflows"
res_wf = requests.get(wf_url, headers=headers)
if res_wf.status_code == 200:
    for item in res_wf.json():
        print(f"\n=== Workflow File: {item.get('name')} ===")
        dl_url = item.get("download_url")
        content_res = requests.get(dl_url, headers=headers)
        print(content_res.text)

