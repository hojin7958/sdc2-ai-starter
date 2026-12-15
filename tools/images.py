"""ESP-IDF single app checks. Never accept a bootloader, a filesystem or a merged flash."""
import hashlib
import hmac
import re
import struct

from .local import SLOT, PROBE, PREFIX, digest, encoded, key_for, read, require

PROJECT = {"probe": b"sdc2_probe", "starter": b"sdc2_starter"}


def number(version):
    require(bool(re.fullmatch(r"0\.[1-9][0-9]{0,3}", version)), "버전은 0.1부터 0.9999까지입니다.")
    return int(version[2:])


def app_length(data):
    require(288 < len(data) <= SLOT, "앱 크기 오류. 최대 786,432바이트입니다.")
    require(data[0] == 0xE9 and 1 <= data[1] <= 16 and data[12:14] == b"\x0c\x00",
            "ESP32-C2 전용 앱이 아닙니다.")
    require(data[23] == 1 and data[32:36] == bytes.fromhex("3254cdab"), "앱 헤더 오류")
    pos, checksum = 24, 239
    for i in range(data[1]):
        require(pos + 8 <= len(data), "잘린 세그먼트")
        addr, size = struct.unpack_from("<II", data, pos)
        pos += 8
        require(size % 4 == 0 and pos + size <= len(data) and (i or size >= 256),
                "세그먼트 길이 오류")
        for byte in data[pos:pos + size]:
            checksum ^= byte
        pos += size
    end = pos | 15
    require(end + 33 <= len(data) and data[end] == checksum, "체크섬 오류")
    require(hashlib.sha256(data[:end + 1]).digest() == data[end + 1:end + 33], "내장 SHA-256 오류")
    return end + 33


def field(data, start):
    return data[start:start + 32].split(b"\0")[0]


def verify(data, kind, version, key):
    number(version)
    require(app_length(data) == len(data), "앱 뒤에 불필요한 데이터가 있습니다.")
    require(data[2:4] == b"\x02\x2f" and data[212] == 16 and
            struct.unpack_from("<I", data, 24)[0] == 0x3C080020, "플래시 또는 MMU 설정 오류")
    require(field(data, 80) == PROJECT[kind] and field(data, 48) == version.encode(), "프로젝트 또는 버전 불일치")
    require(b"/version" in data, "상태 조회 기능 누락")
    if kind == "probe":
        require(version == "0.1" and PROBE.encode() in data and b"RETURN ARMED" in data,
                "시험 앱이 아닙니다.")
    else:
        require((PREFIX + version).encode() in data and b"/firmware" in data and b"/return" in data
                and len(key) == 32 and any(key) and key in data, "기기 키 또는 복구 기능 불일치")
    return digest(data)


def seal(key, obj):
    return hmac.digest(key, b"sdc2-release:" + encoded(obj), "sha256").hex()


def load_release(folder, kind):
    key = key_for(folder)
    meta = read(folder / (kind + ".json"))
    signature = meta.pop("signature")
    require(hmac.compare_digest(seal(key, meta), signature) and meta["kind"] == kind,
            "빌드 기록이 변경됐습니다.")
    data = (folder / meta["name"]).read_bytes()
    require(verify(data, kind, meta["version"], key) == meta["sha256"] and len(data) == meta["bytes"],
            "빌드 이후 파일이 바뀌었습니다.")
    if kind == "starter":
        require(digest((folder / "preview.png").read_bytes()) == meta["preview"], "미리보기가 바뀌었습니다. 다시 빌드하세요.")
    return meta, data
