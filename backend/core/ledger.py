"""本地 SQLite 持久化层：
- 管理本地历史库（严禁落盘未脱敏账号/电话/精确门牌）
- 管理区域字典、人工校正、跨表重复拆分、现场核实处置闭环状态、以及全量操作审计日志
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sqlite3

import pandas as pd

from .address import clean_free_text, extract_region
from .regions_data import REGIONS as DEFAULT_REGIONS, SCENE_LABEL

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_DB_PATH = ROOT_DIR / "local" / "ops_ledger.sqlite3"

STORED_RECORD_COLS = [
    "record_uid",
    "source",
    "batch_id",
    "raw_row",
    "source_record_id",
    "handler",
    "user_key",
    "user_hash",
    "occurred_at",
    "finished_at",
    "channel",
    "address_masked",
    "address_raw",
    "assigned_region",
    "rep_15",
    "rep_30",
    "stage_raw",
    "reason_raw",
    "is_timeout",
    "is_unclosed",
    "repair_hours",
]


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class OpsLedger:
    def __init__(self, db_path: Path = DEFAULT_DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with closing(self._connect()) as conn, conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS local_snapshot (
                    id INTEGER PRIMARY KEY,
                    rev INTEGER NOT NULL,
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS workspace_overrides (
                    workspace TEXT PRIMARY KEY,
                    corrections TEXT NOT NULL,
                    split_pairs TEXT NOT NULL,
                    extra_records TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS dispositions (
                    workspace TEXT NOT NULL,
                    region_id TEXT NOT NULL,
                    fault_group TEXT NOT NULL,
                    status TEXT NOT NULL,
                    assignee TEXT NOT NULL DEFAULT '',
                    verified_cause TEXT NOT NULL DEFAULT '',
                    action_note TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (workspace, region_id, fault_group)
                );
                CREATE TABLE IF NOT EXISTS audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    workspace TEXT NOT NULL,
                    action TEXT NOT NULL,
                    detail TEXT NOT NULL
                );
                """
            )

    def log_audit(self, workspace: str, action: str, detail: str) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT INTO audit_logs(created_at, workspace, action, detail) VALUES (?, ?, ?, ?)",
                (_now_str(), workspace, action, detail[:500]),
            )

    def list_audit_logs(self, workspace: str | None = None, limit: int = 80) -> list[dict]:
        with closing(self._connect()) as conn:
            if workspace:
                rows = conn.execute(
                    "SELECT id, created_at, workspace, action, detail FROM audit_logs WHERE workspace=? ORDER BY id DESC LIMIT ?",
                    (workspace, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, created_at, workspace, action, detail FROM audit_logs ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    # ---------- 本地历史库 ----------
    def read_local(self) -> dict:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT rev, payload FROM local_snapshot WHERE id=1").fetchone()
        if not row:
            return {
                "rev": 0,
                "records": self._empty_df(),
                "batches": [],
                "regions": list(DEFAULT_REGIONS),
                "corrections": {},
                "split_pairs": set(),
            }
        data = json.loads(row["payload"])
        frame = pd.DataFrame(data.get("records", []), columns=STORED_RECORD_COLS)
        if not frame.empty:
            frame["occurred_at"] = pd.to_datetime(frame["occurred_at"], errors="coerce")
            if "finished_at" in frame.columns:
                frame["finished_at"] = pd.to_datetime(frame["finished_at"], errors="coerce")
            # 历史库落盘的 address_raw 即为已脱敏地址，保障无原始门牌落盘
            frame["address_raw"] = frame["address_masked"]
        else:
            frame = self._empty_df()
        return {
            "rev": int(row["rev"]),
            "records": frame,
            "batches": data.get("batches", []),
            "regions": data.get("regions") or list(DEFAULT_REGIONS),
            "corrections": data.get("corrections", {}),
            "split_pairs": {tuple(p) for p in data.get("split_pairs", [])},
        }

    def save_local(
        self,
        records: pd.DataFrame,
        batches: list[dict],
        regions: list[dict],
        corrections: dict,
        split_pairs: set,
    ) -> None:
        safe = records.copy()
        for c in STORED_RECORD_COLS:
            if c not in safe.columns:
                safe[c] = None
        # 合规红线：落盘前强制用脱敏地址覆盖 address_raw，绝不把原始门牌写入 SQLite
        safe["address_raw"] = safe["address_masked"]
        safe = safe[STORED_RECORD_COLS]
        payload = json.dumps(
            {
                "records": json.loads(safe.to_json(orient="records", date_format="iso", date_unit="us")),
                "batches": batches,
                "regions": regions,
                "corrections": corrections,
                "split_pairs": [list(p) for p in sorted(split_pairs)],
            },
            ensure_ascii=False,
        )
        with closing(self._connect()) as conn, conn:
            cur = conn.execute("SELECT rev FROM local_snapshot WHERE id=1").fetchone()
            new_rev = (int(cur["rev"]) + 1) if cur else 1
            conn.execute(
                "INSERT OR REPLACE INTO local_snapshot(id, rev, payload, updated_at) VALUES (1, ?, ?, ?)",
                (new_rev, payload, _now_str()),
            )

    def _empty_df(self) -> pd.DataFrame:
        df = pd.DataFrame(columns=STORED_RECORD_COLS)
        df["occurred_at"] = pd.to_datetime(df["occurred_at"])
        return df

    # ---------- 演示工作区覆盖（支持在演示模式下也体验人工校正、拆分重复与口述补录） ----------
    def read_overrides(self, workspace: str) -> dict:
        if workspace == "local":
            loc = self.read_local()
            return {
                "corrections": loc["corrections"],
                "split_pairs": loc["split_pairs"],
                "extra_records": self._empty_df(),
            }
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT corrections, split_pairs, extra_records FROM workspace_overrides WHERE workspace=?",
                (workspace,),
            ).fetchone()
        if not row:
            return {"corrections": {}, "split_pairs": set(), "extra_records": self._empty_df()}
        extra_list = json.loads(row["extra_records"] or "[]")
        extra_df = pd.DataFrame(extra_list, columns=STORED_RECORD_COLS) if extra_list else self._empty_df()
        if not extra_df.empty:
            extra_df["occurred_at"] = pd.to_datetime(extra_df["occurred_at"], errors="coerce")
            extra_df["address_raw"] = extra_df["address_masked"]
        return {
            "corrections": json.loads(row["corrections"] or "{}"),
            "split_pairs": {tuple(p) for p in json.loads(row["split_pairs"] or "[]")},
            "extra_records": extra_df,
        }

    def save_overrides(self, workspace: str, corrections: dict, split_pairs: set, extra_records: pd.DataFrame) -> None:
        if workspace == "local":
            loc = self.read_local()
            merged = (
                pd.concat([loc["records"], extra_records], ignore_index=True)
                if not extra_records.empty
                else loc["records"]
            )
            self.save_local(merged, loc["batches"], loc["regions"], corrections, split_pairs)
            return
        safe = extra_records.copy()
        for c in STORED_RECORD_COLS:
            if c not in safe.columns:
                safe[c] = None
        safe["address_raw"] = safe["address_masked"]
        safe = safe[STORED_RECORD_COLS]
        extra_json = safe.to_json(orient="records", date_format="iso", date_unit="us") if not safe.empty else "[]"
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT OR REPLACE INTO workspace_overrides(workspace, corrections, split_pairs, extra_records, updated_at) VALUES (?, ?, ?, ?, ?)",
                (
                    workspace,
                    json.dumps(corrections, ensure_ascii=False),
                    json.dumps([list(p) for p in sorted(split_pairs)], ensure_ascii=False),
                    extra_json,
                    _now_str(),
                ),
            )

    def reset_workspace(self, workspace: str) -> None:
        with closing(self._connect()) as conn, conn:
            if workspace == "local":
                conn.execute("DELETE FROM local_snapshot WHERE id=1")
            else:
                conn.execute("DELETE FROM workspace_overrides WHERE workspace=?", (workspace,))
            conn.execute("DELETE FROM dispositions WHERE workspace=?", (workspace,))
        self.log_audit(workspace, "重置工作区", f"已重置 {workspace} 工作区状态与处置记录")

    # ---------- 区域字典增补 ----------
    def upsert_region(
        self, county: str, town: str, region_name: str, grid: str, scene_type: str, aliases: list[str]
    ) -> list[dict]:
        loc = self.read_local()
        regions = list(loc["regions"])
        county, town, region_name = clean_free_text(county), clean_free_text(town), clean_free_text(region_name)
        if not (county and town and region_name):
            raise ValueError("区县、乡镇/街道、小区/村均为必填项")
        grid = clean_free_text(grid) or f"{town}网格"
        scene_type = scene_type if scene_type in SCENE_LABEL else "rural"
        clean_aliases = [clean_free_text(a) for a in aliases if clean_free_text(a)]
        key = (county, town, region_name)
        existing = next((r for r in regions if (r["county"], r["town"], r["region_name"]) == key), None)
        if existing:
            existing["grid"] = grid
            existing["scene_type"] = scene_type
            existing["scene_label"] = SCENE_LABEL[scene_type]
            merged_alias = list(dict.fromkeys([*existing.get("aliases", []), *clean_aliases]))
            existing["aliases"] = merged_alias
        else:
            rid = "L" + hashlib.sha256(json.dumps(key, ensure_ascii=False).encode("utf-8")).hexdigest()[:8].upper()
            regions.append(
                {
                    "region_id": rid,
                    "county": county,
                    "town": town,
                    "region_name": region_name,
                    "kind": "村" if scene_type == "rural" else ("老旧小区" if scene_type == "urban_old" else "小区"),
                    "scene_type": scene_type,
                    "scene_label": SCENE_LABEL[scene_type],
                    "grid": grid,
                    "aliases": clean_aliases,
                }
            )
        self.save_local(loc["records"], loc["batches"], regions, loc["corrections"], loc["split_pairs"])
        self.log_audit("local", "更新区域字典", f"登记/更新区域：{county}·{town}·{region_name}（{SCENE_LABEL[scene_type]}）")
        return regions

    # ---------- 预警现场核实与处置闭环 ----------
    def list_dispositions(self, workspace: str) -> dict[str, dict]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT region_id, fault_group, status, assignee, verified_cause, action_note, updated_at FROM dispositions WHERE workspace=?",
                (workspace,),
            ).fetchall()
        return {f"{r['region_id']}||{r['fault_group']}": dict(r) for r in rows}

    def save_disposition(
        self,
        workspace: str,
        region_id: str,
        fault_group: str,
        status: str,
        assignee: str,
        verified_cause: str,
        action_note: str,
    ) -> dict:
        now = _now_str()
        item = {
            "workspace": workspace,
            "region_id": region_id,
            "fault_group": fault_group,
            "status": clean_free_text(status) or "待核实",
            "assignee": clean_free_text(assignee),
            "verified_cause": clean_free_text(verified_cause),
            "action_note": clean_free_text(action_note),
            "updated_at": now,
        }
        with closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO dispositions
                (workspace, region_id, fault_group, status, assignee, verified_cause, action_note, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item["workspace"],
                    item["region_id"],
                    item["fault_group"],
                    item["status"],
                    item["assignee"],
                    item["verified_cause"],
                    item["action_note"],
                    item["updated_at"],
                ),
            )
        self.log_audit(
            workspace,
            "更新预警处置状态",
            f"[{region_id}/{fault_group}] -> {item['status']} | 责任人:{item['assignee'] or '未指派'} | 核实结论:{item['verified_cause'] or '—'}",
        )
        return item

    def append_supplement_records(
        self, workspace: str, items: list[dict], regions: list[dict], batch_label: str = "口述群消息补录"
    ) -> int:
        """把装维群消息/口述拆解出的非系统障碍补录写入对应工作区。"""
        rows = []
        bid = f"SUP-{datetime.now().strftime('%m%d%H%M%S')}"
        for idx, it in enumerate(items, 1):
            addr = clean_free_text(it.get("address") or it.get("region_name") or "")
            ar = extract_region(addr, regions)
            rid = it.get("region_id") or ar.region_id
            r_obj = next((r for r in regions if r["region_id"] == rid), None)
            masked_addr = (
                f"{r_obj['county']}{r_obj['town']}{r_obj['region_name']}"
                + (f" [{ar.splitter_tag}]" if ar.splitter_tag else "")
                if r_obj
                else (ar.masked_address or addr)
            )
            occ = pd.to_datetime(it.get("occurred_at") or datetime.now().strftime("%Y-%m-%d %H:%M"), errors="coerce")
            if pd.isna(occ):
                occ = pd.Timestamp.now()
            rows.append(
                {
                    "record_uid": f"{batch_label}:{bid}:{idx}",
                    "source": batch_label,
                    "batch_id": bid,
                    "raw_row": idx,
                    "source_record_id": f"M{idx:03d}",
                    "handler": clean_free_text(it.get("handler") or "一线装维"),
                    "user_key": None,
                    "user_hash": None,
                    "occurred_at": occ,
                    "channel": "装维口述/群补录",
                    "address_masked": masked_addr,
                    "address_raw": masked_addr,
                    "assigned_region": rid,
                    "rep_15": 0,
                    "rep_30": 0,
                    "stage_raw": clean_free_text(it.get("stage_raw") or "装维群口述补录（未进工单系统）"),
                    "reason_raw": clean_free_text(it.get("reason_raw") or ""),
                    "is_timeout": "否",
                }
            )
        if not rows:
            return 0
        new_df = pd.DataFrame(rows)
        if workspace == "local":
            loc = self.read_local()
            merged = pd.concat([loc["records"], new_df], ignore_index=True) if not loc["records"].empty else new_df
            batches = loc["batches"] + [
                {
                    "批次": bid,
                    "来源": batch_label,
                    "行数": len(new_df),
                    "审计": {"dropped_sensitive_columns": [], "masked_accounts": 0, "masked_addresses": len(new_df)},
                    "导入时间": _now_str(),
                }
            ]
            self.save_local(merged, batches, loc["regions"], loc["corrections"], loc["split_pairs"])
        else:
            ov = self.read_overrides(workspace)
            extra = pd.concat([ov["extra_records"], new_df], ignore_index=True) if not ov["extra_records"].empty else new_df
            self.save_overrides(workspace, ov["corrections"], ov["split_pairs"], extra)
        self.log_audit(workspace, "口述/群消息补录入库", f"批次 {bid} 新增 {len(new_df)} 条非系统障碍记录")
        return len(new_df)
