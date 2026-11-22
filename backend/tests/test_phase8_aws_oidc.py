import os
import re
import yaml
import json
import uuid
import logging
import pytest
from pathlib import Path
from unittest.mock import MagicMock, patch

from config import Config
from clock import FakeClock
from models import ProjectType, ProjectStatus, MascotMood, ProjectModel, ActionState, ActionType
from auth import TokenStore
from audit import ActionAuditLog
from projects_config import ProjectConfig, validate_real_mode_projects
from action_engine import ActionEngine
from providers.deploy_provider import GitHubWorkflowDispatchProvider
from providers.aws_provider import AWSCostProvider
from providers.mock_providers import GitHubMockProvider


SAMPLE_PROJECT_DIR = Path(__file__).resolve().parent.parent.parent / "examples" / "sample-s3-site"
DEPLOY_YML_PATH = SAMPLE_PROJECT_DIR / ".github" / "workflows" / "deploy.yml"
OIDC_CFN_PATH = SAMPLE_PROJECT_DIR / "infra" / "oidc-s3.yml"


# ==============================================================================
# Requirement 2: deploy.yml Specification & Parse Tests
# ==============================================================================

def test_deploy_yml_triggers_only_workflow_dispatch():
    """Parses deploy.yml and fails if `on` contains anything except workflow_dispatch."""
    assert DEPLOY_YML_PATH.exists(), f"deploy.yml not found at {DEPLOY_YML_PATH}"

    with open(DEPLOY_YML_PATH, "r", encoding="utf-8") as f:
        raw_text = f.read()
        workflow = yaml.safe_load(raw_text)

    # 1. Trigger ONLY workflow_dispatch
    # In PyYAML (YAML 1.1), unquoted 'on:' is parsed as boolean True
    on_trigger = workflow.get("on") if "on" in workflow else workflow.get(True)
    assert on_trigger is not None, "deploy.yml must have an 'on' trigger"

    if isinstance(on_trigger, dict):
        trigger_keys = list(on_trigger.keys())
    elif isinstance(on_trigger, list):
        trigger_keys = on_trigger
    else:
        trigger_keys = [str(on_trigger)]

    assert trigger_keys == ["workflow_dispatch"], (
        f"deploy.yml 'on' trigger must contain ONLY 'workflow_dispatch', found: {trigger_keys}"
    )

    # 2. Input action_id
    dispatch_config = on_trigger["workflow_dispatch"] if isinstance(on_trigger, dict) else {}
    inputs = dispatch_config.get("inputs", {})
    assert "action_id" in inputs, "workflow_dispatch must have 'action_id' input"
    assert inputs["action_id"].get("required") is True, "'action_id' input must be required"

    # 3. run-name: PulseBox ${{ inputs.action_id }}
    run_name = workflow.get("run-name", "")
    assert "PulseBox ${{ inputs.action_id }}" in run_name, (
        f"run-name must be 'PulseBox ${{{{ inputs.action_id }}}}', found: {run_name}"
    )

    # 4. Concurrency group so two deploys cannot run at once
    concurrency = workflow.get("concurrency")
    assert concurrency is not None, "deploy.yml must have a concurrency configuration"
    assert "group" in concurrency, "concurrency must define a group"

    # 5. Permissions: id-token: write and contents: read
    permissions = workflow.get("permissions", {})
    assert permissions.get("id-token") == "write", "permissions must declare id-token: write"
    assert permissions.get("contents") == "read", "permissions must declare contents: read"

    # 6. Pinned actions to specific version tags
    actions_used = re.findall(r'uses:\s*([^\s]+)', raw_text)
    for act in actions_used:
        assert "@" in act, f"Action {act} must be pinned with @"
        tag = act.split("@")[1]
        assert re.match(r'^v?\d+(\.\d+)*$', tag), f"Action {act} must be pinned to a specific version tag, not a branch"

    # 7. S3 sync command without --tags
    assert "aws s3 sync dist/" in raw_text, "Workflow must use 'aws s3 sync dist/'"
    assert "--delete" in raw_text, "Workflow must include '--delete'"
    assert "--tags" not in raw_text, "Workflow must NOT contain '--tags' option"

    # 8. Never interpolate ${{ inputs.action_id }} into shell command; pass via env var and use "$ACTION_ID"
    run_blocks = re.findall(r'run:\s*\|?\s*\n((?:\s{6,}.*\n?)+)', raw_text)
    for block in run_blocks:
        assert "${{ inputs.action_id }}" not in block, (
            "deploy.yml must NEVER interpolate '${{ inputs.action_id }}' directly into shell 'run:' commands"
        )
    assert 'ACTION_ID: ${{ inputs.action_id }}' in raw_text, (
        "deploy.yml must map 'ACTION_ID: ${{ inputs.action_id }}' via environment variables"
    )
    assert '"$ACTION_ID"' in raw_text or '${ACTION_ID}' in raw_text or '$ACTION_ID' in raw_text, (
        "deploy.yml shell step must reference '$ACTION_ID' env var"
    )


# ==============================================================================
# Requirement 3: infra/oidc-s3.yml CloudFormation Security Tests
# ==============================================================================

def test_cloudformation_template_security_and_scoping():
    """
    Loads infra/oidc-s3.yml and verifies:
    - Parameters: GitHubOrg, GitHubRepo, DeployRef, ProjectTagValue, CreateOIDCProvider
    - Private bucket with all 4 public access blocks enabled and Project tag set
    - StringEquals on aud and sub with NO wildcards
    - NO StringLike anywhere in the trust policy
    - Permissions strictly limited to s3:ListBucket, s3:PutObject, s3:DeleteObject
    - No '*' wildcard in Action or naked '*' in Resource
    - MaxSessionDuration is 3600
    """
    assert OIDC_CFN_PATH.exists(), f"oidc-s3.yml not found at {OIDC_CFN_PATH}"

    with open(OIDC_CFN_PATH, "r", encoding="utf-8") as f:
        raw_text = f.read()

    # Disallow StringLike anywhere
    assert "StringLike" not in raw_text, "CloudFormation template must NOT contain StringLike in trust policy"

    # Custom yaml loader ignoring CFN intrinsic tags like !Sub, !Ref, !GetAtt
    class SafeCfnLoader(yaml.SafeLoader):
        pass

    def cfn_tag_constructor(loader, tag_suffix, node):
        if isinstance(node, yaml.ScalarNode):
            return loader.construct_scalar(node)
        elif isinstance(node, yaml.SequenceNode):
            return loader.construct_sequence(node)
        elif isinstance(node, yaml.MappingNode):
            return loader.construct_mapping(node)
        return None

    SafeCfnLoader.add_multi_constructor("!", cfn_tag_constructor)
    template = yaml.load(raw_text, Loader=SafeCfnLoader)

    # 1. Verify Parameters
    params = template.get("Parameters", {})
    for expected_param in ["GitHubOrg", "GitHubRepo", "DeployRef", "ProjectTagValue", "CreateOIDCProvider"]:
        assert expected_param in params, f"Template must have parameter: {expected_param}"

    assert params["DeployRef"].get("Default") == "refs/heads/deploy/pulsebox", (
        "DeployRef default must be refs/heads/deploy/pulsebox"
    )

    # 2. Verify Resources
    resources = template.get("Resources", {})

    # Bucket verification
    bucket = resources.get("PulseBoxSampleBucket", {})
    assert bucket.get("Type") == "AWS::S3::Bucket"
    bucket_props = bucket.get("Properties", {})

    pab = bucket_props.get("PublicAccessBlockConfiguration", {})
    assert pab.get("BlockPublicAcls") is True
    assert pab.get("BlockPublicPolicy") is True
    assert pab.get("IgnorePublicAcls") is True
    assert pab.get("RestrictPublicBuckets") is True

    bucket_tags = bucket_props.get("Tags", [])
    project_tags = [t for t in bucket_tags if t.get("Key") == "Project"]
    assert len(project_tags) == 1, "PulseBoxSampleBucket must have a 'Project' tag"

    # Deploy Role verification
    role = resources.get("PulseBoxGitHubDeployRole", {})
    assert role.get("Type") == "AWS::IAM::Role"
    role_props = role.get("Properties", {})

    assert role_props.get("MaxSessionDuration") == 3600, "MaxSessionDuration must be 3600"

    # Trust Policy verification
    assume_doc = role_props.get("AssumeRolePolicyDocument", {})
    statements = assume_doc.get("Statement", [])
    assert len(statements) >= 1, "Role must have assume role statements"

    for stmt in statements:
        assert stmt.get("Effect") == "Allow"
        assert stmt.get("Action") == "sts:AssumeRoleWithWebIdentity"
        condition = stmt.get("Condition", {})

        assert "StringEquals" in condition, "Trust policy must use StringEquals"
        assert "StringLike" not in condition, "Trust policy must NOT use StringLike"

        str_eq = condition.get("StringEquals", {})
        aud_val = str_eq.get("token.actions.githubusercontent.com:aud")
        sub_val = str_eq.get("token.actions.githubusercontent.com:sub")

        assert aud_val == "sts.amazonaws.com", f"Trust policy aud must be sts.amazonaws.com, got: {aud_val}"
        assert "*" not in str(aud_val), "aud must not contain wildcards"
        assert "*" not in str(sub_val), f"sub must not contain wildcards: {sub_val}"
        assert "repo:" in str(sub_val), "sub condition must pin repo"

    # Permission Scoping verification
    allowed_actions = {"s3:ListBucket", "s3:PutObject", "s3:DeleteObject"}
    policies = role_props.get("Policies", [])
    assert len(policies) >= 1, "Deploy role must have an inline policy"

    for pol in policies:
        pol_doc = pol.get("PolicyDocument", {})
        for stmt in pol_doc.get("Statement", []):
            actions = stmt.get("Action", [])
            if isinstance(actions, str):
                actions = [actions]

            for act in actions:
                assert "*" not in act, f"Action must not contain wildcard '*': {act}"
                assert act in allowed_actions, f"Action '{act}' is not in allowed list: {allowed_actions}"

            # Check Resource is not naked '*'
            resource = stmt.get("Resource")
            assert resource != "*", "Resource must not be wildcard '*'"
            if isinstance(resource, list):
                assert "*" not in resource, "Resource list must not contain '*'"


# ==============================================================================
# Requirement 4 & 6: DeployProvider, Dispatch Shape, Run Matching, and FakeClock
# ==============================================================================

def test_deploy_provider_dispatch_request_shape_and_token():
    """Verifies workflow_dispatch POST payload, authorization header, and missing token handling."""
    projects = [
        ProjectConfig(
            id="core-api",
            name="Core API",
            repo="org/sample-repo",
            default_branch="main",
            type=ProjectType.GITHUB_AWS,
            monthly_budget=100.0,
            deploy_ref="deploy/pulsebox",
            deploy_workflow_file="deploy.yml"
        )
    ]
    test_token = "ghp_TEST_FINE_GRAINED_ACTIONS_TOKEN_12345"
    mock_session = MagicMock()
    mock_resp = MagicMock()
    mock_resp.status_code = 204
    mock_session.post.return_value = mock_resp

    fake_clock = FakeClock(1700000000.0)
    provider = GitHubWorkflowDispatchProvider(
        token=test_token,
        projects=projects,
        clock=fake_clock,
        session=mock_session
    )

    action_id = "7a1b3c9e-4f2d-41a8-8b90-1c3e5d7f9a1b"
    res = provider.deploy(project_id="core-api", action_id=action_id, wait_for_completion=False)

    assert res["status"] == "IN_PROGRESS"
    assert res["dispatch_ref"] == "deploy/pulsebox"

    # Assert request shape
    mock_session.post.assert_called_once()
    call_args = mock_session.post.call_args
    url = call_args[0][0]
    kwargs = call_args[1]

    assert url == "https://api.github.com/repos/org/sample-repo/actions/workflows/deploy.yml/dispatches"
    assert kwargs["headers"]["Authorization"] == f"Bearer {test_token}"
    assert kwargs["json"] == {
        "ref": "deploy/pulsebox",
        "inputs": {"action_id": action_id}
    }

    # Missing token refusal
    no_token_prov = GitHubWorkflowDispatchProvider(token="", projects=projects, session=mock_session)
    refuse_res = no_token_prov.deploy("core-api", "8b2c4d0f-5a3e-42b9-9c01-2d4f6e8a0b2c", wait_for_completion=False)
    assert refuse_res["status"] == "FAILED"
    assert refuse_res["error_code"] == "ERR_DEPLOY_CONFIG"


def test_deploy_provider_run_matching_and_outcomes():
    """Verifies run matching by run-name containing action_id, success, step failure, and timeout."""
    projects = [
        ProjectConfig(
            id="core-api",
            name="Core API",
            repo="org/sample-repo",
            default_branch="main",
            type=ProjectType.GITHUB_AWS,
            monthly_budget=100.0,
            deploy_ref="deploy/pulsebox"
        )
    ]
    fake_clock = FakeClock(1700000000.0)
    mock_session = MagicMock()

    provider = GitHubWorkflowDispatchProvider(
        token="token_123",
        projects=projects,
        clock=fake_clock,
        timeout_seconds=900,
        session=mock_session
    )

    action_id = "act_match_789"
    dispatch_time = 1700000000.0

    # 1. Matching by run-name / display_title
    runs_resp = MagicMock()
    runs_resp.ok = True
    runs_resp.status_code = 200
    runs_resp.json.return_value = {
        "workflow_runs": [
            {
                "id": 999111,
                "name": f"PulseBox {action_id}",
                "display_title": f"PulseBox {action_id}",
                "created_at": "2023-11-14T22:13:20Z",
                "html_url": "https://github.com/org/sample-repo/actions/runs/999111",
                "status": "completed",
                "conclusion": "success"
            }
        ]
    }
    mock_session.get.return_value = runs_resp

    success_poll = provider.poll_status("core-api", action_id=action_id, dispatch_time=dispatch_time)
    assert success_poll["status"] == "SUCCESS"
    assert success_poll["run_id"] == 999111
    assert "999111" in success_poll["run_url"]

    # 2. Failure with step inspection
    fail_run_resp = MagicMock()
    fail_run_resp.ok = True
    fail_run_resp.status_code = 200
    fail_run_resp.json.return_value = {
        "workflow_runs": [
            {
                "id": 999222,
                "name": f"PulseBox {action_id}",
                "display_title": f"PulseBox {action_id}",
                "created_at": "2023-11-14T22:13:20Z",
                "html_url": "https://github.com/org/sample-repo/actions/runs/999222",
                "status": "completed",
                "conclusion": "failure"
            }
        ]
    }
    jobs_resp = MagicMock()
    jobs_resp.ok = True
    jobs_resp.status_code = 200
    jobs_resp.json.return_value = {
        "jobs": [
            {
                "name": "Deploy Static Site to S3",
                "conclusion": "failure",
                "steps": [
                    {"name": "Checkout Code", "conclusion": "success"},
                    {"name": "Sync Artifacts to S3", "conclusion": "failure"}
                ]
            }
        ]
    }

    mock_session.get.side_effect = [fail_run_resp, jobs_resp]
    fail_poll = provider.poll_status("core-api", action_id=action_id, dispatch_time=dispatch_time)

    assert fail_poll["status"] == "FAILED"
    assert fail_poll["error_code"] == "ERR_DEPLOY_FAILED"
    assert fail_poll["failed_step"] == "Sync Artifacts to S3"

    # 3. Timeout using FakeClock
    fake_clock.advance(901.0)  # Exceed 900s timeout
    timeout_poll = provider.poll_status("core-api", action_id=action_id, dispatch_time=dispatch_time)
    assert timeout_poll["status"] == "FAILED"
    assert timeout_poll["error_code"] == "ERR_DEPLOY_TIMEOUT"


# ==============================================================================
# Requirement 5: Permission & Budget Re-Check at ACTION_CONFIRM Time
# ==============================================================================

def test_action_confirm_rechecks_permissions_and_budget(tmp_path):
    """
    Confirms that if a project type was changed in the dashboard between ARM and CONFIRM,
    or if budget was exceeded in between, ACTION_CONFIRM is refused with machine codes:
    ERR_FORBIDDEN_PROJECT_TYPE and ERR_BUDGET_EXCEEDED.
    """
    token_store = TokenStore(tmp_path)
    audit_log = ActionAuditLog(tmp_path / "audit.db")
    token = "pb_test_confirm_token_123"
    token_store.register_token(token)

    fake_clock = FakeClock(1700000000.0)

    # Initial GITHUB_AWS project
    project = ProjectModel(
        id="core-api",
        name="Core API",
        type=ProjectType.GITHUB_AWS,
        status=ProjectStatus.GREEN,
        mascot_mood=MascotMood.HAPPY,
        monthly_cost=40.0,
        monthly_budget=100.0,
        deploy_history=[True, True, True, True, True]
    )

    mock_gh = MagicMock()
    mock_gh.get_project.return_value = project

    mock_deploy = MagicMock()
    mock_deploy.deploy.return_value = {"status": "SUCCESS"}

    class TestConfig:
        ARM_TIMEOUT_SECONDS = 5.0
        BUDGET_GUARD = True
        AGENT_ONLINE = True

    engine = ActionEngine(
        token_store=token_store,
        github_provider=mock_gh,
        deploy_provider=mock_deploy,
        audit_log=audit_log,
        config=TestConfig(),
        clock=fake_clock
    )

    # Step 1: Arm when GITHUB_AWS
    act_id_1 = "act_perm_01"
    arm_res = engine.handle_action_request(token, act_id_1, "core-api", "DEPLOY_AWS")
    assert arm_res["state"] == "ARMED"

    # Operator downgrades project to GITHUB_ONLY in dashboard before confirm
    project.type = ProjectType.GITHUB_ONLY

    # Step 2: Confirm after downgrade -> Must refuse with ERR_FORBIDDEN_PROJECT_TYPE
    confirm_res = engine.handle_action_confirm(token, act_id_1, "core-api", "DEPLOY_AWS")
    assert confirm_res["state"] == "FAILED"
    assert confirm_res["error_code"] == "ERR_FORBIDDEN_PROJECT_TYPE"

    # Step 3: Arm again when GITHUB_AWS, but cost rises over budget before confirm
    project.type = ProjectType.GITHUB_AWS
    project.monthly_cost = 50.0
    act_id_2 = "act_budget_02"
    arm_res_2 = engine.handle_action_request(token, act_id_2, "core-api", "DEPLOY_AWS")
    assert arm_res_2["state"] == "ARMED"

    # Spend spikes over budget in between
    project.monthly_cost = 105.0

    confirm_res_2 = engine.handle_action_confirm(token, act_id_2, "core-api", "DEPLOY_AWS")
    assert confirm_res_2["state"] == "FAILED"
    assert confirm_res_2["error_code"] == "ERR_BUDGET_EXCEEDED"


# ==============================================================================
# Requirement 6: Token and Secret Isolation Scan
# ==============================================================================

def test_secret_token_never_appears_in_logs_or_messages(tmp_path, caplog):
    """
    Scans every outbound device and agent message, error envelope, and log line
    for GITHUB_DEPLOY_TOKEN and AWS credentials, and fails if found anywhere.
    """
    secret_deploy_token = "ghp_VERY_SECRET_DEPLOY_TOKEN_DO_NOT_LEAK_999888777"
    secret_aws_key_id = "AKIAIOSFODNN7EXAMPLE"
    secret_aws_secret = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"

    forbidden_secrets = [secret_deploy_token, secret_aws_key_id, secret_aws_secret]

    token_store = TokenStore(tmp_path)
    audit_log = ActionAuditLog(tmp_path / "audit.db")

    projects = [
        ProjectConfig(
            id="core-api",
            name="Core API",
            repo="org/sample-repo",
            default_branch="main",
            type=ProjectType.GITHUB_AWS,
            monthly_budget=100.0,
            deploy_ref="deploy/pulsebox"
        )
    ]
    mock_session = MagicMock()
    mock_session.post.side_effect = Exception("Simulated connection crash")

    provider = GitHubWorkflowDispatchProvider(
        token=secret_deploy_token,
        projects=projects,
        session=mock_session
    )

    outbound_messages = []

    def record_broadcast(msg):
        outbound_messages.append(json.dumps(msg))

    engine = ActionEngine(
        token_store=token_store,
        github_provider=GitHubMockProvider(),
        deploy_provider=provider,
        audit_log=audit_log,
        config=Config,
        clock=FakeClock(100.0)
    )
    engine.set_broadcast_callback(record_broadcast)

    device_token = "pb_dev_token_scan_123"
    token_store.register_token(device_token)

    with caplog.at_level(logging.DEBUG):
        # Trigger deployment failure
        engine.handle_action_request(device_token, "act_sec_01", "core-api", "DEPLOY_AWS")
        engine.handle_action_confirm(device_token, "act_sec_01", "core-api", "DEPLOY_AWS")

    # 1. Assert secrets never in broadcast messages
    for msg_str in outbound_messages:
        for secret in forbidden_secrets:
            assert secret not in msg_str, f"Secret leaked in broadcast message: {msg_str}"

    # 2. Assert secrets never in logs
    for record in caplog.records:
        log_line = record.getMessage()
        for secret in forbidden_secrets:
            assert secret not in log_line, f"Secret leaked in log line: {log_line}"

    # 3. Assert secrets never in audit log DB
    events = audit_log.list_events(limit=10)
    for ev in events:
        ev_str = json.dumps(ev)
        for secret in forbidden_secrets:
            assert secret not in ev_str, f"Secret leaked in audit event: {ev_str}"


# ==============================================================================
# Requirement 7, 8, 9: AWSCostProvider Unit Tests (Single Call, Caching, Errors)
# ==============================================================================

def test_aws_cost_provider_single_call_group_by_tag_and_caching():
    """
    Verifies:
    - Exactly ONE get_cost_and_usage call per refresh for all projects.
    - GroupBy TAG Project parsing.
    - Caching for 12 hours (COST_CACHE_TTL_HOURS).
    - Rate limit on manual refresh (30 minutes).
    - API call counter and estimated charge ($0.01 per call).
    """
    projects = [
        ProjectConfig(id="core-api", name="Core API", repo="org/core", default_branch="main", type=ProjectType.GITHUB_AWS, monthly_budget=100.0, aws_cost_tag="PulseBoxCore"),
        ProjectConfig(id="web-portal", name="Web Portal", repo="org/web", default_branch="main", type=ProjectType.GITHUB_AWS, monthly_budget=100.0, aws_cost_tag="PulseBoxWeb")
    ]
    fake_clock = FakeClock(1700000000.0)
    mock_ce = MagicMock()
    mock_sts = MagicMock()
    mock_sts.get_caller_identity.return_value = {"Arn": "arn:aws:iam::123456789012:user/cost-reader"}

    # Mock CE get_cost_and_usage response
    mock_ce.get_cost_and_usage.return_value = {
        "ResultsByTime": [
            {
                "TimePeriod": {"Start": "2023-11-01", "End": "2023-11-02"},
                "Groups": [
                    {
                        "Keys": ["Project$PulseBoxCore"],
                        "Metrics": {"UnblendedCost": {"Amount": "12.50", "Unit": "USD"}}
                    },
                    {
                        "Keys": ["Project$PulseBoxWeb"],
                        "Metrics": {"UnblendedCost": {"Amount": "4.20", "Unit": "USD"}}
                    }
                ]
            },
            {
                "TimePeriod": {"Start": "2023-11-02", "End": "2023-11-03"},
                "Groups": [
                    {
                        "Keys": ["Project$PulseBoxCore"],
                        "Metrics": {"UnblendedCost": {"Amount": "8.50", "Unit": "USD"}}
                    }
                ]
            }
        ]
    }

    provider = AWSCostProvider(
        projects=projects,
        clock=fake_clock,
        ce_client=mock_ce,
        sts_client=mock_sts,
        cost_enabled=True,
        use_mocks=False,
        cache_ttl_hours=12.0
    )

    # First call: executes CE query
    res = provider.refresh_costs(force=True, is_manual=False)
    assert res["status"] == "SUCCESS"
    assert provider.api_calls_this_month == 1
    assert provider.get_status_summary()["estimated_charge_usd"] == 0.01

    # Verify exactly ONE CE call was made with DAILY granularity and GroupBy Project tag
    mock_ce.get_cost_and_usage.assert_called_once()
    ce_kwargs = mock_ce.get_cost_and_usage.call_args[1]
    assert ce_kwargs["Granularity"] == "DAILY"
    assert ce_kwargs["Metrics"] == ["UnblendedCost"]
    assert ce_kwargs["GroupBy"] == [{"Type": "TAG", "Key": "Project"}]

    # Verify parsed MTD costs
    core_cost = provider.get_cost_and_alarms("core-api")
    web_cost = provider.get_cost_and_alarms("web-portal")
    assert core_cost["monthly_cost"] == 21.00  # 12.50 + 8.50
    assert core_cost["stale"] is False
    assert web_cost["monthly_cost"] == 4.20
    assert web_cost["stale"] is False

    # Second call within TTL (e.g. + 2 hours): must NOT call CE again
    fake_clock.advance(7200.0)
    cached_res = provider.refresh_costs(force=False, is_manual=False)
    assert cached_res["status"] == "CACHED"
    assert mock_ce.get_cost_and_usage.call_count == 1  # Still exactly 1 call

    # Manual refresh rate limit test (30 minutes)
    provider.refresh_costs(force=True, is_manual=True)  # First manual refresh allowed
    assert mock_ce.get_cost_and_usage.call_count == 2
    assert provider.api_calls_this_month == 2
    assert provider.get_status_summary()["estimated_charge_usd"] == 0.02

    # Second manual refresh 5 minutes later -> Must be rejected with rate limit
    fake_clock.advance(300.0)
    with pytest.raises(RuntimeError) as exc_info:
        provider.refresh_costs(force=True, is_manual=True)
    assert "Manual cost refresh rate limited" in str(exc_info.value)


def test_aws_cost_provider_root_user_refusal():
    """Startup check refuses to run if sts:GetCallerIdentity indicates root user."""
    mock_sts = MagicMock()
    mock_sts.get_caller_identity.return_value = {
        "Arn": "arn:aws:iam::123456789012:root",
        "UserId": "123456789012"
    }

    with pytest.raises(PermissionError) as exc_info:
        AWSCostProvider(
            projects=[],
            sts_client=mock_sts,
            cost_enabled=True,
            use_mocks=False
        )
    assert "root account" in str(exc_info.value).lower()


def test_aws_cost_provider_error_and_missing_tag_stale_null():
    """
    Verifies that on CE error:
    - Returns last known value flagged stale: True.
    - Never crashes or reports 0 as if it were real.
    - Projects without tags or data receive cost = None (null), never 0.
    """
    projects = [
        ProjectConfig(id="core-api", name="Core API", repo="org/core", default_branch="main", type=ProjectType.GITHUB_AWS, monthly_budget=100.0, aws_cost_tag="PulseBoxCore"),
        ProjectConfig(id="untagged-app", name="Untagged App", repo="org/untagged", default_branch="main", type=ProjectType.GITHUB_AWS, monthly_budget=100.0, aws_cost_tag="NonExistentTag")
    ]
    mock_ce = MagicMock()
    mock_sts = MagicMock()
    mock_sts.get_caller_identity.return_value = {"Arn": "arn:aws:iam::123456789012:user/cost-reader"}

    mock_ce.get_cost_and_usage.return_value = {
        "ResultsByTime": [
            {
                "TimePeriod": {"Start": "2023-11-01", "End": "2023-11-02"},
                "Groups": [
                    {
                        "Keys": ["Project$PulseBoxCore"],
                        "Metrics": {"UnblendedCost": {"Amount": "50.00", "Unit": "USD"}}
                    }
                ]
            }
        ]
    }

    provider = AWSCostProvider(
        projects=projects,
        ce_client=mock_ce,
        sts_client=mock_sts,
        cost_enabled=True,
        use_mocks=False
    )

    provider.refresh_costs(force=True)
    assert provider.get_cost_and_alarms("core-api")["monthly_cost"] == 50.00
    assert provider.get_cost_and_alarms("untagged-app")["monthly_cost"] is None  # Never 0!

    # Simulate subsequent network/API failure
    mock_ce.get_cost_and_usage.side_effect = Exception("AWS CE ServiceUnavailable")
    stale_res = provider.refresh_costs(force=True)
    assert stale_res["status"] == "STALE"

    # Last known value served flagged stale: True
    stale_core = provider.get_cost_and_alarms("core-api")
    assert stale_core["monthly_cost"] == 50.00
    assert stale_core["stale"] is True


def test_deploy_provider_refuses_non_uuid_action_id():
    """
    Validates Requirement A.1:
    The dispatch provider refuses any action_id that is not a valid UUID,
    including prefix-style IDs, shell injection attempts, or malformed strings.
    """
    projects = [
        ProjectConfig(
            id="core-api",
            name="Core API",
            repo="org/sample-repo",
            default_branch="main",
            type=ProjectType.GITHUB_AWS,
            monthly_budget=100.0,
            deploy_ref="deploy/pulsebox"
        )
    ]
    mock_session = MagicMock()
    provider = GitHubWorkflowDispatchProvider(
        token="valid_deploy_token_123",
        projects=projects,
        session=mock_session
    )

    invalid_action_ids = [
        "act_test_dispatch_001",
        "act_7a1b3c9e-4f2d",
        "; rm -rf /",
        "$(whoami)",
        "invalid-not-uuid",
        "",
        "12345"
    ]

    for bad_id in invalid_action_ids:
        res = provider.deploy("core-api", action_id=bad_id, wait_for_completion=False)
        assert res["status"] == "FAILED"
        assert res["error_code"] == "ERR_INVALID_ACTION_ID"
        assert "not a valid UUID" in res["error_detail"]

    # Verify no HTTP request was made
    mock_session.post.assert_not_called()

    # Valid UUID is accepted
    mock_resp = MagicMock()
    mock_resp.status_code = 204
    mock_session.post.return_value = mock_resp

    valid_uuid = str(uuid.uuid4())
    good_res = provider.deploy("core-api", action_id=valid_uuid, wait_for_completion=False)
    assert good_res["status"] == "IN_PROGRESS"
    mock_session.post.assert_called_once()


def test_cost_explorer_tag_key_parsing_tagged_untagged_and_special_chars():
    """
    Validates Requirement A.2:
    Cost Explorer group-by-tag keys look like 'Project$value' and 'Project$' for untagged.
    Tests tagged, untagged, and special-character values.
    """
    parse = AWSCostProvider.parse_group_by_tag_key

    # 1. Standard Tagged
    assert parse("Project$PulseBox") == "PulseBox"
    assert parse("Project$core-api") == "core-api"
    assert parse("Project$web_portal") == "web_portal"

    # 2. Untagged resources (Project$)
    assert parse("Project$") is None
    assert parse("Project$   ") is None
    assert parse("") is None
    assert parse(None) is None

    # 3. Special characters in tag values (colons, slashes, dashes, dots, @, #)
    assert parse("Project$env:prod/app-1.0") == "env:prod/app-1.0"
    assert parse("Project$service@v2.1#staging") == "service@v2.1#staging"
    assert parse("Project$complex:name/with-dashes.and.dots") == "complex:name/with-dashes.and.dots"

    # 4. Value containing additional dollar signs (splits strictly on first '$')
    assert parse("Project$val$with$dollars") == "val$with$dollars"
    assert parse("Project$$$triple") == "$$triple"

    # 5. Raw string without '$'
    assert parse("PulseBox") == "PulseBox"
    assert parse("   ") is None


def test_real_mode_refuses_startup_with_pulsebox_placeholder_repo():
    """
    Validates Requirement A.3:
    In real mode (USE_MOCKS=false), refuses to start if any project repo is still a pulsebox/* placeholder.
    """
    placeholder_projects = [
        ProjectConfig(
            id="core-api",
            name="Core API",
            repo="pulsebox/core-api",  # PLACEHOLDER
            default_branch="main",
            type=ProjectType.GITHUB_AWS,
            monthly_budget=100.0,
            aws_cost_tag="CoreTag"
        ),
        ProjectConfig(
            id="web-portal",
            name="Web Portal",
            repo="myorg/real-web-portal",
            default_branch="main",
            type=ProjectType.GITHUB_ONLY,
            monthly_budget=50.0,
            aws_cost_tag="WebTag"
        )
    ]

    with pytest.raises(RuntimeError) as exc_info:
        validate_real_mode_projects(placeholder_projects)
    assert "placeholder repo 'pulsebox/core-api'" in str(exc_info.value)
    assert "In real mode (USE_MOCKS=false)" in str(exc_info.value)

    # Valid real repos pass
    valid_projects = [
        ProjectConfig(
            id="core-api",
            name="Core API",
            repo="myorg/real-core-api",
            default_branch="main",
            type=ProjectType.GITHUB_AWS,
            monthly_budget=100.0,
            aws_cost_tag="CoreTag"
        )
    ]
    validate_real_mode_projects(valid_projects)  # Does not raise


def test_real_mode_refuses_startup_with_duplicate_aws_cost_tag():
    """
    Validates Requirement A.3:
    In real mode (USE_MOCKS=false), refuses to start if two projects share an aws_cost_tag.
    """
    duplicate_tag_projects = [
        ProjectConfig(
            id="core-api",
            name="Core API",
            repo="myorg/core-api",
            default_branch="main",
            type=ProjectType.GITHUB_AWS,
            monthly_budget=100.0,
            aws_cost_tag="PulseBoxShared"
        ),
        ProjectConfig(
            id="web-portal",
            name="Web Portal",
            repo="myorg/web-portal",
            default_branch="main",
            type=ProjectType.GITHUB_AWS,
            monthly_budget=50.0,
            aws_cost_tag="PulseBoxShared"  # DUPLICATE TAG
        )
    ]

    with pytest.raises(RuntimeError) as exc_info:
        validate_real_mode_projects(duplicate_tag_projects)
    assert "share the same aws_cost_tag 'PulseBoxShared'" in str(exc_info.value)
    assert "each project must have a unique aws_cost_tag" in str(exc_info.value)

    # Unique cost tags pass
    unique_tag_projects = [
        ProjectConfig(
            id="core-api",
            name="Core API",
            repo="myorg/core-api",
            default_branch="main",
            type=ProjectType.GITHUB_AWS,
            monthly_budget=100.0,
            aws_cost_tag="PulseBoxCore"
        ),
        ProjectConfig(
            id="web-portal",
            name="Web Portal",
            repo="myorg/web-portal",
            default_branch="main",
            type=ProjectType.GITHUB_AWS,
            monthly_budget=50.0,
            aws_cost_tag="PulseBoxWeb"
        )
    ]
    validate_real_mode_projects(unique_tag_projects)  # Does not raise

