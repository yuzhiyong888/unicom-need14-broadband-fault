"""地址抽取、分光器标签提取与自动脱敏护栏。

兼容真实工单地址特征：
  1) 省市区 + XX镇/乡 + XX村(+重复村名/自然村) + [FG04分光器05-04 / 一级分光...]
  2) 省市区 + XX街道 + XX村/XX安置区X号地块XX园 + 楼栋单元
  3) 省市区 + XX路(与XX路交汇处) + XX小区/苑/港 + 楼栋单元
合规红线：提取小区/村与可选虚拟分光器节点后，自动抹除门牌号、联系人姓名与电话。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from rapidfuzz import fuzz, process

from .regions_data import COUNTY_ALIASES, REGIONS

_REGION_BY_ID = {r["region_id"]: r for r in REGIONS}

_ALIAS_INDEX: dict[str, list[str]] = {}
for _r in REGIONS:
    for _a in [_r["region_name"], *_r["aliases"]]:
        _ALIAS_INDEX.setdefault(_a, []).append(_r["region_id"])
_ALIASES_SORTED = sorted(_ALIAS_INDEX, key=len, reverse=True)
_TOWN_INDEX = {r["town"]: r["county"] for r in REGIONS}

_COMMUNITY_RE = re.compile(
    r"([\u4e00-\u9fa5]{2,10}?(?:安置小区|安置区|花园|小区|荷园|枣园|和苑|悦尚|世界港|苑|新城|家园|公寓|名苑))"
)
_VILLAGE_RE = re.compile(r"(?:镇|乡|街道|交汇处|交叉口|路口)?([\u4e00-\u9fa5]{2,5}村)")
# 提取地址末尾可能附带的非独立分光器标记，如 FG17分光器02 / FG04 / 一级分光
_SPLITTER_RE = re.compile(r"(FG\d{1,3}(?:分光器)?(?:\d{1,2}-\d{1,2})?|一级分光(?:器)?)", re.IGNORECASE)
# 脱敏：抹去具体楼栋、单元、室、门牌号、人名门口等户级定位信息
_DOOR_MASK_RE = re.compile(
    r"(\d+号楼.*|\d+栋.*|\d+单元.*|\d+层.*|\d+室.*|\d+-\d+.*|[\u4e00-\u9fa5]{2,3}家?门口.*|\d+组\d+号.*|\d+号$)"
)


@dataclass
class AddressResult:
    region_id: str | None
    county: str | None
    splitter_tag: str
    masked_address: str
    confidence: float
    method: str
    status: str  # 已识别 / 待复核
    note: str = ""


def normalize(text: str) -> str:
    if text is None:
        return ""
    t = unicodedata.normalize("NFKC", str(text))
    t = re.sub(r"\s+", "", t)
    return t


def mask_address(raw: str) -> str:
    """脱敏原始地址：仅保留到小区/村/分光器级别，抹除具体门牌与户主门口信息。"""
    t = normalize(raw)
    if not t:
        return ""
    # 先保留分光器标签
    sp = _SPLITTER_RE.search(t)
    sp_txt = f" [{sp.group(1).upper()}]" if sp else ""
    t_clean = _SPLITTER_RE.sub("", t)
    t_clean = _DOOR_MASK_RE.sub("***", t_clean)
    return (t_clean + sp_txt).strip()


def mask_account(val: str | None) -> str | None:
    """宽带账号/产品号码脱敏：仅保留前4位与后4位。"""
    if val is None or pd.isna_safe(val):
        return None
    s = re.sub(r"\s+", "", str(val))
    if not s or s in {"nan", "None", "<NA>"}:
        return None
    if "*" in s:
        return s
    if len(s) >= 8:
        return f"{s[:4]}****{s[-4:]}"
    if len(s) >= 4:
        return f"{s[:2]}****{s[-2:]}"
    return "****"


class pd:
    @staticmethod
    def isna_safe(v) -> bool:
        return v is None or (isinstance(v, float) and v != v) or str(v).strip() in {"", "nan", "None", "<NA>"}


def extract_splitter_tag(addr: str) -> str:
    m = _SPLITTER_RE.search(addr or "")
    if not m:
        return ""
    tag = m.group(1).upper()
    m_fg = re.match(r"(FG\d{1,3})", tag)
    return m_fg.group(1) if m_fg else tag


def detect_county(addr: str) -> str | None:
    for county, aliases in COUNTY_ALIASES.items():
        if any(a in addr for a in aliases):
            return county
    for town, county in _TOWN_INDEX.items():
        if town in addr:
            return county
    return None


def _pick(cands: list[str], county: str | None, addr: str) -> tuple[str | None, str]:
    cands = list(dict.fromkeys(cands))
    if county:
        cands_c = [c for c in cands if _REGION_BY_ID[c]["county"] == county]
        if cands_c:
            cands = cands_c
        else:
            return None, "辖区与区域名不一致"
    if len(cands) == 1:
        return cands[0], ""
    towns = [c for c in cands if _REGION_BY_ID[c]["town"] in addr]
    if len(towns) == 1:
        return towns[0], ""
    return None, "同名区域，缺少辖区信息：" + "/".join(
        f"{_REGION_BY_ID[c]['county']}{_REGION_BY_ID[c]['town']}{_REGION_BY_ID[c]['region_name']}" for c in cands
    )


def extract_region(address: str) -> AddressResult:
    addr = normalize(address)
    sp = extract_splitter_tag(addr)
    masked = mask_address(address)
    if not addr:
        return AddressResult(None, None, "", "", 0.0, "空地址", "待复核", "地址为空")
    county = detect_county(addr)

    # 1) 字典精确/别名匹配（最长优先）
    for alias in _ALIASES_SORTED:
        if alias in addr:
            rid, note = _pick(_ALIAS_INDEX[alias], county, addr)
            if rid:
                r = _REGION_BY_ID[rid]
                is_full = alias == r["region_name"]
                conf = 1.0 if is_full else 0.92
                return AddressResult(
                    rid, r["county"], sp, masked, conf, "字典匹配" if is_full else "别名匹配", "已识别"
                )
            if note:
                return AddressResult(None, county, sp, masked, 0.4, "字典匹配", "待复核", note)

    # 2) 正则抽候选 + 模糊匹配
    tokens = _COMMUNITY_RE.findall(addr) + _VILLAGE_RE.findall(addr)
    pool = [r for r in REGIONS if (county is None or r["county"] == county)]
    names = {r["region_id"]: r["region_name"] for r in pool}
    best = None
    for tok in tokens:
        m = process.extractOne(tok, names, scorer=fuzz.ratio)
        if m and (best is None or m[1] > best[1]):
            best = (tok, m[1], m[2])
    if best and best[1] >= 75:
        rid = best[2]
        r = _REGION_BY_ID[rid]
        conf = round(best[1] / 100, 2)
        status = "已识别" if best[1] >= 90 and county else "待复核"
        return AddressResult(
            rid, r["county"], sp, masked, conf, "模糊匹配", status, f"候选：{best[0]}→{r['region_name']}({best[1]:.0f})"
        )

    return AddressResult(None, county, sp, masked, 0.0, "未匹配", "待复核", "未能识别小区/村")


def region_info(region_id: str | None) -> dict | None:
    return _REGION_BY_ID.get(region_id) if region_id else None
