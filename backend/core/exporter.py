"""导出多 Sheet《区域性障碍预警汇总与批量整治清单.xlsx》以及政企红头风格可打印 HTML 日报/周期报告。"""
from __future__ import annotations

from html import escape as esc
from io import BytesIO
import pandas as pd


def export_summary_excel(
    summary_df: pd.DataFrame,
    records_df: pd.DataFrame,
    settings_dict: dict,
    dispositions: dict[str, dict] | None = None,
) -> bytes:
    dispositions = dispositions or {}
    buf = BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        if not summary_df.empty:
            s_out = summary_df.copy()
            s_out["处置状态"] = [
                dispositions.get(f"{r['region_id']}||{r['故障类别']}", {}).get("status", "待核实")
                for _, r in s_out.iterrows()
            ]
            s_out["现场核实结论"] = [
                dispositions.get(f"{r['region_id']}||{r['故障类别']}", {}).get("verified_cause", "")
                for _, r in s_out.iterrows()
            ]
            s_out["处置备注"] = [
                dispositions.get(f"{r['region_id']}||{r['故障类别']}", {}).get("action_note", "")
                for _, r in s_out.iterrows()
            ]
            drop_cols = [c for c in ("region_id", "场景类型", "主原因标签") if c in s_out.columns]
            s_out.drop(columns=drop_cols).to_excel(writer, sheet_name="区域障碍预警汇总表", index=False)
        else:
            pd.DataFrame({"提示": ["当前窗口无预警记录"]}).to_excel(writer, sheet_name="区域障碍预警汇总表", index=False)

        if not summary_df.empty and not records_df.empty:
            alert_rids = set(
                summary_df[summary_df["预警级别"].isin(["重点预警", "关注", "苗头"])]["region_id"].tolist()
            )
            ev = records_df[
                records_df["region_id"].isin(alert_rids) & (~records_df["exact_dup"]) & (~records_df["is_excluded"])
            ].copy()
            keep = [
                c
                for c in [
                    "incident_id", "source", "occurred_at", "county", "town", "region_name",
                    "splitter_tag", "address_masked", "user_key", "handler", "rep_15", "rep_30",
                    "stage_raw", "reason_raw", "symptom", "cause", "cls_evidence",
                ]
                if c in ev.columns
            ]
            ev[keep].sort_values(["region_name", "occurred_at"], ascending=[True, False]).to_excel(
                writer, sheet_name="预警关联脱敏工单证据", index=False
            )

        cfg_df = pd.DataFrame([{"参数项": k, "当前配置值": str(v)} for k, v in settings_dict.items()])
        cfg_df.to_excel(writer, sheet_name="预警规则口径快照", index=False)
    return buf.getvalue()


def render_printable_report_html(
    insights: dict,
    summary_df: pd.DataFrame,
    settings_dict: dict,
    source_label: str,
    dispositions: dict[str, dict] | None = None,
    daily: bool = True,
) -> str:
    dispositions = dispositions or {}
    title = "区县宽带区域性障碍研判日报" if daily else f"近 {insights['days']} 天宽带区域性障碍治理周期报告"
    date_str = insights.get("last", "")
    periods = insights.get("periods", ["", "", "", ""])
    focus_df = summary_df[summary_df["预警级别"] == "重点预警"] if not summary_df.empty else pd.DataFrame()
    watch_df = summary_df[summary_df["预警级别"] == "关注"] if not summary_df.empty else pd.DataFrame()

    prior = insights.get("prior")
    delta_txt = "上期历史不足"
    if prior is not None:
        d = insights["total"] - prior
        delta_txt = f"较上期增加 {d} 起" if d > 0 else (f"较上期减少 {-d} 起" if d < 0 else "与上期持平")

    def _rows_html(df_sub: pd.DataFrame) -> str:
        if df_sub.empty:
            return '<tr><td colspan="8" style="text-align:center;color:#64748b;">本期暂无此类片区</td></tr>'
        trs = []
        for _, r in df_sub.iterrows():
            disp = dispositions.get(f"{r['region_id']}||{r['故障类别']}", {})
            st = disp.get("status", "待核实")
            trs.append(
                f"<tr>"
                f"<td><strong>{esc(str(r['预警级别']))}</strong></td>"
                f"<td>{esc(str(r['区县']))} · {esc(str(r['乡镇/街道']))} · <b>{esc(str(r['小区/村']))}</b></td>"
                f"<td>{esc(str(r['城乡属性']))}</td>"
                f"<td>{esc(str(r['故障类别']))}</td>"
                f"<td><b>{r['独立事件数']}</b> 起（{r['已识别账号数']}账号 / {r['无账号事件']}待核）</td>"
                f"<td>{esc(str(r['疑似共性原因']))}</td>"
                f"<td>{esc(str(r['涉及处理人']))}</td>"
                f"<td>{esc(st)}</td>"
                f"</tr>"
                f"<tr class='adv-row'><td colspan='8'><b>排查建议：</b>{esc(str(r['整治建议']))}"
                + (f" ｜ <b>现场回填：</b>{esc(disp.get('verified_cause',''))} {esc(disp.get('action_note',''))}" if disp.get("verified_cause") or disp.get("action_note") else "")
                + "</td></tr>"
            )
        return "".join(trs)

    dim_causes = insights.get("dims", {}).get("疑似原因", [])[:8]
    cause_rows = "".join(
        f"<tr><td>{esc(str(r['名称']))}</td><td>{r['本期']}</td><td>{r['上期']}</td><td>{r['增量']}</td><td>{esc(str(r['环比']))}</td><td>{esc(str(r['走势']))}</td></tr>"
        for r in dim_causes
    )

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>{esc(date_str)} {esc(title)}</title>
<style>
  body {{ font-family: "Microsoft YaHei", "PingFang SC", sans-serif; color: #1e293b; background: #f8fafc; margin: 0; padding: 28px; }}
  .sheet {{ max-width: 1020px; margin: 0 auto; background: #fff; border: 1px solid #cbd5e1; padding: 36px 42px; }}
  .masthead {{ border-bottom: 3px solid #d91e2a; padding-bottom: 14px; margin-bottom: 20px; display: flex; justify-content: space-between; align-items: flex-end; }}
  .masthead h1 {{ margin: 0; font-size: 24px; color: #0f172a; letter-spacing: 0.02em; }}
  .masthead .tag {{ color: #d91e2a; font-weight: 700; font-size: 13px; margin-bottom: 4px; }}
  .masthead .meta {{ font-size: 13px; color: #475569; text-align: right; line-height: 1.6; }}
  .kpi-strip {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 22px; }}
  .kpi {{ border: 1px solid #e2e8f0; border-top: 3px solid #165dff; padding: 12px 14px; background: #f8fafc; }}
  .kpi.danger {{ border-top-color: #d91e2a; }}
  .kpi small {{ display: block; color: #64748b; font-size: 12px; }}
  .kpi b {{ font-size: 24px; color: #0f172a; }}
  h2 {{ font-size: 16px; border-left: 4px solid #165dff; padding-left: 10px; margin: 22px 0 10px; color: #0f172a; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; margin-bottom: 14px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 8px 10px; text-align: left; vertical-align: top; }}
  th {{ background: #f1f5f9; color: #334155; font-weight: 600; }}
  .adv-row td {{ background: #f8fafc; color: #334155; font-size: 12px; }}
  .foot {{ margin-top: 22px; padding-top: 12px; border-top: 1px dashed #cbd5e1; font-size: 12px; color: #64748b; line-height: 1.7; }}
  @media print {{ body {{ background: #fff; padding: 0; }} .sheet {{ border: none; padding: 0; }} }}
</style>
</head>
<body>
  <div class="sheet">
    <div class="masthead">
      <div>
        <div class="tag" style="display:flex;align-items:center;gap:7px;"><svg viewBox="510 101 91 71" width="24" height="19" aria-hidden="true"><path fill="#E60027" d="M538.7,145.6l5.1-5l-4-4l4-4.1l-5.1-5l-4,4l-2.7-2.7c-4.2-4.2-11.2-4.2-15.4,0c-2.1,2.1-3.2,4.9-3.2,7.7c0,2.8,1,5.6,3.2,7.7c4.2,4.3,11.2,4.3,15.4,0c0.9-0.9,1.8-1.8,2.7-2.7L538.7,145.6z M527,139.2c-1.5,1.5-3.9,1.5-5.3,0c-0.7-0.7-1.1-1.7-1.1-2.6c0-1,0.4-2,1.1-2.7c1.5-1.5,3.9-1.5,5.3,0c1.2,1.2,2.6,2.7,2.6,2.7S528.2,138,527,139.2 M594.2,128.9c-4.2-4.2-11.2-4.2-15.4,0c-1.2,1.2-2.7,2.7-2.7,2.7l-4-4l-5,5l4,4.1l-4,4l5,5l4-4c0,0,1.5,1.4,2.7,2.7c4.3,4.3,11.2,4.3,15.4,0c2.1-2.1,3.2-4.9,3.2-7.7C597.4,133.8,596.3,131,594.2,128.9 M589.1,139.2c-1.5,1.5-3.8,1.5-5.3,0c-1.2-1.2-2.7-2.6-2.7-2.6s1.5-1.5,2.7-2.7c1.5-1.5,3.9-1.5,5.3,0c0.7,0.7,1.1,1.7,1.1,2.7C590.2,137.5,589.9,138.5,589.1,139.2 M560.5,136.6c0,0,11.9-11.9,13-13c4.3-4.3,4.3-11.2,0-15.4c-4.2-4.2-11.1-4.2-15.4,0c-1.7,1.7-2.6,2.7-2.6,2.7s-1-1-2.6-2.7c-4.3-4.2-11.2-4.2-15.4,0c-4.3,4.3-4.3,11.2,0,15.4l13.1,13c0,0-11.9,11.8-13.1,13c-4.3,4.3-4.3,11.2,0,15.4c4.3,4.2,11.2,4.2,15.4,0c1.7-1.7,2.6-2.7,2.6-2.7s1,1,2.6,2.7c4.3,4.2,11.2,4.2,15.4,0c4.3-4.3,4.3-11.2,0-15.4C572.4,148.4,560.5,136.6,560.5,136.6 M542.4,118.5c-1.4-1.5-1.4-3.8,0-5.3c1.5-1.4,3.9-1.4,5.3,0l2.7,2.7l-4,4l5,5.1l4-4l4,4l5-5.1l-4-4c0,0,1.2-1.3,2.7-2.7c1.5-1.4,3.8-1.4,5.3,0c1.5,1.5,1.5,3.8,0,5.3c-1.5,1.5-13.1,13.1-13.1,13.1S543.9,120,542.4,118.5 M568.5,160c-1.5,1.4-3.8,1.4-5.3,0c-1.4-1.4-2.7-2.7-2.7-2.7l4-4l-5-5l-4,4l-4-4l-5,5l4,4c0,0-1.3,1.2-2.7,2.7c-1.4,1.4-3.8,1.4-5.3,0c-1.4-1.5-1.4-3.9,0-5.3c1.5-1.5,13-13.1,13-13.1s11.5,11.6,13.1,13.1C570,156.1,570,158.5,568.5,160"/></svg><span>中国联通区县装维支撑 · 宽带区域性障碍智能预警</span></div>
        <h1>{esc(title)}</h1>
      </div>
      <div class="meta">
        <div>统计截止日：{esc(date_str)}</div>
        <div>统计周期：{esc(periods[0])}（{esc(source_label)}）</div>
        <div>预警口径：近 {settings_dict.get('window_days', 7)} 天 ≥ {settings_dict.get('focus_threshold', 5)} 起重点 / ≥ {settings_dict.get('watch_threshold', 3)} 起关注</div>
      </div>
    </div>

    <div class="kpi-strip">
      <div class="kpi danger"><small>重点预警片区</small><b>{len(focus_df)} 组</b></div>
      <div class="kpi"><small>关注监测片区</small><b>{len(watch_df)} 组</b></div>
      <div class="kpi"><small>近 {insights['days']} 天有效独立事件</small><b>{insights['total']} 起</b><small>{esc(delta_txt)}</small></div>
      <div class="kpi"><small>跨户账号覆盖</small><b>{insights['identified']} 户</b><small>另有 {insights['missing']} 起无账号待核</small></div>
    </div>

    <h2>一、重点与关注区域性隐患清单</h2>
    <table>
      <thead><tr><th>级别</th><th>所属区域</th><th>城乡</th><th>故障大类</th><th>事件规模</th><th>疑似共性原因(待核)</th><th>涉及处理人</th><th>处置状态</th></tr></thead>
      <tbody>{_rows_html(pd.concat([focus_df, watch_df], ignore_index=True) if (not focus_df.empty or not watch_df.empty) else pd.DataFrame())}</tbody>
    </table>

    <h2>二、疑似共性原因多期走势（本期 vs 上期）</h2>
    <table>
      <thead><tr><th>疑似原因</th><th>本期</th><th>上期</th><th>增量</th><th>环比</th><th>走势判断</th></tr></thead>
      <tbody>{cause_rows or '<tr><td colspan="6">暂无趋势数据</td></tr>'}</tbody>
    </table>

    <div class="foot">
      <div><b>口径与合规说明：</b>本报告已自动剔除“随单营销/移机/不会选电视”等非故障单，默认分离个人路由器与自愈恢复单；所有统计均基于脱敏宽带账号与小区/村级地址，不包含联系人姓名、电话及户级门牌。疑似共性原因仅作辅助排查提示，最终根因须由一线装维现场核实确认。</div>
    </div>
  </div>
</body>
</html>"""
