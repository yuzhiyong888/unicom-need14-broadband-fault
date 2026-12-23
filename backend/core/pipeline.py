"""核心分析与预警引擎：
1. 富化与区域识别 + 6类归类（剔除非故障单）
2. 同账号哈希防刷单合并 + 跨源无账号同日1对1疑似合并
3. 滚动窗口 7天5起预警 + 近14天趋势曲线 + 历史生命周期回放
4. 多维对比（环比/三期连升/上月同期/6时段潮汐）
5. 真实预警需求调研分析引擎（全链路去噪漏斗、周期×门槛灵敏度矩阵、城乡双场景剖析、回放提前量评估）
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import pandas as pd

from .address import extract_region, region_info
from .classify import classify
from .offline_model import predict_offline
from .regions_data import REGIONS as DEFAULT_REGIONS, SCENE_LABEL


@dataclass
class Settings:
    window_days: int = 7
    watch_threshold: int = 3
    focus_threshold: int = 5
    early_enabled: bool = True
    early_days: int = 3
    early_threshold: int = 2
    only_regional_cats: bool = True
    dup_days: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


LEVELS = ["常规", "苗头", "关注", "重点预警"]
LEVEL_RANK = {lv: i for i, lv in enumerate(LEVELS)}


def enrich(
    records: pd.DataFrame,
    regions: list[dict] | None = None,
    corrections: dict | None = None,
) -> pd.DataFrame:
    regs = regions if regions is not None else DEFAULT_REGIONS
    corrections = corrections or {}
    df = records.copy().reset_index(drop=True)
    if df.empty:
        return df

    uid_fallback = df["source"].astype(str) + ":" + df["batch_id"].astype(str) + ":" + df["raw_row"].astype(str)
    if "record_uid" not in df.columns:
        df["record_uid"] = uid_fallback
    else:
        missing_uid = df["record_uid"].isna() | (df["record_uid"].astype(str).str.strip().isin(["", "nan", "None"]))
        df.loc[missing_uid, "record_uid"] = uid_fallback.loc[missing_uid]
        df["record_uid"] = df["record_uid"].astype(str)
    if "user_hash" not in df.columns:
        df["user_hash"] = df["user_key"]

    assigned = df["assigned_region"].tolist() if "assigned_region" in df.columns else [None] * len(df)
    addr_cache: dict[str, Any] = {}
    addr_res = []
    for a in df["address_raw"].fillna("").tolist():
        res = addr_cache.get(a)
        if res is None:
            res = extract_region(a, regs)
            addr_cache[a] = res
        addr_res.append(res)

    region_ids = []
    addr_statuses = []
    addr_methods = []
    addr_notes = []
    addr_confs = []
    reg_id_set = {r["region_id"] for r in regs}
    for preset_rid, ar in zip(assigned, addr_res):
        preset_str = str(preset_rid).strip() if pd.notna(preset_rid) else ""
        if preset_str and preset_str in reg_id_set:
            region_ids.append(preset_str)
            addr_statuses.append("已识别")
            addr_methods.append("已登记映射")
            addr_notes.append("")
            addr_confs.append(1.0)
        else:
            region_ids.append(ar.region_id)
            addr_statuses.append(ar.status)
            addr_methods.append(ar.method)
            addr_notes.append(ar.note)
            addr_confs.append(ar.confidence)

    df["region_id"] = region_ids
    df["splitter_tag"] = [a.splitter_tag for a in addr_res]
    if "address_masked" not in df.columns:
        df["address_masked"] = [a.masked_address for a in addr_res]
    else:
        df["address_masked"] = [
            cur if (isinstance(cur, str) and cur.strip()) else a.masked_address
            for cur, a in zip(df["address_masked"], addr_res)
        ]
    df["addr_conf"] = addr_confs
    df["addr_method"] = addr_methods
    df["addr_status"] = addr_statuses
    df["addr_note"] = addr_notes

    reasons = df["reason_raw"].fillna("").astype(str).tolist()
    stages = df["stage_raw"].fillna("").astype(str).tolist() if "stage_raw" in df.columns else [""] * len(df)
    cls_cache: dict[tuple[str, str], Any] = {}
    cls = []
    for r, s in zip(reasons, stages):
        key = (r, s)
        c = cls_cache.get(key)
        if c is None:
            c = classify(r, s)
            cls_cache[key] = c
        cls.append(c)
    df["symptom"] = [c.symptom for c in cls]
    df["location"] = [c.location for c in cls]
    df["cause"] = [c.cause for c in cls]
    df["is_excluded"] = [c.is_excluded for c in cls]
    df["is_regional_cand"] = [c.is_regional_cand for c in cls]
    df["cls_conf"] = [c.confidence for c in cls]
    df["cls_status"] = [c.status for c in cls]
    df["cls_evidence"] = ["；".join(c.evidence) for c in cls]

    # 应用人工校正
    for uid, fix in corrections.items():
        m = df["record_uid"] == uid
        if not m.any():
            continue
        for k, v in fix.items():
            if k in df.columns and v not in (None, ""):
                df.loc[m, k] = v
        if fix.get("region_id"):
            df.loc[m, ["addr_status", "addr_method", "addr_note"]] = ["已识别", "人工校正", "已由人工指定片区"]
        if fix.get("symptom"):
            sym_val = fix["symptom"]
            df.loc[m, "cls_status"] = "人工校正"
            df.loc[m, "is_excluded"] = sym_val == "非故障单(已剔除)"
            df.loc[m, "is_regional_cand"] = sym_val in {
                "户线断(入户光路)",
                "主干/配线光路故障",
                "网速慢/感知质差",
            }
        if fix.get("cause"):
            df.loc[m, "cause"] = fix["cause"]

    reg_map = {r["region_id"]: r for r in regs}
    info = [reg_map.get(r, {}) for r in df["region_id"]]
    df["region_name"] = [x.get("region_name") for x in info]
    df["county"] = [x.get("county") for x in info]
    df["town"] = [x.get("town") for x in info]
    df["grid"] = [x.get("grid") or (f"{x.get('town')}网格" if x.get("town") else "未映射网格") for x in info]
    df["scene_type"] = [x.get("scene_type", "rural") for x in info]
    df["scene_label"] = [x.get("scene_label") or SCENE_LABEL.get(x.get("scene_type", "rural"), "其他片区") for x in info]
    return df


def _uf_find(p: dict[int, int], x: int) -> int:
    while p[x] != x:
        p[x] = p[p[x]]
        x = p[x]
    return x


def build_incidents(df: pd.DataFrame, settings: Settings, split_pairs: set | None = None) -> pd.DataFrame:
    split_pairs = split_pairs or set()
    df = df.copy()
    if df.empty:
        df["exact_dup"] = False
        df["incident_id"] = None
        df["dup_link"] = ""
        df["dup_pending"] = False
        return df

    df["exact_dup"] = False
    dedup_cols = [c for c in ["source", "occurred_at", "address_masked", "user_hash", "reason_raw"] if c in df.columns]
    dup = df.duplicated(subset=dedup_cols, keep="first")
    df.loc[dup[dup].index, "exact_dup"] = True

    valid_mask = (~df["exact_dup"]) & (~df["is_excluded"]) & df["region_id"].notna() & df["occurred_at"].notna()
    work = df.loc[valid_mask].sort_values("occurred_at", kind="mergesort")
    idx = work.index.tolist()
    parent = {i: i for i in idx}
    link_type = {i: "" for i in idx}
    cross_tol_days = int(settings.dup_days)
    same_user_tol_days = int(settings.window_days)

    occ_day_ints = (work["occurred_at"].dt.normalize().astype("int64") // 86_400_000_000_000).tolist()
    rids = work["region_id"].tolist()
    uids = work["record_uid"].astype(str).tolist()
    uhs = work["user_hash"].tolist() if "user_hash" in work.columns else [None] * len(idx)
    uks = work["user_key"].tolist() if "user_key" in work.columns else [None] * len(idx)
    syms = work["symptom"].tolist()
    srcs = work["source"].tolist()
    stgs = work["stage_raw"].fillna("").astype(str).tolist() if "stage_raw" in work.columns else [""] * len(idx)

    # 按片区预先分桶（已按 occurred_at 升序），避免 pandas groupby + itertuples 开销
    by_region: dict[Any, list[tuple]] = {}
    for i_idx, rid, day_i, uid, uh, uk, sym, src, stg in zip(idx, rids, occ_day_ints, uids, uhs, uks, syms, srcs, stgs):
        u_eff = uh if pd.notna(uh) and uh != "" else (uk if pd.notna(uk) and uk != "" else None)
        by_region.setdefault(rid, []).append(
            (i_idx, day_i, uid, str(u_eff) if u_eff is not None else None, sym, src, "未进工单系统" in stg, "未知" in str(sym))
        )

    matched_cross: set[int] = set()
    has_splits = bool(split_pairs)
    for rows in by_region.values():
        n_rows = len(rows)
        for a in range(n_rows):
            ia, da, uida, ua, syma, srca, offa, unka = rows[a]
            for b in range(a + 1, n_rows):
                ib, db, uidb, ub, symb, srcb, offb, unkb = rows[b]
                day_diff = db - da
                if day_diff > same_user_tol_days:
                    break
                if has_splits:
                    pair = (uida, uidb) if uida <= uidb else (uidb, uida)
                    if pair in split_pairs:
                        continue
                if ua is not None and ub is not None and ua == ub and syma == symb:
                    pa, pb = _uf_find(parent, ia), _uf_find(parent, ib)
                    if pa != pb:
                        parent[pb] = pa
                    if not link_type[ia]:
                        link_type[ia] = "同账号窗口合并"
                    if not link_type[ib]:
                        link_type[ib] = "同账号窗口合并"
                    continue

                if (
                    (not offa and not offb)
                    and srca != srcb
                    and day_diff <= cross_tol_days
                    and (ua is None or ub is None)
                    and (ia not in matched_cross and ib not in matched_cross)
                    and (syma == symb or unka or unkb)
                ):
                    pa, pb = _uf_find(parent, ia), _uf_find(parent, ib)
                    if pa != pb:
                        parent[pb] = pa
                    matched_cross.add(ia)
                    matched_cross.add(ib)
                    if not link_type[ia]:
                        link_type[ia] = "跨表疑似重复"
                    if not link_type[ib]:
                        link_type[ib] = "跨表疑似重复"

    roots = {i: _uf_find(parent, i) for i in idx}
    root_ids = {r: f"E{n + 1:05d}" for n, r in enumerate(sorted(set(roots.values())))}
    df["incident_id"] = pd.Series({i: root_ids[roots[i]] for i in idx})
    df["dup_link"] = pd.Series(link_type).reindex(df.index).fillna("")
    sizes = df.groupby("incident_id")["record_uid"].transform("count")
    df["dup_pending"] = (df["dup_link"] == "跨表疑似重复") & (sizes > 1)
    return df


def incidents_table(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty or "incident_id" not in df.columns:
        return pd.DataFrame()
    d = df[df["incident_id"].notna()]
    if d.empty:
        return pd.DataFrame()

    def _is_known(v: Any) -> bool:
        if v is None or pd.isna(v):
            return False
        s = str(v)
        return bool(s) and ("未知" not in s) and (s != "待现场核实")

    rep15_num = pd.to_numeric(d["rep_15"], errors="coerce").fillna(0).tolist() if "rep_15" in d.columns else [0] * len(d)
    rep30_num = pd.to_numeric(d["rep_30"], errors="coerce").fillna(0).tolist() if "rep_30" in d.columns else [0] * len(d)

    buckets: dict[str, dict[str, Any]] = {}
    for (
        iid, occ, rid, rname, county, town, grid, stype, slabel,
        sp_tag, sym, loc, cause, is_reg, src, hdl, uk, uh, r15, r30, pend
    ) in zip(
        d["incident_id"].tolist(),
        d["occurred_at"].tolist(),
        d["region_id"].tolist(),
        d["region_name"].tolist(),
        d["county"].tolist(),
        d["town"].tolist(),
        d["grid"].tolist(),
        d["scene_type"].tolist(),
        d["scene_label"].tolist(),
        d["splitter_tag"].tolist(),
        d["symptom"].tolist(),
        d["location"].tolist(),
        d["cause"].tolist(),
        d["is_regional_cand"].tolist(),
        d["source"].tolist(),
        d["handler"].tolist(),
        d["user_key"].tolist(),
        d["user_hash"].tolist(),
        rep15_num,
        rep30_num,
        d["dup_pending"].tolist(),
    ):
        b = buckets.get(iid)
        if b is None:
            b = {
                "incident_id": iid,
                "occurred_at": occ,
                "region_id": rid,
                "region_name": rname,
                "county": county,
                "town": town,
                "grid": grid,
                "scene_type": stype,
                "scene_label": slabel,
                "splitter_tag": sp_tag if sp_tag else "",
                "symptom": sym if _is_known(sym) else None,
                "symptom_fb": sym if (pd.notna(sym) and sym) else None,
                "location": loc if _is_known(loc) else None,
                "location_fb": loc if (pd.notna(loc) and loc) else None,
                "cause": cause if _is_known(cause) else None,
                "cause_fb": cause if (pd.notna(cause) and cause) else None,
                "is_regional_cand": bool(is_reg),
                "sources_set": {str(src)},
                "n_records": 1,
                "handlers_set": {str(hdl)} if (pd.notna(hdl) and str(hdl).strip()) else set(),
                "user_key": uk if pd.notna(uk) else None,
                "user_hash": uh if pd.notna(uh) else None,
                "rep_15_any": 1 if r15 > 0 else 0,
                "rep_30_any": 1 if r30 > 0 else 0,
                "pending": bool(pend),
            }
            buckets[iid] = b
        else:
            if occ < b["occurred_at"]:
                b["occurred_at"] = occ
            if not b["splitter_tag"] and sp_tag:
                b["splitter_tag"] = sp_tag
            if b["symptom"] is None and _is_known(sym):
                b["symptom"] = sym
            elif b["symptom_fb"] is None and pd.notna(sym) and sym:
                b["symptom_fb"] = sym
            if b["location"] is None and _is_known(loc):
                b["location"] = loc
            elif b["location_fb"] is None and pd.notna(loc) and loc:
                b["location_fb"] = loc
            if b["cause"] is None and _is_known(cause):
                b["cause"] = cause
            elif b["cause_fb"] is None and pd.notna(cause) and cause:
                b["cause_fb"] = cause
            if is_reg:
                b["is_regional_cand"] = True
            b["sources_set"].add(str(src))
            b["n_records"] += 1
            if pd.notna(hdl) and str(hdl).strip():
                b["handlers_set"].add(str(hdl))
            if b["user_key"] is None and pd.notna(uk):
                b["user_key"] = uk
            if b["user_hash"] is None and pd.notna(uh):
                b["user_hash"] = uh
            if r15 > 0:
                b["rep_15_any"] = 1
            if r30 > 0:
                b["rep_30_any"] = 1
            if pend:
                b["pending"] = True

    out_rows = []
    for iid in sorted(buckets):
        b = buckets[iid]
        sym_final = b["symptom"] if b["symptom"] is not None else (b["symptom_fb"] or "未知(待复核)")
        loc_final = b["location"] if b["location"] is not None else (b["location_fb"] or "未知(待复核)")
        cause_final = b["cause"] if b["cause"] is not None else (b["cause_fb"] or "未知(待复核)")
        out_rows.append(
            {
                "incident_id": iid,
                "occurred_at": b["occurred_at"],
                "region_id": b["region_id"],
                "region_name": b["region_name"],
                "county": b["county"],
                "town": b["town"],
                "grid": b["grid"],
                "scene_type": b["scene_type"],
                "scene_label": b["scene_label"],
                "splitter_tag": b["splitter_tag"],
                "symptom": sym_final,
                "location": loc_final,
                "cause": cause_final,
                "is_regional_cand": b["is_regional_cand"],
                "sources": "+".join(sorted(b["sources_set"])),
                "n_records": b["n_records"],
                "handlers": "、".join(sorted(b["handlers_set"])),
                "user_key": b["user_key"],
                "user_hash": b["user_hash"],
                "rep_15_any": b["rep_15_any"],
                "rep_30_any": b["rep_30_any"],
                "pending": b["pending"],
                "fault_group": sym_final,
            }
        )
    return pd.DataFrame(out_rows)


def level_of(n_window: int, n_early: int, is_reg_cand: bool, s: Settings) -> str:
    if s.only_regional_cats and not is_reg_cand:
        return "常规"
    if n_window >= s.focus_threshold:
        return "重点预警"
    if n_window >= s.watch_threshold:
        return "关注"
    if s.early_enabled and n_early >= s.early_threshold:
        return "苗头"
    return "常规"


def advice_for(cause: str, symptom: str, scene_type: str = "rural") -> str:
    c = cause or ""
    if "无人机" in c:
        return "联系村委及植保作业队核实近期无人机打药时段与路线；巡查分光器至用户架空皮线高度，对易刮路段改走墙线或加挂警示标。"
    if "施工" in c or "电杆" in c:
        return "联系村委/施工方确认修下水道、村内改造及拆电杆作业范围；安排片区装维跟班盯防，对跨越段采取临时架高或保护措施。"
    if "农机" in c or "车辆" in c:
        return "排查村口主干道及田间跨越段架空皮线垂度，抬高过车/大型收割机通道线缆净空高度。"
    if "老化" in c or scene_type == "urban_old" or "主干" in symptom:
        return "对老旧小区所属分光器(FG节点)、配线交接箱及尾纤开展批量光功率普测，排查光衰超标与老化接头，提前纳入预防性整治计划。"
    if "网速慢" in symptom:
        return "核查该片区上联 PON 口带宽利用率与弱光用户分布，定位集中质差段落后统筹整治。"
    if scene_type == "rural":
        return "农村片区短期多户报障：建议向涉及装维师傅集中核实近期是否有施工、拆杆或农机/无人机作业，组织一次片区巡线替代反复单点派修。"
    return "同小区短期多户报障：建议向当日涉及处理人核实共性外因，安排片区集中巡检排查。"


def summarize(inc: pd.DataFrame, records: pd.DataFrame, s: Settings, as_of: pd.Timestamp) -> pd.DataFrame:
    if inc.empty:
        return pd.DataFrame()
    as_of = pd.Timestamp(as_of)
    start = as_of - pd.Timedelta(days=s.window_days)
    early_start = as_of - pd.Timedelta(days=s.early_days)
    w = inc[(inc["occurred_at"] > start) & (inc["occurred_at"] <= as_of)].copy()
    if s.only_regional_cats:
        w = w[w["is_regional_cand"]]
    if w.empty:
        return pd.DataFrame()

    rec_w = records[records["incident_id"].isin(w["incident_id"])]
    rec_count = rec_w.groupby("incident_id").size()

    rows = []
    for (rid, fg), g in w.groupby(["region_id", "fault_group"]):
        n = int(len(g))
        n_early = int((g["occurred_at"] > early_start).sum())
        is_reg = bool(g["is_regional_cand"].any())
        causes = g.loc[~g["cause"].isin(["待现场核实", "未知", "待询问补录"]), "cause"].value_counts()
        splitters = [x for x in g["splitter_tag"] if x]
        sp_top = pd.Series(splitters).value_counts() if splitters else pd.Series(dtype=int)
        identified_users = int(g["user_hash"].dropna().nunique())
        missing_acct = int(g["user_hash"].isna().sum())
        old_sys_hits = int((g["rep_15_any"] | g["rep_30_any"]).sum())
        scene_type = str(g["scene_type"].iloc[0])
        top_cause = str(causes.index[0]) if len(causes) else ""
        rows.append(
            {
                "region_id": rid,
                "预警级别": level_of(n, n_early, is_reg, s),
                "区县": g["county"].iloc[0],
                "乡镇/街道": g["town"].iloc[0],
                "小区/村": g["region_name"].iloc[0],
                "网格": g["grid"].iloc[0],
                "场景类型": scene_type,
                "城乡属性": g["scene_label"].iloc[0],
                "故障类别": fg,
                "独立事件数": n,
                "已识别账号数": identified_users,
                "无账号事件": missing_acct,
                "跨户证据": "多账号确证" if identified_users >= 2 else ("单账号+待核" if identified_users == 1 else "待核实"),
                "原15/30天单户检出": old_sys_hits,
                "原始记录数": int(rec_count.reindex(g["incident_id"]).sum()),
                "仅台账非系统单": int((g["sources"].isin(["人工补录台账", "口述群消息补录"])).sum()),
                "待确认合并": int(g["pending"].sum()),
                "高频分光器线索": f"{sp_top.index[0]}({sp_top.iloc[0]}起)" if len(sp_top) else "—",
                "疑似共性原因": f"{top_cause}({causes.iloc[0]}起)" if len(causes) else "待现场核实",
                "主原因标签": top_cause or "待现场核实",
                "涉及处理人": "、".join(sorted({h for x in g["handlers"] for h in str(x).split("、") if h})) or "待确认",
                "首次发生": g["occurred_at"].min().strftime("%Y-%m-%d %H:%M"),
                "最近发生": g["occurred_at"].max().strftime("%Y-%m-%d %H:%M"),
                "整治建议": advice_for(top_cause, fg, scene_type),
            }
        )
    out = pd.DataFrame(rows)
    out["_rank"] = out["预警级别"].map(LEVEL_RANK)
    out = out.sort_values(["_rank", "独立事件数", "最近发生"], ascending=[False, False, False]).drop(columns="_rank")
    return out.reset_index(drop=True)


def build_trend_series(
    inc: pd.DataFrame, s: Settings, as_of: pd.Timestamp, pairs: list[tuple[str, str]], num_days: int = 14
) -> dict:
    """计算指定 (region_id, fault_group) 组合在近 num_days 天每日的滚动窗口独立事件曲线与达线里程碑。"""
    as_of = pd.Timestamp(as_of).normalize() + pd.Timedelta(hours=23, minutes=59, seconds=59)
    days = pd.date_range(end=as_of.normalize(), periods=num_days, freq="D")
    date_labels = [d.strftime("%m/%d") for d in days]
    date_full = [d.strftime("%Y-%m-%d") for d in days]
    work = inc[inc["is_regional_cand"]] if (not inc.empty and s.only_regional_cats) else inc

    series = []
    for rid, fg in pairs:
        sub = work[(work["region_id"] == rid) & (work["fault_group"] == fg)] if not work.empty else pd.DataFrame()
        region_name = str(sub["region_name"].iloc[0]) if not sub.empty else rid
        values = []
        watch_day = None
        focus_day = None
        for d in days:
            end_d = d + pd.Timedelta(hours=23, minutes=59, seconds=59)
            start_d = end_d - pd.Timedelta(days=s.window_days)
            cnt = int(((sub["occurred_at"] > start_d) & (sub["occurred_at"] <= end_d)).sum()) if not sub.empty else 0
            values.append(cnt)
            if watch_day is None and cnt >= s.watch_threshold:
                watch_day = d.strftime("%m/%d")
            if focus_day is None and cnt >= s.focus_threshold:
                focus_day = d.strftime("%m/%d")
        series.append(
            {
                "region_id": rid,
                "region_name": region_name,
                "fault_group": fg,
                "values": values,
                "latest": values[-1] if values else 0,
                "watch_day": watch_day,
                "focus_day": focus_day,
            }
        )
    return {
        "dates": date_labels,
        "dates_full": date_full,
        "watch_threshold": s.watch_threshold,
        "focus_threshold": s.focus_threshold,
        "window_days": s.window_days,
        "series": series,
    }


def alert_history(inc: pd.DataFrame, s: Settings, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    if inc.empty:
        return pd.DataFrame()
    work_inc = inc[inc["is_regional_cand"]] if s.only_regional_cats else inc
    if work_inc.empty:
        return pd.DataFrame()

    days = pd.date_range(pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize(), freq="D")
    if len(days) == 0:
        return pd.DataFrame()

    # 预计算每日纳秒边界，采用双指针滑动窗口，时间复杂度 O(G*D + N)，替代逐日 groupby
    day_strs = [d.strftime("%Y-%m-%d") for d in days]
    as_of_ns_list = [(d + pd.Timedelta(hours=23, minutes=59, seconds=59)).value for d in days]
    win_ns = pd.Timedelta(days=s.window_days).value
    early_ns = pd.Timedelta(days=s.early_days).value

    sorted_inc = work_inc.sort_values("occurred_at", kind="mergesort")
    groups: dict[tuple[str, str], tuple[str, str, list[int], list[str]]] = {}
    for rid, fg, county, rname, ts in zip(
        sorted_inc["region_id"].tolist(),
        sorted_inc["fault_group"].tolist(),
        sorted_inc["county"].tolist(),
        sorted_inc["region_name"].tolist(),
        sorted_inc["occurred_at"].tolist(),
    ):
        key = (rid, fg)
        g = groups.get(key)
        ts_val = pd.Timestamp(ts).value
        ts_day = pd.Timestamp(ts).strftime("%Y-%m-%d")
        if g is None:
            groups[key] = (county, rname, [ts_val], [ts_day])
        else:
            g[2].append(ts_val)
            g[3].append(ts_day)

    closed = []
    for (rid, fg), (county, rname, ts_vals, ts_days) in groups.items():
        n_ts = len(ts_vals)
        hi = lo_w = lo_e = 0
        cur: dict[str, Any] | None = None
        for d_str, as_of_ns in zip(day_strs, as_of_ns_list):
            ws_ns = as_of_ns - win_ns
            es_ns = as_of_ns - early_ns
            while hi < n_ts and ts_vals[hi] <= as_of_ns:
                hi += 1
            while lo_w < hi and ts_vals[lo_w] <= ws_ns:
                lo_w += 1
            while lo_e < hi and ts_vals[lo_e] <= es_ns:
                lo_e += 1
            n_w = hi - lo_w
            if n_w >= s.watch_threshold:
                lv = "重点预警" if n_w >= s.focus_threshold else "关注"
                if cur is None:
                    cur = {
                        "region_id": rid,
                        "区县": county,
                        "小区/村": rname,
                        "故障类别": fg,
                        "首起故障日期": ts_days[lo_w],
                        "首次关注日期": d_str if lv == "关注" else None,
                        "正式预警日期": d_str if lv == "重点预警" else None,
                        "首次触发": d_str,
                        "触发时事件数": n_w,
                        "最高级别": lv,
                        "峰值事件数": n_w,
                        "最近更新": d_str,
                    }
                else:
                    cur["最近更新"] = d_str
                    if n_w > cur["峰值事件数"]:
                        cur["峰值事件数"] = n_w
                    if lv == "重点预警" and cur["正式预警日期"] is None:
                        cur["正式预警日期"] = d_str
                    if LEVEL_RANK[lv] > LEVEL_RANK[cur["最高级别"]]:
                        cur["最高级别"] = lv
            elif cur is not None:
                cur["状态"] = "已解除"
                closed.append(cur)
                cur = None
        if cur is not None:
            cur["状态"] = "持续中"
            closed.append(cur)

    if not closed:
        return pd.DataFrame()
    return pd.DataFrame(closed).sort_values("首次触发", ascending=False).reset_index(drop=True)


def build_insights(inc: pd.DataFrame, records: pd.DataFrame, s: Settings, as_of: pd.Timestamp) -> dict:
    """多维环比、上月同期、连续三期上升、6时段潮汐、城乡双场景统计。"""
    days = s.window_days
    events = inc[inc["is_regional_cand"]].copy() if (not inc.empty and s.only_regional_cats) else inc.copy()
    if events.empty:
        return {
            "days": days,
            "last": pd.Timestamp(as_of).strftime("%Y-%m-%d"),
            "total": 0,
            "prior": None,
            "month": None,
            "today": 0,
            "dims": {k: [] for k in ["片区", "疑似原因", "时段", "网格", "区县", "故障类别"]},
            "hourly": [],
            "urban_rural": {},
            "models": [],
        }

    events["片区"] = events["county"].astype(str) + " · " + events["town"].astype(str) + " · " + events["region_name"].astype(str)
    events["网格"] = events["grid"].fillna("未映射网格")
    events["区县"] = events["county"].fillna("未识别")
    events["故障类别"] = events["fault_group"]
    events["疑似原因"] = events["cause"].fillna("待现场核实")
    events["时段"] = events["occurred_at"].dt.hour.map(lambda v: f"{v // 4 * 4:02d}:00–{v // 4 * 4 + 4:02d}:00")

    end = pd.Timestamp(as_of)
    period = pd.Timedelta(days=days)
    bounds = [end, end - period, end - 2 * period, end - pd.DateOffset(months=1)]
    first = records["occurred_at"].min() if not records.empty else pd.NaT

    def slice_at(t):
        return events[(events["occurred_at"] > t - period) & (events["occurred_at"] <= t)]

    windows = [slice_at(t) for t in bounds]
    good = [pd.notna(first) and first.normalize() <= (t - period).normalize() + pd.Timedelta(days=1) for t in bounds]
    current = windows[0]

    def compare(col: str) -> list[dict]:
        series = [w[col].value_counts() for w in windows]
        keys = set().union(*(set(v.index) for i, v in enumerate(series) if not i or good[i]))
        rows = []
        for key in keys:
            a, b, c, d = [int(sv.get(key, 0)) for sv in series]
            delta = a - b
            valid = good[0] and good[1]
            growing = valid and good[2] and a > b > c
            if not valid:
                note = "历史不足"
            elif growing:
                note = "连续三期上升"
            elif a >= 3 and delta >= 2 and a >= 1.3 * b:
                note = "明显突增"
            elif delta > 0:
                note = "上升"
            elif delta < 0:
                note = "下降"
            else:
                note = "持平"
            rate = "—" if not valid else (f"{delta / b:+.0%}" if b else ("新增" if a else "持平"))
            rows.append(
                {
                    "名称": str(key),
                    "本期": a,
                    "上期": b if valid else "—",
                    "前两期": c if good[2] else "—",
                    "增量": delta if valid else "—",
                    "环比": rate,
                    "上月同期": d if good[3] else "—",
                    "走势": note,
                }
            )
        return sorted(rows, key=lambda r: (-(r["增量"] if isinstance(r["增量"], int) else -999), -r["本期"], r["名称"]))

    dims = {key: compare(key) for key in ["片区", "疑似原因", "时段", "网格", "区县", "故障类别"]}

    # 6 个 4 小时固定时段
    slots = [f"{h:02d}:00–{h + 4:02d}:00" for h in range(0, 24, 4)]
    cur_h = current["时段"].value_counts()
    pre_h = windows[1]["时段"].value_counts() if good[1] else pd.Series(dtype=int)
    hourly = [
        {"slot": sl, "current": int(cur_h.get(sl, 0)), "prior": int(pre_h.get(sl, 0)) if good[1] else 0}
        for sl in slots
    ]

    # 城乡双场景专题数据
    rural_cur = current[current["scene_type"] == "rural"]
    urban_old_cur = current[current["scene_type"] == "urban_old"]
    urban_other_cur = current[current["scene_type"] == "urban"]

    def _top_dict(ser: pd.Series, limit: int = 5) -> list[dict]:
        vc = ser.value_counts().head(limit)
        return [{"name": str(k), "count": int(v)} for k, v in vc.items()]

    urban_rural = {
        "rural": {
            "label": "乡镇 / 农村片区（外力施工 · 拆杆 · 农机 · 无人机）",
            "total": int(len(rural_cur)),
            "drop_wire_count": int((rural_cur["fault_group"] == "户线断(入户光路)").sum()),
            "manual_supplement": int(rural_cur["sources"].isin(["人工补录台账", "口述群消息补录"]).sum()),
            "top_causes": _top_dict(rural_cur.loc[~rural_cur["cause"].isin(["待现场核实", "未知"]), "cause"]),
            "top_regions": _top_dict(rural_cur["region_name"]),
        },
        "urban_old": {
            "label": "城区老旧小区（线路老化 · 主干光衰 · 网速慢）",
            "total": int(len(urban_old_cur)),
            "trunk_or_slow_count": int(urban_old_cur["fault_group"].isin(["主干/配线光路故障", "网速慢/感知质差"]).sum()),
            "aging_clue_count": int(urban_old_cur["cause"].str.contains("老化|局端", na=False).sum()),
            "top_causes": _top_dict(urban_old_cur.loc[~urban_old_cur["cause"].isin(["待现场核实", "未知"]), "cause"]),
            "top_regions": _top_dict(urban_old_cur["region_name"]),
        },
        "urban_other": {
            "label": "普通/安置小区",
            "total": int(len(urban_other_cur)),
        },
    }

    # 离线模型抽样复核列表（本期前 80 条）
    subset = records[records["incident_id"].isin(current["incident_id"]) & (records["occurred_at"] <= end)]
    models = []
    for row in subset.drop_duplicates("incident_id").head(80).itertuples():
        reason = str(row.reason_raw) if pd.notna(row.reason_raw) else ""
        stage = str(row.stage_raw) if pd.notna(row.stage_raw) else ""
        pred = predict_offline(reason, stage)
        models.append(
            {
                "事件号": row.incident_id,
                "片区": row.region_name,
                "原因原文": reason or stage or "—",
                "规则类别": row.symptom,
                "离线模型线索": pred["clue_label"],
                "模型建议类别": pred["suggested_category"],
                "相似度": pred["similarity"],
                "特征依据": pred["evidence"],
                "复核提示": "需复核" if (pred["suggested_category"] != row.symptom or pred["uncertain"]) else "一致",
            }
        )

    daily_cur = current.groupby(current["occurred_at"].dt.strftime("%Y-%m-%d")).size()
    last_day = end.strftime("%Y-%m-%d")

    return {
        "days": days,
        "last": last_day,
        "periods": [f"{(t - period + pd.Timedelta(days=1)):%Y-%m-%d} 至 {t:%Y-%m-%d}" for t in bounds],
        "total": int(len(current)),
        "prior": int(len(windows[1])) if good[1] else None,
        "month": int(len(windows[3])) if good[3] else None,
        "today": int(daily_cur.get(last_day, 0)),
        "identified": int(current["user_hash"].dropna().nunique()),
        "missing": int(current["user_hash"].isna().sum()),
        "dims": dims,
        "hourly": hourly,
        "urban_rural": urban_rural,
        "models": models,
    }


def build_research_analytics(
    rec: pd.DataFrame, inc: pd.DataFrame, s: Settings, as_of: pd.Timestamp, truth: dict | None = None
) -> dict:
    """预警需求调研分析与模型基线验证数据：
    1) 全链路去噪漏斗
    2) 窗口(3/7/15/30) × 门槛(3/4/5/6) 灵敏度推演矩阵
    3) 历史回放提前量与压降重复派单测算
    """
    end = pd.Timestamp(as_of)
    win_start = end - pd.Timedelta(days=s.window_days)
    rec_w = rec[(rec["occurred_at"] > win_start) & (rec["occurred_at"] <= end)] if not rec.empty else rec
    inc_w = inc[(inc["occurred_at"] > win_start) & (inc["occurred_at"] <= end)] if not inc.empty else inc

    total_raw = int(len(rec_w))
    after_exact = int((~rec_w["exact_dup"]).sum()) if total_raw else 0
    excluded_non_fault = int((~rec_w["exact_dup"] & rec_w["is_excluded"]).sum()) if total_raw else 0
    after_non_fault = after_exact - excluded_non_fault
    user_side_filtered = int((~rec_w["exact_dup"] & ~rec_w["is_excluded"] & ~rec_w["is_regional_cand"]).sum()) if total_raw else 0
    after_user_side = after_non_fault - user_side_filtered
    reg_inc = inc_w[inc_w["is_regional_cand"]] if not inc_w.empty else inc_w
    dedup_events = int(len(reg_inc))
    sum_now = summarize(inc, rec, s, end)
    focus_cnt = int((sum_now["预警级别"] == "重点预警").sum()) if not sum_now.empty else 0
    watch_cnt = int((sum_now["预警级别"] == "关注").sum()) if not sum_now.empty else 0

    funnel = [
        {"stage": "1. 近窗口双源原始记录", "count": total_raw, "desc": "系统障碍统计表 + 装维人工/口述补录"},
        {"stage": "2. 剔除非故障噪音单", "count": after_non_fault, "removed": excluded_non_fault, "desc": "过滤随单营销、移机、不会选电视等非故障工单"},
        {"stage": "3. 剥离户内个体问题", "count": after_user_side, "removed": user_side_filtered, "desc": "分离个人路由器、光猫电源、重启自愈单，避免凑数误报"},
        {"stage": "4. 跨源/同账号去重后独立事件", "count": dedup_events, "removed": max(0, after_user_side - dedup_events), "desc": "同宽带账号窗口合并 + 跨表同日疑似重复去重"},
        {"stage": "5. 精准锁定区域隐患组合", "count": focus_cnt + watch_cnt, "desc": f"重点预警 {focus_cnt} 组 + 关注 {watch_cnt} 组"},
    ]

    # 灵敏度矩阵：验证为什么“7天5起重点 / 3起关注”最合理（单次按窗口聚合计数，避免重复 16 次完整 summarize）
    matrix = []
    inc_cand = inc[inc["is_regional_cand"]] if (not inc.empty and s.only_regional_cats) else inc
    for wd in (3, 7, 15, 30):
        if not inc_cand.empty:
            w_sub = inc_cand[(inc_cand["occurred_at"] > end - pd.Timedelta(days=wd)) & (inc_cand["occurred_at"] <= end)]
            counts = w_sub.groupby(["region_id", "fault_group"]).size().tolist() if not w_sub.empty else []
        else:
            counts = []
        row_cells = []
        for th in (3, 4, 5, 6):
            watch_eff = min(3, th)
            f_n = sum(1 for c in counts if c >= th)
            w_n = sum(1 for c in counts if watch_eff <= c < th)
            is_recommended = wd == 7 and th == 5
            is_current = wd == s.window_days and th == s.focus_threshold
            row_cells.append(
                {
                    "window_days": wd,
                    "focus_threshold": th,
                    "focus_count": f_n,
                    "watch_count": w_n,
                    "is_recommended": is_recommended,
                    "is_current": is_current,
                }
            )
        matrix.append({"window_days": wd, "cells": row_cells})

    # 历史回放评估
    start_all = rec["occurred_at"].min() if not rec.empty else end - pd.Timedelta(days=60)
    hist_df = alert_history(inc, s, start_all, end)
    replay_items = []
    lead_days_list = []
    saved_dispatches = 0
    if truth and truth.get("hotspots"):
        for hp in truth["hotspots"]:
            if not hp.get("manual_found_date"):
                continue
            rname = hp["region"]
            m_date = pd.Timestamp(hp["manual_found_date"])
            hit = hist_df[hist_df["小区/村"] == rname] if not hist_df.empty else pd.DataFrame()
            sys_watch = hit["首次触发"].min() if not hit.empty else None
            sys_focus = hit["正式预警日期"].dropna().min() if (not hit.empty and "正式预警日期" in hit.columns) else None
            sys_first = sys_focus or sys_watch
            lead_days = int((m_date - pd.Timestamp(sys_first)).days) if sys_first else None
            if lead_days is not None:
                lead_days_list.append(lead_days)
                saved_dispatches += max(1, int(hp.get("total_events", 5)) - 3)
            replay_items.append(
                {
                    "key": hp["key"],
                    "county": hp["county"],
                    "region": rname,
                    "symptom": hp["symptom"],
                    "cause": hp["cause"],
                    "first_event_date": hp["event_dates"][0] if hp.get("event_dates") else "—",
                    "sys_watch_date": sys_watch or "未触发",
                    "sys_focus_date": sys_focus or "未达重点",
                    "manual_found_date": hp["manual_found_date"],
                    "lead_days": lead_days,
                    "total_events": hp.get("total_events", 0),
                    "manual_only_events": hp.get("manual_only_events", 0),
                    "story": hp.get("story", ""),
                }
            )

    avg_lead = round(sum(lead_days_list) / len(lead_days_list), 1) if lead_days_list else None
    hist_records = (
        [
            {k: (None if pd.isna(v) else v) for k, v in row.items()}
            for row in hist_df.head(40).to_dict(orient="records")
        ]
        if not hist_df.empty
        else []
    )

    return {
        "funnel": funnel,
        "sensitivity_matrix": matrix,
        "replay_items": replay_items,
        "avg_lead_days": avg_lead,
        "estimated_saved_dispatches": saved_dispatches,
        "history_events": hist_records,
    }


def build_technician_workload(
    rec: pd.DataFrame, sum_df: pd.DataFrame, s: Settings, as_of: pd.Timestamp
) -> dict:
    """赛题专项：装维人员负荷评估与资源调度辅助决策。"""
    if rec.empty:
        return {"summary": {"total_handlers": 0, "overloaded": 0, "unclosed_total": 0, "timeout_total": 0}, "rows": []}
    end = pd.Timestamp(as_of)
    win_start = end - pd.Timedelta(days=s.window_days)
    w = rec[(rec["occurred_at"] > win_start) & (rec["occurred_at"] <= end) & (~rec["exact_dup"]) & (~rec["is_excluded"])].copy()
    if w.empty:
        return {"summary": {"total_handlers": 0, "overloaded": 0, "unclosed_total": 0, "timeout_total": 0}, "rows": []}

    w["handler_clean"] = w["handler"].fillna("未指定").astype(str).str.strip().replace({"": "未指定"})
    if "is_unclosed" not in w.columns:
        w["is_unclosed"] = w["finished_at"].isna() if "finished_at" in w.columns else False
    if "repair_hours" not in w.columns:
        w["repair_hours"] = None
    is_timeout = w["is_timeout"].astype(str).isin(["是", "1", "True", "true", "超时"]) if "is_timeout" in w.columns else pd.Series(False, index=w.index)
    w["_timeout"] = is_timeout

    # 构建预警片区索引（用于判断该装维是否身处重点/关注红区）
    alert_regions: dict[str, str] = {}
    if not sum_df.empty:
        for _, r in sum_df[sum_df["预警级别"].isin(["重点预警", "关注"])].iterrows():
            rn = str(r["小区/村"])
            if rn not in alert_regions or r["预警级别"] == "重点预警":
                alert_regions[rn] = str(r["预警级别"])

    counts = w.groupby("handler_clean").size()
    avg_load = float(counts.mean()) if len(counts) else 0.0

    rows = []
    for handler, g in w.groupby("handler_clean"):
        if handler == "未指定":
            continue
        n_total = int(len(g))
        n_reg = int(g["is_regional_cand"].sum())
        n_unclosed = int(g["is_unclosed"].sum())
        n_timeout = int(g["_timeout"].sum())
        n_manual = int(g["source"].astype(str).str.contains("补录|台账", na=False).sum())
        dur = pd.to_numeric(g["repair_hours"], errors="coerce").dropna()
        avg_h = round(float(dur.mean()), 1) if len(dur) else None

        area_vc = g["region_name"].dropna().value_counts()
        top_areas = [str(k) for k in area_vc.head(3).index]
        hot_hits = [f"{a}({alert_regions[a]})" for a in area_vc.index if a in alert_regions]
        grids = [str(x) for x in g["grid"].dropna().unique()[:2]]

        if hot_hits and (n_total >= max(8, avg_load * 1.15) or n_unclosed >= 2):
            load_lv = "高负荷·需支援"
            sug = f"负责片区 {', '.join(hot_hits[:2])} 出现区域聚集且工单偏满，建议从低负荷网格抽调 1 人协防并转片区集中巡检。"
        elif hot_hits:
            load_lv = "红区承压"
            sug = f"涉及预警片区 {', '.join(hot_hits[:2])}，建议暂停分散单点派修，优先组织片区集中排查外因。"
        elif n_total >= max(10, avg_load * 1.3):
            load_lv = "负荷偏高"
            sug = "近期工单量高于均值，建议分流非紧急单并关注未回单进度。"
        elif n_total <= max(3, avg_load * 0.7):
            load_lv = "有余力·可抽调"
            sug = "当前负荷较轻，可作为相邻红区集中整治的机动支援人手。"
        else:
            load_lv = "负荷均衡"
            sug = "保持常态装维调度即可。"

        rows.append(
            {
                "handler": handler,
                "grids": "、".join(grids) or "—",
                "window_tickets": n_total,
                "regional_tickets": n_reg,
                "manual_tickets": n_manual,
                "unclosed_count": n_unclosed,
                "timeout_count": n_timeout,
                "avg_repair_hours": avg_h,
                "primary_areas": "、".join(top_areas) or "—",
                "hotspot_areas": "、".join(hot_hits[:3]) or "无",
                "load_level": load_lv,
                "dispatch_suggestion": sug,
            }
        )

    rank_map = {"高负荷·需支援": 4, "红区承压": 3, "负荷偏高": 2, "负荷均衡": 1, "有余力·可抽调": 0}
    rows.sort(key=lambda r: (-rank_map.get(r["load_level"], 0), -r["window_tickets"], r["handler"]))

    return {
        "summary": {
            "total_handlers": len(rows),
            "avg_tickets": round(avg_load, 1),
            "overloaded": sum(1 for r in rows if r["load_level"] in ("高负荷·需支援", "红区承压")),
            "available_support": sum(1 for r in rows if r["load_level"] == "有余力·可抽调"),
            "unclosed_total": int(w["is_unclosed"].sum()),
            "timeout_total": int(w["_timeout"].sum()),
        },
        "rows": rows,
    }


def run_all(
    records: pd.DataFrame,
    s: Settings,
    regions: list[dict] | None = None,
    corrections: dict | None = None,
    split_pairs: set | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    rec = enrich(records, regions=regions, corrections=corrections)
    rec = build_incidents(rec, s, split_pairs=split_pairs)
    inc = incidents_table(rec)
    return rec, inc
