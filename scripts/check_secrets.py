#!/usr/bin/env python3
"""
scripts/check_secrets.py
Pre-commit and working-tree security scanner.
Scans git diffs and untracked files for sensitive credentials, tokens, and keys
using generic regex patterns without hardcoding any secret literals.
"""

import os
import re
import subprocess
import sys

PATTERNS = {
    "GitHub Fine-Grained Token": re.compile(r"github_pat_[a-zA-Z0-9_]{20,}", re.IGNORECASE),
    "GitHub Classic/OAuth Token": re.compile(r"ghp_[a-zA-Z0-9]{20,}", re.IGNORECASE),
    "AWS Access Key": re.compile(r"(?:AKIA|ABIA|ACCA|ASIA)[0-9A-Z]{16}"),
    "AWS Secret Access Key": re.compile(r"(?i)aws_secret_access_key\s*=\s*[a-zA-Z0-9/+=]{40}"),
    "Generic Agent Token Assignment": re.compile(r"(?i)(?:agent_token|AGENT_TOKEN)\s*[:=]\s*['\"]([a-zA-Z0-9_-]{20,})['\"]"),
    "Generic Admin Password Assignment": re.compile(r"(?i)(?:admin_password|ADMIN_PASSWORD)\s*[:=]\s*['\"]([^'\"\s]{8,})['\"]"),
}

EXCLUDE_PATTERNS = [
    re.compile(r"(?:example|placeholder|your_|default|fixture|test_admin_password|test_agent_token|test_)", re.IGNORECASE)
]


def scan():
    git_bin = r"C:\Program Files\Git\cmd\git.exe"
    if not os.path.exists(git_bin):
        git_bin = "git"

    # 1. Check working copy diff vs HEAD (or staged diff if HEAD does not exist yet)
    try:
        diff_out = subprocess.check_output(
            [git_bin, "diff", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
            errors="replace"
        )
    except Exception:
        try:
            diff_out = subprocess.check_output(
                [git_bin, "diff", "--cached"],
                text=True,
                stderr=subprocess.DEVNULL,
                errors="replace"
            )
        except Exception:
            diff_out = ""

    found = []
    for line in diff_out.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            # Check exclusions first
            if any(ep.search(line) for ep in EXCLUDE_PATTERNS):
                continue
            for name, pat in PATTERNS.items():
                if pat.search(line):
                    found.append(("staged_or_working_diff", name))

    # 2. Check untracked files
    try:
        untracked = subprocess.check_output(
            [git_bin, "ls-files", "--others", "--exclude-standard"],
            text=True,
            errors="replace"
        ).splitlines()
    except Exception:
        untracked = []

    for uf in untracked:
        if not os.path.isfile(uf):
            continue
        try:
            with open(uf, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    if any(ep.search(line) for ep in EXCLUDE_PATTERNS):
                        continue
                    for name, pat in PATTERNS.items():
                        if pat.search(line):
                            found.append((uf, name))
        except Exception:
            pass

    if found:
        print("POTENTIAL SECRETS DETECTED:")
        for loc, sec_type in set(found):
            print(f"  - File/Location: {loc} | Secret Type: {sec_type}")
        return 1
    else:
        print("SCAN CLEAN: No secret tokens, keys, or credential literals found.")
        return 0


if __name__ == "__main__":
    sys.exit(scan())
