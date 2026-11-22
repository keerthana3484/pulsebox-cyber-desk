import subprocess
import re
import os

git = r"C:\Program Files\Git\cmd\git.exe"
if not os.path.exists(git):
    git = "git"

# 1. Get all commit hashes
res = subprocess.run([git, "rev-list", "--all"], capture_output=True, text=True)
commits = [c.strip() for c in res.stdout.splitlines() if c.strip()]
print(f"Total commits in git history: {len(commits)}")

# Patterns to detect secrets
patterns = {
    "GITHUB_TOKEN_GHP": re.compile(r"ghp_[a-zA-Z0-9]{36,}"),
    "GITHUB_TOKEN_PAT": re.compile(r"github_pat_[a-zA-Z0-9_]{82,}"),
    "AWS_ACCESS_KEY": re.compile(r"(?:AKIA|ABIA|ACCA|ASIA)[0-9A-Z]{16}"),
    "AWS_SECRET_KEY": re.compile(r"(?i)aws_secret_access_key\s*=\s*[a-zA-Z0-9/+=]{40}"),
    "ADMIN_PASSWORD": re.compile(r"(?i)(?:ADMIN_PASSWORD|admin_password)\s*[:=]\s*['\"]?([^'\"\s]+)"),
    "AGENT_TOKEN": re.compile(r"(?i)(?:agent_token|AGENT_TOKEN)\s*[:=]\s*['\"]?([^'\"\s]+)"),
    "WIFI_PASSWORD": re.compile(r"(?i)(?:WIFI_PASSWORD|wifi_pass|wifi_password)\s*[:=]\s*['\"]?([^'\"\s]+)")
}

sensitive_file_patterns = [
    re.compile(r"(^|/)\.env$"),
    re.compile(r"(^|/)secrets\.h$"),
    re.compile(r"(^|/)agent/config\.json$"),
    re.compile(r".*\.db$"),
    re.compile(r"(^|/)data/.*")
]

findings = []

for commit in commits:
    # 1. Check all files present in tree
    tree_res = subprocess.run([git, "ls-tree", "-r", "--name-only", commit], capture_output=True, text=True)
    files = tree_res.stdout.splitlines()
    for f in files:
        for p in sensitive_file_patterns:
            if p.search(f):
                findings.append({
                    "commit": commit,
                    "file": f,
                    "type": f"COMMITTED_SENSITIVE_FILE ({os.path.basename(f)})"
                })

    # 2. Check full diff of the commit
    diff_res = subprocess.run([git, "show", commit], capture_output=True, text=True, errors="replace")
    current_file = "unknown"
    for line in diff_res.stdout.splitlines():
        if line.startswith("+++ b/"):
            current_file = line[6:]
        elif line.startswith("+") and not line.startswith("+++"):
            for p_name, p_regex in patterns.items():
                m = p_regex.search(line)
                if m:
                    # Filter benign example values
                    val = line.strip().lower()
                    if any(x in val for x in ["example", "placeholder", "your_", "default", "none", "secret_token_change"]):
                        continue
                    findings.append({
                        "commit": commit,
                        "file": current_file,
                        "type": p_name
                    })

# Also check all git objects (loose and packed blobs in the repo)
print(f"Scanning all git blobs across all packfiles and loose objects...")
rev_res = subprocess.run([git, "rev-list", "--objects", "--all"], capture_output=True, text=True)
for item in rev_res.stdout.splitlines():
    parts = item.strip().split(None, 1)
    if len(parts) == 2:
        obj_sha, file_path = parts[0], parts[1]
        for p in sensitive_file_patterns:
            if p.search(file_path):
                findings.append({
                    "commit": f"blob:{obj_sha[:8]}",
                    "file": file_path,
                    "type": f"SENSITIVE_OBJECT_IN_HISTORY ({file_path})"
                })

print("\n=== SCAN RESULTS ===")
print(f"Total findings: {len(findings)}")
unique_findings = []
seen = set()
for item in findings:
    key = (item["commit"], item["file"], item["type"])
    if key not in seen:
        seen.add(key)
        unique_findings.append(item)

for item in unique_findings:
    c_hash = item["commit"] if len(item["commit"]) <= 12 else item["commit"][:8]
    print(f"Commit/Object: {c_hash} | File: {item['file']} | Secret Type: {item['type']}")

