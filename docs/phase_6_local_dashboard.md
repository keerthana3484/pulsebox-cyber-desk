# PulseBox Desk — Phase 6: Local Dashboard

**Status:** Done  
**Specification:** [message_spec.md](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/message_spec.md) §1 & §3  
**Master Roadmap:** [ROADMAP.md](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/ROADMAP.md) Phase 6  

---

## ⚡ Overview of Phase 6 Deliverables

Phase 6 implements the **Local Admin Dashboard** for PulseBox Desk, served strictly on `ADMIN_PORT` (`5001`) with source-address enforcement, providing browser-based device lifecycle controls, live project configuration, telemetry cache invalidation, and a deep Failure Inspector:

1. **Security & Network Boundaries**:
   - **Dual-Port Isolation**: Device WebSocket runs on `PORT` (`5000`, LAN accessible); Admin Dashboard runs on `ADMIN_PORT` (`5001`, published strictly to `127.0.0.1:5001`).
   - **Source IP Enforcement**: Middleware (`localhost_only`) permits strictly `127.0.0.1` / `::1` natively or the configured Docker gateway (`172.17.0.1`). Unauthorized external requests receive `403 Forbidden` (`ERR_FORBIDDEN_SOURCE_IP`).

2. **Device Pairing & Token Lifecycle Management**:
   - **Ephemeral PIN Approval**: Approve 6-digit hardware pairing PINs with one click or manual entry (`POST /api/admin/pairing/approve`).
   - **Pending Watcher**: Real-time listing of active devices requesting pairing (`GET /api/admin/pairing/pending`).
   - **Single-Exposure Raw Token**: Raw device token is displayed strictly once upon approval with copy-to-clipboard functionality; PulseBox stores only its SHA-256 hash.
   - **Active Token Registry & Revocation**: Safe token list (`GET /api/admin/pairing/tokens`) displaying hash prefixes and timestamps. Immediate token revocation (`POST /api/admin/pairing/revoke`).

3. **Project Management Table**:
   - **Live Configuration**: Lists all configured projects (`GET /api/admin/projects`) with display name, owner/repo, default branch, type, budget, and live telemetry (status, mascot mood, monthly spend, streak).
   - **Inline Editing & Persistence (`PUT /api/admin/projects/<id>`)**:
     * **Type Selector**: Toggle between `VIEW_ONLY`, `GITHUB_ONLY`, and `GITHUB_AWS`.
     * **Monthly Budget**: Configure USD budget caps with validation ($\ge 0$).
     * **AWS Cost Allocation Tag**: Configure tagged telemetry filters (e.g. `Project=PulseBox`).
     * **Display Name Constraint**: Validates length $\le 14$ characters for the 320x240 LCD layout budget.
   - **Atomic Persistence**: Saves updates back to `projects.json` via `save_projects_config` and live syncs in-memory providers.
   - **Device Synchronization**: Automatically broadcasts updated `PROJECT_STATE` across active device WebSockets when project attributes change.

4. **Action Audit Trail & Failure Inspector**:
   - **Immutable Audit Trail**: Append-only log of all push and deploy events (`GET /api/admin/audit`) with status filters (`COMPLETED`, `FAILED`, `REJECTED`, `DISARMED`, `DISPATCHED`).
   - **Deep Failure Inspector**: Slide-over drawer displaying comprehensive failure diagnostics (`GET /api/admin/audit/<action_id>`):
     * Machine error codes (`ERR_BUDGET_EXCEEDED`, `ERR_FORBIDDEN_PROJECT_TYPE`, `ERR_AGENT_OFFLINE`, etc.).
     * Execution duration and lifecycle state transitions (`IDLE ➔ ARMED ➔ CONFIRMED ➔ REJECTED`).
     * Full error stack traces and diagnostic JSON blocks with one-click report copying.
     * **Display Decoupling**: Full diagnostic depth is preserved strictly in this dashboard inspector, keeping the minimal 320x240 peripheral screen free of cognitive clutter.

5. **Telemetry & Cost Cache Controls**:
   - **Status Inspection**: Displays cache health, provider mode (`USE_MOCKS` vs live GitHub API), TTL (60s), and GitHub API rate-limit headroom (`GET /api/admin/cache/status`).
   - **Manual Cache Refresh**: Triggers immediate provider polling pass (`POST /api/admin/cache/refresh`).
   - **Cache Invalidation**: Clears cached ETags and sub-resource payloads (`POST /api/admin/cache/invalidate`).

---

## 🧪 Phase 6 Requirement to Test Mapping

Every Phase 6 requirement is validated by automated tests in [test_dashboard_admin.py](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/backend/tests/test_dashboard_admin.py):

| Phase 6 Requirement | Automated Test Name | Coverage & Assertion Details |
|---|---|---|
| **Localhost-Only Source Address Enforcement** | `test_admin_index_serves_html_and_respects_source_ip` | Validates `200 OK` for `127.0.0.1` and `403 Forbidden` (`ERR_FORBIDDEN_SOURCE_IP`) for external IPs. |
| **Dashboard UI Static Delivery** | `test_admin_index_serves_html_and_respects_source_ip` | Confirms `index.html` delivery with branding, tabs, and inspector DOM structure. |
| **Project Listing & Cost Tag Field** | `test_list_projects_and_structure` | Asserts `GET /api/admin/projects` returns complete config schema including `aws_cost_tag`. |
| **Project Edit & Disk Persistence** | `test_update_project_success_and_persistence` | Verifies `PUT /api/admin/projects/<id>` writes changes to `projects.json` and updates live responses. |
| **Field Validation Guards** | `test_update_project_validation_errors` | Verifies 400 rejection for names $> 14$ chars, negative budgets, invalid types, and 404 for unknown IDs. |
| **Cache Status, Refresh & Invalidation** | `test_cache_controls_status_refresh_and_invalidate` | Validates `GET /cache/status`, `POST /cache/refresh`, and `POST /cache/invalidate`. |
| **Pairing Approval & Token Revocation** | `test_pending_pairing_and_approval_flow` | Verifies pending code listing, single-token exposure, token store prefix listing, and revocation. |
| **Failure Inspector Deep Query** | `test_audit_log_and_failure_inspector_deep_details` | Validates deep error inspection containing stack traces, machine codes, and state transitions. |

---

## ⏱️ Test Execution Benchmark

```
backend\tests\test_dashboard_admin.py .......                            [7/7 passed]
All 79 repository tests passing in 27.2s.
```
