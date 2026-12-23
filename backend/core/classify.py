"""障碍描述与阶段汇报标准归类（对齐客户确认的 6 类真实口径 + 农村施工/电杆/农机/无人机 & 城区老化全词库）。"""
from __future__ import annotations

from dataclasses import dataclass, field

# 1. 非网络故障剔除（随单营销/移机/不会选电视等，绝不计入区域预警）
EXCLUDE_RULES = [
    "随单营销",
    "办理移机",
    "移机",
    "并不是故障",
    "不是故障",
    "不是上不了网",
    "不会选电视台",
    "不会调电视",
    "选电视台",
    "监控线断",
]

# 2. 标准障碍大类
CATEGORY_RULES: dict[str, list[str]] = {
    "主干/配线光路故障": [
        "主干",
        "主线断",
        "一级断",
        "光路故障",
        "配线光缆",
        "分光器故障",
        "分光器坏",
        "光猫数据缺失",
        "数据缺失",
        "光大",
        "光衰",
        "弱光",
        "光功率",
        "衰耗",
        "光缆老化",
        "线路老化",
    ],
    "户线断(入户光路)": [
        "户线断",
        "用户线断",
        "尾纤断",
        "入户线",
        "皮线",
        "引入线",
        "到户线",
        "分光器到",
        "刮断",
        "挖断",
        "扯断",
        "刨断",
        "挂断",
        "线路断裂",
        "线断了",
        "网线断",
        "LOS红灯",
        "红灯",
        "无光",
    ],
    "用户路由器/终端问题": [
        "路由器故障",
        "路由器不通电",
        "路由器坏",
        "路由器",
        "自己的设备问题",
        "自己设备",
        "其他设备问题",
        "用户猫坏",
        "猫坏了",
        "老猫",
        "光猫坏",
        "电源坏",
        "适配器",
        "机顶盒坏",
    ],
    "用户重启/自愈恢复": [
        "重启后恢复",
        "用户自行恢复",
        "自行恢复",
        "自愈",
        "网络正常",
        "拒绝上门",
    ],
    "网速慢/感知质差": [
        "网速慢",
        "反馈网速慢",
        "很卡",
        "卡顿",
        "掉线",
        "时断时续",
        "不稳定",
        "延迟高",
        "丢包",
    ],
}

# 纳入区域共性预警统计的外线/网络侧类别
REGIONAL_CANDIDATE_CATEGORIES = {
    "户线断(入户光路)",
    "主干/配线光路故障",
    "网速慢/感知质差",
}

LOCATION_MAP = {
    "主干/配线光路故障": "主干/分光器侧",
    "户线断(入户光路)": "分光器至用户段",
    "网速慢/感知质差": "片区链路/质差",
    "用户路由器/终端问题": "用户户内终端",
    "用户重启/自愈恢复": "用户户内/自愈",
    "非故障单(已剔除)": "非故障业务",
}

# 3. 疑似外因/根因线索词库（严格按现场调研补充：拆电杆/下水道/收割机/无人机扇叶/老旧小区老化）
CAUSE_RULES = {
    "外力破坏-无人机作业": ["无人机", "打药", "植保", "飞防", "扇叶", "桨叶", "农药", "喷药"],
    "施工破坏-村改/拆杆/管网": [
        "施工", "挖断", "刨断", "下水道", "修路", "村内改造", "村改", "改造",
        "拆电杆", "电线杆", "拔电杆", "电杆", "拆迁", "铺管", "管网", "钩机", "挖掘机", "粗暴施工",
    ],
    "外力破坏-农机/车辆挂断": ["收割机", "大型收割", "农机", "拖拉机", "车刮", "车挂", "货车", "大车", "树枝"],
    "设备/光路老化": ["老化", "年久", "老旧小区", "老旧", "生锈", "腐蚀", "氧化", "光大", "光衰", "衰耗"],
    "局端/数据异常": ["光猫数据缺失", "数据缺失", "板卡", "OLT"],
    "自然天气因素": ["大风", "暴雨", "雷击", "鼠咬", "老鼠", "冰冻"],
    "用户侧设备/操作": ["路由器", "自己的设备", "猫坏", "老猫", "自行恢复", "重启", "不会选电视"],
    "营销/非故障单": ["随单营销", "移机", "并不是故障"],
}

UNKNOWN = "未知(待复核)"


@dataclass
class ClassifyResult:
    symptom: str
    location: str
    cause: str
    is_excluded: bool
    is_regional_cand: bool
    confidence: float
    status: str  # 已归类 / 已剔除 / 待复核
    evidence: list[str] = field(default_factory=list)


def _best_hit(text: str, rules: dict[str, list[str]]) -> tuple[str | None, list[str], bool]:
    scores: dict[str, int] = {}
    hits_all: dict[str, list[str]] = {}
    for cat, kws in rules.items():
        hits = [k for k in kws if k in text]
        if hits:
            scores[cat] = sum(len(h) for h in hits)
            hits_all[cat] = hits
    if not scores:
        return None, [], False
    ranked = sorted(scores.items(), key=lambda x: -x[1])
    best = ranked[0][0]
    conflict = len(ranked) > 1 and ranked[1][1] == ranked[0][1]
    return best, hits_all[best], conflict


def classify(reason_text: str | None, stage_text: str | None = None) -> ClassifyResult:
    r_txt = "" if reason_text is None else str(reason_text).strip()
    s_txt = "" if stage_text is None else str(stage_text).strip()
    if r_txt in {"nan", "None", "<NA>"}:
        r_txt = ""
    if s_txt in {"nan", "None", "<NA>"}:
        s_txt = ""
    full = f"{r_txt} {s_txt}".strip()

    if not full:
        return ClassifyResult(UNKNOWN, "未知", "待询问补录", False, False, 0.0, "待复核", ["原因与阶段汇报均为空"])

    # 1) 随单营销等非故障单直接剔除
    ex_hits = [k for k in EXCLUDE_RULES if k in full]
    if ex_hits:
        return ClassifyResult(
            symptom="非故障单(已剔除)",
            location="非故障业务",
            cause="营销/非故障单",
            is_excluded=True,
            is_regional_cand=False,
            confidence=1.0,
            status="已剔除",
            evidence=[f"剔除词:{'/'.join(ex_hits)}"],
        )

    # 2) 优先按故障原因归类，未命中再补看阶段汇报
    cat, chits, conflict = _best_hit(r_txt, CATEGORY_RULES) if r_txt else (None, [], False)
    if cat is None and s_txt:
        cat, chits, conflict = _best_hit(s_txt, CATEGORY_RULES)
    if "主线断" in full or "一级断" in full:
        cat, chits, conflict = "主干/配线光路故障", [k for k in ("主线断", "一级断") if k in full], False

    cause, khits, _ = _best_hit(full, CAUSE_RULES)
    if cause is None:
        cause = "待现场核实"

    if cat is None and cause in {"外力破坏-无人机作业", "施工破坏-村改/拆杆/管网", "外力破坏-农机/车辆挂断"}:
        cat = "户线断(入户光路)"
        chits = [f"由外因线索推断({cause})"]
    elif cat is None and cause == "设备/光路老化":
        cat = "主干/配线光路故障"
        chits = ["由老化线索推断"]

    if cat is None:
        return ClassifyResult(
            symptom=UNKNOWN,
            location="未知",
            cause=cause,
            is_excluded=False,
            is_regional_cand=True,
            confidence=0.25,
            status="待复核",
            evidence=[f"未命中标准词({full[:20]})"],
        )

    loc = LOCATION_MAP.get(cat, "未知")
    is_reg = cat in REGIONAL_CANDIDATE_CATEGORIES
    ev = [f"分类:{'/'.join(chits)}"]
    if khits:
        ev.append(f"线索:{'/'.join(khits)}")
    conf = 0.92 if (r_txt and not conflict) else 0.74
    status = "已归类" if not conflict else "待复核"
    return ClassifyResult(
        symptom=cat,
        location=loc,
        cause=cause,
        is_excluded=False,
        is_regional_cand=is_reg,
        confidence=conf,
        status=status,
        evidence=ev,
    )
