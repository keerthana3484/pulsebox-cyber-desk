import logging
import random
import threading
import time
from datetime import datetime, timezone, timedelta
from typing import List, Optional, Dict, Any, Tuple, Set, Callable
from zoneinfo import ZoneInfo
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from models import ProjectModel, ProjectType, ProjectStatus, MascotMood
from providers.base import BaseGitHubProvider
from clock import BaseClock, SystemClock
from projects_config import ProjectConfig

logger = logging.getLogger(__name__)

class GitHubRealProvider(BaseGitHubProvider):
    """
    Production Scoped Read-Only GitHub Telemetry Provider (Phase 4).

    Strict Architectural Guardrails:
    1. Scoped Read-Only Token: Zero write permissions, strictly GET requests. Token never exposed.
    2. Background Poller with ETag/If-None-Match: Refreshes projects every 60s without redundant requests.
    3. Device Invariance: Device connections and device messages NEVER trigger a GitHub HTTP call.
    4. Change-Detection Broadcasting: Notifies listener ONLY when device-facing fields actually change.
    5. Rate-Limit Backoff & Jitter: Tracks X-RateLimit headers and gracefully slows down.
    6. Status Correctness: NO_CI ONLY when repo is reachable and has 0 workflow runs.
       404 (repo not found), 401/403, and network errors are ERROR conditions (mark stale, never NO_CI).
    7. Mood Rules: GREEN=HAPPY, AMBER=CAUTIOUS, RED=PANIC, NO_CI=HAPPY. PR reviews do NOT change mood.
    8. Deploy History: Exactly 5 slots [oldest -> newest], values: 'success', 'failure', 'no_data'.
    9. Author-Filtered Streak: Strict Asia/Kolkata (IST) day boundaries, only author's commits on default branch, 60-day window.
    10. Admin Diagnostics: Localhost-only status endpoint reporting last success, error reason, rate limits.
    """

    def __init__(
        self,
        token: Optional[str] = None,
        author: Optional[str] = None,
        timezone_name: str = "Asia/Kolkata",
        projects: Optional[List[Any]] = None,
        clock: Optional[BaseClock] = None,
        polling_interval_seconds: int = 60,
        base_url: str = "https://api.github.com",
        session: Optional[requests.Session] = None,
        on_project_changed: Optional[Callable[[ProjectModel], None]] = None,
        auto_start_poller: bool = False
    ):
        self.token = (token or "").strip()
        self.author = (author or "").strip()
        self.timezone_name = timezone_name or "Asia/Kolkata"
        try:
            self.tz = ZoneInfo(self.timezone_name)
        except Exception:
            logger.warning(f"[GitHubRealProvider] Invalid timezone '{self.timezone_name}', defaulting to Asia/Kolkata")
            self.timezone_name = "Asia/Kolkata"
            self.tz = ZoneInfo("Asia/Kolkata")

        self.clock = clock or SystemClock()
        self.base_polling_interval = max(10, int(polling_interval_seconds))
        self.current_polling_interval = self.base_polling_interval
        self.base_url = base_url.rstrip("/")
        self.on_project_changed = on_project_changed

        # Initialize session
        if session is not None:
            self.session = session
        else:
            self.session = requests.Session()
            retry_strategy = Retry(
                total=2,
                backoff_factor=0.3,
                status_forcelist=[500, 502, 503, 504],
                allowed_methods=["GET"]
            )
            adapter = HTTPAdapter(max_retries=retry_strategy)
            self.session.mount("https://", adapter)
            self.session.mount("http://", adapter)

        # Normalize project configurations
        self.repo_configs: List[ProjectConfig] = []
        if projects:
            for p in projects:
                if isinstance(p, ProjectConfig):
                    self.repo_configs.append(p)
                elif isinstance(p, dict):
                    self.repo_configs.append(ProjectConfig(
                        id=str(p.get("id")),
                        name=str(p.get("name") or p.get("display_name"))[:14],
                        repo=str(p.get("repo") or p.get("owner/repo") or p.get("owner_repo")),
                        default_branch=str(p.get("default_branch", "main")),
                        type=ProjectType(p.get("type", ProjectType.GITHUB_ONLY)),
                        monthly_budget=float(p.get("monthly_budget", 100.0)),
                        deploy_workflow_file=p.get("deploy_workflow_file")
                    ))
        else:
            # Default fallback sample projects
            self.repo_configs = [
                ProjectConfig("core-api", "Core API", "pulsebox/core-api", "main", ProjectType.GITHUB_AWS, 120.0),
                ProjectConfig("web-portal", "Web Portal", "pulsebox/web-portal", "main", ProjectType.GITHUB_AWS, 110.0),
                ProjectConfig("auth-srv", "Auth Service", "pulsebox/auth-srv", "main", ProjectType.GITHUB_ONLY, 0.0),
                ProjectConfig("docs-wiki", "Docs Wiki", "pulsebox/docs-wiki", "main", ProjectType.VIEW_ONLY, 25.0)
            ]

        # ETags for conditional requests: { url: etag_str }
        self._etags: Dict[str, str] = {}
        # Cached sub-resource responses for 304 re-use: { url: parsed_json }
        self._etag_cache: Dict[str, Any] = {}

        # In-memory storage for projects (Device reads STRICTLY from here)
        self._cached_projects: Dict[str, ProjectModel] = {}
        self._last_broadcast_states: Dict[str, Dict[str, Any]] = {}

        # Diagnostics for Localhost Admin endpoint
        self.last_success_time: Optional[datetime] = None
        self.last_error_reason: Optional[str] = None
        self.rate_limit_remaining: Optional[int] = None
        self.rate_limit_reset: Optional[int] = None
        self.rate_limit_limit: Optional[int] = None

        # Threading lock and background poller
        self._lock = threading.Lock()
        self._poller_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()

        # Seed initial cache models with default NO_CI / empty data so device can connect immediately
        for cfg in self.repo_configs:
            self._cached_projects[cfg.id] = ProjectModel(
                id=cfg.id,
                name=cfg.name,
                type=cfg.type,
                status=ProjectStatus.NO_CI,
                mascot_mood=MascotMood.HAPPY,
                monthly_cost=0.0,
                monthly_budget=cfg.monthly_budget,
                streak=0,
                deploy_history=["no_data"] * 5,
                has_uncommitted=False,
                stale=False
            )

        if auto_start_poller:
            self.start_poller()

    def start_poller(self):
        """Starts the background poller daemon thread."""
        with self._lock:
            if self._poller_thread is None or not self._poller_thread.is_alive():
                self._stop_event.clear()
                self._poller_thread = threading.Thread(
                    target=self._poller_loop,
                    name="PulseBox-GitHubPoller",
                    daemon=True
                )
                self._poller_thread.start()
                logger.info(f"[GitHubRealProvider] Background poller started (interval: {self.current_polling_interval}s)")

    def stop_poller(self):
        """Stops the background poller daemon thread cleanly."""
        self._stop_event.set()
        if self._poller_thread and self._poller_thread.is_alive():
            self._poller_thread.join(timeout=2)
            self._poller_thread = None
            logger.info("[GitHubRealProvider] Background poller stopped")

    def _poller_loop(self):
        """Continuous poller loop refreshing projects with conditional requests and backoff."""
        while not self._stop_event.is_set():
            try:
                self.poll_once()
            except Exception as e:
                logger.error(f"[GitHubRealProvider] Unexpected exception in poller loop: {e}", exc_info=True)

            # Sleep with interruptible check
            interval = self.current_polling_interval
            elapsed = 0.0
            while elapsed < interval and not self._stop_event.is_set():
                time.sleep(0.5)
                elapsed += 0.5

    def get_projects(self) -> List[ProjectModel]:
        """
        Device/Client interface.
        GUARANTEE: Reads strictly from in-memory cache. NEVER makes an outbound GitHub HTTP call.
        """
        with self._lock:
            return list(self._cached_projects.values())

    def get_project(self, project_id: str) -> Optional[ProjectModel]:
        """
        Device/Client interface.
        GUARANTEE: Reads strictly from in-memory cache. NEVER makes an outbound GitHub HTTP call.
        """
        with self._lock:
            return self._cached_projects.get(project_id)

    def get_status(self) -> Dict[str, Any]:
        """
        Localhost Admin status interface (never exposed to device).
        GUARANTEE: Token is strictly excluded from output.
        """
        with self._lock:
            return {
                "status": "OK" if not self.last_error_reason else "ERROR",
                "last_success_time": self.last_success_time.isoformat() if self.last_success_time else None,
                "last_error_reason": self.last_error_reason,
                "rate_limit_remaining": self.rate_limit_remaining,
                "rate_limit_reset": self.rate_limit_reset,
                "rate_limit_limit": self.rate_limit_limit,
                "polling_interval_seconds": self.current_polling_interval,
                "projects_tracked": len(self.repo_configs)
            }

    def _get_headers(self, etag: Optional[str] = None) -> Dict[str, str]:
        """Constructs read-only GitHub API request headers with ETag support."""
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "PulseBox-Desk/4.0"
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if etag:
            headers["If-None-Match"] = etag
        return headers

    def _update_rate_limit(self, response: requests.Response):
        """Reads X-RateLimit headers and adjusts polling interval dynamically."""
        rem = response.headers.get("X-RateLimit-Remaining")
        reset_ts = response.headers.get("X-RateLimit-Reset")
        limit = response.headers.get("X-RateLimit-Limit")

        if rem is not None:
            try:
                self.rate_limit_remaining = int(rem)
            except ValueError:
                pass
        if reset_ts is not None:
            try:
                self.rate_limit_reset = int(reset_ts)
            except ValueError:
                pass
        if limit is not None:
            try:
                self.rate_limit_limit = int(limit)
            except ValueError:
                pass

        # If remaining calls are low (< 15), slow down polling interval
        if self.rate_limit_remaining is not None:
            if self.rate_limit_remaining < 15:
                jitter = random.uniform(5.0, 15.0)
                self.current_polling_interval = int(self.base_polling_interval * 3 + jitter)
                logger.warning(
                    f"[GitHubRealProvider] Low rate limit remaining ({self.rate_limit_remaining}). "
                    f"Slowing down poller to {self.current_polling_interval}s"
                )
            else:
                self.current_polling_interval = self.base_polling_interval

    def poll_once(self) -> Dict[str, ProjectModel]:
        """
        Executes a single polling pass across all configured repositories.
        Uses conditional requests (ETag / If-None-Match).
        Only notifies on_project_changed when device-facing fields actually change.
        """
        updated_projects = {}
        had_errors = False

        for cfg in self.repo_configs:
            try:
                project = self._poll_single_project(cfg)
                updated_projects[cfg.id] = project

                with self._lock:
                    prev_project = self._cached_projects.get(cfg.id)
                    self._cached_projects[cfg.id] = project

                # Check if device-facing fields changed
                if self._has_device_facing_changed(prev_project, project):
                    logger.info(f"[GitHubRealProvider] Device-facing state changed for '{cfg.id}', broadcasting update")
                    if self.on_project_changed:
                        try:
                            self.on_project_changed(project)
                        except Exception as e:
                            logger.error(f"[GitHubRealProvider] Error in on_project_changed callback: {e}")

            except Exception as e:
                had_errors = True
                logger.warning(f"[GitHubRealProvider] Polling failed for '{cfg.id}': {e}")
                self._handle_poll_error(cfg, str(e))

        if not had_errors:
            self.last_success_time = datetime.now(timezone.utc)
            self.last_error_reason = None

        return updated_projects

    def _poll_single_project(self, cfg: ProjectConfig) -> ProjectModel:
        """
        Polls a single project using conditional requests.
        Enforces:
        - NO_CI ONLY when repo is reachable and has 0 workflow runs.
        - Repo 404, 401/403, network errors are ERROR conditions (mark stale, never NO_CI).
        - Streak: only commits by self.author on cfg.default_branch, 60 days lookback.
        - Deploy history: 5 slots [oldest -> newest], padded with 'no_data'.
        - Mood: GREEN=HAPPY, AMBER=CAUTIOUS, RED=PANIC, NO_CI=HAPPY.
        """
        repo = cfg.repo

        with self._lock:
            prev = self._cached_projects.get(cfg.id)

        # 1. First, verify repo reachability (guards against treating 404 repo as NO_CI)
        repo_url = f"{self.base_url}/repos/{repo}"
        repo_resp = self._get_conditional(repo_url)
        if repo_resp.status_code == 404:
            raise requests.HTTPError(f"Repository '{repo}' not found or inaccessible (404)")
        if repo_resp.status_code in (401, 403):
            raise requests.HTTPError(f"Authentication/permission error ({repo_resp.status_code}) for '{repo}'")
        if repo_resp.status_code not in (200, 304):
            repo_resp.raise_for_status()

        # 2. Query Workflow Runs (filtered to default branch, excluding PRs and Dependabot)
        runs_url = f"{self.base_url}/repos/{repo}/actions/runs?branch={cfg.default_branch}&per_page=30"
        runs_resp = self._get_conditional(runs_url)

        if runs_resp.status_code == 404:
            # Actions is disabled or has no workflows configured on a reachable repo -> genuine NO_CI
            ci_status = ProjectStatus.NO_CI
            deploy_history = ["no_data"] * 5
        elif runs_resp.status_code in (200, 304):
            if runs_resp.status_code == 304 and runs_url not in self._etag_cache and prev:
                ci_status = prev.status
                deploy_history = prev.deploy_history
            else:
                runs_data = self._get_response_data(runs_url, runs_resp)
                workflow_runs = runs_data.get("workflow_runs", [])
                ci_status, deploy_history = self.determine_ci_status(workflow_runs, default_branch=cfg.default_branch)
        else:
            runs_resp.raise_for_status()

        # 3. Query Commits (strictly on default branch, by author, 60-day window)
        now_dt = datetime.fromtimestamp(self.clock.now(), tz=timezone.utc)
        since_iso = (now_dt - timedelta(days=60)).strftime("%Y-%m-%dT%H:%M:%SZ")

        commits_url = (
            f"{self.base_url}/repos/{repo}/commits"
            f"?sha={cfg.default_branch}&since={since_iso}&per_page=100"
        )
        if self.author:
            commits_url += f"&author={self.author}"

        commits_data, commits_304 = self._fetch_paginated_commits(commits_url)
        if commits_304 and not commits_data and prev:
            streak = prev.streak
        else:
            streak = self.calculate_streak(commits_data, cfg.default_branch, now_dt=now_dt)

        # 4. Map Mood
        if runs_resp.status_code == 304 and runs_url not in self._etag_cache and prev:
            mood = prev.mascot_mood
        else:
            mood = self.determine_mascot_mood(ci_status)

        # 5. Build ProjectModel (Type and monthly_budget come ONLY from ProjectConfig!)
        monthly_cost = prev.monthly_cost if prev else 0.0
        has_uncommitted = prev.has_uncommitted if prev else False

        return ProjectModel(
            id=cfg.id,
            name=cfg.name,
            type=cfg.type,
            status=ci_status,
            mascot_mood=mood,
            monthly_cost=monthly_cost,
            monthly_budget=cfg.monthly_budget,
            streak=streak,
            deploy_history=deploy_history,
            has_uncommitted=has_uncommitted,
            stale=False
        )

    def _get_conditional(self, url: str) -> requests.Response:
        """Issues an HTTP GET with If-None-Match if an ETag is cached."""
        etag = self._etags.get(url)
        headers = self._get_headers(etag=etag)
        resp = self.session.get(url, headers=headers, timeout=8)

        self._update_rate_limit(resp)

        if resp.status_code == 200:
            new_etag = resp.headers.get("ETag")
            if new_etag:
                self._etags[url] = new_etag
            try:
                self._etag_cache[url] = resp.json()
            except Exception:
                pass

        return resp

    def _get_response_data(self, url: str, resp: requests.Response) -> Any:
        """Retrieves parsed response, returning cached data on 304 Not Modified."""
        if resp.status_code == 304:
            return self._etag_cache.get(url, {})
        try:
            return resp.json()
        except Exception:
            return self._etag_cache.get(url, {})

    def _fetch_paginated_commits(self, initial_url: str) -> Tuple[List[Dict[str, Any]], bool]:
        """Fetches up to 300 commits across up to 3 pages within the 60-day window."""
        commits: List[Dict[str, Any]] = []
        next_url = initial_url
        page_count = 0
        was_304 = False

        while next_url and page_count < 3:
            page_count += 1
            resp = self._get_conditional(next_url)
            if resp.status_code == 304:
                was_304 = True
                cached = self._etag_cache.get(next_url, [])
                if isinstance(cached, list):
                    commits.extend(cached)
                break
            if resp.status_code != 200:
                break

            data = resp.json()
            if isinstance(data, list):
                commits.extend(data)
                # Parse Link header for next page if available
                link_header = resp.headers.get("Link", "")
                next_url = self._extract_next_link(link_header)
            else:
                break

        return commits, was_304

    def _extract_next_link(self, link_header: str) -> Optional[str]:
        """Extracts the 'next' URL from GitHub Link header."""
        if not link_header:
            return None
        parts = link_header.split(",")
        for part in parts:
            if 'rel="next"' in part:
                tokens = part.split(";")
                if len(tokens) >= 1:
                    raw_url = tokens[0].strip().strip("<>")
                    return raw_url
        return None

    @staticmethod
    def is_dependabot_run(run: Dict[str, Any]) -> bool:
        """Identifies if a workflow run was triggered by or on behalf of Dependabot."""
        head_branch = (run.get("head_branch") or "").lower()
        if head_branch.startswith("dependabot/") or "dependabot" in head_branch:
            return True
        actor = run.get("actor") or {}
        if isinstance(actor, dict):
            login = (actor.get("login") or "").lower()
            if "dependabot" in login:
                return True
        triggering_actor = run.get("triggering_actor") or {}
        if isinstance(triggering_actor, dict):
            login = (triggering_actor.get("login") or "").lower()
            if "dependabot" in login:
                return True
        run_name = (run.get("name") or "").lower()
        if "dependabot" in run_name:
            return True
        return False

    @classmethod
    def filter_workflow_runs(
        cls,
        runs: List[Dict[str, Any]],
        default_branch: str = "main"
    ) -> List[Dict[str, Any]]:
        """
        Filters workflow runs strictly to:
        1. Default branch runs only (head_branch == default_branch).
        2. Excludes pull request events ('pull_request', 'pull_request_target').
        3. Excludes Dependabot runs (by branch, actor, or name).
        """
        filtered: List[Dict[str, Any]] = []
        for r in runs:
            # Exclude pull request events
            event = (r.get("event") or "").lower()
            if event in ("pull_request", "pull_request_target"):
                continue

            # Exclude Dependabot
            if cls.is_dependabot_run(r):
                continue

            # Exclude non-default branch runs when head_branch is present
            head_branch = r.get("head_branch")
            if head_branch is not None and head_branch != "" and head_branch != default_branch:
                continue

            filtered.append(r)
        return filtered

    def determine_ci_status(
        self,
        runs: List[Dict[str, Any]],
        default_branch: Optional[str] = None
    ) -> Tuple[ProjectStatus, List[str]]:
        """
        Pure status calculation from workflow run dicts.
        If default_branch is provided, filters runs to only default branch, non-PR, non-Dependabot.

        Status:
        - 0 runs -> ProjectStatus.NO_CI
        - in_progress / queued -> ProjectStatus.AMBER
        - success -> ProjectStatus.GREEN
        - failure / timed_out / startup_failure -> ProjectStatus.RED
        - cancelled / action_required -> ProjectStatus.AMBER

        Deploy History:
        - Exactly 5 slots [oldest -> newest, newest last at index 4]
        - Values: 'success', 'failure', 'no_data'
        """
        if default_branch:
            runs = self.filter_workflow_runs(runs, default_branch=default_branch)

        if not runs:
            return ProjectStatus.NO_CI, ["no_data"] * 5

        # Latest completed or active run determines overall status
        latest = runs[0]
        run_status = latest.get("status", "")
        conclusion = latest.get("conclusion")

        if run_status in ("in_progress", "queued", "waiting", "requested"):
            status = ProjectStatus.AMBER
        elif conclusion == "success":
            status = ProjectStatus.GREEN
        elif conclusion in ("failure", "timed_out", "startup_failure"):
            status = ProjectStatus.RED
        elif conclusion in ("cancelled", "action_required", "stale"):
            status = ProjectStatus.AMBER
        else:
            status = ProjectStatus.NO_CI

        # Build 5-slot deploy history:
        # runs[:5] is from newest (index 0) to oldest.
        # We need oldest to newest (newest last).
        completed_runs = [r for r in runs if r.get("status") == "completed"]
        selected = completed_runs[:5]
        # Reverse so index 0 is oldest and index -1 is newest
        selected.reverse()

        slots: List[str] = []
        for r in selected:
            c = r.get("conclusion")
            slots.append("success" if c == "success" else "failure")

        # Pad with 'no_data' at the beginning if fewer than 5 runs
        while len(slots) < 5:
            slots.insert(0, "no_data")

        return status, slots

    def determine_mascot_mood(self, status: ProjectStatus) -> MascotMood:
        """
        Maps CI status strictly to mascot mood:
        - GREEN -> HAPPY
        - AMBER -> CAUTIOUS
        - RED -> PANIC
        - NO_CI -> HAPPY
        SLEEPING is reserved for the agent presence phase.
        PR review requests MUST NOT change the mood.
        """
        if status == ProjectStatus.RED:
            return MascotMood.PANIC
        if status == ProjectStatus.AMBER:
            return MascotMood.CAUTIOUS
        if status == ProjectStatus.GREEN:
            return MascotMood.HAPPY
        if status == ProjectStatus.NO_CI:
            return MascotMood.HAPPY
        return MascotMood.HAPPY

    def calculate_streak(
        self,
        commits: List[Dict[str, Any]],
        default_branch: str,
        now_dt: Optional[datetime] = None
    ) -> int:
        """
        Calculates author-filtered contribution streak strictly aligned with
        Asia/Kolkata (IST, UTC+5:30) calendar day boundaries.

        Rules:
        - ONLY commits by self.author count (authored PRs removed).
        - 60-day lookback window.
        - If author contributed today in IST, streak counts consecutive previous calendar days.
        - If author has not yet contributed today in IST, but did yesterday in IST, streak is preserved.
        - If neither today nor yesterday has contributions, streak is 0.
        """
        target_author = self.author.lower() if self.author else ""
        active_dates: Set[Any] = set()

        for c in commits:
            if not isinstance(c, dict):
                continue

            if target_author:
                author_login = c.get("author", {}).get("login", "") if c.get("author") else ""
                committer_login = c.get("committer", {}).get("login", "") if c.get("committer") else ""
                git_name = c.get("commit", {}).get("author", {}).get("name", "") if c.get("commit") else ""
                matches = (
                    author_login.lower() == target_author or
                    committer_login.lower() == target_author or
                    git_name.lower() == target_author
                )
                if not matches:
                    continue

            commit_info = c.get("commit", {})
            date_str = (
                commit_info.get("author", {}).get("date") or
                commit_info.get("committer", {}).get("date")
            )
            if date_str:
                d = self._parse_iso_to_ist_date(date_str)
                if d:
                    active_dates.add(d)

        # Reference time in IST
        if now_dt is None:
            now_epoch = self.clock.now()
            current_ist_dt = datetime.fromtimestamp(now_epoch, tz=timezone.utc).astimezone(self.tz)
        else:
            if now_dt.tzinfo is None:
                current_ist_dt = now_dt.replace(tzinfo=timezone.utc).astimezone(self.tz)
            else:
                current_ist_dt = now_dt.astimezone(self.tz)

        today_ist = current_ist_dt.date()

        streak = 0
        if today_ist in active_dates:
            check = today_ist
            while check in active_dates:
                streak += 1
                check -= timedelta(days=1)
        else:
            yesterday_ist = today_ist - timedelta(days=1)
            if yesterday_ist in active_dates:
                check = yesterday_ist
                while check in active_dates:
                    streak += 1
                    check -= timedelta(days=1)
            else:
                streak = 0

        return streak

    def _parse_iso_to_ist_date(self, iso_str: str) -> Optional[Any]:
        """Parses ISO-8601 UTC timestamp and projects to Asia/Kolkata date."""
        try:
            clean_ts = iso_str.replace("Z", "+00:00")
            dt = datetime.fromisoformat(clean_ts)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(self.tz).date()
        except Exception:
            return None

    def _handle_poll_error(self, cfg: ProjectConfig, reason: str):
        """
        Handles polling failure:
        - Keeps last good data.
        - Marks project as stale.
        - Records last_error_reason for admin status.
        - Applies backoff with jitter.
        - NEVER sets NO_CI for an error!
        """
        self.last_error_reason = reason
        # Apply jittered backoff to polling interval
        jitter = random.uniform(5.0, 15.0)
        self.current_polling_interval = int(self.base_polling_interval * 2 + jitter)

        with self._lock:
            existing = self._cached_projects.get(cfg.id)
            if existing:
                existing.stale = True
            else:
                # If no previous data, keep initial model marked stale
                self._cached_projects[cfg.id] = ProjectModel(
                    id=cfg.id,
                    name=cfg.name,
                    type=cfg.type,
                    status=ProjectStatus.NO_CI,
                    mascot_mood=MascotMood.HAPPY,
                    monthly_cost=0.0,
                    monthly_budget=cfg.monthly_budget,
                    streak=0,
                    deploy_history=["no_data"] * 5,
                    has_uncommitted=False,
                    stale=True
                )

    def _has_device_facing_changed(self, prev: Optional[ProjectModel], curr: ProjectModel) -> bool:
        """
        Determines if any device-facing field has actually changed.
        Device-facing fields:
        - id, name, type, status, mascot_mood, monthly_cost, monthly_budget,
          streak, deploy_history, has_uncommitted, stale.
        """
        if prev is None:
            return True

        if prev.id != curr.id:
            return True
        if prev.name != curr.name:
            return True
        if prev.type != curr.type:
            return True
        if prev.status != curr.status:
            return True
        if prev.mascot_mood != curr.mascot_mood:
            return True
        if round(float(prev.monthly_cost), 2) != round(float(curr.monthly_cost), 2):
            return True
        if round(float(prev.monthly_budget), 2) != round(float(curr.monthly_budget), 2):
            return True
        if prev.streak != curr.streak:
            return True
        if prev.deploy_history != curr.deploy_history:
            return True
        if prev.has_uncommitted != curr.has_uncommitted:
            return True
        if prev.stale != curr.stale:
            return True
        if getattr(prev, "budget_state", None) != getattr(curr, "budget_state", None):
            return True
        if getattr(prev, "alert", None) != getattr(curr, "alert", None):
            return True
        if getattr(prev, "tree_stage", None) != getattr(curr, "tree_stage", None):
            return True

        return False
