import uuid
import logging
import threading
from typing import Dict, Any, Optional, Callable, List
from models import ProjectType, ActionType, ActionState, make_envelope
from audit import ActionAuditLog
from clock import BaseClock, SystemClock, FakeClock

logger = logging.getLogger(__name__)

class ActionEngine:
    """
    Two-Tier Action Engine (Phase 3 Specification)
    
    Single source of truth for action executions:
    - Tier 1: Local touch gestures (swipe, tap, 2s hold detection).
    - Tier 2: Two-step confirmation for destructive cloud actions (AWS deploy: 2s hold arm + 5s tap confirm),
              and deliberate 2s hold for local push (PUSH_GITHUB).
    - Enforces permission boundaries (VIEW_ONLY, GITHUB_ONLY, GITHUB_AWS).
    - Enforces budget guards (rejects DEPLOY_AWS if monthly_cost >= monthly_budget when BUDGET_GUARD is True).
    - Auto-disarms ARMED deployments after 5000ms if unconfirmed or upon client disconnect.
    - Idempotent action execution using action_id.
    - Machine error code only sent to device; full error detail logged in SQLite ActionAuditLog.
    - Injectable clock (BaseClock / FakeClock) for instant deterministic testing without time.sleep.
    """
    DEFAULT_ARM_TIMEOUT_SECONDS = 5.0

    def __init__(
        self,
        token_store,
        github_provider,
        deploy_provider,
        audit_log: ActionAuditLog,
        config,
        clock: Optional[BaseClock] = None,
        agent_manager = None
    ):
        self.token_store = token_store
        self.github_provider = github_provider
        self.deploy_provider = deploy_provider
        self.audit_log = audit_log
        self.config = config
        self.clock = clock or SystemClock()
        self.agent_manager = agent_manager
        self.agent_online: bool = getattr(config, "AGENT_ONLINE", True)
        self.arm_timeout_seconds: float = getattr(config, "ARM_TIMEOUT_SECONDS", self.DEFAULT_ARM_TIMEOUT_SECONDS)
        self._lock = threading.RLock()

        # Active state per project: project_id -> state dict
        self._project_states: Dict[str, Dict[str, Any]] = {}
        # Completed action cache for idempotency: action_id -> state dict
        self._action_cache: Dict[str, Dict[str, Any]] = {}
        self._broadcast_cb: Optional[Callable[[Dict[str, Any]], None]] = None

    def set_broadcast_callback(self, cb: Callable[[Dict[str, Any]], None]):
        self._broadcast_cb = cb

    def _broadcast(self, message: Dict[str, Any]):
        if self._broadcast_cb:
            try:
                self._broadcast_cb(message)
            except Exception as e:
                logger.error(f"[ActionEngine] Broadcast callback error: {e}")

    def _get_token_prefix(self, token: Optional[str]) -> str:
        if not token:
            return "unknown"
        return token[:8] + "..." if len(token) > 8 else token

    def advance_clock(self, seconds: float):
        """Advances clock if using FakeClock, and checks for any expired timeouts."""
        if isinstance(self.clock, FakeClock):
            self.clock.advance(seconds)
        self.check_timeouts()
        if self.agent_manager:
            self.agent_manager.advance_clock(seconds)

    def check_timeouts(self):
        """Scans active ARMED states and triggers auto-disarm for any that expired."""
        to_expire = []
        with self._lock:
            now = self.clock.now()
            for pid, st in self._project_states.items():
                if st["state"] == ActionState.ARMED.value and st.get("armed_at"):
                    if now - st["armed_at"] >= self.arm_timeout_seconds:
                        to_expire.append((pid, st["action_id"]))
        for pid, act_id in to_expire:
            self._on_arm_timeout(pid, act_id)

    def get_project_state(self, project_id: str) -> Dict[str, Any]:
        with self._lock:
            state_info = self._project_states.get(project_id)
            if not state_info:
                return {
                    "project_id": project_id,
                    "action": None,
                    "state": ActionState.IDLE.value,
                    "action_id": None,
                    "remaining_ms": 0,
                    "error_code": None
                }
            rem_ms = 0
            if state_info["state"] == ActionState.ARMED.value and state_info.get("armed_at"):
                elapsed = self.clock.now() - state_info["armed_at"]
                rem_ms = max(0, int((self.arm_timeout_seconds - elapsed) * 1000))
            return {
                "project_id": project_id,
                "action": state_info["action"],
                "state": state_info["state"],
                "action_id": state_info["action_id"],
                "remaining_ms": rem_ms,
                "error_code": state_info.get("error_code")
            }

    def get_all_active_states(self) -> List[Dict[str, Any]]:
        with self._lock:
            active = []
            for pid, st in self._project_states.items():
                if st["state"] != ActionState.IDLE.value:
                    rem_ms = 0
                    if st["state"] == ActionState.ARMED.value and st.get("armed_at"):
                        elapsed = self.clock.now() - st["armed_at"]
                        rem_ms = max(0, int((self.arm_timeout_seconds - elapsed) * 1000))
                    active.append({
                        "project_id": pid,
                        "action": st["action"],
                        "state": st["state"],
                        "action_id": st["action_id"],
                        "remaining_ms": rem_ms,
                        "error_code": st.get("error_code")
                    })
            return active

    def handle_disconnect(self, conn_id: str):
        """Auto-disarms any active ARMED deployment initiated by the disconnected connection."""
        disarmed = []
        with self._lock:
            for pid, st in self._project_states.items():
                if st["state"] == ActionState.ARMED.value and st.get("conn_id") == conn_id:
                    if st.get("timer"):
                        try:
                            st["timer"].cancel()
                        except Exception:
                            pass
                    st["state"] = ActionState.IDLE.value
                    st["transitions"].append("DISCONNECTED")
                    disarmed.append((pid, st["action_id"], st["token_prefix"], list(st["transitions"])))
        for pid, act_id, tok_prefix, transitions in disarmed:
            logger.info(f"[ActionEngine] Disconnecting conn '{conn_id}' disarmed project '{pid}'")
            try:
                self.audit_log.record_event(
                    timestamp=self.clock.now(),
                    action_id=act_id,
                    project=pid,
                    action=ActionType.DEPLOY_AWS.value,
                    state_transitions=transitions,
                    result="DISARMED",
                    error_detail={"message": f"Connection {conn_id} disconnected while ARMED"},
                    device_token_id_prefix=tok_prefix
                )
            except Exception as e:
                logger.error(f"[ActionEngine] Audit record failed: {e}")
            self._broadcast(make_envelope("ACTION_STATE", {
                "project_id": pid,
                "action": ActionType.DEPLOY_AWS.value,
                "state": ActionState.IDLE.value,
                "action_id": act_id,
                "remaining_ms": 0,
                "error_code": None
            }))

    def handle_action_request(
        self,
        token: str,
        action_id: str,
        project_id: str,
        action_raw: str,
        conn_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Handles incoming ACTION_REQUEST from device (triggered by 2s hold).
        """
        token_prefix = self._get_token_prefix(token)

        # Token authorization check
        if self.token_store and not self.token_store.is_valid_token(token):
            return self._emit_rejection(
                action_id=action_id,
                project_id=project_id,
                action=action_raw,
                error_code="ERR_UNAUTHORIZED",
                token_prefix=token_prefix,
                error_detail={"message": "Invalid or revoked device token"}
            )

        # Normalize action
        try:
            action_type = ActionType.from_str(action_raw)
        except ValueError:
            return self._emit_rejection(
                action_id=action_id,
                project_id=project_id,
                action=action_raw,
                error_code="ERR_UNKNOWN_ACTION",
                token_prefix=token_prefix,
                error_detail={"message": f"Unknown action: {action_raw}"}
            )

        # 1. Project existence check
        project = self.github_provider.get_project(project_id)
        if not project:
            return self._emit_rejection(
                action_id=action_id,
                project_id=project_id,
                action=action_type.value,
                error_code="ERR_PROJECT_NOT_FOUND",
                token_prefix=token_prefix,
                error_detail={"message": f"Project '{project_id}' not found"}
            )

        # 2. Concurrency & Idempotency check
        with self._lock:
            if action_id in self._action_cache:
                cached = self._action_cache[action_id]
                logger.info(f"[ActionEngine] Idempotent duplicate action_id ignored: {action_id}")
                self._broadcast(make_envelope("ACTION_STATE", cached))
                return cached

            current = self._project_states.get(project_id)
            if current and current["state"] in (ActionState.ARMED.value, ActionState.DISPATCHING.value, ActionState.IN_PROGRESS.value):
                logger.warning(f"[ActionEngine] Action in progress on {project_id} ({current['state']})")
                return self._emit_rejection(
                    action_id=action_id,
                    project_id=project_id,
                    action=action_type.value,
                    error_code="ERR_ACTION_IN_PROGRESS",
                    token_prefix=token_prefix,
                    error_detail={"message": f"Action already in progress ({current['state']})"}
                )

        # 3. Permissions Check
        if action_type == ActionType.DEPLOY_AWS:
            if project.type in (ProjectType.VIEW_ONLY, ProjectType.GITHUB_ONLY):
                logger.warning(f"[Security] Denied DEPLOY_AWS on project {project_id} with type {project.type.value}")
                return self._emit_rejection(
                    action_id=action_id,
                    project_id=project_id,
                    action=action_type.value,
                    error_code="ERR_FORBIDDEN_PROJECT_TYPE",
                    token_prefix=token_prefix,
                    error_detail={"message": f"Deploy not permitted for project type {project.type.value}"}
                )

            # Budget Guard Check
            if getattr(self.config, "BUDGET_GUARD", True):
                if project.monthly_budget > 0 and project.monthly_cost >= project.monthly_budget:
                    logger.warning(f"[ActionEngine] Deploy denied: budget exceeded (${project.monthly_cost} >= ${project.monthly_budget})")
                    return self._emit_rejection(
                        action_id=action_id,
                        project_id=project_id,
                        action=action_type.value,
                        error_code="ERR_BUDGET_EXCEEDED",
                        token_prefix=token_prefix,
                        error_detail={
                            "message": f"Monthly cost (${project.monthly_cost}) exceeds budget (${project.monthly_budget})",
                            "monthly_cost": project.monthly_cost,
                            "monthly_budget": project.monthly_budget
                        }
                    )

        elif action_type == ActionType.PUSH_GITHUB:
            if project.type == ProjectType.VIEW_ONLY:
                logger.warning(f"[Security] Denied PUSH_GITHUB on VIEW_ONLY project {project_id}")
                return self._emit_rejection(
                    action_id=action_id,
                    project_id=project_id,
                    action=action_type.value,
                    error_code="ERR_FORBIDDEN_PROJECT_TYPE",
                    token_prefix=token_prefix,
                    error_detail={"message": "Git push not permitted for VIEW_ONLY project"}
                )

            # Agent Online Check
            if self.agent_manager and self.agent_manager.active_ws:
                is_online = self.agent_manager.is_agent_online()
            else:
                is_online = self.agent_online
            if not is_online:
                logger.warning(f"[ActionEngine] PUSH_GITHUB denied: laptop agent offline")
                return self._emit_rejection(
                    action_id=action_id,
                    project_id=project_id,
                    action=action_type.value,
                    error_code="ERR_AGENT_OFFLINE",
                    token_prefix=token_prefix,
                    error_detail={"message": "Laptop agent daemon is offline or not connected"}
                )

        # 4. Dispatch based on Action Type
        if action_type == ActionType.DEPLOY_AWS:
            # Step 1: Arm deployment with countdown window
            return self._arm_deploy(action_id, project_id, token_prefix, conn_id=conn_id)
        else:
            # PUSH_GITHUB: Direct execution
            return self._execute_push(action_id, project_id, token_prefix)

    def _arm_deploy(self, action_id: str, project_id: str, token_prefix: str, conn_id: Optional[str] = None) -> Dict[str, Any]:
        """ARMS the AWS deploy and starts countdown timer."""
        with self._lock:
            old = self._project_states.get(project_id)
            if old and old.get("timer"):
                try:
                    old["timer"].cancel()
                except Exception:
                    pass

            timer = None
            if isinstance(self.clock, SystemClock):
                timer = threading.Timer(self.arm_timeout_seconds, self._on_arm_timeout, args=[project_id, action_id])
                timer.start()

            state_data = {
                "action_id": action_id,
                "project_id": project_id,
                "action": ActionType.DEPLOY_AWS.value,
                "state": ActionState.ARMED.value,
                "remaining_ms": int(self.arm_timeout_seconds * 1000),
                "error_code": None,
                "token_prefix": token_prefix,
                "transitions": [ActionState.ARMED.value],
                "armed_at": self.clock.now(),
                "conn_id": conn_id,
                "timer": timer
            }
            self._project_states[project_id] = state_data

        logger.info(f"[ActionEngine] ARMED deploy for project '{project_id}' (action_id={action_id}, {self.arm_timeout_seconds}s window)")
        payload = {
            "project_id": project_id,
            "action": ActionType.DEPLOY_AWS.value,
            "state": ActionState.ARMED.value,
            "action_id": action_id,
            "remaining_ms": int(self.arm_timeout_seconds * 1000),
            "error_code": None
        }
        envelope = make_envelope("ACTION_STATE", payload)
        self._broadcast(envelope)
        return payload

    def _on_arm_timeout(self, project_id: str, action_id: str):
        """Auto-disarms if countdown expires without confirmation."""
        with self._lock:
            st = self._project_states.get(project_id)
            if not st or st["action_id"] != action_id or st["state"] != ActionState.ARMED.value:
                return
            st["state"] = ActionState.IDLE.value
            st["transitions"].append("ARM_EXPIRED")
            token_prefix = st["token_prefix"]
            transitions = list(st["transitions"])

        logger.info(f"[ActionEngine] Armed deploy EXPIRED for '{project_id}' (action_id={action_id}). Auto-disarming.")
        try:
            self.audit_log.record_event(
                timestamp=self.clock.now(),
                action_id=action_id,
                project=project_id,
                action=ActionType.DEPLOY_AWS.value,
                state_transitions=transitions,
                result="EXPIRED",
                error_detail={"message": f"Armed confirmation window ({self.arm_timeout_seconds}s) expired without tap"},
                device_token_id_prefix=token_prefix
            )
        except Exception as e:
            logger.error(f"[ActionEngine] Audit record failed: {e}")

        payload = {
            "project_id": project_id,
            "action": ActionType.DEPLOY_AWS.value,
            "state": ActionState.IDLE.value,
            "action_id": action_id,
            "remaining_ms": 0,
            "error_code": None
        }
        self._broadcast(make_envelope("ACTION_STATE", payload))

    def handle_action_confirm(self, token: str, action_id: str, project_id: str, action_raw: str) -> Dict[str, Any]:
        """
        Handles incoming ACTION_CONFIRM from device (triggered by tap within countdown while ARMED).
        """
        token_prefix = self._get_token_prefix(token)

        # Token authorization check
        if self.token_store and not self.token_store.is_valid_token(token):
            return self._emit_rejection(
                action_id=action_id,
                project_id=project_id,
                action=action_raw,
                error_code="ERR_UNAUTHORIZED",
                token_prefix=token_prefix,
                error_detail={"message": "Invalid or revoked device token"}
            )

        with self._lock:
            st = self._project_states.get(project_id)
            if not st or st["action"] != ActionType.DEPLOY_AWS.value:
                logger.warning(f"[ActionEngine] Rejecting confirm: project '{project_id}' is not in ARMED state")
                return self._emit_rejection(
                    action_id=action_id,
                    project_id=project_id,
                    action=ActionType.DEPLOY_AWS.value,
                    error_code="ERR_NOT_ARMED",
                    token_prefix=token_prefix,
                    error_detail={"message": "ACTION_CONFIRM received when project is not ARMED"}
                )

            now = self.clock.now()
            if st["state"] != ActionState.ARMED.value or (st.get("armed_at") and (now - st["armed_at"] > self.arm_timeout_seconds)):
                err_code = "ERR_ARM_EXPIRED" if (st.get("armed_at") and now - st["armed_at"] > self.arm_timeout_seconds) else "ERR_NOT_ARMED"
                return self._emit_rejection(
                    action_id=action_id,
                    project_id=project_id,
                    action=ActionType.DEPLOY_AWS.value,
                    error_code=err_code,
                    token_prefix=token_prefix,
                    error_detail={"message": f"ACTION_CONFIRM invalid: {err_code}"}
                )

            # Re-check permissions and the budget guard at ACTION_CONFIRM time (Point 5)
            project = self.github_provider.get_project(project_id)
            if not project or project.type in (ProjectType.VIEW_ONLY, ProjectType.GITHUB_ONLY):
                if st.get("timer"):
                    try:
                        st["timer"].cancel()
                    except Exception:
                        pass
                logger.warning(f"[Security] Denied ACTION_CONFIRM on project {project_id}: forbidden type {getattr(project, 'type', 'UNKNOWN')}")
                return self._emit_rejection(
                    action_id=action_id,
                    project_id=project_id,
                    action=ActionType.DEPLOY_AWS.value,
                    error_code="ERR_FORBIDDEN_PROJECT_TYPE",
                    token_prefix=token_prefix,
                    error_detail={"message": f"Deploy not permitted for project type {getattr(project, 'type', 'UNKNOWN')}"}
                )

            if getattr(self.config, "BUDGET_GUARD", True) and project.monthly_budget > 0:
                if project.monthly_cost is not None and project.monthly_cost >= project.monthly_budget:
                    if st.get("timer"):
                        try:
                            st["timer"].cancel()
                        except Exception:
                            pass
                    logger.warning(f"[ActionEngine] Confirm denied: budget exceeded (${project.monthly_cost} >= ${project.monthly_budget})")
                    return self._emit_rejection(
                        action_id=action_id,
                        project_id=project_id,
                        action=ActionType.DEPLOY_AWS.value,
                        error_code="ERR_BUDGET_EXCEEDED",
                        token_prefix=token_prefix,
                        error_detail={
                            "message": f"Monthly cost (${project.monthly_cost}) exceeds budget (${project.monthly_budget})",
                            "monthly_cost": project.monthly_cost,
                            "monthly_budget": project.monthly_budget
                        }
                    )

            # Cancel timer
            if st.get("timer"):
                try:
                    st["timer"].cancel()
                except Exception:
                    pass
                st["timer"] = None

            st["state"] = ActionState.DISPATCHING.value
            st["transitions"].append(ActionState.DISPATCHING.value)

        # Broadcast DISPATCHING
        self._broadcast(make_envelope("ACTION_STATE", {
            "project_id": project_id,
            "action": ActionType.DEPLOY_AWS.value,
            "state": ActionState.DISPATCHING.value,
            "action_id": action_id,
            "remaining_ms": 0,
            "error_code": None
        }))

        # Transition to IN_PROGRESS
        with self._lock:
            st = self._project_states.get(project_id)
            if st:
                st["state"] = ActionState.IN_PROGRESS.value
                st["transitions"].append(ActionState.IN_PROGRESS.value)

        self._broadcast(make_envelope("ACTION_STATE", {
            "project_id": project_id,
            "action": ActionType.DEPLOY_AWS.value,
            "state": ActionState.IN_PROGRESS.value,
            "action_id": action_id,
            "remaining_ms": 0,
            "error_code": None
        }))

        # Execute deployment via provider
        try:
            try:
                deploy_res = self.deploy_provider.deploy(project_id, action_id=action_id)
            except TypeError:
                deploy_res = self.deploy_provider.deploy(project_id)
            result_status = deploy_res.get("status", "SUCCESS")
            is_success = result_status in ("SUCCESS", "DISPATCHED", "OK")

            final_state = ActionState.SUCCESS.value if is_success else ActionState.FAILED.value
            error_code = None if is_success else deploy_res.get("error_code", "ERR_BUILD_FAILED")
            error_detail = None if is_success else {
                "message": deploy_res.get("error_detail", "Deployment failed"),
                "run_url": deploy_res.get("run_url"),
                "failed_step": deploy_res.get("failed_step"),
                "error_code": deploy_res.get("error_code")
            }

            with self._lock:
                st = self._project_states.get(project_id)
                if st:
                    st["state"] = final_state
                    st["error_code"] = error_code
                    st["transitions"].append(final_state)
                    transitions = list(st["transitions"])
                else:
                    transitions = [ActionState.ARMED.value, ActionState.DISPATCHING.value, ActionState.IN_PROGRESS.value, final_state]

            # Audit log record
            self.audit_log.record_event(
                timestamp=self.clock.now(),
                action_id=action_id,
                project=project_id,
                action=ActionType.DEPLOY_AWS.value,
                state_transitions=transitions,
                result=final_state,
                error_detail=error_detail,
                device_token_id_prefix=token_prefix
            )

            payload = {
                "project_id": project_id,
                "action": ActionType.DEPLOY_AWS.value,
                "state": final_state,
                "action_id": action_id,
                "remaining_ms": 0,
                "error_code": error_code
            }
            self._action_cache[action_id] = payload
            self._broadcast(make_envelope("ACTION_STATE", payload))
            return payload

        except Exception as e:
            logger.error(f"[ActionEngine] Deploy failed: {e}")
            with self._lock:
                st = self._project_states.get(project_id)
                if st:
                    st["state"] = ActionState.FAILED.value
                    st["error_code"] = "ERR_BUILD_FAILED"
                    st["transitions"].append(ActionState.FAILED.value)
                    transitions = list(st["transitions"])
                else:
                    transitions = [ActionState.ARMED.value, ActionState.DISPATCHING.value, ActionState.IN_PROGRESS.value, ActionState.FAILED.value]

            self.audit_log.record_event(
                timestamp=self.clock.now(),
                action_id=action_id,
                project=project_id,
                action=ActionType.DEPLOY_AWS.value,
                state_transitions=transitions,
                result=ActionState.FAILED.value,
                error_detail={"message": str(e)},
                device_token_id_prefix=token_prefix
            )

            payload = {
                "project_id": project_id,
                "action": ActionType.DEPLOY_AWS.value,
                "state": ActionState.FAILED.value,
                "action_id": action_id,
                "remaining_ms": 0,
                "error_code": "ERR_BUILD_FAILED"
            }
            self._action_cache[action_id] = payload
            self._broadcast(make_envelope("ACTION_STATE", payload))
            return payload

    def _execute_push(self, action_id: str, project_id: str, token_prefix: str) -> Dict[str, Any]:
        """Executes Git Push action (PUSH_GITHUB)."""
        with self._lock:
            state_data = {
                "action_id": action_id,
                "project_id": project_id,
                "action": ActionType.PUSH_GITHUB.value,
                "state": ActionState.DISPATCHING.value,
                "remaining_ms": 0,
                "error_code": None,
                "token_prefix": token_prefix,
                "transitions": [ActionState.DISPATCHING.value],
                "armed_at": None,
                "conn_id": None,
                "timer": None
            }
            self._project_states[project_id] = state_data

        self._broadcast(make_envelope("ACTION_STATE", {
            "project_id": project_id,
            "action": ActionType.PUSH_GITHUB.value,
            "state": ActionState.DISPATCHING.value,
            "action_id": action_id,
            "remaining_ms": 0,
            "error_code": None
        }))

        # Transition to IN_PROGRESS
        with self._lock:
            st = self._project_states.get(project_id)
            if st:
                st["state"] = ActionState.IN_PROGRESS.value
                st["transitions"].append(ActionState.IN_PROGRESS.value)

        self._broadcast(make_envelope("ACTION_STATE", {
            "project_id": project_id,
            "action": ActionType.PUSH_GITHUB.value,
            "state": ActionState.IN_PROGRESS.value,
            "action_id": action_id,
            "remaining_ms": 0,
            "error_code": None
        }))

        final_state = ActionState.SUCCESS.value
        error_code = None
        error_detail = None

        if self.agent_manager and self.agent_manager.active_ws:
            res = self.agent_manager.dispatch_push(action_id, project_id, timeout=60.0)
            if res.get("ok"):
                final_state = ActionState.SUCCESS.value
                error_code = None
                error_detail = {
                    "commit_sha": res.get("commit_sha"),
                    "detail": res.get("detail", "Git push completed successfully")
                }
            else:
                final_state = ActionState.FAILED.value
                error_code = res.get("error_code") or "ERR_PUSH_FAILED"
                error_detail = {
                    "message": res.get("detail", "Git push failed"),
                    "error_code": error_code
                }
        else:
            final_state = ActionState.SUCCESS.value
            error_code = None
            error_detail = None

        with self._lock:
            st = self._project_states.get(project_id)
            if st:
                st["state"] = final_state
                st["error_code"] = error_code
                st["transitions"].append(final_state)
                transitions = list(st["transitions"])
            else:
                transitions = [ActionState.DISPATCHING.value, ActionState.IN_PROGRESS.value, final_state]

        # Audit log record
        self.audit_log.record_event(
            timestamp=self.clock.now(),
            action_id=action_id,
            project=project_id,
            action=ActionType.PUSH_GITHUB.value,
            state_transitions=transitions,
            result=final_state,
            error_detail=error_detail,
            device_token_id_prefix=token_prefix
        )

        payload = {
            "project_id": project_id,
            "action": ActionType.PUSH_GITHUB.value,
            "state": final_state,
            "action_id": action_id,
            "remaining_ms": 0,
            "error_code": error_code
        }
        self._action_cache[action_id] = payload
        self._broadcast(make_envelope("ACTION_STATE", payload))
        return payload

    def handle_action_ack(self, token: str, action_id: str, project_id: str) -> Dict[str, Any]:
        """
        Handles incoming ACTION_ACK from device to dismiss FAILED alarm.
        Transitions project action state back to IDLE.
        """
        token_prefix = self._get_token_prefix(token)
        with self._lock:
            st = self._project_states.get(project_id)
            if st and st["state"] == ActionState.FAILED.value:
                st["state"] = ActionState.IDLE.value
                st["error_code"] = None
                st["transitions"].append("ACK_DISMISSED")
                action_name = st["action"]
            else:
                action_name = None

        payload = {
            "project_id": project_id,
            "action": action_name,
            "state": ActionState.IDLE.value,
            "action_id": action_id,
            "remaining_ms": 0,
            "error_code": None
        }
        self._broadcast(make_envelope("ACTION_STATE", payload))
        return payload

    def disarm_project(self, project_id: str, reason: str = "CONFIG_DOWNGRADE") -> bool:
        """
        If project has an active ARMED state, disarms it immediately and broadcasts IDLE state.
        """
        with self._lock:
            st = self._project_states.get(project_id)
            if not st or st["state"] != ActionState.ARMED.value:
                return False
            action_id = st.get("action_id", "act_unknown")
            st["state"] = ActionState.IDLE.value
            st["action"] = None
            st["armed_at"] = None
            st["transitions"].append("DISARMED")
            transitions = list(st["transitions"])

        self.audit_log.record_event(
            timestamp=self.clock.now(),
            action_id=action_id,
            project=project_id,
            action=ActionType.DEPLOY_AWS.value,
            state_transitions=transitions,
            result="DISARMED",
            error_detail={"reason": reason},
            device_token_id_prefix="admin"
        )

        payload = {
            "project_id": project_id,
            "action": None,
            "state": ActionState.IDLE.value,
            "action_id": action_id,
            "remaining_ms": 0,
            "error_code": None
        }
        self._action_cache[action_id] = payload
        self._broadcast(make_envelope("ACTION_STATE", payload))
        return True


    def _emit_rejection(
        self,
        action_id: str,
        project_id: str,
        action: str,
        error_code: str,
        token_prefix: str,
        error_detail: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Helper to record a rejected action attempt and broadcast FAILED state (with error_code only)."""
        with self._lock:
            self._project_states[project_id] = {
                "action_id": action_id,
                "project_id": project_id,
                "action": action,
                "state": ActionState.FAILED.value,
                "remaining_ms": 0,
                "error_code": error_code,
                "token_prefix": token_prefix,
                "transitions": [ActionState.FAILED.value],
                "armed_at": None,
                "conn_id": None,
                "timer": None
            }

        try:
            self.audit_log.record_event(
                timestamp=self.clock.now(),
                action_id=action_id,
                project=project_id,
                action=action,
                state_transitions=[ActionState.FAILED.value],
                result=ActionState.FAILED.value,
                error_detail=error_detail or {"error_code": error_code},
                device_token_id_prefix=token_prefix
            )
        except Exception as e:
            logger.error(f"[ActionEngine] Audit record failed: {e}")

        # The device receives only the machine error_code, NEVER detailed dictionary
        payload = {
            "project_id": project_id,
            "action": action,
            "state": ActionState.FAILED.value,
            "action_id": action_id,
            "remaining_ms": 0,
            "error_code": error_code
        }
        self._action_cache[action_id] = payload
        self._broadcast(make_envelope("ACTION_STATE", payload))
        return payload

    def disarm_project(self, project_id: str, reason: str = "CONFIG_DOWNGRADE"):
        """Disarms active armed action for a project upon config downgrade or deletion."""
        with self._lock:
            st = self._project_states.get(project_id)
            if not st:
                return
            if st.get("state") == ActionState.ARMED.value:
                # Cancel timer if active
                timer = st.get("timer")
                if timer and hasattr(timer, "cancel"):
                    try:
                        timer.cancel()
                    except Exception:
                        pass
                action_id = st.get("action_id", "")
                token_prefix = st.get("token_prefix", "admin")
                st["state"] = ActionState.IDLE.value
                st["remaining_ms"] = 0
                st["timer"] = None
                if "transitions" in st and isinstance(st["transitions"], list):
                    st["transitions"].append(ActionState.IDLE.value)
                else:
                    st["transitions"] = [ActionState.ARMED.value, ActionState.IDLE.value]

                # Record in audit log if armed
                if self.audit_log and action_id:
                    try:
                        self.audit_log.record_event(
                            timestamp=self.clock.now(),
                            action_id=action_id,
                            project=project_id,
                            action=st.get("action", ActionType.DEPLOY_AWS.value),
                            state_transitions=list(st["transitions"]),
                            result="DISARMED",
                            error_detail={"reason": reason},
                            device_token_id_prefix=token_prefix
                        )
                    except Exception as e:
                        logger.error(f"[ActionEngine] Audit record failed on disarm: {e}")

                payload = {
                    "project_id": project_id,
                    "action": st.get("action", ActionType.DEPLOY_AWS.value),
                    "state": ActionState.IDLE.value,
                    "action_id": action_id,
                    "remaining_ms": 0,
                    "error_code": None
                }
                self._broadcast(make_envelope("ACTION_STATE", payload))
