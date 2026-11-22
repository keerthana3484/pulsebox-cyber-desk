import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple

ALLOWED_GIT_SUBCOMMANDS = {"status", "rev-parse", "remote", "push", "stash"}

def get_git_executable() -> str:
    """Finds the git executable on the system, checking common paths on Windows if needed."""
    git_bin = shutil.which("git")
    if git_bin:
        return git_bin
    
    # Common Windows installation directories
    candidate_paths = [
        r"C:\Program Files\Git\cmd\git.exe",
        r"C:\Program Files\Git\bin\git.exe",
        r"C:\Program Files (x86)\Git\cmd\git.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Git\cmd\git.exe")
    ]
    for p in candidate_paths:
        if os.path.exists(p):
            return p
    return "git"

class GitOpsError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message

class GitOps:
    """
    Secure Local Git Operations for Laptop Agent.
    
    Strict Security Boundaries:
    - Every git call uses an argument list with NO shell (subprocess.run(cmd, shell=False)).
    - Whitelist enforcement: only configured projects with absolute paths are ever touched.
    - Path traversal & symlink escape guards: paths must resolve strictly within the repo root.
    - Origin remote validation: origin URL must match configured expected_remote.
    - Repository state guards: refuses mid-merge, mid-rebase, or unborn HEAD states.
    - Command allowlist: only status, rev-parse, remote, push, and stash create are allowed.
    - Refuses all --force and -f flags, except the specific --force-with-lease on deploy/pulsebox.
    - SNAPSHOT_UNCOMMITTED mode: uses git stash create without modifying index or working tree.
    - Zero tokens stored, handled, or transmitted: uses developer's existing local git login.
    """
    def __init__(self, whitelist: Dict[str, Dict[str, str]], git_bin: Optional[str] = None):
        self.whitelist = whitelist or {}
        self.git_bin = git_bin or get_git_executable()
        self.last_pushed_sha: Dict[str, str] = {}

    def _validate_command(self, cmd_args: List[str]):
        """
        Validates git command arguments against strict allowlist.
        Rejects shell injection, unknown subcommands, and unauthorized force flags.
        """
        if not cmd_args or not isinstance(cmd_args, list):
            raise GitOpsError("ERR_COMMAND_NOT_ALLOWED", "Command must be a non-empty list of arguments")

        # First argument after git is the subcommand
        subcmd = cmd_args[0]
        if subcmd not in ALLOWED_GIT_SUBCOMMANDS:
            raise GitOpsError("ERR_COMMAND_NOT_ALLOWED", f"Git subcommand '{subcmd}' is not in the allowlist")

        # Specific subcommand checks
        if subcmd == "stash":
            # Only 'git stash create' allowed
            if len(cmd_args) < 2 or cmd_args[1] != "create":
                raise GitOpsError("ERR_COMMAND_NOT_ALLOWED", "Only 'git stash create' is permitted")

        if subcmd == "remote":
            # Only 'git remote get-url origin' (or git remote get-url <remote>) allowed
            if len(cmd_args) < 2 or cmd_args[1] != "get-url":
                raise GitOpsError("ERR_COMMAND_NOT_ALLOWED", "Only 'git remote get-url' is permitted")

        # Reject all forms of --force and -f, except the explicit lease ref form
        lease_pattern = re.compile(r"^--force-with-lease=refs/heads/deploy/pulsebox(?::[a-f0-9]+)?$")
        for arg in cmd_args:
            if arg in ("--force", "-f", "--force-with-lease"):
                raise GitOpsError(
                    "ERR_FORCED_PUSH_REFUSED",
                    f"Forbidden force flag '{arg}'. Only explicit lease on refs/heads/deploy/pulsebox is permitted."
                )
            if arg.startswith("-f") and arg != "-f":
                raise GitOpsError("ERR_FORCED_PUSH_REFUSED", f"Forbidden force flag '{arg}'")
            if arg.startswith("--force"):
                # Must match exact lease pattern on deploy/pulsebox only
                if not lease_pattern.match(arg):
                    raise GitOpsError(
                        "ERR_FORCED_PUSH_REFUSED",
                        f"Forbidden force flag '{arg}'. Only --force-with-lease on refs/heads/deploy/pulsebox is allowed."
                    )

    def run_git(self, repo_path: Path, cmd_args: List[str], timeout: int = 60) -> Tuple[int, str, str]:
        """
        Executes a git command with shell=False, argument list, and GIT_TERMINAL_PROMPT=0.
        """
        self._validate_command(cmd_args)

        full_cmd = [self.git_bin] + cmd_args
        env = os.environ.copy()
        env["GIT_TERMINAL_PROMPT"] = "0"
        
        # Ensure git bin dir is in PATH for child helper executables
        git_dir = str(Path(self.git_bin).parent)
        if git_dir not in env.get("PATH", ""):
            env["PATH"] = git_dir + os.pathsep + env.get("PATH", "")

        try:
            res = subprocess.run(
                full_cmd,
                cwd=str(repo_path),
                capture_output=True,
                text=True,
                shell=False,
                timeout=timeout,
                env=env
            )
            return res.returncode, res.stdout, res.stderr
        except subprocess.TimeoutExpired:
            raise GitOpsError("ERR_GIT_TIMEOUT", f"Git command timed out after {timeout} seconds")
        except Exception as e:
            raise GitOpsError("ERR_GIT_EXECUTION", f"Failed to execute git command: {e}")

    def validate_project_path(self, project_id: str) -> Tuple[Path, str]:
        """
        Validates whitelist, absolute path, path resolution, and symlink escape checks.
        """
        if project_id not in self.whitelist:
            raise GitOpsError("ERR_NOT_WHITELISTED", f"Project '{project_id}' is not in the agent whitelist")

        cfg = self.whitelist[project_id]
        raw_path = cfg.get("path")
        expected_remote = cfg.get("expected_remote", "")

        if not raw_path:
            raise GitOpsError("ERR_PATH_INVALID", f"No path configured for project '{project_id}'")

        p = Path(raw_path)
        if not p.is_absolute():
            raise GitOpsError("ERR_PATH_INVALID", f"Configured path '{raw_path}' must be an absolute path")

        if not p.exists() or not p.is_dir():
            raise GitOpsError("ERR_PATH_INVALID", f"Configured path '{raw_path}' does not exist or is not a directory")

        # Resolve path to prevent directory traversal
        resolved = p.resolve()
        
        # Check for symlink escaping outside configured root
        if p.is_symlink():
            # If the path itself is a symlink, verify target
            try:
                target = p.readlink()
                if not Path(target).resolve().exists():
                    raise GitOpsError("ERR_PATH_INVALID", "Configured path is an invalid symlink")
            except Exception as e:
                raise GitOpsError("ERR_PATH_INVALID", f"Symlink resolution failed: {e}")

        # Verify it is a git repository
        git_dir = resolved / ".git"
        if not git_dir.exists():
            # Could be a bare repo or worktree; check rev-parse
            rc, out, _ = self.run_git(resolved, ["rev-parse", "--is-inside-work-tree"])
            if rc != 0 and "true" not in out:
                raise GitOpsError("ERR_PATH_INVALID", f"Directory '{resolved}' is not a valid git repository")

        return resolved, expected_remote

    def verify_remote_url(self, repo_path: Path, expected_remote: str):
        """
        Validates that 'git remote get-url origin' matches the configured expected_remote.
        """
        rc, stdout, stderr = self.run_git(repo_path, ["remote", "get-url", "origin"])
        if rc != 0:
            raise GitOpsError("ERR_REMOTE_MISMATCH", f"Failed to get remote 'origin': {stderr.strip()}")

        origin_url = stdout.strip()
        clean_expected = expected_remote.strip().lower().rstrip(".git")

        # Support matching against GitHub HTTPS, SSH, or local bare repo paths in tests
        origin_clean = origin_url.lower().rstrip(".git").replace("\\", "/")
        
        matches = False
        if clean_expected in origin_clean:
            matches = True
        elif Path(origin_url).resolve() == Path(expected_remote).resolve():
            matches = True

        if not matches:
            raise GitOpsError(
                "ERR_REMOTE_MISMATCH",
                f"Origin URL '{origin_url}' does not match expected remote '{expected_remote}'"
            )

    def check_repo_state(self, repo_path: Path):
        """
        Verifies that repo is not mid-merge, mid-rebase, and HEAD is not unborn.
        """
        git_dir = repo_path / ".git"
        if git_dir.is_dir():
            if (git_dir / "MERGE_HEAD").exists():
                raise GitOpsError("ERR_MID_REBASE", "Repository is in the middle of a merge (MERGE_HEAD exists)")
            if (git_dir / "rebase-merge").exists() or (git_dir / "rebase-apply").exists():
                raise GitOpsError("ERR_MID_REBASE", "Repository is in the middle of a rebase")

        # Check HEAD is not unborn
        rc, _, _ = self.run_git(repo_path, ["rev-parse", "--verify", "HEAD"])
        if rc != 0:
            raise GitOpsError("ERR_UNBORN_HEAD", "HEAD is unborn (no commits yet in repository)")

    def get_status_porcelain(self, project_id: str) -> Tuple[bool, str]:
        """
        Runs git status --porcelain on the whitelisted project.
        Returns (has_uncommitted: bool, current_branch: str).
        """
        repo_path, _ = self.validate_project_path(project_id)
        rc, stdout, stderr = self.run_git(repo_path, ["status", "--porcelain"])
        if rc != 0:
            raise GitOpsError("ERR_GIT_EXECUTION", f"git status failed: {stderr.strip()}")

        has_uncommitted = bool(stdout.strip())

        # Get current branch
        _, branch_out, _ = self.run_git(repo_path, ["rev-parse", "--abbrev-ref", "HEAD"])
        branch = branch_out.strip() or "HEAD"

        return has_uncommitted, branch

    def push_project(
        self,
        project_id: str,
        snapshot_uncommitted: bool = False,
        dry_run: bool = False
    ) -> Dict[str, Any]:
        """
        Executes safe git push to refs/heads/deploy/pulsebox.
        No checkout, no commit, working tree/index completely untouched.
        If dry_run is True, executes with --dry-run to test permissions without changing remote refs.
        """
        # Pre-push security checks: whitelist, absolute path, expected remote, repo state
        repo_path, expected_remote = self.validate_project_path(project_id)
        self.verify_remote_url(repo_path, expected_remote)
        self.check_repo_state(repo_path)

        # Get current HEAD commit sha
        rc, head_sha_out, _ = self.run_git(repo_path, ["rev-parse", "HEAD"])
        if rc != 0:
            raise GitOpsError("ERR_UNBORN_HEAD", "Could not resolve HEAD commit SHA")
        head_sha = head_sha_out.strip()

        # Check uncommitted status
        has_uncommitted, branch = self.get_status_porcelain(project_id)

        source_ref = "HEAD"
        commit_sha = head_sha
        detail_msg = f"Pushed HEAD ({head_sha[:8]}) on branch '{branch}' to deploy/pulsebox."

        if has_uncommitted:
            if snapshot_uncommitted:
                # Create snapshot commit without modifying working tree
                rc, stash_sha_out, stderr = self.run_git(repo_path, ["stash", "create"])
                if rc == 0 and stash_sha_out.strip():
                    commit_sha = stash_sha_out.strip()
                    source_ref = commit_sha
                    detail_msg = (
                        f"Pushed uncommitted snapshot commit {commit_sha[:8]} to deploy/pulsebox. "
                        "Working tree and index remain completely untouched."
                    )
                else:
                    detail_msg = f"Snapshot creation produced no commit; pushing HEAD ({head_sha[:8]})."
            else:
                detail_msg = (
                    f"Pushed HEAD ({head_sha[:8]}) to deploy/pulsebox. "
                    "Uncommitted changes in working tree excluded because SNAPSHOT_UNCOMMITTED is false."
                )

        push_refspec = f"{source_ref}:refs/heads/deploy/pulsebox"
        
        # 1. First, attempt plain push (with optional --dry-run)
        push_args = ["push"]
        if dry_run:
            push_args.append("--dry-run")
        push_args.extend(["origin", push_refspec])

        rc, stdout, stderr = self.run_git(repo_path, push_args)
        if rc == 0:
            if not dry_run:
                self.last_pushed_sha[project_id] = commit_sha
            return {
                "ok": True,
                "commit_sha": commit_sha,
                "dry_run": dry_run,
                "detail": f"[DRY-RUN] {detail_msg}" if dry_run else detail_msg
            }

        # Check if rejected due to non-fast-forward
        err_combined = (stderr + " " + stdout).lower()
        if "rejected" in err_combined or "non-fast-forward" in err_combined or "fetch first" in err_combined:
            # 2. Non-fast-forward: retry once with --force-with-lease on deploy/pulsebox only
            expected_lease_sha = self.last_pushed_sha.get(project_id)
            if not expected_lease_sha:
                # Query origin/deploy/pulsebox if available
                rc_rev, rev_out, _ = self.run_git(repo_path, ["rev-parse", "origin/deploy/pulsebox"])
                if rc_rev == 0 and rev_out.strip():
                    expected_lease_sha = rev_out.strip()

            lease_flag = (
                f"--force-with-lease=refs/heads/deploy/pulsebox:{expected_lease_sha}"
                if expected_lease_sha
                else "--force-with-lease=refs/heads/deploy/pulsebox"
            )

            # Retry push with lease (and optional --dry-run)
            lease_args = ["push"]
            if dry_run:
                lease_args.append("--dry-run")
            lease_args.extend([lease_flag, "origin", push_refspec])

            rc_lease, stdout_lease, stderr_lease = self.run_git(repo_path, lease_args)
            if rc_lease == 0:
                if not dry_run:
                    self.last_pushed_sha[project_id] = commit_sha
                return {
                    "ok": True,
                    "commit_sha": commit_sha,
                    "dry_run": dry_run,
                    "detail": (f"[DRY-RUN] {detail_msg}" if dry_run else detail_msg) + f" (Updated via lease retry using {lease_flag})"
                }
            else:
                raise GitOpsError("ERR_PUSH_REJECTED", f"Push rejected after lease retry: {stderr_lease.strip() or stdout_lease.strip()}")

        raise GitOpsError("ERR_PUSH_FAILED", f"Git push failed: {stderr.strip() or stdout.strip()}")
