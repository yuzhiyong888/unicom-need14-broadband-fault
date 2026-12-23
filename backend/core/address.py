"""地址解析、区域归并、分光器线索提取与自动脱敏护栏。

兼顾 RapidFuzz 高速匹配与标准库 difflib 兜底，支持自定义区域字典与跨县同名村防串区。
"""
from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
import hashlib
import re
import unicodedata

try:
    from rapidfuzz import fuzz, process as rf_process
except Exception:  # pragma: no cover - fallback when rapidfuzz is absent
    fuzz = None
    rf_process = None

from .regions_data import COUNTY_ALIASES, REGIONS

_REGION_BY_ID = {r["region_id"]: r for r in REGIONS}

_COMMUNITY_RE = re.compile(
    r"([\u4e00-\u9fa5]{2,12}?(?:安置小区|安置区|花园|小区|家园|嘉园|新城|公寓|名苑|和苑|荷苑|荷园|枣园|世界港|苑|园))"
)
_VILLAGE_RE = re.compile(r"(?:镇|乡|街道|交汇处|交叉口|路口)?([\u4e00-\u9fa5]{2,5}村)")
_SPLITTER_RE = re.compile(
    r"(FG\d{1,3}(?:分光器)?(?:[\u4e00-\u9fa5]{0,3}\d{1,2}-\d{1,2})?|一级分光(?:器)?)",
    re.IGNORECASE,
)
_DOOR_MASK_RE = re.compile(
    r"(新?\d+-\d+号楼.*|\d+号楼.*|\d+栋.*|\d+单元.*|\d+层.*|\d+室.*|\d+号地块.*|\d+号地.*|\d+组\d+号.*|\d+户$|[\u4e00-\u9fa5]{2,3}家?门[口前].*|\d+-\d+.*|\d+号$)"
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


def _is_missing(v) -> bool:
    return v is None or (isinstance(v, float) and v != v) or str(v).strip() in {"", "nan", "None", "<NA>"}


def normalize(text: str | None) -> str:
    if _is_missing(text):
        return ""
    t = unicodedata.normalize("NFKC", str(text))
    return re.sub(r"\s+", "", t)


def clean_free_text(val: str | None) -> str:
    """清理自由文本中偶发夹带的电话号码、身份证、门牌号与潜在表格注入前缀。"""
    if _is_missing(val):
        return ""
    s = str(val).strip()
    s = re.sub(r"(?:联系人|姓名|客户姓名|户主|电话|手机|身份证)[:：]\s*[^，,；;。\s]+", "[已脱敏]", s)
    s = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "[电话已脱敏]", s)
    s = re.sub(r"(?:\d[ \-]*){11,}[Xx]?", "[号码已脱敏]", s)
    s = re.sub(r"\d+号楼[^，。；,;]*|\d+单元[^，。；,;]*|\d+室", "[门牌已脱敏]", s)
    s = re.sub(r"^[=+@\-]+", "", s)
    return s.replace("<", "＜").replace(">", "＞")[:500]


def mask_address(raw: str | None) -> str:
    """仅保留到小区/村/分光器级别，抹除具体门牌与户主门口信息。"""
    t = normalize(raw)
    if not t:
        return ""
    sp = _SPLITTER_RE.search(t)
    sp_txt = f" [{sp.group(1).upper()}]" if sp else ""
    t_clean = _SPLITTER_RE.sub("", t)
    t_clean = _DOOR_MASK_RE.sub("***", t_clean)
    return (t_clean + sp_txt).strip()


def sanitize_account_raw(val: str | None) -> str | None:
    """清理 Excel 纯数字宽带号可能带入的 .0 后缀和空白，防止丢失有效账号。"""
    if _is_missing(val):
        return None
    s = re.sub(r"\s+", "", str(val))
    if re.fullmatch(r"\d+\.0+", s):
        s = s.split(".", 1)[0]
    if not s or s in {"nan", "None", "<NA>"}:
        return None
    return s


def mask_account(val: str | None) -> tuple[str | None, str | None]:
    """返回 (展示脱敏账号, 不可逆去重哈希)。原始账号绝不落盘。"""
    raw = sanitize_account_raw(val)
    if not raw:
        return None, None
    digest = hashlib.sha256(f"unicom-need14::{raw}".encode("utf-8")).hexdigest()[:12]
    if "*" in raw:
        return raw, digest
    if len(raw) >= 8:
        masked = f"{raw[:4]}****{raw[-4:]}"
    elif len(raw) >= 4:
        masked = f"{raw[:2]}****{raw[-2:]}"
    else:
        masked = "****"
    return masked, digest


def extract_splitter_tag(addr: str | None) -> str:
    m = _SPLITTER_RE.search(addr or "")
    if not m:
        return ""
    tag = m.group(1).upper()
    m_fg = re.match(r"(FG\d{1,3})", tag)
    return m_fg.group(1) if m_fg else tag


def _build_indexes(regions: list[dict]):
    by_id = {r["region_id"]: r for r in regions}
    alias_idx: dict[str, list[str]] = {}
    town_idx: dict[str, str] = {}
    county_aliases: dict[str, list[str]] = {}
    for r in regions:
        c = r["county"]
        county_aliases.setdefault(c, [c] + COUNTY_ALIASES.get(c, []))
        town_idx[r["town"]] = c
        for a in [r["region_name"], *r.get("aliases", [])]:
            na = normalize(a)
            if na:
                alias_idx.setdefault(na, []).append(r["region_id"])
    aliases_sorted = sorted(alias_idx, key=len, reverse=True)
    return by_id, alias_idx, aliases_sorted, town_idx, county_aliases


def _fuzzy_best(tok: str, names: dict[str, str]) -> tuple[str, float, str] | None:
    if not names:
        return None
    if rf_process and fuzz:
        m = rf_process.extractOne(tok, names, scorer=fuzz.ratio)
        if m:
            return tok, float(m[1]), str(m[2])
        return None
    best = None
    for rid, name in names.items():
        score = SequenceMatcher(None, tok, name).ratio() * 100.0
        if best is None or score > best[1]:
            best = (tok, score, rid)
    return best


def extract_region(address: str | None, regions: list[dict] | None = None) -> AddressResult:
    regs = regions if regions is not None else REGIONS
    by_id, alias_idx, aliases_sorted, town_idx, county_aliases = _build_indexes(regs)

    addr = normalize(address)
    sp = extract_splitter_tag(addr)
    masked = mask_address(address)
    if not addr:
        return AddressResult(None, None, "", "", 0.0, "空地址", "待复核", "地址为空")

    county = None
    for c, aliases in county_aliases.items():
        if any(normalize(a) in addr for a in aliases):
            county = c
            break
    if county is None:
        for town, c in town_idx.items():
            if town and normalize(town) in addr:
                county = c
                break

    # 1) 字典精确 / 别名匹配（最长优先，强制辖区约束防同名村串区）
    for alias in aliases_sorted:
        if alias in addr:
            cands = list(dict.fromkeys(alias_idx[alias]))
            if county:
                cands_c = [c for c in cands if by_id[c]["county"] == county]
                if cands_c:
                    cands = cands_c
                else:
                    return AddressResult(None, county, sp, masked, 0.4, "字典匹配", "待复核", "辖区与区域名不一致")
            if len(cands) == 1:
                rid = cands[0]
                r = by_id[rid]
                is_full = alias == normalize(r["region_name"])
                conf = 1.0 if is_full else 0.92
                return AddressResult(rid, r["county"], sp, masked, conf, "字典匹配" if is_full else "别名匹配", "已识别")
            towns = [c for c in cands if normalize(by_id[c]["town"]) in addr]
            if len(towns) == 1:
                rid = towns[0]
                r = by_id[rid]
                return AddressResult(rid, r["county"], sp, masked, 0.95, "乡镇消歧匹配", "已识别")
            conflict_names = "/".join(f"{by_id[c]['county']}{by_id[c]['town']}{by_id[c]['region_name']}" for c in cands)
            return AddressResult(None, county, sp, masked, 0.4, "字典冲突", "待复核", f"同名区域缺辖区：{conflict_names}")

    # 2) 正则抽取小区/村候选 + 模糊匹配（低置信度一律入人工复核）
    tokens = _COMMUNITY_RE.findall(addr) + _VILLAGE_RE.findall(addr)
    pool = [r for r in regs if (county is None or r["county"] == county)]
    names = {r["region_id"]: r["region_name"] for r in pool}
    best = None
    for tok in tokens:
        m = _fuzzy_best(tok, names)
        if m and (best is None or m[1] > best[1]):
            best = m
    if best and best[1] >= 75:
        rid = best[2]
        r = by_id[rid]
        conf = round(best[1] / 100.0, 2)
        status = "已识别" if best[1] >= 90 and county else "待复核"
        return AddressResult(
            rid, r["county"], sp, masked, conf, "模糊匹配", status, f"候选：{best[0]}→{r['region_name']}({best[1]:.0f}%)"
        )

    return AddressResult(None, county, sp, masked, 0.0, "未匹配", "待复核", "未能识别小区/村，请人工指定")


def auto_parse_admin_address(address: str | None) -> dict | None:
    """零配置自适应解析未入库真实行政地址（仅在同时提取出区县/乡镇与小区/村名时生效，防止同名村无辖区串区）。"""
    addr = normalize(address)
    if not addr:
        return None
    # 清理省市前缀和重复的区县名（如 中牟县中牟县 -> 中牟县）
    body = re.sub(r"^[\u4e00-\u9fa5]{2,6}省", "", addr)
    body = re.sub(r"^[\u4e00-\u9fa5]{2,6}市", "", body)
    body = re.sub(r"([\u4e00-\u9fa5]{2,6}(?:区|县|镇|乡|街道|村))\1+", r"\1", body)

    m_county = re.search(r"([\u4e00-\u9fa5]{2,10}?(?:经济综合实验区|综合实验区|示范区|实验区|航空港区|新区|区|县))", body)
    county = m_county.group(1) if m_county else ""
    rest = body[m_county.end():] if m_county else body

    m_town = re.search(r"([\u4e00-\u9fa5]{2,6}?(?:街道|镇|乡))", rest)
    town = m_town.group(1) if m_town else ""
    tail = rest[m_town.end():] if m_town else rest

    # 必须具备区县或乡镇上下文，绝不对孤立村名盲目自动建档
    if not county and not town:
        return None

    comm_hits = _COMMUNITY_RE.findall(tail)
    vill_hits = _VILLAGE_RE.findall(tail)
    region_name = ""
    scene_type = "rural"
    kind = "村"
    if comm_hits:
        # 过滤掉纯路名误匹配，优先取最长小区/安置区名
        valid_c = [c for c in comm_hits if not c.endswith(("路", "街", "道"))]
        if valid_c:
            region_name = max(valid_c, key=len)
            scene_type = "urban"
            kind = "安置区" if "安置" in region_name else "小区"
    if not region_name and vill_hits:
        region_name = vill_hits[0]
        scene_type = "rural"
        kind = "村"

    if not region_name or len(region_name) < 2:
        return None

    county_clean = county or "默认片区"
    town_clean = town or "直属片区"
    rid = "A" + hashlib.sha256(f"{county_clean}|{town_clean}|{region_name}".encode("utf-8")).hexdigest()[:8].upper()
    return {
        "region_id": rid,
        "county": county_clean,
        "town": town_clean,
        "region_name": region_name,
        "kind": kind,
        "scene_type": scene_type,
        "scene_label": "乡镇/农村" if scene_type == "rural" else "城区/安置小区",
        "grid": f"{town_clean}网格",
        "aliases": [],
    }


def region_info(region_id: str | None, regions: list[dict] | None = None) -> dict | None:
    if not region_id:
        return None
    if regions is not None:
        return next((r for r in regions if r["region_id"] == region_id), None)
    return _REGION_BY_ID.get(region_id)
