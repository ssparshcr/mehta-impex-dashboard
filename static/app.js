(() => {
  let DATA = null;
  let CURRENT_USER = null;
  let CURRENT_MODE = "smart";
  let ACTIVE_CATEGORY = "ALL";
  let ACTIVE_VIEW = "all";
  let PINNED_SR = null;
  let EDITING_SR = null;
  let PARSED_TALLY_DATA = null;
  let PARSED_TALLY_FILE = null;
  let EFFECTIVE_KIND = "combined";
  let UPLOADS_LIST = [];

  const USER_CATEGORIES = ["Clear", "Mirror", "Figured", "Reflective", "Tinted", "Deco"];

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmt = (n, d = 0) => Number(n || 0).toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
  const fmtSigned = (n) => {
    const v = Number(n || 0);
    const s = Math.abs(v).toLocaleString("en-IN", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
    return v > 0.05 ? `+${s}` : v < -0.05 ? `-${s}` : "0.0";
  };

  function canPerm(perm) {
    if (!CURRENT_USER) return false;
    const p = CURRENT_USER.permissions || {};
    return !!p.is_admin || !!p[perm];
  }

  window.MI_SHARED = { showToast, esc, canPerm };

  function applyPermissions() {
    const isAdmin = canPerm("is_admin");
    const canUpload = canPerm("can_upload");
    const canEdit = canPerm("can_edit_items");
    const canExport = canPerm("can_export");
    const canDelete = canPerm("can_delete_items");

    $("btnUploadTally").hidden = !(canUpload || canEdit);
    $("btnExportExcel").hidden = !canExport;
    $("btnExportStockPdf").hidden = !canExport;
    $("btnExportPdf").hidden = !canExport;
    $("btnAdminPortal").hidden = !isAdmin;
    $("btnDeleteItem").hidden = !canDelete;

    if (CURRENT_USER) {
      const roleLbl = isAdmin ? "Admin" : "View & Upload";
      $("userBadge").textContent = `${CURRENT_USER.username} (${roleLbl})`;
    }
    window.MI_CRM?.refreshPermissions?.();
  }

  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(el._t);
    el._t = setTimeout(() => { el.hidden = true; }, 3200);
  }

  // Light / Dark Mode
  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("mi_theme", theme);
    $("btnThemeToggle").textContent = theme === "dark" ? "☀️ Light" : "🌙 Dark";
  }
  applyTheme(localStorage.getItem("mi_theme") || "light");

  $("btnThemeToggle").addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme") || "light";
    applyTheme(cur === "dark" ? "light" : "dark");
  });

  async function bootSession() {
    const res = await fetch("/api/auth/me");
    const json = await res.json();
    if (!json.authenticated) {
      CURRENT_USER = null;
      $("appShell").hidden = true;
      $("loginScreen").hidden = false;
      return;
    }
    CURRENT_USER = json.user;
    $("loginScreen").hidden = true;
    $("appShell").hidden = false;
    applyPermissions();
    await fetchDashboard();
    window.MI_CRM?.onAuthenticated?.();
  }

  $("loginForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("loginError").hidden = true;
    const res = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username: $("loginUsername").value.trim(),
        password: $("loginPassword").value
      })
    });
    const json = await res.json();
    if (!res.ok) {
      $("loginError").textContent = json.error || "Invalid username or password";
      $("loginError").hidden = false;
      return;
    }
    CURRENT_USER = json.user;
    $("loginPassword").value = "";
    $("loginScreen").hidden = true;
    $("appShell").hidden = false;
    applyPermissions();
    await fetchDashboard();
    window.MI_CRM?.onAuthenticated?.();
  });

  $("btnLogout").addEventListener("click", async () => {
    await fetch("/api/auth/logout", { method: "POST" });
    CURRENT_USER = null;
    DATA = null;
    window.MI_CRM?.onLoggedOut?.();
    $("appShell").hidden = true;
    $("loginScreen").hidden = false;
  });

  async function fetchDashboard() {
    const res = await fetch(`/api/dashboard?mode=${encodeURIComponent(CURRENT_MODE)}`);
    if (res.status === 401) {
      $("appShell").hidden = true;
      $("loginScreen").hidden = false;
      return;
    }
    DATA = await res.json();
    if (DATA.current_user) {
      CURRENT_USER = DATA.current_user;
      applyPermissions();
    }
    renderAll();
  }

  function renderAll() {
    if (!DATA) return;
    const k = DATA.kpis;
    const outwardTill = DATA.outward_updated_till || (DATA.periods?.length ? DATA.periods[DATA.periods.length - 1].label : "Latest");
    const stockSubtitle = `Current Stock: ${DATA.stock_as_of || "Latest"} • Inward/Outward till: ${outwardTill} (${DATA.periods.length} Periods, ${DATA.total_equiv_months} mo) • ${k.total_skus} SKUs • ${k.multi_size_family_count || 0} Multi-Size Families`;
    $("metaSubtitle").dataset.stockSubtitle = stockSubtitle;
    if (!$("stockWorkspace").hidden) {
      $("metaSubtitle").textContent = stockSubtitle;
    }
    $("badgeUploads").textContent = DATA.uploads_count ?? UPLOADS_LIST.length ?? 0;

    const needRefillCount = k.critical_count + k.reorder_count + k.out_of_stock_count;
    const deadStagCount = k.dead_count + k.stagnant_count;
    const classACount = DATA.items.filter((x) => x.abc_class === "A").length;

    $("countGrid").innerHTML = `
      <div class="count-card" onclick="window.__setView('all')">
        <div class="count-label">Total Stock (${esc(DATA.stock_as_of || "Latest")})</div>
        <div class="count-val">${k.active_skus} <span style="font-size:12px;color:var(--muted)">/ ${k.total_skus}</span></div>
        <div class="count-sub">${fmt(k.total_current_stock)} total sheets on hand</div>
      </div>
      <div class="count-card danger" onclick="window.__setView('refill')">
        <div class="count-label">Need Refill (1.5M)</div>
        <div class="count-val">${needRefillCount} <span style="font-size:12px;color:var(--muted)">items</span></div>
        <div class="count-sub">Order <b>${fmt(k.total_refill_units_1_5m)}</b> sheets total</div>
      </div>
      <div class="count-card amber" onclick="window.__setView('refill')">
        <div class="count-label">Critical (&lt;15 Days)</div>
        <div class="count-val">${k.critical_count + k.out_of_stock_count} <span style="font-size:12px;color:var(--muted)">items</span></div>
        <div class="count-sub">${fmt(k.total_refill_units_15d)} urgent sheets needed</div>
      </div>
      <div class="count-card purple" onclick="window.__setView('stagnant')">
        <div class="count-label">Dead &amp; Stagnant</div>
        <div class="count-val">${deadStagCount} <span style="font-size:12px;color:var(--muted)">items</span></div>
        <div class="count-sub">${fmt(k.dead_stagnant_stock_units)} sheets idle (3M+)</div>
      </div>
      <div class="count-card green" onclick="window.__setView('fastest')">
        <div class="count-label">Fastest Moving (A)</div>
        <div class="count-val">${classACount} <span style="font-size:12px;color:var(--muted)">SKUs</span></div>
        <div class="count-sub">${fmt(k.total_outward)} outward (till ${esc(outwardTill)})</div>
      </div>
      <div class="count-card" onclick="window.__setView('families')">
        <div class="count-label">Multi-Size Families</div>
        <div class="count-val">${k.multi_size_family_count || 0} <span style="font-size:12px;color:var(--muted)">/ ${k.family_count || 0}</span></div>
        <div class="count-sub">Side-by-side size roll-up</div>
      </div>
    `;

    $("searchCatFilter").value = ACTIVE_CATEGORY;
    renderCategoryPills();
    renderPinnedItem();
    renderCurrentView();
  }

  function renderCategoryPills() {
    const hideX = $("chkHideX").checked;
    const pool = DATA.items.filter((x) => !(hideX && x.discontinued));
    const counts = { ALL: pool.length };
    for (const c of USER_CATEGORIES) counts[c] = 0;
    for (const it of pool) counts[it.category] = (counts[it.category] || 0) + 1;

    const allCats = ["ALL", ...USER_CATEGORIES, ...Object.keys(counts).filter((c) => c !== "ALL" && !USER_CATEGORIES.includes(c))];
    $("categoryPills").innerHTML = allCats.map((c) => {
      const lbl = c === "ALL" ? "All Categories" : c;
      return `<button class="cat-pill ${ACTIVE_CATEGORY === c ? "active" : ""}" data-cat="${esc(c)}">${esc(lbl)} (${counts[c] || 0})</button>`;
    }).join("");
  }

  $("categoryPills").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-cat]");
    if (btn) window.__setCat(btn.dataset.cat);
  });

  function renderPinnedItem() {
    const box = $("pinnedItemCard");
    if (!PINNED_SR) {
      box.hidden = true;
      return;
    }
    const x = DATA.items.find((i) => i.sr === PINNED_SR);
    if (!x) {
      box.hidden = true;
      return;
    }
    box.hidden = false;

    const bal15mCls = x.projected_balance_1_5m >= 0 ? "pos" : "neg";
    const bal15dCls = x.projected_balance_15d >= 0 ? "pos" : "neg";

    box.innerHTML = `
      <div class="pinned-head">
        <div>
          <div class="pinned-title">#${x.sr} — ${esc(x.name)}</div>
          <div class="item-sub">Category: <b>${esc(x.category)}</b> • Thickness: <b>${esc(x.thickness)}</b> • Size: <b>${esc(x.size)}</b> • Family: <b>${esc(x.family || "-")}</b> • Last sale: <b>${esc(x.last_sale_label)}</b></div>
        </div>
        <div style="display:flex;align-items:center;gap:8px">
          <span class="status-pill st-${x.status}">${esc(x.status_label)}</span>
          ${canPerm("can_edit_items") ? `<button class="btn btn-primary btn-sm" onclick="window.__openEditItem(${x.sr})">Edit Everything</button>` : ""}
          <button class="btn btn-outline btn-sm" onclick="window.__unpinItem()">Close</button>
        </div>
      </div>

      <div class="pinned-metrics">
        <div class="pm-box">
          <div class="pm-label">Current Stock</div>
          <div class="pm-val">
            ${canPerm("can_edit_items")
              ? `<input type="number" class="inline-edit-input" style="width:90px;font-size:16px" value="${x.current_stock}" onchange="window.__updateItem(${x.sr}, {current_stock: this.value})" />`
              : `<b>${fmt(x.current_stock)}</b>`}
          </div>
          <div class="pm-sub">As of ${esc(DATA.stock_as_of)}</div>
        </div>
        <div class="pm-box">
          <div class="pm-label">Monthly Avg Outward</div>
          <div class="pm-val">${x.avg_1m}</div>
          <div class="pm-sub">Overall: ${x.overall_1m_avg} • Recent 3M: ${x.recent_1m_avg}</div>
        </div>
        <div class="pm-box">
          <div class="pm-label">1.5-Month Avg Outward</div>
          <div class="pm-val">${x.avg_1_5m}</div>
          <div class="pm-sub">15-Day Avg: <b>${x.avg_15d}</b></div>
        </div>
        <div class="pm-box">
          <div class="pm-label">1.5M Net &amp; Required</div>
          <div class="pm-val ${bal15mCls}">${fmtSigned(x.projected_balance_1_5m)}</div>
          <div class="pm-sub">${x.refill_1_5m > 0 ? `<b class="neg">Order ${fmt(x.refill_1_5m)} sheets</b>` : `<span class="pos">Sufficient (Surplus)</span>`}</div>
        </div>
        <div class="pm-box">
          <div class="pm-label">15-Day Net &amp; Required</div>
          <div class="pm-val ${bal15dCls}">${fmtSigned(x.projected_balance_15d)}</div>
          <div class="pm-sub">${x.refill_15d > 0 ? `<b class="neg">Urgent Order ${fmt(x.refill_15d)}</b>` : `<span class="pos">Covered 15D</span>`}</div>
        </div>
        <div class="pm-box">
          <div class="pm-label">Stock Cover</div>
          <div class="pm-val">${x.days_cover >= 9000 ? "∞" : x.days_cover + "d"}</div>
          <div class="pm-sub">Total Sold: <b>${fmt(x.total_outward)}</b></div>
        </div>
      </div>

      <div class="month-strip">
        ${DATA.periods.map((p, idx) => `<div class="m-chip"><span>${esc(p.label)}</span><b>${x.series[idx] || 0}</b></div>`).join("")}
      </div>
    `;
  }

  function renderCurrentView() {
    const isFam = ACTIVE_VIEW === "families";
    const isUploads = ACTIVE_VIEW === "uploads";
    $("lblMultiSizeOnly").hidden = !isFam;
    $("lblShowMonths").hidden = isFam || isUploads;
    if (isFam) {
      renderFamiliesTable();
    } else if (isUploads) {
      renderUploadsTable();
    } else {
      renderMainTable();
    }
  }

  async function renderUploadsTable() {
    $("mainHead").innerHTML = `<tr>
      <th>Date &amp; Time</th>
      <th>Type</th>
      <th>Period / Stock Date</th>
      <th>Uploaded By</th>
      <th>File Name</th>
      <th class="num">Size</th>
      <th class="num">Rows</th>
      <th class="num">Matched</th>
      <th class="num">New SKUs</th>
      <th>Download</th>
    </tr>`;
    $("mainBody").innerHTML = `<tr><td colspan="10" style="text-align:center;padding:20px;color:var(--muted)">Loading uploaded files...</td></tr>`;
    const res = await fetch("/api/uploads");
    if (!res.ok) {
      $("mainBody").innerHTML = `<tr><td colspan="10" style="text-align:center;padding:20px;color:var(--danger)">Failed to load upload history.</td></tr>`;
      return;
    }
    const json = await res.json();
    UPLOADS_LIST = json.uploads || [];
    $("badgeUploads").textContent = UPLOADS_LIST.length;

    const q = $("globalSearch").value.trim().toLowerCase();
    const rows = UPLOADS_LIST.filter((u) => {
      if (!q) return true;
      const hay = `${u.original_filename} ${u.label} ${u.upload_type} ${u.uploaded_by} ${u.timestamp}`.toLowerCase();
      return q.split(/\s+/).every((tok) => hay.includes(tok));
    });

    $("mainBody").innerHTML = rows.length ? rows.map((u) => {
      const typeLbl =
        u.upload_type === "tally_summary" ? "Tally Summary (Both)" :
        u.upload_type === "outward" ? "Monthly Outward" :
        u.upload_type === "stock" ? "Current Stock" : "Baseline Workbook";
      const sizeKb = (Number(u.size_bytes || 0) / 1024).toFixed(1) + " KB";
      return `
        <tr>
          <td style="white-space:nowrap">${esc((u.timestamp || "").replace("T", " "))}</td>
          <td><span class="badge-pill">${esc(typeLbl)}</span></td>
          <td><b>${esc(u.label)}</b></td>
          <td>${esc(u.uploaded_by)}</td>
          <td><code>${esc(u.original_filename)}</code></td>
          <td class="num">${sizeKb}</td>
          <td class="num">${u.row_count}</td>
          <td class="num">${u.matched_count}</td>
          <td class="num">${u.added_new}</td>
          <td><a class="btn btn-outline btn-sm" href="/api/uploads/download?id=${encodeURIComponent(u.id)}" target="_blank">Open / Download</a></td>
        </tr>
      `;
    }).join("") : `<tr><td colspan="10" style="text-align:center;padding:24px;color:var(--muted)">No uploaded files recorded yet.</td></tr>`;
  }

  function renderFamiliesTable() {
    const multiOnly = $("chkMultiSizeOnly").checked;
    const q = $("globalSearch").value.trim().toLowerCase();

    $("mainHead").innerHTML = `<tr>
      <th>Family / Product Group</th>
      <th>Category</th>
      <th class="num">Sizes</th>
      <th class="num">Total Stock</th>
      <th class="num">Total Outward</th>
      <th class="num">1M Avg</th>
      <th>Fastest Size</th>
      <th class="num">Order (1.5M)</th>
      <th>All Sizes Breakdown (Fastest-Selling First — Click any size to inspect/edit)</th>
    </tr>`;

    const rows = (DATA.families || []).filter((f) => {
      if (multiOnly && f.size_count <= 1) return false;
      if (ACTIVE_CATEGORY !== "ALL" && f.category !== ACTIVE_CATEGORY) return false;
      if (q) {
        const hay = `${f.family} ${f.category} ${f.thickness} ${f.sizes.map((s) => s.name).join(" ")}`.toLowerCase();
        if (!q.split(/\s+/).every((tok) => hay.includes(tok))) return false;
      }
      return true;
    });

    $("mainBody").innerHTML = rows.length ? rows.map((f) => {
      const chips = f.sizes.map((s, idx) => {
        const isTop = idx === 0 && s.total_outward > 0;
        const netCls = s.projected_balance_1_5m >= 0 ? "pos" : "neg";
        return `
          <div class="size-chip ${isTop ? "top-size" : ""}" onclick="window.__pinItem(${s.sr})" title="Click to inspect or edit ${esc(s.name)}">
            <div class="size-chip-head">
              <span>${esc(s.size)}</span>
              <span>Stk: ${fmt(s.current_stock)}</span>
            </div>
            <div>Out: <b>${fmt(s.total_outward)}</b> • 1M: ${s.avg_1m}</div>
            <div class="item-sub">1.5M Net: <b class="${netCls}">${fmtSigned(s.projected_balance_1_5m)}</b>${s.refill_1_5m > 0 ? ` • <b class="neg">Ord ${s.refill_1_5m}</b>` : ""}</div>
          </div>
        `;
      }).join("");

      return `
        <tr>
          <td>
            <div style="font-weight:700">${esc(f.family)}</div>
            <div class="item-sub">${esc(f.thickness)}</div>
          </td>
          <td><span class="badge-pill">${esc(f.category)}</span></td>
          <td class="num"><b>${f.size_count}</b></td>
          <td class="num"><b>${fmt(f.total_stock)}</b></td>
          <td class="num"><b>${fmt(f.total_outward)}</b></td>
          <td class="num">${f.avg_1m}</td>
          <td>
            ${f.fastest_size !== "-" ? `<b style="color:var(--green)">${esc(f.fastest_size)}</b><div class="item-sub">${fmt(f.fastest_size_outward)} sold • ${fmt(f.fastest_size_stock)} stk</div>` : "-"}
          </td>
          <td class="num">${f.refill_1_5m > 0 ? `<b class="neg">${fmt(f.refill_1_5m)}</b>` : "0"}</td>
          <td><div class="size-chips-grid">${chips}</div></td>
        </tr>
      `;
    }).join("") : `<tr><td colspan="9" style="text-align:center;padding:24px;color:var(--muted)">No product families match your search/filter.</td></tr>`;
  }

  function renderMainTable() {
    const showMonths = $("chkShowMonths").checked;
    const hideX = $("chkHideX").checked;
    const canEdit = canPerm("can_edit_items");
    const q = $("globalSearch").value.trim().toLowerCase();
    const periods = DATA.periods || [];

    let head = `<tr>
      <th>SR</th>
      <th>Particulars</th>
      <th>Category</th>`;
    if (showMonths) {
      head += periods.map((p) => `<th class="num">${esc(p.label)}</th>`).join("");
    }
    head += `
      <th class="num">Current Stock (${esc(DATA.stock_as_of || "Latest")})</th>
      <th class="num">Total Out</th>
      <th class="num">1M Avg</th>
      <th class="num">1.5M Avg</th>
      <th class="num">15D Avg</th>
      <th class="num">1.5M Net (+/-)</th>
      <th class="num">Order (1.5M)</th>
      <th class="num">15D Net (+/-)</th>
      <th class="num">Order (15D)</th>
      <th class="num">Cover</th>
      <th>Status</th>
      ${canEdit ? "<th>Edit</th>" : ""}
    </tr>`;
    $("mainHead").innerHTML = head;

    let rows = DATA.items.filter((x) => {
      if (hideX && x.discontinued) return false;
      if (ACTIVE_CATEGORY !== "ALL" && x.category !== ACTIVE_CATEGORY) return false;
      if (ACTIVE_VIEW === "refill" && !["OUT_OF_STOCK", "CRITICAL_LOW", "REORDER_SOON"].includes(x.status)) return false;
      if (ACTIVE_VIEW === "stagnant" && !["DEAD_STOCK", "STAGNANT", "OVERSTOCKED"].includes(x.status)) return false;
      if (ACTIVE_VIEW === "fastest" && x.total_outward <= 0) return false;
      if (q) {
        const hay = `${x.name} ${x.category} ${x.size} ${x.thickness} ${x.brand} ${x.family || ""}`.toLowerCase();
        if (!q.split(/\s+/).every((tok) => hay.includes(tok))) return false;
      }
      return true;
    });

    if (ACTIVE_VIEW === "refill") {
      rows.sort((a, b) => a.days_cover - b.days_cover || b.refill_1_5m - a.refill_1_5m);
    } else if (ACTIVE_VIEW === "stagnant") {
      rows.sort((a, b) => b.current_stock - a.current_stock);
    } else if (ACTIVE_VIEW === "fastest") {
      rows.sort((a, b) => b.total_outward - a.total_outward);
    }

    $("mainBody").innerHTML = rows.length ? rows.map((x) => {
      const mCells = showMonths
        ? periods.map((p) => `<td class="num">${x.outward[p.id] ? fmt(x.outward[p.id]) : "<span style='color:var(--muted)'>-</span>"}</td>`).join("")
        : "";
      const catOpts = USER_CATEGORIES.map((c) => `<option value="${esc(c)}" ${c === x.category ? "selected" : ""}>${esc(c)}</option>`).join("");
      const b15mCls = x.projected_balance_1_5m >= 0 ? "pos" : "neg";
      const b15dCls = x.projected_balance_15d >= 0 ? "pos" : "neg";

      return `
        <tr>
          <td>${x.sr}</td>
          <td>
            <div class="item-title" onclick="window.__pinItem(${x.sr})">${esc(x.name)}</div>
            <div class="item-sub">${esc(x.thickness)} • ${esc(x.size)} • Last: ${esc(x.last_sale_label)}</div>
          </td>
          <td>
            ${canEdit
              ? `<select class="inline-cat-select" onchange="window.__updateItem(${x.sr}, {category: this.value})">${catOpts}</select>`
              : `<span class="badge-pill">${esc(x.category)}</span>`}
          </td>
          ${mCells}
          <td class="num">
            ${canEdit
              ? `<input type="number" class="inline-edit-input" value="${x.current_stock}" onchange="window.__updateItem(${x.sr}, {current_stock: this.value})" />`
              : `<b>${fmt(x.current_stock)}</b>`}
          </td>
          <td class="num">${fmt(x.total_outward)}</td>
          <td class="num"><b>${x.avg_1m}</b></td>
          <td class="num">${x.avg_1_5m}</td>
          <td class="num">${x.avg_15d}</td>
          <td class="num ${b15mCls}">${fmtSigned(x.projected_balance_1_5m)}</td>
          <td class="num">${x.refill_1_5m > 0 ? `<b class="neg">${fmt(x.refill_1_5m)}</b>` : "0"}</td>
          <td class="num ${b15dCls}">${fmtSigned(x.projected_balance_15d)}</td>
          <td class="num">${x.refill_15d > 0 ? `<b class="neg">${fmt(x.refill_15d)}</b>` : "0"}</td>
          <td class="num">${x.days_cover >= 9000 ? "∞" : x.days_cover + "d"}</td>
          <td><span class="status-pill st-${x.status}">${esc(x.status_label)}</span></td>
          ${canEdit ? `<td><button class="btn btn-outline btn-sm" onclick="window.__openEditItem(${x.sr})">Edit</button></td>` : ""}
        </tr>
      `;
    }).join("") : `<tr><td colspan="15" style="text-align:center;padding:24px;color:var(--muted)">No stock items match your search/filter.</td></tr>`;
  }

  // Search autocomplete + category filter in search bar
  function updateSearchDropdown() {
    const q = $("globalSearch").value.trim().toLowerCase();
    $("btnClearSearch").hidden = !q && ACTIVE_CATEGORY === "ALL";
    renderCurrentView();

    const dd = $("searchDropdown");
    if (!q || !DATA) {
      dd.hidden = true;
      return;
    }
    const hideX = $("chkHideX").checked;
    const matches = DATA.items.filter((x) => {
      if (hideX && x.discontinued) return false;
      if (ACTIVE_CATEGORY !== "ALL" && x.category !== ACTIVE_CATEGORY) return false;
      const hay = `${x.name} ${x.category} ${x.size} ${x.thickness} ${x.family || ""}`.toLowerCase();
      return q.split(/\s+/).every((tok) => hay.includes(tok));
    }).slice(0, 14);

    if (!matches.length) {
      dd.hidden = true;
      return;
    }
    dd.innerHTML = matches.map((x) => `
      <div class="search-opt" onclick="window.__pickSearch(${x.sr})">
        <div>
          <b>${esc(x.name)}</b>
          <div class="item-sub">${esc(x.category)} • ${esc(x.size)}</div>
        </div>
        <div style="text-align:right">
          <div>Stock: <b>${fmt(x.current_stock)}</b> • 1M Avg: <b>${x.avg_1m}</b></div>
          <div class="item-sub">1.5M Net: <b class="${x.projected_balance_1_5m >= 0 ? "pos" : "neg"}">${fmtSigned(x.projected_balance_1_5m)}</b>${x.refill_1_5m > 0 ? ` • Order ${x.refill_1_5m}` : ""}</div>
        </div>
      </div>
    `).join("");
    dd.hidden = false;
  }

  $("globalSearch").addEventListener("input", updateSearchDropdown);
  $("searchCatFilter").addEventListener("change", (e) => {
    window.__setCat(e.target.value);
    if ($("globalSearch").value.trim()) updateSearchDropdown();
  });

  $("btnClearSearch").addEventListener("click", () => {
    $("globalSearch").value = "";
    ACTIVE_CATEGORY = "ALL";
    $("searchCatFilter").value = "ALL";
    $("btnClearSearch").hidden = true;
    $("searchDropdown").hidden = true;
    PINNED_SR = null;
    renderCategoryPills();
    renderPinnedItem();
    renderCurrentView();
  });

  document.addEventListener("click", (e) => {
    if (!e.target.closest(".search-input-wrap")) $("searchDropdown").hidden = true;
  });

  window.__pickSearch = (sr) => {
    PINNED_SR = sr;
    $("searchDropdown").hidden = true;
    renderPinnedItem();
  };
  window.__pinItem = (sr) => {
    PINNED_SR = sr;
    renderPinnedItem();
    window.scrollTo({ top: 0, behavior: "smooth" });
  };
  window.__unpinItem = () => {
    PINNED_SR = null;
    renderPinnedItem();
  };
  window.__setCat = (cat) => {
    ACTIVE_CATEGORY = cat;
    $("searchCatFilter").value = cat;
    $("btnClearSearch").hidden = !$("globalSearch").value.trim() && cat === "ALL";
    renderCategoryPills();
    renderCurrentView();
  };
  window.__setView = (view) => {
    ACTIVE_VIEW = view;
    document.querySelectorAll(".view-tab").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
    renderCurrentView();
  };

  window.__updateItem = async (sr, payload) => {
    const res = await fetch("/api/item/update", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sr, ...payload })
    });
    if (res.ok) {
      showToast("Saved & recalculated");
      await fetchDashboard();
    }
  };

  // Full "Edit Everything" Modal
  window.__openEditItem = (sr) => {
    const x = DATA.items.find((i) => i.sr === sr);
    if (!x) return;
    EDITING_SR = sr;
    $("editModalTitle").textContent = `Edit Item #${x.sr}`;
    $("editName").value = x.name;
    $("editCategory").value = USER_CATEGORIES.includes(x.category) ? x.category : "Deco";
    $("editThickness").value = x.thickness || "";
    $("editSize").value = x.size || "";
    $("editStock").value = x.current_stock;
    $("editFamily").value = x.family || "";
    $("editNotes").value = x.notes || "";
    $("editDiscontinued").checked = !!x.discontinued;
    $("editShowInStockReport").checked = !!x.in_stock_report;

    $("editMonthsGrid").innerHTML = DATA.periods.map((p) => `
      <div class="edit-month-cell">
        <span>${esc(p.label)}</span>
        <input type="number" step="any" data-pid="${esc(p.id)}" value="${x.outward[p.id] || 0}" />
      </div>
    `).join("");

    $("modalEditItem").hidden = false;
  };

  $("btnSaveEditItem").addEventListener("click", async () => {
    if (EDITING_SR === null) return;
    const outward = {};
    $("editMonthsGrid").querySelectorAll("input[data-pid]").forEach((inp) => {
      outward[inp.dataset.pid] = parseFloat(inp.value || "0") || 0;
    });
    const payload = {
      sr: EDITING_SR,
      name: $("editName").value.trim(),
      category: $("editCategory").value,
      thickness: $("editThickness").value.trim(),
      size: $("editSize").value.trim(),
      current_stock: parseFloat($("editStock").value || "0") || 0,
      family: $("editFamily").value.trim(),
      notes: $("editNotes").value,
      discontinued: $("editDiscontinued").checked,
      show_in_stock_report: $("editShowInStockReport").checked,
      outward,
    };
    const res = await fetch("/api/item/update", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) return showToast("Failed to save item");
    $("modalEditItem").hidden = true;
    showToast("Item updated & recalculated");
    await fetchDashboard();
  });

  $("btnDeleteItem").addEventListener("click", async () => {
    if (EDITING_SR === null) return;
    if (!confirm("Delete this item permanently from the dashboard?")) return;
    const res = await fetch("/api/item/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sr: EDITING_SR }),
    });
    if (!res.ok) return showToast("Failed to delete");
    if (PINNED_SR === EDITING_SR) PINNED_SR = null;
    $("modalEditItem").hidden = true;
    showToast("Item deleted");
    await fetchDashboard();
  });

  document.querySelectorAll(".view-tab").forEach((b) => b.addEventListener("click", () => window.__setView(b.dataset.view)));
  document.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", () => { $(b.dataset.close).hidden = true; }));
  $("chkShowMonths").addEventListener("change", renderMainTable);
  $("chkMultiSizeOnly").addEventListener("change", renderFamiliesTable);
  $("chkHideX").addEventListener("change", () => { renderCategoryPills(); renderCurrentView(); });
  $("modeSelect").addEventListener("change", (e) => { CURRENT_MODE = e.target.value; fetchDashboard(); });
  $("btnExportExcel").addEventListener("click", () => { window.location.href = `/api/export/excel?mode=${encodeURIComponent(CURRENT_MODE)}`; });
  $("btnExportStockPdf").addEventListener("click", () => { window.location.href = `/api/export/stock-pdf?mode=${encodeURIComponent(CURRENT_MODE)}`; });
  $("btnExportPdf").addEventListener("click", () => { window.location.href = `/api/export/pdf?mode=${encodeURIComponent(CURRENT_MODE)}`; });

  // Formula Info Modal
  $("btnFormulaAudit").addEventListener("click", () => {
    $("auditContent").innerHTML = `
      <div class="audit-box">
        <b>1. Exact Monthly Average (1M Avg)</b><br/>
        Partial months (like <code>21-NOV</code> = 21/30 = 0.70 months) are weighted accurately instead of dividing by 13.
      </div>
      <div class="audit-box">
        <b>2. 1.5-Month &amp; 15-Day Averages</b><br/>
        <code>1.5M Avg = 1M Avg × 1.5</code> &nbsp;|&nbsp; <code>15D Avg = 1M Avg × 0.5</code>
      </div>
      <div class="audit-box">
        <b>3. Net Position (+/-) vs Order Required</b><br/>
        <b>Net (+/-)</b> = <code>Current Stock - Demand</code> (positive = surplus in stock, negative = shortage).<br/>
        <b>Order Qty</b> = <code>MAX(0, CEIL(Demand - Current Stock))</code> (exact sheets to order).
      </div>
    `;
    $("modalAudit").hidden = false;
  });

  // Upload Helpers & Post-Upload Analysis Report
  function parsePastedText(text) {
    const lines = (text || "").split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
    const out = [];
    for (const line of lines) {
      const parts = line.includes("\t") ? line.split("\t") : line.split(",");
      if (parts.length < 2) continue;
      const qty = parseFloat(parts[parts.length - 1].replace(/,/g, "").trim());
      if (isNaN(qty)) continue;
      let sr = null;
      let name = parts[0].trim();
      if (parts.length >= 3 && /^\d+$/.test(parts[0].trim())) {
        sr = parseInt(parts[0].trim(), 10);
        name = parts.slice(1, -1).join(" ").trim();
      } else {
        name = parts.slice(0, -1).join(" ").trim();
      }
      if (name) out.push({ sr, name, qty });
    }
    return out;
  }

  function renderUploadReport(boxEl, title, json) {
    const r = json.report || {};
    const k = r.kpis || {};
    const news = json.new_items_detail || [];
    const syncBadge = json.cloud_synced ? `<span class="pos">• Saved &amp; Synced to Cloud</span>` : `<span class="item-sub">• Saved Locally</span>`;
    const upLink = json.upload_record ? ` • <a href="/api/uploads/download?id=${encodeURIComponent(json.upload_record.id)}" target="_blank">Download Saved File</a>` : "";
    boxEl.hidden = false;
    boxEl.innerHTML = `
      <div><b>${esc(title)}</b> ${syncBadge}${upLink} — Matched: <b>${json.matched}</b> • Auto-Added New Items/Sizes: <b>${json.added_new}</b></div>
      ${news.length ? `<div style="margin-top:6px"><b>Newly Added:</b> ${news.map((n) => `${esc(n.name)} [${esc(n.category)}, ${n.kind === "new_size" ? "New Size" : "New Item"}]`).join("; ")}</div>` : ""}
      <div style="margin-top:6px">
        Updated Totals: Stock <b>${fmt(k.total_current_stock)}</b> • Need Refill: <b>${(k.critical_count || 0) + (k.reorder_count || 0) + (k.out_of_stock_count || 0)}</b> items (<b>${fmt(k.total_refill_units_1_5m)}</b> sheets) • Dead/Stagnant: <b>${(k.dead_count || 0) + (k.stagnant_count || 0)}</b>
      </div>
    `;
  }

  function setUploadModalTab(tabName) {
    document.querySelectorAll("#uploadModalTabs .view-tab").forEach((b) => {
      b.classList.toggle("active", b.dataset.uptab === tabName);
    });
    $("upPaneFile").hidden = tabName !== "file";
    $("upPanePaste").hidden = tabName !== "paste";
    $("upPaneSingle").hidden = tabName !== "single";
    $("btnSubmitTally").hidden = tabName !== "file";
    $("btnSubmitPaste").hidden = tabName !== "paste";
    $("btnSubmitNewItem").hidden = tabName !== "single";
    $("tallyOptionToggles").hidden = tabName === "single";
  }

  document.querySelectorAll("#uploadModalTabs .view-tab").forEach((btn) => {
    btn.addEventListener("click", () => setUploadModalTab(btn.dataset.uptab));
  });

  function updateDetectedFieldVisibility(kind) {
    EFFECTIVE_KIND = kind;
    const needOut = kind === "combined" || kind === "outward_only";
    const needStk = kind === "combined" || kind === "stock_only";
    $("grpTallyPeriod").hidden = !needOut;
    $("grpTallyDays").hidden = !needOut;
    $("grpTallyStockDate").hidden = !needStk;
    $("lblTallyReplace").hidden = !needOut;
    $("lblTallyZeroMissing").hidden = !needStk;
  }

  $("btnUploadTally").addEventListener("click", () => {
    PARSED_TALLY_DATA = null;
    PARSED_TALLY_FILE = null;
    EFFECTIVE_KIND = "combined";
    $("tallyPeriodLabel").value = "";
    $("tallyDays").value = "";
    $("tallyStockDate").value = "";
    $("tallyDetectedBox").hidden = true;
    $("tallyAmbiguousChoice").hidden = true;
    $("tallyPreview").textContent = "";
    $("tallyErrorBox").hidden = true;
    $("tallyErrorBox").textContent = "";
    $("tallyReportBox").hidden = true;
    $("pasteReportBox").hidden = true;
    $("pasteRowsInput").value = "";
    $("newItemName").value = "";
    $("newItemCat").value = "";
    $("newItemStock").value = "0";
    updateDetectedFieldVisibility("combined");
    setUploadModalTab(canPerm("can_upload") ? "file" : "single");
    $("modalTally").hidden = false;
  });

  document.querySelectorAll('input[name="ambigKind"]').forEach((r) => {
    r.addEventListener("change", () => {
      if (PARSED_TALLY_DATA?.detected_kind === "ambiguous") {
        updateDetectedFieldVisibility(r.value);
      }
    });
  });

  function showUploadError(msg) {
    const box = $("tallyErrorBox");
    if (!msg) {
      box.hidden = true;
      box.textContent = "";
      return;
    }
    box.textContent = msg;
    box.hidden = false;
    showToast(msg);
  }

  async function safeParseJson(res) {
    const txt = await res.text();
    try {
      return JSON.parse(txt);
    } catch {
      return { error: txt ? txt.slice(0, 180) : `HTTP ${res.status}` };
    }
  }

  let LAST_PARSED_SIG = "";
  let LAST_PARSED_TIME = 0;

  function processSmartUploadFile(f) {
    if (!f) return;
    const sig = `${f.name}:${f.size}:${f.lastModified}`;
    const now = Date.now();
    if (sig === LAST_PARSED_SIG && now - LAST_PARSED_TIME < 400) return;
    LAST_PARSED_SIG = sig;
    LAST_PARSED_TIME = now;

    const extOk = /\.(xlsx|xls|csv|tsv|pdf)$/i.test(f.name || "");
    if (!extOk) {
      showUploadError("Please select or drop an Excel (.xls, .xlsx), CSV/TSV, or PDF file.");
      return;
    }
    showUploadError("");
    $("tallyReportBox").hidden = true;
    $("tallyPreview").innerHTML = `<span class="item-sub">Reading <b>${esc(f.name)}</b>...</span>`;
    const reader = new FileReader();
    reader.onerror = () => {
      showUploadError(`Could not read "${f.name}" from disk. Try browsing for the file.`);
      $("tallyPreview").textContent = "";
    };
    reader.onload = async () => {
      try {
        const b64 = reader.result;
        const res = await fetch("/api/tally/parse-combined", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ filename: f.name, content_base64: b64 })
        });
        const json = await safeParseJson(res);
        if (!res.ok || json.error) {
          $("tallyPreview").innerHTML = `<span class="neg">${esc(json.error || "Failed to parse uploaded file")}</span>`;
          showUploadError(json.error || "Failed to parse uploaded file");
          return;
        }
        PARSED_TALLY_DATA = json;
        PARSED_TALLY_FILE = { filename: f.name, content_base64: b64 };
        const dkind = json.detected_kind || ((json.outward_rows?.length && json.stock_rows?.length) ? "combined" : json.stock_rows?.length ? "stock_only" : json.outward_rows?.length ? "outward_only" : "empty");

        const kindLabels = {
          combined: "Combined Tally Summary (Outward + Current Stock)",
          stock_only: "Current Stock Update Only (outward periods unchanged)",
          outward_only: "Monthly Outward Report Only",
          ambiguous: "2-Column List — please confirm whether these quantities are Current Stock or Outward:",
          empty: "Could not find Particulars + Qty columns in this file"
        };
        $("tallyDetectedBox").hidden = false;
        $("tallyDetectedLabel").textContent = kindLabels[dkind] || dkind;
        $("tallyAmbiguousChoice").hidden = dkind !== "ambiguous";

        if (dkind === "ambiguous") {
          const sel = document.querySelector('input[name="ambigKind"]:checked')?.value || "stock_only";
          updateDetectedFieldVisibility(sel);
        } else {
          updateDetectedFieldVisibility(dkind === "empty" ? "combined" : dkind);
        }

        const hasOut = dkind === "combined" || dkind === "outward_only";
        $("tallyPeriodLabel").value = hasOut ? (json.period_label || "") : "";
        $("tallyDays").value = (hasOut && json.days) ? json.days : "";
        $("tallyStockDate").value = json.stock_as_of || DATA?.stock_as_of || "";

        const warnHtml = json.future_header_detected
          ? `<div style="margin-bottom:8px;padding:8px 10px;border-radius:8px;background:rgba(245,158,11,0.16);border:1px solid rgba(245,158,11,0.5);color:var(--amber);font-size:12px"><b>Date Check:</b> ${esc(json.header_warning || "Tally header contained a future date.")}</div>`
          : "";
        let summaryLines = "";
        if (dkind === "combined") {
          summaryLines = `• Outward (${esc(json.outward_col || "Alt. Units")}): <b>${fmt(json.total_outward_sheets)}</b> sheets across <b>${json.outward_rows.length}</b> items<br/>• Closing Stock (${esc(json.stock_col || "Alt. Units")}): <b>${fmt(json.total_stock_sheets)}</b> sheets across <b>${json.stock_rows.length}</b> items`;
        } else if (dkind === "stock_only") {
          summaryLines = `• Closing Stock (${esc(json.stock_col || "Qty")}): <b>${fmt(json.total_stock_sheets)}</b> sheets across <b>${json.stock_rows.length}</b> items`;
        } else if (dkind === "outward_only") {
          summaryLines = `• Outward (${esc(json.outward_col || "Qty")}): <b>${fmt(json.total_outward_sheets)}</b> sheets across <b>${json.outward_rows.length}</b> items`;
        } else if (dkind === "ambiguous") {
          summaryLines = `• Detected <b>${(json.fallback_rows || []).length}</b> items (total <b>${fmt((json.fallback_rows || []).reduce((a, b) => a + (b.qty || 0), 0))}</b> sheets)`;
        } else {
          summaryLines = `<span class="neg">No valid item rows found. Check column headings or use Paste Rows.</span>`;
        }
        $("tallyPreview").innerHTML = `${warnHtml}<b>${esc(f.name)}</b> parsed:<br/>${summaryLines}`;
      } catch (err) {
        $("tallyPreview").textContent = "";
        showUploadError(`Upload preview failed: ${err?.message || "Network or server error"}`);
      }
    };
    reader.readAsDataURL(f);
  }

  function extractDroppedFile(dt) {
    if (!dt) return null;
    if (dt.files && dt.files.length > 0) return dt.files[0];
    if (dt.items && dt.items.length > 0) {
      for (const item of dt.items) {
        if (item.kind === "file") {
          const f = item.getAsFile();
          if (f) return f;
        }
      }
    }
    return null;
  }

  $("tallyFileInput").addEventListener("change", (e) => {
    const f = e.target.files?.[0];
    if (f) processSmartUploadFile(f);
    e.target.value = "";
  });

  // Full drag-and-drop support via full-overlay <input> + container listeners + dropEffect='copy'
  const dropZone = $("tallyDropZone");
  const fileInput = $("tallyFileInput");

  function setDropHighlight(active) {
    dropZone.classList.toggle("dragover", !!active);
  }

  function onDragAccept(e) {
    e.preventDefault();
    e.stopPropagation();
    if (e.dataTransfer) e.dataTransfer.dropEffect = "copy";
    setDropHighlight(true);
  }

  [fileInput, dropZone].forEach((el) => {
    el.addEventListener("dragenter", onDragAccept);
    el.addEventListener("dragover", onDragAccept);
    el.addEventListener("dragleave", (e) => {
      e.preventDefault();
      if (!dropZone.contains(e.relatedTarget)) setDropHighlight(false);
    });
    el.addEventListener("drop", (e) => {
      e.preventDefault();
      e.stopPropagation();
      setDropHighlight(false);
      const f = extractDroppedFile(e.dataTransfer);
      if (f) {
        processSmartUploadFile(f);
      } else {
        showUploadError("Could not read dropped file — please drop an .xls/.xlsx/.csv file from Finder/Explorer or click to browse.");
      }
    });
  });

  $("modalTally").addEventListener("dragover", (e) => {
    if ($("upPaneFile").hidden) return;
    e.preventDefault();
    if (e.dataTransfer) e.dataTransfer.dropEffect = "copy";
    setDropHighlight(true);
  });
  $("modalTally").addEventListener("dragleave", (e) => {
    if (e.target === $("modalTally")) setDropHighlight(false);
  });
  $("modalTally").addEventListener("drop", (e) => {
    if ($("modalTally").hidden) return;
    e.preventDefault();
    e.stopPropagation();
    setDropHighlight(false);
    if ($("upPaneFile").hidden) setUploadModalTab("file");
    const f = extractDroppedFile(e.dataTransfer);
    if (f) processSmartUploadFile(f);
  });

  document.addEventListener("dragover", (e) => {
    if (!$("modalTally").hidden) {
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = "copy";
    }
  });
  document.addEventListener("drop", (e) => {
    if (!$("modalTally").hidden) {
      e.preventDefault();
      setDropHighlight(false);
      const f = extractDroppedFile(e.dataTransfer);
      if (f) {
        if ($("upPaneFile").hidden) setUploadModalTab("file");
        processSmartUploadFile(f);
      }
    }
  });

  $("tallyStockDate").addEventListener("input", () => {
    const val = $("tallyStockDate").value.trim();
    const m = val.match(/^(\d{1,2})[-/\s]+[A-Za-z]{3,9}[-/\s]+\d{2,4}$/);
    if (m && EFFECTIVE_KIND === "combined") {
      $("tallyPeriodLabel").value = val;
      const d = parseInt(m[1], 10);
      if (d >= 1 && d <= 31) $("tallyDays").value = String(d);
    }
  });

  $("tallyPeriodLabel").addEventListener("input", () => {
    const val = $("tallyPeriodLabel").value.trim();
    const m = val.match(/^(\d{1,2})[-/\s]+[A-Za-z]{3,9}[-/\s]+\d{2,4}$/);
    if (m) {
      const d = parseInt(m[1], 10);
      if (d >= 1 && d <= 31) $("tallyDays").value = String(d);
    }
  });

  $("btnSubmitTally").addEventListener("click", async () => {
    if (!PARSED_TALLY_DATA) return showUploadError("Drop or choose an Excel / CSV file first.");
    const btn = $("btnSubmitTally");
    if (btn.disabled) return;
    showUploadError("");

    let outRows = PARSED_TALLY_DATA.outward_rows || [];
    let stkRows = PARSED_TALLY_DATA.stock_rows || [];
    if (PARSED_TALLY_DATA.detected_kind === "ambiguous") {
      const chosen = document.querySelector('input[name="ambigKind"]:checked')?.value || "stock_only";
      if (chosen === "outward_only") {
        outRows = PARSED_TALLY_DATA.fallback_rows || [];
        stkRows = [];
      } else {
        stkRows = PARSED_TALLY_DATA.fallback_rows || [];
        outRows = [];
      }
    }
    if (!outRows.length && !stkRows.length) return showUploadError("No item rows parsed from file.");

    const hasOutward = outRows.length > 0;
    const hasStock = stkRows.length > 0;
    const periodLabel = $("tallyPeriodLabel").value.trim();
    const stockAsOf = $("tallyStockDate").value.trim() || periodLabel;
    if (hasOutward && !periodLabel) return showUploadError("Enter a Period / Month Label (e.g. 24-Dec-26).");
    if (hasStock && !stockAsOf) return showUploadError("Enter Stock As Of Date (e.g. 24-Dec-26).");

    const sendApply = async (confirmFuture = false) => {
      const res = await fetch("/api/tally/apply-combined", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          period_label: hasOutward ? periodLabel : "",
          days: hasOutward ? ($("tallyDays").value || null) : null,
          stock_as_of: hasStock ? stockAsOf : "",
          outward_rows: outRows,
          stock_rows: stkRows,
          uploaded_file: PARSED_TALLY_FILE,
          replace_existing: $("tallyReplace").checked,
          zero_missing: hasStock ? $("tallyZeroMissing").checked : false,
          confirm_future: confirmFuture
        })
      });
      return { res, json: await safeParseJson(res) };
    };

    const origText = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Saving & Syncing...";
    try {
      let { res, json } = await sendApply(false);
      if (!res.ok && json.code === "FUTURE_DATE") {
        if (!confirm(`${json.error}\n\nClick OK ONLY if you deliberately want to save a future date, or Cancel to fix the cutoff date.`)) {
          return;
        }
        ({ res, json } = await sendApply(true));
      }
      if (!res.ok) {
        showUploadError(json.error || `Failed to save upload (HTTP ${res.status})`);
        return;
      }
      const reportTitle = (hasOutward && hasStock)
        ? `Updated ${periodLabel} (Outward + Stock)`
        : hasStock
          ? `Updated Current Stock (${stockAsOf}) • Outward kept till ${DATA?.outward_updated_till || "latest"}`
          : `Saved Outward (${periodLabel})`;
      renderUploadReport($("tallyReportBox"), reportTitle, json);
      showToast("Saved & recalculated dashboard");
      await fetchDashboard();
    } catch (err) {
      showUploadError(`Save failed: ${err?.message || "Network timeout or connection error"}`);
    } finally {
      btn.disabled = false;
      btn.textContent = origText;
    }
  });

  $("pasteKind").addEventListener("change", () => {
    $("grpPasteDays").hidden = $("pasteKind").value !== "outward_only";
  });

  $("btnSubmitPaste").addEventListener("click", async () => {
    const btn = $("btnSubmitPaste");
    if (btn.disabled) return;
    const kind = $("pasteKind").value;
    const label = $("pasteLabel").value.trim();
    const entries = parsePastedText($("pasteRowsInput").value);
    if (!entries.length) return showToast("Paste valid rows first (Item Name, Qty)");
    if (!label) return showToast("Enter a Date / Period Label");

    const origText = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Saving...";
    try {
      const endpoint = kind === "outward_only" ? "/api/outward/add" : "/api/stock/update";
      const payload = kind === "outward_only"
        ? { period_label: label, days: $("pasteDays").value || null, entries, replace_existing: $("tallyReplace").checked }
        : { stock_as_of: label, entries, zero_missing: $("tallyZeroMissing").checked };
      const res = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const json = await res.json();
      if (!res.ok) return showToast(json.error || "Failed to save");
      renderUploadReport($("pasteReportBox"), kind === "outward_only" ? `Saved Outward (${label})` : `Updated Stock (${json.stock_as_of})`, json);
      showToast("Pasted data saved & recalculated");
      await fetchDashboard();
    } finally {
      btn.disabled = false;
      btn.textContent = origText;
    }
  });

  $("btnSubmitNewItem").addEventListener("click", async () => {
    const name = $("newItemName").value.trim();
    if (!name) return showToast("Enter item Particulars");
    const res = await fetch("/api/item/add", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name,
        category: $("newItemCat").value || null,
        current_stock: $("newItemStock").value || 0
      })
    });
    const json = await res.json();
    if (!res.ok) return showToast(json.error || "Failed");
    $("modalTally").hidden = true;
    PINNED_SR = json.sr;
    showToast("New item/size added");
    await fetchDashboard();
  });

  // --- ADMIN PORTAL ---
  let ADMIN_DATA = null;

  async function loadAdminOverview() {
    const res = await fetch("/api/admin/overview");
    if (!res.ok) return showToast("Admin access required");
    ADMIN_DATA = await res.json();
    renderAdminPortal();
  }

  function renderAdminPortal() {
    if (!ADMIN_DATA) return;
    // Activity Log (with downloadable uploaded file link)
    $("adminLogsTable").querySelector("tbody").innerHTML = (ADMIN_DATA.logs || []).map((l) => `
      <tr>
        <td style="white-space:nowrap">${esc(l.timestamp.replace("T", " "))}</td>
        <td><b>${esc(l.actor)}</b></td>
        <td><span class="badge-pill">${esc(l.action)}</span></td>
        <td>${esc(l.details)}</td>
        <td>${l.upload_id ? `<a class="btn btn-outline btn-sm" href="/api/uploads/download?id=${encodeURIComponent(l.upload_id)}" target="_blank">${esc(l.upload_filename || "Open File")}</a>` : "-"}</td>
        <td class="item-sub">${esc(l.backup_file || "-")}</td>
      </tr>
    `).join("") || `<tr><td colspan="6" style="text-align:center;padding:16px">No activity logged yet.</td></tr>`;

    // Backups & Cloud Sync Status
    const cs = ADMIN_DATA.cloud_sync || {};
    $("cloudSyncBanner").innerHTML = cs.enabled
      ? `<b>Cloud Sync Active:</b> Automatically syncing data &amp; backups to <code>${esc(cs.repo)}</code> (${esc(cs.last_sync_status)}).`
      : `<b>Storage Mode:</b> Local Disk (Set <code>GITHUB_DATA_REPO</code> &amp; <code>GITHUB_DATA_TOKEN</code> on Render for automatic cloud backup across deploys).`;

    $("adminBackupsTable").querySelector("tbody").innerHTML = (ADMIN_DATA.backups || []).map((b) => `
      <tr>
        <td style="white-space:nowrap">${esc(b.timestamp.replace("T", " "))}</td>
        <td><code>${esc(b.filename)}</code></td>
        <td>${esc(b.stock_as_of)}</td>
        <td class="num">${b.sku_count}</td>
        <td class="num">${b.period_count}</td>
        <td class="num">${fmt(b.total_stock)}</td>
        <td><button class="btn btn-outline btn-sm" data-restore="${esc(b.filename)}">Restore</button></td>
      </tr>
    `).join("") || `<tr><td colspan="7" style="text-align:center;padding:16px">No backups found.</td></tr>`;

    // Users
    const warnHtml = ADMIN_DATA.default_admin_password
      ? `<div class="login-error" style="margin-bottom:8px">Security Tip: The <b>admin</b> account is still using the default password. Set a strong password below when ready for production.</div>`
      : "";
    $("userFormTitle").innerHTML = `${warnHtml}Add / Update User`;

    $("adminUsersTable").querySelector("tbody").innerHTML = (ADMIN_DATA.users || []).map((u) => {
      const p = u.permissions || {};
      const permLabels = [
        p.can_view ? "View" : null,
        p.can_upload ? "Upload" : null,
        p.can_export ? "Export" : null,
        p.can_edit_items ? "Edit" : null,
        p.can_delete_items ? "Delete" : null,
        p.is_admin ? "Admin" : null,
      ].filter(Boolean).join(", ");
      const isSelf = CURRENT_USER && u.username.toLowerCase() === CURRENT_USER.username.toLowerCase();
      return `
        <tr>
          <td><b>${esc(u.username)}</b><div class="item-sub">${esc(u.display_name)}</div></td>
          <td><span class="badge-pill">${esc(u.role)}</span></td>
          <td>${esc(permLabels)}</td>
          <td>${u.active ? `<span class="pos">Active</span>` : `<span class="neg">Disabled</span>`}</td>
          <td>
            <button class="btn btn-outline btn-sm" data-edituser="${esc(u.username)}">Edit</button>
            ${!isSelf ? `<button class="btn btn-outline btn-sm" style="color:var(--danger)" data-deluser="${esc(u.username)}">Delete</button>` : ""}
          </td>
        </tr>
      `;
    }).join("");
  }

  $("adminBackupsTable").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-restore]");
    if (btn) window.__restoreBackup(btn.dataset.restore);
  });

  $("adminUsersTable").addEventListener("click", (e) => {
    const eb = e.target.closest("[data-edituser]");
    if (eb) window.__editUser(eb.dataset.edituser);
    const db = e.target.closest("[data-deluser]");
    if (db) window.__deleteUser(db.dataset.deluser);
  });

  $("btnAdminPortal").addEventListener("click", async () => {
    $("modalAdminPortal").hidden = false;
    await loadAdminOverview();
  });

  document.querySelectorAll("[data-admintab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tab = btn.dataset.admintab;
      document.querySelectorAll("[data-admintab]").forEach((b) => b.classList.toggle("active", b.dataset.admintab === tab));
      ["logs", "backups", "users"].forEach((t) => { $(`adminTab-${t}`).hidden = t !== tab; });
    });
  });

  $("btnCreateBackup").addEventListener("click", async () => {
    const res = await fetch("/api/admin/backup/create", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reason: "manual_admin_backup" }),
    });
    if (res.ok) {
      showToast("Backup snapshot created");
      await loadAdminOverview();
    }
  });

  window.__restoreBackup = async (filename) => {
    if (!confirm(`Restore snapshot "${filename}"? (A safety backup of the current state will be saved automatically first.)`)) return;
    const res = await fetch("/api/admin/backup/restore", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ filename }),
    });
    if (res.ok) {
      showToast("Snapshot restored");
      await loadAdminOverview();
      await fetchDashboard();
    } else {
      showToast("Restore failed");
    }
  };

  window.__editUser = (uname) => {
    const u = (ADMIN_DATA?.users || []).find((x) => x.username === uname);
    if (!u) return;
    const p = u.permissions || {};
    $("usrUsername").value = u.username;
    $("usrDisplay").value = u.display_name || "";
    $("usrPassword").value = "";
    $("permUpload").checked = !!p.can_upload;
    $("permExport").checked = !!p.can_export;
    $("permEdit").checked = !!p.can_edit_items;
    $("permDelete").checked = !!p.can_delete_items;
    $("permAdmin").checked = !!p.is_admin;
    $("usrActive").checked = !!u.active;
  };

  window.__deleteUser = async (uname) => {
    if (!confirm(`Delete user "${uname}"?`)) return;
    const res = await fetch("/api/admin/users/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: uname }),
    });
    if (res.ok) {
      showToast(`Deleted user ${uname}`);
      await loadAdminOverview();
    }
  };

  $("btnSaveUser").addEventListener("click", async () => {
    const username = $("usrUsername").value.trim();
    if (!username) return showToast("Enter a username");
    const res = await fetch("/api/admin/users/save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username,
        display_name: $("usrDisplay").value.trim() || username,
        password: $("usrPassword").value,
        active: $("usrActive").checked,
        permissions: {
          can_view: true,
          can_upload: $("permUpload").checked,
          can_export: $("permExport").checked,
          can_edit_items: $("permEdit").checked,
          can_delete_items: $("permDelete").checked,
          is_admin: $("permAdmin").checked,
        },
      }),
    });
    const json = await res.json();
    if (!res.ok) return showToast(json.error || "Failed to save user");
    $("usrPassword").value = "";
    showToast(`Saved user ${username}`);
    await loadAdminOverview();
  });

  bootSession();
})();
