import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Dict, Any, Set, Tuple
from models import ProjectType

logger = logging.getLogger(__name__)

@dataclass
class ProjectConfig:
    id: str
    name: str
    repo: str
    default_branch: str
    type: ProjectType
    monthly_budget: float
    deploy_workflow_file: Optional[str] = None
    aws_cost_tag: Optional[str] = "Project=PulseBox"
    deploy_ref: Optional[str] = "deploy/pulsebox"
    aws_deploy_allowed: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "repo": self.repo,
            "default_branch": self.default_branch,
            "type": self.type.value if hasattr(self.type, "value") else str(self.type),
            "monthly_budget": float(self.monthly_budget),
            "deploy_workflow_file": self.deploy_workflow_file,
            "aws_cost_tag": self.aws_cost_tag,
            "deploy_ref": self.deploy_ref,
            "aws_deploy_allowed": bool(self.aws_deploy_allowed)
        }


def load_projects_config(file_path: Path) -> List[ProjectConfig]:
    """
    Loads and validates projects.json at startup with clear, actionable error messages.
    Enforces:
    - File must exist and be valid JSON.
    - Must be a non-empty array of project objects.
    - Each entry must have:
      * id: non-empty string, unique across all projects
      * name/display_name: string <= 14 characters
      * repo/owner_repo: string with owner/repo format
      * default_branch: non-empty string
      * type: VIEW_ONLY, GITHUB_ONLY, or GITHUB_AWS
      * monthly_budget: float >= 0
      * deploy_workflow_file: optional string
    """
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(
            f"Configuration file '{path}' not found. "
            f"Please create projects.json by copying projects.example.json."
        )

    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        raise ValueError(f"Failed to parse '{path}' as JSON: {e}")
    except Exception as e:
        raise ValueError(f"Error reading '{path}': {e}")

    if not isinstance(data, list):
        raise ValueError(f"Root of '{path}' must be a JSON array of project objects, got {type(data).__name__}")

    if len(data) == 0:
        raise ValueError(f"'{path}' must contain at least one project entry")

    configs: List[ProjectConfig] = []
    seen_ids: Set[str] = set()

    for idx, entry in enumerate(data):
        prefix = f"projects.json [entry {idx}]"
        if not isinstance(entry, dict):
            raise ValueError(f"{prefix}: entry must be a JSON object, got {type(entry).__name__}")

        # 1. ID
        pid = entry.get("id")
        if not pid or not isinstance(pid, str) or not pid.strip():
            raise ValueError(f"{prefix}: 'id' must be a non-empty string")
        pid = pid.strip()
        if pid in seen_ids:
            raise ValueError(f"{prefix}: duplicate project id '{pid}'")
        seen_ids.add(pid)

        # 2. Display Name
        name = entry.get("name") or entry.get("display_name")
        if not name or not isinstance(name, str) or not name.strip():
            raise ValueError(f"{prefix} (id='{pid}'): display name must be a non-empty string")
        name = name.strip()
        if len(name) > 14:
            raise ValueError(
                f"{prefix} (id='{pid}'): display name '{name}' exceeds maximum length of 14 characters"
            )

        # 3. Owner/Repo
        repo = entry.get("repo") or entry.get("owner/repo") or entry.get("owner_repo")
        if not repo or not isinstance(repo, str) or not repo.strip():
            raise ValueError(f"{prefix} (id='{pid}'): repo must be a non-empty string in 'owner/repo' format")
        repo = repo.strip()
        if "/" not in repo or repo.startswith("/") or repo.endswith("/"):
            raise ValueError(f"{prefix} (id='{pid}'): repo '{repo}' must follow 'owner/repo' format")

        # 4. Default Branch
        branch = entry.get("default_branch")
        if not branch or not isinstance(branch, str) or not branch.strip():
            raise ValueError(f"{prefix} (id='{pid}'): 'default_branch' must be a non-empty string (e.g. 'main')")
        branch = branch.strip()

        # 5. Type
        ptype_raw = entry.get("type")
        if not ptype_raw or not isinstance(ptype_raw, str):
            raise ValueError(
                f"{prefix} (id='{pid}'): 'type' must be one of: VIEW_ONLY, GITHUB_ONLY, GITHUB_AWS"
            )
        try:
            ptype = ProjectType(ptype_raw.strip().upper())
        except ValueError:
            raise ValueError(
                f"{prefix} (id='{pid}'): invalid type '{ptype_raw}'. Must be one of: VIEW_ONLY, GITHUB_ONLY, GITHUB_AWS"
            )

        # 6. Monthly Budget
        budget = entry.get("monthly_budget")
        if budget is None or not isinstance(budget, (int, float)):
            raise ValueError(f"{prefix} (id='{pid}'): 'monthly_budget' must be a number >= 0")
        if float(budget) < 0:
            raise ValueError(f"{prefix} (id='{pid}'): 'monthly_budget' cannot be negative")
        budget = float(budget)

        # 7. Optional Deploy Workflow File
        deploy_workflow = entry.get("deploy_workflow_file")
        if deploy_workflow is not None:
            if not isinstance(deploy_workflow, str) or not deploy_workflow.strip():
                raise ValueError(f"{prefix} (id='{pid}'): 'deploy_workflow_file' must be a non-empty string if provided")
            deploy_workflow = deploy_workflow.strip()

        # 8. Optional AWS Cost Tag (Value of the Project tag)
        cost_tag = entry.get("aws_cost_tag") or entry.get("cost_tag") or "PulseBox"
        if cost_tag is not None:
            cost_tag_str = str(cost_tag).strip()
            # If formatted as Key=Value (e.g. Project=PulseBox), extract the Value
            if "=" in cost_tag_str:
                cost_tag = cost_tag_str.split("=", 1)[1].strip()
            else:
                cost_tag = cost_tag_str

        # 9. Optional Deploy Ref
        deploy_ref = entry.get("deploy_ref") or "deploy/pulsebox"

        # 10. Optional AWS Deploy Allowed (default False)
        aws_deploy_allowed = entry.get("aws_deploy_allowed", False)
        if not isinstance(aws_deploy_allowed, bool):
            aws_deploy_allowed = str(aws_deploy_allowed).lower() in ("true", "1", "yes")

        configs.append(ProjectConfig(
            id=pid,
            name=name,
            repo=repo,
            default_branch=branch,
            type=ptype,
            monthly_budget=budget,
            deploy_workflow_file=deploy_workflow,
            aws_cost_tag=cost_tag,
            deploy_ref=deploy_ref,
            aws_deploy_allowed=aws_deploy_allowed
        ))

    # Check for duplicate Project tag values
    duplicate_warnings = check_duplicate_cost_tags(configs)
    for warn in duplicate_warnings:
        logger.warning(f"[ProjectConfig] Warning: {warn}")

    logger.info(f"Loaded and validated {len(configs)} project configurations from '{path}'")
    return configs


def check_duplicate_cost_tags(projects: List[ProjectConfig]) -> List[str]:
    """Returns warning messages if any duplicate aws_cost_tag values exist."""
    seen_tags: Dict[str, str] = {}
    warnings: List[str] = []
    for p in projects:
        tag = getattr(p, "aws_cost_tag", None)
        if tag:
            normalized_tag = tag.split("=", 1)[1] if "=" in tag else tag
            normalized_tag = normalized_tag.strip()
            if normalized_tag in seen_tags:
                warnings.append(
                    f"Duplicate Project tag value '{normalized_tag}' shared by '{seen_tags[normalized_tag]}' and '{p.id}'. Each project should have a unique Project tag value for isolated cost tracking."
                )
            else:
                seen_tags[normalized_tag] = p.id
    return warnings


import shutil
from datetime import datetime, timezone

def validate_project_fields(
    data: Dict[str, Any],
    existing_ids: Optional[Set[str]] = None,
    is_create: bool = False
) -> Tuple[bool, Optional[str], Optional[str]]:
    """
    Validates project fields with exact startup rules and returns field-level error messages.
    Returns: (is_valid, field_name, error_message)
    """
    if is_create:
        pid = str(data.get("id", "")).strip()
        if not pid:
            return False, "id", "Project ID is required and cannot be empty."
        if not pid.replace("-", "").replace("_", "").isalnum():
            return False, "id", "Project ID can only contain letters, numbers, hyphens, and underscores."
        if existing_ids and pid in existing_ids:
            return False, "id", f"Project ID '{pid}' already exists."

    if "name" in data or is_create:
        name = str(data.get("name", "")).strip()
        if not name:
            return False, "name", "Display name is required and cannot be empty."
        if len(name) > 14:
            return False, "name", f"Display name '{name}' exceeds maximum length of 14 characters (current: {len(name)})."

    if "repo" in data or is_create:
        repo = str(data.get("repo", "")).strip()
        if not repo:
            return False, "repo", "Repository is required and cannot be empty."
        if "/" not in repo or repo.startswith("/") or repo.endswith("/"):
            return False, "repo", "Repository must follow 'owner/repo' format (e.g. 'pulsebox/core-api')."

    if "default_branch" in data or is_create:
        branch = str(data.get("default_branch", "")).strip()
        if not branch:
            return False, "default_branch", "Default branch is required (e.g. 'main')."

    if "type" in data or is_create:
        ptype_raw = str(data.get("type", "")).strip().upper()
        if ptype_raw not in ("VIEW_ONLY", "GITHUB_ONLY", "GITHUB_AWS"):
            return False, "type", "Project type must be one of: VIEW_ONLY, GITHUB_ONLY, GITHUB_AWS."

    if "monthly_budget" in data or is_create:
        budget = data.get("monthly_budget")
        if budget is None:
            return False, "monthly_budget", "Monthly budget is required."
        try:
            val = float(budget)
            if val < 0:
                return False, "monthly_budget", "Monthly budget cannot be negative."
        except (ValueError, TypeError):
            return False, "monthly_budget", "Monthly budget must be a valid number >= 0."

    if "deploy_workflow_file" in data and data.get("deploy_workflow_file"):
        wf = str(data.get("deploy_workflow_file")).strip()
        if not wf.endswith(".yml") and not wf.endswith(".yaml"):
            return False, "deploy_workflow_file", "Workflow file must have .yml or .yaml extension."

    return True, None, None


def save_projects_config(file_path: Path, configs: List[ProjectConfig]) -> Optional[Path]:
    """
    Atomically writes project configurations to projects.json with a timestamped backup.
    Returns the backup Path created if original file existed.
    """
    path = Path(file_path)
    backup_path = None
    if path.exists():
        timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_path = path.parent / f"{path.name}.backup.{timestamp_str}"
        shutil.copy2(path, backup_path)
        logger.info(f"Created timestamped projects backup at '{backup_path}'")

    data = []
    for cfg in configs:
        item = {
            "id": cfg.id,
            "name": cfg.name,
            "repo": cfg.repo,
            "default_branch": cfg.default_branch,
            "type": cfg.type.value if hasattr(cfg.type, "value") else str(cfg.type),
            "monthly_budget": float(cfg.monthly_budget),
        }
        if cfg.deploy_workflow_file:
            item["deploy_workflow_file"] = cfg.deploy_workflow_file
        if cfg.aws_cost_tag:
            item["aws_cost_tag"] = cfg.aws_cost_tag
        data.append(item)

    temp_path = path.with_suffix(".tmp")
    with open(temp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    temp_path.replace(path)
    logger.info(f"Successfully saved {len(configs)} projects to '{path}'")
    return backup_path


def validate_real_mode_projects(configs: List[ProjectConfig]) -> None:
    """
    Validates project configurations when running in real mode (USE_MOCKS=false).
    Enforces:
    1. No project repository may use a placeholder 'pulsebox/*' repo.
    2. No two projects may share the same aws_cost_tag (prevents Cost Explorer collision).
    Raises RuntimeError with clear actionable details if either violation is found.
    """
    seen_tags: Dict[str, str] = {}
    for p in configs:
        # 1. Placeholder repo check
        repo_lower = p.repo.strip().lower()
        if repo_lower.startswith("pulsebox/"):
            raise RuntimeError(
                f"Startup refused: Project '{p.id}' specifies placeholder repo '{p.repo}'. "
                f"In real mode (USE_MOCKS=false), you must configure your real GitHub owner/repo."
            )

        # 2. Shared aws_cost_tag check
        tag = getattr(p, "aws_cost_tag", None)
        if tag and isinstance(tag, str) and tag.strip():
            tag_clean = tag.strip().lower()
            if tag_clean in seen_tags:
                prev_id = seen_tags[tag_clean]
                raise RuntimeError(
                    f"Startup refused: Projects '{prev_id}' and '{p.id}' share the same aws_cost_tag '{tag.strip()}'. "
                    f"In real mode (USE_MOCKS=false), each project must have a unique aws_cost_tag."
                )
            seen_tags[tag_clean] = p.id



