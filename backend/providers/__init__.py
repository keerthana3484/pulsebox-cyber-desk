from providers.base import BaseGitHubProvider, BaseAWSProvider, BaseDeployProvider
from providers.mock_providers import GitHubMockProvider, AWSMockProvider, DeployMockProvider, SAMPLE_PROJECTS
from providers.github_provider import GitHubRealProvider
from projects_config import load_projects_config, validate_real_mode_projects
from config import Config

def get_providers(use_mocks: bool = True, config=None, clock=None, on_project_changed=None):
    if use_mocks:
        cfg = config or Config
        mock_projects = list(SAMPLE_PROJECTS)
        try:
            projects_file = cfg.get_projects_file_path()
            if projects_file.is_file():
                loaded_cfgs = load_projects_config(projects_file)
                known_ids = {p.id for p in mock_projects}
                for c in loaded_cfgs:
                    if c.id not in known_ids:
                        from models import ProjectModel, ProjectStatus, MascotMood, BudgetState, ProjectAlert, TreeStage
                        mock_projects.append(ProjectModel(
                            id=c.id,
                            name=c.name,
                            type=c.type,
                            status=ProjectStatus.GREEN,
                            mascot_mood=MascotMood.HAPPY,
                            monthly_cost=0.0,
                            monthly_budget=c.monthly_budget,
                            streak=0,
                            deploy_history=["success"] * 5,
                            has_uncommitted=False,
                            budget_state=BudgetState.OK,
                            alert=ProjectAlert.NONE,
                            tree_stage=TreeStage.GROWN,
                            aws_deploy_allowed=c.aws_deploy_allowed
                        ))
        except Exception:
            pass

        return {
            "github": GitHubMockProvider(projects=mock_projects),
            "aws": AWSMockProvider(),
            "deploy": DeployMockProvider()
        }

    cfg = config or Config
    projects_file = cfg.get_projects_file_path()
    project_configs = load_projects_config(projects_file)
    validate_real_mode_projects(project_configs)

    github_provider = GitHubRealProvider(
        token=getattr(cfg, "GITHUB_READ_TOKEN", ""),
        author=getattr(cfg, "GITHUB_AUTHOR", ""),
        timezone_name=getattr(cfg, "GITHUB_TIMEZONE", "Asia/Kolkata"),
        projects=project_configs,
        clock=clock,
        polling_interval_seconds=getattr(cfg, "GITHUB_CACHE_TTL_SECONDS", 60),
        base_url=getattr(cfg, "GITHUB_API_URL", "https://api.github.com"),
        on_project_changed=on_project_changed
    )

    from providers.deploy_provider import GitHubWorkflowDispatchProvider
    from providers.aws_provider import AWSCostProvider

    deploy_provider = GitHubWorkflowDispatchProvider(
        token=getattr(cfg, "GITHUB_DEPLOY_TOKEN", ""),
        projects=project_configs,
        clock=clock,
        timeout_seconds=getattr(cfg, "DEPLOY_TIMEOUT_SECONDS", 900)
    )

    aws_provider = AWSCostProvider(
        projects=project_configs,
        clock=clock,
        cache_ttl_hours=getattr(cfg, "COST_CACHE_TTL_HOURS", 12.0),
        cost_enabled=getattr(cfg, "AWS_COST_ENABLED", False),
        use_mocks=getattr(cfg, "USE_MOCKS", False),
        aws_profile=getattr(cfg, "AWS_PROFILE", "")
    )

    return {
        "github": github_provider,
        "aws": aws_provider,
        "deploy": deploy_provider
    }

