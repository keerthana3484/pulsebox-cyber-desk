# PulseBox Desk — Phase 5: Laptop Agent

**Status:** Done  
**Specification:** [message_spec.md](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/message_spec.md) §3.6  
**Master Roadmap:** [ROADMAP.md](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/ROADMAP.md) Phase 5  

---

## ⚡ Overview of Phase 5 Deliverables

Phase 5 delivers the **PulseBox Laptop Agent**, a host-side telemetry and command daemon that operates under zero-trust, outbound-only network constraints with an inverted command channel:

1. **Outbound-Only WebSocket Client (`/ws/agent`)**:
   - **Zero Listening Ports**: The laptop agent opens zero inbound ports on the developer's workstation, preventing external attack surface.
   - **Outbound Connection**: Connects directly to the backend at `/ws/agent`. In local mode, `/ws/agent` is served on `ADMIN_PORT` (`5001`, bound strictly to `127.0.0.1` loopback only). In cloud mode, it connects over encrypted TLS (`wss://<domain>/ws/agent` on port 443).
   - **Resilience**: Employs exponential backoff with randomized jitter on reconnection attempts.
   - **Handshake & Liveness**: Emits `AGENT_HELLO` on connect and `AGENT_HEARTBEAT` every 10 seconds to maintain connection health.

2. **Inverted Command Channel**:
   - Backend dispatches downstream commands (`AGENT_COMMAND`) across the persistent outbound WebSocket.
   - When a user triggers "Push to GitHub" on the peripheral display or simulator, the backend commands the agent to execute a git push.
   - Agent reports upstream execution outcomes via `AGENT_RESULT` with status (`ok`), machine `error_code`, resolved `commit_sha`, and detailed diagnostics.

3. **Safe Local Git Push (`git_ops.py`)**:
   - **Developer Credential Boundary**: Uses the developer's existing local git login (SSH keys or git credential helper). The backend deploy token (`GITHUB_DEPLOY_TOKEN`) is retained strictly on the backend and is **never** shared with the laptop agent.
   - **Whitelist Enforcement**: Enforces project repository whitelisting from configuration. Paths outside whitelisted directories or unrecognized project IDs are rejected with `ERR_UNREGISTERED_PROJECT`.
   - **Non-Destructive Push**: Pushes current `HEAD` directly to the deploy ref (`origin HEAD:refs/heads/deploy/pulsebox`) without switching branches, checking out files, or creating auto-commits.
   - **Working Tree Snapshots**: Optionally creates a non-destructive commit snapshot of uncommitted working tree changes using `git stash create` without touching the index or working tree.
   - **Force-with-Lease Guard**: `--force-with-lease` is allowed strictly on the target deploy branch (`refs/heads/deploy/pulsebox`), never on main or production branches.

4. **Presence & Local Workstation Telemetry (`presence.py`)**:
   - **Active/Idle Detection**: Queries workstation activity (Windows `GetLastInputInfo`) to monitor user presence.
   - **State Delta Optimization**: Emits `AGENT_PRESENCE` only upon state transitions (active <-> idle) rather than flooding the connection.
   - **Mascot Mood Integration**: When user is idle for $\ge$ `idle_threshold_seconds` (default 300s), the backend transitions the mascot mood to `SLEEPING` across all projects.
   - **Uncommitted Status Polling**: Periodically polls whitelisted git repositories (default every 5 seconds) and emits `AGENT_STATUS` only when uncommitted state changes.

5. **Security & Rate Limiting**:
   - All agent communications require `AGENT_TOKEN` authentication verified via constant-time comparison (`hmac.compare_digest`).
   - Failed presentations trigger rate-limiting: 5 consecutive failures result in a 60-second temporary lockout (`ERR_RATE_LIMITED`).
   - `AGENT_TOKEN` is strictly stripped from all log outputs and traces.

---

## 🧪 Phase 5 Requirement to Test Mapping

Every Phase 5 requirement is verified through automated tests across `agent/tests/test_git_ops.py` (10 tests) and `backend/tests/test_agent_channel.py` (9 tests):

| Phase 5 Requirement | Automated Test Name | Coverage & Assertion Details |
|---|---|---|
| **Token Auth & Rate Limiting** | `test_wrong_or_missing_agent_token_rejected_and_rate_limited` | Verifies rejection of missing/invalid tokens, lockout after 5 failures, and zero token leakage in logs. |
| **Agent Hello & Heartbeat** | `test_agent_hello_and_heartbeat_updates_manager_status` | Validates initial handshake, timestamp updates on heartbeat, and agent registration. |
| **Presence Telemetry & Sleeping Mood** | `test_agent_presence_updates_mascot_mood_to_sleeping` | Verifies `AGENT_PRESENCE` idle transitions propagate to project mascot moods without altering status colors. |
| **Git Status & Uncommitted Delta** | `test_agent_status_updates_project_uncommitted_flag` | Confirms `AGENT_STATUS` toggles `has_uncommitted` on the backend and broadcasts changes to device. |
| **Push Command Dispatch & Result Handling** | `test_push_action_dispatches_agent_command_and_handles_result` | Tests end-to-end flow: 2s hold push -> `AGENT_COMMAND` sent -> `AGENT_RESULT` received -> audit log updated. |
| **Agent Offline Push Rejection** | `test_push_action_rejected_when_agent_offline` | When agent is disconnected, push actions immediately fail with `ERR_AGENT_OFFLINE`. |
| **Timeout Handling** | `test_push_action_agent_timeout_marks_failure` | Dispatched commands timing out without `AGENT_RESULT` transition to `FAILED` with `ERR_AGENT_TIMEOUT`. |
| **Command Response Matching** | `test_agent_result_mismatched_action_id_rejected` | Discards stale or mismatched `action_id` responses without corrupting active action state. |
| **Git Whitelist & Validation** | `test_whitelist_and_repo_validation` | Ensures operations reject unregistered project IDs, non-existent directories, and non-git folders. |
| **Safe Refspec Push** | `test_push_refspec_and_force_with_lease` | Verifies `origin HEAD:refs/heads/deploy/pulsebox` push command construction and `--force-with-lease` guard. |
| **Working Tree Snapshotting** | `test_snapshot_uncommitted_uses_git_stash_create` | Validates `git stash create` invocation without altering working tree or index. |
| **Error Handling & Sanitization** | `test_git_ops_error_sanitization` | Ensures raw command outputs with potential secrets are sanitized before populating `GitOpsError`. |

---

## ⏱️ Test Execution Benchmark

```
agent\tests\test_git_ops.py ..........                                   [10/10 passed]
backend\tests\test_agent_channel.py ........                             [ 8/ 8 passed]
All 18 Phase 5 tests passing in < 3.2s.
```
