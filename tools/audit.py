"""Allow-list and audit the exact source set before packing a public ZIP."""
import re
import zipfile

from .local import HOME, ROOT, digest, require

BINARY = {
    "fonts/Pretendard-Medium.otf": "d39e50e4bb52b4993b6a4eeb821a171254745bd824446af01e1f616b89fface0",
    "fonts/Pretendard-SemiBold.otf": "c89bc43027dc7cde5726e96223376f8eec09302b2fc1f8147fd5b57cfc376118",
    "docs/clock.png": "1d253b089acf5e4b5c3663ac484801c0f851b99b08ca2019a14154a2e5d3cb3d",
}
PATTERNS = [
    r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----",
    r"\b(?:github_pat_|gh[pousr]_|sk-)[\w-]{20,}",
    r"(?i)\b(?:password|api_key|access_token|secret_key)\s*[:=]\s*['\"][^'\"]{6,}",
    r"(?i)[a-z]:[\\/]users[\\/][^%$<>\\/ ]+",
    r"(?i)\b(?:[a-f0-9]{2}[:-]){5}[a-f0-9]{2}\b",
    r"(?<![\d.])(?:10\.\d+|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d+\.\d+(?![/\d.])",
    r"(?i)https?://[^/\s]+:[^/\s]+@",
    r"(?i)age-secret-key-1[0-9a-z]+",
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
]


def audit(pack=False):
    expected = set((ROOT / "public-files.txt").read_text("utf-8").splitlines())
    actual = set()
    for path in ROOT.rglob("*"):
        rel = path.relative_to(ROOT)
        if rel.parts[0] == ".git":
            continue
        require(not path.is_symlink() and not path.is_junction(), "공개 폴더에 링크가 있습니다.")
        if path.is_file():
            actual.add(rel.as_posix())
    require(actual == expected, "파일 목록 차이. 확인 후 공개 목록을 갱신하세요. " + str(sorted(actual ^ expected)))
    files = {}
    for name in sorted(actual):
        path = ROOT / name
        data = path.read_bytes()
        files[name] = data
        if name in BINARY:
            require(digest(data) == BINARY[name], "승인된 공개 자산이 아닙니다. " + name)
            continue
        require(not re.search(r"(?i)(^|/)\.env|(?:\.bin|\.key|\.slot|\.mac|\.log|\.pem|\.db|\.elf|\.zip|\.local\.json)$", name),
                "비공개 파일 " + name)
        text = data.decode("utf-8-sig")
        for i, pattern in enumerate(PATTERNS):
            require(not re.search(pattern, text), f"비공개 정보 후보 {name} (규칙 {i+1})")
        if name.endswith(".md"):
            for url in re.findall(r"\]\(([^)]+)\)", text):
                if not url.startswith(("https://", "#")):
                    dest = (path.parent / url.split("#")[0]).resolve()
                    require(dest.is_relative_to(ROOT) and dest.is_file(), "문서 링크 오류 " + name)
    require(files["CLAUDE.md"].decode().strip() == "@AGENTS.md" and
            "SDC2 단일 전송 원칙" in files["AGENTS.md"].decode(), "공통 지침 연결 오류")
    print(f"공개 파일 {len(files)}개 확인 · 링크, 연결 지침, 자산 해시, 비공개 정보 패턴 통과")
    if pack:
        out = HOME / "sdc2-ai-starter.zip"
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in files.items():
                z.writestr("sdc2-ai-starter/" + name, data)
        with zipfile.ZipFile(out) as z:
            require(z.testzip() is None and len(z.namelist()) == len(files), "ZIP 검증 실패")
            for name, data in files.items():
                require(z.read("sdc2-ai-starter/" + name) == data, "ZIP 내용 불일치")
        print(out, digest(out.read_bytes()))
