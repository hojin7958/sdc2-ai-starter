"""Keep per-device secrets, builds and receipts outside the checkout."""
import hashlib
import json
import os
import re
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOME = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "SDC2-Starter"
SLOT = 786432
STOCK = "SDC2 V1.2.0"
PROBE = "SDC2 Probe V0.1"
PREFIX = "SDC2 Starter V"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def profile(name):
    require(bool(re.fullmatch(r"[a-z][a-z0-9_-]{0,23}", name)), "프로필은 영문 소문자로 시작하세요.")
    return HOME / "devices" / ("unit-" + name)


def store(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix("." + secrets.token_hex(8) + ".tmp")
    with tmp.open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def encoded(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, indent=2).encode("utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def key_for(folder, create=False):
    path = folder / "device.key"
    if create and not path.exists():
        require(not (folder / "state.json").exists() and not (folder / "recovery").exists(),
                "이 기기의 원래 키를 찾아야 합니다. 새로 생성하지 않습니다.")
        folder.mkdir(exist_ok=True, parents=True)
        with path.open("xb") as f:
            f.write(secrets.token_bytes(32))
    data = path.read_bytes()
    require(len(data) == 32 and any(data), "기기 키가 손상됐습니다.")
    return data
