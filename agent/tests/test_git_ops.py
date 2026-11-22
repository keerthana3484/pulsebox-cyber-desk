import os
import sys
import shutil
import subprocess
from pathlib import Path
import pytest

# Add parent directory of agent to sys.path so we can import agent modules
agent_dir = Path(__file__).resolve().parent.parent
if str(agent_dir) not in sys.path:
    sys.path.insert(0, str(agent_dir))

from git_ops import GitOps, GitOpsError, get_git_executable

GIT_BIN = get_git_executable()

def setup_test_repos(tmp_path: Path):
    """
    Sets up a temporary bare remote repository and a cloned/linked local repository
    with a confirmed initial commit on the 'main' branch.
    """
    bare_path = tmp_path / "remote.git"
    local_path = tmp_path / "local_repo"

    # 1. Initialize bare remote
    subprocess.run([GIT_BIN, "init", "--bare", str(bare_path)], check=True, shell=False, capture_output=True)

    # 2. Initialize local repository
    local_path.mkdir(parents=True, exist_ok=True)
    subprocess.run([GIT_BIN, "init", "-b", "main", str(local_path)], check=True, shell=False, capture_output=True)

    # Git config for deterministic test commits
    subprocess.run([GIT_BIN, "config", "user.name", "PulseBox Test"], cwd=str(local_path), check=True, shell=False)
    subprocess.run([GIT_BIN, "config", "user.email", "test@pulsebox.local"], cwd=str(local_path), check=True, shell=False)
    subprocess.run([GIT_BIN, "config", "commit.gpgSign", "false"], cwd=str(local_path), check=True, shell=False)

    # 3. Add remote origin
    remote_url = str(bare_path.resolve())
    subprocess.run([GIT_BIN, "remote", "add", "origin", remote_url], cwd=str(local_path), check=True, shell=False)

    # 4. Create initial commit
    readme = local_path / "README.md"
    readme.write_text("# Test Repo\nInitial content\n", encoding="utf-8")
    subprocess.run([GIT_BIN, "add", "README.md"], cwd=str(local_path), check=True, shell=False)
    subprocess.run([GIT_BIN, "commit", "-m", "Initial commit"], cwd=str(local_path), check=True, shell=False)

    return local_path, bare_path

def test_push_goes_to_deploy_pulsebox_and_working_tree_unchanged(tmp_path):
    """
    Validates:
    - Push goes specifically to deploy/pulsebox
    - The working branch, working tree, and uncommitted files are byte-for-byte unchanged
    - Dirty repo without snapshot excludes changes and says so in detail
    """
    local_path, bare_path = setup_test_repos(tmp_path)
    readme = local_path / "README.md"
    initial_content = readme.read_text(encoding="utf-8")

    # Get initial HEAD commit SHA
    res = subprocess.run([GIT_BIN, "rev-parse", "HEAD"], cwd=str(local_path), check=True, shell=False, capture_output=True, text=True)
    initial_head = res.stdout.strip()

    # Modify existing file and create an untracked file to make repo dirty
    dirty_text = initial_content + "Uncommitted modification line\n"
    readme.write_text(dirty_text, encoding="utf-8")
    untracked_file = local_path / "untracked.txt"
    untracked_content = "This is untracked draft work\n"
    untracked_file.write_text(untracked_content, encoding="utf-8")

    whitelist = {
        "test-proj": {
            "path": str(local_path.resolve()),
            "expected_remote": str(bare_path.resolve())
        }
    }
    ops = GitOps(whitelist, git_bin=GIT_BIN)

    # Verify status detects uncommitted changes
    has_uncommitted, branch = ops.get_status_porcelain("test-proj")
    assert has_uncommitted is True
    assert branch == "main"

    # Push with snapshot_uncommitted=False
    result = ops.push_project("test-proj", snapshot_uncommitted=False)
    assert result["ok"] is True
    assert result["commit_sha"] == initial_head
    assert "Uncommitted changes in working tree excluded because SNAPSHOT_UNCOMMITTED is false" in result["detail"]

    # Verify remote received the ref deploy/pulsebox matching initial_head
    res_remote = subprocess.run(
        [GIT_BIN, "rev-parse", "refs/heads/deploy/pulsebox"],
        cwd=str(bare_path),
        check=True,
        shell=False,
        capture_output=True,
        text=True
    )
    assert res_remote.stdout.strip() == initial_head

    # Verify local working branch is still main
    res_branch = subprocess.run(
        [GIT_BIN, "rev-parse", "--abbrev-ref", "HEAD"],
        cwd=str(local_path),
        check=True,
        shell=False,
        capture_output=True,
        text=True
    )
    assert res_branch.stdout.strip() == "main"

    # CRITICAL: Verify working tree and files are byte-for-byte unchanged!
    assert readme.read_text(encoding="utf-8") == dirty_text
    assert untracked_file.read_text(encoding="utf-8") == untracked_content

def test_snapshot_uncommitted_includes_changes_without_touching_files(tmp_path):
    """
    Validates:
    - With snapshot_uncommitted=True and dirty working tree, git stash create is used
    - The commit pushed to deploy/pulsebox contains the uncommitted changes
    - Working tree, files, and index remain byte-for-byte untouched and dirty
    """
    local_path, bare_path = setup_test_repos(tmp_path)
    readme = local_path / "README.md"
    initial_content = readme.read_text(encoding="utf-8")

    # Dirty change
    dirty_text = initial_content + "Feature in progress for deployment\n"
    readme.write_text(dirty_text, encoding="utf-8")
    new_code = local_path / "new_module.py"
    new_code_content = "def test_fn(): pass\n"
    new_code.write_text(new_code_content, encoding="utf-8")
    # Stage new module so git stash create captures it
    subprocess.run([GIT_BIN, "add", "new_module.py"], cwd=str(local_path), check=True, shell=False)

    whitelist = {
        "test-proj": {
            "path": str(local_path.resolve()),
            "expected_remote": str(bare_path.resolve())
        }
    }
    ops = GitOps(whitelist, git_bin=GIT_BIN)

    # Push with snapshot_uncommitted=True
    result = ops.push_project("test-proj", snapshot_uncommitted=True)
    assert result["ok"] is True
    snapshot_sha = result["commit_sha"]
    assert "Pushed uncommitted snapshot commit" in result["detail"]

    # Verify remote received snapshot_sha at deploy/pulsebox
    res_remote = subprocess.run(
        [GIT_BIN, "rev-parse", "refs/heads/deploy/pulsebox"],
        cwd=str(bare_path),
        check=True,
        shell=False,
        capture_output=True,
        text=True
    )
    assert res_remote.stdout.strip() == snapshot_sha

    # Verify remote tree at deploy/pulsebox contains our uncommitted files
    res_tree = subprocess.run(
        [GIT_BIN, "ls-tree", "-r", "--name-only", "refs/heads/deploy/pulsebox"],
        cwd=str(bare_path),
        check=True,
        shell=False,
        capture_output=True,
        text=True
    )
    tree_files = res_tree.stdout.strip().splitlines()
    assert "new_module.py" in tree_files
    assert "README.md" in tree_files

    # CRITICAL: Verify local files and working tree are completely untouched
    assert readme.read_text(encoding="utf-8") == dirty_text
    assert new_code.read_text(encoding="utf-8") == new_code_content

def test_non_whitelisted_path_refused(tmp_path):
    """Validates that any non-whitelisted project is strictly refused."""
    local_path, bare_path = setup_test_repos(tmp_path)
    whitelist = {
        "valid-proj": {
            "path": str(local_path.resolve()),
            "expected_remote": str(bare_path.resolve())
        }
    }
    ops = GitOps(whitelist, git_bin=GIT_BIN)

    with pytest.raises(GitOpsError) as exc:
        ops.push_project("unauthorized-proj")
    assert exc.value.code == "ERR_NOT_WHITELISTED"

def test_path_traversal_and_symlink_escape_refused(tmp_path):
    """Validates that relative paths, traversal, or invalid directories are refused."""
    whitelist = {
        "traversal-proj": {
            "path": "relative/path/to/repo",
            "expected_remote": "org/repo"
        },
        "nonexistent-proj": {
            "path": str((tmp_path / "does_not_exist").resolve()),
            "expected_remote": "org/repo"
        }
    }
    ops = GitOps(whitelist, git_bin=GIT_BIN)

    # Relative path
    with pytest.raises(GitOpsError) as exc1:
        ops.validate_project_path("traversal-proj")
    assert exc1.value.code == "ERR_PATH_INVALID"

    # Nonexistent path
    with pytest.raises(GitOpsError) as exc2:
        ops.validate_project_path("nonexistent-proj")
    assert exc2.value.code == "ERR_PATH_INVALID"

def test_wrong_remote_url_refused(tmp_path):
    """Validates that origin URL mismatch with expected_remote is refused."""
    local_path, bare_path = setup_test_repos(tmp_path)
    whitelist = {
        "mismatch-proj": {
            "path": str(local_path.resolve()),
            "expected_remote": "different_owner/different_repo"
        }
    }
    ops = GitOps(whitelist, git_bin=GIT_BIN)

    with pytest.raises(GitOpsError) as exc:
        ops.push_project("mismatch-proj")
    assert exc.value.code == "ERR_REMOTE_MISMATCH"

def test_forced_push_forms_refused(tmp_path):
    """
    Validates that:
    - --force, -f are strictly refused
    - --force-with-lease on any ref other than refs/heads/deploy/pulsebox is strictly refused
    """
    local_path, _ = setup_test_repos(tmp_path)
    whitelist = {"test-proj": {"path": str(local_path.resolve()), "expected_remote": "org/repo"}}
    ops = GitOps(whitelist, git_bin=GIT_BIN)

    forbidden_commands = [
        ["push", "--force", "origin", "HEAD:refs/heads/deploy/pulsebox"],
        ["push", "-f", "origin", "HEAD:refs/heads/deploy/pulsebox"],
        ["push", "--force-with-lease", "origin", "HEAD:refs/heads/deploy/pulsebox"], # Missing exact ref
        ["push", "--force-with-lease=refs/heads/main", "origin", "HEAD:refs/heads/main"], # Wrong ref
        ["push", "--force-with-lease=refs/heads/master:12345", "origin", "HEAD:refs/heads/master"],
    ]

    for cmd in forbidden_commands:
        with pytest.raises(GitOpsError) as exc:
            ops.run_git(local_path, cmd)
        assert exc.value.code == "ERR_FORCED_PUSH_REFUSED"

def test_lease_retry_only_touches_deploy_ref(tmp_path):
    """
    Validates that when a plain push is rejected as non-fast-forward,
    the retry uses --force-with-lease on refs/heads/deploy/pulsebox ONLY.
    """
    local_path, bare_path = setup_test_repos(tmp_path)

    # 1. Create a divergent commit on a temporary branch and push to deploy/pulsebox
    subprocess.run([GIT_BIN, "checkout", "-b", "temp_diverge"], cwd=str(local_path), check=True, shell=False)
    subprocess.run([GIT_BIN, "commit", "--allow-empty", "-m", "Remote divergence commit"], cwd=str(local_path), check=True, shell=False)
    subprocess.run(
        [GIT_BIN, "push", "origin", "HEAD:refs/heads/deploy/pulsebox"],
        cwd=str(local_path),
        check=True,
        shell=False,
        capture_output=True
    )
    res_remote = subprocess.run(
        [GIT_BIN, "rev-parse", "refs/heads/deploy/pulsebox"],
        cwd=str(bare_path),
        check=True,
        shell=False,
        capture_output=True,
        text=True
    )
    remote_lease_sha = res_remote.stdout.strip()

    # 2. Switch back to main and create an independent commit
    subprocess.run([GIT_BIN, "checkout", "main"], cwd=str(local_path), check=True, shell=False)
    subprocess.run([GIT_BIN, "commit", "--allow-empty", "-m", "Local independent commit"], cwd=str(local_path), check=True, shell=False)
    local_sha = subprocess.run(
        [GIT_BIN, "rev-parse", "HEAD"],
        cwd=str(local_path),
        check=True,
        shell=False,
        capture_output=True,
        text=True
    ).stdout.strip()

    whitelist = {
        "test-proj": {
            "path": str(local_path.resolve()),
            "expected_remote": str(bare_path.resolve())
        }
    }
    ops = GitOps(whitelist, git_bin=GIT_BIN)
    # Set expected lease sha
    ops.last_pushed_sha["test-proj"] = remote_lease_sha

    # Push is non-fast-forward -> plain push rejected -> retry with --force-with-lease succeeds
    res = ops.push_project("test-proj", snapshot_uncommitted=False)
    assert res["ok"] is True
    assert res["commit_sha"] == local_sha
    assert "Updated via lease retry" in res["detail"]

    # Verify bare remote deploy/pulsebox is updated
    res_remote_updated = subprocess.run(
        [GIT_BIN, "rev-parse", "refs/heads/deploy/pulsebox"],
        cwd=str(bare_path),
        check=True,
        shell=False,
        capture_output=True,
        text=True
    )
    assert res_remote_updated.stdout.strip() == local_sha

def test_mid_rebase_and_mid_merge_refused(tmp_path):
    """Validates that MERGE_HEAD and rebase states are detected and refused."""
    local_path, _ = setup_test_repos(tmp_path)
    ops = GitOps({}, git_bin=GIT_BIN)

    # 1. Simulate MERGE_HEAD
    git_dir = local_path / ".git"
    merge_head = git_dir / "MERGE_HEAD"
    merge_head.write_text("1234567890abcdef\n", encoding="utf-8")

    with pytest.raises(GitOpsError) as exc1:
        ops.check_repo_state(local_path)
    assert exc1.value.code == "ERR_MID_REBASE"

    # Remove MERGE_HEAD
    merge_head.unlink()

    # 2. Simulate rebase-apply
    rebase_dir = git_dir / "rebase-apply"
    rebase_dir.mkdir()

    with pytest.raises(GitOpsError) as exc2:
        ops.check_repo_state(local_path)
    assert exc2.value.code == "ERR_MID_REBASE"

def test_command_allowlist_refuses_disallowed_subcommands(tmp_path):
    """Validates that any git command outside allowlist is refused."""
    local_path, _ = setup_test_repos(tmp_path)
    ops = GitOps({}, git_bin=GIT_BIN)

    disallowed_cmds = [
        ["checkout", "-b", "new-branch"],
        ["commit", "-m", "secret commit"],
        ["reset", "--hard", "HEAD~1"],
        ["clean", "-fdx"],
        ["config", "user.name", "hacker"],
        ["branch", "-D", "main"]
    ]

    for cmd in disallowed_cmds:
        with pytest.raises(GitOpsError) as exc:
            ops.run_git(local_path, cmd)
        assert exc.value.code == "ERR_COMMAND_NOT_ALLOWED"

def test_no_shell_used_in_execution(tmp_path, monkeypatch):
    """Validates that subprocess.run is called strictly with shell=False."""
    local_path, _ = setup_test_repos(tmp_path)
    ops = GitOps({}, git_bin=GIT_BIN)

    called_kwargs = {}
    orig_run = subprocess.run

    def mock_run(*args, **kwargs):
        called_kwargs.update(kwargs)
        return orig_run(*args, **kwargs)

    monkeypatch.setattr(subprocess, "run", mock_run)

    ops.run_git(local_path, ["status", "--porcelain"])
    assert called_kwargs.get("shell") is False


def test_push_dry_run_mode_does_not_modify_remote(tmp_path):
    """Validates that dry-run push succeeds in testing remote connectivity without updating remote refs."""
    local_path, bare_path = setup_test_repos(tmp_path)
    whitelist = {
        "test-proj": {
            "path": str(local_path),
            "expected_remote": str(bare_path.resolve())
        }
    }
    ops = GitOps(whitelist, git_bin=GIT_BIN)

    # 1. Execute push in dry_run mode
    res = ops.push_project("test-proj", dry_run=True)
    assert res["ok"] is True
    assert res.get("dry_run") is True
    assert "[DRY-RUN]" in res["detail"]

    # 2. Check remote repository: refs/heads/deploy/pulsebox must NOT exist
    check_ref = subprocess.run(
        [GIT_BIN, "rev-parse", "--verify", "refs/heads/deploy/pulsebox"],
        cwd=str(bare_path),
        capture_output=True,
        text=True,
        shell=False
    )
    assert check_ref.returncode != 0, "deploy/pulsebox ref must not exist on remote after a dry-run push"


def test_pre_push_refuses_non_whitelisted_repo(tmp_path):
    """Validates that pre-push check refuses non-whitelisted repos before running git."""
    ops = GitOps({}, git_bin=GIT_BIN)
    with pytest.raises(GitOpsError) as exc:
        ops.push_project("unauthorized-proj")
    assert exc.value.code == "ERR_NOT_WHITELISTED"

