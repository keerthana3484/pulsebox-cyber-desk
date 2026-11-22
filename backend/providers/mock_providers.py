import logging
from typing import List, Optional, Dict, Any
from models import ProjectModel, ProjectType, ProjectStatus, MascotMood, BudgetState, ProjectAlert, TreeStage
from providers.base import BaseGitHubProvider, BaseAWSProvider, BaseDeployProvider

logger = logging.getLogger(__name__)

# Sample projects meeting all constraints:
# - All 3 types covered: VIEW_ONLY, GITHUB_ONLY, GITHUB_AWS
# - All 4 statuses covered: GREEN, AMBER, RED, NO_CI
# - All 4 mascot moods covered: HAPPY, CAUTIOUS, PANIC, SLEEPING
# - All names <= 14 chars
# - No latency or status_reason fields
# - Phase 7 fields: budget_state, alert, tree_stage
SAMPLE_PROJECTS: List[ProjectModel] = [
    ProjectModel(
        id="core-api",
        name="Core API",
        type=ProjectType.GITHUB_AWS,
        status=ProjectStatus.GREEN,
        mascot_mood=MascotMood.HAPPY,
        monthly_cost=78.40,
        monthly_budget=120.00,
        streak=14,
        deploy_history=["success", "success", "success", "success", "success"],
        has_uncommitted=False,
        budget_state=BudgetState.OK,
        alert=ProjectAlert.NONE,
        tree_stage=TreeStage.GROWN,
        last_deployed_branch="main",
        last_deployed_commit="3f8a1bc",
        last_deployed_time="2h ago",
        cost_spike=False,
        is_orphaned=False,
        aws_deploy_allowed=True
    ),
    ProjectModel(
        id="web-portal",
        name="Web Portal",
        type=ProjectType.GITHUB_AWS,
        status=ProjectStatus.AMBER,
        mascot_mood=MascotMood.CAUTIOUS,
        monthly_cost=135.50,
        monthly_budget=110.00,
        streak=6,
        deploy_history=["success", "failure", "success", "success", "success"],
        has_uncommitted=True,
        budget_state=BudgetState.OVER,
        alert=ProjectAlert.SPIKE,
        tree_stage=TreeStage.GROWN,
        last_deployed_branch="main",
        last_deployed_commit="8e2d4fc",
        last_deployed_time="1d ago",
        cost_spike=True,
        is_orphaned=False
    ),
    ProjectModel(
        id="auth-srv",
        name="Auth Service",
        type=ProjectType.GITHUB_ONLY,
        status=ProjectStatus.RED,
        mascot_mood=MascotMood.PANIC,
        monthly_cost=0.00,
        monthly_budget=0.00,
        streak=0,
        deploy_history=["success", "success", "failure", "failure", "failure"],
        has_uncommitted=False,
        budget_state=BudgetState.OK,
        alert=ProjectAlert.NONE,
        tree_stage=TreeStage.GROWN,
        last_deployed_branch="staging",
        last_deployed_commit="1a4c9bc",
        last_deployed_time="4d ago",
        cost_spike=False,
        is_orphaned=False
    ),
    ProjectModel(
        id="docs-wiki",
        name="Docs Wiki",
        type=ProjectType.VIEW_ONLY,
        status=ProjectStatus.NO_CI,
        mascot_mood=MascotMood.SLEEPING,
        monthly_cost=14.20,
        monthly_budget=25.00,
        streak=3,
        deploy_history=["no_data", "no_data", "no_data", "no_data", "no_data"],
        has_uncommitted=False,
        budget_state=BudgetState.OK,
        alert=ProjectAlert.ZOMBIE,
        tree_stage=TreeStage.SAPLING,
        last_deployed_branch="master",
        last_deployed_commit="c72f10d",
        last_deployed_time="18d ago",
        cost_spike=False,
        is_orphaned=True
    )
]

class GitHubMockProvider(BaseGitHubProvider):
    def __init__(self, projects: Optional[List[ProjectModel]] = None):
        source = projects if projects is not None else SAMPLE_PROJECTS
        self._projects = {
            p.id: ProjectModel(
                id=p.id,
                name=p.name,
                type=p.type,
                status=p.status,
                mascot_mood=p.mascot_mood,
                monthly_cost=p.monthly_cost,
                monthly_budget=p.monthly_budget,
                streak=p.streak,
                deploy_history=list(p.deploy_history),
                has_uncommitted=p.has_uncommitted,
                stale=p.stale,
                prs_review_requested=p.prs_review_requested,
                prs_authored_open=p.prs_authored_open,
                budget_state=getattr(p, "budget_state", BudgetState.OK),
                alert=getattr(p, "alert", ProjectAlert.NONE),
                tree_stage=getattr(p, "tree_stage", TreeStage.GROWN),
                streak_flame_tier=p.streak_flame_tier,
                last_deployed_branch=p.last_deployed_branch,
                last_deployed_commit=p.last_deployed_commit,
                last_deployed_time=p.last_deployed_time,
                cost_spike=p.cost_spike,
                is_orphaned=p.is_orphaned,
                late_night_dim=p.late_night_dim,
                aws_deploy_allowed=getattr(p, "aws_deploy_allowed", False)
            )
            for p in source
        }

    def get_projects(self) -> List[ProjectModel]:
        return list(self._projects.values())

    def get_project(self, project_id: str) -> Optional[ProjectModel]:
        return self._projects.get(project_id)

    def set_project(self, project: ProjectModel) -> None:
        self._projects[project.id] = project

class AWSMockProvider(BaseAWSProvider):
    def __init__(self, cost_store=None):
        self.cost_store = cost_store
        self._project_costs: Dict[str, float] = {
            "core-api": 78.40,
            "web-portal": 135.50,
            "auth-srv": 0.00,
            "docs-wiki": 14.20
        }
        self._alarms: Dict[str, str] = {}
        self._spikes: Dict[str, bool] = {
            "web-portal": True
        }
        self._zombies: Dict[str, bool] = {
            "docs-wiki": True
        }

    def set_cost(self, project_id: str, cost: float) -> None:
        self._project_costs[project_id] = round(float(cost), 2)
        if self.cost_store:
            self.cost_store.record_cost_sample(project_id, cost)

    def produce_spike(self, project_id: str, today_cost: float, avg_7day: float) -> None:
        """Sets cost and marks spike active for mock testing."""
        self._project_costs[project_id] = today_cost
        self._spikes[project_id] = True
        if self.cost_store:
            self.cost_store.record_cost_sample(project_id, today_cost)

    def produce_zombie(self, project_id: str, cost: float) -> None:
        """Sets cost and marks zombie active for mock testing."""
        self._project_costs[project_id] = cost
        self._zombies[project_id] = True
        if self.cost_store:
            self.cost_store.record_cost_sample(project_id, cost)

    def get_cost_and_alarms(self, project_id: str) -> Dict[str, Any]:
        return {
            "project_id": project_id,
            "monthly_cost": self._project_costs.get(project_id, 0.0),
            "alarm_state": self._alarms.get(project_id, "OK"),
            "is_spike": self._spikes.get(project_id, False),
            "is_zombie": self._zombies.get(project_id, False)
        }

class DeployMockProvider(BaseDeployProvider):
    def deploy(self, project_id: str, action_id: Optional[str] = None, target_ref: Optional[str] = None) -> Dict[str, Any]:
        logger.info(f"[DeployMockProvider] Simulating deploy for project: {project_id}")
        return {
            "project_id": project_id,
            "action_id": action_id,
            "status": "DISPATCHED",
            "message": f"Deployment pipeline simulated for {project_id}"
        }

    def poll_status(self, project_id: str, action_id: str, run_id: Optional[int] = None, dispatch_time: Optional[float] = None) -> Dict[str, Any]:
        return {
            "status": "SUCCESS",
            "run_id": run_id or 12345678,
            "run_url": "https://github.com/mock/repo/actions/runs/12345678"
        }
