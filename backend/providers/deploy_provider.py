import logging
import time
from typing import List, Optional, Dict, Any
from datetime import datetime, timezone
import requests
from requests.exceptions import RequestException, Timeout
from models import ProjectType, is_valid_uuid
from projects_config import ProjectConfig
from providers.base import BaseDeployProvider

logger = logging.getLogger(__name__)


class MockDeployProvider(BaseDeployProvider):
    """Mock deploy provider for development, tests, and headless simulator validation."""
    def __init__(self, should_succeed: bool = True, failure_code: str = "ERR_BUILD_FAILED", clock=None):
        self.should_succeed = should_succeed
        self.failure_code = failure_code
        self.clock = clock
        self.dispatches: List[Dict[str, Any]] = []

    def deploy(self, project_id: str, action_id: str, target_ref: Optional[str] = None) -> Dict[str, Any]:
        self.dispatches.append({
            "project_id": project_id,
            "action_id": action_id,
            "target_ref": target_ref,
            "dispatched_at": self.clock.now() if self.clock else time.time()
        })
        if not self.should_succeed:
            return {
                "status": "FAILED",
                "error_code": self.failure_code,
                "error_detail": "Mock deployment pipeline failure"
            }
        return {
            "status": "SUCCESS",
            "run_id": 12345678,
            "run_url": "https://github.com/mock/repo/actions/runs/12345678"
        }

    def poll_status(self, project_id: str, action_id: str, run_id: Optional[int] = None, dispatch_time: Optional[float] = None) -> Dict[str, Any]:
        if not self.should_succeed:
            return {
                "status": "FAILED",
                "error_code": self.failure_code,
                "run_url": "https://github.com/mock/repo/actions/runs/12345678",
                "failed_step": "Build and Deploy",
                "error_detail": "Mock deployment step failed"
            }
        return {
            "status": "SUCCESS",
            "run_id": run_id or 12345678,
            "run_url": "https://github.com/mock/repo/actions/runs/12345678"
        }


class GitHubWorkflowDispatchProvider(BaseDeployProvider):
    """
    Real deployment provider that dispatches a GitHub Actions workflow
    using a dedicated GITHUB_DEPLOY_TOKEN with 'actions:write' permission.
    Strictly isolated: token is used only against api.github.com and never
    passed to device or agent.
    """
    def __init__(
        self,
        token: str,
        projects: List[ProjectConfig],
        clock=None,
        timeout_seconds: int = 900,
        api_url: str = "https://api.github.com",
        session=None
    ):
        self.token = token
        self.projects = projects
        self._project_map: Dict[str, ProjectConfig] = {p.id: p for p in projects}
        self.clock = clock
        self.timeout_seconds = timeout_seconds
        self.api_url = api_url.rstrip("/")
        self.session = session or requests.Session()

    def _now(self) -> float:
        if self.clock:
            return float(self.clock.now())
        return time.time()

    def update_projects(self, projects: List[ProjectConfig]) -> None:
        self.projects = projects
        self._project_map = {p.id: p for p in projects}

    def _get_headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "PulseBox-Backend/1.0"
        }

    def deploy(
        self,
        project_id: str,
        action_id: str,
        target_ref: Optional[str] = None,
        wait_for_completion: bool = False,
        poll_interval: float = 1.0,
        max_polls: Optional[int] = None
    ) -> Dict[str, Any]:
        """Dispatches the workflow via GitHub Actions API."""
        if not is_valid_uuid(action_id):
            return {
                "status": "FAILED",
                "error_code": "ERR_INVALID_ACTION_ID",
                "error_detail": f"action_id '{action_id}' is not a valid UUID"
            }

        if not self.token:
            return {
                "status": "FAILED",
                "error_code": "ERR_DEPLOY_CONFIG",
                "error_detail": "GITHUB_DEPLOY_TOKEN is missing or not configured"
            }

        cfg = self._project_map.get(project_id)
        if not cfg:
            return {
                "status": "FAILED",
                "error_code": "ERR_PROJECT_NOT_FOUND",
                "error_detail": f"Project '{project_id}' not found in configuration"
            }

        if cfg.type != ProjectType.GITHUB_AWS:
            return {
                "status": "FAILED",
                "error_code": "ERR_FORBIDDEN_PROJECT_TYPE",
                "error_detail": f"Deployments are only permitted for GITHUB_AWS projects (current: {cfg.type})"
            }

        repo = cfg.repo
        workflow_file = getattr(cfg, "deploy_workflow_file", "deploy.yml") or "deploy.yml"
        dispatch_ref = target_ref or getattr(cfg, "deploy_ref", "deploy/pulsebox") or "deploy/pulsebox"

        url = f"{self.api_url}/repos/{repo}/actions/workflows/{workflow_file}/dispatches"
        payload = {
            "ref": dispatch_ref,
            "inputs": {
                "action_id": action_id
            }
        }

        try:
            resp = self.session.post(url, json=payload, headers=self._get_headers(), timeout=10)
            if resp.status_code == 204:
                disp_res = {
                    "status": "IN_PROGRESS",
                    "dispatched_at": self._now(),
                    "dispatch_ref": dispatch_ref
                }
                if not wait_for_completion:
                    return disp_res

                # Poll until completion or timeout
                disp_time = disp_res["dispatched_at"]
                run_id = None
                poll_count = 0
                while True:
                    poll_count += 1
                    status_res = self.poll_status(project_id, action_id, run_id=run_id, dispatch_time=disp_time)
                    if status_res.get("run_id"):
                        run_id = status_res["run_id"]
                    if status_res.get("status") in ("SUCCESS", "FAILED"):
                        return status_res
                    if max_polls is not None and poll_count >= max_polls:
                        return status_res
                    time.sleep(poll_interval)
            elif resp.status_code in (401, 403):
                return {
                    "status": "FAILED",
                    "error_code": "ERR_DEPLOY_UNAUTHORIZED",
                    "error_detail": f"GitHub token lacks workflow dispatch permissions ({resp.status_code})"
                }
            elif resp.status_code == 404:
                return {
                    "status": "FAILED",
                    "error_code": "ERR_WORKFLOW_NOT_FOUND",
                    "error_detail": f"Workflow '{workflow_file}' or branch '{dispatch_ref}' not found in repo '{repo}'"
                }
            else:
                return {
                    "status": "FAILED",
                    "error_code": "ERR_DEPLOY_DISPATCH_FAILED",
                    "error_detail": f"GitHub API error {resp.status_code}: {resp.text}"
                }
        except Timeout:
            return {
                "status": "FAILED",
                "error_code": "ERR_DEPLOY_TIMEOUT",
                "error_detail": "Timeout connecting to GitHub Actions API"
            }
        except RequestException as e:
            return {
                "status": "FAILED",
                "error_code": "ERR_DEPLOY_NETWORK",
                "error_detail": f"Network error during workflow dispatch: {str(e)}"
            }

    def poll_status(self, project_id: str, action_id: str, run_id: Optional[int] = None, dispatch_time: Optional[float] = None) -> Dict[str, Any]:
        """Polls GitHub API for workflow run matching action_id and returns current status."""
        if not self.token:
            return {
                "status": "FAILED",
                "error_code": "ERR_DEPLOY_CONFIG",
                "error_detail": "GITHUB_DEPLOY_TOKEN missing during poll"
            }

        cfg = self._project_map.get(project_id)
        if not cfg:
            return {
                "status": "FAILED",
                "error_code": "ERR_PROJECT_NOT_FOUND",
                "error_detail": f"Project '{project_id}' not found"
            }

        repo = cfg.repo
        now_ts = self._now()

        # Check timeout
        if dispatch_time and (now_ts - dispatch_time > self.timeout_seconds):
            return {
                "status": "FAILED",
                "error_code": "ERR_DEPLOY_TIMEOUT",
                "error_detail": f"Deploy exceeded {self.timeout_seconds}s timeout"
            }

        # If run_id is known, query directly
        if run_id:
            return self._fetch_run_by_id(repo, run_id)

        # Otherwise find run by polling workflow runs matching action_id in run-name
        dispatch_ref = getattr(cfg, "deploy_ref", "deploy/pulsebox") or "deploy/pulsebox"
        branch = dispatch_ref.replace("refs/heads/", "")
        runs_url = f"{self.api_url}/repos/{repo}/actions/runs"
        params = {
            "branch": branch,
            "event": "workflow_dispatch",
            "per_page": 10
        }

        try:
            resp = self.session.get(runs_url, params=params, headers=self._get_headers(), timeout=10)
            if not resp.ok:
                return {
                    "status": "IN_PROGRESS",
                    "error_detail": f"Polling error: {resp.status_code}"
                }

            data = resp.json()
            workflow_runs = data.get("workflow_runs", [])
            matched_run = None

            for run in workflow_runs:
                # Match run-name containing action_id
                name = run.get("name", "")
                display_title = run.get("display_title", "")
                if action_id in name or action_id in display_title:
                    if dispatch_time:
                        created_str = run.get("created_at")
                        if created_str:
                            try:
                                dt = datetime.fromisoformat(created_str.replace("Z", "+00:00"))
                                if dt.timestamp() < (dispatch_time - 15):
                                    continue
                            except Exception:
                                pass
                    matched_run = run
                    break

            if not matched_run:
                # Still queued or waiting for GitHub to register
                return {"status": "IN_PROGRESS", "action_id": action_id}

            return self._evaluate_run(repo, matched_run)

        except RequestException as e:
            return {
                "status": "IN_PROGRESS",
                "error_detail": f"Transient polling network issue: {str(e)}"
            }

    def _fetch_run_by_id(self, repo: str, run_id: int) -> Dict[str, Any]:
        url = f"{self.api_url}/repos/{repo}/actions/runs/{run_id}"
        try:
            resp = self.session.get(url, headers=self._get_headers(), timeout=10)
            if not resp.ok:
                return {"status": "IN_PROGRESS", "run_id": run_id}
            return self._evaluate_run(repo, resp.json())
        except RequestException:
            return {"status": "IN_PROGRESS", "run_id": run_id}

    def _evaluate_run(self, repo: str, run_data: Dict[str, Any]) -> Dict[str, Any]:
        run_id = run_data.get("id")
        run_url = run_data.get("html_url", "")
        status = run_data.get("status")
        conclusion = run_data.get("conclusion")

        if status in ("queued", "in_progress", "waiting", "requested", "pending"):
            return {
                "status": "IN_PROGRESS",
                "run_id": run_id,
                "run_url": run_url
            }

        if status == "completed":
            if conclusion == "success":
                return {
                    "status": "SUCCESS",
                    "run_id": run_id,
                    "run_url": run_url
                }
            else:
                failed_step = self._find_failed_step(repo, run_id)
                return {
                    "status": "FAILED",
                    "error_code": "ERR_DEPLOY_FAILED",
                    "run_id": run_id,
                    "run_url": run_url,
                    "failed_step": failed_step,
                    "error_detail": f"Workflow run {run_id} finished with conclusion '{conclusion}' at step '{failed_step}'"
                }

        return {"status": "IN_PROGRESS", "run_id": run_id, "run_url": run_url}

    def _find_failed_step(self, repo: str, run_id: Optional[int]) -> str:
        if not run_id:
            return "unknown"
        jobs_url = f"{self.api_url}/repos/{repo}/actions/runs/{run_id}/jobs"
        try:
            resp = self.session.get(jobs_url, headers=self._get_headers(), timeout=10)
            if resp.ok:
                jobs = resp.json().get("jobs", [])
                for job in jobs:
                    if job.get("conclusion") == "failure":
                        for step in job.get("steps", []):
                            if step.get("conclusion") == "failure":
                                return step.get("name", "unknown")
                        return job.get("name", "unknown")
        except Exception:
            pass
        return "deploy"
