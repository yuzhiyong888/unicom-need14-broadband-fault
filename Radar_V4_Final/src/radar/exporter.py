"""导出《区域性障碍汇总与批量整治清单.xlsx》。"""
from __future__ import annotations

from io import BytesIO
import pandas as pd


def export_summary_excel(summary_df: pd.DataFrame, records_df: pd.DataFrame, settings_dict: dict) -> bytes:
    buf = BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        if not summary_df.empty:
            cols = [c for c in summary_df.columns if c != "region_id"]
            summary_df[cols].to_excel(writer, sheet_name="区域障碍预警汇总表", index=False)
        else:
            pd.DataFrame({"提示": ["当前窗口无记录"]}).to_excel(writer, sheet_name="区域障碍预警汇总表", index=False)

        # 导出触发关注/重点预警区域的关联脱敏证据明细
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
                    "incident_id",
                    "source",
                    "occurred_at",
                    "county",
                    "town",
                    "region_name",
                    "splitter_tag",
                    "address_masked",
                    "user_key",
                    "handler",
                    "rep_15",
                    "rep_30",
                    "stage_raw",
                    "reason_raw",
                    "symptom",
                    "cause",
                    "cls_evidence",
                ]
                if c in ev.columns
            ]
            ev[keep].sort_values(["region_name", "occurred_at"], ascending=[True, False]).to_excel(
                writer, sheet_name="预警关联脱敏工单证据", index=False
            )

        cfg_df = pd.DataFrame([{"参数": k, "当前值": str(v)} for k, v in settings_dict.items()])
        cfg_df.to_excel(writer, sheet_name="预警规则配置快照", index=False)
    return buf.getvalue()
