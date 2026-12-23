"""100% 合成脱敏双表数据生成器（含综合仿真集 + 访谈复现大营村案例）。

严格对齐真实 14 列表头 + 首行统计横幅结构，全部为虚拟地名、虚拟账号、虚拟处理人，绝无任何真实客户数据。
埋点涵盖真实客户调研全部场景：
  - H1 前营村（农村）：7天7起户线断，植保无人机打药扇叶刮断（5单系统+2单师傅线下直联，原15/30天单户检出0）
  - H2 南岗村（农村）：7天6起户线断，村内改造修下水道+拆电杆粗暴施工（5单系统+1单线下直联）
  - H3 翠湖苑（城区老旧小区）：7天5起主干/配线光路故障，小区建成早线路老化导致光衰超标/一级断
  - H4 永和花园（城区老旧小区）：近三期持续上升的网速慢/光衰隐患（用于验证“连续三期上升”趋势捕捉）
  - TRAP_NOISE 清荷苑小区（防误报对照）：7天7张单含2随单营销+1移机+1个人路由器，真实户线断仅3起 -> 仅标关注不误报重点
  - H0_HIST 蔡庄坡村（历史已闭环）：11月大风+大型收割机作业引发5起户线断，窗口滑出后自动解除
"""
from __future__ import annotations

from datetime import datetime, timedelta
from functools import lru_cache
import random

import pandas as pd

from .mapping import apply_mapping, guess_mapping
from .regions_data import COUNTIES, REGIONS

SEED = 20261223
START = datetime(2026, 10, 1)
AS_OF = datetime(2026, 12, 22, 23, 59)
N_BG = 2050

BG_TEMPLATES = [
    (0.14, ["其他-用户让明天去修", "其他-顺便推荐升千兆", "其他-已上门沟通", ""],
     ["随单营销", "用户需要办理移机不在这个地址住了，并不是故障", "用户不会选电视台"]),
    (0.21, ["联系不上用户-", "其他-用户预约下午维修", "其他-皮线断已接好", ""],
     ["户线断", "用户线断", "尾纤断", "入户皮线被树枝刮断"]),
    (0.12, ["用户预约明天处理-用户已修复", "其他-主线断了，已修好", "其他-明天下午去整"],
     ["光大", "光猫数据缺失", "一级断", "主干光路故障"]),
    (0.21, ["联系不上用户-用户自行恢复，拒绝上门", "其他-老猫", "其他-用户让下午修"],
     ["路由器故障", "路由器不通电", "用户猫坏了", "用户其他设备问题网络正常"]),
    (0.14, ["其他-用户说他自己的设备问题已恢复", "联系不上用户-已恢复", ""],
     ["用户重启后恢复", "用户自行恢复"]),
    (0.18, ["联系不上用户-联系不上用户", "用户预约明天处理-", ""],
     ["用户反馈网速慢", "网速慢", "晚上看视频卡顿"]),
]

FAKE_HANDLERS_POOL = [
    "陈志强", "林建国", "黄海涛", "周明远", "吴俊杰", "徐国栋",
    "孙浩然", "马振华", "朱文博", "胡伟东", "郭亮", "何平", "高鹏", "罗毅",
]


def _assign_handlers() -> dict[str, list[str]]:
    towns = sorted({r["town"] for r in REGIONS})
    out = {}
    for idx, t in enumerate(towns):
        out[t] = [
            FAKE_HANDLERS_POOL[(idx * 2) % len(FAKE_HANDLERS_POOL)],
            FAKE_HANDLERS_POOL[(idx * 2 + 1) % len(FAKE_HANDLERS_POOL)],
        ]
    return out


def _fake_account(rng: random.Random) -> str:
    return f"037199{rng.randint(100000, 999999)}"


def _fake_address(rng: random.Random, r: dict, splitter: str = "", bad: bool = False) -> str:
    if bad:
        return rng.choice(["村东头老槐树旁小卖部", "镇上菜市场后排平房", "老街口往里第三家"])
    c = COUNTIES[r["county"]]
    prefix = f"虚拟省示范市{r['county']}" if rng.random() < 0.8 else r["county"]
    name = rng.choice(r["aliases"]) if (r["aliases"] and rng.random() < 0.18) else r["region_name"]
    sp = splitter or (
        f"FG{rng.randint(1, 18):02d}分光器0{rng.randint(1, 4)}-0{rng.randint(1, 8)}" if rng.random() < 0.45 else ""
    )
    if r["kind"] == "村":
        lm = rng.choice(c["villages_Natural"])
        return f"{prefix}{r['town']}{name}{lm}{sp}"
    r1, r2 = rng.sample(c["roads"], 2)
    if rng.random() < 0.55:
        return f"{prefix}{r1}与{r2}交汇处{name}{rng.randint(1, 15)}号楼{rng.randint(1, 3)}单元{rng.randint(101, 1802)}室"
    return f"{prefix}{r['town']}{r1}{rng.randint(1, 99)}号{name}{rng.randint(1, 18)}号楼{rng.randint(1, 2)}单元"


def _find_reg(name: str, county: str) -> dict:
    return next(r for r in REGIONS if r["region_name"] == name and r["county"] == county)


@lru_cache(maxsize=1)
def build_demo_dataset() -> tuple[pd.DataFrame, list[dict], dict]:
    rng = random.Random(SEED)
    handlers_map = _assign_handlers()
    sys_rows = []
    man_rows = []
    span_sec = int((AS_OF - START).total_seconds())
    weights = [t[0] for t in BG_TEMPLATES]

    # 1) 背景日常工单
    for _ in range(N_BG):
        r = rng.choice(REGIONS)
        dt = START + timedelta(seconds=rng.randint(0, span_sec))
        # 避开埋点重点片区近7天背景噪音干扰
        if r["region_name"] in {"前营村", "南岗村", "翠湖苑", "清荷苑小区"} and dt >= datetime(2026, 12, 15):
            dt = START + timedelta(seconds=rng.randint(0, int((datetime(2026, 12, 13) - START).total_seconds())))
        tpl = rng.choices(BG_TEMPLATES, weights=weights, k=1)[0]
        stage = rng.choice(tpl[1])
        reason = rng.choice(tpl[2])
        handler = rng.choice(handlers_map[r["town"]])
        bad_addr = rng.random() < 0.035
        # 制造少量跨县同名村缺辖区冲突
        if not bad_addr and r["region_name"] == "王庄村" and rng.random() < 0.25:
            addr = "王庄村村口东侧"
        else:
            addr = _fake_address(rng, r, bad=bad_addr)
        is_manual = rng.random() < 0.13
        if is_manual:
            man_rows.append(
                {
                    "序号": len(man_rows) + 1,
                    "日期": dt.strftime("%Y-%m-%d"),
                    "处理人": handler,
                    "产品号码": None,
                    "故障地点": addr,
                    "阶段汇报": "用户直接电话联系装维师傅（未进工单系统）",
                    "故障原因": reason,
                }
            )
        else:
            unclosed = dt >= datetime(2026, 12, 21) and rng.random() < 0.08
            hours_take = rng.randint(2, 28)
            fin = None if unclosed else (dt + timedelta(hours=hours_take))
            is_to = "是" if (not unclosed and hours_take > 24) else "否"
            sys_rows.append(
                {
                    "序号": len(sys_rows) + 1,
                    "处理人": handler,
                    "产品号码": _fake_account(rng),
                    "故障发生时间": dt.strftime("%Y-%m-%d %H:%M"),
                    "受理": rng.choice(["10010", "96480", "装维APP"]),
                    "故障地点": addr,
                    "联系人": "合成用户",
                    "联系人电话": f"138****{rng.randint(1000, 9999)}",
                    "15": 1 if rng.random() < 0.06 else 0,
                    "30": 1 if rng.random() < 0.09 else 0,
                    "竣工时间": fin.strftime("%Y-%m-%d %H:%M") if fin else None,
                    "阶段汇报": stage,
                    "故障原因": reason,
                    "超时": is_to,
                }
            )

    def add_sys(r, dt_str, acct, sp, stage, reason, handler=None):
        h = handler or handlers_map[r["town"]][0]
        dt = datetime.strptime(dt_str, "%Y-%m-%d %H:%M")
        sys_rows.append(
            {
                "序号": len(sys_rows) + 1,
                "处理人": h,
                "产品号码": acct,
                "故障发生时间": dt_str,
                "受理": "10010",
                "故障地点": _fake_address(rng, r, splitter=sp),
                "联系人": "合成用户",
                "联系人电话": f"139****{rng.randint(1000, 9999)}",
                "15": 0,
                "30": 0,
                "竣工时间": (dt + timedelta(hours=4)).strftime("%Y-%m-%d %H:%M"),
                "阶段汇报": stage,
                "故障原因": reason,
                "超时": "否",
            }
        )

    def add_man(r, day_str, sp, stage, reason, handler=None):
        h = handler or handlers_map[r["town"]][1]
        man_rows.append(
            {
                "序号": len(man_rows) + 1,
                "日期": day_str,
                "处理人": h,
                "产品号码": None,
                "故障地点": f"{r['county']}{r['town']}{r['region_name']}村口 {sp}".strip(),
                "阶段汇报": stage,
                "故障原因": reason,
            }
        )

    # 2) H1 前营村（农村 · 植保无人机打药扇叶刮断户线：5系统 + 2线下直联 + 1跨表同日疑似重复）
    r_h1 = _find_reg("前营村", "临港示范区")
    h1_sys = [
        ("2026-12-16 18:35", "037199103351", "其他-分光器到户皮线断，已重接", "户线断"),
        ("2026-12-17 19:21", "037199107526", "其他-入户线悬空被刮断", "用户线断（疑似无人机打药刮断）"),
        ("2026-12-19 14:51", "037199103502", "其他-打药无人机扇叶刮断户线", "户线断，村里农业无人机打药挂断"),
        ("2026-12-19 17:38", "037199109456", "联系不上用户-现场看户线被植保机刮断", "户线断（植保无人机刮断）"),
        ("2026-12-22 09:44", "037199107309", "其他-东广场侧分光器到户线断", "用户线断"),
    ]
    for dt_s, acct, stg, rsn in h1_sys:
        add_sys(r_h1, dt_s, acct, "FG17分光器02-04", stg, rsn)
    # 1 条跨表同日疑似重复（验证去重归并：8条记录 -> 7起独立事件）
    add_man(r_h1, "2026-12-17", "FG17分光器02-04", "入户线悬空被刮断", "用户线断（疑似无人机打药刮断）", handler=handlers_map[r_h1["town"]][0])
    # 2 条明确线下直联未进系统单
    add_man(r_h1, "2026-12-18", "FG17分光器02-04", "用户直接电话联系装维师傅（未进工单系统）", "无人机打药刮断入户皮线")
    add_man(r_h1, "2026-12-21", "FG17分光器02-04", "用户直接电话联系装维师傅（未进工单系统）", "无人机飞防扇叶挂断分光器到户线")

    # 3) H2 南岗村（农村 · 村内改造修下水道 + 拆电杆粗暴施工：5系统 + 1线下直联）
    r_h2 = _find_reg("南岗村", "临港示范区")
    h2_sys = [
        ("2026-12-16 10:12", "037199201101", "其他-村内改造修下水道钩机挖断", "户线断，修下水道施工挖断"),
        ("2026-12-17 15:40", "037199201102", "其他-拆电杆扯断多户皮线", "村内拆电杆粗暴施工拉断用户线"),
        ("2026-12-18 11:05", "037199201103", "其他-管网开槽损坏入户线", "户线断（修下水道施工破坏）"),
        ("2026-12-20 16:22", "037199201104", "其他-拔电线杆导致架空线断裂", "拆电杆施工拉断尾纤"),
        ("2026-12-22 08:50", "037199201105", "其他-施工方粗暴作业碰断引入线", "户线断，村改施工损坏"),
    ]
    for dt_s, acct, stg, rsn in h2_sys:
        add_sys(r_h2, dt_s, acct, "FG04分光器01-03", stg, rsn)
    add_man(r_h2, "2026-12-21", "FG04分光器01-03", "用户直接电话联系装维师傅（未进工单系统）", "村里修下水道挖掘机刨断户线")

    # 4) H3 翠湖苑（城区老旧小区 · 线路老化导致主干光路/光衰异常：5系统）
    r_h3 = _find_reg("翠湖苑", "临港示范区")
    h3_sys = [
        ("2026-12-17 09:30", "037199301201", "其他-老旧小区光缆老化光衰-29dBm", "光大，老旧小区主干光路老化"),
        ("2026-12-18 19:45", "037199301202", "其他-分光器尾纤氧化衰耗大", "主干光路故障，线路老化光衰超标"),
        ("2026-12-19 20:15", "037199301203", "其他-一级断，接头盒年久老化", "一级断，老旧小区光缆老化"),
        ("2026-12-21 18:20", "037199301204", "其他-多户光功率偏低", "光大，配线光缆老化"),
        ("2026-12-22 10:10", "037199301205", "其他-光猫数据缺失且弱光", "主干光路故障（设备/光路老化）"),
    ]
    for dt_s, acct, stg, rsn in h3_sys:
        add_sys(r_h3, dt_s, acct, "FG09分光器03-01", stg, rsn)

    # 5) H4 永和花园（城区老旧小区 · 连续三期上升：前两期1 -> 上期2 -> 本期4 关注）
    r_h4 = _find_reg("永和花园", "临港示范区")
    for idx, dt_s in enumerate([
        "2026-12-04 20:10",
        "2026-12-10 21:05", "2026-12-13 19:50",
        "2026-12-17 20:40", "2026-12-19 21:15", "2026-12-20 20:20", "2026-12-22 19:35",
    ]):
        add_sys(r_h4, dt_s, f"03719940130{idx}", "FG11分光器02-02", "其他-晚高峰光衰波动网速慢", "老旧小区线路老化，网速慢卡顿")

    # 6) TRAP_NOISE 清荷苑小区（防误报对照：7天7单，仅3起真实户线断 -> 标关注，绝不误报重点）
    r_trap = _find_reg("清荷苑小区", "临港示范区")
    trap_cases = [
        ("2026-12-17 10:00", "037199501401", "其他-顺便升级千兆", "随单营销"),
        ("2026-12-18 11:20", "037199501402", "其他-用户搬家", "办理移机，并不是故障"),
        ("2026-12-18 15:00", "037199501403", "其他-上门推宽带升级", "随单营销"),
        ("2026-12-19 16:30", "037199501404", "其他-自备无线路由故障", "用户路由器不通电"),
        ("2026-12-20 09:40", "037199501405", "其他-皮线断裂已熔接", "户线断"),
        ("2026-12-21 14:15", "037199501406", "其他-尾纤折断", "尾纤断"),
        ("2026-12-22 11:05", "037199501407", "其他-入户皮线损坏", "用户线断"),
    ]
    for dt_s, acct, stg, rsn in trap_cases:
        add_sys(r_trap, dt_s, acct, "FG02分光器01-01", stg, rsn)

    # 7) H0_HIST 蔡庄坡村（11月历史案例：大型收割机作业 + 大风挂断5起，已滑出窗口闭环）
    r_hist = _find_reg("蔡庄坡村", "青禾县")
    for idx, dt_s in enumerate([
        "2026-11-12 09:20", "2026-11-13 10:40", "2026-11-14 14:15", "2026-11-15 16:00", "2026-11-16 11:30"
    ]):
        add_sys(r_hist, dt_s, f"03719960150{idx}", "一级分光", "其他-村口收割机经过挂断架空线", "户线断，大型收割机作业挂断线路")

    df_s = pd.DataFrame(sys_rows)
    df_m = pd.DataFrame(man_rows)
    std_s, _, aud_s = apply_mapping(df_s, guess_mapping(list(df_s.columns)), "障碍统计表", "DEMO-SYS-01")
    std_m, _, aud_m = apply_mapping(df_m, guess_mapping(list(df_m.columns)), "人工补录台账", "DEMO-MAN-01")

    batches = [
        {
            "批次": "DEMO-SYS-01",
            "来源": "内网管厅障碍统计日报(合成模拟)",
            "行数": int(len(std_s)),
            "首行横幅": f"2026-10-01 至 2026-12-22 障碍统计：共出障碍{len(std_s)}件（合成模拟样本）",
            "审计": aud_s,
            "导入时间": "2026-12-22 18:00",
        },
        {
            "批次": "DEMO-MAN-01",
            "来源": "装维人工补录非系统台账(合成模拟)",
            "行数": int(len(std_m)),
            "首行横幅": "一线师傅微信/电话直联补录台账",
            "审计": aud_m,
            "导入时间": "2026-12-22 18:05",
        },
    ]

    truth = {
        "as_of": "2026-12-22T23:59:00",
        "hotspots": [
            {
                "key": "H1",
                "county": "临港示范区",
                "region": "前营村",
                "symptom": "户线断(入户光路)",
                "cause": "外力破坏-无人机作业",
                "total_events": 7,
                "manual_only_events": 2,
                "event_dates": ["2026-12-16", "2026-12-17", "2026-12-18", "2026-12-19", "2026-12-19", "2026-12-21", "2026-12-22"],
                "manual_found_date": "2026-12-24",
                "story": "农村植保无人机扇叶刮断户线：7天7起（含2起未进系统直联单），原单户15/30天统计漏检，本系统第4天即触发重点预警。",
            },
            {
                "key": "H2",
                "county": "临港示范区",
                "region": "南岗村",
                "symptom": "户线断(入户光路)",
                "cause": "施工破坏-村改/拆杆/管网",
                "total_events": 6,
                "manual_only_events": 1,
                "event_dates": ["2026-12-16", "2026-12-17", "2026-12-18", "2026-12-20", "2026-12-21", "2026-12-22"],
                "manual_found_date": "2026-12-25",
                "story": "村内改造修下水道+粗暴拆电杆引发多户断线，提前聚合预警避免装维反复单点奔波。",
            },
            {
                "key": "H3",
                "county": "临港示范区",
                "region": "翠湖苑",
                "symptom": "主干/配线光路故障",
                "cause": "设备/光路老化",
                "total_events": 5,
                "manual_only_events": 0,
                "event_dates": ["2026-12-17", "2026-12-18", "2026-12-19", "2026-12-21", "2026-12-22"],
                "manual_found_date": "2026-12-25",
                "story": "城区老旧小区光缆及分光节点老化导致光衰超标/一级断，辅助提前发现老化隐患。",
            },
            {
                "key": "H0_HIST",
                "county": "青禾县",
                "region": "蔡庄坡村",
                "symptom": "户线断(入户光路)",
                "cause": "外力破坏-农机/车辆挂断",
                "total_events": 5,
                "manual_only_events": 0,
                "event_dates": ["2026-11-12", "2026-11-13", "2026-11-14", "2026-11-15", "2026-11-16"],
                "manual_found_date": "2026-11-19",
                "story": "11月大型收割机作业挂断架空线历史案例，触发预警后随窗口滑出自动解除闭环。",
            },
        ],
    }

    return pd.concat([std_s, std_m], ignore_index=True), batches, truth


@lru_cache(maxsize=1)
def build_daying_case() -> tuple[pd.DataFrame, list[dict], list[dict], dict]:
    """独立访谈场景复现：大营村 7天7起（5单系统 + 2单师傅线下直联）。"""
    daying_region = {
        "region_id": "CASE_DY01",
        "county": "示例区",
        "town": "示例乡",
        "region_name": "大营村",
        "kind": "村",
        "scene_type": "rural",
        "scene_label": "乡镇/农村",
        "grid": "示例乡网格",
        "aliases": ["大营新村", "大营"],
    }
    notes = [
        ("2026-12-16 10:30", "037188000001", "障碍统计表", "现场检修", "农田打药无人机低空作业刮断入户皮线", "张师傅"),
        ("2026-12-17 11:30", "037188000002", "障碍统计表", "现场检修", "植保无人机扇叶碰断分光器到用户线", "张师傅"),
        ("2026-12-18 12:30", "037188000003", "障碍统计表", "现场检修", "无人机打药刮断皮线，户线断", "李师傅"),
        ("2026-12-19 13:30", "037188000004", "障碍统计表", "现场检修", "打药无人机刮断引入线", "张师傅"),
        ("2026-12-19 15:20", "037188000005", "障碍统计表", "现场检修", "村里修下水道施工碰断户线", "李师傅"),
        ("2026-12-21 15:30", None, "人工补录台账", "未进工单系统", "飞防队喷洒农药，架空入户线受损", "张师傅"),
        ("2026-12-22 16:30", None, "人工补录台账", "未进工单系统", "村内拆电杆作业拉断用户线", "李师傅"),
    ]
    sys_rows, man_rows = [], []
    for idx, (dt, acct, src, stg, rsn, h) in enumerate(notes, 1):
        row = {
            "序号": idx,
            "处理人": h,
            "产品号码": acct,
            "故障发生时间": dt,
            "故障地点": "示例区示例乡示范路交叉口大营村 FG17",
            "15": 0,
            "30": 0,
            "阶段汇报": stg,
            "故障原因": rsn,
        }
        if src == "障碍统计表":
            sys_rows.append(row)
        else:
            man_rows.append(row)

    df_s = pd.DataFrame(sys_rows)
    df_m = pd.DataFrame(man_rows)
    std_s, _, aud_s = apply_mapping(df_s, guess_mapping(list(df_s.columns)), "障碍统计表", "CASE-SYS-01")
    std_m, _, aud_m = apply_mapping(df_m, guess_mapping(list(df_m.columns)), "人工补录台账", "CASE-MAN-01")
    batches = [
        {"批次": "CASE-SYS-01", "来源": "访谈复现·系统工单", "行数": len(std_s), "审计": aud_s, "导入时间": "2026-12-22 17:00"},
        {"批次": "CASE-MAN-01", "来源": "访谈复现·人工台账", "行数": len(std_m), "审计": aud_m, "导入时间": "2026-12-22 17:05"},
    ]
    truth = {
        "as_of": "2026-12-22T23:59:00",
        "hotspots": [
            {
                "key": "CASE_DY",
                "county": "示例区",
                "region": "大营村",
                "symptom": "户线断(入户光路)",
                "cause": "外力破坏-无人机作业",
                "total_events": 7,
                "manual_only_events": 2,
                "event_dates": ["2026-12-16", "2026-12-17", "2026-12-18", "2026-12-19", "2026-12-19", "2026-12-21", "2026-12-22"],
                "manual_found_date": "2026-12-24",
                "story": "严格复现客户访谈中的大营村案例：不同用户隔日连续断线，叠加线下未进系统直联单。",
            }
        ],
    }
    return pd.concat([std_s, std_m], ignore_index=True), batches, [daying_region], truth
