/** 右侧滑出式抽屉：脱敏工单证据链 + AI 班长联合研判（DeepSeek/离线） + 现场核实处置闭环 */
import { apiGet, apiPost, copyText, esc, levelBadgeClass, toast } from "./api.js";
import { renderTrendChart } from "./charts.js";
import { AppState, queryParams } from "./state.js";

let _onDispositionSaved = null;

export function initDrawer(onSaved) {
  _onDispositionSaved = onSaved;
  document.getElementById("closeDrawerBtn").onclick = closeDrawer;
  document.getElementById("drawerBackdrop").onclick = closeDrawer;
  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeDrawer();
  });
}

export function closeDrawer() {
  const drawer = document.getElementById("evidenceDrawer");
  const bg = document.getElementById("drawerBackdrop");
  drawer.classList.remove("open");
  drawer.setAttribute("aria-hidden", "true");
  bg.hidden = true;
}

export async function openEvidenceDrawer(regionId, faultGroup) {
  const drawer = document.getElementById("evidenceDrawer");
  const bg = document.getElementById("drawerBackdrop");
  const body = document.getElementById("drawerBody");
  bg.hidden = false;
  drawer.classList.add("open");
  drawer.setAttribute("aria-hidden", "false");
  body.innerHTML = '<div class="loading-box">正在加载该片区工单证据与研判建议...</div>';

  try {
    const data = await apiGet("/api/region/evidence", {
      ...queryParams(),
      region_id: regionId,
      fault_group: faultGroup,
    });
    renderDrawerContent(data, regionId, faultGroup);
  } catch (err) {
    body.innerHTML = `<div class="empty-box">加载失败：${esc(err.message)}</div>`;
  }
}

function renderDiagnosisBlock(diag) {
  if (!diag) return "";
  const isTongTong = diag.engine === "tongtong" || diag.engine === "deepseek";
  return `
    <div class="ai-panel" id="drawerAiPanel">
      <div class="ai-panel-head">
        <strong>通通 AI 区域联合研判与调度建议</strong>
        <div style="display:flex;align-items:center;gap:6px;">
          <span class="badge ${isTongTong ? "badge-closed" : "badge-early"}">${isTongTong ? "通通在线研判" : "本地规则引擎"}</span>
          <button type="button" class="btn btn-sm btn-primary" id="btnRunDeepSeekDiag">调用通通深度研判</button>
        </div>
      </div>
      <div class="muted" style="margin-bottom:6px;">${esc(diag.engine_note || "")}</div>
      <p>${esc(diag.executive_summary)}</p>
      <div style="font-size:12px;font-weight:600;color:#0f172a;">疑似共性外因与依据（须现场核实）</div>
      <ul class="ai-list">${(diag.suspected_root_causes || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
      <div style="font-size:12px;font-weight:600;color:#0f172a;">建议现场核查动作</div>
      <ul class="ai-list">${(diag.field_checklist || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
      <div class="notice-box">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
          <strong style="font-size:12px;">一线装维调度群通知文案（可直接粘贴发群）</strong>
          <button type="button" class="btn btn-sm btn-ghost" id="btnCopyDispatch">复制群通知</button>
        </div>
        <div id="dispatchNoticeText">${esc(diag.dispatch_notice)}</div>
      </div>
    </div>
  `;
}

function renderDrawerContent(data, regionId, faultGroup) {
  const s = data.summary;
  const body = document.getElementById("drawerBody");
  if (!s) {
    body.innerHTML = '<div class="empty-box">当前窗口下该片区暂无符合条件的障碍事件。</div>';
    return;
  }

  const badge = document.getElementById("drawerLevelBadge");
  badge.className = levelBadgeClass(s["预警级别"]);
  badge.textContent = s["预警级别"];
  document.getElementById("drawerTitle").textContent = `${s["小区/村"]} · ${s["故障类别"]}`;
  document.getElementById("drawerMeta").textContent =
    `${s["区县"]} · ${s["乡镇/街道"]} · ${s["城乡属性"]} ｜ 分光器线索：${s["高频分光器线索"]} ｜ 涉及装维：${s["涉及处理人"]}`;

  const disp = data.disposition || {};
  const tickets = data.tickets || [];
  const excluded = data.excluded_tickets || [];

  body.innerHTML = `
    <div class="mini-metrics">
      <div class="mini-m"><span>独立事件数</span><b>${s["独立事件数"]} 起</b></div>
      <div class="mini-m"><span>已识别不同账号</span><b>${s["已识别账号数"]} 户</b><span style="margin-top:2px;">无账号 ${s["无账号事件"]} 起</span></div>
      <div class="mini-m"><span>仅台账非系统单</span><b>${s["仅台账非系统单"]} 起</b></div>
      <div class="mini-m"><span>原15/30天单户检出</span><b style="color:${s["原15/30天单户检出"] === 0 ? "var(--unicom-red)" : "inherit"}">${s["原15/30天单户检出"]} 起</b></div>
    </div>

    <div class="card">
      <div class="card-head">
        <h3>近 14 天滚动聚集走势</h3>
        <span class="head-meta">近 ${AppState.window_days} 天窗口累计 · 重点≥${AppState.focus_threshold}起</span>
      </div>
      <div class="card-body" style="padding:8px 10px;">
        <div id="drawerTrendChart" class="chart-box" style="height:175px;"></div>
      </div>
    </div>

    <div id="drawerDiagHost">${renderDiagnosisBlock(data.diagnosis)}</div>

    <form class="disp-form" id="dispForm">
      <h4>现场核实与处置闭环（实时写入本地 SQLite 台账）</h4>
      <div class="form-grid">
        <div class="form-row">
          <label>处置状态</label>
          <select class="select" id="dispStatus">
            ${["待核实", "已派单排查", "已确认外因", "已闭环", "核实为误报"].map((st) => `<option value="${st}" ${disp.status === st ? "selected" : ""}>${st}</option>`).join("")}
          </select>
        </div>
        <div class="form-row">
          <label>指派核查人 / 责任装维</label>
          <input class="input" id="dispAssignee" value="${esc(disp.assignee || s["涉及处理人"] || "")}" placeholder="如：郭亮 / 何平" />
        </div>
      </div>
      <div class="form-row">
        <label>现场核实真实原因（确认后沉淀片区风险档案）</label>
        <input class="input" id="dispCause" value="${esc(disp.verified_cause || "")}" placeholder="如：已联系村委确认近期无人机打药 / 村改修下水道挖断 / 老旧分纤箱光衰" />
      </div>
      <div class="form-row">
        <label>现场整治措施与进度备注</label>
        <textarea class="textarea" id="dispNote" style="min-height:64px;" placeholder="记录架高皮线、施工方交底、批量光功率普测等现场闭环动作...">${esc(disp.action_note || "")}</textarea>
      </div>
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;">
        <span class="muted">${disp.updated_at ? `上次更新：${esc(disp.updated_at)}` : "尚未登记现场核实记录"}</span>
        <button type="submit" class="btn btn-primary">保存处置记录</button>
      </div>
    </form>

    <div class="card">
      <div class="card-head">
        <h3>关联脱敏工单证据（${tickets.length} 条记录 → ${s["独立事件数"]} 起独立事件）</h3>
        <span class="head-meta">门牌与联系人已自动脱敏</span>
      </div>
      <div class="card-body flush">
        <div class="table-wrap short">
          <table class="ops-table">
            <thead>
              <tr><th>事件号</th><th>报修时间</th><th>来源</th><th>脱敏账号</th><th>处理人</th><th>故障原因与阶段汇报</th><th>线索/去重</th></tr>
            </thead>
            <tbody>
              ${tickets.map((t) => `
                <tr>
                  <td class="mono">${esc(t.incident_id)}${t.dup_link ? `<div><span class="badge badge-early" style="margin-top:2px;">${esc(t.dup_link)}</span></div>` : ""}</td>
                  <td class="mono">${esc(t.occurred_at)}</td>
                  <td><span class="badge ${t.source.includes("补录") || t.source.includes("台账") ? "badge-watch" : "badge-normal"}">${esc(t.source)}</span></td>
                  <td class="mono">${esc(t.user_key)}</td>
                  <td>${esc(t.handler)}</td>
                  <td style="min-width:190px;white-space:normal;">
                    <div><b>${esc(t.reason_raw)}</b></div>
                    <div class="muted">${esc(t.stage_raw)} ｜ ${esc(t.address_masked)}</div>
                  </td>
                  <td style="white-space:normal;"><span class="muted">${esc(t.cause)}</span></td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>
    </div>

    ${excluded.length ? `
      <details class="card">
        <summary class="card-head" style="cursor:pointer;">
          <h3>防误报透明证明：同期该片区已自动剥离 ${excluded.length} 条非故障/户内记录</h3>
          <span class="head-meta">展开核验随单营销、移机、路由器单为何不凑数</span>
        </summary>
        <div class="card-body flush">
          <div class="table-wrap short">
            <table class="ops-table">
              <thead><tr><th>报修时间</th><th>脱敏账号</th><th>处理人</th><th>原始原因</th><th>自动归类</th></tr></thead>
              <tbody>
                ${excluded.map((e) => `
                  <tr>
                    <td class="mono">${esc(e.occurred_at)}</td>
                    <td class="mono">${esc(e.user_key)}</td>
                    <td>${esc(e.handler)}</td>
                    <td>${esc(e.reason_raw)} <span class="muted">(${esc(e.stage_raw)})</span></td>
                    <td><span class="badge badge-normal">${esc(e.symptom)}</span></td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>
      </details>
    ` : ""}
  `;

  renderTrendChart(document.getElementById("drawerTrendChart"), data.trend);

  const wireDiagButtons = () => {
    const copyBtn = document.getElementById("btnCopyDispatch");
    if (copyBtn) {
      copyBtn.onclick = () => copyText(document.getElementById("dispatchNoticeText").textContent, "调度群通知文案已复制");
    }
    const llmBtn = document.getElementById("btnRunDeepSeekDiag");
    if (llmBtn) {
      llmBtn.onclick = async () => {
        llmBtn.disabled = true;
        llmBtn.textContent = "通通研判中...";
        try {
          const res = await apiPost("/api/region/diagnose", {
            ...queryParams(),
            region_id: regionId,
            fault_group: faultGroup,
            use_llm: true,
          });
          document.getElementById("drawerDiagHost").innerHTML = renderDiagnosisBlock(res);
          wireDiagButtons();
          const okOnline = res.engine === "tongtong" || res.engine === "deepseek";
          toast(okOnline ? "通通联合研判已完成" : res.engine_note, okOnline ? "ok" : "info");
        } catch (err) {
          toast(`研判失败：${err.message}`, "err");
          llmBtn.disabled = false;
          llmBtn.textContent = "调用通通深度研判";
        }
      };
    }
  };
  wireDiagButtons();

  document.getElementById("dispForm").onsubmit = async (ev) => {
    ev.preventDefault();
    try {
      await apiPost("/api/region/disposition", {
        workspace: AppState.workspace,
        region_id: regionId,
        fault_group: faultGroup,
        status: document.getElementById("dispStatus").value,
        assignee: document.getElementById("dispAssignee").value,
        verified_cause: document.getElementById("dispCause").value,
        action_note: document.getElementById("dispNote").value,
      });
      toast("现场核实与处置闭环状态已保存", "ok");
      if (_onDispositionSaved) _onDispositionSaved();
    } catch (err) {
      toast(`保存失败：${err.message}`, "err");
    }
  };
}
