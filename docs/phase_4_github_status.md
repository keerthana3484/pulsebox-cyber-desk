# PulseBox Desk — Phase 4: Real Read-Only GitHub Status

**Status:** Done  
**Specification:** [message_spec.md](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/message_spec.md) §3.2  
**Master Roadmap:** [ROADMAP.md](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/docs/ROADMAP.md) Phase 4  

---

## ⚡ Overview of Phase 4 Deliverables

Phase 4 establishes real, live GitHub status telemetry for PulseBox Desk with strict security boundaries, robust status detection, timezone-accurate streak tracking, and rate-limit protection:

1. **Scoped Read-Only GitHub Token (`GITHUB_READ_TOKEN`)**:
   - Strictly read-only credentials: zero write permissions.
   - Provider enforces strictly HTTP GET requests (`Accept: application/vnd.github+json`, `X-GitHub-Api-Version: 2022-11-28`).
   - Secure token handling: raw token is never logged, exposed in error traces, or streamed to the peripheral display.
   - Graceful unauthenticated fallback if token is unset (within 60 req/hr rate ceiling).

2. **Neutral "No CI" Status (`ProjectStatus.NO_CI`)**:
   - Repositories without GitHub Actions workflows configured (or returning HTTP 404 / empty runs) map to `ProjectStatus.NO_CI`.
   - Rendered as a neutral slate-gray status badge (`#334155`) with calm `SLEEPING` mascot mood (when no review requests exist).
   - Generates a clean 5-dot neutral deploy history (`[False, False, False, False, False]`).

3. **Author-Filtered Contribution Streak (`Asia/Kolkata` Time)**:
   - Evaluates commit and authored pull request timestamps strictly against `Asia/Kolkata` (IST, UTC+5:30) midnight-to-midnight calendar day boundaries.
   - **Critical Boundary Guarantee**: Commits occurring across UTC midnight but within the same or consecutive IST calendar days are calculated accurately.
     - E.g., a commit at 18:00 UTC (23:30 IST, Day 1) and a commit at 19:00 UTC (00:30 IST, Day 2) correctly count as **two distinct consecutive active days** in IST despite occurring on the same UTC calendar day!
   - **Ongoing Day Preservation**: If the developer contributed yesterday in IST, but has not yet contributed today, the streak remains intact until the IST calendar day concludes.
   - **Strict Author Filter**: Commits from other collaborators are excluded from personal streak calculations.

4. **PR Review Radar**:
   - Queries open pull requests to isolate:
     - `prs_review_requested`: Pull requests where the user is listed in `requested_reviewers`.
     - `prs_authored_open`: Open pull requests authored by the user.
   - Dynamic Mascot Mood Modulation:
     - If CI fails (`RED`): mascot mood is `PANIC`.
     - If pending review requests exist (`prs_review_requested > 0`): mascot shifts to `CAUTIOUS` to nudge the developer.
     - If CI succeeds (`GREEN`) and no reviews pending: mascot is `HAPPY`.
     - If repository has no CI (`NO_CI`) and no reviews pending: mascot is `SLEEPING`.

5. **In-Memory Caching & Resilient Rate-Limit Protection**:
   - In-memory telemetry cache with configurable TTL (`GITHUB_CACHE_TTL_SECONDS`, default 60s) avoids burning through GitHub's 5,000 req/hr rate limit.
   - On network timeouts, connection drops, or GitHub API outages, the provider automatically falls back to cached telemetry marked with `stale=True`.
   - The peripheral hardware simulator renders a discrete amber/yellow indicator pip next to the cost figure when telemetry is stale without interrupting navigation or triggering false alarms.

---

## 🧪 Phase 4 Requirement to Test Mapping

Every single Phase 4 requirement maps directly to an automated test in [test_github_provider.py](file:///c:/Users/ASUS/OneDrive/Desktop/pulsebox-desk%20n/backend/tests/test_github_provider.py):

| Phase 4 Requirement | Automated Test Name | Coverage & Assertion Details |
|---|---|---|
| **Scoped Read-Only Token & GET-only enforcement** | `test_scoped_read_only_token_headers` | Validates `Bearer` header, `application/vnd.github+json`, API version `2022-11-28`, and verifies zero `POST/PUT/DELETE/PATCH` calls. |
| **Unauthenticated operation fallback** | `test_no_token_omits_authorization_header` | Ensures `Authorization` header is cleanly omitted when token is empty without throwing errors. |
| **Neutral NO_CI status on 404** | `test_neutral_no_ci_status_on_404` | Repositories with no GitHub Actions configured (HTTP 404) map to `NO_CI`, `SLEEPING` mascot, and 5-dot history. |
| **Neutral NO_CI status on empty workflow runs** | `test_neutral_no_ci_status_on_empty_runs` | Empty runs list returns `ProjectStatus.NO_CI` and 5 false booleans. |
| **CI status derivations & 5-dot history** | `test_ci_status_variations_and_deploy_history` | Tests `GREEN`, `AMBER`, and `RED` states, plus 5-dot padding when fewer than 5 runs are available. |
| **Asia/Kolkata IST streak boundary alignment** | `test_streak_calculation_asia_kolkata_day_boundaries` | Commits at 18:00 UTC and 19:00 UTC (same UTC date) correctly resolve to consecutive Oct 30 and Oct 31 dates in IST (streak = 2). |
| **Ongoing day streak preservation** | `test_streak_ongoing_day_preservation` | Committing yesterday in IST maintains streak = 1 while today's IST calendar day is still in progress. |
| **Streak gap reset** | `test_streak_breaks_on_gap_greater_than_one_day` | Inactivity exceeding 1 calendar day in IST resets streak to 0. |
| **Author filter strictness** | `test_streak_filters_strictly_by_author` | Commits by other developers do not inflate the user's personal streak. |
| **PR review radar & mascot mood modulation** | `test_pr_radar_review_requested_and_authored` | Review requests from `octocat` trigger `CAUTIOUS` mood and populate PR radar telemetry. |
| **In-memory cache with TTL** | `test_in_memory_caching_and_ttl` | Queries within `cache_ttl_seconds` reuse cached models without firing redundant HTTP calls. |
| **Graceful degradation on API failure** | `test_cache_fallback_when_api_fails` | Connection failures fall back to cached data with `stale=True`. |
| **Provider factory integration** | `test_get_providers_factory_real_vs_mock` | `get_providers(use_mocks=False)` instantiates `GitHubRealProvider` wired with configuration and clock. |

---

## ⏱️ Test Execution Benchmark

- **Phase 4 Tests (13 tests)**: **0.10 seconds** (instant execution with `FakeClock` and mock session).
- **Full Backend Test Suite (47 tests)**: **12.34 seconds** (**47 passed, 0 failures, 0 regressions**).
- **Simulator Node Test Suite (21 tests)**: **0.14 seconds** (**21 passed, 0 failures**).
