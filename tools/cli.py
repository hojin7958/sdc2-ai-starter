"""Windows entry point. Network commands always take one explicit device IP."""
import argparse
from contextlib import contextmanager
import http.client
import os
import subprocess
import sys

from cryptography.exceptions import InvalidTag

from . import transfer, workflow
from .build import build
from .design import render
from .device import Device, diagnose
from .images import load_release
from .local import HOME, encoded, key_for, profile, require


@contextmanager
def exclusive():
    # A second console or agent must not reuse an approval while the first is sending.
    import msvcrt
    HOME.mkdir(exist_ok=True, parents=True)
    with (HOME / "session.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as err:
            raise ValueError("다른 SDC2 작업이 진행 중입니다.") from err
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def arguments():
    parser = argparse.ArgumentParser(prog="sdc2.cmd", description="SDC2 AI Starter · 로컬 작업은 기기에 접속하지 않습니다.")
    parser.add_argument("--unit", default="desk", help="기기별 별칭 (기본 desk)")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("preview", help="240×240 PNG 생성").add_argument("--design")
    compile_ = actions.add_parser("build", help="업로드 없이 빌드 및 검사")
    compile_.add_argument("kind", choices=("probe", "starter"))
    compile_.add_argument("--version", default="0.1")
    compile_.add_argument("--design")
    actions.add_parser("verify", help="로컬 빌드 재검증").add_argument("kind", choices=("probe", "starter"))
    actions.add_parser("test", help="기기 없는 모의시험")
    actions.add_parser("audit", help="공개 파일 검사").add_argument("--pack", action="store_true")
    for name, about in (("diagnose", "버전 3회 및 순정 JS 진단"), ("status", "현재 상태 1회 조회"),
                        ("prepare", "쓰기 전 검사와 작업 번호 발급"), ("apply", "승인받은 작업 1회 실행"),
                        ("observe", "중단 후 결과만 조회"), ("confirm", "사용자 LCD 확인 기록"),
                        ("backup", "자체 앱의 반대쪽 슬롯 백업"), ("reconcile", "미확인 작업 종료")):
        action = actions.add_parser(name, help=about)
        action.add_argument("--ip", required=True, help="기기의 사설 IPv4 주소")
        if name == "prepare":
            action.add_argument("kind", choices=("probe", "starter", "restore"))
            action.add_argument("--full-backup", action="store_true")
            action.add_argument("--wired-recovery", action="store_true")
            action.add_argument("--replace-stock", action="store_true")
        if name in ("apply", "reconcile"):
            action.add_argument("--approve", required=True)
        if name == "apply":
            action.add_argument("--risk-ack", action="store_true")
            action.add_argument("--design-ok", action="store_true")
        if name == "confirm":
            for label in ("probe", "stock", "clock"):
                action.add_argument("--" + label + "-lcd", action="store_true")
    return parser.parse_args()


def main(a):
    folder = profile(a.unit)
    if a.action == "preview":
        if (folder / "state.json").exists():
            state = workflow.record(folder, "state.json")
            require(not state.get("pending") and not state.get("retry"), "미확인 전송을 먼저 확인하세요.")
        print(render(folder, a.design))
    elif a.action == "build":
        build(folder, a.kind, a.version, a.design)
    elif a.action == "verify":
        print(encoded(load_release(folder, a.kind)[0]).decode())
    elif a.action == "test":
        subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-v"], check=True)
    elif a.action == "audit":
        from .audit import audit
        audit(a.pack)
    else:
        peer = Device(a.ip)
        if a.action == "diagnose":
            diagnose(peer, folder)
        elif a.action == "status":
            status, unit = peer.sample()
            state = workflow.state_for(folder, unit)
            print(encoded(status).decode(), "기기 식별값", unit[:12])
            if state.get("pending"):
                print("미확인 작업", workflow.ticket(state["pending"]), "· observe로 확인")
            if state.get("lcd_due"):
                print("전원 재연결 및 LCD 확인 대기")
            print("시험 단계", state.get("trial", "idle"))
        elif a.action == "prepare":
            plan = workflow.prepare(peer, folder, a.kind, full=a.full_backup,
                                    wired=a.wired_recovery, overwrite=a.replace_stock)
            print(workflow.summary(plan))
        elif a.action == "apply":
            workflow.apply(peer, folder, a.approve, risk=a.risk_ack, design_ok=a.design_ok)
        elif a.action == "observe":
            workflow.observe(peer, folder)
        elif a.action == "confirm":
            workflow.confirm(peer, folder, probe_lcd=a.probe_lcd, stock_lcd=a.stock_lcd, clock_lcd=a.clock_lcd)
        elif a.action == "backup":
            status, unit = peer.stable()
            workflow.check_live(status)
            state = workflow.state_for(folder, unit)
            require(state.get("active") == status["version"] and not state.get("pending"), "설치 확인부터 완료하세요.")
            print(transfer.backup(peer, status, unit, folder, key_for(folder)))
        elif a.action == "reconcile":
            workflow.reconcile(peer, folder, a.approve)


if __name__ == "__main__":
    args = arguments()
    try:
        require(os.name == "nt", "Windows에서 실행하세요.")
        with exclusive():
            main(args)
    except InvalidTag:
        sys.exit("백업 인증 실패. 쓰기 중지")
    except (ValueError, OSError, KeyError, http.client.HTTPException, subprocess.SubprocessError) as exc:
        sys.exit(f"중지 · {exc}")
