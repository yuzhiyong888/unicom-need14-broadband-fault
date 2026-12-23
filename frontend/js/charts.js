/** ECharts 5 工程级可视化组件（离线运行，无花哨渐变与假地图） */

const _instances = new Map();

function getChart(el) {
  if (!el || typeof window.echarts === "undefined") return null;
  if (_instances.has(el)) {
    _instances.get(el).dispose();
    _instances.delete(el);
  }
  const inst = window.echarts.init(el);
  _instances.set(el, inst);
  return inst;
}

window.addEventListener("resize", () => {
  _instances.forEach((inst) => {
    try { inst.resize(); } catch {}
  });
});

export function disposeAllCharts() {
  _instances.forEach((inst) => {
    try { inst.dispose(); } catch {}
  });
  _instances.clear();
}

const PALETTE = ["#d91e2a", "#165dff", "#d97706", "#0f766e", "#6d28d9"];

/** 联通工业级片区空间态势图（GIS 坐标网格 + 三区行政片区轮廓 + ODN 拓扑连线 + 重点脉动预警点，支持缩放与点击下钻） */
export function renderSpatialMapChart(el, mapData, { selectedCounty = "全部", selectedRegionId = null, onNodeClick = null } = {}) {
  const chart = getChart(el);
  if (!chart || !mapData) return;

  const allNodes = mapData.nodes || [];
  const allZones = mapData.zones || [];
  const allLinks = mapData.links || [];

  const nodes = selectedCounty === "全部" ? allNodes : allNodes.filter((n) => n.county === selectedCounty);
  const zones = selectedCounty === "全部" ? allZones : allZones.filter((z) => z.county === selectedCounty);

  const focusPts = [];
  const watchPts = [];
  const earlyPts = [];
  const normalPts = [];

  nodes.forEach((n) => {
    const isSel = selectedRegionId && n.region_id === selectedRegionId;
    const item = {
      name: n.region_name,
      value: [n.x, n.y, n.count],
      node: n,
      symbolSize:
        n.level === "重点预警"
          ? (isSel ? 26 : 22)
          : n.level === "关注"
            ? (isSel ? 20 : 16)
            : n.level === "苗头"
              ? 12
              : 7,
    };
    if (n.level === "重点预警") focusPts.push(item);
    else if (n.level === "关注") watchPts.push(item);
    else if (n.level === "苗头") earlyPts.push(item);
    else normalPts.push(item);
  });

  // 根据过滤结果自适应视图边界
  let xMin = 0, xMax = 100, yMin = 0, yMax = 100;
  if (selectedCounty !== "全部" && zones.length) {
    xMin = Math.max(0, Math.min(...zones.map((z) => z.x0)) - 4);
    xMax = Math.min(100, Math.max(...zones.map((z) => z.x1)) + 4);
    yMin = Math.max(0, Math.min(...zones.map((z) => z.y0)) - 4);
    yMax = Math.min(100, Math.max(...zones.map((z) => z.y1)) + 4);
  }

  // ODN 镇级汇聚拓扑线（仅在未筛选或节点同属区县时展示）
  const visibleCoordSet = new Set(nodes.map((n) => `${n.x},${n.y}`));
  const linkLines = allLinks
    .filter((seg) => selectedCounty === "全部" || visibleCoordSet.has(`${seg[1][0]},${seg[1][1]}`))
    .map((seg) => ({ coords: seg }));

  const tooltipFmt = (params) => {
    const n = params?.data?.node;
    if (!n) return "";
    const lvColor =
      n.level === "重点预警" ? "#d91e2a" : n.level === "关注" ? "#d97706" : n.level === "苗头" ? "#165dff" : "#64748b";
    return `
      <div style="font-size:12.5px;line-height:1.6;min-width:210px;">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;border-bottom:1px solid #e2e8f0;padding-bottom:4px;margin-bottom:5px;">
          <b style="font-size:13.5px;color:#0f172a;">${n.region_name}</b>
          <span style="color:${lvColor};font-weight:700;">${n.level}</span>
        </div>
        <div><span style="color:#64748b;">归属：</span>${n.county} · ${n.town}（${n.scene_label}）</div>
        <div><span style="color:#64748b;">障碍：</span><b>${n.fault_group || "无区域异常"}</b>（${n.count} 起）</div>
        ${n.splitter && n.splitter !== "—" ? `<div><span style="color:#64748b;">分光器线索：</span><b>${n.splitter}</b></div>` : ""}
        ${n.cause ? `<div><span style="color:#64748b;">疑似外因：</span>${n.cause}</div>` : ""}
        <div><span style="color:#64748b;">涉及处理人：</span>${n.handlers || "—"}</div>
        <div style="margin-top:4px;color:#165dff;font-size:11.5px;">点击节点直接打开工单证据与通通研判抽屉 →</div>
      </div>
    `;
  };

  chart.setOption({
    animationDuration: 320,
    backgroundColor: "#f6f9fc",
    tooltip: {
      trigger: "item",
      backgroundColor: "#ffffff",
      borderColor: "#cbd5e1",
      borderWidth: 1,
      textStyle: { color: "#1e293b" },
      formatter: tooltipFmt,
    },
    dataZoom: [
      { type: "inside", xAxisIndex: 0, filterMode: "none" },
      { type: "inside", yAxisIndex: 0, filterMode: "none" },
    ],
    grid: { top: 14, right: 14, bottom: 22, left: 38 },
    xAxis: {
      type: "value",
      min: xMin,
      max: xMax,
      splitNumber: 6,
      axisLine: { lineStyle: { color: "#d5dee8" } },
      axisTick: { show: false },
      splitLine: { lineStyle: { color: "#e5ecf4", type: "dashed" } },
      axisLabel: {
        color: "#94a3b8",
        fontSize: 10,
        formatter: (v) => `E${(113.6 + v * 0.005).toFixed(2)}°`,
      },
    },
    yAxis: {
      type: "value",
      min: yMin,
      max: yMax,
      splitNumber: 5,
      axisLine: { lineStyle: { color: "#d5dee8" } },
      axisTick: { show: false },
      splitLine: { lineStyle: { color: "#e5ecf4", type: "dashed" } },
      axisLabel: {
        color: "#94a3b8",
        fontSize: 10,
        formatter: (v) => `N${(34.35 + v * 0.004).toFixed(2)}°`,
      },
    },
    series: [
      // 1) 行政片区轮廓底框
      {
        type: "custom",
        silent: true,
        z: 1,
        renderItem: (params, api) => {
          const z = zones[params.dataIndex];
          if (!z) return null;
          const p1 = api.coord([z.x0, z.y1]);
          const p2 = api.coord([z.x1, z.y0]);
          const w = Math.max(24, p2[0] - p1[0]);
          const h = Math.max(24, p2[1] - p1[1]);
          return {
            type: "group",
            children: [
              {
                type: "rect",
                shape: { x: p1[0], y: p1[1], width: w, height: h, r: 6 },
                style: {
                  fill: z.alert_count > 0 ? "rgba(255, 255, 255, 0.85)" : "rgba(241, 245, 249, 0.65)",
                  stroke: z.alert_count > 0 ? "#94a3b8" : "#cbd5e1",
                  lineWidth: 1.2,
                  lineDash: [5, 4],
                },
              },
              {
                type: "text",
                style: {
                  x: p1[0] + 8,
                  y: p1[1] + 7,
                  text: `${z.county}${z.alert_count > 0 ? ` · ${z.alert_count}处异常` : ""}`,
                  fill: z.alert_count > 0 ? "#1e293b" : "#64748b",
                  font: "600 11.5px 'Microsoft YaHei', sans-serif",
                },
              },
            ],
          };
        },
        data: zones.map((z, idx) => [idx]),
      },
      // 2) ODN 镇级汇聚骨干拓扑连线
      {
        type: "lines",
        coordinateSystem: "cartesian2d",
        silent: true,
        z: 2,
        lineStyle: { color: "#cbd5e1", width: 1, opacity: 0.75, type: "solid" },
        data: linkLines,
      },
      // 3) 常规 / 无异常节点
      {
        name: "常规",
        type: "scatter",
        z: 3,
        itemStyle: { color: "#94a3b8", borderColor: "#ffffff", borderWidth: 1.2, opacity: 0.8 },
        data: normalPts,
      },
      // 4) 苗头提示节点
      {
        name: "苗头",
        type: "scatter",
        z: 4,
        itemStyle: { color: "#165dff", borderColor: "#ffffff", borderWidth: 1.6 },
        label: {
          show: false,
          position: "top",
          formatter: (p) => p.data.name,
          fontSize: 11,
          color: "#1e3a8a",
        },
        emphasis: { label: { show: true } },
        data: earlyPts,
      },
      // 5) 关注节点
      {
        name: "关注",
        type: "scatter",
        z: 5,
        itemStyle: { color: "#d97706", borderColor: "#ffffff", borderWidth: 2, shadowBlur: 6, shadowColor: "rgba(217,119,6,0.28)" },
        label: {
          show: true,
          position: "top",
          distance: 4,
          formatter: (p) => `${p.data.name} ${p.data.value[2]}`,
          fontSize: 11,
          fontWeight: 600,
          color: "#78350f",
          backgroundColor: "rgba(255,251,235,0.94)",
          borderColor: "#fcd34d",
          borderWidth: 1,
          borderRadius: 3,
          padding: [2, 5],
        },
        labelLayout: { moveOverlap: "shiftY" },
        data: watchPts,
      },
      // 6) 重点预警节点（克制脉动红圈）
      {
        name: "重点预警",
        type: "effectScatter",
        z: 6,
        rippleEffect: { brushType: "stroke", scale: 2.2, period: 4.5 },
        itemStyle: { color: "#d91e2a", borderColor: "#ffffff", borderWidth: 2, shadowBlur: 8, shadowColor: "rgba(217,30,42,0.35)" },
        label: {
          show: true,
          position: "top",
          distance: 5,
          formatter: (p) => `${p.data.name} · ${p.data.value[2]}起`,
          fontSize: 11.5,
          fontWeight: 700,
          color: "#ffffff",
          backgroundColor: "#0f1b2d",
          borderColor: "#d91e2a",
          borderWidth: 1,
          borderRadius: 3,
          padding: [2, 6],
        },
        labelLayout: { moveOverlap: "shiftY" },
        data: focusPts,
      },
    ],
  });

  chart.off("click");
  chart.on("click", (params) => {
    const n = params?.data?.node;
    if (n && onNodeClick) onNodeClick(n);
  });
}

/** 近 14 天滚动窗口聚集趋势线（带 3 起关注线 & 5 起重点线） */
export function renderTrendChart(el, trendData) {
  const chart = getChart(el);
  if (!chart || !trendData) return;
  const series = (trendData.series || []).map((s, idx) => ({
    name: `${s.region_name} · ${s.fault_group.replace(/\(.*\)/, "")}`,
    type: "line",
    smooth: false,
    symbol: "circle",
    symbolSize: 6,
    lineStyle: { width: idx === 0 ? 2.5 : 2, color: PALETTE[idx % PALETTE.length] },
    itemStyle: { color: PALETTE[idx % PALETTE.length] },
    data: s.values,
    markLine: idx === 0
      ? {
          silent: true,
          symbol: "none",
          label: { position: "insideEndTop", fontSize: 11 },
          data: [
            {
              yAxis: trendData.focus_threshold,
              name: "重点线",
              lineStyle: { color: "#d91e2a", type: "dashed", width: 1.5 },
              label: { formatter: `重点线 ${trendData.focus_threshold}起`, color: "#d91e2a" },
            },
            {
              yAxis: trendData.watch_threshold,
              name: "关注线",
              lineStyle: { color: "#d97706", type: "dotted", width: 1.4 },
              label: { formatter: `关注线 ${trendData.watch_threshold}起`, color: "#b45309" },
            },
          ],
        }
      : undefined,
  }));

  chart.setOption({
    animationDuration: 300,
    tooltip: { trigger: "axis" },
    legend: { top: 2, left: 0, textStyle: { fontSize: 11.5, color: "#334155" }, itemWidth: 14, itemHeight: 8 },
    grid: { top: 48, right: 16, bottom: 24, left: 32 },
    xAxis: {
      type: "category",
      data: trendData.dates || [],
      axisLine: { lineStyle: { color: "#cbd5e1" } },
      axisLabel: { color: "#64748b", fontSize: 11 },
    },
    yAxis: {
      type: "value",
      minInterval: 1,
      splitLine: { lineStyle: { color: "#edf1f6" } },
      axisLabel: { color: "#64748b", fontSize: 11 },
    },
    series: series.length ? series : [{ type: "line", data: [] }],
  });
}

/** 6 个 4 小时时段报障潮汐柱状图 */
export function renderHourlyChart(el, hourly) {
  const chart = getChart(el);
  if (!chart) return;
  chart.setOption({
    animationDuration: 300,
    tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
    legend: { top: 2, right: 8, textStyle: { fontSize: 12, color: "#334155" } },
    grid: { top: 34, right: 14, bottom: 28, left: 36 },
    xAxis: {
      type: "category",
      data: hourly.map((h) => h.slot),
      axisLine: { lineStyle: { color: "#cbd5e1" } },
      axisLabel: { color: "#475569", fontSize: 11.5 },
    },
    yAxis: {
      type: "value",
      minInterval: 1,
      splitLine: { lineStyle: { color: "#edf1f6" } },
      axisLabel: { color: "#64748b", fontSize: 11 },
    },
    series: [
      { name: "本期独立事件", type: "bar", barMaxWidth: 26, itemStyle: { color: "#165dff", borderRadius: [3, 3, 0, 0] }, data: hourly.map((h) => h.current) },
      { name: "上期同期", type: "bar", barMaxWidth: 26, itemStyle: { color: "#cbd5e1", borderRadius: [3, 3, 0, 0] }, data: hourly.map((h) => h.prior) },
    ],
  });
}

/** 调研页：全链路去噪漏斗水平条形图 */
export function renderFunnelChart(el, funnel) {
  const chart = getChart(el);
  if (!chart) return;
  const colors = ["#64748b", "#475569", "#2563eb", "#0f766e", "#d91e2a"];
  chart.setOption({
    animationDuration: 320,
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "shadow" },
      formatter: (params) => {
        const idx = params[0].dataIndex;
        const item = funnel[idx];
        return `<b>${item.stage}</b><br/>数量：<b>${item.count}</b>${item.removed ? `<br/>本环节过滤：${item.removed}` : ""}<br/><span style="color:#94a3b8">${item.desc}</span>`;
      },
    },
    grid: { top: 12, right: 56, bottom: 16, left: 190 },
    xAxis: { type: "value", splitLine: { lineStyle: { color: "#edf1f6" } }, axisLabel: { color: "#64748b", fontSize: 11 } },
    yAxis: {
      type: "category",
      inverse: true,
      data: funnel.map((f) => f.stage),
      axisLine: { lineStyle: { color: "#cbd5e1" } },
      axisLabel: { color: "#1e293b", fontSize: 12, fontWeight: 500 },
    },
    series: [
      {
        type: "bar",
        barMaxWidth: 22,
        data: funnel.map((f, i) => ({ value: f.count, itemStyle: { color: colors[i % colors.length], borderRadius: [0, 3, 3, 0] } })),
        label: { show: true, position: "right", color: "#0f172a", fontWeight: 600, fontSize: 12 },
      },
    ],
  });
}

/** 调研页：历史回放提前量对比条形图 */
export function renderReplayChart(el, items) {
  const chart = getChart(el);
  if (!chart) return;
  const valid = (items || []).filter((x) => x.lead_days !== null && x.lead_days !== undefined);
  chart.setOption({
    animationDuration: 320,
    tooltip: {
      trigger: "axis",
      formatter: (params) => {
        const it = valid[params[0].dataIndex];
        return `<b>${it.county}·${it.region}</b><br/>系统预警日：${it.sys_focus_date}<br/>模拟人工发现：${it.manual_found_date}<br/>提前发现：<b>${it.lead_days} 天</b>`;
      },
    },
    grid: { top: 20, right: 86, bottom: 26, left: 86 },
    xAxis: { type: "value", name: "天", nameTextStyle: { color: "#64748b", fontSize: 11 }, splitLine: { lineStyle: { color: "#edf1f6" } } },
    yAxis: { type: "category", data: valid.map((x) => x.region), axisLabel: { color: "#1e293b", fontSize: 12, fontWeight: 600 } },
    series: [
      {
        type: "bar",
        barMaxWidth: 24,
        data: valid.map((x) => x.lead_days),
        itemStyle: { color: "#165dff", borderRadius: [0, 3, 3, 0] },
        label: { show: true, position: "right", formatter: "提前 {c} 天", color: "#165dff", fontWeight: 700, fontSize: 12 },
      },
    ],
  });
}
