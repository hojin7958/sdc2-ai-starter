"""One explicit LAN peer. No discovery, redirects, background polling or POST retries."""
import ctypes
import html
import http.client
import ipaddress
import os
import re
import secrets
import shutil
import socket
import subprocess
import time

from .images import number
from .local import PREFIX, PROBE, STOCK, digest, require, store

NETWORKS = [ipaddress.ip_network(prefix) for prefix in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
OFFLINE = (OSError, http.client.HTTPException)


def parse_status(raw):
    lines = raw.decode("ascii").strip().splitlines()
    if lines == [STOCK]:
        return {"version": STOCK}
    if len(lines) == 2 and lines[0] == PROBE:
        require(lines[1] == "RETURN ARMED", "시험 앱 복귀 예약 실패. LCD를 기록하고 중지하세요.")
        return {"version": PROBE, "mode": lines[1]}
    require(len(lines) == 3 and lines[0].startswith(PREFIX) and lines[1] in ("STARTING", "AUTONOMOUS"),
            "지원 대상이 아닙니다. 순정 SDC2 V1.2.0과 이 프로젝트의 앱만 지원합니다.")
    number(lines[0][len(PREFIX):])
    fields = dict(kv.split("=", 1) for kv in lines[2].split())
    require(set(fields) == {"boot", "seq", "frames", "utc", "slot", "previous", "recovery_ok"}
            and re.fullmatch("[0-9a-f]{32}", fields["boot"]) and fields["slot"] in ("0", "1")
            and fields["recovery_ok"] in ("0", "1"), "상태 형식 오류")
    for k in ("seq", "frames", "utc"):
        fields[k] = int(fields[k])
        require(0 <= fields[k] <= 0xffffffff, "상태 값 오류")
    if fields["previous"] not in ("stock", "invalid"):
        number(fields["previous"])
    return dict(fields, version=lines[0], mode=lines[1])


class Device:
    def __init__(self, address):
        peer = ipaddress.IPv4Address(address)
        require(any(peer in n for n in NETWORKS), "같은 LAN의 사설 IPv4 주소만 지원합니다.")
        self.ip = str(peer)

    def identity(self):
        # Only an accidental-target guard. ARP cannot authenticate the factory app.
        require(os.name == "nt", "기기 식별은 Windows에서 지원합니다.")
        buf = ctypes.create_string_buffer(8)
        size = ctypes.c_ulong(8)
        address = int.from_bytes(socket.inet_aton(self.ip), "little")
        rc = ctypes.windll.iphlpapi.SendARP(ctypes.c_ulong(address), 0, buf, ctypes.byref(size))
        require(rc == 0 and size.value == 6 and any(buf.raw[:6]) and not buf.raw[0] & 1,
                "같은 LAN에서 기기 주소를 확인하지 못했습니다. 전송 중지")
        return digest(b"sdc2-unit:" + buf.raw[:6])

    def request(self, path, body=None, *, limit=512, size=None, mime="application/octet-stream"):
        reading = body is None
        require(path in (("/version", "/javascript.js") if reading else ("/firmware", "/update_ota", "/return")),
                "허용되지 않은 경로")
        con = http.client.HTTPConnection(self.ip, timeout=5 if reading else 150)
        try:
            headers = {"Connection": "close", "Cache-Control": "no-cache"}
            if not reading:
                headers.update({"Content-Type": mime, "Content-Length": str(size if size else len(body))})
            con.request("GET" if reading else "POST", path, body=body, headers=headers)
            response = con.getresponse()
            require(response.status == 200, f"HTTP {response.status}. 기기 상태부터 확인하세요.")
            data = response.read(limit + 1)
            require(len(data) <= limit, "응답 길이 한도 초과")
            if response.getheader("Content-Length") is not None:
                require(len(data) == int(response.getheader("Content-Length")), "응답이 잘렸습니다.")
            return data
        finally:
            con.close()

    def sample(self):
        raw = self.request("/version")
        return parse_status(raw), self.identity()

    def stable(self):
        for i in range(3):
            if i:
                time.sleep(1)
            status, unit = self.sample()
            marker = (unit, status["version"], status.get("boot"), status.get("mode"))
            if i:
                require(marker == previous, "3회 조회 중 기기 또는 부팅 상태가 변경됐습니다.")
            previous = marker
        return status, unit

    def factory(self, name, data):
        boundary = secrets.token_hex(24)
        form = (f'--{boundary}\r\nContent-Disposition: form-data; name="update"; filename="{name}"\r\n'
                'Content-Type: application/octet-stream\r\n\r\n').encode()
        return self.request("/update_ota", form + data + f"\r\n--{boundary}--\r\n".encode(),
                            mime="multipart/form-data; boundary=" + boundary, limit=4096)


def diagnose(peer, folder):
    status, unit = peer.stable()
    print(status["version"], "3/3", "기기 식별값", unit[:12])
    report = "자체 앱에서는 순정 페이지 검사를 생략합니다."
    if status["version"] == STOCK:
        try:
            js = peer.request("/javascript.js", limit=128 * 1024)
            tools = shutil.which("node")
            if tools:
                result = subprocess.run([tools, "--check", "-"], input=js, capture_output=True, timeout=8)
                result = "구문 통과" if result.returncode == 0 else "구문 오류 또는 잘림"
            else:
                result = "Node.js 없음. 구문 미확인"
            report = f"스크립트 {len(js):,}바이트 · {result}"
        except (*OFFLINE, ValueError, subprocess.TimeoutExpired):
            report = "스크립트 수신 실패 또는 길이 불일치. 네트워크 원인은 별도 확인"
    # No remote code, credentials or forms in the HTML. Rerun diagnose for a fresh snapshot.
    page = f"""<!doctype html><html lang="ko"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SDC2 상태 확인</title><style>body{{background:#0b1920;color:#f5fcf9;font:18px/1.65 system-ui;
max-width:36em;margin:10vh auto;padding:1em}}strong{{color:#70e6c4}}</style>
<strong>SDC2 · 읽기 전용</strong><h1>{html.escape(status['version'])}</h1>
<p>{time.strftime('%Y-%m-%d %H:%M:%S')} · {peer.ip} · 버전 조회 3회 성공</p>
<p>{report}</p><hr><p>저장한 조회 결과입니다. 새 상태는 diagnose 명령으로 확인하세요.
이 페이지에서는 설정 변경과 업로드를 할 수 없습니다.</p></html>"""
    store(folder / "status.html", page.encode())
    print(report, folder / "status.html")
