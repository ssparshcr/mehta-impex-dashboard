(() => {
  let CRM = null;
  let ACTIVE_WS = localStorage.getItem("mi_workspace") || "stock";
  let CRM_TAB = "customers"; // "customers" | "non_customers" | "log"
  let CITY_FILTER = "ALL"; // "ALL" | "VADODARA" | "OUTSIDE" | exact city
  let AREA_FILTER = "ALL";
  let CALL_FILTER = "ALL"; // "ALL" | "pending_today" | "today_missed" | "today_picked" | "never_called" | "called_earlier"
  let GRADE_FILTER = "ALL";
  let NON_TYPE_FILTER = "ALL";
  let LOG_FILTER = "TODAY"; // "TODAY" | "ALL"
  let EDITING_CONTACT = null; // { kind, id }
  let POLL_TIMER = null;
  let PENDING_IMPORT_FILE = null;

  const QUICK_REMARKS = [
    "Order taken",
    "Call back later",
    "Sent rate / quotation",
    "No requirement today",
    "Payment follow-up",
    "Switched off / busy",
  ];

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  function shared() {
    return window.MI_SHARED || {};
  }

  function toast(msg) {
    if (shared().showToast) shared().showToast(msg);
  }

  async function safeJson(res) {
    const txt = await res.text();
    try {
      return JSON.parse(txt);
    } catch {
      return { error: txt ? txt.slice(0, 180) : `HTTP ${res.status}` };
    }
  }

  function waUrl(phone) {
    const digs = String(phone || "").replace(/\D/g, "");
    if (digs.length === 10) return `https://wa.me/91${digs}`;
    if (digs.length > 10) return `https://wa.me/${digs}`;
    return "";
  }

  function phoneChipsHtml(rec) {
    const phones = [rec.phone_1, rec.phone_2, rec.phone_3].map((p) => String(p || "").trim()).filter(Boolean);
    if (!phones.length) return `<span class="item-sub">No phone number saved</span>`;
    return phones.map((p, idx) => {
      const telClean = p.replace(/[^+\d]/g, "");
      const wa = waUrl(p);
      return `
        <span class="phone-group">
          <a href="tel:${esc(telClean)}" class="phone-chip" title="Click to call ${esc(p)}">📞 ${esc(p)}</a>
          <button type="button" class="copy-mini-btn" data-copy-phone="${esc(p)}" title="Copy number">Copy</button>
          ${wa && idx === 0 ? `<a href="${esc(wa)}" target="_blank" rel="noopener" class="wa-chip" title="Open WhatsApp chat">WhatsApp</a>` : ""}
        </span>
      `;
    }).join("");
  }

  function setWorkspace(ws) {
    ACTIVE_WS = ws === "crm" ? "crm" : "stock";
    localStorage.setItem("mi_workspace", ACTIVE_WS);

    document.querySelectorAll("#workspaceNav .ws-tab").forEach((b) => {
      b.classList.toggle("active", b.dataset.ws === ACTIVE_WS);
    });

    const isCrm = ACTIVE_WS === "crm";
    $("stockWorkspace").hidden = isCrm;
    $("crmWorkspace").hidden = !isCrm;

    // Swap topbar action buttons cleanly between Stock tools and CRM tools
    const stockOnlyIds = ["modeSelect", "btnUploadTally", "btnExportPdf", "btnExportStockPdf", "btnExportExcel"];
    const crmOnlyIds = ["btnCrmAdd", "btnCrmImport", "btnCrmExport", "btnCrmRefresh"];

    const permFn = shared().canPerm || (() => true);
    const canUpload = permFn("can_upload");
    const canEdit = permFn("can_edit_items");
    const canExport = permFn("can_export");

    stockOnlyIds.forEach((id) => {
      const el = $(id);
      if (!el) return;
      if (isCrm) {
        el.hidden = true;
      } else {
        if (id === "btnUploadTally") el.hidden = !(canUpload || canEdit);
        else if (id === "modeSelect") el.hidden = false;
        else el.hidden = !canExport;
      }
    });

    crmOnlyIds.forEach((id) => {
      const el = $(id);
      if (!el) return;
      if (!isCrm) {
        el.hidden = true;
      } else {
        if (id === "btnCrmAdd") el.hidden = !(canUpload || canEdit);
        else if (id === "btnCrmImport") el.hidden = !canUpload;
        else if (id === "btnCrmExport") el.hidden = !canExport;
        else el.hidden = false;
      }
    });

    if (isCrm) {
      loadCustomers(false);
      startPoll();
    } else {
      stopPoll();
      const stockSub = $("metaSubtitle")?.dataset?.stockSubtitle;
      if (stockSub) $("metaSubtitle").textContent = stockSub;
    }
  }

  function startPoll() {
    stopPoll();
    POLL_TIMER = setInterval(() => {
      if (ACTIVE_WS !== "crm" || $("appShell").hidden) return;
      // Do not overwrite DOM while the user is actively typing a remark
      const act = document.activeElement;
      if (act && act.classList && act.classList.contains("crm-remark-input")) return;
      if (!$("modalCustEdit").hidden || !$("modalCustImport").hidden || !$("modalCallHistory").hidden) return;
      loadCustomers(true);
    }, 30000);
  }

  function stopPoll() {
    if (POLL_TIMER) {
      clearInterval(POLL_TIMER);
      POLL_TIMER = null;
    }
  }

  async function loadCustomers(silent = false) {
    try {
      const res = await fetch("/api/customers");
      if (res.status === 401) return;
      const json = await safeJson(res);
      if (!res.ok) {
        if (!silent) toast(json.error || "Failed to load customers");
        return;
      }
      CRM = json;
      renderCrmAll();
    } catch (err) {
      if (!silent) toast("Could not refresh customer list");
    }
  }

  function renderCrmAll() {
    if (!CRM) return;
    const k = CRM.kpis || {};

    $("wsCrmBadge").textContent = `${k.total_customers || 0} + ${k.non_customers_count || 0}`;
    $("crmTabCustCount").textContent = k.total_customers || 0;
    $("crmTabNonCount").textContent = k.non_customers_count || 0;

    if (ACTIVE_WS === "crm") {
      $("metaSubtitle").textContent = `Customer Calling CRM • ${CRM.today_display} • ${k.total_customers} Customers (${k.vadodara_count} Vadodara, ${k.outside_vadodara_count} Outside) • ${k.called_today_total} Called Today`;
    }

    $("crmKpiGrid").innerHTML = `
      <div class="count-card" data-crmkpi="ALL">
        <div class="count-label">Total Customers</div>
        <div class="count-val">${k.total_customers || 0}</div>
        <div class="count-sub">${k.vadodara_count || 0} Vadodara • ${k.outside_vadodara_count || 0} Other Cities</div>
      </div>
      <div class="count-card green" data-crmkpi="today_picked">
        <div class="count-label">Picked Up Today</div>
        <div class="count-val">${k.called_today_picked || 0} <span style="font-size:12px;color:var(--muted)">done</span></div>
        <div class="count-sub">Spoken today — avoid re-calling</div>
      </div>
      <div class="count-card amber" data-crmkpi="today_missed">
        <div class="count-label">Didn't Pick Up Today</div>
        <div class="count-val">${k.called_today_missed || 0} <span style="font-size:12px;color:var(--muted)">retry</span></div>
        <div class="count-sub">No answer today — call again</div>
      </div>
      <div class="count-card danger" data-crmkpi="pending_today">
        <div class="count-label">Pending Today</div>
        <div class="count-val">${k.pending_today || 0}</div>
        <div class="count-sub">Not called today (${k.never_called || 0} never called)</div>
      </div>
      <div class="count-card purple" data-crmkpi="GRADE_A">
        <div class="count-label">Grade A Accounts</div>
        <div class="count-val">${k.grade_a_count || 0}</div>
        <div class="count-sub">High-priority accounts</div>
      </div>
      <div class="count-card" data-crmkpi="NON_CUSTOMERS">
        <div class="count-label">Non-Customers &amp; Vendors</div>
        <div class="count-val">${k.non_customers_count || 0}</div>
        <div class="count-sub">Tempo, Cutter, Labour, Vendors</div>
      </div>
    `;

    populateCityAndAreaFilters();
    renderCrmContent();
  }

  function populateCityAndAreaFilters() {
    if (!CRM) return;
    const k = CRM.kpis || {};
    const citySel = $("crmCityFilter");
    const prevCity = CITY_FILTER;

    let cityOpts = `
      <option value="ALL">All Cities (${k.total_customers || 0})</option>
      <option value="VADODARA">Vadodara Only (${k.vadodara_count || 0})</option>
      <option value="OUTSIDE">Other Cities / Outside Vadodara (${k.outside_vadodara_count || 0})</option>
      <option disabled>──────────────</option>
    `;
    cityOpts += (CRM.cities || []).map((c) => `<option value="${esc(c.city)}">${esc(c.city)} (${c.count})</option>`).join("");
    citySel.innerHTML = cityOpts;
    citySel.value = [...citySel.options].some((o) => o.value === prevCity) ? prevCity : "ALL";
    CITY_FILTER = citySel.value;

    // Area options depend dynamically on City filter
    const areaMap = {};
    for (const a of (CRM.areas || [])) {
      if (CITY_FILTER === "VADODARA" && a.city !== "VADODARA") continue;
      if (CITY_FILTER === "OUTSIDE" && a.city === "VADODARA") continue;
      if (!["ALL", "VADODARA", "OUTSIDE"].includes(CITY_FILTER) && a.city !== CITY_FILTER) continue;
      areaMap[a.area] = (areaMap[a.area] || 0) + a.count;
    }
    const sortedAreas = Object.entries(areaMap).sort((a, b) => (-b[1] + a[1]) === 0 ? a[0].localeCompare(b[0]) : b[1] - a[1]);
    const areaSel = $("crmAreaFilter");
    const prevArea = AREA_FILTER;
    areaSel.innerHTML = `<option value="ALL">All Areas (${sortedAreas.reduce((s, x) => s + x[1], 0)})</option>` +
      sortedAreas.map(([ar, cnt]) => `<option value="${esc(ar)}">${esc(ar)} (${cnt})</option>`).join("");
    areaSel.value = sortedAreas.some(([ar]) => ar === prevArea) ? prevArea : "ALL";
    AREA_FILTER = areaSel.value;

    // Quick city pills strip
    const topOutside = (CRM.cities || []).filter((c) => c.city !== "VADODARA").slice(0, 5);
    const chipItems = [
      { key: "ALL", lbl: `All Cities (${k.total_customers || 0})` },
      { key: "VADODARA", lbl: `Vadodara (${k.vadodara_count || 0})` },
      { key: "OUTSIDE", lbl: `Other Cities (${k.outside_vadodara_count || 0})` },
      ...topOutside.map((c) => ({ key: c.city, lbl: `${c.city} (${c.count})` })),
    ];
    $("crmCityChips").innerHTML = chipItems.map((ch) =>
      `<button type="button" class="cat-pill ${CITY_FILTER === ch.key ? "active" : ""}" data-citychip="${esc(ch.key)}">${esc(ch.lbl)}</button>`
    ).join("");
  }

  function filteredCustomers() {
    const q = ($("crmSearch").value || "").trim().toLowerCase();
    return (CRM.customers || []).filter((c) => {
      const city = (c.city || "OTHER").toUpperCase();
      const area = (c.area || "UNSPECIFIED").toUpperCase();
      if (CITY_FILTER === "VADODARA" && city !== "VADODARA") return false;
      if (CITY_FILTER === "OUTSIDE" && city === "VADODARA") return false;
      if (!["ALL", "VADODARA", "OUTSIDE"].includes(CITY_FILTER) && city !== CITY_FILTER) return false;

      if (AREA_FILTER !== "ALL" && area !== AREA_FILTER) return false;

      if (CALL_FILTER === "pending_today" && c.called_today) return false;
      if (CALL_FILTER === "today_picked" && c.today_status !== "today_picked") return false;
      if (CALL_FILTER === "today_missed" && c.today_status !== "today_missed") return false;
      if (CALL_FILTER === "never_called" && c.today_status !== "not_called") return false;
      if (CALL_FILTER === "called_earlier" && c.today_status !== "called_earlier") return false;

      if (GRADE_FILTER === "GRADE_A" && (c.grade || "").toUpperCase() !== "A" && (c.credit_rating || "").toUpperCase() !== "A") return false;
      if (["CREDIT_A", "CREDIT_B", "CREDIT_C", "CREDIT_D"].includes(GRADE_FILTER)) {
        const want = GRADE_FILTER.split("_")[1];
        if ((c.credit_rating || "").toUpperCase() !== want) return false;
      }

      if (q) {
        const hay = `${c.firm_name} ${c.customer_name} ${c.phone_1} ${c.phone_2} ${c.phone_3} ${c.area} ${c.city} ${c.address} ${c.gst_number} ${c.latest_remark} ${c.notes}`.toLowerCase();
        if (!q.split(/\s+/).every((tok) => hay.includes(tok))) return false;
      }
      return true;
    });
  }

  function filteredNonCustomers() {
    const q = ($("crmSearch").value || "").trim().toLowerCase();
    return (CRM.non_customers || []).filter((n) => {
      if (NON_TYPE_FILTER !== "ALL" && (n.type || "Other") !== NON_TYPE_FILTER) return false;
      if (CALL_FILTER === "pending_today" && n.called_today) return false;
      if (CALL_FILTER === "today_picked" && n.today_status !== "today_picked") return false;
      if (CALL_FILTER === "today_missed" && n.today_status !== "today_missed") return false;
      if (CALL_FILTER === "never_called" && n.today_status !== "not_called") return false;
      if (q) {
        const hay = `${n.type} ${n.person_name} ${n.description} ${n.phone_1} ${n.phone_2} ${n.area} ${n.remarks} ${n.latest_remark}`.toLowerCase();
        if (!q.split(/\s+/).every((tok) => hay.includes(tok))) return false;
      }
      return true;
    });
  }

  function callBadgeHtml(rec) {
    const caller = rec.last_called_by ? ` by <b>${esc(rec.last_called_by)}</b>` : "";
    if (rec.today_status === "today_picked") {
      return `<span class="call-badge cb-picked">✅ Picked Up Today • ${esc(rec.last_called_display)}${caller}</span>`;
    }
    if (rec.today_status === "today_missed") {
      const xCnt = rec.missed_today_count > 1 ? ` (${rec.missed_today_count}x)` : "";
      return `<span class="call-badge cb-missed">📵 Didn't Pick Up Today${xCnt} • ${esc(rec.last_called_display)}${caller} — Retry</span>`;
    }
    if (rec.today_status === "called_earlier") {
      return `<span class="call-badge cb-earlier">🕒 Last Called: ${esc(rec.last_called_display)}${caller}</span>`;
    }
    return `<span class="call-badge cb-none">⚪ Not Called Today</span>`;
  }

  function renderContactCard(rec, kind) {
    const isCust = kind === "customer";
    const title = isCust ? (rec.firm_name || rec.customer_name || rec.id) : (rec.person_name || rec.description || rec.id);
    const subTitle = isCust
      ? (rec.customer_name && rec.firm_name ? rec.customer_name : "")
      : (rec.description || "");
    const locTxt = isCust
      ? `${rec.area || "-"} • ${rec.city || "-"}${rec.pin_code ? ` (${rec.pin_code})` : ""}`
      : `${rec.type}${rec.area ? ` • ${rec.area}` : ""}`;

    const badges = [];
    if (isCust && rec.grade) badges.push(`<span class="grade-pill gp-a">Grade ${esc(rec.grade)}</span>`);
    if (isCust && rec.credit_rating) badges.push(`<span class="grade-pill">Credit ${esc(rec.credit_rating)}</span>`);
    if (!isCust && rec.type) badges.push(`<span class="grade-pill gp-type">${esc(rec.type)}</span>`);
    if (isCust && rec.follow_up_date) badges.push(`<span class="grade-pill gp-fu">Follow-up: ${esc(rec.follow_up_date)}</span>`);

    const histCount = (rec.call_history || []).length;
    const cardTone = rec.today_status === "today_picked" ? "card-picked" : rec.today_status === "today_missed" ? "card-missed" : "";
    const remarkBanner = rec.last_called_at && rec.latest_remark
      ? `<div class="crm-remark-live"><b>Latest Call Remark:</b> ${esc(rec.latest_remark)}</div>`
      : rec.latest_remark
        ? `<div class="crm-remark-legacy"><b>Excel Remark:</b> ${esc(rec.latest_remark)}</div>`
        : "";

    const notesLine = isCust && (rec.notes && rec.notes !== rec.latest_remark)
      ? `<div class="crm-sub-meta"><b>Account Notes:</b> ${esc(rec.notes)}</div>`
      : "";

    return `
      <article class="crm-card ${cardTone}" data-kind="${kind}" data-id="${esc(rec.id)}">
        <div class="crm-card-top">
          <div>
            <div class="crm-firm-row">
              <span class="crm-firm-name">${esc(title)}</span>
              ${badges.join(" ")}
            </div>
            <div class="crm-contact-sub">
              ${subTitle ? `<b>${esc(subTitle)}</b> • ` : ""}
              <span>📍 ${esc(locTxt)}</span>
            </div>
          </div>
          <div class="crm-top-right">
            ${callBadgeHtml(rec)}
          </div>
        </div>

        <div class="crm-phones-row">${phoneChipsHtml(rec)}</div>

        ${isCust && rec.address ? `<div class="crm-sub-meta"><b>Address:</b> ${esc(rec.address)}${rec.gst_number ? ` • <b>GST:</b> <code>${esc(rec.gst_number)}</code>` : ""}</div>` : ""}
        ${isCust && !rec.address && rec.gst_number ? `<div class="crm-sub-meta"><b>GST:</b> <code>${esc(rec.gst_number)}</code></div>` : ""}
        ${notesLine}
        ${remarkBanner}

        <div class="crm-quick-chips">
          ${QUICK_REMARKS.map((qr) => `<button type="button" class="quick-remark-chip" data-qrem="${esc(qr)}">${esc(qr)}</button>`).join("")}
        </div>

        <div class="crm-call-bar">
          <input
            type="text"
            class="crm-remark-input"
            placeholder="Write call remark (e.g. Order given, Call back 5pm, Didn't pick up)..."
            value=""
          />
          <button type="button" class="btn btn-call-picked" data-logcall="picked" title="Mark Picked Up & save remark + timestamp">✅ Picked Up</button>
          <button type="button" class="btn btn-call-missed" data-logcall="missed" title="Mark Didn't Pick Up + save timestamp">📵 Didn't Pick Up</button>
          <button type="button" class="btn btn-outline btn-sm" data-callhist="${esc(rec.id)}">🕒 History (${histCount})</button>
          <button type="button" class="btn btn-outline btn-sm" data-editcontact="${esc(rec.id)}">✏️ Edit</button>
        </div>
      </article>
    `;
  }

  function renderCrmContent() {
    if (!CRM) return;
    document.querySelectorAll("#crmTabs .view-tab").forEach((b) => {
      b.classList.toggle("active", b.dataset.crmtab === CRM_TAB);
    });

    const isCustTab = CRM_TAB === "customers";
    const isNonTab = CRM_TAB === "non_customers";
    const isLogTab = CRM_TAB === "log";

    $("crmCustomerFilters").hidden = isLogTab;
    $("crmCityChips").hidden = !isCustTab;
    $("crmCityWrap").hidden = !isCustTab;
    $("crmAreaWrap").hidden = !isCustTab;
    $("crmGradeWrap").hidden = !isCustTab;
    $("crmNonTypeChips").hidden = !isNonTab;
    $("crmList").hidden = isLogTab;
    $("crmLogWrap").hidden = !isLogTab;

    if (isCustTab) {
      const list = filteredCustomers();
      $("crmShowingCount").textContent = `Showing ${list.length} of ${(CRM.customers || []).length} customers`;
      $("crmList").innerHTML = list.length
        ? list.map((c) => renderContactCard(c, "customer")).join("")
        : `<div class="crm-empty card">No customers match this City / Area / Call filter.</div>`;
    } else if (isNonTab) {
      const types = CRM.non_customer_types || [];
      $("crmNonTypeChips").innerHTML =
        `<button type="button" class="cat-pill ${NON_TYPE_FILTER === "ALL" ? "active" : ""}" data-nontype="ALL">All Types (${(CRM.non_customers || []).length})</button>` +
        types.map((t) => `<button type="button" class="cat-pill ${NON_TYPE_FILTER === t.type ? "active" : ""}" data-nontype="${esc(t.type)}">${esc(t.type)} (${t.count})</button>`).join("");
      const list = filteredNonCustomers();
      $("crmShowingCount").textContent = `Showing ${list.length} of ${(CRM.non_customers || []).length} non-customer contacts`;
      $("crmList").innerHTML = list.length
        ? list.map((n) => renderContactCard(n, "non_customer")).join("")
        : `<div class="crm-empty card">No contacts match your filter.</div>`;
    } else {
      const logs = (CRM.recent_calls || []).filter((ev) => LOG_FILTER === "ALL" || ev.date === CRM.today_date);
      $("crmShowingCount").textContent = `${logs.length} call entries (${LOG_FILTER === "TODAY" ? `Today ${CRM.today_display}` : "All Time"})`;
      $("crmLogBody").innerHTML = logs.length ? logs.map((ev) => `
        <tr>
          <td style="white-space:nowrap">${esc(ev.display_time)}</td>
          <td><b>${esc(ev.called_by)}</b></td>
          <td><span class="badge-pill">${esc(ev.kind)}</span></td>
          <td>
            <b>${esc(ev.name)}</b>
            ${ev.sub_name ? `<div class="item-sub">${esc(ev.sub_name)}</div>` : ""}
            <div class="item-sub">${esc([ev.area, ev.city, ev.phone].filter(Boolean).join(" • "))}</div>
          </td>
          <td>${ev.status === "picked"
            ? `<span class="call-badge cb-picked">✅ Picked Up</span>`
            : `<span class="call-badge cb-missed">📵 Didn't Pick Up</span>`}</td>
          <td>${esc(ev.remark || "-")}</td>
        </tr>
      `).join("") : `<tr><td colspan="6" style="text-align:center;padding:24px;color:var(--muted)">No calls logged yet for this filter. Use Picked Up / Didn't Pick Up on any contact card!</td></tr>`;
    }
  }

  async function submitCallLog(cardEl, status) {
    const kind = cardEl.dataset.kind;
    const id = cardEl.dataset.id;
    const inputEl = cardEl.querySelector(".crm-remark-input");
    const btnPicked = cardEl.querySelector('[data-logcall="picked"]');
    const btnMissed = cardEl.querySelector('[data-logcall="missed"]');
    const remark = (inputEl?.value || "").trim();

    if (btnPicked) btnPicked.disabled = true;
    if (btnMissed) btnMissed.disabled = true;
    try {
      const res = await fetch("/api/customers/call", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind, id, status, remark }),
      });
      const json = await safeJson(res);
      if (!res.ok) {
        toast(json.error || "Failed to log call");
        return;
      }
      // Patch local CRM cache immediately for snappy UI
      const pool = kind === "customer" ? CRM.customers : CRM.non_customers;
      const idx = pool.findIndex((r) => r.id === id);
      if (idx >= 0) pool[idx] = json.contact;
      CRM.kpis = json.kpis || CRM.kpis;
      if (json.recent_calls) CRM.recent_calls = json.recent_calls;
      toast(status === "picked" ? "Marked Picked Up + timestamp saved" : "Marked Didn't Pick Up + timestamp saved");
      renderCrmAll();
    } catch {
      toast("Network error logging call");
    } finally {
      if (btnPicked) btnPicked.disabled = false;
      if (btnMissed) btnMissed.disabled = false;
    }
  }

  function openCallHistory(kind, id) {
    if (!CRM) return;
    const pool = kind === "customer" ? CRM.customers : CRM.non_customers;
    const rec = pool.find((r) => r.id === id);
    if (!rec) return;
    const nm = rec.firm_name || rec.person_name || rec.customer_name || rec.id;
    $("callHistTitle").textContent = `Call History — ${nm}`;
    const rows = rec.call_history || [];
    $("callHistBody").innerHTML = rows.length
      ? rows.map((h) => `
          <div class="audit-box" style="margin-bottom:8px;display:flex;justify-content:space-between;gap:12px;align-items:center">
            <div>
              <div>${h.status === "picked" ? `<span class="call-badge cb-picked">✅ Picked Up</span>` : `<span class="call-badge cb-missed">📵 Didn't Pick Up</span>`} &nbsp; <b>by ${esc(h.called_by)}</b></div>
              <div style="margin-top:4px">${esc(h.remark || "-")}</div>
            </div>
            <div class="item-sub" style="white-space:nowrap">${esc(h.display_time)}</div>
          </div>
        `).join("")
      : `<div class="audit-box">No calls logged via dashboard yet for this contact.${rec.legacy_note ? `<br/><br/><b>Initial Excel Notes:</b> ${esc(rec.legacy_note)}` : ""}</div>`;
    $("modalCallHistory").hidden = false;
  }

  function openContactModal(kind, contactObj = null) {
    EDITING_CONTACT = { kind, id: contactObj?.id || "" };
    const isNew = !contactObj;
    const isCust = kind === "customer";
    $("custModalTitle").textContent = isNew
      ? (isCust ? "Add New Customer" : "Add New Non-Customer Contact")
      : (isCust ? `Edit Customer — ${contactObj.firm_name || contactObj.customer_name}` : `Edit Contact — ${contactObj.person_name || contactObj.description}`);

    $("custKindSelect").value = kind;
    $("custKindSelect").disabled = !isNew;
    toggleContactModalFields(kind);

    $("cFirm").value = contactObj?.firm_name || "";
    $("cName").value = isCust ? (contactObj?.customer_name || "") : (contactObj?.person_name || "");
    $("cType").value = contactObj?.type || "Tempo";
    $("cDesc").value = contactObj?.description || "";
    $("cPhone1").value = contactObj?.phone_1 || "";
    $("cPhone2").value = contactObj?.phone_2 || "";
    $("cPhone3").value = contactObj?.phone_3 || "";
    $("cArea").value = contactObj?.area || "";
    $("cCity").value = contactObj?.city || "";
    $("cPin").value = contactObj?.pin_code || "";
    $("cGst").value = contactObj?.gst_number || "";
    $("cGrade").value = contactObj?.grade || "";
    $("cCredit").value = contactObj?.credit_rating || "";
    $("cAddress").value = contactObj?.address || "";
    $("cFollowUp").value = contactObj?.follow_up_date || "";
    $("cNotes").value = isCust ? (contactObj?.notes || "") : (contactObj?.remarks || "");
    $("cLatestRemark").value = contactObj?.latest_remark || "";

    const canDel = shared().canPerm?.("can_delete_items");
    $("btnDeleteContact").hidden = isNew || !canDel;
    $("modalCustEdit").hidden = false;
  }

  function toggleContactModalFields(kind) {
    const isCust = kind === "customer";
    document.querySelectorAll(".cust-only-field").forEach((el) => { el.hidden = !isCust; });
    document.querySelectorAll(".noncust-only-field").forEach((el) => { el.hidden = isCust; });
    $("lblCName").textContent = isCust ? "Customer / Contact Person Name" : "Person Name";
  }

  function wireEvents() {
    document.querySelectorAll("#workspaceNav .ws-tab").forEach((btn) => {
      btn.addEventListener("click", () => setWorkspace(btn.dataset.ws));
    });

    $("crmTabs").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-crmtab]");
      if (!btn) return;
      CRM_TAB = btn.dataset.crmtab;
      renderCrmContent();
    });

    $("crmKpiGrid").addEventListener("click", (e) => {
      const card = e.target.closest("[data-crmkpi]");
      if (!card) return;
      const key = card.dataset.crmkpi;
      if (key === "NON_CUSTOMERS") {
        CRM_TAB = "non_customers";
        CALL_FILTER = "ALL";
      } else if (key === "GRADE_A") {
        CRM_TAB = "customers";
        GRADE_FILTER = "GRADE_A";
        CALL_FILTER = "ALL";
      } else {
        CRM_TAB = "customers";
        GRADE_FILTER = "ALL";
        CALL_FILTER = key;
      }
      $("crmCallFilter").value = CALL_FILTER;
      $("crmGradeFilter").value = GRADE_FILTER;
      renderCrmContent();
    });

    $("crmSearch").addEventListener("input", () => renderCrmContent());
    $("crmCityFilter").addEventListener("change", (e) => {
      CITY_FILTER = e.target.value;
      AREA_FILTER = "ALL";
      populateCityAndAreaFilters();
      renderCrmContent();
    });
    $("crmAreaFilter").addEventListener("change", (e) => {
      AREA_FILTER = e.target.value;
      renderCrmContent();
    });
    $("crmCallFilter").addEventListener("change", (e) => {
      CALL_FILTER = e.target.value;
      renderCrmContent();
    });
    $("crmGradeFilter").addEventListener("change", (e) => {
      GRADE_FILTER = e.target.value;
      renderCrmContent();
    });

    $("crmCityChips").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-citychip]");
      if (!btn) return;
      CITY_FILTER = btn.dataset.citychip;
      AREA_FILTER = "ALL";
      populateCityAndAreaFilters();
      renderCrmContent();
    });

    $("crmNonTypeChips").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-nontype]");
      if (!btn) return;
      NON_TYPE_FILTER = btn.dataset.nontype;
      renderCrmContent();
    });

    $("crmLogFilterToday").addEventListener("click", () => {
      LOG_FILTER = "TODAY";
      $("crmLogFilterToday").classList.add("active");
      $("crmLogFilterAll").classList.remove("active");
      renderCrmContent();
    });
    $("crmLogFilterAll").addEventListener("click", () => {
      LOG_FILTER = "ALL";
      $("crmLogFilterAll").classList.add("active");
      $("crmLogFilterToday").classList.remove("active");
      renderCrmContent();
    });

    $("crmList").addEventListener("click", (e) => {
      const copyBtn = e.target.closest("[data-copy-phone]");
      if (copyBtn) {
        navigator.clipboard?.writeText(copyBtn.dataset.copyPhone);
        toast(`Copied ${copyBtn.dataset.copyPhone}`);
        return;
      }
      const qBtn = e.target.closest("[data-qrem]");
      if (qBtn) {
        const card = qBtn.closest(".crm-card");
        const inp = card?.querySelector(".crm-remark-input");
        if (inp) {
          inp.value = qBtn.dataset.qrem;
          inp.focus();
        }
        return;
      }
      const logBtn = e.target.closest("[data-logcall]");
      if (logBtn) {
        submitCallLog(logBtn.closest(".crm-card"), logBtn.dataset.logcall);
        return;
      }
      const histBtn = e.target.closest("[data-callhist]");
      if (histBtn) {
        const card = histBtn.closest(".crm-card");
        openCallHistory(card.dataset.kind, histBtn.dataset.callhist);
        return;
      }
      const editBtn = e.target.closest("[data-editcontact]");
      if (editBtn) {
        const card = editBtn.closest(".crm-card");
        const kind = card.dataset.kind;
        const pool = kind === "customer" ? CRM.customers : CRM.non_customers;
        const rec = pool.find((r) => r.id === editBtn.dataset.editcontact);
        if (rec) openContactModal(kind, rec);
      }
    });

    // Pressing Enter inside a customer remark input saves as Picked Up
    $("crmList").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && e.target.classList?.contains("crm-remark-input")) {
        e.preventDefault();
        submitCallLog(e.target.closest(".crm-card"), "picked");
      }
    });

    $("btnCrmRefresh").addEventListener("click", () => loadCustomers(false).then(() => toast("Refreshed live calling list")));
    $("btnCrmExport").addEventListener("click", () => { window.location.href = "/api/customers/export"; });
    $("btnCrmAdd").addEventListener("click", () => openContactModal(CRM_TAB === "non_customers" ? "non_customer" : "customer", null));

    $("custKindSelect").addEventListener("change", (e) => {
      if (!EDITING_CONTACT?.id) {
        EDITING_CONTACT.kind = e.target.value;
        toggleContactModalFields(e.target.value);
      }
    });

    $("btnSaveContact").addEventListener("click", async () => {
      const btn = $("btnSaveContact");
      if (btn.disabled) return;
      const kind = EDITING_CONTACT?.kind || $("custKindSelect").value;
      const contact = kind === "customer" ? {
        id: EDITING_CONTACT?.id || "",
        firm_name: $("cFirm").value.trim(),
        customer_name: $("cName").value.trim(),
        phone_1: $("cPhone1").value.trim(),
        phone_2: $("cPhone2").value.trim(),
        phone_3: $("cPhone3").value.trim(),
        area: $("cArea").value.trim(),
        city: $("cCity").value.trim(),
        pin_code: $("cPin").value.trim(),
        gst_number: $("cGst").value.trim(),
        grade: $("cGrade").value.trim(),
        credit_rating: $("cCredit").value.trim(),
        address: $("cAddress").value.trim(),
        follow_up_date: $("cFollowUp").value.trim(),
        notes: $("cNotes").value.trim(),
        latest_remark: $("cLatestRemark").value.trim(),
      } : {
        id: EDITING_CONTACT?.id || "",
        type: $("cType").value.trim(),
        person_name: $("cName").value.trim(),
        description: $("cDesc").value.trim(),
        phone_1: $("cPhone1").value.trim(),
        phone_2: $("cPhone2").value.trim(),
        area: $("cArea").value.trim(),
        remarks: $("cNotes").value.trim(),
        latest_remark: $("cLatestRemark").value.trim(),
      };

      const orig = btn.textContent;
      btn.disabled = true;
      btn.textContent = "Saving...";
      try {
        const res = await fetch("/api/customers/save", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ kind, contact }),
        });
        const json = await safeJson(res);
        if (!res.ok) return toast(json.error || "Failed to save contact");
        $("modalCustEdit").hidden = true;
        toast("Contact saved");
        await loadCustomers(true);
      } finally {
        btn.disabled = false;
        btn.textContent = orig;
      }
    });

    $("btnDeleteContact").addEventListener("click", async () => {
      if (!EDITING_CONTACT?.id) return;
      if (!confirm("Delete this contact permanently?")) return;
      const res = await fetch("/api/customers/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: EDITING_CONTACT.kind, id: EDITING_CONTACT.id }),
      });
      if (res.ok) {
        $("modalCustEdit").hidden = true;
        toast("Contact deleted");
        await loadCustomers(true);
      } else {
        const j = await safeJson(res);
        toast(j.error || "Failed to delete");
      }
    });

    // Customer Excel Import Modal (Drag & Drop + Browse)
    $("btnCrmImport").addEventListener("click", () => {
      PENDING_IMPORT_FILE = null;
      $("custImportPreview").textContent = "";
      $("custImportError").hidden = true;
      $("modalCustImport").hidden = false;
    });

    const handleCustImportPick = (f) => {
      if (!f) return;
      if (!/\.xlsx$/i.test(f.name || "")) {
        $("custImportError").textContent = "Please drop or choose a .xlsx Customer Excel workbook (Master Database & Non-Customers sheets).";
        $("custImportError").hidden = false;
        return;
      }
      $("custImportError").hidden = true;
      const r = new FileReader();
      r.onload = () => {
        PENDING_IMPORT_FILE = { filename: f.name, content_base64: r.result };
        $("custImportPreview").innerHTML = `Ready to import <b>${esc(f.name)}</b> (${Math.round(f.size / 1024)} KB). Existing live call logs &amp; timestamps will be preserved.`;
      };
      r.readAsDataURL(f);
    };

    $("custFileInput").addEventListener("change", (e) => {
      if (e.target.files?.[0]) handleCustImportPick(e.target.files[0]);
      e.target.value = "";
    });
    [$("custDropZone"), $("custFileInput")].forEach((el) => {
      el.addEventListener("dragover", (e) => { e.preventDefault(); if (e.dataTransfer) e.dataTransfer.dropEffect = "copy"; $("custDropZone").classList.add("dragover"); });
      el.addEventListener("dragleave", () => $("custDropZone").classList.remove("dragover"));
      el.addEventListener("drop", (e) => {
        e.preventDefault();
        e.stopPropagation();
        $("custDropZone").classList.remove("dragover");
        if (e.dataTransfer?.files?.[0]) handleCustImportPick(e.dataTransfer.files[0]);
      });
    });

    $("btnSubmitCustImport").addEventListener("click", async () => {
      if (!PENDING_IMPORT_FILE) {
        $("custImportError").textContent = "Drop or choose a Customer Master .xlsx file first.";
        $("custImportError").hidden = false;
        return;
      }
      const btn = $("btnSubmitCustImport");
      const orig = btn.textContent;
      btn.disabled = true;
      btn.textContent = "Importing...";
      try {
        const res = await fetch("/api/customers/import", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            filename: PENDING_IMPORT_FILE.filename,
            content_base64: PENDING_IMPORT_FILE.content_base64,
            mode: $("custImportMode").value || "merge",
          }),
        });
        const json = await safeJson(res);
        if (!res.ok) {
          $("custImportError").textContent = json.error || "Import failed";
          $("custImportError").hidden = false;
          return;
        }
        CRM = json.payload;
        $("modalCustImport").hidden = true;
        toast(`Imported ${json.total_customers} customers & ${json.total_non_customers} contacts`);
        renderCrmAll();
      } finally {
        btn.disabled = false;
        btn.textContent = orig;
      }
    });
  }

  wireEvents();

  window.MI_CRM = {
    onAuthenticated() {
      // Pre-load counts cleanly and activate saved workspace tab
      loadCustomers(true);
      setWorkspace(ACTIVE_WS);
    },
    onLoggedOut() {
      stopPoll();
      CRM = null;
    },
    refreshPermissions() {
      setWorkspace(ACTIVE_WS);
    },
  };
})();
