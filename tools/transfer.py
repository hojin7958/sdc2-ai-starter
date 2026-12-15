"""Authenticated inactive-slot reads, encrypted writes and explicit slot selection."""
import hashlib
import hmac
import secrets
import struct
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .images import PROJECT, app_length, field, verify
from .local import SLOT, digest, require, store

CHUNK = 2048


def _header(status, key, data=None, old_hash=None):
    n = status["seq"] + 1
    require(n <= 0xffffffff, "순번 범위를 초과했습니다.")
    saving = data is None
    payload = struct.pack(">16sI4s16sI32s32s", bytes.fromhex(status["boot"]), n,
                          b"SAVE" if saving else b"LOAD", secrets.token_bytes(16),
                          SLOT if saving else len(data),
                          bytes(32) if saving else hashlib.sha256(data).digest(),
                          bytes(32) if saving else bytes.fromhex(old_hash))
    header = payload + hmac.digest(key, payload, "sha256")
    return header, AESGCM(hmac.digest(key, b"OTA6" + header, "sha256"))


def read_slot(peer, status, key):
    header, cipher = _header(status, key)
    size = SLOT + SLOT // CHUNK * 16
    raw = peer.request("/firmware", header, limit=size)
    require(len(raw) == size, "백업 전송 중단")
    return b"".join(cipher.decrypt((n * CHUNK).to_bytes(12, "big"), raw[i:i+CHUNK+16], None)
                    for n, i in enumerate(range(0, size, CHUNK+16)))


def send_app(peer, status, key, data, old_hash):
    header, cipher = _header(status, key, data, old_hash)

    def blocks():
        yield header
        for start in range(0, len(data), CHUNK):
            time.sleep(0.055)
            yield cipher.encrypt(start.to_bytes(12, "big"), data[start:start+CHUNK], None)

    total = len(header) + len(data) + 16 * ((len(data) + CHUNK - 1) // CHUNK)
    require(peer.request("/firmware", blocks(), size=total) == b"REBOOT", "재부팅 응답 미확인")


def select_previous(peer, status, key):
    body = struct.pack(">16sI", bytes.fromhex(status["boot"]), status["seq"] + 1) + b"RETURN_TO_STOCK"
    require(peer.request("/return", body + hmac.digest(key, body, "sha256")) == b"RETURN REQUESTED",
            "복귀 응답 미확인")


def interrupted_at(raw, image, original):
    if len(raw) != SLOT or len(original) != SLOT:
        return None
    for end in range(CHUNK, len(image), CHUNK):
        if raw[end-CHUNK:end] != image[end-CHUNK:end]:
            break
        boundary = (end+4095) & ~4095
        if (raw[end:boundary] == b"\xff" * (boundary-end) and raw[boundary:] == original[boundary:]
                and raw != original):
            return end
    return None


def preserve(folder, name, data):
    path = folder / "recovery" / name
    if not path.exists():
        store(path, data)
    require(path.read_bytes() == data, "기존 백업이 손상됐습니다. 덮어쓰지 않습니다.")


def backup(peer, status, unit, folder, key, *, retry=None, image=None):
    """Two independent authenticated reads. A partial slot is never a boot target."""
    require(status["mode"] == "AUTONOMOUS", "부팅 완료 후 진행하세요.")
    raw = read_slot(peer, status, key)
    second, other = peer.sample()
    require(other == unit and second["boot"] == status["boot"] and second["seq"] == status["seq"]+1,
            "백업 도중 기기, 부팅 ID 또는 순번이 변경됐습니다.")
    require(raw == read_slot(peer, second, key), "두 번 읽은 백업이 다릅니다.")
    sha = digest(raw)
    if status["recovery_ok"] != "1":
        preserve(folder, f"partial-{sha}.slot", raw)
        require(retry and image and retry["kind"] == "starter" and retry["sha256"] == digest(image)
                and retry["backup_kind"] == "starter" and retry["unit"] == unit
                and retry["current"] == status["version"], "손상된 슬롯입니다. 자동 복구를 중지합니다.")
        source = folder / "recovery" / ("starter-" + retry["backup"] + ".slot")
        original = source.read_bytes()
        require(digest(original) == retry["backup"] and len(original) == SLOT,
                "중단 전 원본 슬롯 검증 실패")
        app = original[:app_length(original)]
        verify(app, "starter", field(app, 48).decode("ascii"), key)
        require(source.with_suffix(".bin").read_bytes() == app, "백업 앱 불일치")
        offset = interrupted_at(raw, image, original)
        require(offset, "중단 지점과 원본을 대조할 수 없습니다.")
        return dict(backup=sha, backup_kind="partial", offset=offset)
    end = app_length(raw)
    app = raw[:end]
    kind = "starter" if field(app, 80) == PROJECT["starter"] else "stock"
    if kind == "starter":
        verify(app, "starter", status["previous"], key)
    else:
        require(status["previous"] == "stock" and field(app, 80) != PROJECT["probe"], "순정 복구 앱 미확인")
    preserve(folder, f"{kind}-{sha}.slot", raw)
    preserve(folder, f"{kind}-{sha}.bin", app)
    return dict(backup=sha, backup_kind=kind, backup_bytes=end, backup_app=digest(app))
