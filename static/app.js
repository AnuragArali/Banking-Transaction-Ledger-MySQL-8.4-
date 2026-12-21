"use strict";

const state = {
  connected: false,
  schemaReady: false,
  database: "ledger_db",
  hasPassword: false,
  catalog: null,
  dashboard: null,
  lastExecutedSql: "",
};

let toastTimer = null;

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function showToast(message, kind = "info") {
  const el = $("#toastBanner");
  if (!el) return;
  el.textContent = message;
  el.className = `toast-banner ${kind}`;
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    el.classList.add("hidden");
  }, 3600);
}

async function copyToClipboard(text, btnEl, defaultLabel) {
  if (!text) {
    showToast("Nothing to copy yet.", "info");
    return;
  }
  let copied = false;
  if (navigator.clipboard && navigator.clipboard.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      copied = true;
    } catch {
      copied = false;
    }
  }
  if (!copied) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try {
      copied = document.execCommand("copy");
    } catch {
      copied = false;
    }
    document.body.removeChild(ta);
  }
  if (copied && btnEl) {
    const prev = defaultLabel || btnEl.textContent;
    btnEl.textContent = "Copied!";
    setTimeout(() => {
      btnEl.textContent = prev;
    }, 1500);
  }
  showToast(copied ? "Copied SQL to clipboard." : "Clipboard access blocked by browser.", copied ? "ok" : "err");
}

async function withButtonBusy(btn, busyText, fn) {
  const prevText = btn ? btn.textContent : "";
  if (btn) {
    btn.disabled = true;
    if (busyText) btn.textContent = busyText;
  }
  try {
    return await fn();
  } finally {
    if (btn) {
      btn.disabled = false;
      if (busyText) btn.textContent = prevText;
    }
  }
}

function resolveDbSql(sqlText) {
  const dbName = state.database || "ledger_db";
  return dbName === "ledger_db" ? sqlText : sqlText.replace(/\bledger_db\b/g, dbName);
}

function reportActionError(err, actionLabel, executedSql = "") {
  const msg = err?.message || "Unexpected error";
  updateTelemetry({
    ok: false,
    executed_sql: executedSql || `-- ${actionLabel}`,
    duration_ms: 0,
    procedure_name: actionLabel,
    error: { message: msg },
    triggers_fired: [],
    alerts_triggered: [],
  });
  showToast(`${actionLabel}: ${msg}`, "err");
}

function escapeHtml(val) {
  if (val === null || val === undefined) return "";
  return String(val)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatMoney(val) {
  const num = Number(val);
  if (Number.isNaN(num)) return escapeHtml(val);
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
  }).format(num);
}

async function apiJson(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `Request failed (${res.status})`);
  }
  return data;
}

function switchTab(tabId) {
  $$(".tab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabId);
  });
  $$(".tab-pane").forEach((pane) => {
    pane.classList.toggle("active", pane.id === `tab-${tabId}`);
  });
}

function renderDataTable(rows, options = {}) {
  if (!rows || rows.length === 0) {
    return `<div class="empty-state">${escapeHtml(options.emptyText || "No rows returned.")}</div>`;
  }
  const cols = options.columns || Object.keys(rows[0]);
  const moneyCols = new Set(
    options.moneyCols || [
      "balance",
      "min_balance",
      "amount",
      "balance_after",
      "withdrawable",
      "withdrawable_amount",
      "withdrawable_balance",
      "total_deposits",
      "avg_balance",
      "max_balance",
      "largest_balance",
      "total_balance",
      "bank_avg_balance",
      "running_net_flow",
    ]
  );
  const badgeCols = new Set([
    "acct_status",
    "kyc_status",
    "severity",
    "alert_status",
    "action_type",
    "tx_type",
    "balance_tier",
  ]);

  const thead = cols.map((c) => `<th>${escapeHtml(c)}</th>`).join("") + (options.extraHeader ? `<th>${escapeHtml(options.extraHeader)}</th>` : "");
  const tbody = rows
    .map((row) => {
      const cells = cols
        .map((c) => {
          const val = row[c];
          if (val === null || val === undefined) {
            return `<td><span class="muted">NULL</span></td>`;
          }
          if (moneyCols.has(c)) {
            return `<td><code>${formatMoney(val)}</code></td>`;
          }
          if (badgeCols.has(c)) {
            const cls =
              val === "ACTIVE" || val === "VERIFIED" || val === "DEPOSIT" || val === "TRANSFER_IN" || val === "INTEREST" || val === "INSERT" || val === "REVIEWED"
                ? "badge-ok"
                : val === "FROZEN" || val === "PENDING" || val === "HIGH" || val === "UPDATE" || val === "GOLD" || val === "OPEN"
                ? "badge-warn"
                : val === "CLOSED" || val === "CRITICAL" || val === "REJECTED" || val === "DELETE"
                ? "badge-err"
                : val === "DISMISSED"
                ? "badge-neutral"
                : "badge-info";
            return `<td><span class="badge ${cls}">${escapeHtml(val)}</span></td>`;
          }
          return `<td>${escapeHtml(val)}</td>`;
        })
        .join("");
      const extra = options.extraCell ? `<td>${options.extraCell(row)}</td>` : "";
      return `<tr>${cells}${extra}</tr>`;
    })
    .join("");

  return `<div class="table-scroll"><table class="data-table"><thead><tr>${thead}</tr></thead><tbody>${tbody}</tbody></table></div>`;
}

function updateTelemetry(payload) {
  $("#telemetryEmpty").classList.add("hidden");
  $("#telemetryContent").classList.remove("hidden");

  const panel = $(".inspector-panel");
  if (panel) {
    panel.classList.remove("pulse");
    void panel.offsetWidth;
    panel.classList.add("pulse");
  }

  const badge = $("#telemetryStatusBadge");
  if (payload.ok) {
    badge.className = "badge badge-ok";
    badge.textContent = "COMMITTED";
  } else if (payload.error && payload.error.blocked_by_trigger_or_proc) {
    badge.className = "badge badge-err";
    badge.textContent = "TRIGGER / SQLSTATE 45000";
  } else {
    badge.className = "badge badge-err";
    badge.textContent = "ERROR";
  }

  $("#telemetryDuration").textContent = `${payload.duration_ms ?? 0} ms`;
  $("#telemetryProc").textContent = payload.procedure_name
    ? `Procedure: ${payload.procedure_name}`
    : payload.statement_count
    ? `${payload.statement_count} statement(s)`
    : "Direct SQL";

  state.lastExecutedSql = payload.executed_sql || "";
  $("#telemetrySql").textContent = state.lastExecutedSql;

  const errBox = $("#telemetryErrorBox");
  if (!payload.ok && payload.error) {
    errBox.classList.remove("hidden");
    const prefix = payload.error.sql_state
      ? `MySQL Error ${payload.error.errno} (SQLSTATE ${payload.error.sql_state}) — Transaction Rolled Back:`
      : `MySQL Error${payload.error.errno ? ` ${payload.error.errno}` : ""}:`;
    errBox.innerHTML = `<strong>${escapeHtml(prefix)}</strong><br>${escapeHtml(payload.error.message)}`;
  } else {
    errBox.classList.add("hidden");
    errBox.innerHTML = "";
  }

  const outBox = $("#telemetryOutBox");
  if (payload.ok && payload.out_params && Object.keys(payload.out_params).length > 0) {
    outBox.classList.remove("hidden");
    const items = Object.entries(payload.out_params)
      .map(([k, v]) => `<div><strong>@${escapeHtml(k)}</strong> = ${escapeHtml(v)}</div>`)
      .join("");
    outBox.innerHTML = `<div style="margin-bottom:4px;font-weight:700;">OUT Parameters Returned:</div>${items}`;
  } else {
    outBox.classList.add("hidden");
    outBox.innerHTML = "";
  }

  const fired = payload.triggers_fired || [];
  $("#telemetryTriggerCount").textContent = String(fired.length);
  const triggersList = $("#telemetryTriggersList");
  if (fired.length === 0) {
    triggersList.innerHTML = `<div class="muted">${
      payload.ok
        ? "No audit rows emitted (read-only query or no monitored change)."
        : "0 trigger audit rows committed (rolled back cleanly)."
    }</div>`;
  } else {
    triggersList.innerHTML = fired
      .map(
        (ev) => `
      <div class="trigger-event-item">
        <div><strong>${escapeHtml(ev.trigger_name)}</strong> <span class="badge badge-info">${escapeHtml(ev.action_type)}</span></div>
        <div class="muted">${escapeHtml(ev.event_summary)}</div>
        <div><code>${escapeHtml(ev.old_value)}</code> &rarr; <code>${escapeHtml(ev.new_value)}</code></div>
      </div>`
      )
      .join("");
  }

  const alerts = payload.alerts_triggered || [];
  const alertsBox = $("#telemetryAlertsBox");
  if (alerts.length > 0) {
    alertsBox.classList.remove("hidden");
    $("#telemetryAlertsList").innerHTML = alerts
      .map(
        (al) => `
      <div class="trigger-event-item alert-item">
        <div><strong>${escapeHtml(al.alert_type)}</strong> <span class="badge badge-err">${escapeHtml(al.severity)}</span></div>
        <div>Account #${escapeHtml(al.account_id)} · ${formatMoney(al.amount)}</div>
      </div>`
      )
      .join("");
  } else {
    alertsBox.classList.add("hidden");
    $("#telemetryAlertsList").innerHTML = "";
  }
}

function renderConsoleResults(res) {
  updateTelemetry(res);
  const meta = $("#consoleResultMeta");
  const container = $("#consoleResultsContainer");

  if (!res.ok) {
    meta.textContent = `Execution failed in ${res.duration_ms ?? 0} ms.`;
    container.innerHTML = `<div class="telemetry-error"><strong>${escapeHtml(
      res.error?.blocked_by_trigger_or_proc
        ? `Blocked by Trigger / Procedure Rule (SQLSTATE ${res.error.sql_state})`
        : "SQL Execution Error"
    )}</strong><br>${escapeHtml(res.error?.message || "Unknown error")}</div>`;
    return;
  }

  meta.textContent = `Executed ${res.statement_count} statement(s) in ${res.duration_ms} ms · ${res.total_affected_rows} affected row(s) · ${(res.triggers_fired || []).length} trigger audit event(s).`;

  const blocks = [];
  for (const stmt of res.statements || []) {
    if (stmt.result_sets && stmt.result_sets.length > 0) {
      stmt.result_sets.forEach((rset, idx) => {
        blocks.push(`
          <div>
            <div class="muted" style="margin-bottom:6px;">Statement #${stmt.index}${stmt.result_sets.length > 1 ? ` · Result Set ${idx + 1}` : ""} (${rset.row_count} rows)</div>
            ${renderDataTable(rset.rows, { columns: rset.columns })}
          </div>
        `);
      });
    } else {
      blocks.push(
        `<div class="empty-state">Statement #${stmt.index} succeeded (${stmt.affected_rows} row(s) affected).</div>`
      );
    }
  }
  container.innerHTML = blocks.join("");
}

async function runSqlConsole(sqlText, switchToConsole = false, options = {}) {
  const trimmed = (sqlText || "").trim();
  if (switchToConsole) {
    $("#sqlEditor").value = sqlText || "";
    switchTab("sql-lab");
  }
  if (!trimmed) {
    const emptyErr = {
      ok: false,
      executed_sql: "-- Empty SQL editor",
      duration_ms: 0,
      error: { message: "Please enter a SQL query or click a sample query before running." },
      triggers_fired: [],
      alerts_triggered: [],
    };
    renderConsoleResults(emptyErr);
    showToast("Enter a SQL statement before running.", "info");
    return emptyErr;
  }

  const readOnly = $("#chkReadOnly").checked;
  let res;
  try {
    res = await apiJson("/api/sql/execute", {
      method: "POST",
      body: JSON.stringify({ sql: sqlText, read_only: readOnly }),
    });
  } catch (err) {
    res = {
      ok: false,
      executed_sql: trimmed,
      duration_ms: 0,
      error: { message: err.message },
      triggers_fired: [],
      alerts_triggered: [],
    };
  }

  renderConsoleResults(res);

  if (options.triggerDemo) {
    const banner = $("#triggerDemoBanner");
    if (banner) {
      banner.classList.remove("hidden", "ok", "err");
      if (res.ok) {
        banner.classList.add("ok");
        banner.innerHTML = `<strong>${escapeHtml(options.triggerDemo)} COMMITTED</strong> · ${(res.triggers_fired || []).length} trigger audit event(s) logged, ${res.total_affected_rows ?? 0} row(s) affected (${res.duration_ms} ms).`;
      } else {
        banner.classList.add("err");
        const rulePrefix = res.error?.sql_state ? `SQLSTATE ${res.error.sql_state}: ` : "";
        banner.innerHTML = `<strong>${escapeHtml(options.triggerDemo)} BLOCKED</strong> · ${escapeHtml(rulePrefix + (res.error?.message || "Execution error"))}`;
      }
    }
  }

  if (res.ok && state.schemaReady) {
    await loadDashboard();
  }
  if (!res.ok) {
    showToast(res.error?.message || "SQL execution failed", "err");
  } else if (options.triggerDemo) {
    showToast(`${options.triggerDemo}: executed cleanly (${(res.triggers_fired || []).length} audit event(s)).`, "ok");
  }
  return res;
}

function renderCatalog(catalog) {
  state.catalog = catalog;

  // Basics of SQL Grid
  $("#basicsCatalogGrid").innerHTML = catalog.basics_queries
    .map(
      (q) => `
    <div class="basic-card">
      <div class="basic-category">${escapeHtml(q.category)}</div>
      <h4>${escapeHtml(q.title)}</h4>
      <p>${escapeHtml(q.description)}</p>
      <div class="tag-row">
        ${q.concepts.map((c) => `<span class="tag">${escapeHtml(c)}</span>`).join("")}
      </div>
      <pre class="code-block compact">${escapeHtml(q.sql)}</pre>
      <div class="btn-row">
        <button class="btn btn-primary btn-sm run-basic-sql" data-id="${escapeHtml(q.id)}" type="button">Load &amp; Run SQL</button>
      </div>
    </div>`
    )
    .join("");

  $$(".run-basic-sql").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const item = catalog.basics_queries.find((q) => q.id === btn.dataset.id);
      if (item) {
        await withButtonBusy(btn, "Running...", () => runSqlConsole(item.sql, true));
      }
    });
  });

  // Triggers Where-Used Matrix
  const matrixRows = catalog.triggers.map((t) => ({
    Trigger: t.name,
    Timing_Event: `${t.timing} ${t.event}`,
    Table: t.table,
    Where_Used: t.where_used.join(" | "),
  }));
  $("#triggersWhereMatrix").innerHTML = renderDataTable(matrixRows);

  // Trigger Spec Cards
  $("#triggersCardsContainer").innerHTML = catalog.triggers
    .map(
      (t) => `
    <div class="spec-card">
      <div class="spec-card-head">
        <h4>${escapeHtml(t.name)}</h4>
        <span class="badge badge-info">${escapeHtml(t.timing)} ${escapeHtml(t.event)} ON ${escapeHtml(t.table)}</span>
      </div>
      <p class="muted">${escapeHtml(t.purpose)}</p>
      <div>
        <strong style="font-size:12px;">Where It Is Used:</strong>
        <ul class="where-list">
          ${t.where_used.map((w) => `<li>${escapeHtml(w)}</li>`).join("")}
        </ul>
      </div>
      <div class="btn-row">
        ${
          t.test_pass_sql
            ? `<button class="btn btn-primary btn-sm trg-test-pass" data-name="${escapeHtml(t.name)}" type="button">Test Valid Trigger Path</button>`
            : ""
        }
        ${
          t.test_fail_sql
            ? `<button class="btn btn-danger-outline btn-sm trg-test-fail" data-name="${escapeHtml(t.name)}" type="button">Test Trigger Block (45000)</button>`
            : ""
        }
      </div>
      <details class="ddl-details">
        <summary>View MySQL Trigger DDL (02_triggers.sql)</summary>
        <pre class="code-block">${escapeHtml(t.sql_definition)}</pre>
      </details>
    </div>`
    )
    .join("");

  $$(".trg-test-pass").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const t = catalog.triggers.find((x) => x.name === btn.dataset.name);
      if (t?.test_pass_sql) {
        await withButtonBusy(btn, "Running...", () =>
          runSqlConsole(t.test_pass_sql, false, { triggerDemo: t.name })
        );
      }
    });
  });
  $$(".trg-test-fail").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const t = catalog.triggers.find((x) => x.name === btn.dataset.name);
      if (t?.test_fail_sql) {
        await withButtonBusy(btn, "Testing...", () =>
          runSqlConsole(t.test_fail_sql, false, { triggerDemo: t.name })
        );
      }
    });
  });

  // Procedure Spec Cards
  $("#proceduresCardsContainer").innerHTML = catalog.procedures
    .map(
      (p) => `
    <div class="spec-card">
      <div class="spec-card-head">
        <h4>${escapeHtml(p.name)}</h4>
        <span class="badge badge-ok">PROCEDURE</span>
      </div>
      <div style="font-size:12px;"><code>${escapeHtml(p.signature)}</code></div>
      <p class="muted">${escapeHtml(p.purpose)}</p>
      <div>
        <strong style="font-size:12px;">Where It Is Used:</strong>
        <ul class="where-list">
          ${p.where_used.map((w) => `<li>${escapeHtml(w)}</li>`).join("")}
        </ul>
      </div>
      <div class="tag-row">
        ${
          p.triggers_activated.length > 0
            ? p.triggers_activated.map((tr) => `<span class="tag">Fires: ${escapeHtml(tr)}</span>`).join("")
            : `<span class="tag">Read-Only Analytics (No Triggers)</span>`
        }
      </div>
      <div class="btn-row">
        <button class="btn btn-secondary btn-sm proc-load-call" data-name="${escapeHtml(p.name)}" type="button">Load CALL in SQL Console</button>
      </div>
      <details class="ddl-details">
        <summary>View MySQL Stored Procedure DDL (03_procedures.sql)</summary>
        <pre class="code-block">${escapeHtml(p.sql_definition)}</pre>
      </details>
    </div>`
    )
    .join("");

  $$(".proc-load-call").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const p = catalog.procedures.find((x) => x.name === btn.dataset.name);
      if (p?.sample_call) {
        await withButtonBusy(btn, "Running...", () => runSqlConsole(p.sample_call, true));
      }
    });
  });

  $("#schemaSqlViewer").textContent = catalog.schema_sql || "";
  $("#viewsSqlViewer").textContent = catalog.views_sql || "";
}

function populateSelects(dash) {
  const acctOptions = (dash.accounts || [])
    .map(
      (a) =>
        `<option value="${a.account_id}">${escapeHtml(a.account_no)} · ${escapeHtml(a.customer_name)} (${escapeHtml(a.acct_status)} · ${formatMoney(a.balance)})</option>`
    )
    .join("");

  $("#txAccountSelect").innerHTML = acctOptions;
  $("#xferFromSelect").innerHTML = acctOptions;
  $("#xferToSelect").innerHTML = acctOptions;
  $("#stmtAccountSelect").innerHTML = acctOptions;

  // Pick different defaults for From & To accounts when possible
  if (dash.accounts && dash.accounts.length >= 3) {
    $("#xferFromSelect").selectedIndex = 0;
    $("#xferToSelect").selectedIndex = 2;
  }

  $("#openCustSelect").innerHTML = (dash.customers || [])
    .map((c) => `<option value="${c.customer_id}">#${c.customer_id} · ${escapeHtml(c.full_name)} (${c.account_count} accts)</option>`)
    .join("");

  $("#openBranchSelect").innerHTML = (dash.branches || [])
    .map((b) => `<option value="${b.branch_id}">${escapeHtml(b.branch_code)} · ${escapeHtml(b.branch_name)}</option>`)
    .join("");
}

function renderDashboard(dash) {
  state.dashboard = dash;
  populateSelects(dash);

  const s = dash.summary;
  $("#kpiGrid").innerHTML = [
    { label: "Total Bank Deposits", value: formatMoney(s.total_deposits) },
    { label: "Accounts (Active / Frozen)", value: `${s.total_accounts} (${s.active_accounts} / ${s.frozen_accounts})` },
    { label: "Customers", value: s.total_customers },
    { label: "Trigger Audit Events", value: s.audit_events },
    { label: "Open Fraud Alerts", value: s.open_alerts },
  ]
    .map(
      (k) => `
    <div class="kpi-card">
      <div class="kpi-label">${escapeHtml(k.label)}</div>
      <div class="kpi-value">${escapeHtml(k.value)}</div>
    </div>`
    )
    .join("");

  $("#accountsTableWrap").innerHTML = renderDataTable(dash.accounts, {
    columns: [
      "account_id",
      "account_no",
      "customer_name",
      "branch_code",
      "account_type",
      "acct_status",
      "balance",
      "min_balance",
      "withdrawable_amount",
      "balance_tier",
    ],
    extraHeader: "Status Action (UPDATE Trigger)",
    extraCell: (row) => {
      const buttons = [];
      if (row.acct_status !== "ACTIVE") {
        buttons.push(`<button class="btn btn-primary btn-sm acct-status-btn" data-id="${row.account_id}" data-status="ACTIVE" type="button">Activate</button>`);
      }
      if (row.acct_status !== "FROZEN") {
        buttons.push(`<button class="btn btn-secondary btn-sm acct-status-btn" data-id="${row.account_id}" data-status="FROZEN" type="button">Freeze</button>`);
      }
      if (row.acct_status !== "CLOSED") {
        buttons.push(`<button class="btn btn-danger-outline btn-sm acct-status-btn" data-id="${row.account_id}" data-status="CLOSED" type="button">Close</button>`);
      }
      return `<div class="btn-row">${buttons.join("")}</div>`;
    },
  });

  $$(".acct-status-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await withButtonBusy(btn, "...", async () => {
        try {
          const res = await apiJson(`/api/accounts/${btn.dataset.id}/status`, {
            method: "POST",
            body: JSON.stringify({ acct_status: btn.dataset.status }),
          });
          updateTelemetry(res);
          await loadDashboard();
          if (res.ok) {
            showToast(`Account #${btn.dataset.id} updated to ${btn.dataset.status}.`, "ok");
          } else {
            showToast(res.error?.message || "Account update blocked by trigger.", "err");
          }
        } catch (err) {
          reportActionError(err, "Update Account Status");
        }
      });
    });
  });

  $("#customersTableWrap").innerHTML = renderDataTable(dash.customers, {
    columns: ["customer_id", "full_name", "city", "kyc_status", "risk_tier", "account_count"],
    extraHeader: "DELETE Trigger Test",
    extraCell: (row) =>
      `<button class="btn btn-danger-outline btn-sm cust-del-btn" data-id="${row.customer_id}" type="button">Delete</button>`,
  });

  $$(".cust-del-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await withButtonBusy(btn, "...", async () => {
        try {
          const res = await apiJson(`/api/customers/${btn.dataset.id}`, {
            method: "DELETE",
          });
          updateTelemetry(res);
          await loadDashboard();
          if (res.ok) {
            showToast(`Customer #${btn.dataset.id} deleted.`, "ok");
          } else {
            showToast(res.error?.message || "Customer deletion blocked by trigger.", "err");
          }
        } catch (err) {
          reportActionError(err, "Delete Customer");
        }
      });
    });
  });

  $("#branchesTableWrap").innerHTML = renderDataTable(dash.branches, {
    columns: ["branch_code", "branch_name", "city", "total_accounts", "active_accounts", "total_deposits", "avg_balance"],
  });

  $("#transactionsTableWrap").innerHTML = renderDataTable(dash.transactions, {
    columns: ["tx_id", "tx_ref", "account_no", "customer_name", "tx_type", "amount", "balance_after", "counterparty_account_no", "description", "created_at"],
  });

  $("#auditLogTableWrap").innerHTML = renderDataTable(dash.audit_log, {
    columns: ["audit_id", "trigger_name", "action_type", "table_name", "record_id", "event_summary", "old_value", "new_value", "created_at"],
  });

  $("#fraudAlertsTableWrap").innerHTML = renderDataTable(dash.fraud_alerts, {
    columns: ["alert_id", "account_no", "tx_id", "alert_type", "severity", "amount", "alert_status", "trigger_name", "created_at"],
    extraHeader: "Alert Action",
    extraCell: (row) => {
      const buttons = [];
      if (row.alert_status !== "REVIEWED") {
        buttons.push(`<button class="btn btn-primary btn-sm alert-status-btn" data-id="${row.alert_id}" data-status="REVIEWED" type="button">Review</button>`);
      }
      if (row.alert_status !== "DISMISSED") {
        buttons.push(`<button class="btn btn-ghost btn-sm alert-status-btn" data-id="${row.alert_id}" data-status="DISMISSED" type="button">Dismiss</button>`);
      }
      if (row.alert_status !== "OPEN") {
        buttons.push(`<button class="btn btn-secondary btn-sm alert-status-btn" data-id="${row.alert_id}" data-status="OPEN" type="button">Reopen</button>`);
      }
      return `<div class="btn-row">${buttons.join("")}</div>`;
    },
  });

  $$(".alert-status-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await withButtonBusy(btn, "...", async () => {
        try {
          const res = await apiJson(`/api/fraud-alerts/${btn.dataset.id}/status`, {
            method: "POST",
            body: JSON.stringify({ alert_status: btn.dataset.status }),
          });
          updateTelemetry(res);
          await loadDashboard();
          if (res.ok) {
            showToast(`Alert #${btn.dataset.id} marked ${btn.dataset.status}.`, "ok");
          } else {
            showToast(res.error?.message || "Failed to update alert status.", "err");
          }
        } catch (err) {
          reportActionError(err, "Update Fraud Alert");
        }
      });
    });
  });
}

async function loadDashboard() {
  if (!state.connected || !state.schemaReady) return;
  try {
    const dash = await apiJson("/api/dashboard");
    renderDashboard(dash);
  } catch (err) {
    console.error("Dashboard load error:", err);
  }
}

async function loadCatalog() {
  try {
    const catalog = await apiJson("/api/catalog");
    renderCatalog(catalog);
  } catch (err) {
    console.error("Failed to load SQL catalog:", err);
  }
}

async function refreshStatus({ promptIfDisconnected = false } = {}) {
  let st;
  try {
    st = await apiJson("/api/status");
  } catch (err) {
    showToast(`Status check failed: ${err.message}`, "err");
    return null;
  }
  state.connected = Boolean(st.connected);
  state.schemaReady = Boolean(st.schema_ready);
  state.database = st.database || st.config?.database || "ledger_db";
  state.hasPassword = Boolean(st.config?.has_password);

  if (st.config) {
    $("#connHost").value = st.config.host || "127.0.0.1";
    $("#connPort").value = st.config.port || 3306;
    $("#connUser").value = st.config.user || "root";
    $("#connDatabase").value = st.config.database || "ledger_db";
  }

  const savedRow = $("#savedPasswordRow");
  const useSavedChk = $("#connUseSavedPassword");
  const pwdInput = $("#connPassword");
  if (savedRow && useSavedChk && pwdInput) {
    if (state.hasPassword) {
      savedRow.classList.remove("hidden");
      useSavedChk.checked = true;
      pwdInput.placeholder = "Saved password active (re-enter to change)";
    } else {
      savedRow.classList.add("hidden");
      useSavedChk.checked = false;
      pwdInput.placeholder = "Enter your local MySQL 8.4 password";
    }
  }

  const connPill = $("#connStatusPill");
  const schemaPill = $("#schemaStatusPill");
  const banner = $("#setupBanner");

  if (!st.connected) {
    connPill.className = "status-pill disconnected";
    connPill.textContent = "MySQL Disconnected";
    schemaPill.className = "status-pill neutral";
    schemaPill.textContent = "Schema: Not Connected";
    banner.classList.remove("hidden");
    $("#setupBannerTitle").textContent = "Connect to your local MySQL 8.4 server";
    $("#setupBannerDesc").textContent = st.error?.message
      ? `MySQL needs credentials (${st.error.message}). Click Connect MySQL 8.4 to configure.`
      : `Enter your MySQL credentials to initialize ${state.database}.`;
    $("#btnBannerConnect").classList.remove("hidden");
    $("#btnBannerInit").classList.add("hidden");
    if (promptIfDisconnected) {
      $("#connectModal").classList.remove("hidden");
    }
    return st;
  }

  connPill.className = "status-pill connected";
  connPill.textContent = `MySQL ${st.mysql_version} · ${st.database}`;

  const c = st.counts || {};
  if (st.schema_ready) {
    schemaPill.className = "status-pill connected";
    schemaPill.textContent = `${c.tables} Tables · ${c.views} Views · ${c.triggers} Triggers · ${c.procedures} Procs`;
    banner.classList.add("hidden");
    await loadDashboard();
  } else {
    schemaPill.className = "status-pill warning";
    schemaPill.textContent = "Schema Not Initialized";
    banner.classList.remove("hidden");
    $("#setupBannerTitle").textContent = `Connected to MySQL ${st.mysql_version}, ready to build ${st.database}`;
    $("#setupBannerDesc").textContent = `Click Create & Seed ${st.database} to execute 01_schema.sql .. 05_seed_data.sql.`;
    $("#btnBannerInit").textContent = `Create & Seed ${st.database}`;
    $("#btnBannerConnect").classList.add("hidden");
    $("#btnBannerInit").classList.remove("hidden");
  }
  return st;
}

async function handleInitDb() {
  if (!state.connected) {
    $("#connectModalError").classList.add("hidden");
    $("#connectModal").classList.remove("hidden");
    return;
  }
  const confirmed = window.confirm(
    `Reset ${state.database || "ledger_db"}? This drops and recreates the ledger tables, ` +
      "deleting existing customers, accounts, transactions, audit logs, and fraud alerts " +
      "in that database before reseeding demo data."
  );
  if (!confirmed) return;
  const btns = [$("#btnInitDb"), $("#btnBannerInit")];
  const prevLabels = btns.map((b) => b.textContent);
  btns.forEach((b) => {
    b.disabled = true;
    b.textContent = "Initializing...";
  });
  try {
    const res = await apiJson("/api/init-db", {
      method: "POST",
      body: JSON.stringify({ confirm_reset: true }),
    });
    $("#statementResultCard")?.classList.add("hidden");
    $("#triggerDemoBanner")?.classList.add("hidden");
    await refreshStatus();
    await loadCatalog();
    updateTelemetry({
      ok: true,
      executed_sql: res.steps.map((s) => `-- ${s.file}: ${s.statements} statements (${s.duration_ms} ms)`).join("\n"),
      duration_ms: res.total_duration_ms,
      procedure_name: "Database Initializer",
      triggers_fired: [],
      alerts_triggered: [],
    });
    // Populate SQL Console result grid with live triggers without overwriting initializer telemetry
    const dbName = state.database || "ledger_db";
    const trigRes = await apiJson("/api/sql/execute", {
      method: "POST",
      body: JSON.stringify({ sql: `SHOW TRIGGERS FROM ${dbName};`, read_only: true }),
    }).catch(() => null);
    if (trigRes && trigRes.ok && trigRes.statements?.[0]?.result_sets?.[0]) {
      const rset = trigRes.statements[0].result_sets[0];
      $("#consoleResultMeta").textContent = `Database ${dbName} initialized in ${res.total_duration_ms} ms · ${rset.row_count} active MySQL triggers verified.`;
      $("#consoleResultsContainer").innerHTML = `
        <div>
          <div class="muted" style="margin-bottom:6px;">Active Triggers in ${escapeHtml(dbName)} (${rset.row_count} rows)</div>
          ${renderDataTable(rset.rows, { columns: rset.columns })}
        </div>`;
    }
    showToast(`Database ${dbName} initialized & seeded (${res.total_duration_ms} ms).`, "ok");
  } catch (err) {
    updateTelemetry({
      ok: false,
      executed_sql: "-- Database initialization failed",
      duration_ms: 0,
      procedure_name: "Database Initializer",
      error: { message: err.message },
      triggers_fired: [],
      alerts_triggered: [],
    });
    showToast(`Initialization failed: ${err.message}`, "err");
  } finally {
    btns.forEach((b, i) => {
      b.disabled = false;
      b.textContent = prevLabels[i];
    });
  }
}

function wireEvents() {
  // Tabs
  $$(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  // SQL Console
  $("#btnRunSql").addEventListener("click", () =>
    withButtonBusy($("#btnRunSql"), "Running...", () => runSqlConsole($("#sqlEditor").value, false))
  );
  $("#btnClearSql").addEventListener("click", () => {
    $("#sqlEditor").value = "";
    $("#sqlEditor").focus();
  });
  $("#sqlEditor").addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      withButtonBusy($("#btnRunSql"), "Running...", () => runSqlConsole($("#sqlEditor").value, false));
    }
  });
  $$(".chip-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const sql = btn.dataset.dbSql ? resolveDbSql(btn.dataset.sql) : btn.dataset.sql;
      runSqlConsole(sql, true);
    });
  });

  // Telemetry copy / console link
  $("#btnCopyLastSql").addEventListener("click", () => {
    copyToClipboard(state.lastExecutedSql, $("#btnCopyLastSql"), "Copy");
  });
  $("#btnSendToConsole").addEventListener("click", () => {
    if (!state.lastExecutedSql) {
      showToast("Execute a query first to send its SQL to the console.", "info");
      return;
    }
    $("#sqlEditor").value = state.lastExecutedSql;
    switchTab("sql-lab");
    $("#sqlEditor").focus();
  });
  $("#btnCopySchema").addEventListener("click", () => {
    copyToClipboard($("#schemaSqlViewer").textContent || "", $("#btnCopySchema"), "Copy SQL");
  });
  $("#btnCopyViews").addEventListener("click", () => {
    copyToClipboard($("#viewsSqlViewer").textContent || "", $("#btnCopyViews"), "Copy SQL");
  });

  // Refresh buttons
  $$(".refresh-dash-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await withButtonBusy(btn, "Refreshing...", async () => {
        if (!state.connected || !state.schemaReady) {
          await refreshStatus();
          showToast("Connect and initialize database to view live tables.", "info");
          return;
        }
        await loadDashboard();
        showToast("Dashboard refreshed.", "ok");
      });
    });
  });

  // Modal open/close
  const openModal = () => {
    $("#connectModalError").classList.add("hidden");
    $("#connectModal").classList.remove("hidden");
  };
  const closeModal = () => $("#connectModal").classList.add("hidden");

  $("#btnOpenConnectModal").addEventListener("click", openModal);
  $("#btnBannerConnect").addEventListener("click", openModal);
  $("#btnCloseModal").addEventListener("click", closeModal);
  $("#connectModal").addEventListener("click", (e) => {
    if (e.target === $("#connectModal")) closeModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$("#connectModal").classList.contains("hidden")) {
      closeModal();
    }
  });
  $("#connPassword").addEventListener("input", () => {
    if ($("#connPassword").value.length > 0 && $("#connUseSavedPassword")) {
      $("#connUseSavedPassword").checked = false;
    }
  });

  $("#formConnect").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = $("#connectModalError");
    errEl.classList.add("hidden");
    const submitBtn = $("#connSubmitBtn");
    const typedPassword = $("#connPassword").value;
    const useSaved = Boolean($("#connUseSavedPassword")?.checked && typedPassword === "" && state.hasPassword);
    const body = {
      host: $("#connHost").value.trim(),
      port: Number($("#connPort").value),
      user: $("#connUser").value.trim(),
      password: typedPassword,
      database: $("#connDatabase").value.trim() || "ledger_db",
      save_env: $("#connSaveEnv").checked,
      use_saved_password: useSaved,
    };
    await withButtonBusy(submitBtn, "Connecting...", async () => {
      try {
        const res = await apiJson("/api/connect", {
          method: "POST",
          body: JSON.stringify(body),
        });
        state.connected = Boolean(res.connected);
        state.schemaReady = Boolean(res.schema_ready);
        state.database = res.database || body.database;
        state.hasPassword = Boolean(res.config?.has_password);
        $("#connPassword").value = "";
        closeModal();
        showToast(`Connected to MySQL ${res.mysql_version} (${state.database}).`, "ok");
        if (!res.schema_ready && $("#connAutoInit").checked) {
          await handleInitDb();
        } else {
          await refreshStatus();
          await loadCatalog();
        }
      } catch (err) {
        errEl.textContent = err.message;
        errEl.classList.remove("hidden");
      }
    });
  });

  $("#btnInitDb").addEventListener("click", handleInitDb);
  $("#btnBannerInit").addEventListener("click", handleInitDb);

  // Procedure Forms
  $("#formTx").addEventListener("submit", async (e) => {
    e.preventDefault();
    const submitBtn = e.target.querySelector('button[type="submit"]');
    const fd = new FormData(e.target);
    await withButtonBusy(submitBtn, "Executing...", async () => {
      try {
        const res = await apiJson("/api/procedures/tx", {
          method: "POST",
          body: JSON.stringify({
            account_id: Number(fd.get("account_id")),
            tx_type: fd.get("tx_type"),
            amount: Number(fd.get("amount")),
            description: String(fd.get("description") || ""),
          }),
        });
        updateTelemetry(res);
        await loadDashboard();
        showToast(
          res.ok ? `Transaction committed (tx_id #${res.out_params?.tx_id ?? ""}).` : res.error?.message || "Transaction rejected.",
          res.ok ? "ok" : "err"
        );
      } catch (err) {
        reportActionError(err, "sp_deposit_or_withdraw");
      }
    });
  });

  $("#formTransfer").addEventListener("submit", async (e) => {
    e.preventDefault();
    const submitBtn = e.target.querySelector('button[type="submit"]');
    const fd = new FormData(e.target);
    await withButtonBusy(submitBtn, "Transferring...", async () => {
      try {
        const res = await apiJson("/api/procedures/transfer", {
          method: "POST",
          body: JSON.stringify({
            from_account_id: Number(fd.get("from_account_id")),
            to_account_id: Number(fd.get("to_account_id")),
            amount: Number(fd.get("amount")),
            note: String(fd.get("note") || ""),
          }),
        });
        updateTelemetry(res);
        await loadDashboard();
        showToast(
          res.ok ? (res.out_params?.status_msg || "Transfer committed.") : res.error?.message || "Transfer rolled back.",
          res.ok ? "ok" : "err"
        );
      } catch (err) {
        reportActionError(err, "sp_transfer_funds");
      }
    });
  });

  $("#btnDemoRollback").addEventListener("click", async () => {
    const btn = $("#btnDemoRollback");
    const accounts = state.dashboard?.accounts || [];
    const frozenDst = accounts.find((a) => a.acct_status === "FROZEN");
    const activeSrc =
      accounts.find((a) => a.acct_status === "ACTIVE" && Number(a.balance) > 5000 && (!frozenDst || a.account_id !== frozenDst.account_id)) ||
      accounts.find((a) => a.acct_status === "ACTIVE" && (!frozenDst || a.account_id !== frozenDst.account_id));
    const fallbackDst = accounts.find((a) => activeSrc && a.account_id !== activeSrc.account_id);

    const fromId = activeSrc ? activeSrc.account_id : 1;
    const toId = frozenDst ? frozenDst.account_id : fallbackDst ? fallbackDst.account_id : 5;
    const demoAmount = frozenDst ? 2500 : 99999999.0;
    const demoNote = frozenDst
      ? "ACID rollback demo: FROZEN destination blocks leg 2"
      : "ACID rollback demo: insufficient funds triggers SQLSTATE 45000 rollback";

    await withButtonBusy(btn, "Rolling Back...", async () => {
      try {
        const res = await apiJson("/api/procedures/transfer", {
          method: "POST",
          body: JSON.stringify({
            from_account_id: fromId,
            to_account_id: toId,
            amount: demoAmount,
            note: demoNote,
          }),
        });
        updateTelemetry(res);
        await loadDashboard();
        if (res.ok) {
          showToast("Transfer succeeded unexpectedly.", "info");
        } else if (res.error?.blocked_by_trigger_or_proc) {
          showToast("ACID Rollback verified: EXIT HANDLER rolled back cleanly.", "ok");
        } else {
          showToast(res.error?.message || "Rollback demo could not run.", "err");
        }
      } catch (err) {
        reportActionError(err, "ACID Rollback Demo");
      }
    });
  });

  $("#formOpenAccount").addEventListener("submit", async (e) => {
    e.preventDefault();
    const submitBtn = e.target.querySelector('button[type="submit"]');
    const fd = new FormData(e.target);
    await withButtonBusy(submitBtn, "Opening...", async () => {
      try {
        const res = await apiJson("/api/procedures/open-account", {
          method: "POST",
          body: JSON.stringify({
            customer_id: Number(fd.get("customer_id")),
            branch_id: Number(fd.get("branch_id")),
            account_type: fd.get("account_type"),
            initial_deposit: Number(fd.get("initial_deposit")),
          }),
        });
        updateTelemetry(res);
        await loadDashboard();
        showToast(
          res.ok ? (res.out_params?.status_msg || "Account opened.") : res.error?.message || "Failed to open account.",
          res.ok ? "ok" : "err"
        );
      } catch (err) {
        reportActionError(err, "sp_open_account");
      }
    });
  });

  $("#formInterest").addEventListener("submit", async (e) => {
    e.preventDefault();
    const submitBtn = e.target.querySelector('button[type="submit"]');
    const fd = new FormData(e.target);
    await withButtonBusy(submitBtn, "Crediting...", async () => {
      try {
        const res = await apiJson("/api/procedures/interest", {
          method: "POST",
          body: JSON.stringify({
            bonus_rate: Number(fd.get("bonus_rate")),
          }),
        });
        updateTelemetry(res);
        await loadDashboard();
        showToast(
          res.ok
            ? `Credited ${res.out_params?.accounts_credited ?? 0} account(s) (${formatMoney(res.out_params?.total_interest ?? 0)}).`
            : res.error?.message || "Interest run failed.",
          res.ok ? "ok" : "err"
        );
      } catch (err) {
        reportActionError(err, "sp_apply_monthly_interest");
      }
    });
  });

  $("#formStatement").addEventListener("submit", async (e) => {
    e.preventDefault();
    const submitBtn = e.target.querySelector('button[type="submit"]');
    const fd = new FormData(e.target);
    await withButtonBusy(submitBtn, "Loading...", async () => {
      try {
        const res = await apiJson("/api/procedures/statement", {
          method: "POST",
          body: JSON.stringify({
            account_id: Number(fd.get("account_id")),
            limit: 25,
          }),
        });
        updateTelemetry(res);
        const card = $("#statementResultCard");
        const wrap = $("#statementResultWrap");
        card.classList.remove("hidden");
        if (res.ok && res.result_sets && res.result_sets.length > 0) {
          wrap.innerHTML = res.result_sets
            .map(
              (rs, idx) => `
            <div style="margin-bottom:14px;">
              <div class="muted" style="margin-bottom:6px;">${idx === 0 ? "Result Set 1: Account Profile (JOIN)" : "Result Set 2: Transaction History & Running Net Flow (Window Function)"}</div>
              ${renderDataTable(rs.rows, { columns: rs.columns })}
            </div>`
            )
            .join("");
          showToast("Account statement loaded.", "ok");
        } else {
          wrap.innerHTML = `<div class="telemetry-error">${escapeHtml(res.error?.message || "No statement rows returned.")}</div>`;
          if (!res.ok) showToast(res.error?.message || "Failed to fetch statement.", "err");
        }
      } catch (err) {
        reportActionError(err, "sp_get_account_statement");
      }
    });
  });

  $("#formCreateCustomer").addEventListener("submit", async (e) => {
    e.preventDefault();
    const submitBtn = e.target.querySelector('button[type="submit"]');
    const fd = new FormData(e.target);
    await withButtonBusy(submitBtn, "Saving...", async () => {
      try {
        const res = await apiJson("/api/customers", {
          method: "POST",
          body: JSON.stringify({
            full_name: String(fd.get("full_name")).trim(),
            email: String(fd.get("email")).trim(),
            phone: String(fd.get("phone")).trim(),
            city: String(fd.get("city")).trim(),
          }),
        });
        updateTelemetry(res);
        if (res.ok) {
          e.target.reset();
          showToast("Customer inserted.", "ok");
        } else {
          showToast(res.error?.message || "Failed to insert customer.", "err");
        }
        await loadDashboard();
      } catch (err) {
        reportActionError(err, "INSERT Customer");
      }
    });
  });
}

async function init() {
  wireEvents();
  await loadCatalog();
  await refreshStatus({ promptIfDisconnected: true });
}

document.addEventListener("DOMContentLoaded", init);
