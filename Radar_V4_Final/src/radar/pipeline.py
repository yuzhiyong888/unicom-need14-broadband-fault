"""核心引擎：脱敏标准化 -> 区域识别 -> 6类归类与非故障剔除 -> 跨源/同账号去重 -> 7天5起滚动预警。"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import pandas as pd

from .address import extract_region, region_info
from .classify import classify


@dataclass
class Settings:
    window_days: int = 7
    watch_threshold: int = 3         # 关注门槛（7天3-4起，提前留意证据）
    focus_threshold: int = 5         # 正式预警门槛（需求人确认：7天5起算区域性问题！）
    early_enabled: bool = True       # 苗头监测（3天2起）
    early_days: int = 3
    early_threshold: int = 2
    only_regional_cats: bool = True  # 默认仅对"外线/网络共性故障"预警（剔除随单营销、排除个人路由器/自愈）
    dup_days: int = 0                # 无账号时跨表疑似重复仅限同日(0天)且1对1匹配，防止跨日链式误合并

    def to_dict(self):
        return asdict(self)


LEVELS = ["常规", "苗头", "关注", "重点预警"]
LEVEL_RANK = {l: i for i, l in enumerate(LEVELS)}


# ---------------------------------------------------------------- 1. 记录级富化
def enrich(records: pd.DataFrame, corrections: dict | None = None) -> pd.DataFrame:
    corrections = corrections or {}
    df = records.copy().reset_index(drop=True)
    if "record_uid" not in df:
        df["record_uid"] = (
            df["source"].astype(str) + ":" + df["batch_id"].astype(str) + ":" + df["raw_row"].astype(str)
        )

    addr = [extract_region(a) for a in df["address_raw"].fillna("")]
    df["region_id"] = [a.region_id for a in addr]
    df["splitter_tag"] = [a.splitter_tag for a in addr]
    if "address_masked" not in df.columns:
        df["address_masked"] = [a.masked_address for a in addr]
    # 合规红线：富化完成后用脱敏地址覆盖展示字段
    df["addr_conf"] = [a.confidence for a in addr]
    df["addr_method"] = [a.method for a in addr]
    df["addr_status"] = [a.status for a in addr]
    df["addr_note"] = [a.note for a in addr]

    reasons = df["reason_raw"].fillna("").astype(str).tolist()
    stages = df["stage_raw"].fillna("").astype(str).tolist() if "stage_raw" in df.columns else [""] * len(df)
    cls = [classify(r, s) for r, s in zip(reasons, stages)]
    df["symptom"] = [c.symptom for c in cls]
    df["location"] = [c.location for c in cls]
    df["cause"] = [c.cause for c in cls]
    df["is_excluded"] = [c.is_excluded for c in cls]
    df["is_regional_cand"] = [c.is_regional_cand for c in cls]
    df["cls_conf"] = [c.confidence for c in cls]
    df["cls_status"] = [c.status for c in cls]
    df["cls_evidence"] = ["；".join(c.evidence) for c in cls]
    df["reason_missing"] = df["reason_raw"].isna() & (
        df["stage_raw"].isna() if "stage_raw" in df.columns else True
    )

    # 应用人工校正
    for uid, fix in corrections.items():
        m = df["record_uid"] == uid
        if not m.any():
            continue
        for k, v in fix.items():
            if k in df.columns and v not in (None, ""):
                df.loc[m, k] = v
        if "region_id" in fix:
            df.loc[m, ["addr_status", "addr_method"]] = ["已识别", "人工校正"]
        if "symptom" in fix:
            sym_val = fix["symptom"]
            df.loc[m, "cls_status"] = "人工校正"
            df.loc[m, "is_excluded"] = sym_val == "非故障单(已剔除)"
            df.loc[m, "is_regional_cand"] = sym_val in {
                "户线断(入户光路)",
                "主干/配线光路故障",
                "网速慢/感知质差",
            }

    info = df["region_id"].map(lambda r: region_info(r) or {})
    df["region_name"] = info.map(lambda x: x.get("region_name"))
    df["county"] = info.map(lambda x: x.get("county"))
    df["town"] = info.map(lambda x: x.get("town"))
    return df


# ---------------------------------------------------------------- 2. 去重 -> 独立事件
def _uf_find(p, x):
    while p[x] != x:
        p[x] = p[p[x]]
        x = p[x]
    return x


def build_incidents(df: pd.DataFrame, settings: Settings, split_pairs: set | None = None) -> pd.DataFrame:
    """去重与非故障过滤：
      0) `is_excluded`（随单营销/移机/选电视等）不生成障碍事件，彻底排除在计数外；
      1) 精确重复导入（同来源+同账号+同时间+同地址）标记 exact_dup，不重复计数；
      2) 同一宽带账号(`user_key`)在 window_days 内同区域同故障类重复报修 -> 归为同一户同一事件（避免单户反复催单虚增区域户数！）；
      3) 跨表（统计表 vs 人工补录台账）同村、相差 <= dup_days 天、同类故障且账号缺失时 -> 标记"疑似重复"，默认合并，支持人工拆分。
    """
    split_pairs = split_pairs or set()
    df = df.copy()
    df["exact_dup"] = False

    # 精确重复检测（真实工单没有唯一工单号，只有本批次序号+产品号码+故障发生时间+故障地点）
    dedup_cols = ["source", "occurred_at", "address_masked", "user_key", "reason_raw"]
    avail_cols = [c for c in dedup_cols if c in df.columns]
    dup = df.duplicated(subset=avail_cols, keep="first")
    df.loc[dup[dup].index, "exact_dup"] = True

    valid_mask = (~df["exact_dup"]) & (~df["is_excluded"]) & df["region_id"].notna() & df["occurred_at"].notna()
    work = df[valid_mask].copy()
    work["occ_day"] = work["occurred_at"].dt.normalize()
    idx = list(work.index)
    parent = {i: i for i in idx}
    link_type = {i: "" for i in idx}
    cross_tol = pd.Timedelta(days=settings.dup_days)
    same_user_tol = pd.Timedelta(days=settings.window_days)

    matched_cross: set[int] = set()  # 防止无账号补录单一对多链式合并多户工单
    for _, g in work.groupby("region_id"):
        g = g.sort_values("occurred_at")
        rows = list(g.itertuples())
        for a in range(len(rows)):
            ra = rows[a]
            for b in range(a + 1, len(rows)):
                rb = rows[b]
                if rb.occ_day - ra.occ_day > same_user_tol:
                    break
                pair = tuple(sorted((ra.record_uid, rb.record_uid)))
                if pair in split_pairs:
                    continue
                same_user = (
                    pd.notna(ra.user_key)
                    and pd.notna(rb.user_key)
                    and str(ra.user_key) == str(rb.user_key)
                    and ra.symptom == rb.symptom
                )
                if same_user:
                    pa, pb = _uf_find(parent, ra.Index), _uf_find(parent, rb.Index)
                    if pa != pb:
                        parent[pb] = pa
                    link_type[ra.Index] = link_type[ra.Index] or "同账号重复"
                    link_type[rb.Index] = link_type[rb.Index] or "同账号重复"
                    continue

                # 跨表无账号疑似重复：同日、不同来源、症状一致、且非明确标注"未进工单系统"的独立补录单、1对1配对
                explicit_offline = "未进工单系统" in str(getattr(ra, "stage_raw", "")) or "未进工单系统" in str(
                    getattr(rb, "stage_raw", "")
                )
                cross_no_acct = (
                    (not explicit_offline)
                    and ra.source != rb.source
                    and (rb.occ_day - ra.occ_day <= cross_tol)
                    and (pd.isna(ra.user_key) or pd.isna(rb.user_key))
                    and (ra.Index not in matched_cross and rb.Index not in matched_cross)
                    and (ra.symptom == rb.symptom or "未知" in str(ra.symptom) or "未知" in str(rb.symptom))
                )
                if cross_no_acct:
                    pa, pb = _uf_find(parent, ra.Index), _uf_find(parent, rb.Index)
                    if pa != pb:
                        parent[pb] = pa
                    matched_cross.update([ra.Index, rb.Index])
                    link_type[ra.Index] = link_type[ra.Index] or "跨表疑似"
                    link_type[rb.Index] = link_type[rb.Index] or "跨表疑似"

    roots = {i: _uf_find(parent, i) for i in idx}
    root_ids = {r: f"E{n + 1:05d}" for n, r in enumerate(sorted(set(roots.values())))}
    df["incident_id"] = pd.Series({i: root_ids[roots[i]] for i in idx})
    df["dup_link"] = pd.Series(link_type).reindex(df.index).fillna("")
    sizes = df.groupby("incident_id")["record_uid"].transform("count")
    df["dup_pending"] = (df["dup_link"] == "跨表疑似") & (sizes > 1)
    return df


def incidents_table(df: pd.DataFrame, settings: Settings) -> pd.DataFrame:
    d = df[df["incident_id"].notna()].copy()
    if d.empty:
        return pd.DataFrame()

    def first_known(s):
        k = [x for x in s if x and "未知" not in str(x) and x != "待现场核实" and pd.notna(x)]
        return k[0] if k else (next((x for x in s if pd.notna(x) and x), "未知(待复核)"))

    agg = (
        d.groupby("incident_id")
        .agg(
            occurred_at=("occurred_at", "min"),
            region_id=("region_id", "first"),
            region_name=("region_name", "first"),
            county=("county", "first"),
            town=("town", "first"),
            splitter_tag=("splitter_tag", lambda s: next((x for x in s if x), "")),
            symptom=("symptom", first_known),
            location=("location", first_known),
            cause=("cause", first_known),
            is_regional_cand=("is_regional_cand", "any"),
            sources=("source", lambda s: "+".join(sorted(set(s)))),
            n_records=("record_uid", "count"),
            handlers=("handler", lambda s: "、".join(sorted({str(x) for x in s if pd.notna(x)}))),
            user_key=("user_key", lambda s: next((x for x in s if pd.notna(x)), None)),
            rep_15_any=("rep_15", lambda s: int(pd.to_numeric(s, errors="coerce").fillna(0).max() > 0) if "rep_15" in d.columns else 0),
            rep_30_any=("rep_30", lambda s: int(pd.to_numeric(s, errors="coerce").fillna(0).max() > 0) if "rep_30" in d.columns else 0),
            pending=("dup_pending", "any"),
        )
        .reset_index()
    )
    agg["fault_group"] = agg["symptom"]
    return agg


# ---------------------------------------------------------------- 3. 滚动统计与7天5起预警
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
        n = len(g)
        n_early = int((g["occurred_at"] > early_start).sum())
        is_reg = bool(g["is_regional_cand"].any())
        causes = g.loc[~g["cause"].isin(["待现场核实", "未知", "待询问补录"]), "cause"].value_counts()
        splitters = [x for x in g["splitter_tag"] if x]
        sp_top = pd.Series(splitters).value_counts() if splitters else pd.Series(dtype=int)
        users = g["user_key"].dropna().nunique()
        old_sys_hits = int((g["rep_15_any"] | g["rep_30_any"]).sum())
        rows.append(
            {
                "预警级别": level_of(n, n_early, is_reg, s),
                "区县": g["county"].iloc[0],
                "乡镇/街道": g["town"].iloc[0],
                "小区/村": g["region_name"].iloc[0],
                "故障类别": fg,
                "独立事件数": n,
                "涉及宽带户数": users if users else n,
                "原15/30天单户检出": old_sys_hits,
                "原始记录数": int(rec_count.reindex(g["incident_id"]).sum()),
                "仅台账非系统单": int((g["sources"] == "人工补录台账").sum()),
                "待确认合并": int(g["pending"].sum()),
                "高频分光器线索": f"{sp_top.index[0]}({sp_top.iloc[0]}起)" if len(sp_top) else "—",
                "疑似共性原因(待核实)": f"{causes.index[0]}({causes.iloc[0]})" if len(causes) else "待现场排查确认",
                "涉及处理人": "、".join(sorted({h for x in g["handlers"] for h in str(x).split("、") if h})),
                "首次发生": g["occurred_at"].min(),
                "最近发生": g["occurred_at"].max(),
                "整治建议": advice_for(causes.index[0] if len(causes) else "", fg),
                "region_id": rid,
            }
        )
    out = pd.DataFrame(rows)
    out["_rank"] = out["预警级别"].map(LEVEL_RANK)
    out = out.sort_values(["_rank", "独立事件数", "最近发生"], ascending=[False, False, False]).drop(columns="_rank")
    return out.reset_index(drop=True)


def advice_for(cause: str, symptom: str) -> str:
    c = cause or ""
    if "无人机" in c:
        return "联系村委核实植保无人机打药时段；巡查分光器至用户架空皮线高度，必要时改走墙线或加挂警示标"
    if "施工" in c:
        return "联系村委/施工方确认修路或下水道施工范围；安排装维驻点巡线，对跨越段做临时保护或迁改"
    if "主干" in symptom or "局端" in c or "老化" in c:
        return "对该片区分光器(FG节点)、主干交接箱及尾纤做集中光功率测试，排查一级光路衰耗或批量掉数据问题"
    if "网速慢" in symptom:
        return "核查该小区所属PON口/上联带宽利用率与弱光用户占比，组织片区质差集中整治"
    if "车辆" in c:
        return "排查村口/道路跨越段皮线垂度，抬高过路线缆高度"
    return "同片区短期多户报障：建议向当日涉及处理人集中核实共性外因，组织片区巡检"


def alert_history(inc: pd.DataFrame, s: Settings, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """按天回放生成预警生命周期（持续期间更新峰值，不重复刷告警）。"""
    if inc.empty:
        return pd.DataFrame()
    work_inc = inc[inc["is_regional_cand"]] if s.only_regional_cats else inc
    if work_inc.empty:
        return pd.DataFrame()

    days = pd.date_range(pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize(), freq="D")
    open_alerts: dict = {}
    closed = []
    for d in days:
        as_of = d + pd.Timedelta(hours=23, minutes=59)
        ws = as_of - pd.Timedelta(days=s.window_days)
        es = as_of - pd.Timedelta(days=s.early_days)
        w = work_inc[(work_inc["occurred_at"] > ws) & (work_inc["occurred_at"] <= as_of)]
        active = set()
        for (rid, fg), g in w.groupby(["region_id", "fault_group"]):
            lv = level_of(len(g), int((g["occurred_at"] > es).sum()), True, s)
            if lv in ("关注", "重点预警"):
                key = (rid, fg)
                active.add(key)
                a = open_alerts.get(key)
                if a is None:
                    open_alerts[key] = {
                        "region_id": rid,
                        "区县": g["county"].iloc[0],
                        "小区/村": g["region_name"].iloc[0],
                        "故障类别": fg,
                        "首起故障时间": g["occurred_at"].min(),
                        "首次关注日期": d if lv == "关注" else None,
                        "正式预警日期(≥阈值)": d if lv == "重点预警" else None,
                        "首次触发": d,
                        "触发时事件数": len(g),
                        "最高级别": lv,
                        "峰值事件数": len(g),
                        "最近更新": d,
                    }
                else:
                    a["最近更新"] = d
                    a["峰值事件数"] = max(a["峰值事件数"], len(g))
                    if lv == "重点预警" and a["正式预警日期(≥阈值)"] is None:
                        a["正式预警日期(≥阈值)"] = d
                    if LEVEL_RANK[lv] > LEVEL_RANK[a["最高级别"]]:
                        a["最高级别"] = lv
        for key in list(open_alerts):
            if key not in active:
                a = open_alerts.pop(key)
                a["状态"] = "已解除"
                closed.append(a)
    for a in open_alerts.values():
        a["状态"] = "持续中"
        closed.append(a)
    if not closed:
        return pd.DataFrame()
    return pd.DataFrame(closed).sort_values("首次触发", ascending=False).reset_index(drop=True)


def run_all(
    records: pd.DataFrame, s: Settings, corrections: dict | None = None, split_pairs: set | None = None
):
    rec = enrich(records, corrections)
    rec = build_incidents(rec, s, split_pairs)
    inc = incidents_table(rec, s)
    return rec, inc
