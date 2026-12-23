"""宽带障碍历史数据 AI 智能分析与区域性问题预警系统 — FastAPI 服务端入口。"""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime
import gzip
import hashlib
from io import BytesIO
import json
from pathlib import Path
import socket
import threading
from typing import Any
from urllib.parse import quote, urlencode
import uuid

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
import pandas as pd
from pydantic import BaseModel
import qrcode
from qrcode.image.svg import SvgPathImage

from backend.core.address import auto_parse_admin_address, extract_region
from backend.core.classify import CATEGORY_RULES
from backend.core.deepseek_advisor import (
    analyze_free_text,
    answer_ops_question,
    diagnose_region_alert,
    generate_executive_report,
    get_ai_status,
    parse_dispatch_text,
    test_deepseek_connection,
    update_ai_config,
)
from backend.core.exporter import export_summary_excel, render_printable_report_html
from backend.core.ledger import OpsLedger
from backend.core.mapping import (
    SENSITIVE_DROP_KEYWORDS,
    STD_FIELDS,
    apply_mapping,
    guess_mapping,
    read_tabular_smart,
)
from backend.core.mockgen import AS_OF, build_daying_case, build_demo_dataset
from backend.core.pipeline import (
    Settings,
    build_incidents,
    build_insights,
    build_research_analytics,
    build_technician_workload,
    build_trend_series,
    enrich,
    incidents_table,
    run_all,
    summarize,
)
from backend.core.regions_data import REGIONS as DEFAULT_REGIONS

ROOT_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT_DIR / "frontend"
INBOX_DIR = ROOT_DIR / "inbox"

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    threading.Thread(target=_prewarm_default_views, name="cache-prewarm", daemon=True).start()
    yield


app = FastAPI(title="中国联通宽带障碍区域性智能分析与预警工作台", version="5.0.0", lifespan=_lifespan)
app.add_middleware(GZipMiddleware, minimum_size=500, compresslevel=6)

# 预压缩静态大文件（如 echarts.min.js），避免每次冷请求动态 gzip 消耗 ~55ms CPU
_PRECOMPRESSED_VENDOR: dict[str, tuple[bytes, bytes, str]] = {}
_echarts_file = FRONTEND_DIR / "vendor" / "echarts.min.js"
if _echarts_file.exists():
    _ec_raw = _echarts_file.read_bytes()
    _PRECOMPRESSED_VENDOR["echarts.min.js"] = (
        _ec_raw,
        gzip.compress(_ec_raw, compresslevel=6),
        "application/javascript; charset=utf-8",
    )


@app.get("/vendor/{asset_name}")
def serve_precompressed_vendor(asset_name: str, request: Request):
    item = _PRECOMPRESSED_VENDOR.get(asset_name)
    if item is not None:
        raw_b, gz_b, media_type = item
        headers = {
            "Cache-Control": "public, max-age=31536000, immutable",
            "Vary": "Accept-Encoding",
        }
        if "gzip" in request.headers.get("accept-encoding", "").lower():
            headers["Content-Encoding"] = "gzip"
            return Response(content=gz_b, media_type=media_type, headers=headers)
        return Response(content=raw_b, media_type=media_type, headers=headers)
    fp = FRONTEND_DIR / "vendor" / asset_name
    if fp.exists() and fp.is_file() and fp.resolve().parent == (FRONTEND_DIR / "vendor").resolve():
        return FileResponse(fp, headers={"Cache-Control": "public, max-age=31536000, immutable"})
    raise HTTPException(status_code=404, detail="Asset not found")


@app.middleware("http")
async def cache_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    p = request.url.path
    if p.startswith("/vendor/"):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif p.startswith("/styles/") or p.startswith("/js/"):
        response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
    return response


ledger = OpsLedger()

# 临时上传文件缓存（仅存内存，供“预览映射 -> 确认入库”两步使用，不落盘原始敏感文件）
_UPLOAD_STAGING: dict[str, dict[str, Any]] = {}

# 分层版本化内存计算缓存（写入即精准失效，零陈旧数据；读请求毫秒级直出）
_CACHE_LOCK = threading.RLock()
_WS_DATA_REV: dict[str, int] = {}
_WS_DISP_REV: dict[str, int] = {}
_AI_CFG_REV: int = 0
_ENRICH_CACHE: dict[tuple, tuple[dict, pd.DataFrame]] = {}
_INC_CACHE: dict[tuple, tuple[pd.DataFrame, pd.DataFrame]] = {}
_RESP_CACHE: dict[tuple, tuple[bytes, bytes]] = {}
_MAX_RESP_CACHE = 96


def _data_rev(workspace: str) -> int:
    return _WS_DATA_REV.get(workspace, 0)


def _disp_rev(workspace: str) -> int:
    return _WS_DISP_REV.get(workspace, 0)


def _bump_data(workspace: str) -> None:
    with _CACHE_LOCK:
        _WS_DATA_REV[workspace] = _WS_DATA_REV.get(workspace, 0) + 1
        for k in [k for k in _ENRICH_CACHE if k[0] == workspace]:
            _ENRICH_CACHE.pop(k, None)
        for k in [k for k in _INC_CACHE if k[0] == workspace]:
            _INC_CACHE.pop(k, None)
        for k in [k for k in _RESP_CACHE if k[1] == workspace]:
            _RESP_CACHE.pop(k, None)


def _bump_disp(workspace: str) -> None:
    with _CACHE_LOCK:
        _WS_DISP_REV[workspace] = _WS_DISP_REV.get(workspace, 0) + 1
        for k in [k for k in _RESP_CACHE if k[1] == workspace]:
            _RESP_CACHE.pop(k, None)


def _bump_ai() -> None:
    global _AI_CFG_REV
    with _CACHE_LOCK:
        _AI_CFG_REV += 1
        _RESP_CACHE.clear()


def _cached_json_response(cache_key: tuple, builder, request: Request | None = None) -> Response:
    with _CACHE_LOCK:
        hit = _RESP_CACHE.get(cache_key)
    if hit is None:
        data = builder()
        raw_bytes = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        gz_bytes = gzip.compress(raw_bytes, compresslevel=6)
        hit = (raw_bytes, gz_bytes)
        with _CACHE_LOCK:
            if len(_RESP_CACHE) >= _MAX_RESP_CACHE:
                _RESP_CACHE.pop(next(iter(_RESP_CACHE)), None)
            _RESP_CACHE[cache_key] = hit
    raw_bytes, gz_bytes = hit
    if request is not None and "gzip" in request.headers.get("accept-encoding", "").lower():
        return Response(
            content=gz_bytes,
            media_type="application/json",
            headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"},
        )
    return Response(content=raw_bytes, media_type="application/json")


def _s(v: Any, default: str = "") -> str:
    if v is None or pd.isna(v):
        return default
    txt = str(v).strip()
    return txt if txt and txt not in {"nan", "None", "<NA>"} else default


def _load_workspace(workspace: str):
    if workspace == "daying":
        base_df, batches, regions, truth = build_daying_case()
        ov = ledger.read_overrides("daying")
        raw = pd.concat([base_df, ov["extra_records"]], ignore_index=True) if not ov["extra_records"].empty else base_df.copy()
        return {
            "workspace": "daying",
            "label": "访谈复现 · 大营村",
            "raw": raw,
            "batches": batches,
            "regions": regions,
            "corrections": ov["corrections"],
            "split_pairs": ov["split_pairs"],
            "truth": truth,
        }
    if workspace == "local":
        loc = ledger.read_local()
        return {
            "workspace": "local",
            "label": "本地真实历史库",
            "raw": loc["records"],
            "batches": loc["batches"],
            "regions": loc["regions"],
            "corrections": loc["corrections"],
            "split_pairs": loc["split_pairs"],
            "truth": None,
        }
    # default: demo
    base_df, batches, truth = build_demo_dataset()
    ov = ledger.read_overrides("demo")
    raw = pd.concat([base_df, ov["extra_records"]], ignore_index=True) if not ov["extra_records"].empty else base_df.copy()
    return {
        "workspace": "demo",
        "label": "综合仿真样本（合成脱敏）",
        "raw": raw,
        "batches": batches,
        "regions": list(DEFAULT_REGIONS),
        "corrections": ov["corrections"],
        "split_pairs": ov["split_pairs"],
        "truth": truth,
    }


def _resolve_as_of(raw_df: pd.DataFrame, as_of: str | None) -> pd.Timestamp:
    if as_of:
        ts = pd.to_datetime(as_of, errors="coerce")
        if pd.notna(ts):
            return ts.normalize() + pd.Timedelta(hours=23, minutes=59, seconds=59)
    if not raw_df.empty and raw_df["occurred_at"].notna().any():
        return raw_df["occurred_at"].max().normalize() + pd.Timedelta(hours=23, minutes=59, seconds=59)
    return pd.Timestamp(AS_OF)


def _get_enriched(workspace: str) -> tuple[dict, pd.DataFrame]:
    rev = _data_rev(workspace)
    key = (workspace, rev)
    with _CACHE_LOCK:
        hit = _ENRICH_CACHE.get(key)
    if hit is not None:
        return hit
    ws = _load_workspace(workspace)
    rec_enr = enrich(ws["raw"], regions=ws["regions"], corrections=ws["corrections"])
    with _CACHE_LOCK:
        _ENRICH_CACHE[key] = (ws, rec_enr)
    return ws, rec_enr


def _compute(
    workspace: str,
    as_of: str | None = None,
    window_days: int = 7,
    watch_threshold: int = 3,
    focus_threshold: int = 5,
    only_regional_cats: bool = True,
):
    ws, rec_enr = _get_enriched(workspace)
    watch_eff = min(watch_threshold, focus_threshold)
    settings = Settings(
        window_days=window_days,
        watch_threshold=watch_eff,
        focus_threshold=focus_threshold,
        only_regional_cats=only_regional_cats,
    )
    as_of_ts = _resolve_as_of(ws["raw"], as_of)

    inc_key = (workspace, _data_rev(workspace), window_days, settings.dup_days)
    with _CACHE_LOCK:
        inc_hit = _INC_CACHE.get(inc_key)
    if inc_hit is not None:
        rec, inc = inc_hit
    else:
        rec = build_incidents(rec_enr, settings, split_pairs=ws["split_pairs"])
        inc = incidents_table(rec)
        with _CACHE_LOCK:
            if len(_INC_CACHE) >= 24:
                _INC_CACHE.pop(next(iter(_INC_CACHE)), None)
            _INC_CACHE[inc_key] = (rec, inc)

    sum_df = summarize(inc, rec, settings, as_of_ts)
    dispositions = ledger.list_dispositions(ws["workspace"])
    return ws, settings, as_of_ts, rec, inc, sum_df, dispositions


@app.get("/api/health")
def health():
    return {"status": "ok", "version": "5.0.0", "ai": get_ai_status()}


@app.get("/api/bootstrap")
def bootstrap(request: Request, workspace: str = "demo"):
    return _bootstrap_impl(workspace, request)


def _bootstrap_impl(workspace: str = "demo", request: Request | None = None) -> Response:
    key = ("bootstrap", workspace, _data_rev(workspace), 0, _AI_CFG_REV)

    def _build():
        ws, _ = _get_enriched(workspace)
        raw = ws["raw"]
        min_d = raw["occurred_at"].min().strftime("%Y-%m-%d") if (not raw.empty and raw["occurred_at"].notna().any()) else "2026-12-01"
        max_d = raw["occurred_at"].max().strftime("%Y-%m-%d") if (not raw.empty and raw["occurred_at"].notna().any()) else "2026-12-22"
        return {
            "workspace": ws["workspace"],
            "label": ws["label"],
            "date_range": {"min": min_d, "max": max_d, "default": max_d},
            "workspaces": [
                {"id": "demo", "label": "综合仿真样本（2,000+条）"},
                {"id": "daying", "label": "访谈复现 · 大营村"},
                {"id": "local", "label": "本地真实历史库"},
            ],
            "categories": [*CATEGORY_RULES.keys(), "非故障单(已剔除)", "未知(待复核)"],
            "std_fields": STD_FIELDS,
            "regions": ws["regions"],
            "ai": get_ai_status(),
        }

    return _cached_json_response(key, _build, request)


def _build_dashboard_payload(
    workspace: str = "demo",
    as_of: str | None = None,
    window_days: int = 7,
    watch_threshold: int = 3,
    focus_threshold: int = 5,
    only_regional_cats: bool = True,
) -> dict:
    ws, settings, as_of_ts, rec, inc, sum_df, dispositions = _compute(
        workspace, as_of, window_days, watch_threshold, focus_threshold, only_regional_cats
    )
    win_start = as_of_ts - pd.Timedelta(days=settings.window_days)
    rec_win = rec[(rec["occurred_at"] > win_start) & (rec["occurred_at"] <= as_of_ts)] if not rec.empty else rec

    summary_rows = []
    for r in sum_df.to_dict(orient="records"):
        disp = dispositions.get(f"{r['region_id']}||{r['故障类别']}", {})
        r["处置状态"] = disp.get("status", "待核实")
        r["处置责任人"] = disp.get("assignee", "")
        r["现场核实结论"] = disp.get("verified_cause", "")
        r["处置备注"] = disp.get("action_note", "")
        r["处置更新时间"] = disp.get("updated_at", "")
        summary_rows.append(r)

    focus_rows = [r for r in summary_rows if r["预警级别"] == "重点预警"]
    watch_rows = [r for r in summary_rows if r["预警级别"] == "关注"]
    focus_regions = len({r["region_id"] for r in focus_rows})
    old_hits_focus = len({r["region_id"] for r in focus_rows if r["原15/30天单户检出"] > 0})
    closed_cnt = sum(1 for r in focus_rows + watch_rows if r["处置状态"] in ("已闭环", "已确认外因", "已派单排查"))

    pending_review_cnt = (
        int(((rec["addr_status"] == "待复核") | (rec["cls_status"] == "待复核") | rec["dup_pending"]).sum())
        if not rec.empty
        else 0
    )

    # 网格风险矩阵数据：按 区县 -> 乡镇/街道 -> 区域 组织每个区域的最高风险级别
    best_by_rid: dict[str, dict] = {}
    for r in summary_rows:
        rid = r["region_id"]
        if rid not in best_by_rid:
            best_by_rid[rid] = r

    grid_matrix = []
    county_buckets: dict[str, dict] = {}
    for reg in ws["regions"]:
        c = reg["county"]
        t = reg["town"]
        top = best_by_rid.get(reg["region_id"])
        cell = {
            "region_id": reg["region_id"],
            "region_name": reg["region_name"],
            "county": c,
            "town": t,
            "scene_type": reg.get("scene_type", "rural"),
            "scene_label": reg.get("scene_label", "乡镇/农村"),
            "level": top["预警级别"] if top else "无异常",
            "count": top["独立事件数"] if top else 0,
            "fault_group": top["故障类别"] if top else "",
            "cause": top["主原因标签"] if top else "",
            "splitter": top["高频分光器线索"] if top else "—",
            "status": top["处置状态"] if top else "—",
        }
        county_buckets.setdefault(c, {"county": c, "alert_count": 0, "towns": {}})
        if cell["level"] in ("重点预警", "关注"):
            county_buckets[c]["alert_count"] += 1
        county_buckets[c]["towns"].setdefault(t, []).append(cell)

    for c_info in county_buckets.values():
        grid_matrix.append(
            {
                "county": c_info["county"],
                "alert_count": c_info["alert_count"],
                "towns": [{"town": tn, "regions": regs} for tn, regs in c_info["towns"].items()],
            }
        )

    # 空间态势图数据（脱敏片区级 GIS 坐标布局 + 分区轮廓 + ODN 拓扑连线，自适应任意导入区域）
    map_nodes = []
    county_pts: dict[str, list[tuple[float, float]]] = {}
    town_pts: dict[tuple[str, str], list[tuple[float, float]]] = {}
    for ci, c_block in enumerate(grid_matrix):
        c_name = c_block["county"]
        for ti, t_block in enumerate(c_block["towns"]):
            t_name = t_block["town"]
            for ni, cell in enumerate(t_block["regions"]):
                reg_raw = next((r for r in ws["regions"] if r["region_id"] == cell["region_id"]), {})
                if reg_raw.get("gx") is not None and reg_raw.get("gy") is not None:
                    gx, gy = float(reg_raw["gx"]), float(reg_raw["gy"])
                else:
                    # 访谈复现大营村或自动发现新区域的确定性均匀排布
                    if len(ws["regions"]) == 1:
                        gx, gy = 50.0, 50.0
                    else:
                        gx = round(14.0 + (ci % 3) * 28.0 + (ni % 3) * 7.5, 2)
                        gy = round(18.0 + ti * 22.0 + (ni // 3) * 9.0, 2)
                top = best_by_rid.get(cell["region_id"])
                node = {
                    **cell,
                    "x": gx,
                    "y": gy,
                    "handlers": top["涉及处理人"] if top else "—",
                }
                map_nodes.append(node)
                county_pts.setdefault(c_name, []).append((gx, gy))
                town_pts.setdefault((c_name, t_name), []).append((gx, gy))

    map_zones = []
    for c_block in grid_matrix:
        c_name = c_block["county"]
        pts = county_pts.get(c_name) or [(50.0, 50.0)]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        pad_x = 6.5 if len(pts) > 1 else 18.0
        pad_y = 8.5 if len(pts) > 1 else 18.0
        map_zones.append(
            {
                "county": c_name,
                "alert_count": c_block["alert_count"],
                "x0": round(max(2.0, min(xs) - pad_x), 2),
                "y0": round(max(4.0, min(ys) - pad_y), 2),
                "x1": round(min(98.0, max(xs) + pad_x), 2),
                "y1": round(min(96.0, max(ys) + pad_y), 2),
            }
        )

    map_links = []
    for (c_name, t_name), pts in town_pts.items():
        if len(pts) < 2:
            continue
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        for px, py in pts:
            map_links.append([[round(cx, 2), round(cy, 2)], [px, py]])

    # Top 4 重点/关注组合的 14 天趋势
    top_pairs = [(r["region_id"], r["故障类别"]) for r in summary_rows[:4]]
    trend = build_trend_series(inc, settings, as_of_ts, top_pairs, num_days=14)

    dropped_cols = sorted({c for b in ws["batches"] for c in b.get("审计", {}).get("dropped_sensitive_columns", [])})
    unclosed_win = (
        int(rec_win["is_unclosed"].sum())
        if (not rec_win.empty and "is_unclosed" in rec_win.columns)
        else (int(rec_win["finished_at"].isna().sum()) if (not rec_win.empty and "finished_at" in rec_win.columns) else 0)
    )
    kpis = {
        "total_records": int(len(rec)),
        "window_records": int(len(rec_win)),
        "unclosed_window": unclosed_win,
        "excluded_total": int(rec["is_excluded"].sum()) if not rec.empty else 0,
        "excluded_window": int(rec_win["is_excluded"].sum()) if not rec_win.empty else 0,
        "focus_groups": len(focus_rows),
        "focus_regions": focus_regions,
        "watch_groups": len(watch_rows),
        "old_1530_hit_regions": old_hits_focus,
        "pending_review": pending_review_cnt,
        "disposed_count": closed_cnt,
        "alert_total": len(focus_rows) + len(watch_rows),
        "dropped_sensitive": dropped_cols or ["联系人", "联系人电话"],
    }

    return {
        "workspace": ws["workspace"],
        "label": ws["label"],
        "as_of": as_of_ts.strftime("%Y-%m-%d"),
        "settings": settings.to_dict(),
        "kpis": kpis,
        "summary": summary_rows,
        "grid_matrix": grid_matrix,
        "spatial_map": {"zones": map_zones, "nodes": map_nodes, "links": map_links},
        "trend": trend,
        "ai": get_ai_status(),
    }


def _resolve_as_of_key(workspace: str, as_of: str | None) -> str:
    if as_of:
        return as_of.strip()
    ws, _ = _get_enriched(workspace)
    return _resolve_as_of(ws["raw"], None).strftime("%Y-%m-%d")


def _dashboard_impl(
    workspace: str = "demo",
    as_of: str | None = None,
    window_days: int = 7,
    watch_threshold: int = 3,
    focus_threshold: int = 5,
    only_regional_cats: bool = True,
    request: Request | None = None,
) -> Response:
    as_of_key = _resolve_as_of_key(workspace, as_of)
    key = (
        "dashboard",
        workspace,
        _data_rev(workspace),
        _disp_rev(workspace),
        _AI_CFG_REV,
        as_of_key,
        window_days,
        min(watch_threshold, focus_threshold),
        focus_threshold,
        only_regional_cats,
    )
    return _cached_json_response(
        key,
        lambda: _build_dashboard_payload(
            workspace, as_of_key, window_days, watch_threshold, focus_threshold, only_regional_cats
        ),
        request,
    )


@app.get("/api/dashboard")
def dashboard(
    request: Request,
    workspace: str = "demo",
    as_of: str | None = None,
    window_days: int = Query(7, ge=1, le=60),
    watch_threshold: int = Query(3, ge=1, le=20),
    focus_threshold: int = Query(5, ge=2, le=30),
    only_regional_cats: bool = True,
):
    return _dashboard_impl(workspace, as_of, window_days, watch_threshold, focus_threshold, only_regional_cats, request)


@app.get("/api/region/evidence")
def region_evidence(
    region_id: str,
    fault_group: str,
    workspace: str = "demo",
    as_of: str | None = None,
    window_days: int = 7,
    watch_threshold: int = 3,
    focus_threshold: int = 5,
    only_regional_cats: bool = True,
):
    ws, settings, as_of_ts, rec, inc, sum_df, dispositions = _compute(
        workspace, as_of, window_days, watch_threshold, focus_threshold, only_regional_cats
    )
    win_start = as_of_ts - pd.Timedelta(days=settings.window_days)
    row_match = sum_df[(sum_df["region_id"] == region_id) & (sum_df["故障类别"] == fault_group)]
    summary_item = row_match.iloc[0].to_dict() if not row_match.empty else None

    d_inc = inc[
        (inc["region_id"] == region_id)
        & (inc["fault_group"] == fault_group)
        & (inc["occurred_at"] > win_start)
        & (inc["occurred_at"] <= as_of_ts)
    ] if not inc.empty else pd.DataFrame()

    d_rec = (
        rec[rec["incident_id"].isin(d_inc["incident_id"]) & (rec["occurred_at"] <= as_of_ts)]
        .sort_values("occurred_at", ascending=False)
        if not d_inc.empty
        else pd.DataFrame()
    )

    tickets = []
    for r in d_rec.to_dict(orient="records"):
        tickets.append(
            {
                "record_uid": _s(r.get("record_uid")),
                "incident_id": _s(r.get("incident_id")),
                "source": _s(r.get("source")),
                "occurred_at": pd.Timestamp(r["occurred_at"]).strftime("%Y-%m-%d %H:%M") if pd.notna(r.get("occurred_at")) else "",
                "user_key": _s(r.get("user_key"), "—(无账号)"),
                "rep_15": int(r.get("rep_15") or 0) if pd.notna(r.get("rep_15")) else 0,
                "rep_30": int(r.get("rep_30") or 0) if pd.notna(r.get("rep_30")) else 0,
                "splitter_tag": _s(r.get("splitter_tag"), "—"),
                "address_masked": _s(r.get("address_masked")),
                "handler": _s(r.get("handler"), "—"),
                "reason_raw": _s(r.get("reason_raw"), "—"),
                "stage_raw": _s(r.get("stage_raw"), "—"),
                "cause": _s(r.get("cause"), "待现场核实"),
                "dup_link": _s(r.get("dup_link")),
                "cls_evidence": _s(r.get("cls_evidence")),
            }
        )

    # 同期该片区被剥离的非故障单/户内单（防误报透明证据）
    ex_df = (
        rec[
            (rec["region_id"] == region_id)
            & (rec["occurred_at"] > win_start)
            & (rec["occurred_at"] <= as_of_ts)
            & (rec["is_excluded"] | (~rec["is_regional_cand"]))
        ].sort_values("occurred_at", ascending=False)
        if not rec.empty
        else pd.DataFrame()
    )
    excluded_tickets = [
        {
            "occurred_at": pd.Timestamp(r["occurred_at"]).strftime("%Y-%m-%d %H:%M") if pd.notna(r.get("occurred_at")) else "",
            "user_key": _s(r.get("user_key"), "—"),
            "handler": _s(r.get("handler"), "—"),
            "reason_raw": _s(r.get("reason_raw"), "—"),
            "stage_raw": _s(r.get("stage_raw"), "—"),
            "symptom": _s(r.get("symptom")),
            "cls_status": _s(r.get("cls_status")),
        }
        for r in ex_df.to_dict(orient="records")
    ]

    disp = dispositions.get(
        f"{region_id}||{fault_group}",
        {"status": "待核实", "assignee": "", "verified_cause": "", "action_note": "", "updated_at": ""},
    )
    trend = build_trend_series(inc, settings, as_of_ts, [(region_id, fault_group)], num_days=14)
    # 首次打开抽屉默认快速返回离线研判，用户可点“调用 DeepSeek 深度研判”触发 LLM
    diagnosis = diagnose_region_alert(summary_item, tickets, use_llm=False) if summary_item else None

    return {
        "summary": summary_item,
        "tickets": tickets,
        "excluded_tickets": excluded_tickets,
        "disposition": disp,
        "trend": trend,
        "diagnosis": diagnosis,
    }


class DiagnoseReq(BaseModel):
    workspace: str = "demo"
    region_id: str
    fault_group: str
    as_of: str | None = None
    window_days: int = 7
    watch_threshold: int = 3
    focus_threshold: int = 5
    only_regional_cats: bool = True
    use_llm: bool = True


@app.post("/api/region/diagnose")
def api_diagnose_region(req: DiagnoseReq):
    ev = region_evidence(
        req.region_id,
        req.fault_group,
        req.workspace,
        req.as_of,
        req.window_days,
        req.watch_threshold,
        req.focus_threshold,
        req.only_regional_cats,
    )
    if not ev["summary"]:
        raise HTTPException(status_code=404, detail="未找到该片区预警数据")
    res = diagnose_region_alert(ev["summary"], ev["tickets"], use_llm=req.use_llm)
    ledger.log_audit(req.workspace, "AI区域联合研判", f"{ev['summary']['小区/村']}·{req.fault_group}（引擎：{res['engine']}）")
    return res


class DispositionReq(BaseModel):
    workspace: str = "demo"
    region_id: str
    fault_group: str
    status: str
    assignee: str = ""
    verified_cause: str = ""
    action_note: str = ""


@app.post("/api/region/disposition")
def api_save_disposition(req: DispositionReq):
    res = ledger.save_disposition(
        req.workspace,
        req.region_id,
        req.fault_group,
        req.status,
        req.assignee,
        req.verified_cause,
        req.action_note,
    )
    _bump_disp(req.workspace)
    return res


@app.get("/api/analytics")
def api_analytics(
    workspace: str = "demo",
    as_of: str | None = None,
    window_days: int = 7,
    watch_threshold: int = 3,
    focus_threshold: int = 5,
    only_regional_cats: bool = True,
):
    as_of_key = _resolve_as_of_key(workspace, as_of)
    key = (
        "analytics",
        workspace,
        _data_rev(workspace),
        0,
        0,
        as_of_key,
        window_days,
        min(watch_threshold, focus_threshold),
        focus_threshold,
        only_regional_cats,
    )

    def _build():
        ws, settings, as_of_ts, rec, inc, sum_df, _ = _compute(
            workspace, as_of_key, window_days, watch_threshold, focus_threshold, only_regional_cats
        )
        ins = build_insights(inc, rec, settings, as_of_ts)
        ins["workload"] = build_technician_workload(rec, sum_df, settings, as_of_ts)
        return ins

    return _cached_json_response(key, _build)


def _build_ai_snapshot(
    workspace: str,
    as_of: str | None,
    window_days: int,
    watch_threshold: int,
    focus_threshold: int,
    only_regional_cats: bool,
) -> dict:
    ws, settings, as_of_ts, rec, inc, sum_df, dispositions = _compute(
        workspace, as_of, window_days, watch_threshold, focus_threshold, only_regional_cats
    )
    ins = build_insights(inc, rec, settings, as_of_ts)
    wl = build_technician_workload(rec, sum_df, settings, as_of_ts)
    focus_df = sum_df[sum_df["预警级别"] == "重点预警"] if not sum_df.empty else pd.DataFrame()
    watch_df = sum_df[sum_df["预警级别"] == "关注"] if not sum_df.empty else pd.DataFrame()
    hourly = ins.get("hourly") or []
    peak_h = max(hourly, key=lambda x: x["current"], default=None)

    return {
        "workspace_label": ws["label"],
        "as_of": as_of_ts.strftime("%Y-%m-%d"),
        "window_days": settings.window_days,
        "watch_threshold": settings.watch_threshold,
        "focus_threshold": settings.focus_threshold,
        "total_events": ins["total"],
        "prior_events": ins["prior"],
        "month_events": ins["month"],
        "today_events": ins["today"],
        "old_hit_regions": int(focus_df.loc[focus_df["原15/30天单户检出"] > 0, "region_id"].nunique()) if not focus_df.empty else 0,
        "unclosed_total": wl["summary"]["unclosed_total"],
        "timeout_total": wl["summary"]["timeout_total"],
        "peak_slot": f"{peak_h['slot']}({peak_h['current']}起)" if peak_h else "—",
        "focus_regions": [
            {
                "片区": f"{r['区县']}·{r['乡镇/街道']}·{r['小区/村']}",
                "城乡属性": r["城乡属性"],
                "故障类别": r["故障类别"],
                "独立事件数": int(r["独立事件数"]),
                "已识别账号数": int(r["已识别账号数"]),
                "无账号事件": int(r["无账号事件"]),
                "仅台账非系统单": int(r["仅台账非系统单"]),
                "分光器线索": r["高频分光器线索"],
                "疑似共性原因": r["疑似共性原因"],
                "涉及处理人": r["涉及处理人"],
                "处置状态": dispositions.get(f"{r['region_id']}||{r['故障类别']}", {}).get("status", "待核实"),
            }
            for _, r in focus_df.head(8).iterrows()
        ],
        "watch_regions": [
            {
                "片区": f"{r['区县']}·{r['小区/村']}",
                "故障类别": r["故障类别"],
                "独立事件数": int(r["独立事件数"]),
                "疑似共性原因": r["疑似共性原因"],
            }
            for _, r in watch_df.head(6).iterrows()
        ],
        "rising_causes": [r for r in ins.get("dims", {}).get("疑似原因", [])[:6] if r["本期"] > 0],
        "rising_areas": [r for r in ins.get("dims", {}).get("片区", [])[:6] if r["本期"] > 0],
        "urban_rural": ins.get("urban_rural", {}),
        "workload_top": wl["rows"][:6],
        "available_support": [r["handler"] for r in wl["rows"] if r["load_level"] == "有余力·可抽调"][:5],
    }


class AskAiReq(BaseModel):
    workspace: str = "demo"
    question: str
    as_of: str | None = None
    window_days: int = 7
    watch_threshold: int = 3
    focus_threshold: int = 5
    only_regional_cats: bool = True
    use_llm: bool = True


@app.post("/api/ai/ask")
def api_ask_ai(req: AskAiReq):
    snap = _build_ai_snapshot(
        req.workspace, req.as_of, req.window_days, req.watch_threshold, req.focus_threshold, req.only_regional_cats
    )
    res = answer_ops_question(req.question, snap, use_llm=req.use_llm)
    ledger.log_audit(req.workspace, "AI智能问数", f"问题：{req.question[:60]}（引擎：{res['engine']}）")
    return res


class ExecReportReq(BaseModel):
    workspace: str = "demo"
    as_of: str | None = None
    window_days: int = 7
    watch_threshold: int = 3
    focus_threshold: int = 5
    only_regional_cats: bool = True
    daily: bool = True
    use_llm: bool = True


@app.post("/api/ai/executive-report")
def api_executive_report(req: ExecReportReq):
    snap = _build_ai_snapshot(
        req.workspace, req.as_of, req.window_days, req.watch_threshold, req.focus_threshold, req.only_regional_cats
    )
    res = generate_executive_report(snap, daily=req.daily, use_llm=req.use_llm)
    ledger.log_audit(req.workspace, "AI生成管理决策报告", f"{'日报' if req.daily else '周期报'}（引擎：{res['engine']}）")
    return res


@app.get("/api/research")
def api_research(
    workspace: str = "demo",
    as_of: str | None = None,
    window_days: int = 7,
    watch_threshold: int = 3,
    focus_threshold: int = 5,
    only_regional_cats: bool = True,
):
    as_of_key = _resolve_as_of_key(workspace, as_of)
    key = (
        "research",
        workspace,
        _data_rev(workspace),
        0,
        0,
        as_of_key,
        window_days,
        min(watch_threshold, focus_threshold),
        focus_threshold,
        only_regional_cats,
    )

    def _build():
        ws, settings, as_of_ts, rec, inc, _, _ = _compute(
            workspace, as_of_key, window_days, watch_threshold, focus_threshold, only_regional_cats
        )
        data = build_research_analytics(rec, inc, settings, as_of_ts, truth=ws["truth"])
        # 附带真实调研背景口径（直接与现场访谈对齐）
        data["field_survey"] = [
            {
                "id": "P1",
                "title": "现有管厅只看单户 15/30 天，跨户共性完全漏网",
                "finding": "同一村落或小区内，不同用户隔一两天接连断线，原单户重复标记全为 0，只能靠师傅凭模糊印象事后察觉。",
                "solution": "以脱敏宽带账号哈希隔离单户刷单，按「区县/乡镇/村小区 + 故障大类」滚动窗口聚合独立跨户事件。",
            },
            {
                "id": "P2",
                "title": "10010/96480 报障初期无原因 + 线下直联漏报黑洞",
                "finding": "用户报障时只能说“上不了网”，原因需一线处理后补填或由支撑逐个问师傅；大量农村断线直接找装维未进工单系统。",
                "solution": "电脑端承接内网导出预处理 Excel 与人工台账双表融合，配套「语音口述/群消息一键通通拆单补录」与缺原因待回访清单。",
            },
            {
                "id": "P3",
                "title": "内网系统无法直连共享，领导缺乏随时查阅与群转发入口",
                "finding": "工单在内网管厅里无法直接对接外部工具，且传统静态大表不方便在微信/企微群里转发给区公司领导随时查阅。",
                "solution": "采用「电脑端导入脱敏预处理表 + 手机端 H5 扫码快报页」双端分工，重点标注隐患与区域频次地图，克制实用、一键转发。",
            },
            {
                "id": "P4",
                "title": "城乡故障谱系迥异：农村重外力破坏，城区老旧重线路老化",
                "finding": "乡镇高发修下水道、拆电杆粗暴施工、收割机及无人机打药扇叶刮断户线；城区老旧小区则呈现光衰/主干老化缓慢爬升。",
                "solution": "建立城乡双场景监测与「7天3起关注 / 5起重点 + 连续三期上升」复合预警，只辅助定位与调度，不替代现场确认。",
            },
        ]
        return data

    return _cached_json_response(key, _build)


# ---------------- AI 自由文本实验室 / 口述拆单补录 / DeepSeek 设置 ----------------
class TextAnalyzeReq(BaseModel):
    reason: str
    stage: str = ""
    use_llm: bool = True


@app.post("/api/ai/analyze-text")
def api_analyze_text(req: TextAnalyzeReq):
    return analyze_free_text(req.reason, req.stage, use_llm=req.use_llm)


class ParseDispatchReq(BaseModel):
    workspace: str = "demo"
    raw_text: str
    as_of: str | None = None
    use_llm: bool = True


@app.post("/api/ai/parse-dispatch")
def api_parse_dispatch(req: ParseDispatchReq):
    ws = _load_workspace(req.workspace)
    ref_d = req.as_of or _resolve_as_of(ws["raw"], None).strftime("%Y-%m-%d")
    return parse_dispatch_text(req.raw_text, ws["regions"], ref_date_str=ref_d, use_llm=req.use_llm)


class CommitSupplementReq(BaseModel):
    workspace: str = "demo"
    items: list[dict]


@app.post("/api/supplement/commit")
def api_commit_supplement(req: CommitSupplementReq):
    ws = _load_workspace(req.workspace)
    n = ledger.append_supplement_records(req.workspace, req.items, ws["regions"])
    _bump_data(req.workspace)
    return {"inserted": n, "workspace": req.workspace}


class AIConfigReq(BaseModel):
    api_key: str | None = None
    base_url: str | None = None
    model: str | None = None


@app.get("/api/ai/config")
def api_get_ai_config():
    return get_ai_status()


@app.post("/api/ai/config")
def api_set_ai_config(req: AIConfigReq):
    status = update_ai_config(req.api_key, req.base_url, req.model)
    _bump_ai()
    ledger.log_audit("global", "更新AI模型配置", f"模型:{status['model']} | 状态:{'已配置Key' if status['configured'] else '未配置'}")
    return status


@app.post("/api/ai/test")
def api_test_ai():
    return test_deepseek_connection()


# ---------------- 双表上传导入 & 目录扫描 ----------------
@app.post("/api/import/preview")
async def api_import_preview(file: UploadFile = File(...), source: str = Form("障碍统计表")):
    payload = await file.read()
    if not payload:
        raise HTTPException(status_code=400, detail="上传文件为空")
    try:
        df, banner = read_tabular_smart(BytesIO(payload), filename=file.filename or "upload.xlsx")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"解析表格失败：{exc}")
    if df.empty:
        raise HTTPException(status_code=400, detail="表格不含有效数据行")

    digest = hashlib.sha256(payload).hexdigest()
    token = uuid.uuid4().hex[:16]
    guessed = guess_mapping(list(df.columns))
    dropped = [c for c in df.columns if any(sk in str(c) for sk in SENSITIVE_DROP_KEYWORDS)]
    allowed_cols = [c for c in df.columns if c not in dropped]

    # 预览前 5 行时提前抹除敏感列内容，防止回显
    preview_cols = allowed_cols[:10]
    sample_rows = df[preview_cols].head(5).fillna("").to_dict(orient="records")

    _UPLOAD_STAGING[token] = {
        "df": df,
        "banner": banner,
        "filename": file.filename or "upload.xlsx",
        "digest": digest,
        "source": source,
    }
    return {
        "token": token,
        "filename": file.filename,
        "banner": banner,
        "row_count": int(len(df)),
        "columns": allowed_cols,
        "dropped_sensitive_columns": dropped,
        "guessed_mapping": guessed,
        "std_fields": STD_FIELDS,
        "sample_rows": sample_rows,
    }


class CommitImportReq(BaseModel):
    token: str
    source: str = "障碍统计表"
    mapping: dict[str, str | None]


@app.post("/api/import/commit")
def api_import_commit(req: CommitImportReq):
    staged = _UPLOAD_STAGING.get(req.token)
    if not staged:
        raise HTTPException(status_code=404, detail="上传会话已过期，请重新选择文件")
    loc = ledger.read_local()
    if any(b.get("指纹") == staged["digest"] for b in loc["batches"]):
        raise HTTPException(status_code=409, detail="该文件已导入过本地历史库，系统已阻止重复入库。")

    bid = f"IMP-{datetime.now().strftime('%m%d%H%M%S')}"
    frame, errors, audit = apply_mapping(staged["df"], req.mapping, req.source, bid)
    if frame.empty:
        raise HTTPException(status_code=400, detail="；".join(errors) or "没有可导入的有效数据")

    # 预匹配区域 + 对真实导入的未建档行政地址执行零配置自动发现建档
    regions_list = list(loc["regions"])
    reg_keys = {(r["county"], r["town"], r["region_name"]): r["region_id"] for r in regions_list}
    assigned = []
    unresolved = 0
    auto_discovered = 0
    for addr in frame["address_raw"].fillna(""):
        ar = extract_region(addr, regions_list)
        rid = ar.region_id
        if rid is None and ar.method != "字典冲突":
            auto_reg = auto_parse_admin_address(addr)
            if auto_reg:
                ak = (auto_reg["county"], auto_reg["town"], auto_reg["region_name"])
                if ak in reg_keys:
                    rid = reg_keys[ak]
                else:
                    regions_list.append(auto_reg)
                    reg_keys[ak] = auto_reg["region_id"]
                    rid = auto_reg["region_id"]
                    auto_discovered += 1
        assigned.append(rid)
        if rid is None:
            unresolved += 1
    frame["assigned_region"] = assigned
    frame["record_uid"] = frame["source"].astype(str) + ":" + frame["batch_id"].astype(str) + ":" + frame["raw_row"].astype(str)
    audit["unresolved_regions"] = unresolved
    audit["auto_discovered_regions"] = auto_discovered

    merged = pd.concat([loc["records"], frame], ignore_index=True) if not loc["records"].empty else frame
    batches = loc["batches"] + [
        {
            "批次": bid,
            "来源": req.source,
            "文件名": staged["filename"],
            "首行横幅": staged["banner"],
            "行数": int(len(frame)),
            "指纹": staged["digest"],
            "审计": audit,
            "导入时间": datetime.now().strftime("%Y-%m-%d %H:%M"),
        }
    ]
    ledger.save_local(merged, batches, regions_list, loc["corrections"], loc["split_pairs"])
    _bump_data("local")
    ledger.log_audit(
        "local",
        "双表导入入库",
        f"{staged['filename']}({req.source}) 入库 {len(frame)} 条 | 拦截敏感列:{','.join(audit.get('dropped_sensitive_columns', [])) or '无'} | 待匹配区域:{unresolved}条",
    )
    _UPLOAD_STAGING.pop(req.token, None)
    return {"batch_id": bid, "inserted": int(len(frame)), "warnings": errors, "audit": audit}


@app.post("/api/import/scan-inbox")
def api_scan_inbox():
    loc = ledger.read_local()
    (INBOX_DIR / "system").mkdir(parents=True, exist_ok=True)
    (INBOX_DIR / "manual").mkdir(parents=True, exist_ok=True)
    records = loc["records"]
    batches = list(loc["batches"])
    total_added = 0
    files_imported = []
    skipped = 0
    errors = []

    for sub, src in [("system", "障碍统计表"), ("manual", "人工补录台账")]:
        folder = INBOX_DIR / sub
        for path in sorted(list(folder.glob("*.xlsx")) + list(folder.glob("*.csv"))):
            if path.name.startswith("~"):
                continue
            payload = path.read_bytes()
            sig = hashlib.sha256(payload).hexdigest()
            if any(b.get("指纹") == sig for b in batches):
                skipped += 1
                continue
            try:
                raw, banner = read_tabular_smart(BytesIO(payload), filename=path.name)
                mp = guess_mapping(list(raw.columns))
                bid = f"DIR-{sig[:10]}"
                frame, errs, audit = apply_mapping(raw, mp, src, bid)
                if frame.empty:
                    errors.append(f"{path.name}: {'；'.join(errs)}")
                    continue
                regions_list = list(loc["regions"])
                reg_keys = {(r["county"], r["town"], r["region_name"]): r["region_id"] for r in regions_list}
                assigned = []
                for a in frame["address_raw"].fillna(""):
                    ar = extract_region(a, regions_list)
                    rid = ar.region_id
                    if rid is None and ar.method != "字典冲突":
                        auto_reg = auto_parse_admin_address(a)
                        if auto_reg:
                            ak = (auto_reg["county"], auto_reg["town"], auto_reg["region_name"])
                            if ak in reg_keys:
                                rid = reg_keys[ak]
                            else:
                                regions_list.append(auto_reg)
                                reg_keys[ak] = auto_reg["region_id"]
                                rid = auto_reg["region_id"]
                    assigned.append(rid)
                loc["regions"] = regions_list
                frame["assigned_region"] = assigned
                frame["record_uid"] = frame["source"].astype(str) + ":" + frame["batch_id"].astype(str) + ":" + frame["raw_row"].astype(str)
                records = pd.concat([records, frame], ignore_index=True) if not records.empty else frame
                batches.append(
                    {
                        "批次": bid,
                        "来源": src,
                        "文件名": path.name,
                        "首行横幅": banner,
                        "行数": int(len(frame)),
                        "指纹": sig,
                        "审计": audit,
                        "导入时间": datetime.now().strftime("%Y-%m-%d %H:%M"),
                    }
                )
                total_added += len(frame)
                files_imported.append(path.name)
            except Exception as exc:
                errors.append(f"{path.name}: {exc}")

    if total_added > 0:
        ledger.save_local(records, batches, loc["regions"], loc["corrections"], loc["split_pairs"])
        _bump_data("local")
        ledger.log_audit("local", "扫描inbox目录同步", f"新增 {total_added} 条，文件：{', '.join(files_imported)}")
    return {
        "added_rows": total_added,
        "files_imported": files_imported,
        "skipped_existing": skipped,
        "errors": errors,
        "inbox_paths": {"system": str(INBOX_DIR / "system"), "manual": str(INBOX_DIR / "manual")},
    }


@app.get("/api/batches")
def api_batches(workspace: str = "demo"):
    ws = _load_workspace(workspace)
    return {
        "batches": ws["batches"],
        "audit_logs": ledger.list_audit_logs(limit=60),
        "inbox_paths": {"system": str(INBOX_DIR / "system"), "manual": str(INBOX_DIR / "manual")},
    }


# ---------------- 质量核验、人工校正、跨表重复拆分、区域字典 ----------------
@app.get("/api/quality/pending")
def api_quality_pending(
    workspace: str = "demo",
    as_of: str | None = None,
    window_days: int = 7,
    watch_threshold: int = 3,
    focus_threshold: int = 5,
):
    as_of_key = _resolve_as_of_key(workspace, as_of)
    key = (
        "quality_pending",
        workspace,
        _data_rev(workspace),
        0,
        0,
        as_of_key,
        window_days,
        min(watch_threshold, focus_threshold),
        focus_threshold,
    )

    def _build():
        ws, settings, as_of_ts, rec, inc, _, _ = _compute(workspace, as_of_key, window_days, watch_threshold, focus_threshold, True)
        pend_df = rec[(rec["addr_status"] == "待复核") | (rec["cls_status"] == "待复核")].sort_values("occurred_at", ascending=False).head(120) if not rec.empty else pd.DataFrame()
        pending_records = [
            {
                "record_uid": _s(r.get("record_uid")),
                "source": _s(r.get("source")),
                "occurred_at": pd.Timestamp(r["occurred_at"]).strftime("%Y-%m-%d %H:%M") if pd.notna(r.get("occurred_at")) else "",
                "address_masked": _s(r.get("address_masked")),
                "region_id": None if pd.isna(r.get("region_id")) else r.get("region_id"),
                "region_name": _s(r.get("region_name"), "未识别"),
                "addr_status": _s(r.get("addr_status")),
                "addr_note": _s(r.get("addr_note")),
                "reason_raw": _s(r.get("reason_raw"), "—"),
                "stage_raw": _s(r.get("stage_raw"), "—"),
                "symptom": _s(r.get("symptom")),
                "cls_status": _s(r.get("cls_status")),
                "handler": _s(r.get("handler"), "—"),
            }
            for r in pend_df.to_dict(orient="records")
        ]

        dup_groups = []
        if not rec.empty and rec["dup_pending"].any():
            for iid, g in rec[rec["dup_pending"]].groupby("incident_id"):
                dup_groups.append(
                    {
                        "incident_id": _s(iid),
                        "region_name": _s(g["region_name"].iloc[0], "—"),
                        "symptom": _s(g["symptom"].iloc[0], "—"),
                        "records": [
                            {
                                "record_uid": _s(r.get("record_uid")),
                                "source": _s(r.get("source")),
                                "occurred_at": pd.Timestamp(r["occurred_at"]).strftime("%Y-%m-%d %H:%M") if pd.notna(r.get("occurred_at")) else "",
                                "user_key": _s(r.get("user_key"), "—"),
                                "address_masked": _s(r.get("address_masked")),
                                "reason_raw": _s(r.get("reason_raw"), "—"),
                                "handler": _s(r.get("handler"), "—"),
                            }
                            for r in g.to_dict(orient="records")
                        ],
                    }
                )

        return {
            "pending_records": pending_records,
            "dup_groups": dup_groups,
            "split_pairs": [list(p) for p in sorted(ws["split_pairs"])],
            "regions": ws["regions"],
        }

    return _cached_json_response(key, _build)


class CorrectRecordReq(BaseModel):
    workspace: str = "demo"
    record_uid: str
    region_id: str | None = None
    symptom: str | None = None
    cause: str | None = None


@app.post("/api/quality/correct")
def api_quality_correct(req: CorrectRecordReq):
    ov = ledger.read_overrides(req.workspace)
    corr = dict(ov["corrections"])
    entry = dict(corr.get(req.record_uid, {}))
    if req.region_id:
        entry["region_id"] = req.region_id
    if req.symptom:
        entry["symptom"] = req.symptom
    if req.cause:
        entry["cause"] = req.cause
    corr[req.record_uid] = entry
    ledger.save_overrides(req.workspace, corr, ov["split_pairs"], ov["extra_records"])
    _bump_data(req.workspace)
    ledger.log_audit(req.workspace, "人工校正工单", f"{req.record_uid} -> {entry}")
    return {"ok": True, "correction": entry}


class PairReq(BaseModel):
    workspace: str = "demo"
    uids: list[str]


@app.post("/api/quality/split-pair")
def api_split_pair(req: PairReq):
    ov = ledger.read_overrides(req.workspace)
    splits = set(ov["split_pairs"])
    uids = sorted(set(req.uids))
    for i in range(len(uids)):
        for j in range(i + 1, len(uids)):
            splits.add((uids[i], uids[j]))
    ledger.save_overrides(req.workspace, ov["corrections"], splits, ov["extra_records"])
    _bump_data(req.workspace)
    ledger.log_audit(req.workspace, "拆分跨表疑似重复", " / ".join(uids))
    return {"ok": True, "split_count": len(splits)}


@app.post("/api/quality/restore-pair")
def api_restore_pair(req: PairReq):
    ov = ledger.read_overrides(req.workspace)
    splits = set(ov["split_pairs"])
    pair = tuple(sorted(req.uids[:2]))
    splits.discard(pair)
    ledger.save_overrides(req.workspace, ov["corrections"], splits, ov["extra_records"])
    _bump_data(req.workspace)
    ledger.log_audit(req.workspace, "恢复跨表重复合并", " / ".join(pair))
    return {"ok": True, "split_count": len(splits)}


class UpsertRegionReq(BaseModel):
    county: str
    town: str
    region_name: str
    grid: str = ""
    scene_type: str = "rural"
    aliases: str = ""


@app.post("/api/regions/upsert")
def api_upsert_region(req: UpsertRegionReq):
    alias_list = [x.strip() for x in req.aliases.replace("，", ",").replace("、", ",").split(",") if x.strip()]
    try:
        regions = ledger.upsert_region(req.county, req.town, req.region_name, req.grid, req.scene_type, alias_list)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _bump_data("local")
    return {"ok": True, "count": len(regions), "regions": regions}


@app.post("/api/workspace/reset")
def api_reset_workspace(workspace: str = "demo"):
    ledger.reset_workspace(workspace)
    _bump_data(workspace)
    _bump_disp(workspace)
    return {"ok": True, "workspace": workspace}


# ---------------- 报告预览与导出 ----------------
@app.get("/api/export/excel")
def api_export_excel(
    workspace: str = "demo",
    as_of: str | None = None,
    window_days: int = 7,
    watch_threshold: int = 3,
    focus_threshold: int = 5,
    only_regional_cats: bool = True,
):
    ws, settings, as_of_ts, rec, inc, sum_df, dispositions = _compute(
        workspace, as_of, window_days, watch_threshold, focus_threshold, only_regional_cats
    )
    win_start = as_of_ts - pd.Timedelta(days=settings.window_days)
    inc_w = inc[(inc["occurred_at"] > win_start) & (inc["occurred_at"] <= as_of_ts)] if not inc.empty else inc
    proof = rec[rec["incident_id"].isin(inc_w["incident_id"]) & (rec["occurred_at"] <= as_of_ts)] if not inc_w.empty else pd.DataFrame()
    xlsx_bytes = export_summary_excel(sum_df, proof, settings.to_dict(), dispositions)
    fname = f"宽带区域障碍预警整治清单_{as_of_ts.strftime('%Y%m%d')}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fname)}"},
    )


@app.get("/api/report/html")
def api_report_html(
    workspace: str = "demo",
    as_of: str | None = None,
    window_days: int = 7,
    watch_threshold: int = 3,
    focus_threshold: int = 5,
    only_regional_cats: bool = True,
    daily: bool = True,
    download: bool = False,
):
    ws, settings, as_of_ts, rec, inc, sum_df, dispositions = _compute(
        workspace, as_of, window_days, watch_threshold, focus_threshold, only_regional_cats
    )
    ins = build_insights(inc, rec, settings, as_of_ts)
    html = render_printable_report_html(ins, sum_df, settings.to_dict(), ws["label"], dispositions, daily=daily)
    if download:
        fname = f"宽带障碍{'研判日报' if daily else '周期治理报告'}_{as_of_ts.strftime('%Y%m%d')}.html"
        return Response(
            content=html.encode("utf-8"),
            media_type="text/html; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fname)}"},
        )
    return HTMLResponse(content=html)


# ---------------- 手机端 H5 快报页 & 扫码二维码接口 ----------------
def _detect_lan_ips() -> list[str]:
    ips: list[str] = []
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except Exception:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip0 = s.getsockname()[0]
        s.close()
        if ip0 and not ip0.startswith("127.") and ip0 not in ips:
            ips.append(ip0)
    except Exception:
        pass
    # 优先将 192.168.* / 10.* 真实无线/内网段排在前面（虚拟网卡 172.18/172.17 靠后）
    def _prio(ip: str) -> tuple[int, str]:
        if ip.startswith("192.168."):
            return (0, ip)
        if ip.startswith("10."):
            return (1, ip)
        return (2, ip)
    ips.sort(key=_prio)
    return ips


@app.get("/api/mobile/qr")
def api_mobile_qr(
    request: Request,
    workspace: str = "demo",
    as_of: str | None = None,
    window_days: int = 7,
    watch_threshold: int = 3,
    focus_threshold: int = 5,
    only_regional_cats: bool = True,
    custom_origin: str | None = None,
):
    lan_ips = _detect_lan_ips()
    port = request.url.port or 8014
    if custom_origin and custom_origin.strip():
        origin = custom_origin.strip().rstrip("/")
    elif lan_ips:
        origin = f"http://{lan_ips[0]}:{port}"
    else:
        origin = f"http://127.0.0.1:{port}"

    params = {
        "workspace": workspace,
        "window_days": window_days,
        "watch_threshold": min(watch_threshold, focus_threshold),
        "focus_threshold": focus_threshold,
        "only_regional_cats": str(only_regional_cats).lower(),
    }
    if as_of:
        params["as_of"] = as_of
    mobile_path = f"/mobile?{urlencode(params)}"
    target_url = f"{origin}{mobile_path}"

    qr = qrcode.QRCode(border=2, box_size=8)
    qr.add_data(target_url)
    qr.make(fit=True)
    img = qr.make_image(image_factory=SvgPathImage)
    svg_buf = BytesIO()
    img.save(svg_buf)
    svg_str = svg_buf.getvalue().decode("utf-8")

    return {
        "url": target_url,
        "local_preview_url": mobile_path,
        "origin": origin,
        "lan_origins": [f"http://{ip}:{port}" for ip in lan_ips] + [f"http://127.0.0.1:{port}"],
        "svg": svg_str,
    }


@app.get("/mobile")
def mobile_page():
    mp = FRONTEND_DIR / "mobile.html"
    if mp.exists():
        return FileResponse(mp)
    return JSONResponse({"message": "Mobile H5 page not built yet."})


# ---------------- 静态前端挂载 ----------------
for sub in ("styles", "js"):
    sub_dir = FRONTEND_DIR / sub
    if sub_dir.exists():
        app.mount(f"/{sub}", StaticFiles(directory=str(sub_dir)), name=sub)


@app.get("/")
def index():
    idx = FRONTEND_DIR / "index.html"
    if idx.exists():
        return FileResponse(idx)
    return JSONResponse({"message": "Frontend not built yet."})


def _prewarm_default_views() -> None:
    """服务启动后后台预热默认工作区核心接口缓存，首屏打开即毫秒级直出。"""
    try:
        for ws_id in ("demo", "daying"):
            _bootstrap_impl(ws_id)
            _dashboard_impl(ws_id, None, 7, 3, 5, True)
        api_analytics("demo", None, 7, 3, 5, True)
        api_research("demo", None, 7, 3, 5, True)
        api_quality_pending("demo", None, 7, 3, 5)
    except Exception:
        pass
