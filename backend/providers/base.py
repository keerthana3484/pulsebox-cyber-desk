from abc import ABC, abstractmethod
from typing import List, Optional, Dict, Any
from models import ProjectModel

class BaseGitHubProvider(ABC):
    """Abstract interface for GitHub telemetry providers."""
    @abstractmethod
    def get_projects(self) -> List[ProjectModel]:
        pass

    @abstractmethod
    def get_project(self, project_id: str) -> Optional[ProjectModel]:
        pass

class BaseAWSProvider(ABC):
    """Abstract interface for AWS metrics and cost providers."""
    @abstractmethod
    def get_cost_and_alarms(self, project_id: str) -> Dict[str, Any]:
        pass

class BaseDeployProvider(ABC):
    """Abstract interface for deployment triggers."""
    @abstractmethod
    def deploy(self, project_id: str, action_id: str, target_ref: Optional[str] = None) -> Dict[str, Any]:
        pass

    @abstractmethod
    def poll_status(self, project_id: str, action_id: str, run_id: Optional[int] = None, dispatch_time: Optional[float] = None) -> Dict[str, Any]:
        pass
