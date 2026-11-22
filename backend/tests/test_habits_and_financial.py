import os
import pytest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from clock import FakeClock
from config import Config
from models import (
    BudgetState,
    ProjectAlert,
    TreeStage,
    ProjectModel,
    ProjectType,
    ProjectStatus,
    MascotMood
)
from habits_financial import (
    determine_budget_state,
    detect_cost_spike,
    detect_zombie,
    determine_project_alert,
    determine_tree_stage,
    is_night_in_kolkata,
    CostHistoryStore
)
from providers.github_provider import GitHubRealProvider


# ==============================================================================
# 1. Budget State Thresholds (79%, 80%, 100%, 101%, and Zero Budget)
# ==============================================================================

def test_budget_state_thresholds():
    # 79% -> OK
    assert determine_budget_state(monthly_cost=79.0, monthly_budget=100.0) == BudgetState.OK

    # 80% boundary -> WARN
    assert determine_budget_state(monthly_cost=80.0, monthly_budget=100.0) == BudgetState.WARN

    # 100% boundary -> WARN
    assert determine_budget_state(monthly_cost=100.0, monthly_budget=100.0) == BudgetState.WARN

    # 101% -> OVER
    assert determine_budget_state(monthly_cost=101.0, monthly_budget=100.0) == BudgetState.OVER

    # Zero budget or missing budget -> OK (device shows no piggy bank)
    assert determine_budget_state(monthly_cost=0.0, monthly_budget=0.0) == BudgetState.OK
    assert determine_budget_state(monthly_cost=50.0, monthly_budget=0.0) == BudgetState.OK
    assert determine_budget_state(monthly_cost=120.0, monthly_budget=-10.0) == BudgetState.OK


# ==============================================================================
# 2. Cost Spike Detection (With and Without Minimum-Increase Rule)
# ==============================================================================

def test_spike_detection_with_and_without_minimum_increase():
    # Default: 25% spike, $2.0 minimum increase
    # Case A: Spike > 25% AND absolute increase >= $2 -> SPIKE
    # 7-day avg = $10.0, today = $13.0 (+30% increase, +$3.0 increase >= $2.0)
    assert detect_cost_spike(today_cost=13.0, past_7day_avg=10.0, spike_percent=25.0, min_increase=2.0) is True

    # Case B: Spike > 25% BUT absolute increase < $2 -> NOT A SPIKE (suppresses noise on tiny spends)
    # 7-day avg = $1.0, today = $1.50 (+50% increase, but only +$0.50 increase < $2.0)
    assert detect_cost_spike(today_cost=1.50, past_7day_avg=1.0, spike_percent=25.0, min_increase=2.0) is False

    # Case C: Absolute increase >= $2 BUT percentage increase <= 25% -> NOT A SPIKE
    # 7-day avg = $100.0, today = $110.0 (+10% increase <= 25%, even though +$10.0 >= $2.0)
    assert detect_cost_spike(today_cost=110.0, past_7day_avg=100.0, spike_percent=25.0, min_increase=2.0) is False

    # Case D: Without minimum increase rule (min_increase = 0.0)
    # Even tiny dollar amounts trigger if > 25%
    assert detect_cost_spike(today_cost=1.30, past_7day_avg=1.0, spike_percent=25.0, min_increase=0.0) is True

    # Edge cases: 0 average
    assert detect_cost_spike(today_cost=10.0, past_7day_avg=0.0) is False


# ==============================================================================
# 3. Zombie Detection (13 vs 14 Days & Below/Above Cost Threshold)
# ==============================================================================

def test_zombie_detection_boundaries():
    # Default: 14 days inactive, $10.0 cost threshold
    # 13 days inactive with high spend -> NOT zombie yet
    assert detect_zombie(days_inactive=13, monthly_cost=50.0, days_threshold=14, cost_threshold=10.0) is False

    # 14 days inactive BUT cost below threshold ($9.99) -> NOT zombie
    assert detect_zombie(days_inactive=14, monthly_cost=9.99, days_threshold=14, cost_threshold=10.0) is False

    # 14 days inactive BUT cost exactly equal to threshold ($10.0) -> NOT zombie (must be above threshold)
    assert detect_zombie(days_inactive=14, monthly_cost=10.0, days_threshold=14, cost_threshold=10.0) is False

    # 14 days inactive AND cost above threshold ($10.01) -> ZOMBIE!
    assert detect_zombie(days_inactive=14, monthly_cost=10.01, days_threshold=14, cost_threshold=10.0) is True

    # 18 days inactive with $14.20 spend -> ZOMBIE!
    assert detect_zombie(days_inactive=18, monthly_cost=14.20, days_threshold=14, cost_threshold=10.0) is True


# ==============================================================================
# 4. Alert Precedence (ZOMBIE > SPIKE)
# ==============================================================================

def test_alert_pip_precedence():
    # No alert
    assert determine_project_alert(is_spike=False, is_zombie=False) == ProjectAlert.NONE

    # Spike only -> SPIKE (amber)
    assert determine_project_alert(is_spike=True, is_zombie=False) == ProjectAlert.SPIKE

    # Zombie only -> ZOMBIE (red-orange)
    assert determine_project_alert(is_spike=False, is_zombie=True) == ProjectAlert.ZOMBIE

    # Both apply -> ZOMBIE takes precedence as more severe
    assert determine_project_alert(is_spike=True, is_zombie=True) == ProjectAlert.ZOMBIE


# ==============================================================================
# 5. Tree Stages at Day Boundaries
# ==============================================================================

def test_tree_stage_day_boundaries():
    # GROWN: Deploy within last 7 days (0..7 days)
    assert determine_tree_stage(0) == TreeStage.GROWN
    assert determine_tree_stage(1) == TreeStage.GROWN
    assert determine_tree_stage(7) == TreeStage.GROWN

    # SAPLING: Deploy between 8 and 21 days
    assert determine_tree_stage(8) == TreeStage.SAPLING
    assert determine_tree_stage(14) == TreeStage.SAPLING
    assert determine_tree_stage(21) == TreeStage.SAPLING

    # WILTED: Deploy > 21 days or never
    assert determine_tree_stage(22) == TreeStage.WILTED
    assert determine_tree_stage(50) == TreeStage.WILTED
    assert determine_tree_stage(None) == TreeStage.WILTED
    assert determine_tree_stage(-1) == TreeStage.WILTED


# ==============================================================================
# 6. Night Mode at 21:59, 22:00, 05:59, 06:00 IST using FakeClock
# ==============================================================================

def test_night_mode_ist_boundaries():
    tz = ZoneInfo("Asia/Kolkata")

    # Helper to convert local IST datetime to epoch
    def ist_epoch(year, month, day, hour, minute):
        dt = datetime(year, month, day, hour, minute, 0, tzinfo=tz)
        return dt.timestamp()

    clock = FakeClock()

    # 1. 21:59 IST -> Day (False)
    clock.set_time(ist_epoch(2026, 11, 1, 21, 59))
    assert is_night_in_kolkata(clock=clock) is False

    # 2. 22:00 IST -> Night mode switches ON (True)
    clock.set_time(ist_epoch(2026, 11, 1, 22, 0))
    assert is_night_in_kolkata(clock=clock) is True

    # 3. 00:30 IST -> Night mode active (True)
    clock.set_time(ist_epoch(2026, 11, 2, 0, 30))
    assert is_night_in_kolkata(clock=clock) is True

    # 4. 05:59 IST -> Night mode still ON (True)
    clock.set_time(ist_epoch(2026, 11, 2, 5, 59))
    assert is_night_in_kolkata(clock=clock) is True

    # 5. 06:00 IST -> Night mode switches OFF (False)
    clock.set_time(ist_epoch(2026, 11, 2, 6, 0))
    assert is_night_in_kolkata(clock=clock) is False

    # 6. 12:00 IST -> Noon daytime (False)
    clock.set_time(ist_epoch(2026, 11, 2, 12, 0))
    assert is_night_in_kolkata(clock=clock) is False


# ==============================================================================
# 7. Unchanged Values Do Not Produce Messages
# ==============================================================================

def test_unchanged_values_do_not_produce_messages():
    provider = GitHubRealProvider(token="fake", author="user")

    p1 = ProjectModel(
        id="core-api",
        name="Core API",
        type=ProjectType.GITHUB_AWS,
        status=ProjectStatus.GREEN,
        mascot_mood=MascotMood.HAPPY,
        monthly_cost=78.40,
        monthly_budget=120.00,
        streak=14,
        deploy_history=["success"] * 5,
        has_uncommitted=False,
        budget_state=BudgetState.OK,
        alert=ProjectAlert.NONE,
        tree_stage=TreeStage.GROWN
    )

    # Identical clone
    p2 = ProjectModel(
        id="core-api",
        name="Core API",
        type=ProjectType.GITHUB_AWS,
        status=ProjectStatus.GREEN,
        mascot_mood=MascotMood.HAPPY,
        monthly_cost=78.40,
        monthly_budget=120.00,
        streak=14,
        deploy_history=["success"] * 5,
        has_uncommitted=False,
        budget_state=BudgetState.OK,
        alert=ProjectAlert.NONE,
        tree_stage=TreeStage.GROWN
    )

    # Unchanged -> must return False (no broadcast)
    assert provider._has_device_facing_changed(p1, p2) is False

    # Change budget_state -> returns True (triggers broadcast)
    p3 = ProjectModel(
        id="core-api",
        name="Core API",
        type=ProjectType.GITHUB_AWS,
        status=ProjectStatus.GREEN,
        mascot_mood=MascotMood.HAPPY,
        monthly_cost=78.40,
        monthly_budget=120.00,
        streak=14,
        deploy_history=["success"] * 5,
        has_uncommitted=False,
        budget_state=BudgetState.WARN,
        alert=ProjectAlert.NONE,
        tree_stage=TreeStage.GROWN
    )
    assert provider._has_device_facing_changed(p1, p3) is True

    # Change alert -> returns True
    p4 = ProjectModel(
        id="core-api",
        name="Core API",
        type=ProjectType.GITHUB_AWS,
        status=ProjectStatus.GREEN,
        mascot_mood=MascotMood.HAPPY,
        monthly_cost=78.40,
        monthly_budget=120.00,
        streak=14,
        deploy_history=["success"] * 5,
        has_uncommitted=False,
        budget_state=BudgetState.OK,
        alert=ProjectAlert.SPIKE,
        tree_stage=TreeStage.GROWN
    )
    assert provider._has_device_facing_changed(p1, p4) is True

    # Change tree_stage -> returns True
    p5 = ProjectModel(
        id="core-api",
        name="Core API",
        type=ProjectType.GITHUB_AWS,
        status=ProjectStatus.GREEN,
        mascot_mood=MascotMood.HAPPY,
        monthly_cost=78.40,
        monthly_budget=120.00,
        streak=14,
        deploy_history=["success"] * 5,
        has_uncommitted=False,
        budget_state=BudgetState.OK,
        alert=ProjectAlert.NONE,
        tree_stage=TreeStage.SAPLING
    )
    assert provider._has_device_facing_changed(p1, p5) is True


# ==============================================================================
# 8. Thresholds Read from Environment
# ==============================================================================

def test_thresholds_read_from_environment(monkeypatch):
    # Override spike threshold to 50% and min increase to $10
    monkeypatch.setattr(Config, "COST_SPIKE_PERCENT", 50.0)
    monkeypatch.setattr(Config, "COST_SPIKE_MIN_INCREASE", 10.0)
    # Today cost $130 vs $100 avg is 30% increase ($30) -> below 50% threshold
    assert detect_cost_spike(today_cost=130.0, past_7day_avg=100.0) is False
    # Today cost $160 vs $100 avg is 60% increase ($60 >= $10) -> exceeds 50% threshold
    assert detect_cost_spike(today_cost=160.0, past_7day_avg=100.0) is True

    # Override zombie days to 30 and min cost to $50
    monkeypatch.setattr(Config, "ZOMBIE_DAYS_INACTIVE", 30)
    monkeypatch.setattr(Config, "ZOMBIE_MIN_COST", 50.0)
    # Inactive 20 days, $20 spend -> False
    assert detect_zombie(days_inactive=20, monthly_cost=20.0) is False
    # Inactive 31 days, $60 spend -> True
    assert detect_zombie(days_inactive=31, monthly_cost=60.0) is True

    # Override tree grown days to 3
    monkeypatch.setattr(Config, "TREE_GROWN_DAYS", 3)
    # 5 days was previously GROWN, but with threshold 3 it becomes SAPLING
    assert determine_tree_stage(5) == TreeStage.SAPLING


# ==============================================================================
# 9. Cost History SQLite Store (1 sample per project per day)
# ==============================================================================

def test_cost_history_sqlite_store(tmp_path):
    db_file = tmp_path / "test_costs.db"
    store = CostHistoryStore(db_file)

    # Record 7 daily samples
    dates = ["2026-10-25", "2026-10-26", "2026-10-27", "2026-10-28", "2026-10-29", "2026-10-30", "2026-10-31"]
    costs = [10.0, 11.0, 10.5, 9.5, 12.0, 11.5, 10.5]
    for d, c in zip(dates, costs):
        store.record_cost_sample("core-api", c, date_str=d)

    # 1. Retrieve 7-day history
    history = store.get_cost_history("core-api", 7)
    assert len(history) == 7
    assert history[0]["date"] == "2026-10-25"
    assert history[-1]["date"] == "2026-10-31"

    # 2. Compute 7-day average
    avg = store.get_7day_average("core-api")
    expected_avg = round(sum(costs) / len(costs), 2)
    assert avg == expected_avg

    # 3. Idempotent daily upsert (same day update updates the cost)
    store.record_cost_sample("core-api", 15.0, date_str="2026-10-31")
    updated_history = store.get_cost_history("core-api", 7)
    assert len(updated_history) == 7
    assert updated_history[-1]["cost"] == 15.0
