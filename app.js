"use strict";

(() => {
  const PAGE_SIZE = 50;

  const state = {
    snapshot: null,
    activeTab: "companies",
    companySort: { key: "total_open_roles", dir: "desc" },
    companySearch: "",
    companyAts: "",
    companyLlms: "",
    jobSearch: "",
    jobCompany: "",
    jobWorkplace: "",
    jobTech: "",
    jobSalaryOnly: false,
    jobPage: 1,
  };

  function safeUrl(raw) {
    if (typeof raw !== "string") {
      return "";
    }
    const trimmed = raw.trim();
    if (trimmed.startsWith("https://") || trimmed.startsWith("http://")) {
      return trimmed;
    }
    return "";
  }

  function clearNode(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function makeEl(tag, className, text) {
    const node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (text !== undefined && text !== null) {
      node.textContent = String(text);
    }
    return node;
  }

  function makeExternalLink(url, label, className) {
    const clean = safeUrl(url);
    if (!clean) {
      return makeEl("span", "company-domain", "—");
    }
    const a = makeEl("a", className || "", label);
    a.href = clean;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    return a;
  }

  function fmtNum(n) {
    return typeof n === "number" && Number.isFinite(n) ? n.toLocaleString("en-US") : "—";
  }

  function fmtUsdK(val) {
    if (typeof val !== "number" || !Number.isFinite(val)) {
      return "";
    }
    return val >= 1000 ? `$${Math.round(val / 1000).toLocaleString("en-US")}K` : `$${val.toLocaleString("en-US")}`;
  }

  function fmtUsdRange(minVal, maxVal) {
    const minStr = fmtUsdK(minVal);
    const maxStr = fmtUsdK(maxVal);
    if (minStr && maxStr) {
      return `${minStr}–${maxStr}`;
    }
    return minStr || maxStr || "—";
  }

  function switchTab(tabName) {
    state.activeTab = tabName;
    const buttons = document.querySelectorAll(".tab-btn");
    buttons.forEach((btn) => {
      const isMatch = btn.dataset.tab === tabName;
      btn.classList.toggle("active", isMatch);
      btn.setAttribute("aria-selected", isMatch ? "true" : "false");
    });

    const panels = {
      companies: document.getElementById("panel-companies"),
      jobs: document.getElementById("panel-jobs"),
      tech: document.getElementById("panel-tech"),
    };
    Object.entries(panels).forEach(([key, panel]) => {
      if (!panel) {
        return;
      }
      const active = key === tabName;
      panel.classList.toggle("active", active);
      panel.hidden = !active;
    });
  }

  function jumpToTechJobs(techName) {
    const techSelect = document.getElementById("job-tech-filter");
    if (techSelect) {
      techSelect.value = techName;
    }
    state.jobTech = techName;
    state.jobPage = 1;
    switchTab("jobs");
    renderJobsTable();
  }

  function renderKpis() {
    const snap = state.snapshot;
    if (!snap) {
      return;
    }
    const t = snap.totals;
    document.getElementById("refresh-pill").textContent = `Updated ${snap.generated_at}`;
    document.getElementById("kpi-total-roles").textContent = fmtNum(t.total_open_roles);
    document.getElementById("kpi-total-roles-sub").textContent = `Across ${t.companies_count} live ATS boards`;
    document.getElementById("kpi-sampled-jobs").textContent = fmtNum(t.sampled_jobs);
    document.getElementById("kpi-sampled-jobs-sub").textContent = `${fmtNum(t.salary_disclosed_jobs)} with salary bands`;
    document.getElementById("kpi-remote-pct").textContent = `${t.remote_share_pct}%`;
    document.getElementById("kpi-remote-sub").textContent = `${t.hybrid_share_pct}% hybrid · ${t.onsite_share_pct}% onsite`;
    document.getElementById("kpi-salary-pct").textContent = `${t.salary_disclosed_pct}%`;
    document.getElementById("kpi-salary-sub").textContent = `Median ${fmtUsdRange(t.median_min_usd, t.median_max_usd)} USD`;
    document.getElementById("kpi-llms-pct").textContent = `${t.llms_txt_pct}%`;
    document.getElementById("kpi-llms-sub").textContent = `${t.llms_txt_count}/${t.companies_count} domains · ${t.dmarc_pct}% DMARC`;
  }

  function updateSortHeaders() {
    document.querySelectorAll("#companies-table .sort-btn").forEach((btn) => {
      const key = btn.dataset.sort;
      const baseText = btn.textContent.replace(/ [↑↓]$/, "");
      if (key === state.companySort.key) {
        btn.classList.add("active-sort");
        btn.textContent = `${baseText} ${state.companySort.dir === "asc" ? "↑" : "↓"}`;
      } else {
        btn.classList.remove("active-sort");
        btn.textContent = baseText;
      }
    });
  }

  function renderCompaniesTable() {
    const tbody = document.getElementById("companies-tbody");
    clearNode(tbody);
    if (!state.snapshot) {
      return;
    }

    const q = state.companySearch.trim().toLowerCase();
    const filtered = state.snapshot.companies.filter((c) => {
      if (state.companyAts && c.ats_provider !== state.companyAts) {
        return false;
      }
      if (state.companyLlms === "yes" && !c.has_llms_txt) {
        return false;
      }
      if (state.companyLlms === "no" && c.has_llms_txt) {
        return false;
      }
      if (q) {
        const hay = [
          c.company,
          c.domain,
          c.ats_provider,
          ...(c.top_job_tech_stack || []),
          ...(c.web_tech_stack || []),
        ]
          .join(" ")
          .toLowerCase();
        if (!hay.includes(q)) {
          return false;
        }
      }
      return true;
    });

    const { key, dir } = state.companySort;
    const mult = dir === "asc" ? 1 : -1;
    filtered.sort((a, b) => {
      const va = a[key];
      const vb = b[key];
      if (va === null || va === undefined) {
        return 1;
      }
      if (vb === null || vb === undefined) {
        return -1;
      }
      if (typeof va === "boolean" && typeof vb === "boolean") {
        return (Number(va) - Number(vb)) * mult;
      }
      if (typeof va === "number" && typeof vb === "number") {
        return (va - vb) * mult;
      }
      return String(va).localeCompare(String(vb)) * mult;
    });

    if (filtered.length === 0) {
      const tr = makeEl("tr");
      const td = makeEl("td", "", "No matching companies found.");
      td.colSpan = 11;
      tr.appendChild(td);
      tbody.appendChild(tr);
      return;
    }

    filtered.forEach((c) => {
      const tr = makeEl("tr");

      const tdName = makeEl("td");
      const wrap = makeEl("div", "company-cell");
      wrap.appendChild(makeEl("span", "company-name", c.company));
      wrap.appendChild(makeEl("span", "company-domain", `${c.domain} · ${c.email_provider}`));
      tdName.appendChild(wrap);
      tr.appendChild(tdName);

      const tdAts = makeEl("td");
      const atsCls = `badge badge-${String(c.ats_provider || "").toLowerCase()}`;
      tdAts.appendChild(makeEl("span", atsCls, c.ats_provider));
      tr.appendChild(tdAts);

      tr.appendChild(makeEl("td", "num", fmtNum(c.total_open_roles)));
      tr.appendChild(makeEl("td", "num", fmtNum(c.sampled_jobs)));
      tr.appendChild(makeEl("td", "num", `${Number(c.remote_share_pct).toFixed(1)}%`));
      tr.appendChild(makeEl("td", "num", `${Number(c.salary_disclosed_pct).toFixed(1)}%`));
      tr.appendChild(makeEl("td", "num", fmtUsdRange(c.median_min_usd, c.median_max_usd)));

      const tdStack = makeEl("td");
      const chips = makeEl("div", "chip-list");
      (c.top_job_tech_stack || []).slice(0, 4).forEach((tech) => {
        const chip = makeEl("button", "chip-btn", tech);
        chip.type = "button";
        chip.addEventListener("click", () => jumpToTechJobs(tech));
        chips.appendChild(chip);
      });
      tdStack.appendChild(chips);
      tr.appendChild(tdStack);

      const tdLlms = makeEl("td");
      tdLlms.appendChild(makeEl("span", c.has_llms_txt ? "badge badge-yes" : "badge badge-no", c.has_llms_txt ? "Yes" : "No"));
      tr.appendChild(tdLlms);

      const tdDmarc = makeEl("td");
      const dmarcText = c.has_dmarc ? (c.dmarc_policy ? c.dmarc_policy : "Yes") : "No";
      tdDmarc.appendChild(makeEl("span", c.has_dmarc ? "badge badge-yes" : "badge badge-no", dmarcText));
      tr.appendChild(tdDmarc);

      const tdBoard = makeEl("td");
      tdBoard.appendChild(makeExternalLink(c.board_url, "Board ↗"));
      tr.appendChild(tdBoard);

      tbody.appendChild(tr);
    });
  }

  function populateJobFilters() {
    const snap = state.snapshot;
    if (!snap) {
      return;
    }

    const compSelect = document.getElementById("job-company-filter");
    snap.companies.forEach((c) => {
      const opt = makeEl("option", "", `${c.company} (${c.sampled_jobs})`);
      opt.value = c.company;
      compSelect.appendChild(opt);
    });

    const techCounts = new Map();
    snap.jobs.forEach((j) => {
      (j.tech || []).forEach((t) => {
        techCounts.set(t, (techCounts.get(t) || 0) + 1);
      });
    });
    const sortedTech = Array.from(techCounts.entries()).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
    const techSelect = document.getElementById("job-tech-filter");
    sortedTech.forEach(([tech, count]) => {
      const opt = makeEl("option", "", `${tech} (${count})`);
      opt.value = tech;
      techSelect.appendChild(opt);
    });
  }

  function renderJobsTable() {
    const tbody = document.getElementById("jobs-tbody");
    clearNode(tbody);
    if (!state.snapshot) {
      return;
    }

    const q = state.jobSearch.trim().toLowerCase();
    const matches = state.snapshot.jobs.filter((j) => {
      if (state.jobCompany && j.company !== state.jobCompany) {
        return false;
      }
      if (state.jobWorkplace && j.workplace !== state.jobWorkplace) {
        return false;
      }
      if (state.jobTech && !(j.tech || []).includes(state.jobTech)) {
        return false;
      }
      if (state.jobSalaryOnly && !j.salary) {
        return false;
      }
      if (q) {
        const hay = [j.title, j.company, j.dept, j.loc, j.seniority, ...(j.tech || [])]
          .join(" ")
          .toLowerCase();
        if (!hay.includes(q)) {
          return false;
        }
      }
      return true;
    });

    const totalPages = Math.max(1, Math.ceil(matches.length / PAGE_SIZE));
    if (state.jobPage > totalPages) {
      state.jobPage = totalPages;
    }
    const start = (state.jobPage - 1) * PAGE_SIZE;
    const pageRows = matches.slice(start, start + PAGE_SIZE);

    document.getElementById("jobs-count-label").textContent =
      `Showing ${fmtNum(pageRows.length)} of ${fmtNum(matches.length)} matching roles (${fmtNum(state.snapshot.jobs.length)} sampled)`;
    document.getElementById("jobs-page-label").textContent = `Page ${state.jobPage} / ${totalPages}`;
    document.getElementById("jobs-prev-btn").disabled = state.jobPage <= 1;
    document.getElementById("jobs-next-btn").disabled = state.jobPage >= totalPages;

    if (pageRows.length === 0) {
      const tr = makeEl("tr");
      const td = makeEl("td", "", "No matching roles found. Try widening your search or clearing filters.");
      td.colSpan = 7;
      tr.appendChild(td);
      tbody.appendChild(tr);
      return;
    }

    pageRows.forEach((j) => {
      const tr = makeEl("tr");

      const tdRole = makeEl("td");
      const wrap = makeEl("div", "company-cell");
      wrap.appendChild(makeEl("span", "company-name", j.title));
      const meta = [j.dept || "General", j.published || ""].filter(Boolean).join(" · ");
      wrap.appendChild(makeEl("span", "company-domain", meta));
      tdRole.appendChild(wrap);
      tr.appendChild(tdRole);

      tr.appendChild(makeEl("td", "", j.company));

      const tdLoc = makeEl("td");
      const locWrap = makeEl("div", "company-cell");
      locWrap.appendChild(makeEl("span", "", j.loc || "Unspecified"));
      const wpBadge = makeEl("span", `badge badge-${j.workplace || "onsite"}`, j.workplace || "unspecified");
      locWrap.appendChild(wpBadge);
      tdLoc.appendChild(locWrap);
      tr.appendChild(tdLoc);

      tr.appendChild(makeEl("td", "", String(j.seniority || "mid").replace("_", " / ")));

      const tdSal = makeEl("td");
      if (j.salary) {
        tdSal.appendChild(makeEl("span", "badge badge-salary", j.salary));
      } else {
        tdSal.appendChild(makeEl("span", "company-domain", "—"));
      }
      tr.appendChild(tdSal);

      const tdTech = makeEl("td");
      const chips = makeEl("div", "chip-list");
      (j.tech || []).slice(0, 5).forEach((tech) => {
        const chip = makeEl("button", "chip-btn", tech);
        chip.type = "button";
        chip.addEventListener("click", () => {
          state.jobTech = tech;
          state.jobPage = 1;
          document.getElementById("job-tech-filter").value = tech;
          renderJobsTable();
        });
        chips.appendChild(chip);
      });
      tdTech.appendChild(chips);
      tr.appendChild(tdTech);

      const tdApply = makeEl("td");
      tdApply.appendChild(makeExternalLink(j.url, "Apply ↗"));
      tr.appendChild(tdApply);

      tbody.appendChild(tr);
    });
  }

  function renderCharts() {
    const snap = state.snapshot;
    if (!snap) {
      return;
    }

    const techContainer = document.getElementById("tech-bars");
    clearNode(techContainer);
    const maxTech = Math.max(1, ...(snap.top_tech_demand || []).map((x) => x.count));
    (snap.top_tech_demand || []).forEach((item) => {
      const btn = makeEl("button", "bar-row clickable");
      btn.type = "button";
      btn.addEventListener("click", () => jumpToTechJobs(item.tech));

      btn.appendChild(makeEl("span", "bar-label", item.tech));
      const track = makeEl("div", "bar-track");
      const fill = makeEl("div", "bar-fill");
      fill.style.width = `${Math.max(4, Math.round((item.count / maxTech) * 100))}%`;
      track.appendChild(fill);
      btn.appendChild(track);
      btn.appendChild(makeEl("span", "bar-val", `${item.count} (${item.share_pct}%)`));
      techContainer.appendChild(btn);
    });

    const deptContainer = document.getElementById("dept-bars");
    clearNode(deptContainer);
    const maxDept = Math.max(1, ...(snap.department_breakdown || []).map((x) => x.count));
    (snap.department_breakdown || []).forEach((item) => {
      const row = makeEl("div", "bar-row");
      row.appendChild(makeEl("span", "bar-label", item.department));
      const track = makeEl("div", "bar-track");
      const fill = makeEl("div", "bar-fill bar-fill-dept");
      fill.style.width = `${Math.max(4, Math.round((item.count / maxDept) * 100))}%`;
      track.appendChild(fill);
      row.appendChild(track);
      row.appendChild(makeEl("span", "bar-val", `${item.count} (${item.share_pct}%)`));
      deptContainer.appendChild(row);
    });

    const wpContainer = document.getElementById("workplace-breakdown");
    clearNode(wpContainer);
    const t = snap.totals;
    [
      { label: "Remote", val: `${t.remote_share_pct}%`, sub: `${fmtNum(t.remote_jobs)} roles` },
      { label: "Hybrid", val: `${t.hybrid_share_pct}%`, sub: `${fmtNum(t.hybrid_jobs)} roles` },
      { label: "Onsite", val: `${t.onsite_share_pct}%`, sub: `${fmtNum(t.onsite_jobs)} roles` },
    ].forEach((entry) => {
      const box = makeEl("div", "mini-stat");
      box.appendChild(makeEl("span", "", entry.label));
      box.appendChild(makeEl("strong", "", entry.val));
      box.appendChild(makeEl("span", "", entry.sub));
      wpContainer.appendChild(box);
    });
  }

  function bindEvents() {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });

    document.querySelectorAll("#companies-table .sort-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.dataset.sort;
        if (state.companySort.key === key) {
          state.companySort.dir = state.companySort.dir === "desc" ? "asc" : "desc";
        } else {
          state.companySort.key = key;
          state.companySort.dir = key === "company" || key === "ats_provider" ? "asc" : "desc";
        }
        updateSortHeaders();
        renderCompaniesTable();
      });
    });

    document.getElementById("company-search").addEventListener("input", (e) => {
      state.companySearch = e.target.value;
      renderCompaniesTable();
    });
    document.getElementById("company-ats-filter").addEventListener("change", (e) => {
      state.companyAts = e.target.value;
      renderCompaniesTable();
    });
    document.getElementById("company-llms-filter").addEventListener("change", (e) => {
      state.companyLlms = e.target.value;
      renderCompaniesTable();
    });

    document.getElementById("job-search").addEventListener("input", (e) => {
      state.jobSearch = e.target.value;
      state.jobPage = 1;
      renderJobsTable();
    });
    document.getElementById("job-company-filter").addEventListener("change", (e) => {
      state.jobCompany = e.target.value;
      state.jobPage = 1;
      renderJobsTable();
    });
    document.getElementById("job-workplace-filter").addEventListener("change", (e) => {
      state.jobWorkplace = e.target.value;
      state.jobPage = 1;
      renderJobsTable();
    });
    document.getElementById("job-tech-filter").addEventListener("change", (e) => {
      state.jobTech = e.target.value;
      state.jobPage = 1;
      renderJobsTable();
    });
    document.getElementById("job-salary-only").addEventListener("change", (e) => {
      state.jobSalaryOnly = e.target.checked;
      state.jobPage = 1;
      renderJobsTable();
    });
    document.getElementById("job-reset-btn").addEventListener("click", () => {
      state.jobSearch = "";
      state.jobCompany = "";
      state.jobWorkplace = "";
      state.jobTech = "";
      state.jobSalaryOnly = false;
      state.jobPage = 1;
      document.getElementById("job-search").value = "";
      document.getElementById("job-company-filter").value = "";
      document.getElementById("job-workplace-filter").value = "";
      document.getElementById("job-tech-filter").value = "";
      document.getElementById("job-salary-only").checked = false;
      renderJobsTable();
    });

    document.getElementById("jobs-prev-btn").addEventListener("click", () => {
      if (state.jobPage > 1) {
        state.jobPage -= 1;
        renderJobsTable();
      }
    });
    document.getElementById("jobs-next-btn").addEventListener("click", () => {
      state.jobPage += 1;
      renderJobsTable();
    });
  }

  async function init() {
    bindEvents();
    try {
      const resp = await fetch("./data/radar_snapshot.json", { cache: "no-store" });
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status} loading radar_snapshot.json`);
      }
      state.snapshot = await resp.json();
      renderKpis();
      updateSortHeaders();
      renderCompaniesTable();
      populateJobFilters();
      renderJobsTable();
      renderCharts();
    } catch (err) {
      const banner = document.getElementById("error-banner");
      banner.classList.remove("hidden");
      banner.textContent =
        `Could not load ./data/radar_snapshot.json (${err.message}). ` +
        `If opening locally via file://, run "python -m http.server 8000" in the repository root and visit http://localhost:8000/.`;
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
