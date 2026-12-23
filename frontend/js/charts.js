/** ECharts 5 新野兽派（Neo-Brutalism）工程级可视化组件（离线运行，与主界面高对比墨线体系 100% 协调） */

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

const PALETTE = ["#e60012", "#2563eb", "#d97706", "#059669", "#7c3aed"];
const NEO_TOOLTIP = {
  backgroundColor: "#ffffff",
  borderColor: "#111111",
  borderWidth: 2,
  textStyle: { color: "#111111", fontSize: 12 },
  extraCssText: "box-shadow: 4px 4px 0 #111111; border-radius: 0;",
};

/** 联通新野兽派片区空间态势图（暖纸测绘网格 + 粗黑框硬投影行政区 + ODN 拓扑连线 + 重点红点） */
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

  let xMin = 0, xMax = 100, yMin = 0, yMax = 100;
  if (selectedCounty !== "全部" && zones.length) {
    xMin = Math.max(0, Math.min(...zones.map((z) => z.x0)) - 4);
    xMax = Math.min(100, Math.max(...zones.map((z) => z.x1)) + 4);
    yMin = Math.max(0, Math.min(...zones.map((z) => z.y0)) - 4);
    yMax = Math.min(100, Math.max(...zones.map((z) => z.y1)) + 4);
  }

  const visibleCoordSet = new Set(nodes.map((n) => `${n.x},${n.y}`));
  const linkLines = allLinks
    .filter((seg) => selectedCounty === "全部" || visibleCoordSet.has(`${seg[1][0]},${seg[1][1]}`))
    .map((seg) => ({ coords: seg }));

  const tooltipFmt = (params) => {
    const n = params?.data?.node;
    if (!n) return "";
    const lvBg =
      n.level === "重点预警" ? "#e60012;color:#fff" : n.level === "关注" ? "#ffe14d;color:#111" : n.level === "苗头" ? "#dbeafe;color:#111" : "#f5f2eb;color:#111";
    return `
      <div style="font-size:12.5px;line-height:1.6;min-width:215px;">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;border-bottom:2px solid #111111;padding-bottom:4px;margin-bottom:5px;">
          <b style="font-size:13.5px;color:#111111;">${n.region_name}</b>
          <span style="background:${lvBg};border:1.5px solid #111;padding:0 6px;font-weight:800;font-size:11px;">${n.level}</span>
        </div>
        <div><b>归属：</b>${n.county} · ${n.town}（${n.scene_label}）</div>
        <div><b>障碍：</b><b>${n.fault_group || "无区域异常"}</b>（${n.count} 起）</div>
        ${n.splitter && n.splitter !== "—" ? `<div><b>分光器线索：</b>${n.splitter}</div>` : ""}
        ${n.cause ? `<div><b>疑似外因：</b>${n.cause}</div>` : ""}
        <div><b>涉及处理人：</b>${n.handlers || "—"}</div>
        <div style="margin-top:4px;color:#2563eb;font-weight:800;font-size:11.5px;">点击节点直接打开证据与通通研判抽屉 →</div>
      </div>
    `;
  };

  chart.setOption({
    animation: false,
    backgroundColor: "#fffdf7",
    tooltip: { ...NEO_TOOLTIP, trigger: "item", formatter: tooltipFmt },
    dataZoom: [
      { type: "inside", xAxisIndex: 0, filterMode: "none" },
      { type: "inside", yAxisIndex: 0, filterMode: "none" },
    ],
    grid: { top: 14, right: 26, bottom: 24, left: 54 },
    xAxis: {
      type: "value",
      min: xMin,
      max: xMax,
      splitNumber: 6,
      axisLine: { lineStyle: { color: "#111111", width: 1.8 } },
      axisTick: { show: true, lineStyle: { color: "#111111" } },
      splitLine: { lineStyle: { color: "#e3dccd", type: "dashed" } },
      axisLabel: {
        color: "#404040",
        fontSize: 10,
        fontWeight: 700,
        fontFamily: "Consolas, monospace",
        formatter: (v) => `E${(113.6 + v * 0.005).toFixed(2)}°`,
      },
    },
    yAxis: {
      type: "value",
      min: yMin,
      max: yMax,
      splitNumber: 5,
      axisLine: { lineStyle: { color: "#111111", width: 1.8 } },
      axisTick: { show: true, lineStyle: { color: "#111111" } },
      splitLine: { lineStyle: { color: "#e3dccd", type: "dashed" } },
      axisLabel: {
        color: "#404040",
        fontSize: 10,
        fontWeight: 700,
        fontFamily: "Consolas, monospace",
        formatter: (v) => `N${(34.35 + v * 0.004).toFixed(2)}°`,
      },
    },
    series: [
      // 1) 新野兽派粗墨线 + 硬偏移投影行政分区框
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
          const titleTxt = `${z.county}${z.alert_count > 0 ? ` · ${z.alert_count}处异常` : ""}`;
          return {
            type: "group",
            children: [
              // 硬偏移底影
              {
                type: "rect",
                shape: { x: p1[0] + 4, y: p1[1] + 4, width: w, height: h },
                style: { fill: "#111111", opacity: 0.16 },
              },
              // 分区主体白箱
              {
                type: "rect",
                shape: { x: p1[0], y: p1[1], width: w, height: h },
                style: {
                  fill: z.alert_count > 0 ? "#ffffff" : "#f5f2eb",
                  stroke: "#111111",
                  lineWidth: 1.8,
                },
              },
              // 顶部黄底黑字铭牌
              {
                type: "rect",
                shape: { x: p1[0], y: p1[1], width: Math.min(w, titleTxt.length * 9 + 18), height: 21 },
                style: {
                  fill: z.alert_count > 0 ? "#ffe14d" : "#e7e2d5",
                  stroke: "#111111",
                  lineWidth: 1.5,
                },
              },
              {
                type: "text",
                style: {
                  x: p1[0] + 7,
                  y: p1[1] + 5,
                  text: titleTxt,
                  fill: "#111111",
                  font: "800 11px 'Microsoft YaHei', sans-serif",
                },
              },
            ],
          };
        },
        data: zones.map((z, idx) => [idx]),
      },
      // 2) ODN 拓扑连线
      {
        type: "lines",
        coordinateSystem: "cartesian2d",
        silent: true,
        z: 2,
        lineStyle: { color: "#111111", width: 1, opacity: 0.25, type: "dashed" },
        data: linkLines,
      },
      // 3) 常规节点
      {
        name: "常规",
        type: "scatter",
        z: 3,
        itemStyle: { color: "#d4cdc0", borderColor: "#111111", borderWidth: 1.2 },
        data: normalPts,
      },
      // 4) 苗头节点
      {
        name: "苗头",
        type: "scatter",
        z: 4,
        itemStyle: { color: "#2563eb", borderColor: "#111111", borderWidth: 1.8 },
        data: earlyPts,
      },
      // 5) 关注节点（明黄填色 + 纯黑粗边）
      {
        name: "关注",
        type: "scatter",
        z: 5,
        itemStyle: { color: "#ffe14d", borderColor: "#111111", borderWidth: 2 },
        label: {
          show: true,
          position: "top",
          distance: 4,
          formatter: (p) => `${p.data.name} ${p.data.value[2]}`,
          fontSize: 11,
          fontWeight: 800,
          color: "#111111",
          backgroundColor: "#ffe14d",
          borderColor: "#111111",
          borderWidth: 1.5,
          borderRadius: 0,
          padding: [2, 5],
        },
        labelLayout: { moveOverlap: "shiftY" },
        data: watchPts,
      },
      // 6) 重点预警节点（联通红 + 纯黑粗边 + 黑底黄字强对比标签）
      {
        name: "重点预警",
        type: "effectScatter",
        z: 6,
        rippleEffect: { brushType: "stroke", scale: 2.2, period: 4.2 },
        itemStyle: { color: "#e60012", borderColor: "#111111", borderWidth: 2.2 },
        label: {
          show: true,
          position: "top",
          distance: 5,
          formatter: (p) => `${p.data.name}·${p.data.value[2]}起`,
          fontSize: 11.5,
          fontWeight: 800,
          color: "#ffe14d",
          backgroundColor: "#111111",
          borderColor: "#111111",
          borderWidth: 1.5,
          borderRadius: 0,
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

/** 近 14 天滚动窗口聚集趋势线（新野兽派粗折线 + 实黑轴） */
export function renderTrendChart(el, trendData) {
  const chart = getChart(el);
  if (!chart || !trendData) return;
  const series = (trendData.series || []).map((s, idx) => ({
    name: `${s.region_name} · ${s.fault_group.replace(/\(.*\)/, "")}`,
    type: "line",
    smooth: false,
    symbol: "rect",
    symbolSize: 7,
    lineStyle: { width: idx === 0 ? 3 : 2.4, color: PALETTE[idx % PALETTE.length] },
    itemStyle: { color: PALETTE[idx % PALETTE.length], borderColor: "#111111", borderWidth: 1.2 },
    data: s.values,
    markLine: idx === 0
      ? {
          silent: true,
          symbol: "none",
          label: { position: "insideEndTop", fontSize: 11, fontWeight: 800 },
          data: [
            {
              yAxis: trendData.focus_threshold,
              name: "重点线",
              lineStyle: { color: "#e60012", type: "dashed", width: 2 },
              label: { formatter: `重点线 ${trendData.focus_threshold}起`, color: "#e60012" },
            },
            {
              yAxis: trendData.watch_threshold,
              name: "关注线",
              lineStyle: { color: "#111111", type: "dotted", width: 1.6 },
              label: { formatter: `关注线 ${trendData.watch_threshold}起`, color: "#111111" },
            },
          ],
        }
      : undefined,
  }));

  chart.setOption({
    animationDuration: 280,
    backgroundColor: "#ffffff",
    tooltip: { ...NEO_TOOLTIP, trigger: "axis" },
    legend: { top: 2, left: 0, textStyle: { fontSize: 11.5, fontWeight: 700, color: "#111111" }, itemWidth: 14, itemHeight: 8 },
    grid: { top: 48, right: 16, bottom: 24, left: 32 },
    xAxis: {
      type: "category",
      data: trendData.dates || [],
      axisLine: { lineStyle: { color: "#111111", width: 1.8 } },
      axisLabel: { color: "#111111", fontSize: 11, fontWeight: 700, fontFamily: "Consolas, monospace" },
    },
    yAxis: {
      type: "value",
      minInterval: 1,
      axisLine: { show: true, lineStyle: { color: "#111111", width: 1.8 } },
      splitLine: { lineStyle: { color: "#e5dfd3", type: "dashed" } },
      axisLabel: { color: "#111111", fontSize: 11, fontWeight: 700, fontFamily: "Consolas, monospace" },
    },
    series: series.length ? series : [{ type: "line", data: [] }],
  });
}

/** 6 个 4 小时时段报障潮汐柱状图（硬黑描边直角柱） */
export function renderHourlyChart(el, hourly) {
  const chart = getChart(el);
  if (!chart) return;
  chart.setOption({
    animationDuration: 280,
    backgroundColor: "#ffffff",
    tooltip: { ...NEO_TOOLTIP, trigger: "axis", axisPointer: { type: "shadow" } },
    legend: { top: 2, right: 8, textStyle: { fontSize: 12, fontWeight: 700, color: "#111111" } },
    grid: { top: 34, right: 14, bottom: 28, left: 36 },
    xAxis: {
      type: "category",
      data: hourly.map((h) => h.slot),
      axisLine: { lineStyle: { color: "#111111", width: 1.8 } },
      axisLabel: { color: "#111111", fontSize: 11.5, fontWeight: 700 },
    },
    yAxis: {
      type: "value",
      minInterval: 1,
      axisLine: { show: true, lineStyle: { color: "#111111", width: 1.8 } },
      splitLine: { lineStyle: { color: "#e5dfd3", type: "dashed" } },
      axisLabel: { color: "#111111", fontSize: 11, fontWeight: 700 },
    },
    series: [
      {
        name: "本期独立事件",
        type: "bar",
        barMaxWidth: 26,
        itemStyle: { color: "#2563eb", borderColor: "#111111", borderWidth: 1.8, borderRadius: 0 },
        data: hourly.map((h) => h.current),
      },
      {
        name: "上期同期",
        type: "bar",
        barMaxWidth: 26,
        itemStyle: { color: "#ffe14d", borderColor: "#111111", borderWidth: 1.8, borderRadius: 0 },
        data: hourly.map((h) => h.prior),
      },
    ],
  });
}

/** 调研页：全链路去噪漏斗水平条形图 */
export function renderFunnelChart(el, funnel) {
  const chart = getChart(el);
  if (!chart) return;
  const colors = ["#e5dfd3", "#dbeafe", "#5ce6a0", "#ffe14d", "#e60012"];
  chart.setOption({
    animationDuration: 300,
    backgroundColor: "#ffffff",
    tooltip: {
      ...NEO_TOOLTIP,
      trigger: "axis",
      axisPointer: { type: "shadow" },
      formatter: (params) => {
        const idx = params[0].dataIndex;
        const item = funnel[idx];
        return `<b>${item.stage}</b><br/>数量：<b>${item.count}</b>${item.removed ? `<br/>本环节过滤：${item.removed}` : ""}<br/><span style="color:#525252">${item.desc}</span>`;
      },
    },
    grid: { top: 12, right: 56, bottom: 16, left: 196 },
    xAxis: {
      type: "value",
      splitNumber: 3,
      axisLine: { show: true, lineStyle: { color: "#111111", width: 1.8 } },
      splitLine: { lineStyle: { color: "#e5dfd3", type: "dashed" } },
      axisLabel: { color: "#111111", fontSize: 11, fontWeight: 700 },
    },
    yAxis: {
      type: "category",
      inverse: true,
      data: funnel.map((f) => f.stage),
      axisLine: { lineStyle: { color: "#111111", width: 1.8 } },
      axisLabel: { color: "#111111", fontSize: 12, fontWeight: 800 },
    },
    series: [
      {
        type: "bar",
        barMaxWidth: 24,
        data: funnel.map((f, i) => ({
          value: f.count,
          itemStyle: { color: colors[i % colors.length], borderColor: "#111111", borderWidth: 1.8, borderRadius: 0 },
        })),
        label: { show: true, position: "right", color: "#111111", fontWeight: 900, fontSize: 12, fontFamily: "Consolas, monospace" },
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
    animationDuration: 300,
    backgroundColor: "#ffffff",
    tooltip: {
      ...NEO_TOOLTIP,
      trigger: "axis",
      formatter: (params) => {
        const it = valid[params[0].dataIndex];
        return `<b>${it.county}·${it.region}</b><br/>系统预警日：${it.sys_focus_date}<br/>模拟人工发现：${it.manual_found_date}<br/>提前发现：<b>${it.lead_days} 天</b>`;
      },
    },
    grid: { top: 20, right: 86, bottom: 26, left: 86 },
    xAxis: {
      type: "value",
      name: "天",
      nameTextStyle: { color: "#111111", fontSize: 11, fontWeight: 800 },
      axisLine: { show: true, lineStyle: { color: "#111111", width: 1.8 } },
      splitLine: { lineStyle: { color: "#e5dfd3", type: "dashed" } },
      axisLabel: { color: "#111111", fontWeight: 700 },
    },
    yAxis: {
      type: "category",
      data: valid.map((x) => x.region),
      axisLine: { lineStyle: { color: "#111111", width: 1.8 } },
      axisLabel: { color: "#111111", fontSize: 12, fontWeight: 800 },
    },
    series: [
      {
        type: "bar",
        barMaxWidth: 24,
        data: valid.map((x) => x.lead_days),
        itemStyle: { color: "#2563eb", borderColor: "#111111", borderWidth: 1.8, borderRadius: 0 },
        label: { show: true, position: "right", formatter: "提前 {c} 天", color: "#111111", fontWeight: 900, fontSize: 12 },
      },
    ],
  });
}
