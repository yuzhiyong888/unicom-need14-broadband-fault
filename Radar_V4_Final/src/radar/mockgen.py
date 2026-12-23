"""模拟数据生成器（100% 合成脱敏数据，严格复刻真实 14 列表头 + 首行统计横幅结构，绝不含任何真实客户隐私）。

生成两份文件：
  1) data/mock/障碍统计日报表_模拟.xlsx
     —— 完全对齐真实表结构（第 1 行合并统计横幅 + 第 2 行 14 列表头：
        序号 | 处理人 | 产品号码 | 故障发生时间 | 受理 | 故障地点 | 联系人 | 联系人电话 | 15 | 30 | 竣工时间 | 阶段汇报 | 故障原因 | 超时）
  2) data/mock/人工补录非系统障碍_模拟.xlsx
     —— 模拟用户直接打电话给装维师傅、未进工单系统的线下台账记录（检验双表合并与漏报补齐！）
  3) data/mock/ground_truth.json —— 埋点隐患与回放量化标准答案
"""
from __future__ import annotations

import json
import random
from datetime import datetime, timedelta
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
import pandas as pd

from .regions_data import COUNTIES, REGIONS

SEED = 20261223
START = datetime(2026, 10, 1)
AS_OF = datetime(2026, 12, 22, 23, 59)
N_BG = 2200

# 严格对齐需求人给出的 6 类常见故障描述 + 真实阶段汇报风格（全部合成文本）
BG_TEMPLATES = [
    # (权重, 阶段汇报列表, 故障原因列表, 内部预期类型)
    (
        0.14,
        ["其他-用户让明天去修", "其他-顺便推荐升千兆", "其他-已上门沟通", ""],
        ["随单营销", "用户需要办理移机不在这个地址住了，并不是故障", "用户不会选电视台"],
        "非故障剔除",
    ),
    (
        0.22,
        ["联系不上用户-", "其他-用户预约下午维修", "其他-皮线断已接好", ""],
        ["户线断", "用户线断", "尾纤断", "入户皮线被树枝刮断"],
        "户线断",
    ),
    (
        0.12,
        ["用户预约明天处理-用户已修复", "其他-主线断了，已修好", "其他-明天下午去整"],
        ["光大", "光猫数据缺失", "一级断", "主干光路故障"],
        "主干光路",
    ),
    (
        0.20,
        ["联系不上用户-用户自行恢复，拒绝上门", "其他-老猫", "其他-用户让下午修"],
        ["路由器故障", "路由器不通电", "用户猫坏了", "用户其他设备问题网络正常"],
        "用户终端",
    ),
    (
        0.14,
        ["其他-用户说他自己的设备问题已恢复", "联系不上用户-已恢复", ""],
        ["用户重启后恢复", "用户自行恢复"],
        "用户自愈",
    ),
    (
        0.18,
        ["联系不上用户-联系不上用户", "用户预约明天处理-", ""],
        ["用户反馈网速慢", "网速慢"],
        "网速慢",
    ),
]

FAKE_HANDLERS_POOL = [
    "陈志强", "林建国", "黄海涛", "周明远", "吴俊杰", "徐国栋",
    "孙浩然", "马振华", "朱文博", "胡伟东", "郭亮", "何平", "高鹏", "罗毅",
]
FAKE_SURNAMES = "赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨"


def _assign_handlers(rng: random.Random) -> dict[str, list[str]]:
    towns = sorted({r["town"] for r in REGIONS})
    out = {}
    idx = 0
    for t in towns:
        out[t] = [
            FAKE_HANDLERS_POOL[idx % len(FAKE_HANDLERS_POOL)],
            FAKE_HANDLERS_POOL[(idx + 1) % len(FAKE_HANDLERS_POOL)],
        ]
        idx += 2
    return out


def _fake_product_no(rng: random.Random) -> str:
    # 合成脱敏账号（非真实号码，带掩码或虚拟前缀）
    return f"037199{rng.randint(100000, 999999)}"


def _fake_address(rng: random.Random, r: dict, splitter: str = "", mode: str = "normal") -> str:
    if mode == "bad":
        return rng.choice(["村东头老槐树旁小卖部", "镇上菜市场后排平房", "老街口往里第三家"])
    c = COUNTIES[r["county"]]
    prefix = f"虚拟省示范市{r['county']}" if rng.random() < 0.8 else r["county"]
    name = r["region_name"]
    if r["aliases"] and rng.random() < 0.18:
        name = rng.choice(r["aliases"])

    sp = splitter or (f"FG{rng.randint(1, 18):02d}分光器0{rng.randint(1, 4)}-0{rng.randint(1, 8)}" if rng.random() < 0.45 else "")
    if r["kind"] == "村":
        landmark = rng.choice(c["villages_Natural"])
        # 复刻真实农村地址格式：区+镇+村+重复村名+地标+FG分光器
        return f"{prefix}{r['town']}{name}{name}{landmark}{sp}"
    if r["kind"] == "安置区":
        return f"{prefix}{r['town']}{ rng.randint(1, 12) }号{name}{rng.randint(1, 16)}号楼{rng.randint(1, 3)}单元{rng.randint(1, 18)}层"
    r1, r2 = rng.sample(c["roads"], 2)
    if rng.random() < 0.5:
        return f"{prefix}{r1}与{r2}交汇处{name}{rng.randint(1, 15)}号楼{rng.randint(1, 2)}单元{rng.randint(101, 1802)}室"
    return f"{prefix}{r['town']}{r1}{rng.randint(1, 99)}号{name}{rng.randint(1, 18)}号楼{rng.randint(1, 3)}单元"


def _region(name: str, county: str) -> dict:
    return next(r for r in REGIONS if r["region_name"] == name and r["county"] == county)


# 埋设 3 处当前 7 天重点预警（均 >= 5 起，严格满足需求人"7天5起"预警标准！）
# + 1 处噪音对照（同村有 6 单，但 3 单是随单营销/路由器问题，真实户线断仅 3 起 -> 只标"关注"，不误报"重点预警"！）
# + 1 处历史已解除隐患（11月中旬，用于历史回放）
HOTSPOTS = [
    {
        "key": "H1",
        "name": "前营村",
        "county": "临港实验区",
        "symptom": "户线断(入户光路)",
        "cause": "外力破坏-无人机作业",
        "splitter": "FG17分光器02-04",
        "story": "【隐患1·无人机作业刮断】7天内7户不同村民相继报修户线断裂（其中5单进系统、2单直接电话找装维师傅记在人工台账），原系统15/30天单户重复列全为0漏检；本系统合并双表后第4天即触发7天5起重点预警！",
        # (12月日期, 来源: S=系统表, M=仅人工补录表, B=两表重复记)
        "events": [(16, "S"), (17, "B"), (18, "M"), (19, "S"), (19, "S"), (21, "M"), (22, "S")],
        "stages": [
            "其他-分光器到户皮线断，已重接",
            "其他-入户线悬空被刮断",
            "村民直接打电话报修，农田旁皮线断",
            "其他-打药无人机作业刮断户线",
            "联系不上用户-现场看户线被植保无人机挂断",
            "村民微信联系师傅，飞防打药挂断引入线",
            "其他-大东广场侧分光器到户线断",
        ],
        "reasons": [
            "户线断",
            "用户线断（疑似无人机打药刮断）",
            "无人机打药刮断入户皮线",
            "户线断，村里农业无人机打药挂断",
            "户线断（植保飞机刮断）",
            "无人机飞防挂断分光器到户线",
            "用户线断",
        ],
        "manual_found_day": 24,  # 无系统靠人工回忆发现日期
    },
    {
        "key": "H2",
        "name": "南岗村",
        "county": "临港实验区",
        "symptom": "户线断(入户光路)",
        "cause": "施工破坏",
        "splitter": "FG04分光器01-03",
        "story": "【隐患2·村内下水道施工破坏】7天内6户不同账号发生户线/尾纤挖断，系统自动聚合识别施工破坏共性，避免后续散单反复派修。",
        "events": [(16, "S"), (17, "S"), (18, "B"), (20, "S"), (21, "M"), (22, "S")],
        "stages": [
            "其他-村口修下水道挖断皮线",
            "用户预约明天处理-施工挂断已接通",
            "其他-下水道施工钩机扯断户线",
            "其他-道路改造施工挖断",
            "村民直接找装维，门口开挖下水道弄断线",
            "其他-施工损坏用户引入线",
        ],
        "reasons": [
            "户线断（村里修下水道施工挖断）",
            "用户线断，下水道施工损坏",
            "户线断（施工钩机挂断）",
            "尾纤断，村道改造施工",
            "修下水道挖断入户线",
            "户线断（施工破坏）",
        ],
        "manual_found_day": 25,
    },
    {
        "key": "H3",
        "name": "翠湖苑",
        "county": "临港实验区",
        "symptom": "主干/配线光路故障",
        "cause": "设备/光路老化",
        "splitter": "FG09分光器03-01",
        "story": "【隐患3·分光器/主干光路劣化】7天内5户相继出现光大(光衰大)、一级断与光猫数据缺失，指向FG09主干分光节点共性隐患。",
        "events": [(17, "S"), (18, "S"), (19, "S"), (21, "S"), (22, "S")],
        "stages": [
            "用户预约明天处理-测光功率偏低",
            "其他-主线光衰大，临时调纤",
            "用户预约明天处理-用户已修复",
            "其他-主线断了，已修好",
            "其他-同一分纤箱多户弱光",
        ],
        "reasons": [
            "光大",
            "光大（分光器端口老化光衰）",
            "光猫数据缺失",
            "一级断",
            "主干光路故障（FG09分光器老化光大）",
        ],
        "manual_found_day": 25,
    },
    {
        "key": "TRAP_NOISE",
        "name": "锦绣荷园",
        "county": "临港实验区",
        "symptom": "混合噪音测试",
        "cause": "测试随单营销与个人路由器不误报",
        "splitter": "FG02分光器01-01",
        "story": "【防误报对照】7天内虽有7张单子，但含2单随单营销、1单移机非故障、1单用户路由器没插电，真实户线断仅3起 -> 仅标'关注(3起)'，绝不误触发'重点预警(5起)'！",
        "events": [(17, "S"), (18, "S"), (18, "S"), (19, "S"), (20, "S"), (21, "S"), (22, "S")],
        "stages": [
            "其他-推荐FTTR",
            "其他-用户搬家移机",
            "联系不上用户-用户自行插好路由器已恢复",
            "其他-已上门接好线",
            "其他-皮线断修复",
            "其他-上门推广礼包",
            "其他-尾纤重做",
        ],
        "reasons": [
            "随单营销",
            "用户需要办理移机不在这个地址住了，并不是故障",
            "路由器不通电",
            "户线断",
            "用户线断",
            "随单营销",
            "尾纤断",
        ],
        "manual_found_day": 0,
    },
    {
        "key": "H0_HIST",
        "name": "蔡庄坡村",
        "county": "青禾县",
        "symptom": "户线断(入户光路)",
        "cause": "自然天气因素",
        "splitter": "一级分光",
        "story": "【历史已闭环案例·11月大风】11月中旬大风导致5户户线刮断，预警触发后窗口滑出自动解除。",
        "month": 11,
        "events": [(12, "S"), (13, "S"), (14, "B"), (15, "S"), (16, "S")],
        "stages": ["其他-大风刮断皮线"] * 5,
        "reasons": ["户线断（大风天气刮断引入线）"] * 5,
        "manual_found_day": 19,
    },
]


def _write_styled_ticket_excel(df: pd.DataFrame, path: Path, banner_text: str):
    """写出带第 1 行绿色统计横幅 + 第 2 行标准 14 列表头的真实格式 Excel。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "障碍统计"

    ncols = len(df.columns)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
    c1 = ws.cell(row=1, column=1, value=banner_text)
    c1.font = Font(name="微软雅黑", size=11, bold=True)
    c1.alignment = Alignment(horizontal="center", vertical="center")
    c1.fill = PatternFill("solid", fgColor="D8E4BC")

    header_fill = PatternFill("solid", fgColor="EBF1DE")
    for j, col in enumerate(df.columns, start=1):
        cell = ws.cell(row=2, column=j, value=col)
        cell.font = Font(name="微软雅黑", size=10, bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.fill = header_fill

    for i, row in enumerate(df.itertuples(index=False), start=3):
        for j, val in enumerate(row, start=1):
            ws.cell(row=i, column=j, value=val)

    wb.save(path)


def generate(out_dir: str | Path = "data/mock", seed: int = SEED) -> dict:
    rng = random.Random(seed)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    handlers = _assign_handlers(rng)
    total_days = (AS_OF.date() - START.date()).days + 1

    occupied: dict[tuple, list[datetime]] = {}
    hot_regions = set()
    sys_rows = []
    man_rows = []

    def add_record(r: dict, t: datetime, src: str, stage: str, reason: str, sp: str = "", acct: str | None = None, bad_addr: bool = False):
        handler = rng.choice(handlers[r["town"]])
        pno = acct or _fake_product_no(rng)
        addr = _fake_address(rng, r, splitter=sp, mode="bad" if bad_addr else "normal")
        fin = t + timedelta(hours=rng.randint(2, 22), minutes=rng.randint(0, 50))
        fake_contact = f"{rng.choice(FAKE_SURNAMES)}某某(合成)"
        fake_phone = f"138****{rng.randint(1000, 9999)}"
        if src in ("S", "B"):
            sys_rows.append(
                {
                    "处理人": handler,
                    "产品号码": pno,
                    "故障发生时间": t.strftime("%Y-%m-%d %H:%M"),
                    "受理": rng.choice(["96480", "10010"]),
                    "故障地点": addr,
                    "联系人": fake_contact,
                    "联系人电话": fake_phone,
                    "15": 0,  # 跨户障碍在传统单户15/30天重复统计中均为 0！
                    "30": 0,
                    "竣工时间": fin.strftime("%Y-%m-%d %H:%M") if fin <= AS_OF else "",
                    "阶段汇报": stage,
                    "故障原因": reason,
                    "超时": "否",
                    "_ts": t,
                }
            )
        if src in ("M", "B"):
            man_rows.append(
                {
                    "日期": t.strftime("%Y-%m-%d"),
                    "处理人": handler,
                    "产品号码": pno if src == "B" and rng.random() < 0.4 else "",  # 线下口头报修常无账号
                    "故障地点": _fake_address(rng, r, splitter=sp),
                    "阶段汇报": "用户直接电话联系装维师傅（未进工单系统）" if src == "M" else stage,
                    "故障原因": reason,
                    "_ts": t,
                }
            )

    # 1) 写入埋点热点场景
    for h in HOTSPOTS:
        r = _region(h["name"], h["county"])
        hot_regions.add(r["region_id"])
        month = h.get("month", 12)
        for idx, (day_num, src) in enumerate(h["events"]):
            t = datetime(2026, month, day_num, rng.randint(8, 19), rng.randint(0, 59))
            add_record(
                r,
                t,
                src,
                h["stages"][idx % len(h["stages"])],
                h["reasons"][idx % len(h["reasons"])],
                sp=h["splitter"],
            )

    # 2) 埋设"同一宽带账号 7 天内反复报修 3 次"陷阱：验证原系统 15=1，且本系统合并为 1 户独立事件不误报区域问题
    r_single = _region("柳河村", "临港实验区")
    hot_regions.add(r_single["region_id"])
    same_acct = "037199888888"
    for idx, d in enumerate([17, 19, 21]):
        t = datetime(2026, 12, d, 10 + idx, 20)
        sys_rows.append(
            {
                "处理人": handlers[r_single["town"]][0],
                "产品号码": same_acct,
                "故障发生时间": t.strftime("%Y-%m-%d %H:%M"),
                "受理": "10010",
                "故障地点": _fake_address(rng, r_single),
                "联系人": "王某某(合成)",
                "联系人电话": "139****0000",
                "15": 1 if idx > 0 else 0,
                "30": 1 if idx > 0 else 0,
                "竣工时间": (t + timedelta(hours=3)).strftime("%Y-%m-%d %H:%M"),
                "阶段汇报": "其他-同一户反复催修皮线接口",
                "故障原因": "户线断",
                "超时": "否",
                "_ts": t,
            }
        )

    # 3) 生成约 2200 条日常背景散单（控制任意 7 天同村同类散单 <= 2 起，保证真实信噪比）
    weights = [x[0] for x in BG_TEMPLATES]
    bg_added = 0
    tries = 0
    while bg_added < N_BG and tries < N_BG * 25:
        tries += 1
        r = rng.choice(REGIONS)
        if r["region_id"] in hot_regions:
            continue
        tpl = rng.choices(BG_TEMPLATES, weights)[0]
        day_offset = rng.randrange(total_days)
        d_base = START + timedelta(days=day_offset)
        t = datetime(d_base.year, d_base.month, d_base.day, rng.randint(7, 20), rng.randint(0, 59))
        if t > AS_OF:
            continue
        key = (r["region_id"], tpl[3])
        if tpl[3] in ("户线断", "主干光路", "网速慢"):
            near = [x for x in occupied.get(key, []) if abs((x - t).days) <= 7]
            if len(near) >= 2:
                continue
            occupied.setdefault(key, []).append(t)

        src = "S" if rng.random() < 0.86 else ("B" if rng.random() < 0.5 else "M")
        bad_addr = rng.random() < 0.012
        add_record(
            r,
            t,
            src,
            rng.choice(tpl[1]),
            rng.choice(tpl[2]),
            bad_addr=bad_addr,
        )
        bg_added += 1

    # 4) 陷阱：跨县同名村（王庄村）缺少县镇前缀 -> 应进入人工复核，不乱合并
    for k in range(4):
        t = datetime(2026, 12, 17 + k, 11, 15)
        sys_rows.append(
            {
                "处理人": "陈志强",
                "产品号码": _fake_product_no(rng),
                "故障发生时间": t.strftime("%Y-%m-%d %H:%M"),
                "受理": "96480",
                "故障地点": f"王庄村村口东侧{k + 1}号",
                "联系人": "李某某(合成)",
                "联系人电话": "137****1111",
                "15": 0,
                "30": 0,
                "竣工时间": (t + timedelta(hours=4)).strftime("%Y-%m-%d %H:%M"),
                "阶段汇报": "其他-已修复",
                "故障原因": "户线断",
                "超时": "否",
                "_ts": t,
            }
        )

    # 排序并赋序号，额外复制 20 条模拟重复导入文件
    sys_rows.sort(key=lambda x: x["_ts"])
    dup_sample = [dict(x) for x in rng.sample(sys_rows[:400], 20)]
    sys_rows.extend(dup_sample)
    sys_rows.sort(key=lambda x: x["_ts"])

    sys_df = pd.DataFrame(sys_rows).drop(columns="_ts")
    sys_df.insert(0, "序号", range(1, len(sys_df) + 1))

    man_rows.sort(key=lambda x: x["_ts"])
    man_df = pd.DataFrame(man_rows).drop(columns="_ts")
    man_df.insert(0, "序号", range(1, len(man_df) + 1))

    unfin = int((sys_df["竣工时间"] == "").sum())
    banner = (
        f"2026-10-01 00:00 至 2026-12-22 18:00 障碍统计：共出障碍{len(sys_df)}件。"
        f"目前尚未回单{unfin}件，超时0件。（合成模拟脱敏样本）"
    )
    sys_path = out_dir / "障碍统计日报表_模拟.xlsx"
    man_path = out_dir / "人工补录非系统障碍_模拟.xlsx"
    _write_styled_ticket_excel(sys_df, sys_path, banner)
    man_df.to_excel(man_path, index=False)

    truth = {
        "as_of": AS_OF.isoformat(),
        "n_system_rows": len(sys_df),
        "n_manual_rows": len(man_df),
        "n_exact_dup": 20,
        "hotspots": [
            {
                "key": h["key"],
                "county": h["county"],
                "region": h["name"],
                "symptom": h["symptom"],
                "cause": h["cause"],
                "splitter": h["splitter"],
                "story": h["story"],
                "total_events": len(h["events"]),
                "system_only_events": sum(1 for _, s in h["events"] if s in ("S", "B")),
                "manual_only_events": sum(1 for _, s in h["events"] if s == "M"),
                "event_dates": [f"2026-{h.get('month', 12):02d}-{d:02d}" for d, _ in h["events"]],
                "manual_found_date": f"2026-{h.get('month', 12):02d}-{h['manual_found_day']:02d}" if h["manual_found_day"] else "",
            }
            for h in HOTSPOTS
        ],
    }
    (out_dir / "ground_truth.json").write_text(json.dumps(truth, ensure_ascii=False, indent=2), encoding="utf-8")
    return truth


if __name__ == "__main__":
    t = generate()
    print("生成完成：", t["n_system_rows"], "条日报表工单 +", t["n_manual_rows"], "条线下补录台账")
    for h in t["hotspots"]:
        print(f"  [{h['key']}] {h['county']}{h['region']} | {h['symptom']} | 共{h['total_events']}起 (仅系统{h['system_only_events']}起)")
