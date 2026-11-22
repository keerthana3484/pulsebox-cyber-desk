from dataclasses import dataclass, asdict, field
from enum import Enum
from typing import List, Dict, Any, Optional
import uuid

def is_valid_uuid(val: Any) -> bool:
    """Returns True if val is a valid UUID string (standard hyphenated or 32-hex)."""
    if not val or not isinstance(val, str):
        return False
    try:
        val_uuid = uuid.UUID(val)
        return str(val_uuid) == val or val_uuid.hex == val
    except (ValueError, TypeError, AttributeError):
        return False

class ProjectType(str, Enum):
    VIEW_ONLY = "VIEW_ONLY"
    GITHUB_ONLY = "GITHUB_ONLY"
    GITHUB_AWS = "GITHUB_AWS"

class ProjectStatus(str, Enum):
    GREEN = "GREEN"
    AMBER = "AMBER"
    RED = "RED"
    NO_CI = "NO_CI"

class MascotMood(str, Enum):
    HAPPY = "HAPPY"
    CAUTIOUS = "CAUTIOUS"
    PANIC = "PANIC"
    SLEEPING = "SLEEPING"

class ActionType(str, Enum):
    PUSH_GITHUB = "PUSH_GITHUB"
    DEPLOY_AWS = "DEPLOY_AWS"

    @classmethod
    def from_str(cls, val: str) -> "ActionType":
        if not val:
            raise ValueError("Action string cannot be empty")
        val_upper = str(val).strip().upper()
        if val_upper in ("PUSH", "PUSH_GITHUB", "GITHUB_PUSH"):
            return cls.PUSH_GITHUB
        if val_upper in ("DEPLOY", "DEPLOY_AWS", "AWS_DEPLOY", "ARM_DEPLOY", "CONFIRM_DEPLOY"):
            return cls.DEPLOY_AWS
        raise ValueError(f"Unknown action type: {val}")

class ActionState(str, Enum):
    IDLE = "IDLE"
    ARMED = "ARMED"
    DISPATCHING = "DISPATCHING"
    IN_PROGRESS = "IN_PROGRESS"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"

class BudgetState(str, Enum):
    OK = "OK"
    WARN = "WARN"
    OVER = "OVER"

class ProjectAlert(str, Enum):
    NONE = "NONE"
    SPIKE = "SPIKE"
    ZOMBIE = "ZOMBIE"

class TreeStage(str, Enum):
    SAPLING = "SAPLING"
    GROWN = "GROWN"
    WILTED = "WILTED"

@dataclass
class ProjectModel:
    id: str
    name: str
    type: ProjectType
    status: ProjectStatus
    mascot_mood: MascotMood
    monthly_cost: Optional[float] = None
    monthly_budget: float = 0.0
    streak: int = 0
    deploy_history: List[Any] = field(default_factory=list)
    has_uncommitted: bool = False
    stale: bool = False
    cost_stale: bool = False
    prs_review_requested: int = 0
    prs_authored_open: int = 0
    # Phase 7 additions:
    budget_state: BudgetState = BudgetState.OK
    alert: ProjectAlert = ProjectAlert.NONE
    tree_stage: TreeStage = TreeStage.SAPLING
    streak_flame_tier: Optional[int] = None
    last_deployed_branch: Optional[str] = None
    last_deployed_commit: Optional[str] = None
    last_deployed_time: Optional[str] = None
    cost_spike: bool = False
    is_orphaned: bool = False
    late_night_dim: bool = False
    aws_deploy_allowed: bool = False

    def __post_init__(self):
        if len(self.name) > 14:
            raise ValueError(f"Project name '{self.name}' exceeds maximum length of 14 characters")
        if len(self.deploy_history) != 5:
            raise ValueError("deploy_history must contain exactly 5 booleans or elements")
        
        valid_statuses = {"success", "failure", "no_data"}
        normalized = []
        for x in self.deploy_history:
            if isinstance(x, bool):
                normalized.append("success" if x else "failure")
            elif isinstance(x, str) and x.lower() in valid_statuses:
                normalized.append(x.lower())
            else:
                raise ValueError(f"Invalid deploy_history item '{x}'. Must be 'success', 'failure', or 'no_data'")
        self.deploy_history = normalized

        # Calculate streak flame tier if not explicitly specified
        if self.streak_flame_tier is None:
            if self.streak <= 0:
                self.streak_flame_tier = 0
            elif 1 <= self.streak <= 3:
                self.streak_flame_tier = 1
            elif 4 <= self.streak <= 7:
                self.streak_flame_tier = 2
            elif 8 <= self.streak <= 14:
                self.streak_flame_tier = 3
            else:
                self.streak_flame_tier = 4

    def to_dict(self) -> Dict[str, Any]:
        data = {
            "id": self.id,
            "name": self.name,
            "type": self.type.value if isinstance(self.type, Enum) else str(self.type),
            "status": self.status.value if isinstance(self.status, Enum) else str(self.status),
            "mascot_mood": self.mascot_mood.value if isinstance(self.mascot_mood, Enum) else str(self.mascot_mood),
            "monthly_cost": round(float(self.monthly_cost), 2) if self.monthly_cost is not None else None,
            "monthly_budget": round(float(self.monthly_budget), 2),
            "streak": int(self.streak),
            "deploy_history": list(self.deploy_history),
            "has_uncommitted": bool(self.has_uncommitted),
            "budget_state": self.budget_state.value if isinstance(self.budget_state, Enum) else str(self.budget_state),
            "alert": self.alert.value if isinstance(self.alert, Enum) else str(self.alert),
            "tree_stage": self.tree_stage.value if isinstance(self.tree_stage, Enum) else str(self.tree_stage),
            "cost_stale": bool(self.cost_stale),
            "aws_deploy_allowed": bool(self.aws_deploy_allowed)
        }
        if self.streak_flame_tier is not None:
            data["streak_flame_tier"] = int(self.streak_flame_tier)
        if self.stale:
            data["stale"] = True
        if self.prs_review_requested > 0:
            data["prs_review_requested"] = self.prs_review_requested
        if self.prs_authored_open > 0:
            data["prs_authored_open"] = self.prs_authored_open
        if self.last_deployed_branch:
            data["last_deployed_branch"] = self.last_deployed_branch
        if self.last_deployed_commit:
            data["last_deployed_commit"] = self.last_deployed_commit
        if self.last_deployed_time:
            data["last_deployed_time"] = self.last_deployed_time
        if self.cost_spike:
            data["cost_spike"] = True
        if self.is_orphaned:
            data["is_orphaned"] = True
        if self.late_night_dim:
            data["late_night_dim"] = True
        return data

def make_envelope(message_type: str, payload: Dict[str, Any], protocol_version: str = "1.0") -> Dict[str, Any]:
    """Wraps any payload in the standardized protocol envelope."""
    return {
        "protocol_version": protocol_version,
        "type": message_type,
        "payload": payload
    }
