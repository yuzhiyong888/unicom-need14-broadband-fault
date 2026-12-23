"""障碍描述与阶段汇报智能归类（严格对齐需求人确认的 6 大真实类别与剔除口径）。

需求人确认口径：
  1. 随单营销 / 非故障单（移机、不会选电视台等） -> 必须剔除，不计入障碍预警！
  2. 户线断（用户线断、尾纤断、皮线断等用户线相关问题） -> 区域共性候选 ★
  3. 主干光路故障（主线断、一级断、光大/光衰、光猫数据缺失等） -> 区域共性候选 ★★
  4. 网速慢（用户反馈网速慢、卡顿、掉线） -> 集中出现时提示片区质差 ★
  5. 用户路由器/终端问题（路由器故障、不通电、老猫、猫坏、监控线） -> 单户属性，默认不计入片区外线预警
  6. 用户重启/自愈恢复（重启后恢复、自行恢复、联系不上已恢复） -> 单户属性，默认不计入片区外线预警

同时保留根因线索提取（无人机/打药、施工/下水道、车辆刮断、老化、大风天气），标注"按原文记录，待现场核实"。
"""
from __future__ import annotations

from dataclasses import dataclass, field

# 1. 优先判定：非网络故障（直接剔除，不计入障碍统计与区域预警）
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

# 2. 标准障碍大类（按匹配优先级排序）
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
    ],
}

# 哪些类别属于"可能存在区域共性隐患"的外线/网络侧问题（参与区域预警计数）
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

CAUSE_RULES = {
    "外力破坏-无人机作业": ["无人机", "打药", "植保", "飞机", "飞防"],
    "施工破坏": ["施工", "挖断", "下水道", "修路", "改造", "拆迁", "铺管", "管网", "钩机", "挖掘机"],
    "外力破坏-车辆/挂断": ["车刮", "车挂", "货车", "大车", "树枝"],
    "设备/光路老化": ["老化", "年久", "生锈", "腐蚀", "氧化", "光大", "光衰"],
    "局端/数据异常": ["光猫数据缺失", "数据缺失"],
    "自然天气因素": ["大风", "暴雨", "雷击", "鼠咬", "老鼠", "冰冻"],
    "用户侧设备/操作": ["路由器", "自己的设备", "猫坏", "老猫", "自行恢复", "重启", "不会选电视"],
    "营销/非故障单": ["随单营销", "移机", "并不是故障"],
}

UNKNOWN = "未知(待复核)"


@dataclass
class ClassifyResult:
    symptom: str          # 标准故障大类
    location: str         # 故障位置段
    cause: str            # 疑似具体根因线索
    is_excluded: bool     # 是否剔除（如随单营销、移机）
    is_regional_cand: bool  # 是否纳入区域共性预警统计
    confidence: float
    status: str           # 已归类 / 已剔除 / 待复核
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
    """优先依据`故障原因`分类，`阶段汇报`提供补充证据（避免"已修好/已修复"误判为自愈）。"""
    r_txt = (reason_text or "").strip()
    s_txt = (stage_text or "").strip()
    if r_txt in {"nan", "None", "<NA>"}:
        r_txt = ""
    if s_txt in {"nan", "None", "<NA>"}:
        s_txt = ""
    full = f"{r_txt} {s_txt}".strip()

    if not full:
        return ClassifyResult(UNKNOWN, "未知", "待询问补录", False, False, 0.0, "待复核", ["原因与阶段汇报均为空"])

    # 1) 非故障剔除判定（随单营销 / 移机 / 不会选电视等）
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

    # 2) 先匹配`故障原因`列（权威度更高），未命中再看`阶段汇报`
    cat, chits, conflict = _best_hit(r_txt, CATEGORY_RULES) if r_txt else (None, [], False)
    if cat is None and s_txt:
        cat, chits, conflict = _best_hit(s_txt, CATEGORY_RULES)
    # 特殊规则：阶段汇报写"主线断了"，故障原因写"一级断" -> 主干/配线光路故障
    if "主线断" in full or "一级断" in full:
        cat, chits, conflict = "主干/配线光路故障", [k for k in ("主线断", "一级断") if k in full], False

    cause, khits, _ = _best_hit(full, CAUSE_RULES)
    if cause is None:
        cause = "待现场核实"

    # 若原因提及无人机/施工破坏，但未写明断线词，自动归入户线断
    if cat is None and cause in {"外力破坏-无人机作业", "施工破坏", "外力破坏-车辆/挂断"}:
        cat = "户线断(入户光路)"
        chits = [f"由根因线索推断({cause})"]

    if cat is None:
        return ClassifyResult(
            symptom=UNKNOWN,
            location="未知",
            cause=cause,
            is_excluded=False,
            is_regional_cand=True,  # 未知原因保留进入人工复核，同时允许审查
            confidence=0.25,
            status="待复核",
            evidence=[f"未命中标准词({full[:18]})"],
        )

    loc = LOCATION_MAP.get(cat, "未知")
    is_reg = cat in REGIONAL_CANDIDATE_CATEGORIES
    ev = [f"分类:{'/'.join(chits)}"]
    if khits:
        ev.append(f"线索:{'/'.join(khits)}")
    conf = 0.9 if (r_txt and not conflict) else 0.72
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
