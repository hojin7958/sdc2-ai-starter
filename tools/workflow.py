"""A prepared action can send one write. Interrupted actions resume observation only."""
import hmac
import secrets
import time

from . import transfer
from .device import OFFLINE
from .images import load_release, number
from .local import PREFIX, PROBE, STOCK, digest, encoded, key_for, read, require, store


def write_record(folder, name, obj):
    sig = hmac.digest(key_for(folder), name.encode() + encoded(obj), "sha256").hex()
    store(folder / name, encoded({"data": obj, "sig": sig}))


def record(folder, name):
    obj = read(folder / name)
    sig = hmac.digest(key_for(folder), name.encode() + encoded(obj["data"]), "sha256").hex()
    require(hmac.compare_digest(sig, obj["sig"]), "작업 기록이 변경됐습니다.")
    return obj["data"]


def state_for(folder, unit):
    if not (folder / "state.json").exists():
        return {"unit": unit}
    state = record(folder, "state.json")
    require(state["unit"] == unit, "등록한 기기와 다릅니다. 기기별로 다른 프로필을 쓰세요.")
    return state


def save(folder, state):
    write_record(folder, "state.json", state)


def snapshot(status):
    return {k: status.get(k) for k in ("version", "mode", "boot", "slot", "previous", "recovery_ok")}


def check_live(status):
    require(status["version"].startswith(PREFIX) and status["mode"] == "AUTONOMOUS" and status["frames"] > 0,
            "이 프로젝트의 시계 앱이 정상 부팅된 뒤 진행하세요.")


def check_stock_copy(state, info):
    if info["backup_kind"] == "stock":
        require(state.get("stock_sha") == info["backup"], "첫 설치 후 기록한 순정 슬롯과 다릅니다.")


def prepare(peer, folder, kind, *, full=False, wired=False, overwrite=False):
    (folder / "plan.json").unlink(missing_ok=True)
    status, unit = peer.stable()
    key = key_for(folder)
    state = state_for(folder, unit)
    require(not state.get("pending"), "미확인 작업이 있습니다. 먼저 observe로 확인하세요.")
    require(kind == "restore" or not state.get("lcd_due"), "이전 설치의 화면과 재부팅 검사를 마치세요.")
    current = status["version"]
    factory = current == STOCK
    plan = dict(ip=peer.ip, unit=unit, current=current, before=snapshot(status), kind=kind,
                factory=factory, salt=secrets.token_hex(8), full=full, wired=wired)
    if factory:
        require(kind in ("probe", "starter"), "순정 상태에서 복귀 요청은 할 수 없습니다.")
        require(kind == "probe" or state.get("trial") == "passed",
                "시험 앱 실행, 순정 버전 복귀 및 LCD 확인을 먼저 완료하세요.")
        plan.update(backup_kind="unavailable", recovery="순정 OTA 전에는 앱 백업 및 복귀 보장 불가")
    else:
        check_live(status)
        require(kind in ("starter", "restore") and state.get("active") == current,
                "이 프로필에서 정상 설치를 확인한 버전이 아닙니다.")
    image = None
    if kind != "restore":
        meta, image = load_release(folder, kind)
        if not factory:
            require(number(meta["version"]) > number(current[len(PREFIX):]), "더 높은 버전으로 빌드하세요.")
        plan.update(meta, target=PROBE if kind == "probe" else PREFIX + meta["version"])
    if not factory:
        if status["previous"] == "stock" and kind == "starter":
            require(overwrite, "순정 슬롯이 사라집니다. 별도 확인 후 --replace-stock이 필요합니다.")
        info = transfer.backup(peer, status, unit, folder, key, retry=state.get("retry"), image=image)
        check_stock_copy(state, info)
        plan.update(info)
        plan["recovery"] = status["previous"]
        if kind == "restore":
            require(status["recovery_ok"] == "1" and info["backup_kind"] != "partial",
                    "복구 슬롯 무결성 검사 실패")
            target = STOCK if status["previous"] == "stock" else PREFIX + status["previous"]
            plan.update(target=target, name="inactive slot", bytes=info["backup_bytes"], sha256=info["backup_app"])
        current_status, other = peer.sample()
        require(other == unit and snapshot(current_status) == plan["before"] and
                current_status["seq"] == status["seq"] + 2, "전송 준비 중 기기 상태 변경")
        plan["seq"] = current_status["seq"]
    plan["created"] = int(time.time())
    plan["state"] = digest(encoded(state))
    write_record(folder, "plan.json", plan)
    return plan


def ticket(plan):
    return digest(encoded(plan))[:16]


def summary(plan):
    lines = [
        f"대상 {plan['ip']} · 식별값 {plan['unit'][:12]} · {plan['current']} → {plan['target']}",
        f"파일 {plan['name']} · {plan['bytes']:,}바이트", "SHA-256 " + plan["sha256"],
        "비활성 슬롯 백업 " + plan["backup_kind"] + " " + plan.get("backup", ""),
        "복구 대상 또는 제한 " + plan["recovery"],
    ]
    if plan["factory"]:
        lines += ["사용자 진술 기준 전체 백업 %s / 유선 복구 %s" %
                  tuple("있음" if plan[k] else "미확인" for k in ("full", "wired")),
                  "순정 OTA는 암호화되지 않습니다. 초기 부팅 실패 시 무선 복구가 불가능할 수 있습니다."]
    if plan["kind"] == "starter" and plan["backup_kind"] == "stock":
        lines.append("순정 슬롯을 덮어씁니다. 이후 기기에서 순정으로 바로 돌아갈 수 없습니다.")
    if plan["backup_kind"] == "partial":
        lines.append(f"중단 위치 {plan['offset']}바이트. 동일 파일로 처음부터 다시 씁니다.")
    lines.append("이 작업에만 유효한 승인 번호 " + ticket(plan) + " (10분)")
    return "\n".join(lines)


def apply(peer, folder, approval, *, risk=False, design_ok=False):
    plan = record(folder, "plan.json")
    require(approval and hmac.compare_digest(ticket(plan), approval), "해당 작업의 승인 번호가 필요합니다.")
    require(0 <= time.time()-plan["created"] <= 600, "승인이 만료됐습니다. 다시 준비하세요.")
    require(plan["ip"] == peer.ip, "승인 대상 IP 변경")
    require(not plan["factory"] or risk, "순정 OTA와 복구 한계에 대한 별도 사용자 확인이 필요합니다.")
    require(plan["kind"] != "starter" or design_ok, "미리보기 확인이 필요합니다.")
    key = key_for(folder)
    state = state_for(folder, plan["unit"])
    require(digest(encoded(state)) == plan["state"] and not state.get("pending"), "작업 상태가 변경됐습니다.")
    kind = plan["kind"]
    if kind != "restore":
        meta, image = load_release(folder, kind)
        require(all(plan[k] == v for k, v in meta.items()), "승인 이후 빌드가 바뀌었습니다.")
    if not plan["factory"]:
        stem = folder / "recovery" / (plan["backup_kind"] + "-" + plan["backup"])
        require(digest(stem.with_suffix(".slot").read_bytes()) == plan["backup"], "승인 후 백업 변경")
        if plan["backup_kind"] != "partial":
            require(digest(stem.with_suffix(".bin").read_bytes()) == plan["backup_app"], "백업 앱 변경")
    status, unit = peer.stable()
    require(unit == plan["unit"] and snapshot(status) == plan["before"] and status.get("seq") == plan.get("seq"),
            "기기, 부팅 ID, 복구 슬롯 또는 순번 변경. 전송 취소")
    require(0 <= time.time()-plan["created"] <= 600, "전송 준비 중 승인이 만료됐습니다.")
    # Invalidate before sending, including when the OS drops the final acknowledgement.
    state["pending"] = plan
    if kind == "probe":
        state["trial"] = "sent"
    save(folder, state)
    (folder / "plan.json").unlink()
    try:
        if plan["factory"]:
            peer.factory(plan["name"], image)
        elif kind == "restore":
            transfer.select_previous(peer, status, key)
        else:
            transfer.send_app(peer, status, key, image, plan["backup"])
    except (*OFFLINE, ValueError):
        print("최종 전송 응답 미확인. 재전송 없이 상태만 확인합니다.")
    return observe(peer, folder)


def observe(peer, folder, *, seconds=None):
    state = record(folder, "state.json")
    plan = state.get("pending")
    require(plan, "진행 중인 작업이 없습니다. status로 확인하세요.")
    trial = plan["kind"] == "probe"
    deadline = time.monotonic() + (seconds if seconds is not None else (240 if trial else 100))
    while time.monotonic() < deadline:
        time.sleep(3)
        try:
            status, unit = peer.sample()
            require(unit == plan["unit"], "다른 기기입니다. 중지합니다.")
            version = status["version"]
            if trial and version == PROBE:
                if state["trial"] != "armed":
                    state["trial"] = "armed"
                    save(folder, state)
                    print("RETURN ARMED · LCD에서 BOOT OK를 확인하세요.", flush=True)
                continue
            if trial and state["trial"] != "armed":
                continue
            if version != (STOCK if trial else plan["target"]):
                continue
            if version == STOCK:
                again, other = peer.stable()
                require(other == unit and again["version"] == STOCK, "순정 복귀 미확인")
                state["trial"] = "returned" if trial else "idle"
                state.pop("active", None)
                state.pop("lcd_due", None)
            else:
                if status["mode"] != "AUTONOMOUS" or not status["frames"]:
                    continue
                old = plan["before"]
                require(status["boot"] != old["boot"] and status["slot"] != old["slot"]
                        and status["recovery_ok"] == "1", "새 부팅 또는 복구 슬롯 미확인")
                expected = "stock" if plan["factory"] else plan["current"][len(PREFIX):]
                require(status["previous"] == expected, "직전 앱 불일치")
                if plan["factory"]:
                    info = transfer.backup(peer, status, unit, folder, key_for(folder))
                    require(info["backup_kind"] == "stock", "순정 백업 미확인")
                    state["stock_sha"] = info["backup"]
                    state["trial"] = "used"
                state.update(active=version, lcd_due=status["boot"], slot=status["slot"])
            state.pop("pending")
            state.pop("retry", None)
            save(folder, state)
            print(version, "응답 확인. LCD 확인은 별도입니다.")
            return
        except OFFLINE:
            continue
    raise ValueError("확인 시간 초과. 재전송하지 마세요. IP와 LCD를 확인한 뒤 observe를 사용하세요.")


def confirm(peer, folder, *, probe_lcd=False, stock_lcd=False, clock_lcd=False):
    status, unit = peer.stable()
    state = state_for(folder, unit)
    require(not state.get("pending"), "먼저 observe로 결과를 확인하세요.")
    if status["version"] == STOCK:
        require(state.get("trial") == "returned" and probe_lcd and stock_lcd,
                "RETURN ARMED, 순정 응답, LCD 두 화면 확인이 필요합니다.")
        state["trial"] = "passed"
    else:
        check_live(status)
        require(clock_lcd and state.get("lcd_due") and state["lcd_due"] != status["boot"]
                and state["active"] == status["version"] and state["slot"] == status["slot"]
                and abs(time.time()-status["utc"]) <= 120 and status["recovery_ok"] == "1",
                "전원 재연결 후 같은 버전, 새 부팅 ID, 시각, 화면 및 복구 슬롯을 확인하세요.")
        state.pop("lcd_due")
    save(folder, state)
    print("기기 확인 기록을 저장했습니다.")


def reconcile(peer, folder, approval):
    """Explicitly close a stalled attempt. This function cannot write to the device."""
    state = record(folder, "state.json")
    plan = state.get("pending")
    require(plan and approval == ticket(plan), "중단 작업의 원래 승인 번호가 필요합니다.")
    require(time.time() - plan["created"] > 600, "아직 전송 또는 재부팅 중일 수 있습니다.")
    status, unit = peer.stable()
    require(unit == plan["unit"] and status["version"] == plan["current"],
            "직전 버전이 안정적으로 동작하는 경우에만 정리할 수 있습니다.")
    if plan["factory"]:
        state["trial"] = "idle"
    else:
        check_live(status)
        require(status["slot"] == plan["before"]["slot"], "실행 슬롯이 다릅니다.")
        if status["recovery_ok"] == "0":
            require(plan["backup_kind"] == "starter" and plan["kind"] == "starter",
                    "순정 슬롯 또는 미확인 손상입니다. 추가 쓰기 중지")
            state["retry"] = plan
    state.pop("pending")
    save(folder, state)
    print("기존 작업을 종료했습니다. 쓰기는 실행하지 않았습니다. 원인 확인 후 새로 준비하고 승인받으세요.")
