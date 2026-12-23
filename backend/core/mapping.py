"""Excel / CSV 智能读取、字段映射与强制脱敏护栏。

核心修复：强制 dtype=str 全文本读取，彻底防止纯数字宽带账号丢失前导零或出现 .0 小数后缀。
原生适配真实 14 列表头 + 第 1 行合并统计横幅。
"""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import BinaryIO

import pandas as pd

from .address import clean_free_text, mask_account, mask_address

STD_FIELDS = {
    "source_record_id": "序号/原记录号",
    "handler": "处理人",
    "user_key": "产品号码(宽带账号)",
    "occurred_at": "故障发生时间(报修时间)",
    "channel": "受理渠道",
    "address_raw": "故障地点",
    "rep_15": "原系统15天单户重复标记",
    "rep_30": "原系统30天单户重复标记",
    "finished_at": "竣工时间",
    "stage_raw": "阶段汇报",
    "reason_raw": "故障原因",
    "is_timeout": "超时",
}
REQUIRED = ["occurred_at", "address_raw"]

SENSITIVE_DROP_KEYWORDS = ["联系人", "电话", "手机", "姓名", "户主", "身份证"]

SYNONYMS = {
    "source_record_id": ["序号", "工单编号", "工单号", "单号", "记录编号"],
    "handler": ["处理人", "处理人员", "维修人员", "装维人员", "责任人"],
    "user_key": ["产品号码", "宽带账号", "宽带账号(脱敏)", "用户账号", "业务号码", "账号"],
    "occurred_at": ["故障发生时间", "报修时间", "受理时间", "发生时间", "派单时间", "日期", "时间"],
    "channel": ["受理", "受理渠道", "来源渠道"],
    "address_raw": ["故障地点", "装机地址", "障碍地址", "地址", "用户地址", "详细地址"],
    "rep_15": ["15", "15天重复", "15天"],
    "rep_30": ["30", "30天重复", "30天"],
    "finished_at": ["竣工时间", "回单时间", "修复时间"],
    "stage_raw": ["阶段汇报", "处理进展", "故障现象", "报障描述"],
    "reason_raw": ["故障原因", "障碍原因（询问记录）", "障碍原因", "原因", "备注"],
    "is_timeout": ["超时", "是否超时"],
}


def _clean_col_name(c, idx: int) -> str:
    if pd.isna(c):
        return f"未命名_{idx}"
    s = str(c).strip()
    if s.endswith(".0") and s[:-2].isdigit():
        return s[:-2]
    return s or f"未命名_{idx}"


def read_tabular_smart(file_or_path: str | Path | BinaryIO, filename: str = "") -> tuple[pd.DataFrame, str]:
    """智能全文本读取 Excel 或 CSV，自动跳过首行统计横幅。"""
    name_low = (filename or (str(file_or_path) if isinstance(file_or_path, (str, Path)) else "")).lower()
    if name_low.endswith(".csv"):
        data_bytes = Path(file_or_path).read_bytes() if isinstance(file_or_path, (str, Path)) else file_or_path.read()
        raw = None
        for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
            try:
                raw = pd.read_csv(BytesIO(data_bytes), header=None, dtype=str, encoding=enc)
                break
            except Exception:
                continue
        if raw is None:
            raise ValueError("CSV 编码无法识别，请另存为 UTF-8 或 Excel 后重试。")
    else:
        raw = pd.read_excel(file_or_path, header=None, dtype=str)

    if raw.empty:
        return pd.DataFrame(), ""

    first_vals = [str(v).strip() for v in raw.iloc[0].tolist() if pd.notna(v) and str(v).strip() != ""]
    banner = ""
    if len(raw) >= 2 and (len(first_vals) <= 2 or any("障碍统计" in v or "共出障碍" in v for v in first_vals)):
        banner = first_vals[0] if first_vals else ""
        headers = [_clean_col_name(c, i) for i, c in enumerate(raw.iloc[1].tolist())]
        df = raw.iloc[2:].copy()
        df.columns = headers
        return df.dropna(how="all").reset_index(drop=True), banner

    headers = [_clean_col_name(c, i) for i, c in enumerate(raw.iloc[0].tolist())]
    df = raw.iloc[1:].copy()
    df.columns = headers
    return df.dropna(how="all").reset_index(drop=True), banner


def guess_mapping(columns: list[str]) -> dict[str, str | None]:
    str_cols = [str(c).strip() for c in columns]
    mapping: dict[str, str | None] = {}
    used: set[str] = set()
    for std, syns in SYNONYMS.items():
        mapping[std] = None
        for s in syns:
            if s in str_cols and s not in used:
                mapping[std] = s
                break
        if mapping[std] is None and std not in ("rep_15", "rep_30"):
            for s in syns:
                if len(s) < 2:
                    continue
                hit = next(
                    (
                        c
                        for c in str_cols
                        if s in c
                        and c not in used
                        and not any(sk in c for sk in SENSITIVE_DROP_KEYWORDS)
                    ),
                    None,
                )
                if hit:
                    mapping[std] = hit
                    break
        if mapping[std]:
            used.add(mapping[std])
    return mapping


def apply_mapping(
    df: pd.DataFrame, mapping: dict[str, str | None], source: str, batch_id: str
) -> tuple[pd.DataFrame, list[str], dict]:
    """执行字段映射 + 敏感列阻断 + 账号哈希脱敏 + 门牌脱敏。"""
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    errors: list[str] = []
    for f in REQUIRED:
        if not mapping.get(f) or mapping[f] not in df.columns:
            errors.append(f"缺少必需字段映射：{STD_FIELDS[f]}")
    if any(c and any(sk in str(c) for sk in SENSITIVE_DROP_KEYWORDS) for c in mapping.values()):
        errors.append("安全护栏阻断：禁止映射联系人/电话/身份证等敏感列")
    if errors:
        return pd.DataFrame(), errors, {}

    dropped_sensitive = [c for c in df.columns if any(sk in c for sk in SENSITIVE_DROP_KEYWORDS)]

    out = pd.DataFrame(index=df.index)
    for std in STD_FIELDS:
        col = mapping.get(std)
        out[std] = df[col] if (col and col in df.columns) else None

    out["source"] = source
    out["batch_id"] = batch_id
    out["raw_row"] = df.index + 2

    out["occurred_at"] = pd.to_datetime(out["occurred_at"], errors="coerce")
    out["finished_at"] = pd.to_datetime(out["finished_at"], errors="coerce")
    bad = int(out["occurred_at"].isna().sum())
    if bad:
        errors.append(f"{bad} 行报修时间无法解析，已标记待复核")

    raw_addr = out["address_raw"].astype("string").str.strip()
    out["address_masked"] = [mask_address(a) if pd.notna(a) else "" for a in raw_addr]
    out["address_raw"] = raw_addr.replace({"": pd.NA, "nan": pd.NA, "None": pd.NA})

    acct_pairs = [mask_account(u) for u in out["user_key"]]
    out["user_key"] = [p[0] for p in acct_pairs]
    out["user_hash"] = [p[1] for p in acct_pairs]

    for col_int in ("rep_15", "rep_30"):
        out[col_int] = pd.to_numeric(out[col_int], errors="coerce").fillna(0).astype(int)

    for c in ["handler", "channel", "stage_raw", "reason_raw", "is_timeout", "source_record_id"]:
        out[c] = [clean_free_text(v) or None for v in out[c]]

    out["is_unclosed"] = out["finished_at"].isna()
    dur_hours = (out["finished_at"] - out["occurred_at"]).dt.total_seconds() / 3600.0
    out["repair_hours"] = dur_hours.where((dur_hours >= 0) & (dur_hours <= 720), None)

    audit = {
        "total_rows": int(len(out)),
        "dropped_sensitive_columns": dropped_sensitive,
        "masked_accounts": int(out["user_key"].notna().sum()),
        "masked_addresses": int(out["address_raw"].notna().sum()),
        "unclosed_count": int(out["is_unclosed"].sum()),
        "repeat_fields_present": bool(mapping.get("rep_15") and mapping.get("rep_30")),
    }
    return out.reset_index(drop=True), errors, audit
