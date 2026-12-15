# 처음 전원을 넣고 내 시계를 만들기까지

[처음으로](../README.md) · [기기 구분](hardware.md) · [오류와 복귀](recovery.md)

**한 번에 한 단계씩 진행합니다.** 기기 한 대의 진행 기록을 한 PC에서 유지합니다. 명령은 AI가 PowerShell에서 실행할 수 있습니다. 실제 화면을 보고 위험과 전송 여부를 결정하는 일은 구매자에게 맡깁니다.

## 진행표

| 단계와 목적 | AI가 할 일 | 구매자가 확인할 것 | 통과 예시 | 실패 시 멈출 지점 |
|---|---|---|---|---|
| 1. 순정 연결 | PC와 기기 IP 구분 안내 | LCD 안내로 Wi-Fi 등록, 공유기에서 주소 확인 | 순정 시계 표시 | 기기 주소가 불명확하면 접속 보류 |
| 2. 모델 확인 | 버전과 보드 단서 대조 | 제품과 순정 업데이트 화면의 SDC2 표기 | `SDC2 V1.2.0` | SDP, 다른 버전 또는 이미 개조한 기기는 제외 |
| 3. 통신 진단 | 버전 3회와 웹 스크립트 분리 검사 | 다른 관리자 탭 닫기 | `3/3`, 상태 HTML | 통신 불안정 시 전송 금지. JS만 잘리면 읽기 전용 결과 확인 |
| 4. 도구 준비 | Python·PlatformIO 설치와 모의시험 | 저장 경로와 여유 공간 | `Python 3.12`, `OK` | 설치 오류 해결 전 빌드 보류 |
| 5. 시험 앱 검사 | 빌드하고 내부 구조 및 해시 확인 | 파일 종류와 용량 | `probe`, `0.1`, SHA-256 | 검사 실패 시 이름 변경이나 강제 업로드 금지 |
| 6. 위험 판단 | 복구 수단과 전송 요약 보고 | 위험 이해와 이번 전송을 따로 확인 | 유효한 작업 번호 | 둘 중 하나라도 빠지면 여기까지 |
| 7. 시험 앱 실행 | 한 번 전송하고 자동 조회 | 전원 유지, 시험 화면 관찰 | LCD `BOOT OK`, 응답 `RETURN ARMED` | 오류가 뜨면 기록하고 추가 쓰기 중단 |
| 8. 원래 앱 확인 | 순정 버전 재조회 및 결과 기록 | 원래 LCD가 실제로 돌아옴 | `SDC2 V1.2.0`, `passed` | 두 화면 확인 또는 응답이 누락되면 설치 차단 |
| 9. 화면 제작 | 시계와 문구를 수정하고 PNG 생성 | 실제 크기 미리보기에서 문구와 색상 확인 | 240×240 PNG | 글자가 잘리면 문구나 크기 수정 |
| 10. 첫 설치 | 새 빌드 검사와 별도 승인 후 한 번 전송 | 최종 PNG, 대상, 위험 재확인 | `SDC2 Starter V0.1` | 시험 승인을 재사용하지 않음 |
| 11. 부팅 확인 | 상태·시각·복구 슬롯과 재부팅 결과 비교 | 시각과 문구, 전원 재연결 후 화면 확인 | `AUTONOMOUS`, `recovery_ok=1` | 시작 상태, 다른 버전, 시각 오류가 남으면 원인 확인 |
| 12. 다음 버전 | 이전 앱 백업·대조, 새 작업 준비 | 순정 덮어쓰기 영향과 복귀 경로 | 새 버전과 직전 앱 일치 | 백업 불일치나 손상 시 쓰기 중단 |

## 1~3. 주소와 모델 확인

설명서에 따라 순정 설정을 마친 뒤 PC와 기기를 같은 신뢰할 수 있는 LAN에 연결합니다. 초기 설정 화면에 표시되는 네트워크 이름과 접속 주소는 제품 안내를 따르세요. 게스트망 격리, 자주 바뀌는 주소, 회사 네트워크의 단말 간 차단을 확인합니다. 암호는 AI에게 보내지 않습니다.

```powershell
$ip = Read-Host '시계의 현재 사설 IPv4 주소'
curl.exe --noproxy "*" --max-time 5 "http://$ip/version"
```

`SDC2 V1.2.0`인지 직접 확인합니다. 단순히 웹 페이지가 보이거나 ping 결과가 있다는 이유로 진행하지 않습니다. 아래 명령을 쓰려면 최초 한 번 `setup`이 필요합니다. 터미널을 새로 열었다면 `$ip`도 다시 입력합니다.

```powershell
.\sdc2.cmd setup
.\sdc2.cmd diagnose --ip $ip
.\sdc2.cmd status --ip $ip
```

출력한 `status.html`은 마지막 조회 결과를 PC에서 읽는 화면입니다. 다시 확인하려면 `diagnose`를 실행합니다. Node.js가 설치되어 있으면 순정 JavaScript의 구문도 검사합니다. 기기에서 받은 스크립트를 실행하지 않습니다.

여러 기기를 관리할 때는 `.\sdc2.cmd --unit office diagnose --ip $ip`처럼 `--unit office`를 **명령 앞에** 붙입니다. 이후 빌드부터 복구까지 같은 별칭을 사용합니다. 기본 별칭은 `desk`입니다.

## 4~5. 기기를 바꾸지 않고 준비하기

```powershell
.\sdc2.cmd test
.\sdc2.cmd build probe
.\sdc2.cmd verify probe
```

`setup`은 uv로 Python 3.12 전용 환경을 만듭니다. 최초 빌드 때 고정 버전의 SDK를 설치합니다. 앱의 시작 헤더, ESP32-C2 칩 ID, 플래시 설정, 프로젝트, 버전, 세그먼트 길이, 체크섬, 내장 해시를 검사합니다. 검증된 앱 파일과 빌드 기록이 일치해야 다음 단계로 갈 수 있습니다.

> 저장 위치는 `%LOCALAPPDATA%\SDC2-Starter\devices\unit-desk`입니다. 키와 진행 기록을 보존하세요. PC를 바꿀 때는 키, 상태 기록, 빌드 기록과 앱 파일, 미리보기, recovery 폴더를 개인 보관 매체로 안전하게 옮깁니다. 새 PC에서 도구는 다시 설치하고 기존 빌드 작업 폴더와 가상환경은 복사하지 마세요. 새 키를 만들면 기존 시계의 인증 요청에 사용할 수 없습니다.

## 6. 업로드하기 전 멈추는 곳

```powershell
.\sdc2.cmd prepare probe --ip $ip
```

이 명령은 파일을 전송하지 않습니다. 이미 전체 플래시 사본이 있거나 유선 복구가 검증된 사람만 각각 `--full-backup`, `--wired-recovery`를 붙입니다. 이 옵션은 사용자 진술을 기록하며 백업을 자동으로 만들지 않습니다.

1. AI는 전송 대상, 현재 버전, 목표, 파일명, 크기, SHA-256, 복구 한계, 승인 번호를 읽어 줍니다. PC와 기기의 전원과 네트워크를 유지하세요.
2. 최초 앱이 실행되기 전 장애에는 무선 복구 수단이 없을 수 있습니다. 전체 백업과 유선 복구가 없다면 고장 시 사용할 수 없게 될 위험을 이해했는지 별도로 확인합니다. 걱정된다면 PC 미리보기 단계에서 끝내도 됩니다.
3. 구매자는 **이번 파일을 해당 기기에 한 번 전송해도 되는지** 답합니다. 승인하지 않으면 여기서 종료합니다. 10분이 지났거나 대상이 달라지면 다시 준비하고 새 승인을 받습니다.

## 7~8. 시험 앱 한 번 실행 후 원상 복귀 확인

**다음 명령은 실제로 기기에 씁니다.** 위험과 전송을 모두 확인한 경우에만 AI가 이번에 발급한 번호를 넣습니다. 아래의 입력은 사람이 직접 실행할 때의 예시입니다.

```powershell
$approval = Read-Host '이번 시험 앱 전송을 승인한 작업 번호'
.\sdc2.cmd apply --ip $ip --approve $approval --risk-ack
```

- 전송 뒤 약 4분까지 관찰합니다. LCD의 `BOOT OK`와 남은 시간, PC의 `RETURN ARMED`를 확인하세요. 복귀 예약 뒤 약 180초가 지나면 원래 앱으로 재부팅합니다. 기기가 꺼지거나 Wi-Fi가 잠시 끊겨도 다시 업로드하지 마세요.
- 원래 LCD와 순정 버전이 모두 돌아와야 합니다. 시험 중 화면을 못 봤다면 확인했다고 기록하지 마세요. 터미널이 중간에 종료되었다면 [결과만 이어서 확인](recovery.md)합니다.
- 구매자가 시험 화면과 복귀 화면을 둘 다 확인한 경우에만 아래 명령을 실행합니다.

```powershell
.\sdc2.cmd confirm --ip $ip --probe-lcd --stock-lcd
.\sdc2.cmd status --ip $ip
```

`시험 단계 passed`가 표시되어야 첫 설치를 진행할 수 있습니다. 실기기 관찰 기록이 누락되면 AI가 기록을 편집해 단계를 건너뛰면 안 됩니다.

## 9~10. 내 화면을 만들고 첫 설치하기

[설정 예제와 변경 방법](../examples/README.md)을 참고합니다. 아래에서는 공개 예제를 복사해 내 PC에만 저장합니다. 기존 설정이 있으면 그대로 둡니다.

```powershell
$design = Join-Path $env:LOCALAPPDATA 'SDC2-Starter\my-clock.json'
if (-not (Test-Path -LiteralPath $design)) { Copy-Item .\examples\clock.json $design }
.\sdc2.cmd preview --design $design
.\sdc2.cmd build starter --version 0.1 --design $design
.\sdc2.cmd verify starter
.\sdc2.cmd prepare starter --ip $ip
```

AI가 빌드 결과와 함께 생성한 `preview.png`를 보여줍니다. 최종 디자인과 순정 OTA 위험을 확인하고, 새 전송 요약에 **별도 승인**을 받습니다. 이전 시험 번호는 쓸 수 없습니다.

```powershell
$approval = Read-Host '이번 시계 앱 설치를 승인한 작업 번호'
.\sdc2.cmd apply --ip $ip --approve $approval --risk-ack --design-ok
```

도구가 자체 앱의 부팅을 확인한 뒤 반대쪽에 남은 순정 앱 영역을 두 번 읽어 PC에 보관합니다. 이 시점에 백업이 실패하면 전송을 반복하지 말고 `observe`로 결과 확인을 이어갑니다.

## 11. 전원 재연결까지 확인하기

```powershell
.\sdc2.cmd status --ip $ip
```

부팅 초기에는 `STARTING`일 수 있습니다. 최소 약 15초 뒤 `AUTONOMOUS`, 증가하는 `frames`, `recovery_ok=1`, 올바른 한국 시각과 문구를 확인합니다. `utc`는 초 단위의 유닉스 시각입니다. 자동 확인이 끝나고 백업이나 쓰기가 진행되지 않을 때만 전원을 다시 연결합니다. 공유기에서 변경된 IP를 확인하고 새 부팅과 같은 버전, 시각 및 화면을 확인합니다.

```powershell
.\sdc2.cmd status --ip $ip
.\sdc2.cmd confirm --ip $ip --clock-lcd
```

## 12. 다음 앱 설치 또는 복귀

```powershell
.\sdc2.cmd backup --ip $ip
.\sdc2.cmd build starter --version 0.2 --design $design
.\sdc2.cmd verify starter
```

첫 자체 업데이트에서 **기기에 남은 순정 앱을 덮어쓰면 PC 백업이 있어도 버튼 하나로 순정으로 돌아갈 수 없습니다.** 먼저 구매자가 이 변경에 동의하는지 확인합니다. 동의했을 때만 `.\sdc2.cmd prepare starter --ip $ip --replace-stock`을 사용합니다. 이후 두 슬롯이 모두 자체 앱이면 `--replace-stock`을 빼세요.

새 디자인 확인과 새 전송 승인을 거친 후에만 `apply --ip $ip --approve $approval --design-ok`를 호출합니다. 항상 새 승인 번호를 사용합니다. 11단계까지 다시 확인합니다. 이전 버전으로 돌아가려면 [복귀 절차](recovery.md)를 따릅니다.
