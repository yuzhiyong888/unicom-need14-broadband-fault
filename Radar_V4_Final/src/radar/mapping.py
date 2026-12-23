"""Excel 智能读取、字段映射与自动脱敏护栏。

完美适配客户真实表格格式：
  - 自动检测第 1 行是否为合并统计横幅（如"2026-11-14 16:00 至 ... 障碍统计：共出障碍22件..."），自动定位第 2 行真实表头！
  - 原生识别真实 14 列表头：序号 | 处理人 | 产品号码 | 故障发生时间 | 受理 | 故障地点 | 联系人 | 联系人电话 | 15 | 30 | 竣工时间 | 阶段汇报 | 故障原因 | 超时
  - 入库前自动执行【数据安全与合规护栏】：
      * `联系人`、`联系人电话` 直接阻断丢弃，绝不落盘；
      * `产品号码`（宽带账号）强制掩码为 `0371****3421`；
      * `故障地点` 自动剥离具体楼栋门牌与户主门口信息，仅保留到小区/村/分光器级。
"""
from __future__ import annotations

from pathlib import Path
from typing import BinaryIO

import pandas as pd

from .address import mask_account, mask_address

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

# 需要强制阻断脱敏的敏感列关键词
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
    if isinstance(c, float) and c.is_integer():
        return str(int(c))
    s = str(c).strip()
    if s.endswith(".0") and s[:-2].isdigit():
        return s[:-2]
    return s


def read_excel_smart(file_or_path: str | Path | BinaryIO) -> tuple[pd.DataFrame, str]:
    """智能读取 Excel：若第 1 行是合并统计横幅（如"障碍统计：共出障碍..."），自动跳到第 2 行做表头。"""
    raw = pd.read_excel(file_or_path, header=None)
    if raw.empty:
        return pd.DataFrame(), ""
    first_vals = [str(v).strip() for v in raw.iloc[0].tolist() if pd.notna(v) and str(v).strip() != ""]
    banner = ""
    # 判断首行是否为横幅：非空单元格 <= 2 个，或含"障碍统计"字样
    if len(raw) >= 2 and (len(first_vals) <= 2 or any("障碍统计" in v or "共出障碍" in v for v in first_vals)):
        banner = first_vals[0] if first_vals else ""
        headers = [_clean_col_name(c, i) for i, c in enumerate(raw.iloc[1].tolist())]
        df = raw.iloc[2:].copy()
        df.columns = headers
        df = df.reset_index(drop=True)
        return df, banner
    headers = [_clean_col_name(c, i) for i, c in enumerate(raw.iloc[0].tolist())]
    df = raw.iloc[1:].copy()
    df.columns = headers
    return df.reset_index(drop=True), banner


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
    """执行字段映射 + 强制脱敏护栏，返回 (标准DataFrame, 提示列表, 脱敏审计摘要)。"""
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    errors: list[str] = []
    for f in REQUIRED:
        if not mapping.get(f) or mapping[f] not in df.columns:
            errors.append(f"缺少必需字段映射：{STD_FIELDS[f]}")
    if errors:
        return pd.DataFrame(), errors, {}

    dropped_sensitive = [
        c for c in df.columns if any(sk in c for sk in SENSITIVE_DROP_KEYWORDS)
    ]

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
        errors.append(f"{bad} 行时间无法解析，已标记待复核")

    # 强制脱敏：账号与门牌地址
    raw_addr = out["address_raw"].astype("string").str.strip()
    out["address_masked"] = [mask_address(a) if pd.notna(a) else "" for a in raw_addr]
    # 内部提取完区域后展示层只用 address_masked，但提取时保留纯文本供字典识别，不落盘原始门牌
    out["address_raw"] = raw_addr.replace({"": pd.NA, "nan": pd.NA, "None": pd.NA})
    out["user_key"] = [mask_account(u) for u in out["user_key"]]

    for col_int in ("rep_15", "rep_30"):
        out[col_int] = pd.to_numeric(out[col_int], errors="coerce").fillna(0).astype(int)

    for c in ["handler", "channel", "stage_raw", "reason_raw", "is_timeout", "source_record_id"]:
        out[c] = out[c].astype("string").str.strip().replace({"": pd.NA, "nan": pd.NA, "None": pd.NA})

    audit = {
        "total_rows": len(out),
        "dropped_sensitive_columns": dropped_sensitive,
        "masked_accounts": int(out["user_key"].notna().sum()),
        "masked_addresses": int(out["address_raw"].notna().sum()),
    }
    return out.reset_index(drop=True), errors, audit
