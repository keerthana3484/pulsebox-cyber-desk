import os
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

res = requests.get(f"https://api.github.com/repos/{owner}/{repo}/contents/frontend/package.json", headers=headers)
if res.status_code == 200:
    dl = res.json().get("download_url")
    print(requests.get(dl, headers=headers).text)
else:
    print(f"Failed: {res.status_code}")

