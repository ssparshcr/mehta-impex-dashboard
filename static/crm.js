(() => {
  let CRM = null;
  let ACTIVE_WS = localStorage.getItem("mi_workspace") || "stock";
  let CRM_TAB = "customers"; // "customers" | "non_customers" | "log"
  let CITY_FILTER = "ALL"; // "ALL" | "VADODARA" | "OUTSIDE"
  let AREA_FILTER = "ALL";
  let CALL_FILTER = "ALL"; // "ALL" | "to_call_now" | "due_callback" | "today_missed" | "today_picked" | "let_know" | "snoozed" | "regular" | "never_called"
  let REGULAR_FILTER = "ALL"; // "ALL" | "ONLY"
  let NON_TYPE_FILTER = "ALL";
  let LOG_FILTER = "TODAY"; // "TODAY" | "ALL"
  let EDITING_CONTACT = null; // { kind, id }
  let POLL_TIMER = null;
  let PENDING_IMPORT_FILE = null;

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
      // Do not overwrite DOM while typing or while any row has unsaved draft selections
      const act = document.activeElement;
      if (act && act.classList && (act.classList.contains("crm-remark-input") || act.classList.contains("snooze-days-input"))) return;
      if (document.querySelector(".crm-card.has-draft")) return;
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
      <div class="count-card danger" data-crmkpi="to_call_now">
        <div class="count-label">To Call Now</div>
        <div class="count-val">${k.to_call_now ?? k.pending_today ?? 0}</div>
        <div class="count-sub">${k.vadodara_count || 0} Vadodara • ${k.outside_vadodara_count || 0} Outstation</div>
      </div>
      <div class="count-card amber" data-crmkpi="due_callback">
        <div class="count-label">Callbacks Due</div>
        <div class="count-val">${k.due_callbacks || 0} <span style="font-size:12px;color:var(--muted)">due</span></div>
        <div class="count-sub">${k.called_today_missed || 0} didn't pick up today (retry)</div>
      </div>
      <div class="count-card green" data-crmkpi="today_picked">
        <div class="count-label">Called Today (Done)</div>
        <div class="count-val">${k.called_today_picked || 0} <span style="font-size:12px;color:var(--muted)">/ ${k.total_customers || 0}</span></div>
        <div class="count-sub">Moved to bottom of queue</div>
      </div>
      <div class="count-card purple" data-crmkpi="snoozed">
        <div class="count-label">Regular &amp; Will Let Us Know</div>
        <div class="count-val">${k.regular_count || 0} <span style="font-size:12px;color:var(--muted)">regular</span></div>
        <div class="count-sub">${k.let_know_count || 0} Will Let Us Know • ${k.snoozed_count || 0} Snoozed</div>
      </div>
    `;

    populateCityAndAreaFilters();
    renderCrmContent();
  }

  function populateCityAndAreaFilters() {
    if (!CRM) return;
    const k = CRM.kpis || {};

    // Area options depend dynamically on selected City (All / Vadodara / Anand / Halol / etc.)
    const areaMap = {};
    for (const a of (CRM.areas || [])) {
      if (CITY_FILTER !== "ALL" && a.city !== CITY_FILTER) continue;
      areaMap[a.area] = (areaMap[a.area] || 0) + a.count;
    }
    const sortedAreas = Object.entries(areaMap).sort((a, b) => (b[1] - a[1]) || a[0].localeCompare(b[0]));
    const areaSel = $("crmAreaFilter");
    const prevArea = AREA_FILTER;
    areaSel.innerHTML = `<option value="ALL">All Areas (${sortedAreas.reduce((s, x) => s + x[1], 0)})</option>` +
      sortedAreas.map(([ar, cnt]) => `<option value="${esc(ar)}">${esc(ar)} (${cnt})</option>`).join("");
    areaSel.value = sortedAreas.some(([ar]) => ar === prevArea) ? prevArea : "ALL";
    AREA_FILTER = areaSel.value;

    // Individual city pills + Regular Only pill right beside them
    const regInCity = (CRM.customers || []).filter((c) => {
      const city = (c.city || "OTHER").toUpperCase();
      return c.is_regular && (CITY_FILTER === "ALL" || city === CITY_FILTER);
    }).length;
    const otherCities = (CRM.cities || []).filter((c) => c.city !== "VADODARA");
    const chipItems = [
      { key: "ALL", lbl: `All Cities (${k.total_customers || 0})` },
      { key: "VADODARA", lbl: `Vadodara (${k.vadodara_count || 0})` },
      ...otherCities.map((c) => ({ key: c.city, lbl: `${c.city} (${c.count})` })),
    ];
    $("crmCityChips").innerHTML = chipItems.map((ch) =>
      `<button type="button" class="cat-pill ${CITY_FILTER === ch.key ? "active" : ""}" data-citychip="${esc(ch.key)}">${esc(ch.lbl)}</button>`
    ).join("") +
      `<button type="button" class="cat-pill reg-pill ${REGULAR_FILTER === "ONLY" ? "active" : ""}" data-regchip="1" title="Show only Regular customers in this city">⭐ Regular Only (${regInCity})</button>`;
  }

  function filteredCustomers() {
    const q = ($("crmSearch").value || "").trim().toLowerCase();
    return (CRM.customers || []).filter((c) => {
      const city = (c.city || "OTHER").toUpperCase();
      const area = (c.area || "UNSPECIFIED").toUpperCase();
      if (CITY_FILTER !== "ALL" && city !== CITY_FILTER) return false;
      if (AREA_FILTER !== "ALL" && area !== AREA_FILTER) return false;
      if (REGULAR_FILTER === "ONLY" && !c.is_regular) return false;

      if (CALL_FILTER === "to_call_now" && !["due_callback", "missed_today", "to_call", "regular_due"].includes(c.queue_bucket)) return false;
      if (CALL_FILTER === "due_callback" && !c.is_due_callback) return false;
      if (CALL_FILTER === "today_missed" && c.today_status !== "today_missed") return false;
      if (CALL_FILTER === "today_picked" && c.today_status !== "today_picked") return false;
      if (CALL_FILTER === "let_know" && !c.let_us_know) return false;
      if (CALL_FILTER === "snoozed" && !c.is_snoozed) return false;
      if (CALL_FILTER === "regular" && !c.is_regular) return false;
      if (CALL_FILTER === "never_called" && c.today_status !== "not_called") return false;

      if (q) {
        const hay = `${c.firm_name} ${c.customer_name} ${c.phone_1} ${c.phone_2} ${c.phone_3} ${c.area} ${c.city} ${c.latest_remark}`.toLowerCase();
        if (!q.split(/\s+/).every((tok) => hay.includes(tok))) return false;
      }
      return true;
    });
  }

  function filteredNonCustomers() {
    const q = ($("crmSearch").value || "").trim().toLowerCase();
    return (CRM.non_customers || []).filter((n) => {
      if (NON_TYPE_FILTER !== "ALL" && (n.type || "Other") !== NON_TYPE_FILTER) return false;
      if (q) {
        const hay = `${n.type} ${n.person_name} ${n.description} ${n.phone_1} ${n.phone_2} ${n.area} ${n.remarks}`.toLowerCase();
        if (!q.split(/\s+/).every((tok) => hay.includes(tok))) return false;
      }
      return true;
    });
  }

  function callBadgeHtml(rec) {
    const caller = rec.last_called_by ? ` • ${esc(rec.last_called_by)}` : "";
    if (rec.is_due_callback) {
      return `<span class="call-badge cb-missed" style="background:rgba(220,38,38,0.14);color:var(--danger);border-color:rgba(220,38,38,0.4)">🔔 ${esc(rec.today_status_label)}</span>`;
    }
    if (rec.today_status === "today_missed") {
      const xCnt = rec.missed_today_count > 1 ? ` (${rec.missed_today_count}x)` : "";
      return `<span class="call-badge cb-missed">📵 Retry Today${xCnt}${caller}</span>`;
    }
    if (rec.today_status === "today_picked") {
      return `<span class="call-badge cb-picked">✅ ${esc(rec.today_status_label)}${caller}</span>`;
    }
    if (rec.is_snoozed) {
      return `<span class="call-badge cb-earlier">⏰ ${esc(rec.today_status_label)}</span>`;
    }
    if (rec.today_status === "called_earlier") {
      return `<span class="call-badge cb-earlier">Last: ${esc(rec.last_called_display)} (${rec.total_calls || 1}x)</span>`;
    }
    return `<span class="call-badge cb-none">⚪ Not Called</span>`;
  }

  function renderCustomerRow(rec) {
    const title = rec.firm_name || rec.customer_name || rec.id;
    const subName = rec.customer_name && rec.firm_name && rec.customer_name !== rec.firm_name ? rec.customer_name : "";
    const locTxt = `${rec.area || "-"} • ${rec.city || "-"}`;
    const histCount = (rec.call_history || []).length;

    let cardTone = "";
    if (rec.is_due_callback) cardTone = "card-due";
    else if (rec.today_status === "today_missed") cardTone = "card-missed";
    else if (rec.today_status === "today_picked") cardTone = "card-picked";
    else if (rec.is_snoozed) cardTone = "card-snoozed";
    else if (rec.is_regular) cardTone = "card-regular";

    const regBadge = rec.is_regular ? `<span class="grade-pill gp-reg">⭐ Regular</span>` : "";
    const lkBadge = rec.let_us_know ? `<span class="grade-pill gp-lk">💬 Will Let Us Know</span>` : "";
    const remarkLine = rec.latest_remark
      ? `<div class="crm-latest-line"><b>Remark:</b> ${esc(rec.latest_remark)}</div>`
      : "";

    return `
      <article class="crm-card ${cardTone}" data-kind="customer" data-id="${esc(rec.id)}" data-orig-reg="${rec.is_regular ? "1" : "0"}" data-draft-reg="${rec.is_regular ? "1" : "0"}" data-draft-action="">
        <div class="crm-card-top">
          <div class="crm-firm-row">
            <span class="crm-firm-name">${esc(title)}</span>
            ${subName ? `<span class="crm-contact-sub">(${esc(subName)})</span>` : ""}
            <span class="crm-contact-sub">📍 ${esc(locTxt)}</span>
            ${regBadge}
            ${lkBadge}
          </div>
          <div>${callBadgeHtml(rec)}</div>
        </div>

        <div class="crm-mid-row">
          <div class="crm-phones-row">${phoneChipsHtml(rec)}</div>
          ${remarkLine}
        </div>

        <div class="crm-call-bar">
          <input
            type="text"
            class="crm-remark-input"
            placeholder="Write remark (e.g. Call after 5 days, Order next week)..."
            value=""
          />
          <button type="button" class="btn btn-xs crm-choice" data-pick-action="picked" title="Select Picked Up (click Done / Save to confirm)">✅ Picked</button>
          <button type="button" class="btn btn-xs crm-choice" data-pick-action="missed" title="Select Didn't Pick Up (click Done / Save to confirm)">📵 Missed</button>
          <button type="button" class="btn btn-xs crm-choice" data-pick-action="ordered" title="Already Ordered — resurfaces in 14 days for one more call (click Done / Save)">📦 Already Ordered (+14d)</button>
          <button type="button" class="btn btn-xs crm-choice" data-pick-action="let_know" title="Customer said Will Let Us Know if required (click Done / Save)">💬 Will Let Us Know</button>
          <button type="button" class="btn btn-xs crm-choice" data-pick-action="snooze:5" title="Select Call after 5 days">+5d</button>
          <button type="button" class="btn btn-xs crm-choice" data-pick-action="snooze:7" title="Select Call next week (+7 days)">+7d</button>
          <span class="snooze-inline">
            <input type="number" min="1" max="180" class="snooze-days-input" placeholder="Days" title="Custom days to call again" />
          </span>
          <button type="button" class="btn btn-xs crm-choice ${rec.is_regular ? "selected" : ""}" data-pick-regular="1" title="Toggle Regular Customer (click Done / Save to confirm)">⭐ Regular</button>
          <button type="button" class="btn btn-xs btn-save-done" data-save-row="1" title="Save selected changes &amp; update queue">💾 Done / Save</button>
          <button type="button" class="btn btn-outline btn-xs" data-callhist="${esc(rec.id)}" title="Call History">🕒 ${histCount}</button>
          <button type="button" class="btn btn-outline btn-xs" data-editcontact="${esc(rec.id)}" title="Edit or Delete customer">✏️ Edit / Del</button>
        </div>
      </article>
    `;
  }

  function renderNonCustomerDirCard(rec) {
    const title = rec.person_name || rec.description || rec.id;
    const sub = rec.person_name && rec.description ? rec.description : "";
    const note = rec.remarks || rec.latest_remark || "";
    return `
      <article class="crm-card card-dir" data-kind="non_customer" data-id="${esc(rec.id)}">
        <div class="crm-card-top">
          <div class="crm-firm-row">
            <span class="grade-pill gp-type">${esc(rec.type || "Other")}</span>
            <span class="crm-firm-name">${esc(title)}</span>
          </div>
          <button type="button" class="btn btn-outline btn-xs" data-editcontact="${esc(rec.id)}">✏️ Edit</button>
        </div>
        ${sub ? `<div class="crm-contact-sub">${esc(sub)}</div>` : ""}
        ${rec.area ? `<div class="crm-contact-sub">📍 ${esc(rec.area)}</div>` : ""}
        <div class="crm-phones-row">${phoneChipsHtml(rec)}</div>
        ${note ? `<div class="crm-contact-sub"><b>Note:</b> ${esc(note)}</div>` : ""}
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
    $("crmAreaWrap").hidden = !isCustTab;
    $("crmCallWrap").hidden = !isCustTab;
    $("crmNonTypeChips").hidden = !isNonTab;
    $("crmList").hidden = isLogTab;
    $("crmLogWrap").hidden = !isLogTab;

    $("crmList").className = isNonTab ? "crm-noncust-grid" : "crm-list";

    if (isCustTab) {
      const list = filteredCustomers();
      const activeList = list.filter((c) => ["due_callback", "missed_today", "to_call", "regular_due"].includes(c.queue_bucket));
      const laterList = list.filter((c) => ["snoozed", "done_today"].includes(c.queue_bucket));

      $("crmShowingCount").textContent = `${activeList.length} to call • ${laterList.length} done/snoozed (${list.length} shown)`;

      if (!list.length) {
        $("crmList").innerHTML = `<div class="crm-empty card">No customers match this filter.</div>`;
        return;
      }

      if (CALL_FILTER === "ALL" && activeList.length && laterList.length) {
        $("crmList").innerHTML =
          activeList.map(renderCustomerRow).join("") +
          `<div class="crm-queue-divider">Done Today / Snoozed / Ordered Recently (${laterList.length}) — Shown Below</div>` +
          laterList.map(renderCustomerRow).join("");
      } else {
        $("crmList").innerHTML = list.map(renderCustomerRow).join("");
      }
    } else if (isNonTab) {
      const types = CRM.non_customer_types || [];
      $("crmNonTypeChips").innerHTML =
        `<button type="button" class="cat-pill ${NON_TYPE_FILTER === "ALL" ? "active" : ""}" data-nontype="ALL">All Types (${(CRM.non_customers || []).length})</button>` +
        types.map((t) => `<button type="button" class="cat-pill ${NON_TYPE_FILTER === t.type ? "active" : ""}" data-nontype="${esc(t.type)}">${esc(t.type)} (${t.count})</button>`).join("");
      const list = filteredNonCustomers();
      $("crmShowingCount").textContent = `${list.length} reference contacts (Tempo, Vendor, Cutter, Labour)`;
      $("crmList").innerHTML = list.length
        ? list.map(renderNonCustomerDirCard).join("")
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
            : ev.status === "ordered"
              ? `<span class="call-badge cb-picked">📦 Already Ordered</span>`
              : ev.status === "let_know"
                ? `<span class="call-badge cb-earlier">💬 Will Let Us Know</span>`
                : ev.status === "snooze"
                  ? `<span class="call-badge cb-earlier">⏰ Scheduled Later</span>`
                  : `<span class="call-badge cb-missed">📵 Didn't Pick Up</span>`}</td>
          <td>${esc(ev.remark || "-")}</td>
        </tr>
      `).join("") : `<tr><td colspan="6" style="text-align:center;padding:24px;color:var(--muted)">No calls logged yet for this filter.</td></tr>`;
    }
  }

  function syncCardDraftState(cardEl) {
    if (!cardEl) return;
    const act = cardEl.dataset.draftAction || "";
    const regChanged = (cardEl.dataset.draftReg || "0") !== (cardEl.dataset.origReg || "0");
    const rem = (cardEl.querySelector(".crm-remark-input")?.value || "").trim();
    const customDays = Number(cardEl.querySelector(".snooze-days-input")?.value || 0);
    const hasDraft = Boolean(act || regChanged || rem || customDays >= 1);
    cardEl.classList.toggle("has-draft", hasDraft);
    const saveBtn = cardEl.querySelector("[data-save-row]");
    if (saveBtn) saveBtn.classList.toggle("ready", hasDraft);
  }

  async function saveCardChanges(cardEl) {
    const kind = cardEl.dataset.kind;
    const id = cardEl.dataset.id;
    const act = cardEl.dataset.draftAction || "";
    const regChanged = (cardEl.dataset.draftReg || "0") !== (cardEl.dataset.origReg || "0");
    const draftReg = cardEl.dataset.draftReg === "1";
    const remark = (cardEl.querySelector(".crm-remark-input")?.value || "").trim();
    const customDays = Number(cardEl.querySelector(".snooze-days-input")?.value || 0);

    let status = "";
    let snoozeDays = null;

    if (act === "picked" || act === "missed") {
      status = act;
    } else if (act === "ordered") {
      status = "ordered";
      snoozeDays = customDays >= 1 ? customDays : 14;
    } else if (act === "let_know") {
      status = "let_know";
      snoozeDays = customDays >= 1 ? customDays : 7;
    } else if (act.startsWith("snooze:")) {
      status = "snooze";
      const d = act === "snooze:custom" ? customDays : Number(act.split(":")[1]);
      if (!d || d < 1) {
        toast("Enter number of days (e.g. 5 or 10)");
        cardEl.querySelector(".snooze-days-input")?.focus();
        return;
      }
      snoozeDays = d;
    } else if (customDays >= 1) {
      status = "snooze";
      snoozeDays = customDays;
    } else if (remark || regChanged) {
      status = "note";
    } else {
      toast("Select Picked / Missed / Ordered / Days or write a remark first, then click Done / Save");
      return;
    }

    const btns = cardEl.querySelectorAll("button");
    btns.forEach((b) => { b.disabled = true; });
    try {
      const payload = { kind, id, status, remark };
      if (snoozeDays !== null) payload.snooze_days = snoozeDays;
      if (regChanged) payload.is_regular = draftReg;

      const res = await fetch("/api/customers/call", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const json = await safeJson(res);
      if (!res.ok) {
        toast(json.error || "Failed to save");
        return;
      }
      await loadCustomers(true);
      if (status === "ordered") toast(`Saved: Already Ordered (+${snoozeDays}d)`);
      else if (status === "let_know") toast(`Saved: Will Let Us Know (+${snoozeDays}d)`);
      else if (status === "snooze") toast(`Saved: Call after ${snoozeDays} days`);
      else if (status === "picked") toast("Saved: Picked Up");
      else if (status === "missed") toast("Saved: Didn't Pick Up");
      else toast("Saved changes");
    } catch {
      toast("Network error saving update");
    } finally {
      btns.forEach((b) => { b.disabled = false; });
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
    $("cFollowUp").value = contactObj?.next_call_date || contactObj?.follow_up_date || "";
    $("cIsRegular").checked = !!contactObj?.is_regular;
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
      CRM_TAB = "customers";
      CALL_FILTER = card.dataset.crmkpi;
      $("crmCallFilter").value = CALL_FILTER;
      renderCrmContent();
    });

    $("crmSearch").addEventListener("input", () => renderCrmContent());
    $("crmAreaFilter").addEventListener("change", (e) => {
      AREA_FILTER = e.target.value;
      renderCrmContent();
    });
    $("crmCallFilter").addEventListener("change", (e) => {
      CALL_FILTER = e.target.value;
      renderCrmContent();
    });

    $("crmCityChips").addEventListener("click", (e) => {
      const regChip = e.target.closest("[data-regchip]");
      if (regChip) {
        REGULAR_FILTER = REGULAR_FILTER === "ONLY" ? "ALL" : "ONLY";
        populateCityAndAreaFilters();
        renderCrmContent();
        return;
      }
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
      const pickBtn = e.target.closest("[data-pick-action]");
      if (pickBtn) {
        const card = pickBtn.closest(".crm-card");
        const val = pickBtn.dataset.pickAction;
        const wasSelected = card.dataset.draftAction === val;
        card.dataset.draftAction = wasSelected ? "" : val;
        card.querySelectorAll("[data-pick-action]").forEach((b) => {
          b.classList.toggle("selected", b.dataset.pickAction === card.dataset.draftAction);
        });
        if (!wasSelected && val !== "snooze:custom") {
          const inp = card.querySelector(".snooze-days-input");
          if (inp) inp.value = "";
        }
        syncCardDraftState(card);
        return;
      }
      const regBtn = e.target.closest("[data-pick-regular]");
      if (regBtn) {
        const card = regBtn.closest(".crm-card");
        const nextReg = card.dataset.draftReg === "1" ? "0" : "1";
        card.dataset.draftReg = nextReg;
        regBtn.classList.toggle("selected", nextReg === "1");
        syncCardDraftState(card);
        return;
      }
      const saveBtn = e.target.closest("[data-save-row]");
      if (saveBtn) {
        saveCardChanges(saveBtn.closest(".crm-card"));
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

    // Highlight Done / Save when user types remark or custom days (no auto-submit!)
    $("crmList").addEventListener("input", (e) => {
      const card = e.target.closest(".crm-card");
      if (!card) return;
      if (e.target.classList?.contains("snooze-days-input")) {
        const val = Number(e.target.value || 0);
        if (val >= 1) {
          card.dataset.draftAction = "snooze:custom";
          card.querySelectorAll("[data-pick-action]").forEach((b) => b.classList.remove("selected"));
        } else if (card.dataset.draftAction === "snooze:custom") {
          card.dataset.draftAction = "";
        }
      }
      syncCardDraftState(card);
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
        is_regular: $("cIsRegular").checked,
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
