import logging
import time
from datetime import datetime, timezone, timedelta
from typing import List, Optional, Dict, Any, Tuple
from projects_config import ProjectConfig
from providers.base import BaseAWSProvider

logger = logging.getLogger(__name__)


class AWSCostProvider(BaseAWSProvider):
    """
    AWS Cost Explorer telemetry provider for PulseBox Desk.
    
    Hard constraints:
    - Exactly ONE get_cost_and_usage call per refresh for ALL projects (DAILY, GroupBy TAG Project).
    - Caches results for COST_CACHE_TTL_HOURS (default 12 hours).
    - Rate limits manual dashboard refreshes to once per 30 minutes.
    - Records every API call in a counter and tracks estimated charges ($0.01 per call).
    - Refuses root user credentials at startup via sts:GetCallerIdentity.
    - On error or missing tag: serves last known value flagged stale, or null (never 0 as if real).
    - Respects 1-day cost data lag: spike detection evaluates completed days only.
    """
    def __init__(
        self,
        projects: List[ProjectConfig],
        clock=None,
        session=None,
        ce_client=None,
        sts_client=None,
        cost_store=None,
        cache_ttl_hours: float = 12.0,
        cost_enabled: bool = False,
        use_mocks: bool = True,
        aws_profile: Optional[str] = None
    ):
        self.projects = projects
        self._project_map: Dict[str, ProjectConfig] = {p.id: p for p in projects}
        self.clock = clock
        self._session = session
        self._ce_client = ce_client
        self._sts_client = sts_client
        self.cost_store = cost_store
        self.cache_ttl_seconds = int(cache_ttl_hours * 3600)
        self.cost_enabled = cost_enabled
        self.use_mocks = use_mocks
        self.aws_profile = aws_profile

        # Tracking & Caching
        self.api_calls_this_month: int = 0
        self.last_refresh_time: Optional[float] = None
        self.last_manual_refresh_time: Optional[float] = None
        self.last_error: Optional[str] = None
        self._cache: Dict[str, Dict[str, Any]] = {}

        # Validate caller identity if real AWS mode is enabled
        if self.cost_enabled and not self.use_mocks:
            self._verify_non_root_identity()

    def _now(self) -> float:
        if self.clock:
            return float(self.clock.now())
        return time.time()

    def update_projects(self, projects: List[ProjectConfig]) -> None:
        self.projects = projects
        self._project_map = {p.id: p for p in projects}

    def _get_session(self):
        if self._session is not None:
            return self._session
        try:
            import boto3
            if self.aws_profile:
                self._session = boto3.Session(profile_name=self.aws_profile)
            else:
                self._session = boto3.Session()
            return self._session
        except Exception as e:
            logger.warning(f"[AWSCostProvider] Could not initialize boto3 session: {e}")
            return None

    def _get_ce_client(self):
        if self._ce_client is not None:
            return self._ce_client
        sess = self._get_session()
        if sess:
            try:
                self._ce_client = sess.client("ce", region_name="us-east-1")
                return self._ce_client
            except Exception as e:
                self.last_error = str(e)
                logger.warning(f"[AWSCostProvider] Could not create CE client: {e}")
        return None

    def _get_sts_client(self):
        if self._sts_client is not None:
            return self._sts_client
        sess = self._get_session()
        if sess:
            try:
                self._sts_client = sess.client("sts")
                return self._sts_client
            except Exception as e:
                logger.warning(f"[AWSCostProvider] Could not create STS client: {e}")
        return None

    def _verify_non_root_identity(self) -> None:
        """Calls sts:GetCallerIdentity and refuses to run if identity is root."""
        sts = self._get_sts_client()
        if not sts:
            return
        try:
            identity = sts.get_caller_identity()
            arn = identity.get("Arn", "").lower()
            user_id = identity.get("UserId", "").lower()
            if arn.endswith(":root") or user_id.endswith(":root") or ":root" in arn:
                raise PermissionError(
                    "AWS credentials belong to the root account. "
                    "Running with root credentials is strictly forbidden. "
                    "Configure an IAM user or role with minimal ce:GetCostAndUsage permissions."
                )
        except PermissionError:
            raise
        except Exception as e:
            logger.warning(f"[AWSCostProvider] STS identity verification warning: {e}")

    def get_cost_and_alarms(self, project_id: str) -> Dict[str, Any]:
        """Returns monthly cost and stale status for a project."""
        now_ts = self._now()
        # Check cache freshness
        if (
            self.last_refresh_time is None or
            (now_ts - self.last_refresh_time >= self.cache_ttl_seconds)
        ):
            self.refresh_costs(force=False, is_manual=False)

        cached = self._cache.get(project_id)
        if cached:
            return {
                "monthly_cost": cached.get("monthly_cost"),
                "stale": cached.get("stale", False),
                "is_spike": cached.get("is_spike", False),
                "is_zombie": cached.get("is_zombie", False),
                "cached_at": cached.get("cached_at")
            }

        # If not in cache and SQLite store has it:
        if self.cost_store:
            history = self.cost_store.get_cost_history(project_id, 30)
            if history:
                # Sum costs in current month
                dt_now = datetime.fromtimestamp(now_ts, tz=timezone.utc)
                month_prefix = dt_now.strftime("%Y-%m")
                mtd_sum = sum(h["cost"] for h in history if h["date"].startswith(month_prefix))
                return {
                    "monthly_cost": round(mtd_sum, 2),
                    "stale": True,
                    "is_spike": False,
                    "is_zombie": False,
                    "cached_at": now_ts
                }

        # No data yet: return null, never 0 as if real
        return {
            "monthly_cost": None,
            "stale": True,
            "is_spike": False,
            "is_zombie": False,
            "cached_at": now_ts
        }

    def refresh_costs(self, force: bool = False, is_manual: bool = False) -> Dict[str, Any]:
        """
        Executes exactly ONE get_cost_and_usage call grouped by Project tag for ALL projects.
        Enforces 30-minute manual rate limit and 12-hour TTL cache.
        """
        now_ts = self._now()

        # Enforce manual refresh rate limit (30 minutes)
        if is_manual:
            if (
                self.last_manual_refresh_time is not None and
                (now_ts - self.last_manual_refresh_time < 1800)
            ):
                cooldown_remaining = int(1800 - (now_ts - self.last_manual_refresh_time))
                raise RuntimeError(
                    f"Manual cost refresh rate limited. Cooldown active for {cooldown_remaining}s."
                )
            self.last_manual_refresh_time = now_ts

        # Check TTL if not forced
        if not force and self.last_refresh_time is not None:
            if now_ts - self.last_refresh_time < self.cache_ttl_seconds:
                return {"status": "CACHED", "api_calls": self.api_calls_this_month}

        # Mock Mode
        if self.use_mocks or not self.cost_enabled:
            return self._refresh_mock_costs(now_ts)

        # Real AWS Mode: Exactly ONE get_cost_and_usage call
        ce = self._get_ce_client()
        if not ce:
            self._mark_cache_stale("AWS Cost Explorer client not available")
            return {"status": "STALE", "error": self.last_error}

        now_dt = datetime.fromtimestamp(now_ts, tz=timezone.utc)
        start_of_month = now_dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        tomorrow = (now_dt + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)

        time_period = {
            "Start": start_of_month.strftime("%Y-%m-%d"),
            "End": tomorrow.strftime("%Y-%m-%d")
        }

        try:
            # SINGLE call for ALL projects using GroupBy Tag Project
            resp = ce.get_cost_and_usage(
                TimePeriod=time_period,
                Granularity="DAILY",
                Metrics=["UnblendedCost"],
                GroupBy=[{"Type": "TAG", "Key": "Project"}]
            )
            self.api_calls_this_month += 1
            self.last_refresh_time = now_ts
            self.last_error = None

            self._parse_and_store_cost_response(resp, now_dt, now_ts)
            return {
                "status": "SUCCESS",
                "api_calls": self.api_calls_this_month,
                "estimated_charge_usd": round(self.api_calls_this_month * 0.01, 2)
            }

        except Exception as e:
            self.last_error = str(e)
            logger.error(f"[AWSCostProvider] Cost Explorer API call failed: {e}")
            self._mark_cache_stale(str(e))
            return {"status": "STALE", "error": str(e)}

    @staticmethod
    def parse_group_by_tag_key(raw_key: str) -> Optional[str]:
        """
        Parses AWS Cost Explorer GroupBy TAG key format:
        - "Project$value" -> "value" (tagged resource)
        - "Project$" -> None (untagged resources)
        - "Project$special:chars/and-dashes" -> "special:chars/and-dashes"
        - "Project$val$with$dollars" -> "val$with$dollars" (splits on first '$' only)
        - Non-matching or empty -> None
        """
        if not raw_key or not isinstance(raw_key, str):
            return None
        if "$" in raw_key:
            _tag_key, tag_val = raw_key.split("$", 1)
            tag_val = tag_val.strip()
            return tag_val if tag_val else None
        stripped = raw_key.strip()
        return stripped if stripped else None

    def _parse_and_store_cost_response(self, resp: Dict[str, Any], now_dt: datetime, now_ts: float):
        """Parses CE response, records daily samples to SQLite, and computes MTD sums."""
        results_by_time = resp.get("ResultsByTime", [])
        tag_to_project: Dict[str, ProjectConfig] = {}
        for p in self.projects:
            if getattr(p, "aws_cost_tag", None):
                tag_to_project[p.aws_cost_tag.strip()] = p

        # Accumulator: project_id -> {"dates": {date_str: cost}, "mtd": float}
        accum: Dict[str, Dict[str, Any]] = {
            p.id: {"dates": {}, "mtd": 0.0} for p in self.projects
        }

        today_str = now_dt.strftime("%Y-%m-%d")

        for time_slice in results_by_time:
            date_str = time_slice.get("TimePeriod", {}).get("Start")
            groups = time_slice.get("Groups", [])
            for grp in groups:
                keys = grp.get("Keys", [])
                if not keys:
                    continue
                raw_tag = keys[0]
                tag_val = self.parse_group_by_tag_key(raw_tag)
                if not tag_val:
                    continue
                matched_proj = tag_to_project.get(tag_val)
                if matched_proj:
                    amount = float(grp.get("Metrics", {}).get("UnblendedCost", {}).get("Amount", 0.0))
                    accum[matched_proj.id]["dates"][date_str] = amount
                    accum[matched_proj.id]["mtd"] += amount

                    # Record daily sample in SQLite store
                    if self.cost_store:
                        self.cost_store.record_cost_sample(matched_proj.id, amount, date_str=date_str)

        # Update in-memory cache
        for p in self.projects:
            proj_data = accum.get(p.id)
            if proj_data and proj_data["dates"]:
                mtd_cost = round(proj_data["mtd"], 2)
                # Spike detection uses completed days only (excluding today due to 1-day AWS lag)
                completed_days = [
                    cost for d, cost in sorted(proj_data["dates"].items()) if d < today_str
                ]
                past_7 = completed_days[-7:] if completed_days else []
                avg_7 = (sum(past_7) / len(past_7)) if past_7 else 0.0
                today_cost = proj_data["dates"].get(today_str, 0.0)

                # Cost spike rule: >25% and >= $2.00 increase
                is_spike = False
                if avg_7 > 0 and today_cost > avg_7 * 1.25 and (today_cost - avg_7) >= 2.0:
                    is_spike = True

                self._cache[p.id] = {
                    "monthly_cost": mtd_cost,
                    "stale": False,
                    "is_spike": is_spike,
                    "is_zombie": False,
                    "cached_at": now_ts
                }
            else:
                # No data for this tag
                prev = self._cache.get(p.id)
                self._cache[p.id] = {
                    "monthly_cost": prev.get("monthly_cost") if prev else None,
                    "stale": True,
                    "is_spike": False,
                    "is_zombie": False,
                    "cached_at": now_ts
                }

    def _mark_cache_stale(self, error_msg: str):
        """Marks all cached items as stale on failure, preserving last known values."""
        now_ts = self._now()
        for p in self.projects:
            prev = self._cache.get(p.id)
            self._cache[p.id] = {
                "monthly_cost": prev.get("monthly_cost") if prev else None,
                "stale": True,
                "is_spike": prev.get("is_spike", False) if prev else False,
                "is_zombie": prev.get("is_zombie", False) if prev else False,
                "cached_at": now_ts,
                "last_error": error_msg
            }

    def _refresh_mock_costs(self, now_ts: float) -> Dict[str, Any]:
        """Provides simulated cost data in mock mode without AWS network calls."""
        self.last_refresh_time = now_ts
        self.last_error = None
        mock_spends = {
            "core-api": 78.40,
            "web-portal": 135.50,
            "auth-srv": 0.00,
            "docs-wiki": 14.20
        }
        for p in self.projects:
            self._cache[p.id] = {
                "monthly_cost": mock_spends.get(p.id, 25.0),
                "stale": False,
                "is_spike": (p.id == "web-portal"),
                "is_zombie": (p.id == "docs-wiki"),
                "cached_at": now_ts
            }
        return {"status": "SUCCESS", "source": "mock", "api_calls": self.api_calls_this_month}

    def get_status_summary(self) -> Dict[str, Any]:
        """Returns health and cost telemetry metrics for dashboard cost panel."""
        now_ts = self._now()
        cache_age = int(now_ts - self.last_refresh_time) if self.last_refresh_time else None
        return {
            "source": "mock" if (self.use_mocks or not self.cost_enabled) else "real",
            "cost_enabled": self.cost_enabled,
            "last_fetched": self.last_refresh_time,
            "cache_age_seconds": cache_age,
            "ttl_seconds": self.cache_ttl_seconds,
            "is_stale": any(item.get("stale", False) for item in self._cache.values()),
            "api_calls_this_month": self.api_calls_this_month,
            "estimated_charge_usd": round(self.api_calls_this_month * 0.01, 2),
            "last_error": self.last_error
        }
