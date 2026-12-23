"""Presentation data for the local map component and the standalone HTML.
The ranking, levels and event identifiers all come from the V3 pipeline.
"""
from pathlib import Path
import json
import pandas as pd
import streamlit as st

UI = Path(__file__).with_name("ui")
DAYS = (3, 7, 15, 30)
PROOF = {
    "incident_id": "聚合事件号", "occurred_at": "报修时间", "source": "记录来源",
    "user_key": "脱敏账号", "splitter_tag": "分光器", "cause": "原因线索",
    "dup_link": "合并线索", "address_masked": "脱敏地点", "handler": "处理人",
    "reason_raw": "故障原因", "stage_raw": "阶段汇报", "cls_evidence": "归类依据"
}


def map_data(regions, summary, valid, records, end, cfg, source, available=True):
    """Use the same half-open time window as summarize, at each of 14 cutoffs."""
    ends = pd.date_range(end=end, periods=14)
    span = pd.Timedelta(days=cfg.window_days)
    dates = ends.strftime("%Y-%m-%d").tolist()
    groups = []
    evidence = {}
    if not summary.empty:
        data = valid[valid.occurred_at.between(ends[0] - span, end, inclusive="right")]
        by_pair = {(r, f): rows.sort_values("occurred_at") for (r, f), rows in
                   data.groupby(["region_id", "fault_group"], sort=False)}
        ids = set()
        for row in summary.to_dict("records"):
            subset = by_pair[(row["region_id"], row["故障类别"])]
            times = subset.occurred_at
            start = times.searchsorted(ends - span, side="right")
            stop = times.searchsorted(ends, side="right")
            events = subset.incident_id.astype(str).tolist()
            ids.update(events)
            groups.append(dict(
                rid=str(row["region_id"]), fault=row["故障类别"], level=row["预警级别"],
                n=int(row["独立事件数"]), users=int(row["已识别账号数"]), missing=int(row["无账号事件"]),
                lead=row["疑似共性原因(待核实)"], splitter=row["高频分光器线索"],
                action=row["整治建议"], manual=int(row["仅台账非系统单"]),
                repeat=int(row["原15/30天单户检出"]) if available else None,
                curve=(stop-start).tolist(), ids=events, slices=list(zip(start.tolist(),stop.tolist()))
            ))
        matched = records[records.incident_id.isin(ids) & (records.occurred_at <= end)]
        matched = matched.sort_values(["occurred_at","incident_id"], ascending=False)
        for row in matched[list(PROOF)].itertuples(index=False, name=None):
            values = ["—" if pd.isna(v) or v=="" else str(v) for v in row]
            evidence.setdefault(values[0], []).append(values)
    areas = [dict(rid=str(r['region_id']), name=r['region_name'], county=r['county'],
                  town=r['town'], grid=r.get('grid','—')) for r in regions]
    return dict(source=source, days=cfg.window_days, focus=cfg.focus_threshold,
                watch=cfg.watch_threshold, dates=dates, groups=groups, areas=areas,
                fields=list(PROOF.values()), evidence=evidence,
                first=str(records.occurred_at.min())[:10] if len(records) else None)


def sync_action():
    state = st.session_state
    change = state.get("radar_link", {}).get("action") or {}
    if change.get("days") in DAYS:
        state["time_window"] = change["days"]
    pair = change.get("pair")
    if isinstance(pair, list) and len(pair)==2 and all(isinstance(x, str) for x in pair):
        state["map_pair"] = pair
        if change.get("open"):
            state["radar_tabs"] = "区域预警与证据"
            state["jump_target"] = pair


def display(payload, version):
    payload.update(version=version, selected=st.session_state.get("map_pair"))
    js = (UI/"map.js").read_text("utf8") + """
export default function({parentElement, data, setTriggerValue}) {
    const host = parentElement.querySelector('.r4');
    const last = host.radarState;
    const state = !last || last.version !== data.version ? {version:data.version} : last;
    host.radarState = state;
    return mountRadar(host, data, state, action => setTriggerValue("action", action));
}"""
    view = st.components.v2.component("regional_radar_v4", html='<div class="r4"></div>',
                                      js=js, css=(UI/"map.css").read_text("utf8")+(UI/"typography.css").read_text("utf8"))
    view(key="radar_link", data=payload, on_action_change=sync_action)
