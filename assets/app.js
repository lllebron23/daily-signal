(() => {
  const CAT_LABELS = {
    politics: "政治",
    finance: "财经·股市",
    tech: "硬核技术",
    papers: "前沿论文",
  };

  const state = {
    dates: [],
    currentDate: null,
    data: null,
    category: "top",
    minImportance: 7,
    region: "all",
    search: "",
    expandAll: false,
    expandedIds: new Set(),
    focusedIndex: -1,
    fontStep: Number(localStorage.getItem("ds_font_step") || "1"),
  };

  const els = {
    updatedMeta: document.getElementById("updated-meta"),
    dateSelect: document.getElementById("date-select"),
    btnSearch: document.getElementById("btn-search"),
    btnExpandAll: document.getElementById("btn-expand-all"),
    btnFont: document.getElementById("btn-font"),
    btnTheme: document.getElementById("btn-theme"),
    searchBar: document.getElementById("search-bar"),
    searchInput: document.getElementById("search-input"),
    categoryTabs: document.getElementById("category-tabs"),
    previewBanner: document.getElementById("preview-banner"),
    importanceFilters: document.getElementById("importance-filters"),
    regionFilters: document.getElementById("region-filters"),
    storyList: document.getElementById("story-list"),
    footerStats: document.getElementById("footer-stats"),
  };

  function initTheme() {
    const saved = localStorage.getItem("ds_theme");
    const preferDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    const theme = saved || (preferDark ? "dark" : "light");
    document.documentElement.setAttribute("data-theme", theme);
  }

  function toggleTheme() {
    const cur = document.documentElement.getAttribute("data-theme");
    const next = cur === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("ds_theme", next);
  }

  function applyFontScale() {
    const scales = [0.94, 1, 1.08];
    const scale = scales[state.fontStep % scales.length];
    document.documentElement.style.setProperty("--font-scale", String(scale));
    localStorage.setItem("ds_font_step", String(state.fontStep % scales.length));
  }

  function itemKey(item) {
    const firstUrl = item.sources && item.sources[0] ? item.sources[0].url : item.id;
    return `${item.archiveDate || state.currentDate || "latest"}::${firstUrl}`;
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatRelativeTime(iso) {
    if (!iso) return "";
    const dt = new Date(iso);
    if (Number.isNaN(dt.getTime())) return "";
    const diffMin = Math.round((Date.now() - dt.getTime()) / 60000);
    if (diffMin < 0) return "";
    if (diffMin < 60) return `${diffMin}分钟前`;
    const diffH = Math.round(diffMin / 60);
    if (diffH < 48) return `${diffH}小时前`;
    return `${Math.round(diffH / 24)}天前`;
  }

  function getFilteredItems() {
    if (!state.data || !Array.isArray(state.data.items)) return [];
    const q = state.search.trim().toLowerCase();

    let list = state.data.items.filter((item) => {
      if (state.category !== "top" && item.category !== state.category) return false;
      if ((item.importance || 0) < state.minImportance) return false;
      if (state.region !== "all") {
        const r = item.region || "";
        if (!r.includes(state.region)) return false;
      }
      if (q) {
        const hay = [
          item.title,
          item.lead,
          item.summary,
          ...(item.article || []),
          ...(item.key_points || []),
          item.ai_commentary,
          item.why_it_matters,
          ...(item.impacts || []).map((im) => `${im.target} ${im.direction} ${im.detail}`),
          item.topic,
          item.region,
          ...(item.sources || []).map((s) => s.name),
        ]
          .join(" ")
          .toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    list.sort((a, b) => (b.importance || 0) - (a.importance || 0));
    return list;
  }

  function updateTabCounts() {
    const items = (state.data && state.data.items) || [];
    const counts = { top: items.length, politics: 0, finance: 0, tech: 0, papers: 0 };
    for (const it of items) {
      if (counts[it.category] !== undefined) counts[it.category] += 1;
    }
    for (const [k, v] of Object.entries(counts)) {
      const el = document.getElementById(`count-${k}`);
      if (el) el.textContent = v > 0 ? String(v) : "";
    }
  }

  function impactClass(dir) {
    if (dir === "利好") return "dir-pos";
    if (dir === "利空") return "dir-neg";
    if (dir === "长期重塑") return "dir-shift";
    return "dir-neutral";
  }

  function renderStories() {
    const items = getFilteredItems();
    state.focusedIndex = -1;

    if (!items.length) {
      els.storyList.innerHTML = `<div class="empty-state">当前筛选条件下暂无条目，可以放宽重要度或地区筛选。</div>`;
      return;
    }

    els.storyList.innerHTML = items
      .map((item, idx) => {
        const key = itemKey(item);
        const isExpanded = state.expandAll || state.expandedIds.has(key);
        const imp = Math.min(Math.max(Number(item.importance || 7), 7), 10);
        const relTime = formatRelativeTime(item.published_at);
        const showCat = state.category === "top" ? `<span class="meta-cat">${escapeHtml(CAT_LABELS[item.category] || item.category)}</span>` : "";
        const sourceCount = (item.sources || []).length;
        const leadText = item.lead || item.summary || "";

        const sourcesHtml = (item.sources || [])
          .map(
            (s) =>
              `<a class="source-link" href="${escapeHtml(s.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(s.name)} ↗</a>`
          )
          .join("");

        // Deep article paragraphs (fallback cleanly to summary for older archive dates)
        const paras = Array.isArray(item.article) && item.article.length
          ? item.article
          : item.summary
          ? [item.summary]
          : [];
        const articleHtml = paras
          .map((p) => `<p class="story-para">${escapeHtml(p)}</p>`)
          .join("");

        // Key points list
        const kps = Array.isArray(item.key_points) ? item.key_points.filter(Boolean) : [];
        const keyPointsHtml = kps.length
          ? `<div class="story-block">
               <div class="block-label">核心要点</div>
               <ul class="key-points">${kps.map((k) => `<li>${escapeHtml(k)}</li>`).join("")}</ul>
             </div>`
          : "";

        // AI deep commentary
        const commentary = item.ai_commentary || item.why_it_matters || "";
        const commentaryHtml = commentary
          ? `<div class="story-commentary">
               <div class="block-label accent">AI 深度点评</div>
               <p>${escapeHtml(commentary)}</p>
             </div>`
          : "";

        // Structured impact analysis
        const impacts = Array.isArray(item.impacts) ? item.impacts : [];
        const impactsHtml = impacts.length
          ? `<div class="story-block">
               <div class="block-label">影响传导 · 会影响什么</div>
               <div class="impact-list">
                 ${impacts
                   .map(
                     (im) => `
                   <div class="impact-item">
                     <div class="impact-head">
                       <span class="impact-target">${escapeHtml(im.target)}</span>
                       <span class="impact-dir ${impactClass(im.direction)}">${escapeHtml(im.direction)}</span>
                     </div>
                     <p class="impact-detail">${escapeHtml(im.detail)}</p>
                   </div>`
                   )
                   .join("")}
               </div>
             </div>`
          : "";

        return `
          <article class="story ${isExpanded ? "expanded" : ""}" data-key="${escapeHtml(key)}" data-idx="${idx}">
            <div class="story-head" data-action="toggle">
              <div class="story-main">
                <div class="story-meta">
                  ${item.archiveDate ? `<strong>${escapeHtml(item.archiveDate.slice(5))}</strong>` : ""}
                  <span class="badge-imp imp-${imp}">重要度 ${imp}</span>
                  <span class="meta-topic">${escapeHtml(item.topic || "")}</span>
                  <span class="meta-region">${escapeHtml(item.region || "")}</span>
                  ${showCat}
                  ${sourceCount > 1 ? `<span class="meta-time">${sourceCount}个信源</span>` : ""}
                  ${relTime ? `<span class="meta-time">${escapeHtml(relTime)}</span>` : ""}
                </div>
                <h2 class="story-title">${escapeHtml(item.title)}</h2>
                ${leadText ? `<p class="story-lead">${escapeHtml(leadText)}</p>` : ""}
              </div>
            </div>
            <div class="story-body ${isExpanded ? "" : "hidden"}">
              <div class="story-article">${articleHtml}</div>
              ${keyPointsHtml}
              ${commentaryHtml}
              ${impactsHtml}
              <div class="story-sources-wrap">
                <span class="sources-label">原文信源</span>
                <div class="story-sources">${sourcesHtml}</div>
              </div>
            </div>
          </article>
        `;
      })
      .join("");
  }

  function renderHeaderMeta() {
    if (!state.data) return;
    const d = state.data;
    const gen = d.generated_at ? d.generated_at.replace("T", " ").slice(0, 16) : d.date;
    els.updatedMeta.textContent = `更新于 ${gen}`;

    const stats = d.stats || {};
    const modeLabel = d.mode === "llm_curated" ? `AI 精筛 (${d.model})` : "原始抓取预览模式（未启用 AI）";
    els.footerStats.textContent = `${modeLabel} · 原始 ${stats.raw_count || 0} 条 → 精选 ${stats.curated_count || 0} 条 · 活跃信源 ${stats.sources_ok || 0}/${stats.sources_total || 0}`;

    if (d.period) {
      els.updatedMeta.textContent = d.period;
      els.footerStats.textContent = d.period + " · 去重后 " + d.items.length + " 条";
    }
    if (d.mode !== "llm_curated") {
      els.previewBanner.classList.remove("hidden");
      els.previewBanner.innerHTML =
        "当前为<strong>未启用 LLM 的原始预览数据</strong>。在项目根目录复制 <code>.env.example</code> 为 <code>.env</code> 填入你的 API Key，运行 <code>python scripts/build.py</code> 即可启用全中文 AI 精筛、去重与影响解读。";
    } else {
      els.previewBanner.classList.add("hidden");
    }
  }

  let requestId = 0;

  async function fetchIssue(date) {
    const resp = await fetch(`data/${date || "latest"}.json?t=${Date.now()}`);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const issue = await resp.json();
    if (!Array.isArray(issue.items)) throw new Error("简报格式异常");
    return issue;
  }

  async function recentIssues() {
    const dates = state.dates.slice(0, 3);
    const results = await Promise.allSettled(dates.map(fetchIssue));
    const issues = results.filter(r => r.status === "fulfilled").map(r => r.value);
    if (!issues.length) return fetchIssue(null);
    const seen = new Set();
    const items = [];
    for (const issue of issues) {
      for (const item of issue.items) {
        const key = item.sources?.[0]?.url || item.title;
        if (seen.has(key)) continue;
        seen.add(key);
        items.push({ ...item, archiveDate: issue.date });
      }
    }
    const missing = dates.filter((_, i) => results[i].status === "rejected");
    return { ...issues[0], items, missing,
      period: issues.map(i => i.date.slice(5)).join(" · ") };
  }

  async function loadBriefing(dateStr) {
    const id = ++requestId;
    state.currentDate = dateStr;
    state.data = null;
    els.storyList.textContent = "正在加载简报…";
    els.updatedMeta.textContent = "";
    els.previewBanner.classList.add("hidden");
    try {
      const data = await (dateStr === "recent" ? recentIssues() : fetchIssue(dateStr));
      if (id !== requestId) return;
      state.data = data;
      state.expandedIds.clear();
      renderHeaderMeta();
      if (data.missing?.length) {
        els.previewBanner.textContent = data.missing.join("、") + " 暂时加载失败，请刷新重试。";
        els.previewBanner.classList.remove("hidden");
      }
      updateTabCounts();
      renderStories();
    } catch (err) {
      if (id !== requestId) return;
      updateTabCounts();
      els.storyList.innerHTML = `<div class="empty-state">加载简报数据失败（${escapeHtml(err.message)}）。请刷新重试。</div>`;
    }
  }

  async function init() {
    initTheme();
    applyFontScale();

    try {
      const idxResp = await fetch(`data/index.json?t=${Date.now()}`);
      if (idxResp.ok) {
        const idx = await idxResp.json();
        state.dates = idx.dates || [];
        els.dateSelect.innerHTML = '<option value="recent">近三期热点</option>' + state.dates
          .map((d) => `<option value="${escapeHtml(d)}">${escapeHtml(d)}</option>`)
          .join("");
        await loadBriefing(state.dates.length ? "recent" : null);
      } else {
        await loadBriefing(null);
      }
    } catch {
      await loadBriefing(null);
    }
  }

  // Event bindings
  els.dateSelect.addEventListener("change", () => {
    loadBriefing(els.dateSelect.value);
  });

  els.btnTheme.addEventListener("click", toggleTheme);

  els.btnFont.addEventListener("click", () => {
    state.fontStep = (state.fontStep + 1) % 3;
    applyFontScale();
  });

  els.btnExpandAll.addEventListener("click", () => {
    state.expandAll = !state.expandAll;
    els.btnExpandAll.classList.toggle("active", state.expandAll);
    renderStories();
  });

  els.btnSearch.addEventListener("click", () => {
    const hidden = els.searchBar.classList.toggle("hidden");
    els.btnSearch.classList.toggle("active", !hidden);
    if (!hidden) {
      els.searchInput.focus();
    } else {
      state.search = "";
      els.searchInput.value = "";
      renderStories();
    }
  });

  els.searchInput.addEventListener("input", () => {
    state.search = els.searchInput.value;
    renderStories();
  });

  els.categoryTabs.addEventListener("click", (e) => {
    const btn = e.target.closest(".tab");
    if (!btn) return;
    state.category = btn.dataset.cat;
    els.categoryTabs.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t === btn));
    renderStories();
  });

  els.importanceFilters.addEventListener("click", (e) => {
    const chip = e.target.closest(".chip");
    if (!chip) return;
    state.minImportance = Number(chip.dataset.minImp);
    els.importanceFilters.querySelectorAll(".chip").forEach((c) => c.classList.toggle("active", c === chip));
    renderStories();
  });

  els.regionFilters.addEventListener("click", (e) => {
    const chip = e.target.closest(".chip");
    if (!chip) return;
    state.region = chip.dataset.region;
    els.regionFilters.querySelectorAll(".chip").forEach((c) => c.classList.toggle("active", c === chip));
    renderStories();
  });

  els.storyList.addEventListener("click", (e) => {
    if (e.target.closest("a")) return;
    const article = e.target.closest(".story");
    if (!article) return;
    const key = article.dataset.key;

    if (e.target.closest('[data-action="toggle"]')) {
      const body = article.querySelector(".story-body");
      const willOpen = body.classList.contains("hidden");
      body.classList.toggle("hidden", !willOpen);
      article.classList.toggle("expanded", willOpen);
      if (willOpen) {
        state.expandedIds.add(key);
      } else {
        state.expandedIds.delete(key);
      }
    }
  });

  // Keyboard navigation
  document.addEventListener("keydown", (e) => {
    const inInput = ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName);
    if (e.key === "Escape" && !els.searchBar.classList.contains("hidden")) {
      els.searchBar.classList.add("hidden");
      els.btnSearch.classList.remove("active");
      state.search = "";
      els.searchInput.value = "";
      renderStories();
      return;
    }
    if (inInput) return;

    if (e.key === "/") {
      e.preventDefault();
      els.searchBar.classList.remove("hidden");
      els.btnSearch.classList.add("active");
      els.searchInput.focus();
      return;
    }
    if (e.key === "e") {
      els.btnExpandAll.click();
      return;
    }
    if (["1", "2", "3", "4", "5"].includes(e.key)) {
      const idx = Number(e.key) - 1;
      const tab = els.categoryTabs.querySelectorAll(".tab")[idx];
      if (tab) tab.click();
      return;
    }

    const cards = Array.from(els.storyList.querySelectorAll(".story"));
    if (!cards.length) return;
    if (e.key === "j" || e.key === "k") {
      e.preventDefault();
      cards.forEach((c) => c.classList.remove("focused"));
      if (e.key === "j") state.focusedIndex = Math.min(state.focusedIndex + 1, cards.length - 1);
      else state.focusedIndex = Math.max(state.focusedIndex - 1, 0);
      const target = cards[state.focusedIndex];
      target.classList.add("focused");
      target.scrollIntoView({ behavior: "smooth", block: "center" });
    } else if (e.key === "Enter" && state.focusedIndex >= 0 && cards[state.focusedIndex]) {
      const head = cards[state.focusedIndex].querySelector('[data-action="toggle"]');
      if (head) head.click();
    }
  });

  init();
})();
