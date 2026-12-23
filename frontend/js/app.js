/** 主应用控制器：导航路由、全局参数栏、通通配置与手机端H5扫码弹窗 */
import { apiGet, apiPost, clearApiCache, copyText, prefetchApi, qs, toast } from "./api.js";
import { disposeAllCharts } from "./charts.js";
import { initDrawer } from "./drawer.js";
import { renderAnalyticsPage, renderReportsPage, renderResearchPage } from "./pages_analytics.js";
import { renderDashboardPage, renderIntakePage, renderQualityPage } from "./pages_core.js";
import { AppState, queryParams } from "./state.js";

const PAGE_META = {
  dashboard: ["区域预警工作台", "跨用户区域共性隐患监控、网格热力矩阵与现场处置闭环"],
  intake: ["数据接入与口述补录", "14列管厅日报与人工台账双源融合 · 装维群消息 AI 一键拆单补录"],
  quality: ["质量核验与区域字典", "跨县同名村防串区校正 · 跨表无账号疑似重复拆分 · 城乡字典维护"],
  analytics: ["多维趋势与城乡研判", "农村外力施工/无人机 vs 城区老旧小区老化 · 6时段潮汐 · 三路文本语义实验"],
  research: ["预警需求调研与基线", "区支撑真实痛点调研 · 全链路去噪漏斗 · 7天5起阈值灵敏度推演与回放"],
  reports: ["报告中心与整治导出", "每日研判快报 · 周期治理报告（PDF打印） · 多 Sheet Excel 整治清单"],
};

function updateAiIndicator(ai) {
  const dot = document.getElementById("aiStatusDot");
  const txt = document.getElementById("aiStatusText");
  if (!ai || !dot || !txt) return;
  if (ai.configured) {
    dot.classList.add("online");
    txt.textContent = "通通在线";
    txt.title = `${ai.provider} · ${ai.model}`;
  } else {
    dot.classList.remove("online");
    txt.textContent = "通通离线兜底";
  }
}

function syncTopControls() {
  document.getElementById("ctrlWorkspace").value = AppState.workspace;
  document.getElementById("ctrlAsOf").value = AppState.as_of;
  document.getElementById("focusVal").textContent = String(AppState.focus_threshold);
  document.getElementById("ctrlOnlyReg").checked = AppState.only_regional_cats;
  document.querySelectorAll("#ctrlWindowSeg button").forEach((b) => {
    b.classList.toggle("active", Number(b.dataset.days) === AppState.window_days);
  });
}

async function loadBootstrap(workspace) {
  const bs = await apiGet("/api/bootstrap", { workspace });
  AppState.bootstrap = bs;
  const dateIn = document.getElementById("ctrlAsOf");
  dateIn.min = bs.date_range.min;
  dateIn.max = bs.date_range.max;
  if (!AppState.as_of || AppState.as_of < bs.date_range.min || AppState.as_of > bs.date_range.max) {
    AppState.as_of = bs.date_range.default;
  }
  updateAiIndicator(bs.ai);
  syncTopControls();
}

async function renderCurrentPage() {
  disposeAllCharts();
  const root = document.getElementById("pageRoot");
  const [title, sub] = PAGE_META[AppState.page] || PAGE_META.dashboard;
  document.getElementById("pageTitle").textContent = title;
  document.getElementById("pageSub").textContent = sub;
  document.querySelectorAll("#sideNav .nav-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.page === AppState.page);
  });

  const helpers = {
    navigate: (p) => {
      AppState.page = p;
      renderCurrentPage();
    },
    refresh: () => renderCurrentPage(),
    switchWorkspace: async (ws) => {
      AppState.workspace = ws;
      AppState.as_of = "";
      await loadBootstrap(ws);
      AppState.page = "dashboard";
      renderCurrentPage();
    },
    applyWindowAndFocus: (wd, th) => {
      AppState.window_days = wd;
      AppState.focus_threshold = th;
      AppState.watch_threshold = Math.min(3, th);
      syncTopControls();
      renderCurrentPage();
    },
  };

  try {
    if (AppState.page === "dashboard") await renderDashboardPage(root, helpers);
    else if (AppState.page === "intake") await renderIntakePage(root, helpers);
    else if (AppState.page === "quality") await renderQualityPage(root, helpers);
    else if (AppState.page === "analytics") await renderAnalyticsPage(root);
    else if (AppState.page === "research") await renderResearchPage(root, helpers);
    else if (AppState.page === "reports") await renderReportsPage(root);
  } catch (err) {
    root.innerHTML = `<div class="empty-box">页面加载失败：${err.message}</div>`;
  }
}

function wireEvents() {
  document.querySelectorAll("#sideNav .nav-item").forEach((btn) => {
    btn.onclick = () => {
      AppState.page = btn.dataset.page;
      renderCurrentPage();
    };
  });

  document.getElementById("ctrlWorkspace").onchange = async (e) => {
    AppState.workspace = e.target.value;
    AppState.as_of = "";
    AppState.selectedPair = null;
    await loadBootstrap(AppState.workspace);
    renderCurrentPage();
  };

  document.getElementById("ctrlAsOf").onchange = (e) => {
    AppState.as_of = e.target.value;
    renderCurrentPage();
  };

  document.querySelectorAll("#ctrlWindowSeg button").forEach((btn) => {
    btn.onclick = () => {
      AppState.window_days = Number(btn.dataset.days);
      syncTopControls();
      renderCurrentPage();
    };
  });

  document.getElementById("focusMinus").onclick = () => {
    if (AppState.focus_threshold > 2) {
      AppState.focus_threshold -= 1;
      AppState.watch_threshold = Math.min(3, AppState.focus_threshold);
      syncTopControls();
      renderCurrentPage();
    }
  };
  document.getElementById("focusPlus").onclick = () => {
    if (AppState.focus_threshold < 12) {
      AppState.focus_threshold += 1;
      AppState.watch_threshold = Math.min(3, AppState.focus_threshold);
      syncTopControls();
      renderCurrentPage();
    }
  };

  document.getElementById("ctrlOnlyReg").onchange = (e) => {
    AppState.only_regional_cats = e.target.checked;
    renderCurrentPage();
  };

  document.getElementById("btnRefresh").onclick = () => {
    clearApiCache();
    renderCurrentPage();
  };

  // 手机端 H5 领导快报扫码弹窗
  const mobileModalBg = document.getElementById("mobileModalBackdrop");
  let currentMobileUrl = "";

  const loadMobileQr = async (customOrigin = "") => {
    const qrBox = document.getElementById("mobileQrBox");
    qrBox.innerHTML = '<span class="muted">生成二维码中...</span>';
    const params = { ...queryParams() };
    if (customOrigin) params.custom_origin = customOrigin;
    try {
      const res = await apiGet("/api/mobile/qr", params);
      currentMobileUrl = res.url;
      qrBox.innerHTML = res.svg;
      const svgEl = qrBox.querySelector("svg");
      if (svgEl) { svgEl.style.width = "196px"; svgEl.style.height = "196px"; }
      document.getElementById("mobileOriginInput").value = res.origin;
      document.getElementById("btnOpenMobileNewTab").href = res.local_preview_url;
      document.getElementById("mobilePreviewIframe").src = res.local_preview_url;

      const chipsHost = document.getElementById("mobileOriginChips");
      chipsHost.innerHTML = (res.lan_origins || []).slice(0, 4).map((ori) =>
        `<button type="button" class="btn btn-sm btn-ghost qr-ori-chip" style="height:24px;font-size:11px;padding:0 7px;" data-ori="${ori}">${ori.replace("http://", "")}</button>`
      ).join("");
      chipsHost.querySelectorAll(".qr-ori-chip").forEach((c) => {
        c.onclick = () => loadMobileQr(c.dataset.ori);
      });
    } catch (err) {
      qrBox.innerHTML = `<span class="muted">二维码生成失败：${err.message}</span>`;
    }
  };

  document.getElementById("btnOpenMobileQr").onclick = () => {
    mobileModalBg.hidden = false;
    loadMobileQr();
  };
  document.getElementById("closeMobileModalBtn").onclick = () => { mobileModalBg.hidden = true; };
  mobileModalBg.onclick = (e) => { if (e.target === mobileModalBg) mobileModalBg.hidden = true; };
  document.getElementById("btnRegenQr").onclick = () => loadMobileQr(document.getElementById("mobileOriginInput").value.trim());
  document.getElementById("btnCopyMobileUrl").onclick = () => copyText(currentMobileUrl, "手机端 H5 访问链接已复制");

  // 通通 AI 引擎配置弹窗
  const modalBg = document.getElementById("aiModalBackdrop");
  const testResEl = document.getElementById("aiTestResult");

  const openModal = async () => {
    const st = await apiGet("/api/ai/config");
    document.getElementById("cfgBaseUrl").value = st.base_url || "https://api.deepseek.com/v1";
    document.getElementById("cfgModel").value = st.model || "deepseek-chat";
    document.getElementById("cfgApiKey").value = "";
    document.getElementById("cfgKeyHint").textContent = st.configured ? `（当前已配置：${st.api_key_masked}，留空则保持不变）` : "（当前未配置，使用本地离线兜底）";
    testResEl.hidden = true;
    modalBg.hidden = false;
  };
  const closeModal = () => { modalBg.hidden = true; };

  document.getElementById("openAiConfigBtn").onclick = openModal;
  document.getElementById("closeAiModalBtn").onclick = closeModal;
  modalBg.onclick = (e) => { if (e.target === modalBg) closeModal(); };

  document.getElementById("btnSaveAi").onclick = async () => {
    const body = {
      base_url: document.getElementById("cfgBaseUrl").value.trim(),
      model: document.getElementById("cfgModel").value.trim(),
    };
    const keyVal = document.getElementById("cfgApiKey").value.trim();
    if (keyVal) body.api_key = keyVal;
    const st = await apiPost("/api/ai/config", body);
    updateAiIndicator(st);
    toast("通通 AI 引擎配置已保存（仅当前进程有效，安全不入库）", "ok");
    closeModal();
  };

  document.getElementById("btnTestAi").onclick = async () => {
    const keyVal = document.getElementById("cfgApiKey").value.trim();
    if (keyVal) {
      const st = await apiPost("/api/ai/config", {
        api_key: keyVal,
        base_url: document.getElementById("cfgBaseUrl").value.trim(),
        model: document.getElementById("cfgModel").value.trim(),
      });
      updateAiIndicator(st);
    }
    testResEl.hidden = false;
    testResEl.className = "test-result";
    testResEl.textContent = "正在测试通通在线引擎连通性...";
    const r = await apiPost("/api/ai/test");
    testResEl.className = `test-result ${r.ok ? "ok" : "err"}`;
    testResEl.textContent = r.message;
  };
}

function scheduleIdlePrefetch() {
  const run = () => {
    const p = queryParams();
    prefetchApi("/api/analytics", p);
    prefetchApi("/api/research", p);
    prefetchApi("/api/quality/pending", p);
  };
  if (typeof window.requestIdleCallback === "function") {
    window.requestIdleCallback(run, { timeout: 400 });
  } else {
    setTimeout(run, 120);
  }
}

async function boot() {
  wireEvents();
  initDrawer(() => {
    clearApiCache();
    renderCurrentPage();
  });
  syncTopControls();
  // 并行加载 bootstrap 与首屏工作台，彻底消除串行请求瀑布
  await Promise.all([loadBootstrap(AppState.workspace), renderCurrentPage()]);
  scheduleIdlePrefetch();
}

boot();
