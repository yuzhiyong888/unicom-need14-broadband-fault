"""Read-only phone snapshot. Only aggregated, allow-listed fields may cross this boundary."""
from collections import defaultdict
from pathlib import Path
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import ipaddress
import json
import secrets
import socket
import threading
import time

TEMPLATE = Path(__file__).with_name("ui") / "phone.html"
LEVELS = ("常规", "苗头", "关注", "重点预警")
TYPES = {
    "户线断(入户光路)": "户线断", "主干/配线光路故障": "主干或配线光路",
    "网速慢/感知质差": "网速慢", "用户路由器/终端问题": "路由器或终端",
    "用户重启/自愈恢复": "重启自愈",
}


def aggregate(a, areas, groups, focus, watch, source, regional=True):
    # No work order, person, account, equipment, narrative or row identifier.
    by_region = defaultdict(list)
    for g in groups:
        by_region[str(g["rid"])].append([
            TYPES.get(g["fault"], "其他待核实"), int(g["n"]), LEVELS.index(g["level"])
        ])
    places = []
    for r in areas:
        items = by_region.get(str(r["rid"]))
        if not items:
            continue
        items.sort(key=lambda v: (-v[2], -v[1]))
        places.append(dict(county=r["county"], town=r["town"], name=r["name"],
                           n=sum(v[1] for v in items), level=items[0][2], items=items))
    places.sort(key=lambda p: (-p["level"], -p["items"][0][1], -p["n"]))
    return dict(source=source, period=a["periods"][0], days=int(a["days"]),
                complete=bool(a["complete"]), total=int(a["total"]), today=int(a["today"]),
                prior=None if a["prior"] is None else int(a["prior"]),
                series=[int(n) if n is not None else None for n in a["series"]], dates=list(a["dates"]),
                focus=int(focus), watch=int(watch), places=places, regional=regional)


def from_summary(a, regions, summary, cfg, source):
    areas = (dict(rid=r["region_id"], name=r["region_name"], county=r["county"], town=r["town"])
             for r in regions)
    groups = (dict(rid=r["region_id"], fault=r["故障类别"], level=r["预警级别"], n=r["独立事件数"])
              for r in summary.to_dict("records"))
    return aggregate(a, areas, groups, cfg.focus_threshold, cfg.watch_threshold,
                     source, cfg.only_regional_cats)


def document(data):
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return TEMPLATE.read_text("utf-8").replace("__PHONE_DATA__", payload.replace("<", "\\u003c"))


def qr_png(url):
    from vendor.qrcode import QRCode, ERROR_CORRECT_M
    code = QRCode(error_correction=ERROR_CORRECT_M, box_size=8, border=4)
    code.add_data(url)
    out = BytesIO()
    code.make_image().save(out, format="PNG")
    return out.getvalue()


def lan_addresses():
    ranges = [ipaddress.ip_network(n) for n in ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")]
    try:
        addresses = {t[4][0] for t in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        return []
    return sorted(ip for ip in addresses if any(ipaddress.ip_address(ip) in n for n in ranges))


class BriefShare:
    """One short-lived URL, one immutable HTML document, no file serving or request logs."""
    def __init__(self, address, html, ttl=600):
        if address != "127.0.0.1" and address not in lan_addresses():
            raise ValueError("请选择本机可信局域网地址。")
        self.html = html
        body = html.encode("utf-8")
        path = "/brief/" + secrets.token_urlsafe(20)
        self.deadline = time.monotonic() + ttl
        self.until = (datetime.now() + timedelta(seconds=ttl)).strftime("%H:%M:%S")
        self.stopped = threading.Event()
        active = self.active

        class Handler(BaseHTTPRequestHandler):
            def setup(self):
                super().setup()
                self.connection.settimeout(5)

            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.path != path or not active():
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer((address, 0), Handler)
        self.url = f"http://{address}:{self.server.server_port}{path}"
        threading.Thread(target=self.server.serve_forever, args=(0.15,), daemon=True).start()
        self.timer = threading.Timer(ttl, self.close)
        self.timer.daemon = True
        self.timer.start()

    def active(self):
        return not self.stopped.is_set() and time.monotonic() < self.deadline

    def close(self):
        if not self.stopped.is_set():
            self.stopped.set()
            self.timer.cancel()
            self.server.shutdown()
            self.server.server_close()


def close_share(state):
    active = state.pop("phone_share", None)
    if active:
        active.close()


def panel(a, regions, summary, cfg, source, local):
    import streamlit as st
    s = st.session_state
    data = from_summary(a, regions, summary, cfg, source)
    html = document(data)
    share = s.get("phone_share")
    if share and (not share.active() or share.html != html):
        close_share(s)
        share = None
    left, right = st.columns([1, 1.25], gap="medium")
    with left:
        st.iframe(html, height=685, alt="手机端只读简报预览")
    with right, st.container(border=True):
        st.subheader("手机简报")
        st.write(f"{source}　·　{data['period']}　·　{data['total']} 起独立事件")
        st.caption("仅含区县、乡镇、片区、分类计数和预警等级。无账号、人员、工单原文或补录入口。")
        allowed = not local or st.checkbox("已核对区域名称，获准在可信网络内分享本次汇总",
                                            key="allow_phone_" + s.view_version)
        st.download_button("下载独立手机简报", html.encode("utf-8"),
                           f"片区简报_{a['last']}_{a['days']}天.html", "text/html", disabled=not allowed)
        st.divider()
        st.markdown("**同一局域网扫码查看**")
        if not allowed and share:
            close_share(s)
            share = None
        if share:
            qr, controls = st.columns([1, 1.35])
            qr.image(qr_png(share.url), width=240)
            controls.write(f"开放至 {share.until}，到时停止访问。")
            controls.caption("手机连接同一可信网络，用相机扫码。切换分析视图或更改统计条件会关闭分享。")
            if controls.button("立即停止分享", type="primary"):
                close_share(s)
                st.rerun()
            st.code(share.url, language=None)
        else:
            st.caption("仅在可信网络使用。链接有效 10 分钟，获得链接且能连接本机的人都可查看。已下载的文件不会随链接失效。")
            ips = lan_addresses()
            if ips:
                ip = st.selectbox("选择与手机同网的电脑地址", ips)
                if st.button("开启扫码查看", type="primary", disabled=not allowed):
                    try:
                        s.phone_share = BriefShare(ip, html)
                    except (OSError, ValueError):
                        st.warning("当前地址无法使用，请检查网络或下载简报文件。")
                    else:
                        st.rerun()
            else:
                st.write("未找到局域网地址。可直接下载简报，或连接可信无线网络后刷新。")
