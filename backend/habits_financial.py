"""
PulseBox Desk — Phase 7: Habits & Financial Logic
Provides calculations, detection algorithms, and SQLite storage for:
- Piggy-bank budget state (OK, WARN, OVER) with 80% and 100% thresholds
- Cost spike detection (velocity exceeds 25% of 7-day average AND min $2 increase)
- Zombie resource detection (14+ days inactivity AND monthly cost > $10)
- Single alert pip determination (NONE, SPIKE, ZOMBIE; ZOMBIE takes precedence)
- Tree stage determination (GROWN <=7d, SAPLING 8-21d, WILTED >21d or never)
- Night mode in Asia/Kolkata (22:00 to 06:00) with injectable BaseClock
- SQLite storage for daily cost samples (1 sample per project per day)
"""

import math
import sqlite3
import threading
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import List, Dict, Any, Optional, Union

try:
    from zoneinfo import ZoneInfo
except ImportError:
    from backports.zoneinfo import ZoneInfo  # type: ignore

from clock import BaseClock, SystemClock
from config import Config
from models import BudgetState, ProjectAlert, TreeStage


# ==============================================================================
# 1. Budget State Calculation
# ==============================================================================

def determine_budget_state(monthly_cost: float, monthly_budget: float) -> BudgetState:
    """
    Computes budget state from monthly_cost vs monthly_budget:
    - If budget is <= 0 or missing: OK (no piggy shown on device).
    - If cost / budget < 0.80 (e.g. 79%): OK
    - If 0.80 <= cost / budget <= 1.00 (e.g. 80%, 100%): WARN (cracked piggy)
    - If cost / budget > 1.00 (e.g. 101%): OVER (broken piggy & red cost text)
    """
    cost_val = max(0.0, float(monthly_cost or 0.0))
    budget_val = float(monthly_budget or 0.0)

    if budget_val <= 0.0:
        return BudgetState.OK

    ratio = cost_val / budget_val

    # Floating point tolerance: 79% -> OK, 80% -> WARN, 100% -> WARN, 101% -> OVER
    if ratio < 0.799999:
        return BudgetState.OK
    elif ratio <= 1.000001:
        return BudgetState.WARN
    else:
        return BudgetState.OVER


# ==============================================================================
# 2. Cost History SQLite Store (1 sample per project per day)
# ==============================================================================

class CostHistoryStore:
    """
    Thread-safe SQLite store for historical daily cost samples.
    Schema: (project_id TEXT, date_str TEXT, cost REAL, recorded_at REAL, PRIMARY KEY (project_id, date_str))
    """

    def __init__(self, db_path: Union[str, Path] = ":memory:"):
        self.db_path = str(db_path)
        self._lock = threading.Lock()
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._get_connection()
            try:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS cost_samples (
                        project_id TEXT NOT NULL,
                        date_str TEXT NOT NULL,
                        cost REAL NOT NULL,
                        recorded_at REAL NOT NULL,
                        PRIMARY KEY (project_id, date_str)
                    );
                """)
                conn.commit()
            finally:
                conn.close()

    def record_cost_sample(
        self,
        project_id: str,
        cost: float,
        date_str: Optional[str] = None,
        timestamp: Optional[float] = None
    ) -> None:
        """
        Records or updates the daily cost sample for a project.
        If date_str is omitted, computes YYYY-MM-DD in Asia/Kolkata.
        """
        ts = float(timestamp if timestamp is not None else datetime.now(timezone.utc).timestamp())
        if not date_str:
            tz = ZoneInfo("Asia/Kolkata")
            dt = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(tz)
            date_str = dt.strftime("%Y-%m-%d")

        cost_val = round(float(cost), 2)

        with self._lock:
            conn = self._get_connection()
            try:
                conn.execute("""
                    INSERT INTO cost_samples (project_id, date_str, cost, recorded_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(project_id, date_str) DO UPDATE SET
                        cost = excluded.cost,
                        recorded_at = excluded.recorded_at;
                """, (project_id, date_str, cost_val, ts))
                conn.commit()
            finally:
                conn.close()

    def get_cost_history(self, project_id: str, days: int = 7) -> List[Dict[str, Any]]:
        """
        Returns up to `days` daily cost records in chronological order (oldest -> newest).
        """
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                cur.execute("""
                    SELECT project_id, date_str, cost, recorded_at
                    FROM cost_samples
                    WHERE project_id = ?
                    ORDER BY date_str DESC
                    LIMIT ?;
                """, (project_id, max(1, days)))
                rows = cur.fetchall()
                # Reverse to get chronological order (oldest first)
                results = [
                    {
                        "project_id": r["project_id"],
                        "date": r["date_str"],
                        "cost": float(r["cost"]),
                        "recorded_at": float(r["recorded_at"])
                    }
                    for r in reversed(rows)
                ]
                return results
            finally:
                conn.close()

    def get_7day_average(self, project_id: str, before_date_str: Optional[str] = None) -> float:
        """
        Calculates the average cost from the past up to 7 samples.
        If before_date_str is given, considers samples strictly prior to before_date_str.
        """
        with self._lock:
            conn = self._get_connection()
            try:
                cur = conn.cursor()
                if before_date_str:
                    cur.execute("""
                        SELECT cost FROM cost_samples
                        WHERE project_id = ? AND date_str < ?
                        ORDER BY date_str DESC
                        LIMIT 7;
                    """, (project_id, before_date_str))
                else:
                    cur.execute("""
                        SELECT cost FROM cost_samples
                        WHERE project_id = ?
                        ORDER BY date_str DESC
                        LIMIT 7;
                    """, (project_id,))
                rows = cur.fetchall()
                if not rows:
                    return 0.0
                total = sum(float(r["cost"]) for r in rows)
                return round(total / len(rows), 2)
            finally:
                conn.close()


# ==============================================================================
# 3. Cost Spike Detection
# ==============================================================================

def detect_cost_spike(
    today_cost: float,
    past_7day_avg: float,
    spike_percent: Optional[float] = None,
    min_increase: Optional[float] = None
) -> bool:
    """
    Spike detection rule:
    - Today's cost is >25% above the 7-day average
      AND the absolute increase is at least a configurable minimum (default $2).
    - If 7-day average is 0.0 or negative, returns False.
    - Spike percent and minimum increase default to Config or provided values.
    """
    pct_thresh = float(spike_percent if spike_percent is not None else getattr(Config, "COST_SPIKE_PERCENT", 25.0))
    min_inc = float(min_increase if min_increase is not None else getattr(Config, "COST_SPIKE_MIN_INCREASE", 2.0))

    if past_7day_avg <= 0.0:
        return False

    increase_amount = today_cost - past_7day_avg
    if increase_amount < min_inc:
        return False

    percent_increase = (increase_amount / past_7day_avg) * 100.0
    return percent_increase > pct_thresh


# ==============================================================================
# 4. Zombie (Forgotten Resource) Detection
# ==============================================================================

def detect_zombie(
    days_inactive: int,
    monthly_cost: float,
    days_threshold: Optional[int] = None,
    cost_threshold: Optional[float] = None
) -> bool:
    """
    Zombie resource rule:
    - No commits on the default branch for 14+ days (days_inactive >= 14)
      AND monthly_cost above a configurable threshold (default $10).
    """
    d_thresh = int(days_threshold if days_threshold is not None else getattr(Config, "ZOMBIE_DAYS_INACTIVE", 14))
    c_thresh = float(cost_threshold if cost_threshold is not None else getattr(Config, "ZOMBIE_MIN_COST", 10.0))

    return (days_inactive >= d_thresh) and (monthly_cost > c_thresh)


# ==============================================================================
# 5. Alert Precedence (ONE Pip in Status Bar)
# ==============================================================================

def determine_project_alert(is_spike: bool, is_zombie: bool) -> ProjectAlert:
    """
    Determines single alert pip state.
    Precedence: ZOMBIE (red-orange) is more severe than SPIKE (amber).
    """
    if is_zombie:
        return ProjectAlert.ZOMBIE
    if is_spike:
        return ProjectAlert.SPIKE
    return ProjectAlert.NONE


# ==============================================================================
# 6. Tree Stage Determination
# ==============================================================================

def determine_tree_stage(
    days_since_deploy: Optional[int],
    grown_days: Optional[int] = None,
    sapling_days: Optional[int] = None
) -> TreeStage:
    """
    Tree stage from deploy activity:
    - GROWN: Successful deploy in last 7 days (0 <= days <= 7)
    - SAPLING: Deploy in 8-21 days (8 <= days <= 21)
    - WILTED: Beyond 21 days (> 21) or never (None)
    """
    g_days = int(grown_days if grown_days is not None else getattr(Config, "TREE_GROWN_DAYS", 7))
    s_days = int(sapling_days if sapling_days is not None else getattr(Config, "TREE_SAPLING_DAYS", 21))

    if days_since_deploy is None or days_since_deploy < 0:
        return TreeStage.WILTED

    if days_since_deploy <= g_days:
        return TreeStage.GROWN
    elif days_since_deploy <= s_days:
        return TreeStage.SAPLING
    else:
        return TreeStage.WILTED


# ==============================================================================
# 7. Night Mode in Asia/Kolkata
# ==============================================================================

def is_night_in_kolkata(
    clock: Optional[BaseClock] = None,
    tz_name: Optional[str] = None,
    start_hour: Optional[int] = None,
    end_hour: Optional[int] = None
) -> bool:
    """
    Evaluates whether the time is between start_hour (22:00) and end_hour (06:00)
    in the Asia/Kolkata timezone using the injectable BaseClock.
    - 21:59 -> False
    - 22:00 -> True
    - 05:59 -> True
    - 06:00 -> False
    """
    clk = clock or SystemClock()
    tz_str = tz_name or getattr(Config, "TIMEZONE_KOLKATA", "Asia/Kolkata")
    s_hour = int(start_hour if start_hour is not None else getattr(Config, "NIGHT_START_HOUR", 22))
    e_hour = int(end_hour if end_hour is not None else getattr(Config, "NIGHT_END_HOUR", 6))

    try:
        tz = ZoneInfo(tz_str)
    except Exception:
        tz = ZoneInfo("Asia/Kolkata")

    now_epoch = clk.now()
    dt = datetime.fromtimestamp(now_epoch, tz=timezone.utc).astimezone(tz)
    hour = dt.hour

    if s_hour > e_hour:
        # Crosses midnight: 22:00 to 05:59:59
        return (hour >= s_hour) or (hour < e_hour)
    else:
        return s_hour <= hour < e_hour
