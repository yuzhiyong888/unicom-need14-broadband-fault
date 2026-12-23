"""100% 虚构脱敏区域字典（严格对齐区县 -> 乡镇/街道 -> 行政村/老旧小区/安置区层级，不含任何真实地名或现网拓扑）。"""
from __future__ import annotations

_COUNTIES = {
    "临港示范区": {
        "alias": ["临港新区", "临港区", "示范区"],
        "towns": {
            "营前镇": [
                ("前营村", "村", "rural"),
                ("后营村", "村", "rural"),
                ("芦庄村", "村", "rural"),
                ("寨东村", "村", "rural"),
                ("柳河村", "村", "rural"),
                ("马坊村", "村", "rural"),
            ],
            "大安乡": [
                ("南岗村", "村", "rural"),
                ("北岗村", "村", "rural"),
                ("胡庄村", "村", "rural"),
                ("门张村", "村", "rural"),
                ("桐树村", "村", "rural"),
                ("后沟村", "村", "rural"),
            ],
            "滨河街道": [
                ("翠湖苑", "老旧小区", "urban_old"),
                ("永和花园", "老旧小区", "urban_old"),
                ("祥云和苑", "小区", "urban"),
                ("星河郡景小区", "小区", "urban"),
                ("云栖嘉园", "小区", "urban"),
                ("滨河第一安置区", "安置区", "urban"),
            ],
            "南港街道": [
                ("清荷苑小区", "安置区", "urban"),
                ("青枣家园", "安置区", "urban"),
                ("明润悦尚小区", "老旧小区", "urban_old"),
                ("汇景新城", "小区", "urban"),
                ("河东第二安置区", "安置区", "urban"),
                ("河东第四安置区", "安置区", "urban"),
            ],
        },
        "roads": ["兴港大道", "启航路", "顺航路", "文博街", "南港二街", "滨河路", "迎宾大道"],
        "villages_Natural": ["东广场", "村东头", "村西头", "北街", "村委旁", "小学旁"],
    },
    "青禾县": {
        "alias": ["青禾"],
        "towns": {
            "青峰镇": [
                ("蔡庄坡村", "村", "rural"),
                ("王庄村", "村", "rural"),
                ("杏花村", "村", "rural"),
                ("李家寨村", "村", "rural"),
                ("双桥村", "村", "rural"),
            ],
            "三河镇": [
                ("陈楼村", "村", "rural"),
                ("张庄村", "村", "rural"),
                ("前霍村", "村", "rural"),
                ("铁李村", "村", "rural"),
                ("陆庄村", "村", "rural"),
            ],
        },
        "roads": ["青禾大道", "南环路", "新华路", "S312省道", "X021县道"],
        "villages_Natural": ["村口", "南街", "文化广场", "卫生室旁"],
    },
    "白石县": {
        "alias": ["白石"],
        "towns": {
            "石门镇": [
                ("王庄村", "村", "rural"),  # 跨县同名村验证：青禾县青峰镇王庄村 vs 白石县石门镇王庄村
                ("石门村", "村", "rural"),
                ("黄土坡村", "村", "rural"),
                ("杨树沟村", "村", "rural"),
            ],
            "龙王乡": [
                ("龙王村", "村", "rural"),
                ("上河村", "村", "rural"),
                ("下河村", "村", "rural"),
                ("桃园村", "村", "rural"),
            ],
        },
        "roads": ["石门路", "龙王大道", "建设东路", "G207国道"],
        "villages_Natural": ["村东头", "老街", "大桥旁"],
    },
}

_EXTRA_ALIASES = {
    "清荷苑小区": ["清荷苑", "清荷安置小区"],
    "青枣家园": ["青枣小区", "青枣园"],
    "明润悦尚小区": ["明润悦尚"],
    "星河郡景小区": ["星河郡景"],
    "云栖嘉园": ["云栖小区"],
    "翠湖苑": ["翠湖苑小区", "翠湖小区"],
    "永和花园": ["永和园"],
    "滨河第一安置区": ["第一安置区", "河东第一安置区"],
    "河东第二安置区": ["第二安置区", "尚美苑"],
    "河东第四安置区": ["第四安置区", "丽景苑"],
    "前营村": ["前营"],
    "南岗村": ["南岗"],
    "蔡庄坡村": ["蔡庄坡"],
}

SCENE_LABEL = {
    "rural": "乡镇/农村",
    "urban_old": "城区老旧小区",
    "urban": "城区/安置小区",
}


def build_regions() -> list[dict]:
    # 三大片区工程示意空间坐标锚点（脱敏片区级布局，避免节点重叠，不对应真实地理经纬度）
    county_origins = {
        "临港示范区": (12, 16),
        "青禾县": (58, 52),
        "白石县": (64, 14),
    }
    regions = []
    for county, c in _COUNTIES.items():
        ox, oy = county_origins.get(county, (20, 20))
        for ti, (town, items) in enumerate(c["towns"].items()):
            # 临港4个镇街按2x2分区排布；青禾/白石各2个镇按左右/上下排布
            if county == "临港示范区":
                tx = ox + (ti % 2) * 21
                ty = oy + (ti // 2) * 38
            else:
                tx = ox + (ti % 2) * 18
                ty = oy + (ti // 2) * 18
            for ni, (name, kind, scene_type) in enumerate(items):
                rid = f"R{len(regions) + 1:03d}"
                aliases = list(_EXTRA_ALIASES.get(name, []))
                for suf in ("小区", "村"):
                    if name.endswith(suf) and len(name) - len(suf) >= 2:
                        short = name[: -len(suf)]
                        if short not in aliases:
                            aliases.append(short)
                gx = round(tx + (ni % 3) * 6.2 + (ni // 3) * 1.4, 2)
                gy = round(ty + (ni // 3) * 12.5 + ((ni % 3) % 2) * 3.8, 2)
                regions.append(
                    {
                        "region_id": rid,
                        "county": county,
                        "town": town,
                        "region_name": name,
                        "kind": kind,
                        "scene_type": scene_type,
                        "scene_label": SCENE_LABEL.get(scene_type, "其他片区"),
                        "grid": f"{town}网格",
                        "aliases": aliases,
                        "gx": gx,
                        "gy": gy,
                    }
                )
    return regions


REGIONS = build_regions()
COUNTIES = _COUNTIES
COUNTY_ALIASES = {county: [county] + c["alias"] for county, c in _COUNTIES.items()}
