/** 核心业务页面：
 * 1) 区域预警工作台（汇总表主角 + 网格风险热力矩阵 + 近14天趋势 + 滑出证据抽屉）
 * 2) 数据接入与口述补录（14列双表上传预览脱敏 + 装维微信群消息AI一键拆单补录 + 目录扫描与审计）
 * 3) 质量核验与区域字典（同名村人工校正 + 跨表疑似重复拆分 + 城乡片区字典维护）
 */
import { apiGet, apiPost, apiUpload, esc, levelBadgeClass, qs, statusBadgeClass, toast } from "./api.js";
import { renderSpatialMapChart, renderTrendChart } from "./charts.js";
import { openEvidenceDrawer } from "./drawer.js";
import { AppState, queryParams } from "./state.js";

/* ============================================================================
 * 页面 1：区域预警工作台（默认首页）
 * ========================================================================== */
export async function renderDashboardPage(root, { navigate, refresh }) {
  root.innerHTML = '<div class="loading-box">正在聚合片区障碍与跨户预警队列...</div>';
  const data = await apiGet("/api/dashboard", queryParams());
  AppState.dashboard = data;

  const k = data.kpis;
  const counties = ["全部", ...new Set((data.grid_matrix || []).map((c) => c.county))];

  const updateBadges = () => {
    const fb = document.getElementById("navFocusBadge");
    if (fb) {
      fb.textContent = String(k.focus_regions);
      fb.hidden = k.focus_regions === 0;
    }
    const pb = document.getElementById("navPendingBadge");
    if (pb) {
      pb.textContent = String(k.pending_review);
      pb.hidden = k.pending_review === 0;
    }
  };
  updateBadges();

  const excelUrl = `/api/export/excel?${qs(queryParams())}`;

  root.innerHTML = `
    <!-- 4列平铺工业KPI条（摒弃营销海报风） -->
    <div class="kpi-grid">
      <div class="kpi-card danger">
        <div class="kpi-top"><span>重点预警片区（跨户聚合）</span><span>近 ${AppState.window_days} 天 ≥${AppState.focus_threshold}起</span></div>
        <div class="kpi-val"><strong>${k.focus_regions}</strong><span>处片区（${k.focus_groups} 组重点 · ${k.watch_groups} 组关注）</span></div>
        <div class="kpi-foot">
          <span>原15/30天单户检出：<b>${k.old_1530_hit_regions} 处</b></span>
          <button type="button" class="kpi-link" id="goResearchLink">查看调研论证 →</button>
        </div>
      </div>

      <div class="kpi-card primary">
        <div class="kpi-top"><span>近 ${AppState.window_days} 天双源障碍记录</span><span>累计 ${k.total_records.toLocaleString()} 条</span></div>
        <div class="kpi-val"><strong>${k.window_records.toLocaleString()}</strong><span>条（含线下直联台账）</span></div>
        <div class="kpi-foot">
          <span>已剔除噪音：<b>${k.excluded_window} 单</b></span>
          <span>尚未回单：<b>${k.unclosed_window ?? 0} 件</b></span>
        </div>
      </div>

      <div class="kpi-card ok">
        <div class="kpi-top"><span>现场核实与处置闭环</span><span>重点+关注共 ${k.alert_total} 组</span></div>
        <div class="kpi-val"><strong>${k.disposed_count} / ${k.alert_total}</strong><span>组已推进处置</span></div>
        <div class="kpi-foot">
          <span>点选下方片区即可派查回填</span>
          <button type="button" class="kpi-link" id="goReportLink">生成研判日报 →</button>
        </div>
      </div>

      <div class="kpi-card warn">
        <div class="kpi-top"><span>待人工核验队列</span><span>同名村冲突/跨表疑似重复</span></div>
        <div class="kpi-val"><strong>${k.pending_review}</strong><span>条待核</span></div>
        <div class="kpi-foot">
          <span>已拦截敏感列：<b>${esc(k.dropped_sensitive.join("、"))}</b></span>
          <button type="button" class="kpi-link" id="goQualityLink">去核验 →</button>
        </div>
      </div>
    </div>

    <!-- 精干一行 通通历史障碍智能问数条（精准聚合上下文注入，零幻觉） -->
    <section class="card">
      <div class="card-body" style="padding:10px 14px;">
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <span class="badge ${data.ai?.configured ? "badge-closed" : "badge-early"}">通通问数</span>
          <input type="text" id="opsAskInput" class="input" style="flex:1;min-width:240px;height:30px;" placeholder="向联通通通提问多日障碍趋势与调度，例如：近7天哪些片区明显增加？哪位装维师傅需要支援？" />
          <button type="button" class="btn btn-sm btn-ghost quick-ask" data-q="近7天哪些片区障碍明显增加？核心外因线索是什么？">片区增量</button>
          <button type="button" class="btn btn-sm btn-ghost quick-ask" data-q="哪些故障原因出现频率持续上升？农村和城区老旧小区有什么差异？">原因走势</button>
          <button type="button" class="btn btn-sm btn-ghost quick-ask" data-q="当前哪些装维人员负荷最重？应该如何抽调人手和安排集中巡检？">装维调度</button>
          <button type="button" class="btn btn-sm btn-primary" id="btnOpsAsk">向通通提问</button>
        </div>
        <div id="opsAskAnswer" hidden style="margin-top:10px;"></div>
      </div>
    </section>

    <!-- 主工作区：左侧区域汇总表 + 右侧片区空间态势图/网格矩阵双视图 & 14天趋势 -->
    <div class="split-main">
      <section class="card">
        <div class="card-head">
          <h3>区域障碍预警汇总表</h3>
          <span class="head-meta">点击任意行滑出工单证据链、通通联合研判与现场处置闭环</span>
        </div>
        <div class="toolbar">
          <select id="fltLevel" class="select">
            <option value="alert" ${AppState.filters.level === "alert" ? "selected" : ""}>重点与关注</option>
            <option value="all" ${AppState.filters.level === "all" ? "selected" : ""}>全部级别</option>
            <option value="重点预警" ${AppState.filters.level === "重点预警" ? "selected" : ""}>仅重点预警</option>
            <option value="关注" ${AppState.filters.level === "关注" ? "selected" : ""}>仅关注</option>
            <option value="苗头" ${AppState.filters.level === "苗头" ? "selected" : ""}>仅苗头</option>
          </select>
          <select id="fltCounty" class="select">
            ${counties.map((c) => `<option value="${esc(c)}" ${AppState.filters.county === c ? "selected" : ""}>${esc(c === "全部" ? "全部区县" : c)}</option>`).join("")}
          </select>
          <select id="fltScene" class="select">
            <option value="全部" ${AppState.filters.scene === "全部" ? "selected" : ""}>全部城乡</option>
            <option value="rural" ${AppState.filters.scene === "rural" ? "selected" : ""}>乡镇/农村</option>
            <option value="urban_old" ${AppState.filters.scene === "urban_old" ? "selected" : ""}>城区老旧小区</option>
            <option value="urban" ${AppState.filters.scene === "urban" ? "selected" : ""}>普通/安置小区</option>
          </select>
          <input type="search" id="fltKeyword" class="input search-in" value="${esc(AppState.filters.keyword)}" placeholder="搜村/小区、外因、处理人..." />
          <div class="toolbar-spacer">
            <a class="btn btn-sm btn-primary" href="${excelUrl}" download>导出整治清单 .xlsx</a>
          </div>
        </div>
        <div class="card-body flush">
          <div class="table-wrap" id="summaryTableWrap"></div>
        </div>
      </section>

      <div class="stack">
        <!-- 片区空间态势图 / 网格风险矩阵 一键切换 -->
        <section class="card">
          <div class="card-head">
            <h3>片区空间态势分布</h3>
            <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
              <div class="matrix-legend">
                <span><i style="background:#d91e2a;"></i>重点</span>
                <span><i style="background:#d97706;"></i>关注</span>
                <span><i style="background:#165dff;"></i>苗头</span>
                <span><i style="background:#cbd5e1;"></i>常规</span>
              </div>
              <div class="seg-group" id="spatialViewSeg">
                <button type="button" data-sv="map" class="${AppState.spatialView === "map" ? "active" : ""}">空间态势图</button>
                <button type="button" data-sv="matrix" class="${AppState.spatialView === "matrix" ? "active" : ""}">网格矩阵</button>
              </div>
            </div>
          </div>
          <div class="card-body" id="spatialMapWrap" style="padding:10px 12px;" ${AppState.spatialView === "map" ? "" : "hidden"}>
            <div id="spatialMapChart" class="chart-box" style="height:320px;"></div>
            <div class="muted" style="margin-top:6px;display:flex;justify-content:space-between;flex-wrap:wrap;gap:6px;">
              <span>脱敏片区 GIS 态势示意（仅落行政村/小区级，不暴露户级坐标）</span>
              <span>滚轮缩放 · 点击预警点直查工单证据</span>
            </div>
          </div>
          <div class="card-body" id="gridMatrixHost" style="max-height:360px;overflow-y:auto;" ${AppState.spatialView === "matrix" ? "" : "hidden"}></div>
        </section>

        <!-- 近14天滚动窗口聚集趋势 -->
        <section class="card">
          <div class="card-head">
            <h3>重点片区近 14 天滚动聚集趋势</h3>
            <span class="head-meta">虚线标尺：重点 ${AppState.focus_threshold} 起 / 关注 ${Math.min(3, AppState.focus_threshold)} 起</span>
          </div>
          <div class="card-body" style="padding:10px 12px;">
            <div id="mainTrendChart" class="chart-box"></div>
          </div>
        </section>
      </div>
    </div>
  `;

  document.getElementById("goResearchLink").onclick = () => navigate("research");
  document.getElementById("goReportLink").onclick = () => navigate("reports");
  document.getElementById("goQualityLink").onclick = () => navigate("quality");

  const runOpsAsk = async (question) => {
    const q = (question || "").trim();
    if (!q) return toast("请输入要咨询的障碍分析或调度问题", "info");
    const box = document.getElementById("opsAskAnswer");
    const btn = document.getElementById("btnOpsAsk");
    box.hidden = false;
    box.innerHTML = '<div class="muted">通通正在基于当前脱敏多日统计快照分析回答...</div>';
    btn.disabled = true;
    try {
      const res = await apiPost("/api/ai/ask", { ...queryParams(), question: q, use_llm: true });
      const isOnline = String(res.engine).includes("通通") || String(res.engine).includes("DeepSeek");
      box.innerHTML = `
        <div class="ai-panel" style="margin:0;">
          <div class="ai-panel-head">
            <strong>通通智能问数结论</strong>
            <div style="display:flex;align-items:center;gap:6px;">
              <span class="badge ${isOnline ? "badge-closed" : "badge-early"}">${esc(res.engine)}</span>
              <button type="button" class="btn btn-sm btn-ghost" id="btnCloseAskBox">收起</button>
            </div>
          </div>
          <p>${esc(res.answer)}</p>
          ${(res.key_figures || []).length ? `<div class="tag-list" style="margin:6px 0;">${res.key_figures.map((f) => `<span class="tag-chip"><b>${esc(f)}</b></span>`).join("")}</div>` : ""}
          ${(res.action_items || []).length ? `<ul class="ai-list" style="margin-bottom:0;">${res.action_items.map((a) => `<li>${esc(a)}</li>`).join("")}</ul>` : ""}
        </div>
      `;
      document.getElementById("btnCloseAskBox").onclick = () => { box.hidden = true; };
    } catch (err) {
      box.innerHTML = `<div class="muted">问数失败：${esc(err.message)}</div>`;
    } finally {
      btn.disabled = false;
    }
  };
  document.getElementById("btnOpsAsk").onclick = () => runOpsAsk(document.getElementById("opsAskInput").value);
  document.getElementById("opsAskInput").onkeydown = (e) => { if (e.key === "Enter") runOpsAsk(e.target.value); };
  root.querySelectorAll(".quick-ask").forEach((b) => {
    b.onclick = () => {
      document.getElementById("opsAskInput").value = b.dataset.q;
      runOpsAsk(b.dataset.q);
    };
  });

  const renderTable = () => {
    const lv = AppState.filters.level;
    const ct = AppState.filters.county;
    const sc = AppState.filters.scene;
    const kw = AppState.filters.keyword.trim().toLowerCase();

    const filtered = (data.summary || []).filter((r) => {
      if (lv === "alert" && !["重点预警", "关注"].includes(r["预警级别"])) return false;
      if (lv !== "alert" && lv !== "all" && r["预警级别"] !== lv) return false;
      if (ct !== "全部" && r["区县"] !== ct) return false;
      if (sc !== "全部" && r["场景类型"] !== sc) return false;
      if (kw) {
        const hay = `${r["区县"]} ${r["乡镇/街道"]} ${r["小区/村"]} ${r["故障类别"]} ${r["疑似共性原因"]} ${r["涉及处理人"]} ${r["高频分光器线索"]}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });

    const wrap = document.getElementById("summaryTableWrap");
    if (!filtered.length) {
      wrap.innerHTML = '<div class="empty-box">当前筛选条件下暂无预警片区（可切换“全部级别”或调低重点门槛查看）。</div>';
      return;
    }

    wrap.innerHTML = `
      <table class="ops-table">
        <thead>
          <tr>
            <th>级别</th>
            <th>小区 / 行政村</th>
            <th>故障大类</th>
            <th style="text-align:right;">独立事件</th>
            <th>跨户账号</th>
            <th style="text-align:right;">非系统单</th>
            <th>疑似外因（待核实）</th>
            <th>处置状态</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          ${filtered.map((r) => {
            const sel = AppState.selectedPair && AppState.selectedPair.region_id === r.region_id && AppState.selectedPair.fault_group === r["故障类别"];
            const sceneCls = r["场景类型"] === "rural" ? "rural" : r["场景类型"] === "urban_old" ? "urban_old" : "";
            return `
              <tr class="${sel ? "selected" : ""}" data-rid="${esc(r.region_id)}" data-fg="${esc(r["故障类别"])}">
                <td><span class="${levelBadgeClass(r["预警级别"])}">${esc(r["预警级别"])}</span></td>
                <td class="region-cell">
                  <strong>${esc(r["小区/村"])} <span class="badge badge-scene ${sceneCls}">${esc(r["城乡属性"])}</span></strong>
                  <small>${esc(r["区县"])} · ${esc(r["乡镇/街道"])}${r["高频分光器线索"] !== "—" ? ` · ${esc(r["高频分光器线索"])}` : ""}</small>
                </td>
                <td>${esc(r["故障类别"])}</td>
                <td class="num" style="font-size:14px;">${r["独立事件数"]}</td>
                <td><b>${r["已识别账号数"]}</b> 户${r["无账号事件"] ? ` <span class="muted">+${r["无账号事件"]}待核</span>` : ""}</td>
                <td class="num">${r["仅台账非系统单"]}</td>
                <td style="max-width:170px;">
                  <div>${esc(r["疑似共性原因"])}</div>
                  <div class="muted">处理人：${esc(r["涉及处理人"])}</div>
                </td>
                <td><span class="${statusBadgeClass(r["处置状态"])}">${esc(r["处置状态"])}</span></td>
                <td><button type="button" class="btn btn-sm btn-ghost btn-drill">核查/派单</button></td>
              </tr>
            `;
          }).join("")}
        </tbody>
      </table>
    `;

    wrap.querySelectorAll("tbody tr").forEach((tr) => {
      tr.onclick = () => {
        const rid = tr.dataset.rid;
        const fg = tr.dataset.fg;
        AppState.selectedPair = { region_id: rid, fault_group: fg };
        wrap.querySelectorAll("tbody tr").forEach((x) => x.classList.toggle("selected", x === tr));
        openEvidenceDrawer(rid, fg);
      };
    });
  };

  const renderGridMatrix = () => {
    const host = document.getElementById("gridMatrixHost");
    if (!data.grid_matrix || !data.grid_matrix.length) {
      host.innerHTML = '<div class="empty-box">暂无区域字典数据</div>';
      return;
    }
    host.innerHTML = data.grid_matrix.map((c) => `
      <div class="county-block">
        <div class="county-head">
          <div>${esc(c.county)}</div>
          <span>${c.alert_count > 0 ? `<b style="color:var(--unicom-red)">${c.alert_count} 处重点/关注</b>` : "暂无区域级告警"}</span>
        </div>
        ${c.towns.map((t) => `
          <div class="town-row">
            <div class="town-name">${esc(t.town)}</div>
            <div class="cell-grid">
              ${t.regions.map((reg) => {
                const lvCls = reg.level === "重点预警" ? "lv-focus" : reg.level === "关注" ? "lv-watch" : reg.level === "苗头" ? "lv-early" : "";
                const title = `${reg.county}·${reg.town}·${reg.region_name}（${reg.scene_label}）\n状态：${reg.level}（${reg.count}起）\n线索：${reg.cause || "无"}`;
                return `
                  <button type="button" class="grid-tile ${lvCls}" data-rid="${esc(reg.region_id)}" data-fg="${esc(reg.fault_group)}" title="${esc(title)}">
                    <span>${esc(reg.region_name)}</span>
                    ${reg.count > 0 ? `<b>${reg.count}</b>` : ""}
                  </button>
                `;
              }).join("")}
            </div>
          </div>
        `).join("")}
      </div>
    `).join("");

    host.querySelectorAll(".grid-tile").forEach((btn) => {
      btn.onclick = () => {
        const rid = btn.dataset.rid;
        const fg = btn.dataset.fg;
        if (!fg) {
          toast("该片区当前窗口内无区域候选障碍记录", "info");
          return;
        }
        AppState.selectedPair = { region_id: rid, fault_group: fg };
        openEvidenceDrawer(rid, fg);
      };
    });
  };

  const renderSpatialMap = () => {
    if (AppState.spatialView !== "map") return;
    renderSpatialMapChart(document.getElementById("spatialMapChart"), data.spatial_map, {
      selectedCounty: AppState.filters.county,
      selectedRegionId: AppState.selectedPair?.region_id || null,
      onNodeClick: (node) => {
        if (!node.fault_group) {
          toast(`${node.region_name} 当前窗口内无区域候选障碍记录`, "info");
          return;
        }
        AppState.selectedPair = { region_id: node.region_id, fault_group: node.fault_group };
        openEvidenceDrawer(node.region_id, node.fault_group);
      },
    });
  };

  document.querySelectorAll("#spatialViewSeg button").forEach((btn) => {
    btn.onclick = () => {
      AppState.spatialView = btn.dataset.sv;
      document.querySelectorAll("#spatialViewSeg button").forEach((b) => b.classList.toggle("active", b === btn));
      document.getElementById("spatialMapWrap").hidden = AppState.spatialView !== "map";
      document.getElementById("gridMatrixHost").hidden = AppState.spatialView !== "matrix";
      if (AppState.spatialView === "map") renderSpatialMap();
    };
  });

  document.getElementById("fltLevel").onchange = (e) => { AppState.filters.level = e.target.value; renderTable(); };
  document.getElementById("fltCounty").onchange = (e) => { AppState.filters.county = e.target.value; renderTable(); renderSpatialMap(); };
  document.getElementById("fltScene").onchange = (e) => { AppState.filters.scene = e.target.value; renderTable(); };
  document.getElementById("fltKeyword").oninput = (e) => { AppState.filters.keyword = e.target.value; renderTable(); };

  renderTable();
  renderGridMatrix();
  renderSpatialMap();
  renderTrendChart(document.getElementById("mainTrendChart"), data.trend);
}

/* ============================================================================
 * 页面 2：数据接入与装维口述一键补录
 * ========================================================================== */
export async function renderIntakePage(root, { refresh, switchWorkspace }) {
  root.innerHTML = '<div class="loading-box">正在加载双表接入中心与审计批次...</div>';
  const batchData = await apiGet("/api/batches", { workspace: AppState.workspace });
  const regions = AppState.bootstrap?.regions || [];

  root.innerHTML = `
    <div class="grid-2">
      <!-- 卡片 A：装维群消息 / 口述一键 AI 拆单补录（直击非系统漏报痛点） -->
      <section class="card">
        <div class="card-head">
          <h3>装维微信群 / 口述一键 AI 拆单补录</h3>
          <span class="badge badge-early">补齐未进工单系统的线下直联单</span>
        </div>
        <div class="card-body">
          <p class="muted" style="margin:0 0 8px;">
            针对“村民直接联系装维师傅、没走内网管厅工单系统”的真实漏报痛点：将师傅微信群反馈或语音转文字直接粘贴下方，自动拆解为结构化台账并即时参与当前工作区（<b>${esc(AppState.workspace)}</b>）预警重算。
          </p>
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;align-items:center;">
            <button type="button" class="btn btn-sm btn-danger" id="btnVoiceDictate" title="使用浏览器中文语音识别实时口述录入">🎙 语音口述录入</button>
            <button type="button" class="btn btn-sm btn-ghost" id="btnSampleVoice1">填入示例1：无人机打药断两户</button>
            <button type="button" class="btn btn-sm btn-ghost" id="btnSampleVoice2">填入示例2：修下水道+拆电杆</button>
            <span id="voiceStatusTip" class="muted"></span>
          </div>
          <textarea id="dispatchRawInput" class="textarea" placeholder="示例：前营村东头昨天和今天又断了两户皮线，张师傅说村里无人机打药扇叶挂的，村民直接打他电话没进系统..."></textarea>
          <div style="display:flex;align-items:center;justify-content:space-between;margin-top:8px;gap:8px;flex-wrap:wrap;">
            <label class="ctrl-check"><input type="checkbox" id="chkParseUseLlm" checked /> 优先调用通通在线拆单（断网离线兜底）</label>
            <button type="button" class="btn btn-primary" id="btnParseDispatch">通通 AI 拆单解析</button>
          </div>
          <div id="parsedDispatchResult" style="margin-top:12px;"></div>
        </div>
      </section>

      <!-- 卡片 B：内网管厅 14 列日报 & 人工台账双表上传 + 目录扫描 -->
      <section class="card">
        <div class="card-head">
          <h3>内网管厅 14 列日报 & 人工台账双表上传</h3>
          <span class="badge badge-closed">全文本防丢前导零 · 自动阻断敏感列</span>
        </div>
        <div class="card-body">
          <p class="muted" style="margin:0 0 10px;">
            自动跳过第 1 行合并统计横幅，识别第 2 行 14 列真实表头；自动拦截丢弃「联系人/电话」列，账号哈希脱敏后写入<b>本地真实历史库</b>（不影响演示样本）。
          </p>
          <div style="display:flex;gap:8px;align-items:center;margin-bottom:10px;flex-wrap:wrap;">
            <select id="uploadSourceType" class="select" style="width:205px;">
              <option value="障碍统计表">障碍统计日报表（系统）</option>
              <option value="人工补录台账">人工补录台账（线下）</option>
            </select>
            <input type="file" id="uploadFileInput" accept=".xlsx,.xls,.csv" style="flex:1;font-size:12.5px;" />
            <button type="button" class="btn btn-primary" id="btnPreviewUpload">解析并脱敏预览</button>
          </div>
          <div id="uploadPreviewHost"></div>

          <div style="margin-top:14px;padding-top:12px;border-top:1px solid var(--border);display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
            <div>
              <div style="font-size:12.5px;font-weight:600;">内网交接目录批量同步（零手动映射）</div>
              <div class="muted">将 Excel 放入 <code class="mono">inbox/system/</code> 与 <code class="mono">inbox/manual/</code>，重复文件按 SHA256 指纹自动跳过。</div>
            </div>
            <button type="button" class="btn btn-ghost" id="btnScanInbox">扫描并同步目录</button>
          </div>
        </div>
      </section>
    </div>

    <!-- 卡片 C：导入批次与脱敏操作审计日志 -->
    <div class="grid-2">
      <section class="card">
        <div class="card-head">
          <h3>当前工作区导入批次（${(batchData.batches || []).length} 批）</h3>
          <button type="button" class="btn btn-sm btn-ghost" id="btnResetWs">重置当前工作区修改</button>
        </div>
        <div class="card-body flush">
          <div class="table-wrap short">
            <table class="ops-table">
              <thead><tr><th>批次号</th><th>来源</th><th>行数</th><th>已阻断敏感列</th><th>导入时间</th></tr></thead>
              <tbody>
                ${(batchData.batches || []).length ? batchData.batches.map((b) => `
                  <tr>
                    <td class="mono">${esc(b["批次"])}</td>
                    <td>${esc(b["来源"])}</td>
                    <td class="num">${b["行数"]}</td>
                    <td><span class="badge badge-closed">${esc((b["审计"]?.dropped_sensitive_columns || []).join("、") || "无敏感列")}</span></td>
                    <td class="mono">${esc(b["导入时间"] || "—")}</td>
                  </tr>
                `).join("") : '<tr><td colspan="5" class="empty-box">当前本地库尚未导入数据，请上传 Excel 或切换仿真样本。</td></tr>'}
              </tbody>
            </table>
          </div>
        </div>
      </section>

      <section class="card">
        <div class="card-head">
          <h3>合规与操作审计留痕</h3>
          <span class="head-meta">记录脱敏拦截、补录、校正与派单全过程</span>
        </div>
        <div class="card-body flush">
          <div class="table-wrap short">
            <table class="ops-table">
              <thead><tr><th>时间</th><th>工作区</th><th>动作</th><th>审计详情</th></tr></thead>
              <tbody>
                ${(batchData.audit_logs || []).length ? batchData.audit_logs.map((l) => `
                  <tr>
                    <td class="mono">${esc(l.created_at)}</td>
                    <td><span class="badge badge-normal">${esc(l.workspace)}</span></td>
                    <td><b>${esc(l.action)}</b></td>
                    <td style="white-space:normal;">${esc(l.detail)}</td>
                  </tr>
                `).join("") : '<tr><td colspan="4" class="empty-box">暂无操作审计日志</td></tr>'}
              </tbody>
            </table>
          </div>
        </div>
      </section>
    </div>
  `;

  // 浏览器中文语音口述录入（Web Speech API 扩展能力）
  let speechRec = null;
  let isRecording = false;
  const voiceBtn = document.getElementById("btnVoiceDictate");
  const voiceTip = document.getElementById("voiceStatusTip");
  voiceBtn.onclick = () => {
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      toast("当前浏览器不支持原生语音识别，请使用 Chrome/Edge 或直接粘贴微信群语音转文字", "info");
      return;
    }
    if (isRecording && speechRec) {
      speechRec.stop();
      return;
    }
    speechRec = new SpeechRec();
    speechRec.lang = "zh-CN";
    speechRec.continuous = true;
    speechRec.interimResults = true;
    const ta = document.getElementById("dispatchRawInput");
    const prefix = ta.value.trim() ? ta.value.trim() + "；" : "";
    let finalTxt = "";
    speechRec.onstart = () => {
      isRecording = true;
      voiceBtn.textContent = "⏹ 停止语音口述";
      voiceTip.textContent = "正在收音（普通话）... 说完后点停止即可一键拆单";
    };
    speechRec.onresult = (event) => {
      let interim = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const t = event.results[i][0].transcript;
        if (event.results[i].isFinal) finalTxt += t;
        else interim += t;
      }
      ta.value = prefix + finalTxt + interim;
    };
    speechRec.onerror = (e) => {
      toast(`语音识别提示：${e.error === "not-allowed" ? "未授予麦克风权限" : e.error}`, "err");
    };
    speechRec.onend = () => {
      isRecording = false;
      voiceBtn.textContent = "🎙 语音口述录入";
      voiceTip.textContent = finalTxt ? "语音转文字已完成，请点击右侧「通通 AI 拆单解析」" : "";
    };
    speechRec.start();
  };

  // 示例文本
  document.getElementById("btnSampleVoice1").onclick = () => {
    document.getElementById("dispatchRawInput").value =
      "后营村村东头今天又断了两户皮线，村民直接打我电话没走系统，郭亮刚去接完说村里植保无人机打药扇叶刮断的 FG12";
  };
  document.getElementById("btnSampleVoice2").onclick = () => {
    document.getElementById("dispatchRawInput").value =
      "南岗村修下水道钩机昨天刨断1户用户线，何平去接的；今天村里拆电杆粗暴施工又拉断2户入户皮线，都没进工单系统";
  };

  // AI 拆单补录
  let parsedItems = [];
  document.getElementById("btnParseDispatch").onclick = async () => {
    const rawText = document.getElementById("dispatchRawInput").value.trim();
    if (!rawText) return toast("请先粘贴装维反馈文字", "err");
    const btn = document.getElementById("btnParseDispatch");
    btn.disabled = true;
    btn.textContent = "解析中...";
    try {
      const res = await apiPost("/api/ai/parse-dispatch", {
        workspace: AppState.workspace,
        raw_text: rawText,
        as_of: AppState.as_of,
        use_llm: document.getElementById("chkParseUseLlm").checked,
      });
      parsedItems = res.items || [];
      const host = document.getElementById("parsedDispatchResult");
      if (!parsedItems.length) {
        host.innerHTML = '<div class="empty-box">未解析出有效记录，请补充片区与故障描述。</div>';
        return;
      }
      host.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
          <span class="badge badge-closed">${esc(res.engine)} · 拆出 ${parsedItems.length} 条</span>
          <button type="button" class="btn btn-sm btn-danger" id="btnCommitSupplement">确认补录入库并重算预警</button>
        </div>
        <div class="muted" style="margin-bottom:6px;">${esc(res.note)}</div>
        <div class="table-wrap short">
          <table class="ops-table">
            <thead><tr><th>报修时间</th><th>匹配片区</th><th>处理人</th><th>预判类别/外因</th><th>原因原文</th></tr></thead>
            <tbody>
              ${parsedItems.map((it, idx) => `
                <tr>
                  <td class="mono">${esc(it.occurred_at)}</td>
                  <td>
                    <select class="select sup-reg" data-idx="${idx}" style="height:26px;font-size:12px;min-width:150px;">
                      <option value="">待人工指定</option>
                      ${regions.map((r) => `<option value="${esc(r.region_id)}" ${r.region_id === it.region_id ? "selected" : ""}>${esc(r.county)}·${esc(r.region_name)}</option>`).join("")}
                    </select>
                  </td>
                  <td>${esc(it.handler)}</td>
                  <td><span class="badge badge-early">${esc(it.symptom_preview)}</span><div class="muted">${esc(it.cause_preview)}</div></td>
                  <td style="white-space:normal;">${esc(it.reason_raw)}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      `;
      host.querySelectorAll(".sup-reg").forEach((sel) => {
        sel.onchange = () => { parsedItems[Number(sel.dataset.idx)].region_id = sel.value || null; };
      });
      document.getElementById("btnCommitSupplement").onclick = async () => {
        try {
          const r = await apiPost("/api/supplement/commit", { workspace: AppState.workspace, items: parsedItems });
          toast(`成功补录 ${r.inserted} 条非系统障碍，预警统计已刷新！`, "ok");
          refresh();
        } catch (e) {
          toast(`入库失败：${e.message}`, "err");
        }
      };
    } catch (err) {
      toast(`解析失败：${err.message}`, "err");
    } finally {
      btn.disabled = false;
      btn.textContent = "通通 AI 拆单解析";
    }
  };

  // 双表上传预览与提交
  document.getElementById("btnPreviewUpload").onclick = async () => {
    const fileInput = document.getElementById("uploadFileInput");
    if (!fileInput.files.length) return toast("请先选择 .xlsx 或 .csv 文件", "err");
    const fd = new FormData();
    fd.append("file", fileInput.files[0]);
    fd.append("source", document.getElementById("uploadSourceType").value);
    try {
      const prev = await apiUpload("/api/import/preview", fd);
      const host = document.getElementById("uploadPreviewHost");
      const mapState = { ...prev.guessed_mapping };
      host.innerHTML = `
        <div class="ai-panel" style="border-left-color:var(--green);background:#f0fdfa;">
          <div class="ai-panel-head">
            <strong>解析成功：${esc(prev.filename)}（共 ${prev.row_count} 行）</strong>
            <span class="badge badge-closed">已自动屏蔽敏感列：${esc(prev.dropped_sensitive_columns.join("、") || "无")}</span>
          </div>
          ${prev.banner ? `<div class="muted" style="margin-bottom:8px;">已自动跳过首行横幅：${esc(prev.banner)}</div>` : ""}
          <div class="form-grid" style="grid-template-columns:repeat(3,1fr);gap:6px;margin-bottom:10px;">
            ${Object.entries(prev.std_fields).map(([k, label]) => `
              <div>
                <div class="muted" style="margin-bottom:2px;">${esc(label)}</div>
                <select class="select map-sel" data-k="${k}" style="height:26px;font-size:12px;">
                  <option value="">不映射</option>
                  ${prev.columns.map((c) => `<option value="${esc(c)}" ${mapState[k] === c ? "selected" : ""}>${esc(c)}</option>`).join("")}
                </select>
              </div>
            `).join("")}
          </div>
          <div style="display:flex;justify-content:flex-end;gap:8px;">
            <button type="button" class="btn btn-primary" id="btnCommitUpload">确认脱敏入库（写入本地历史库）</button>
          </div>
        </div>
      `;
      host.querySelectorAll(".map-sel").forEach((sel) => {
        sel.onchange = () => { mapState[sel.dataset.k] = sel.value || null; };
      });
      document.getElementById("btnCommitUpload").onclick = async () => {
        try {
          const res = await apiPost("/api/import/commit", {
            token: prev.token,
            source: document.getElementById("uploadSourceType").value,
            mapping: mapState,
          });
          toast(`成功入库 ${res.inserted} 条到本地真实历史库（待匹配区域 ${res.audit.unresolved_regions} 条）`, "ok");
          switchWorkspace("local");
        } catch (err) {
          toast(err.message, "err");
        }
      };
    } catch (err) {
      toast(err.message, "err");
    }
  };

  document.getElementById("btnScanInbox").onclick = async () => {
    try {
      const r = await apiPost("/api/import/scan-inbox");
      toast(`扫描完成：新增 ${r.added_rows} 条，跳过已导入文件 ${r.skipped_existing} 个`, r.added_rows > 0 ? "ok" : "info");
      if (r.added_rows > 0) switchWorkspace("local");
    } catch (err) {
      toast(err.message, "err");
    }
  };

  document.getElementById("btnResetWs").onclick = async () => {
    if (!confirm("确认重置当前工作区的人工校正、补录及处置状态吗？")) return;
    await apiPost(`/api/workspace/reset?workspace=${encodeURIComponent(AppState.workspace)}`);
    toast("工作区已重置", "ok");
    refresh();
  };
}

/* ============================================================================
 * 页面 3：质量核验与区域字典
 * ========================================================================== */
export async function renderQualityPage(root, { refresh }) {
  root.innerHTML = '<div class="loading-box">正在加载待复核工单、跨表重复队列与区域字典...</div>';
  const data = await apiGet("/api/quality/pending", queryParams());
  const categories = AppState.bootstrap?.categories || [];
  const regions = data.regions || [];

  root.innerHTML = `
    <section class="card">
      <div class="card-head">
        <h3>待人工核验工单（${data.pending_records.length} 条）</h3>
        <span class="head-meta">重点处理：跨县同名村缺辖区冲突（如青禾县/白石县王庄村）、低置信模糊地址、未命中词典原因</span>
      </div>
      <div class="card-body flush">
        <div class="table-wrap short">
          <table class="ops-table">
            <thead>
              <tr><th>报修时间</th><th>处理人(供回访核实)</th><th>脱敏地点</th><th>冲突/待核说明</th><th>原因原文</th><th>指派标准片区</th><th>修正故障大类</th><th>操作</th></tr>
            </thead>
            <tbody>
              ${data.pending_records.length ? data.pending_records.slice(0, 60).map((r) => `
                <tr data-uid="${esc(r.record_uid)}">
                  <td class="mono">${esc(r.occurred_at)}</td>
                  <td><b>${esc(r.handler)}</b></td>
                  <td style="max-width:185px;white-space:normal;">${esc(r.address_masked)}</td>
                  <td><span class="badge ${r.reason_raw === "—" ? "badge-focus" : "badge-watch"}">${esc(r.reason_raw === "—" ? "缺原因·待问一线" : (r.addr_note || r.cls_status))}</span></td>
                  <td style="max-width:160px;white-space:normal;">${esc(r.reason_raw)}</td>
                  <td>
                    <select class="select fix-reg" style="height:26px;font-size:12px;min-width:135px;">
                      <option value="">保持(${esc(r.region_name)})</option>
                      ${regions.map((rg) => `<option value="${esc(rg.region_id)}" ${rg.region_id === r.region_id ? "selected" : ""}>${esc(rg.county)}·${esc(rg.town)}·${esc(rg.region_name)}</option>`).join("")}
                    </select>
                  </td>
                  <td>
                    <select class="select fix-sym" style="height:26px;font-size:12px;min-width:125px;">
                      <option value="">保持(${esc(r.symptom)})</option>
                      ${categories.map((c) => `<option value="${esc(c)}" ${c === r.symptom ? "selected" : ""}>${esc(c)}</option>`).join("")}
                    </select>
                  </td>
                  <td><button type="button" class="btn btn-sm btn-primary btn-save-fix">保存校正</button></td>
                </tr>
              `).join("") : '<tr><td colspan="8" class="empty-box">当前工作区无待复核记录，数据质量良好。</td></tr>'}
            </tbody>
          </table>
        </div>
      </div>
    </section>

    <div class="grid-2">
      <!-- 跨表疑似重复拆分 -->
      <section class="card">
        <div class="card-head">
          <h3>跨表无账号疑似重复复核（${data.dup_groups.length} 组）</h3>
          <span class="head-meta">默认同日同区同类1对1合并，核实为不同用户可一键拆分</span>
        </div>
        <div class="card-body">
          ${data.dup_groups.length ? data.dup_groups.map((g) => `
            <div style="border:1px solid var(--border);border-radius:4px;padding:10px;margin-bottom:10px;">
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
                <strong>${esc(g.incident_id)} · ${esc(g.region_name)} · ${esc(g.symptom)}</strong>
                <button type="button" class="btn btn-sm btn-danger btn-split" data-uids='${esc(JSON.stringify(g.records.map((x) => x.record_uid)))}'>确认为不同户，拆分为独立事件</button>
              </div>
              ${g.records.map((rec) => `
                <div class="muted" style="padding:3px 0;border-top:1px dashed #e2e8f0;">
                  [${esc(rec.source)}] ${esc(rec.occurred_at)} ｜ 账号:${esc(rec.user_key)} ｜ ${esc(rec.handler)} ｜ ${esc(rec.reason_raw)}
                </div>
              `).join("")}
            </div>
          `).join("") : '<div class="empty-box" style="padding:18px;">当前无待核查的跨表疑似合并项。</div>'}

          ${data.split_pairs.length ? `
            <div style="margin-top:10px;padding-top:10px;border-top:1px solid var(--border);">
              <div class="muted" style="margin-bottom:6px;">已人工拆分的记录对（可恢复规则合并）：</div>
              ${data.split_pairs.map((p) => `
                <div style="display:flex;justify-content:space-between;align-items:center;font-size:12px;padding:4px 0;">
                  <span class="mono">${esc(p.join(" / "))}</span>
                  <button type="button" class="btn btn-sm btn-ghost btn-restore" data-uids='${esc(JSON.stringify(p))}'>恢复合并</button>
                </div>
              `).join("")}
            </div>
          ` : ""}
        </div>
      </section>

      <!-- 区域与城乡属性字典 -->
      <section class="card">
        <div class="card-head">
          <h3>区县 / 乡镇 / 村小区字典（${regions.length} 个）</h3>
          <span class="head-meta">标注农村/老旧小区属性支撑城乡双场景研判</span>
        </div>
        <div class="card-body">
          <form id="regionAddForm" style="margin-bottom:12px;padding-bottom:12px;border-bottom:1px solid var(--border);">
            <div class="form-grid" style="grid-template-columns:repeat(3,1fr);gap:8px;margin-bottom:8px;">
              <input class="input" id="rgCounty" placeholder="区县（如：示范区）" required />
              <input class="input" id="rgTown" placeholder="乡镇/街道（如：示例乡）" required />
              <input class="input" id="rgName" placeholder="小区或村（如：大营村）" required />
            </div>
            <div class="form-grid" style="grid-template-columns:1fr 1fr 1.2fr auto;gap:8px;">
              <input class="input" id="rgGrid" placeholder="网格名（可选）" />
              <select class="select" id="rgScene">
                <option value="rural">乡镇/农村</option>
                <option value="urban_old">城区老旧小区</option>
                <option value="urban">城区/安置小区</option>
              </select>
              <input class="input" id="rgAlias" placeholder="别名（顿号/逗号分隔）" />
              <button type="submit" class="btn btn-primary">登记</button>
            </div>
          </form>
          <div class="table-wrap short" style="max-height:220px;">
            <table class="ops-table">
              <thead><tr><th>区县</th><th>乡镇/街道</th><th>小区/村</th><th>城乡属性</th><th>别名</th></tr></thead>
              <tbody>
                ${regions.map((r) => `
                  <tr>
                    <td>${esc(r.county)}</td>
                    <td>${esc(r.town)}</td>
                    <td><b>${esc(r.region_name)}</b></td>
                    <td><span class="badge badge-scene ${esc(r.scene_type)}">${esc(r.scene_label)}</span></td>
                    <td class="muted">${esc((r.aliases || []).join("、") || "—")}</td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>
      </section>
    </div>
  `;

  root.querySelectorAll(".btn-save-fix").forEach((btn) => {
    btn.onclick = async () => {
      const tr = btn.closest("tr");
      const rid = tr.querySelector(".fix-reg").value || null;
      const sym = tr.querySelector(".fix-sym").value || null;
      if (!rid && !sym) return toast("请至少选择一项校正（片区或故障大类）", "info");
      await apiPost("/api/quality/correct", {
        workspace: AppState.workspace,
        record_uid: tr.dataset.uid,
        region_id: rid,
        symptom: sym,
      });
      toast("人工校正已保存并生效", "ok");
      refresh();
    };
  });

  root.querySelectorAll(".btn-split").forEach((btn) => {
    btn.onclick = async () => {
      await apiPost("/api/quality/split-pair", { workspace: AppState.workspace, uids: JSON.parse(btn.dataset.uids) });
      toast("已拆分为独立事件并重算统计", "ok");
      refresh();
    };
  });

  root.querySelectorAll(".btn-restore").forEach((btn) => {
    btn.onclick = async () => {
      await apiPost("/api/quality/restore-pair", { workspace: AppState.workspace, uids: JSON.parse(btn.dataset.uids) });
      toast("已恢复规则合并", "ok");
      refresh();
    };
  });

  document.getElementById("regionAddForm").onsubmit = async (ev) => {
    ev.preventDefault();
    try {
      await apiPost("/api/regions/upsert", {
        county: document.getElementById("rgCounty").value,
        town: document.getElementById("rgTown").value,
        region_name: document.getElementById("rgName").value,
        grid: document.getElementById("rgGrid").value,
        scene_type: document.getElementById("rgScene").value,
        aliases: document.getElementById("rgAlias").value,
      });
      toast("区域字典已更新（写入本地历史库字典）", "ok");
      refresh();
    } catch (err) {
      toast(err.message, "err");
    }
  };
}
