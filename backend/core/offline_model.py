"""本地离线短文本语义分类器（TF-IDF 字符 2/3-gram + 否定词隔离，零联网零外泄兜底）。"""
from __future__ import annotations

from collections import Counter
from functools import lru_cache
from math import log, sqrt
import re

CORPUS = {
    "植保飞行作业(无人机)": [
        "村民反映植保机飞过后入户光纤被带断", "农田打药飞机低空作业碰到架空线路",
        "麦地喷药时无人机桨叶挂断用户线", "飞防队喷洒农药，无人机刮断皮线",
        "喷药飞行器扇叶扫到架空线缆", "植保飞防作业后架空皮线脱落",
        "打药无人机在村口飞过之后断网", "无人机低飞刮断用户入户光缆",
    ],
    "村改施工/拆电杆/管网": [
        "村里修下水道挖断引入光缆", "施工队改造道路挖机挖断户线",
        "市政施工破坏了光纤", "铺设排水管道时铲车铲坏线路",
        "修路开挖排水沟后用户光纤损坏", "挖掘机挖破地下管线",
        "村内改造拆电杆把架空线扯断", "粗暴拆除农村电线杆导致片区断网",
        "修下水道机械作业后线路断裂", "改造管网刨断多户入户线",
    ],
    "农机收割/车辆剐挂": [
        "货车经过时刮断入户线", "大车挂断架空光纤", "车辆超高把皮线扯断",
        "大型收割机进村碰到架空光缆", "农机作业挂断村口用户线", "过路货车剐挂用户线",
    ],
    "主干光路/老旧线路老化": [
        "主干光缆断了一级分光无光", "分光器光功率异常光衰过大",
        "多个用户同时弱光分光口异常", "一级断主线断多户无光",
        "配线光缆衰耗过大检查分光器", "老旧小区线路老化光衰超标",
        "光大衰耗严重处理分光器端口", "小区建成较早光缆接头老化多户掉线",
    ],
    "网速慢/感知质差": [
        "每到晚上网络很卡下载慢", "高峰视频卡顿频繁掉线",
        "带宽测速低网速慢", "网络不稳定时断时续", "晚上玩游戏延迟高",
        "晚高峰刷视频卡顿测速不达标", "网速慢掉线用户感知差",
    ],
    "户内路由器/终端问题": [
        "用户路由器故障不通电", "自己设备问题更换无线路由后恢复",
        "路由器坏电源适配器坏", "更换用户老猫光猫坏", "用户家中终端损坏",
        "路由器信号差家里设备原因", "光猫电源坏更换适配器",
    ],
    "重启或自行恢复": [
        "用户重启后恢复", "用户自行恢复无需上门", "重新插电后已经正常",
        "联系客户网络正常拒绝上门", "回访称已经自行恢复", "重启光猫业务恢复正常",
    ],
    "非故障业务(剔除)": [
        "随单营销不属于故障", "办理移机业务", "客户不会选电视台",
        "上门营销办理套餐", "移机并不是故障", "用户不会调电视",
    ],
}

CATEGORIES = [
    "户线断(入户光路)",
    "户线断(入户光路)",
    "户线断(入户光路)",
    "主干/配线光路故障",
    "网速慢/感知质差",
    "用户路由器/终端问题",
    "用户重启/自愈恢复",
    "非故障单(已剔除)",
]
CATEGORY = dict(zip(CORPUS, CATEGORIES))
NEG = re.compile(r"排除|否认|不是|并非|未发现|没有|未见|无关|尚未确定|无法判断|未核实|不确定")


def _grams(text: str) -> Counter:
    words = re.findall(r"[a-z0-9\u4e00-\u9fff]+", text.lower())
    return Counter(w[i : i + n] for w in words for n in (2, 3) for i in range(len(w) - n + 1))


def _unit(v: dict[str, float]) -> dict[str, float]:
    norm = sqrt(sum(x * x for x in v.values())) or 1.0
    return {t: x / norm for t, x in v.items()}


def _train():
    docs = [(k, _grams(d)) for k, texts in CORPUS.items() for d in texts]
    df = Counter(g for _, doc in docs for g in doc)
    idf = {g: 1.0 + log((len(docs) + 1) / (n + 1)) for g, n in df.items()}
    centers = {k: Counter() for k in CORPUS}
    for label, doc in docs:
        centers[label].update(_unit({g: (1.0 + log(n)) * idf[g] for g, n in doc.items()}))
    return idf, {k: _unit(v) for k, v in centers.items()}


IDF, CENTERS = _train()


@lru_cache(maxsize=2048)
def predict_offline(reason: str, stage: str = "") -> dict:
    terms: Counter = Counter()
    uncertain = False
    for source, weight in [(reason or "", 1.0), (stage or "", 0.55 if reason else 1.0)]:
        for clause in re.split(r"[。；，,;\n]|但是|而是|实际为|确认是", source[:512]):
            if NEG.search(clause):
                uncertain = True
                continue
            for word, n in _grams(clause).items():
                if word in IDF:
                    terms[word] += weight * (1.0 + log(n)) * IDF[word]
    v = _unit(terms)
    scores = sorted(((sum(x * c.get(t, 0.0) for t, x in v.items()), k) for k, c in CENTERS.items()), reverse=True)
    score, label = scores[0]
    matches = sorted(v, key=lambda t: v[t] * CENTERS[label].get(t, 0.0), reverse=True)
    evidence = [t for t in matches if t in CENTERS[label]]
    valid = score >= 0.16 and (score - scores[1][0]) >= 0.04 and len(evidence) >= 2
    if not valid:
        return {
            "clue_label": "待人工研判",
            "suggested_category": "未知(待复核)",
            "similarity": round(score, 3),
            "evidence": "特征线索不足或类别接近，建议结合大模型或现场核实",
            "uncertain": uncertain,
        }
    prefix = "含否定/不确定表述，需复核 · " if uncertain else ""
    return {
        "clue_label": label,
        "suggested_category": CATEGORY[label],
        "similarity": round(score, 3),
        "evidence": prefix + "、".join(evidence[:5]),
        "uncertain": uncertain,
    }
