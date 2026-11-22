/**
 * PulseBox Desk — Local Admin Console Client (Phase 6)
 * Vanilla JS SPA with Strict Localhost Security & Retro Aesthetics
 */

const API_BASE = '/api/admin';

// Dashboard Application State
const state = {
  isAuthenticated: false,
  csrfToken: null,
  activePage: 'page-overview',
  pollInterval: null,
  lockoutTimer: null,

  // Data Caches
  overviewData: null,
  projects: [],
  tokens: [],
  pendingCodes: [],
  auditEvents: [],
  cacheStatus: null,

  // Audit Pagination & Filters
  auditOffset: 0,
  auditLimit: 15,
  auditTotal: 0,

  // Modal / Action Contexts
  editingProjectId: null,
  pendingAwsConfirmCallback: null,
  selectedRevokeToken: null,
  deletingProjectId: null,
  activeInspectorEvent: null
};

// ==========================================================================
// Initialization & Session Check
// ==========================================================================

document.addEventListener('DOMContentLoaded', () => {
  setupNavigation();
  startClock();
  setupCharCounters();
  checkSession();
});

function startClock() {
  const clockEl = document.getElementById('system-clock');
  function update() {
    const now = new Date();
    clockEl.textContent = now.toTimeString().split(' ')[0];
  }
  update();
  setInterval(update, 1000);
}

function setupCharCounters() {
  const nameInput = document.getElementById('proj-name-input');
  const nameCount = document.getElementById('proj-name-count');
  if (nameInput && nameCount) {
    nameInput.addEventListener('input', () => {
      nameCount.textContent = nameInput.value.length;
    });
  }
}

function setupNavigation() {
  const tabBtns = document.querySelectorAll('.tab-btn');
  tabBtns.forEach(btn => {
    btn.addEventListener('click', () => {
      tabBtns.forEach(b => {
        b.classList.remove('active');
        b.setAttribute('aria-selected', 'false');
      });
      document.querySelectorAll('.page-content').forEach(p => p.classList.remove('active'));

      btn.classList.add('active');
      btn.setAttribute('aria-selected', 'true');
      const targetPageId = btn.getAttribute('data-page');
      const pageEl = document.getElementById(targetPageId);
      if (pageEl) {
        pageEl.classList.add('active');
        state.activePage = targetPageId;
        refreshActivePageData();
      }
    });
  });
}

function refreshActivePageData() {
  if (!state.isAuthenticated) return;
  if (state.activePage === 'page-overview') {
    loadOverview();
  } else if (state.activePage === 'page-projects') {
    loadProjects();
  } else if (state.activePage === 'page-devices') {
    loadTokens();
    loadPendingPairings();
  } else if (state.activePage === 'page-activity') {
    loadAuditLog();
  }
}

// ==========================================================================
// API Client with CSRF & Host Protection
// ==========================================================================

async function apiCall(endpoint, method = 'GET', body = null) {
  const headers = {
    'Accept': 'application/json'
  };

  if (method !== 'GET') {
    headers['Content-Type'] = 'application/json';
    if (state.csrfToken) {
      headers['X-CSRF-Token'] = state.csrfToken;
    }
  }

  const options = {
    method,
    headers,
    credentials: 'same-origin'
  };

  if (body && method !== 'GET') {
    options.body = JSON.stringify(body);
  }

  try {
    const response = await fetch(`${API_BASE}${endpoint}`, options);

    if (response.status === 401) {
      handleUnauthorized();
      throw new Error('Unauthorized: Admin session required');
    }

    const data = await response.json().catch(() => ({}));

    if (!response.ok) {
      const err = new Error(data.error || `HTTP ${response.status}`);
      err.status = response.status;
      err.code = data.code;
      err.field = data.field;
      err.retry_after = data.retry_after;
      throw err;
    }

    return data;
  } catch (err) {
    throw err;
  }
}

// ==========================================================================
// Authentication & Lockout Management
// ==========================================================================

async function checkSession() {
  try {
    const res = await fetch(`${API_BASE}/session`, { credentials: 'same-origin' });
    if (res.ok) {
      const data = await res.json();
      if (data.authenticated) {
        state.isAuthenticated = true;
        state.csrfToken = data.csrf_token;
        showApp();
        return;
      }
    }
    showLogin();
  } catch (e) {
    showLogin();
  }
}

function showLogin() {
  state.isAuthenticated = false;
  state.csrfToken = null;
  if (state.pollInterval) clearInterval(state.pollInterval);
  document.getElementById('login-screen').style.display = 'flex';
  document.getElementById('app-container').style.display = 'none';
}

function showApp() {
  document.getElementById('login-screen').style.display = 'none';
  document.getElementById('app-container').style.display = 'block';

  // Initial load across sections
  loadOverview();
  loadProjects();
  loadTokens();
  loadPendingPairings();
  loadAuditLog();

  // Start 2-second short polling on localhost
  if (state.pollInterval) clearInterval(state.pollInterval);
  state.pollInterval = setInterval(pollLiveUpdates, 2000);
}

function handleUnauthorized() {
  showLogin();
  showToast('error', 'Session Expired', 'Please log in again.');
}

async function handleLogin() {
  const passwordInput = document.getElementById('admin-password-input');
  const errorEl = document.getElementById('login-error-msg');
  const submitBtn = document.getElementById('btn-login-submit');

  const password = passwordInput.value;
  if (!password) return;

  errorEl.style.display = 'none';
  submitBtn.disabled = true;
  submitBtn.textContent = 'Authenticating...';

  try {
    const res = await fetch(`${API_BASE}/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'same-origin',
      body: JSON.stringify({ password })
    });

    const data = await res.json().catch(() => ({}));

    if (res.status === 429) {
      const seconds = data.retry_after || 60;
      startLockoutCountdown(seconds);
      return;
    }

    if (!res.ok) {
      errorEl.textContent = data.error || 'Invalid administrator password';
      errorEl.style.display = 'block';
      return;
    }

    state.isAuthenticated = true;
    state.csrfToken = data.csrf_token;
    passwordInput.value = '';
    showApp();
    showToast('success', 'Authenticated', 'Welcome to PulseBox Admin Console');
  } catch (err) {
    errorEl.textContent = err.message || 'Connection error';
    errorEl.style.display = 'block';
  } finally {
    submitBtn.disabled = false;
    submitBtn.textContent = 'Log In to Console';
  }
}

function startLockoutCountdown(seconds) {
  const errorEl = document.getElementById('login-error-msg');
  const submitBtn = document.getElementById('btn-login-submit');
  errorEl.style.display = 'block';
  submitBtn.disabled = true;

  let remaining = seconds;
  errorEl.textContent = `Too many failed attempts. Locked out for ${remaining}s.`;

  if (state.lockoutTimer) clearInterval(state.lockoutTimer);
  state.lockoutTimer = setInterval(() => {
    remaining -= 1;
    if (remaining <= 0) {
      clearInterval(state.lockoutTimer);
      errorEl.style.display = 'none';
      submitBtn.disabled = false;
      submitBtn.textContent = 'Log In to Console';
    } else {
      errorEl.textContent = `Too many failed attempts. Locked out for ${remaining}s.`;
    }
  }, 1000);
}

async function handleLogout() {
  try {
    await apiCall('/logout', 'POST');
  } catch (e) {
    // Ignore error on logout
  }
  showLogin();
  showToast('info', 'Logged Out', 'Admin session terminated.');
}

// ==========================================================================
// Live Polling Loop (2-Second Interval on Localhost)
// ==========================================================================

async function pollLiveUpdates() {
  if (!state.isAuthenticated) return;

  try {
    // Always poll overview and pending pairing codes
    await Promise.all([
      loadOverview(true),
      loadPendingPairings(true)
    ]);

    // If currently on Projects, Tokens, or Activity, refresh lightweight state
    if (state.activePage === 'page-devices') {
      await loadTokens(true);
    } else if (state.activePage === 'page-activity') {
      await loadAuditLog(true);
    }
  } catch (e) {
    // Suppress polling network flickers
  }
}

// ==========================================================================
// Page 1: Overview
// ==========================================================================

async function loadOverview(silent = false) {
  try {
    const data = await apiCall('/overview');
    state.overviewData = data;

    // 1. Device connectivity
    const devStatusEl = document.getElementById('overview-device-status');
    const devMetaEl = document.getElementById('overview-device-meta');
    if (data.device && data.device.connected) {
      const transportsStr = (data.device.transports && data.device.transports.length) ? ` (${data.device.transports.join(', ')})` : '';
      devStatusEl.textContent = `${data.device.count} Connected${transportsStr}`;
      devStatusEl.style.color = 'var(--accent-emerald)';
      const lastSeen = data.device.last_seen ? formatTimestamp(data.device.last_seen) : 'Active now';
      devMetaEl.textContent = `Last seen: ${lastSeen}`;
    } else {
      devStatusEl.textContent = 'Disconnected';
      devStatusEl.style.color = 'var(--text-dim)';
      devMetaEl.textContent = data.device?.last_seen ? `Last seen: ${formatTimestamp(data.device.last_seen)}` : 'No device connected';
    }

    // 2. Agent status
    const agentStatusEl = document.getElementById('overview-agent-status');
    const agentMetaEl = document.getElementById('overview-agent-meta');
    if (data.agent && data.agent.online) {
      agentStatusEl.textContent = data.agent.is_idle ? 'Online (Idle)' : 'Online (Active)';
      agentStatusEl.style.color = 'var(--accent-emerald)';
      agentMetaEl.textContent = 'Outbound WS /ws/agent connected';
    } else {
      agentStatusEl.textContent = 'Offline';
      agentStatusEl.style.color = 'var(--text-dim)';
      agentMetaEl.textContent = 'Waiting for laptop daemon';
    }

    // 3. GitHub Provider
    const ghStatusEl = document.getElementById('overview-github-status');
    const ghMetaEl = document.getElementById('overview-github-meta');
    if (data.github) {
      if (data.github.last_error_reason) {
        ghStatusEl.textContent = 'Error';
        ghStatusEl.style.color = 'var(--accent-crimson)';
        ghMetaEl.textContent = `Error: ${data.github.last_error_reason}`;
      } else {
        ghStatusEl.textContent = 'Healthy';
        ghStatusEl.style.color = 'var(--accent-emerald)';
        const rateLimit = data.github.rate_limit_remaining !== null ? data.github.rate_limit_remaining : 'N/A';
        const lastSuccess = data.github.last_success_time ? formatTimestamp(data.github.last_success_time) : 'Never';
        ghMetaEl.textContent = `Rate limit: ${rateLimit} · Last poll: ${lastSuccess}`;
      }
    }

    // 4. Mode
    const modeEl = document.getElementById('overview-mode-label');
    if (data.mode) {
      modeEl.textContent = data.mode.is_mock ? 'Mock Mode' : 'Live GitHub API';
      modeEl.style.color = data.mode.is_mock ? 'var(--accent-amber)' : 'var(--accent-cyan)';
    }

    // 5. Render Project Health Tiles
    renderProjectHealthTiles(data.projects || []);

    // Also load cost cache details
    loadCacheStatus(silent);
  } catch (err) {
    if (!silent) showToast('error', 'Overview Error', err.message);
  }
}

function renderMiniCostChart(history, isMock) {
  if (!history || !history.length) {
    return `<div style="font-size:10px; color:var(--text-dim); margin-top:6px;">${isMock ? 'Mock History: None' : 'No cost history'}</div>`;
  }
  const maxCost = Math.max(...history.map(h => h.cost), 1.0);
  const barsHtml = history.map(h => {
    const hPx = Math.max(3, Math.round((h.cost / maxCost) * 18));
    return `<div style="width:6px; height:${hPx}px; background:var(--accent-cyan); border-radius:1px;" title="${escapeHtml(h.date)}: $${h.cost}"></div>`;
  }).join('');
  const label = isMock ? 'Mock Cost History' : 'Cost History';
  return `
    <div style="margin-top:6px;">
      <div style="display:flex; justify-content:space-between; font-size:10px; color:var(--text-dim); margin-bottom:2px;">
        <span>${label}</span>
        <span>${history.length}d</span>
      </div>
      <div style="display:flex; align-items:flex-end; gap:3px; height:20px; background:rgba(0,0,0,0.25); padding:2px 4px; border-radius:3px;">
        ${barsHtml}
      </div>
    </div>
  `;
}

function renderProjectHealthTiles(projects) {
  const container = document.getElementById('overview-projects-grid');
  const countEl = document.getElementById('overview-projects-count');
  countEl.textContent = `${projects.length} Projects`;

  if (!projects.length) {
    container.innerHTML = '<div class="empty-state">No tracked projects found in projects.json.</div>';
    return;
  }

  const isMock = state.overviewData?.mode?.is_mock ?? true;

  container.innerHTML = projects.map(p => {
    const isOverBudget = p.monthly_cost > p.monthly_budget;
    const pct = p.monthly_budget > 0 ? Math.min(100, Math.round((p.monthly_cost / p.monthly_budget) * 100)) : 0;
    const typeBadgeClass = p.type === 'GITHUB_AWS' ? 'badge-aws' : (p.type === 'GITHUB_ONLY' ? 'badge-github' : 'badge-view');

    let statusBadgeClass = 'badge-view';
    if (p.status === 'PASSING') statusBadgeClass = 'badge-success';
    else if (p.status === 'FAILED') statusBadgeClass = 'badge-danger';
    else if (p.status === 'RUNNING') statusBadgeClass = 'badge-warning';

    const moodEmoji = getMascotEmoji(p.mascot_mood);

    const budgetState = p.budget_state || (isOverBudget ? 'OVER' : 'OK');
    const budgetBadgeClass = budgetState === 'OVER' ? 'badge-danger' : (budgetState === 'WARN' ? 'badge-warning' : 'badge-success');
    const alertState = p.alert || 'NONE';
    const alertBadgeClass = alertState === 'ZOMBIE' ? 'badge-danger' : (alertState === 'SPIKE' ? 'badge-warning' : '');
    const alertBadgeHtml = alertState !== 'NONE' ? `<span class="retro-badge ${alertBadgeClass}">ALERT: ${escapeHtml(alertState)}</span>` : '';
    const miniChartHtml = renderMiniCostChart(p.cost_history, isMock);

    return `
      <div class="project-tile">
        <div class="proj-tile-top">
          <div>
            <div class="proj-tile-title">${escapeHtml(p.name)}</div>
            <div class="proj-tile-id">${escapeHtml(p.id)}</div>
          </div>
          <div style="display:flex; flex-direction:column; align-items:flex-end; gap:3px;">
            <span class="retro-badge ${typeBadgeClass}">${escapeHtml(p.type)}</span>
            <span class="retro-badge ${budgetBadgeClass}">BUDGET: ${escapeHtml(budgetState)}</span>
            ${alertBadgeHtml}
          </div>
        </div>

        <div class="proj-tile-metrics">
          <div class="metric-row">
            <span class="metric-label">Status</span>
            <span class="retro-badge ${statusBadgeClass}">${escapeHtml(p.status)}</span>
          </div>
          <div class="metric-row">
            <span class="metric-label">Mascot</span>
            <span class="metric-val">${moodEmoji} ${escapeHtml(p.mascot_mood)}</span>
          </div>
          <div class="metric-row">
            <span class="metric-label">Streak</span>
            <span class="metric-val">🔥 ${p.streak} days</span>
          </div>
          <div class="metric-row">
            <span class="metric-label">Tree</span>
            <span class="metric-val">🌱 ${escapeHtml(p.tree_stage || 'SAPLING')}</span>
          </div>
          <div class="metric-row">
            <span class="metric-label">Git State</span>
            <span class="metric-val">${p.has_uncommitted ? '⚠️ Uncommitted' : '✓ Clean'}</span>
          </div>
        </div>

        <div>
          <div style="display:flex; justify-content:space-between; font-size:11px; margin-bottom:4px;">
            <span class="text-dim">Spend: $${p.monthly_cost.toFixed(2)}</span>
            <span class="text-dim">Cap: $${p.monthly_budget.toFixed(2)}</span>
          </div>
          <div class="spend-progress-bar">
            <div class="spend-fill ${isOverBudget ? 'over-budget' : ''}" style="width: ${pct}%;"></div>
          </div>
          ${miniChartHtml}
        </div>
      </div>
    `;
  }).join('');
}

function getMascotEmoji(mood) {
  switch (mood) {
    case 'HAPPY': return '😸';
    case 'SAD': return '😿';
    case 'SLEEPING': return '😴';
    case 'PARTY': return '🎉';
    case 'FOCUSED': return '🧐';
    default: return '🤖';
  }
}

async function loadCacheStatus(silent = false) {
  try {
    const [cacheData, costData] = await Promise.all([
      apiCall('/cache/status').catch(() => null),
      apiCall('/cost/status').catch(() => null)
    ]);

    if (costData) {
      const srcEl = document.getElementById('cost-source-val');
      if (srcEl) srcEl.textContent = (costData.source || 'mock').toUpperCase();

      const lastFetchedEl = document.getElementById('cost-last-fetched-val');
      if (lastFetchedEl) {
        if (costData.last_fetched) {
          try {
            const d = new Date(costData.last_fetched);
            lastFetchedEl.textContent = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
          } catch {
            lastFetchedEl.textContent = costData.last_fetched;
          }
        } else {
          lastFetchedEl.textContent = 'Never';
        }
      }

      const ageTtlEl = document.getElementById('cost-age-ttl-val');
      if (ageTtlEl) {
        const ageHours = costData.cache_age_seconds != null ? (costData.cache_age_seconds / 3600).toFixed(1) : '0';
        const ttlHours = costData.ttl_seconds != null ? (costData.ttl_seconds / 3600).toFixed(0) : '12';
        ageTtlEl.textContent = `${ageHours}h / ${ttlHours}h`;
      }

      const staleEl = document.getElementById('cost-stale-state-val');
      if (staleEl) {
        staleEl.textContent = costData.is_stale ? '⚠️ Stale' : '✅ Fresh';
        staleEl.className = costData.is_stale ? 'cache-stat-val text-warning' : 'cache-stat-val text-success';
      }

      const callsEl = document.getElementById('cost-api-calls-val');
      if (callsEl) callsEl.textContent = `${costData.api_calls_this_month || 0}`;

      const chargeEl = document.getElementById('cost-est-charge-val');
      if (chargeEl) chargeEl.textContent = `$${(costData.estimated_charge_usd || 0).toFixed(2)}`;

      const warnBanner = document.getElementById('cost-tag-warnings-banner');
      if (warnBanner) {
        if (costData.tag_warnings && costData.tag_warnings.length > 0) {
          warnBanner.style.display = 'block';
          warnBanner.innerHTML = `<strong>⚠️ AWS Cost Tag Warning:</strong><br>${costData.tag_warnings.map(w => escapeHtml(w)).join('<br>')}`;
        } else {
          warnBanner.style.display = 'none';
          warnBanner.innerHTML = '';
        }
      }

      const mockIndicator = document.getElementById('cache-mock-indicator');
      if (mockIndicator) {
        if (costData.source === 'real') {
          mockIndicator.textContent = 'LIVE AWS COST';
          mockIndicator.className = 'retro-badge badge-success';
        } else {
          mockIndicator.textContent = 'MOCK TELEMETRY';
          mockIndicator.className = 'retro-badge badge-warning';
        }
      }
    }

    if (cacheData) {
      state.cacheStatus = cacheData;
      // Render costs table in cache controls
      const tbody = document.getElementById('overview-cache-costs-tbody');
      if (tbody) {
        const costs = cacheData.project_costs || {};
        const keys = Object.keys(costs);

        if (!keys.length) {
          tbody.innerHTML = '<tr><td colspan="5" class="text-center">No projects in cache.</td></tr>';
        } else {
          tbody.innerHTML = keys.map(k => {
            const item = costs[k];
            const ratio = item.monthly_budget > 0 ? ((item.monthly_cost / item.monthly_budget) * 100).toFixed(1) + '%' : 'N/A';
            return `
              <tr>
                <td><strong>${escapeHtml(item.name)}</strong> <span class="text-dim">(${escapeHtml(k)})</span></td>
                <td>$${item.monthly_cost != null ? item.monthly_cost.toFixed(2) : '--'}</td>
                <td>$${item.monthly_budget.toFixed(2)}</td>
                <td>${ratio}</td>
                <td><span class="retro-badge ${item.is_mock ? 'badge-warning' : 'badge-github'}">${item.is_mock ? 'Mock' : 'Live AWS'}</span></td>
              </tr>
            `;
          }).join('');
        }
      }
    }
  } catch (err) {
    if (!silent) showToast('error', 'Cache Status Error', err.message);
  }
}

async function triggerCostRefresh() {
  const btn = document.getElementById('btn-refresh-cache');
  btn.disabled = true;
  btn.textContent = 'Refreshing...';

  try {
    const res = await apiCall('/cost/refresh', 'POST');
    showToast('success', 'Cost Refreshed', res.message || 'AWS cost data refreshed.');
    await loadOverview();
  } catch (err) {
    if (err.message && err.message.includes('429')) {
      showToast('warning', 'Rate Limited', 'Manual refresh is rate limited to once per 30 minutes.');
    } else {
      showToast('error', 'Refresh Failed', err.message);
    }
  } finally {
    btn.disabled = false;
    btn.textContent = '🔄 Refresh AWS Costs';
  }
}

// ==========================================================================
// Page 2: Projects Management (projects.json)
// ==========================================================================

async function loadProjects() {
  try {
    const data = await apiCall('/projects');
    state.projects = data.projects || [];
    renderProjectsTable();
    populateAuditProjectFilter();
  } catch (err) {
    showToast('error', 'Projects Error', err.message);
  }
}

function renderProjectsTable() {
  const tbody = document.getElementById('projects-table-body');
  if (!state.projects.length) {
    tbody.innerHTML = '<tr><td colspan="7" class="text-center">No projects found. Click "+ Add Project" to create one.</td></tr>';
    return;
  }

  const isMock = state.overviewData?.mode?.is_mock ?? true;

  tbody.innerHTML = state.projects.map(p => {
    const typeBadgeClass = p.type === 'GITHUB_AWS' ? 'badge-aws' : (p.type === 'GITHUB_ONLY' ? 'badge-github' : 'badge-view');
    const budgetState = p.budget_state || 'OK';
    const budgetBadgeClass = budgetState === 'OVER' ? 'badge-danger' : (budgetState === 'WARN' ? 'badge-warning' : 'badge-success');
    const alertState = p.alert || 'NONE';
    const alertBadgeHtml = alertState !== 'NONE' ? `<br><span class="retro-badge ${alertState === 'ZOMBIE' ? 'badge-danger' : 'badge-warning'}" style="margin-top:2px;">ALERT: ${escapeHtml(alertState)}</span>` : '';
    const miniChartHtml = renderMiniCostChart(p.cost_history, isMock);

    return `
      <tr>
        <td>
          <strong>${escapeHtml(p.name)}</strong>
          <br><code class="text-dim">${escapeHtml(p.id)}</code>
        </td>
        <td>
          ${escapeHtml(p.repo)}
          <br><span class="retro-badge">${escapeHtml(p.default_branch || 'main')}</span>
        </td>
        <td><span class="retro-badge ${typeBadgeClass}">${escapeHtml(p.type)}</span></td>
        <td>
          <div>
            <strong>$${p.monthly_budget.toFixed(2)}</strong>
            ${p.monthly_cost !== undefined ? `<span class="text-dim"> (Spent: $${p.monthly_cost.toFixed(2)})</span>` : ''}
            <br><span class="retro-badge ${budgetBadgeClass}" style="margin-top:3px;">${escapeHtml(budgetState)}</span>
            ${alertBadgeHtml}
            ${miniChartHtml}
          </div>
        </td>
        <td><code>${escapeHtml(p.aws_cost_tag || 'Project=PulseBox')}</code></td>
        <td>${p.deploy_workflow_file ? `<code>${escapeHtml(p.deploy_workflow_file)}</code>` : '<span class="text-dim">None</span>'}</td>
        <td>
          <div style="display:flex; gap:6px;">
            <button type="button" class="btn btn-secondary btn-xs" onclick="openEditProjectModal('${escapeHtml(p.id)}')">Edit</button>
            <button type="button" class="btn btn-danger-outline btn-xs" onclick="openDeleteProjectModal('${escapeHtml(p.id)}')">Delete</button>
          </div>
        </td>
      </tr>
    `;
  }).join('');
}

function populateAuditProjectFilter() {
  const select = document.getElementById('audit-filter-project');
  if (!select) return;
  const current = select.value;
  select.innerHTML = '<option value="">All Projects</option>' +
    state.projects.map(p => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)} (${escapeHtml(p.id)})</option>`).join('');
  select.value = current;
}

function clearProjectFormErrors() {
  const fields = ['id', 'name', 'repo', 'default_branch', 'type', 'monthly_budget', 'aws_cost_tag', 'deploy_workflow_file'];
  fields.forEach(f => {
    const el = document.getElementById(`err-${f}`);
    if (el) {
      el.textContent = '';
      el.style.display = 'none';
    }
  });
}

function openAddProjectModal() {
  state.editingProjectId = null;
  clearProjectFormErrors();
  document.getElementById('project-modal-title').textContent = 'Add New Project';
  document.getElementById('proj-id-input').value = '';
  document.getElementById('proj-id-input').disabled = false;
  document.getElementById('proj-name-input').value = '';
  document.getElementById('proj-name-count').textContent = '0';
  document.getElementById('proj-repo-input').value = '';
  document.getElementById('proj-branch-input').value = 'main';
  document.getElementById('proj-type-input').value = 'VIEW_ONLY';
  document.getElementById('proj-budget-input').value = '100.00';
  document.getElementById('proj-awstag-input').value = 'Project=PulseBox';
  document.getElementById('proj-workflow-input').value = '';
  document.getElementById('project-modal').style.display = 'flex';
}

function openEditProjectModal(projectId) {
  const proj = state.projects.find(p => p.id === projectId);
  if (!proj) return;

  state.editingProjectId = projectId;
  clearProjectFormErrors();
  document.getElementById('project-modal-title').textContent = `Edit Project (${proj.id})`;
  document.getElementById('proj-id-input').value = proj.id;
  document.getElementById('proj-id-input').disabled = true;
  document.getElementById('proj-name-input').value = proj.name;
  document.getElementById('proj-name-count').textContent = proj.name.length;
  document.getElementById('proj-repo-input').value = proj.repo;
  document.getElementById('proj-branch-input').value = proj.default_branch || 'main';
  document.getElementById('proj-type-input').value = proj.type;
  document.getElementById('proj-budget-input').value = proj.monthly_budget;
  document.getElementById('proj-awstag-input').value = proj.aws_cost_tag || 'Project=PulseBox';
  document.getElementById('proj-workflow-input').value = proj.deploy_workflow_file || '';
  document.getElementById('project-modal').style.display = 'flex';
}

function closeProjectModal() {
  document.getElementById('project-modal').style.display = 'none';
}

async function handleSaveProject() {
  clearProjectFormErrors();

  const id = document.getElementById('proj-id-input').value.trim();
  const name = document.getElementById('proj-name-input').value.trim();
  const repo = document.getElementById('proj-repo-input').value.trim();
  const default_branch = document.getElementById('proj-branch-input').value.trim();
  const type = document.getElementById('proj-type-input').value;
  const budgetStr = document.getElementById('proj-budget-input').value;
  const monthly_budget = parseFloat(budgetStr);
  const aws_cost_tag = document.getElementById('proj-awstag-input').value.trim();
  const deploy_workflow_file = document.getElementById('proj-workflow-input').value.trim() || null;

  // Client-side quick check
  let hasClientError = false;
  if (!name || name.length > 14) {
    showFieldError('name', 'Display Name must be 1 to 14 characters');
    hasClientError = true;
  }
  if (!repo || !repo.includes('/')) {
    showFieldError('repo', "Repository must be in 'owner/repo' format");
    hasClientError = true;
  }
  if (isNaN(monthly_budget) || monthly_budget < 0) {
    showFieldError('monthly_budget', 'Monthly budget must be a positive number');
    hasClientError = true;
  }

  if (hasClientError) return;

  const payload = {
    name,
    repo,
    default_branch,
    type,
    monthly_budget,
    aws_cost_tag,
    deploy_workflow_file
  };

  const isCreate = !state.editingProjectId;
  if (isCreate) {
    payload.id = id;
  }

  // Check if upgrading to GITHUB_AWS (requires confirmation dialog)
  if (!isCreate) {
    const existing = state.projects.find(p => p.id === state.editingProjectId);
    if (existing && existing.type !== 'GITHUB_AWS' && type === 'GITHUB_AWS') {
      // Prompt confirmation dialog
      openAwsConfirmModal((confirmed) => {
        if (!confirmed) return;
        payload.confirm_aws = true;
        executeSaveProject(payload, isCreate);
      });
      return;
    }
  }

  executeSaveProject(payload, isCreate);
}

async function executeSaveProject(payload, isCreate) {
  const saveBtn = document.getElementById('btn-save-project');
  saveBtn.disabled = true;
  saveBtn.textContent = 'Saving...';

  try {
    if (isCreate) {
      await apiCall('/projects', 'POST', payload);
      showToast('success', 'Project Created', `Project '${payload.id}' added to projects.json.`);
    } else {
      await apiCall(`/projects/${state.editingProjectId}`, 'PUT', payload);
      showToast('success', 'Project Updated', `Project '${state.editingProjectId}' configuration updated.`);
    }

    closeProjectModal();
    await loadProjects();
    await loadOverview();
  } catch (err) {
    if (err.field) {
      showFieldError(err.field, err.message);
    } else {
      showToast('error', 'Save Failed', err.message);
    }
  } finally {
    saveBtn.disabled = false;
    saveBtn.textContent = 'Save Project';
  }
}

function showFieldError(field, message) {
  const el = document.getElementById(`err-${field}`);
  if (el) {
    el.textContent = message;
    el.style.display = 'block';
  } else {
    showToast('error', `Error in ${field}`, message);
  }
}

// AWS Upgrade Confirmation Dialog
function openAwsConfirmModal(callback) {
  state.pendingAwsConfirmCallback = callback;
  document.getElementById('aws-confirm-modal').style.display = 'flex';
}

function closeAwsConfirmModal(confirmed) {
  document.getElementById('aws-confirm-modal').style.display = 'none';
  if (state.pendingAwsConfirmCallback) {
    state.pendingAwsConfirmCallback(confirmed);
    state.pendingAwsConfirmCallback = null;
  }
}

// Delete Project
function openDeleteProjectModal(projectId) {
  state.deletingProjectId = projectId;
  document.getElementById('delete-target-project-id').textContent = projectId;
  document.getElementById('delete-project-modal').style.display = 'flex';
}

function closeDeleteProjectModal() {
  document.getElementById('delete-project-modal').style.display = 'none';
  state.deletingProjectId = null;
}

async function executeDeleteProject() {
  if (!state.deletingProjectId) return;
  const btn = document.getElementById('btn-confirm-delete-project');
  btn.disabled = true;
  btn.textContent = 'Deleting...';

  try {
    await apiCall(`/projects/${state.deletingProjectId}`, 'DELETE');
    showToast('success', 'Project Deleted', `Project '${state.deletingProjectId}' removed.`);
    closeDeleteProjectModal();
    await loadProjects();
    await loadOverview();
  } catch (err) {
    showToast('error', 'Delete Failed', err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Delete Project';
  }
}

// ==========================================================================
// Page 3: Devices Management (Pairing & Revocation)
// ==========================================================================

async function loadTokens(silent = false) {
  try {
    const data = await apiCall('/pairing/tokens');
    state.tokens = data.tokens || [];
    renderTokensTable();
  } catch (err) {
    if (!silent) showToast('error', 'Tokens Error', err.message);
  }
}

function renderTokensTable() {
  const tbody = document.getElementById('tokens-table-body');
  if (!state.tokens.length) {
    tbody.innerHTML = '<tr><td colspan="5" class="text-center">No paired device tokens. Authorize a hardware device above.</td></tr>';
    return;
  }

  tbody.innerHTML = state.tokens.map(t => {
    const isConn = t.is_connected;
    const connLabel = isConn ? 'Connected' : (t.last_seen ? `Seen ${formatTimestamp(t.last_seen)}` : 'Offline');
    const badgeClass = isConn ? 'badge-success' : 'badge-view';
    const transportBadge = isConn && t.transport ? `<span class="retro-badge ${t.transport === 'SERIAL' ? 'badge-aws' : 'badge-github'}">${escapeHtml(t.transport)}</span> ` : '';

    return `
      <tr>
        <td><code>${escapeHtml(t.token_prefix)}...</code></td>
        <td><span class="retro-badge">SHA-256 HASHED</span></td>
        <td>${formatTimestamp(t.created_at)}</td>
        <td>${transportBadge}<span class="retro-badge ${badgeClass}">${connLabel}</span></td>
        <td>
          <button type="button" class="btn btn-danger-outline btn-xs" onclick="openRevokeModal('${escapeHtml(t.token_prefix)}')">
            Revoke Access
          </button>
        </td>
      </tr>
    `;
  }).join('');
}

async function loadPendingPairings(silent = false) {
  try {
    const data = await apiCall('/pairing/pending');
    state.pendingCodes = data.pending || [];
    renderPendingCodesList();
  } catch (err) {
    if (!silent) showToast('error', 'Pending Pairing Error', err.message);
  }
}

function renderPendingCodesList() {
  const container = document.getElementById('pending-codes-list');
  if (!state.pendingCodes.length) {
    container.innerHTML = '<div class="empty-state-sm">No devices currently requesting pairing.</div>';
    return;
  }

  container.innerHTML = state.pendingCodes.map(p => `
    <div class="pending-code-item">
      <div>
        <span class="pending-code-pin">${escapeHtml(p.code)}</span>
        <span class="text-dim" style="font-size:11px; margin-left:8px;">Expires in ${Math.max(0, Math.round(p.ttl_remaining))}s</span>
      </div>
      <div class="pending-code-actions">
        <button type="button" class="btn btn-primary btn-xs" onclick="handleApprovePairing('${escapeHtml(p.code)}')">Approve</button>
        <button type="button" class="btn btn-ghost btn-xs" onclick="handleRejectPairing('${escapeHtml(p.code)}')">Reject</button>
      </div>
    </div>
  `).join('');
}

async function handleApprovePairing(codeArg = null) {
  const code = codeArg || document.getElementById('pairing-code-input').value.trim();
  if (!code) return;

  const btn = document.getElementById('btn-approve-pairing');
  if (btn) btn.disabled = true;

  try {
    const res = await apiCall('/pairing/approve', 'POST', { code });
    showToast('success', 'Device Approved', `Device paired! Token prefix: ${res.token_prefix}...`);
    document.getElementById('pairing-code-input').value = '';
    await loadTokens();
    await loadPendingPairings();
    await loadOverview();
  } catch (err) {
    showToast('error', 'Pairing Failed', err.message);
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function handleRejectPairing(code) {
  try {
    await apiCall('/pairing/reject', 'POST', { code });
    showToast('info', 'Pairing Rejected', `Pairing code ${code} was rejected.`);
    await loadPendingPairings();
  } catch (err) {
    showToast('error', 'Reject Failed', err.message);
  }
}

function openRevokeModal(tokenPrefix) {
  state.selectedRevokeToken = tokenPrefix;
  document.getElementById('revoke-target-token-id').textContent = `${tokenPrefix}...`;
  document.getElementById('revoke-modal').style.display = 'flex';
}

function closeRevokeModal() {
  document.getElementById('revoke-modal').style.display = 'none';
  state.selectedRevokeToken = null;
}

async function executeRevokeToken() {
  if (!state.selectedRevokeToken) return;
  const btn = document.getElementById('btn-confirm-revoke');
  btn.disabled = true;
  btn.textContent = 'Revoking...';

  try {
    await apiCall('/pairing/revoke', 'POST', { token: state.selectedRevokeToken });
    showToast('success', 'Token Revoked', `Token ${state.selectedRevokeToken}... revoked. Device disconnected.`);
    closeRevokeModal();
    await loadTokens();
    await loadOverview();
  } catch (err) {
    showToast('error', 'Revoke Failed', err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Revoke Connection';
  }
}

// ==========================================================================
// Page 4: Activity & Failure Inspector
// ==========================================================================

async function loadAuditLog(silent = false) {
  const project = document.getElementById('audit-filter-project')?.value || '';
  const action = document.getElementById('audit-filter-action')?.value || '';
  const result = document.getElementById('audit-filter-result')?.value || '';
  const date = document.getElementById('audit-filter-date')?.value || '';

  const params = new URLSearchParams({
    limit: state.auditLimit,
    offset: state.auditOffset
  });
  if (project) params.set('project', project);
  if (action) params.set('action', action);
  if (result) params.set('result', result);
  if (date) params.set('date', date);

  try {
    const data = await apiCall(`/audit?${params.toString()}`);
    state.auditEvents = data.events || [];
    state.auditTotal = data.total || 0;
    renderAuditTable();
    renderAuditPagination();
  } catch (err) {
    if (!silent) showToast('error', 'Audit Error', err.message);
  }
}

function renderAuditTable() {
  const tbody = document.getElementById('audit-table-body');
  if (!state.auditEvents.length) {
    tbody.innerHTML = '<tr><td colspan="7" class="text-center">No audit log events match current filters.</td></tr>';
    return;
  }

  tbody.innerHTML = state.auditEvents.map(e => {
    let resultBadgeClass = 'badge-view';
    if (e.result === 'COMPLETED') resultBadgeClass = 'badge-success';
    else if (e.result === 'FAILED') resultBadgeClass = 'badge-danger';
    else if (e.result === 'REJECTED') resultBadgeClass = 'badge-danger';
    else if (e.result === 'DISARMED') resultBadgeClass = 'badge-warning';

    const tokenPrefix = e.device_token_id_prefix ? `${e.device_token_id_prefix}...` : 'admin';

    return `
      <tr>
        <td class="text-dim" style="font-family:var(--font-mono); font-size:11px;">${formatTimestamp(e.timestamp)}</td>
        <td><code>${escapeHtml(e.action_id)}</code></td>
        <td><strong>${escapeHtml(e.project)}</strong></td>
        <td><span class="retro-badge">${escapeHtml(e.action)}</span></td>
        <td><span class="retro-badge ${resultBadgeClass}">${escapeHtml(e.result)}</span></td>
        <td><code>${escapeHtml(tokenPrefix)}</code></td>
        <td>
          <button type="button" class="btn btn-secondary btn-xs" onclick="openInspector('${escapeHtml(e.action_id)}')">
            Inspect Failure
          </button>
        </td>
      </tr>
    `;
  }).join('');
}

function renderAuditPagination() {
  const prevBtn = document.getElementById('btn-audit-prev');
  const nextBtn = document.getElementById('btn-audit-next');
  const infoEl = document.getElementById('audit-page-info');

  const start = state.auditTotal === 0 ? 0 : state.auditOffset + 1;
  const end = Math.min(state.auditTotal, state.auditOffset + state.auditLimit);
  infoEl.textContent = `Showing ${start} - ${end} of ${state.auditTotal}`;

  prevBtn.disabled = state.auditOffset === 0;
  nextBtn.disabled = state.auditOffset + state.auditLimit >= state.auditTotal;
}

function prevAuditPage() {
  if (state.auditOffset > 0) {
    state.auditOffset = Math.max(0, state.auditOffset - state.auditLimit);
    loadAuditLog();
  }
}

function nextAuditPage() {
  if (state.auditOffset + state.auditLimit < state.auditTotal) {
    state.auditOffset += state.auditLimit;
    loadAuditLog();
  }
}

// Deep Failure Inspector Drawer
async function openInspector(actionId) {
  try {
    const event = await apiCall(`/audit/${actionId}`);
    state.activeInspectorEvent = event;

    document.getElementById('inspector-title').textContent = `Diagnostics: ${event.action_id}`;
    document.getElementById('inspector-action-type').textContent = event.action;
    document.getElementById('inspector-action-id').textContent = `Action ID: ${event.action_id}`;
    document.getElementById('inspector-result-label').textContent = event.result;
    document.getElementById('inspector-project').textContent = event.project;
    document.getElementById('inspector-timestamp').textContent = formatTimestamp(event.timestamp);
    document.getElementById('inspector-token-prefix').textContent = event.device_token_id_prefix ? `${event.device_token_id_prefix}...` : 'admin';

    const transitions = Array.isArray(event.state_transitions) ? event.state_transitions.join(' → ') : '--';
    document.getElementById('inspector-transitions').textContent = transitions;

    // Error details and step name
    const errDetail = event.error_detail || {};
    const stepName = (typeof errDetail === 'object' && errDetail?.step) ? errDetail.step : 'action_dispatch';
    document.getElementById('inspector-step-name').textContent = `Step: ${stepName}`;

    // Diagnostics code block
    const codeEl = document.getElementById('inspector-error-detail');
    let formattedDetail = '';
    if (typeof errDetail === 'object' && errDetail?.stack_trace) {
      formattedDetail = errDetail.stack_trace + '\n\n' + JSON.stringify(errDetail, null, 2);
    } else {
      formattedDetail = JSON.stringify(errDetail, null, 2);
    }
    codeEl.textContent = formattedDetail;

    // Open drawer
    document.getElementById('inspector-overlay').style.display = 'block';
    document.getElementById('inspector-drawer').classList.add('open');
  } catch (err) {
    showToast('error', 'Inspector Error', err.message);
  }
}

function closeInspector() {
  document.getElementById('inspector-overlay').style.display = 'none';
  document.getElementById('inspector-drawer').classList.remove('open');
  state.activeInspectorEvent = null;
}

function copyDiagnosticReport() {
  if (!state.activeInspectorEvent) return;
  const text = JSON.stringify(state.activeInspectorEvent, null, 2);
  navigator.clipboard.writeText(text).then(() => {
    showToast('success', 'Copied', 'Diagnostics copied to clipboard.');
  }).catch(() => {
    showToast('info', 'Report Text', 'Diagnostic data ready.');
  });
}

// ==========================================================================
// Toast Notifications
// ==========================================================================

function showToast(type, title, message) {
  const container = document.getElementById('toast-container');
  if (!container) return;

  const toast = document.createElement('div');
  toast.className = `toast toast-${type}`;
  toast.innerHTML = `
    <div>
      <strong>${escapeHtml(title)}</strong>
      <div>${escapeHtml(message)}</div>
    </div>
  `;

  container.appendChild(toast);
  setTimeout(() => {
    toast.remove();
  }, 4000);
}

// Utilities
function escapeHtml(str) {
  if (str === null || str === undefined) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

function formatTimestamp(ts) {
  if (!ts) return '--';
  const date = typeof ts === 'number' ? new Date(ts * 1000) : new Date(ts);
  return isNaN(date.getTime()) ? String(ts) : date.toLocaleString();
}
