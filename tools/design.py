"""Generate the same 240x240 layout for Pillow and the ST7789 row renderer."""
from pathlib import Path
import re

from PIL import Image, ImageDraw, ImageFont

from .local import ROOT, read, require


def glyph(text, size, weight, width, height):
    font = ImageFont.truetype(str(ROOT / f"fonts/Pretendard-{weight}.otf"), size)
    left, top, right, bottom = font.getbbox(text)
    w, h = right - left, bottom - top
    require(w <= width and h <= height, "글자가 잘립니다. 크기 또는 문구 길이를 줄이세요.")
    mask = Image.new("L", (width, height))
    ImageDraw.Draw(mask).text(((width - w) // 2 - left, (height - h) // 2 - top), text, font=font, fill=255)
    return mask


def render(folder, design=None, header=None):
    default = ROOT / "examples/clock.json"
    cfg = read(Path(design) if design else default)
    require(cfg.keys() == read(default).keys(), "설정 항목을 확인하세요.")
    msg = cfg["message"]
    require(isinstance(msg, str) and msg.strip() and re.fullmatch(r"[가-힣 -~]{1,40}", msg),
            "완성형 한글, 영문, 숫자, 기본 기호로 한 줄만 작성하세요.")
    size, small, cy, my = (cfg[n] for n in ("clock_size", "message_size", "clock_y", "message_y"))
    require(all(type(n) is int for n in (size, small, cy, my)) and 36 <= size <= 76 and 12 <= small <= 30,
            "시계는 36~76, 문구는 12~30 사이의 크기를 사용하세요.")
    w, h, mh = (size * 64 + 99) // 100, size, small + 6
    y, ty = cy - h // 2, my - mh // 2
    require(50 <= y and y + h + 4 <= ty and ty + mh <= 205, "시계와 문구가 겹치거나 표시 영역을 벗어납니다.")
    colors = [cfg[k] for k in ("background", "foreground", "accent")]
    require(len(set(c.lower() for c in colors)) == 3 and all(re.fullmatch("#[0-9a-fA-F]{6}", c) for c in colors),
            "세 가지 색을 서로 다른 #RRGGBB 값으로 지정하세요.")
    bg, fg, accent = colors
    digits = [glyph(c, size, "SemiBold", w, h) for c in "0123456789-"]
    text = glyph(msg, small, "Medium", 224, mh)
    caption = glyph("S E O U L    /    K S T", 12, "SemiBold", 150, 20)
    wait = glyph("표준시 연결 대기 중", 13, "Medium", 150, 20)
    x = [120 - 10 - 2*w, 120 - 10 - w, 130, 130 + w]
    im = Image.new("RGB", (240, 240), bg)
    draw = ImageDraw.Draw(im)
    im.paste(accent, (45, 25), caption)
    for i, value in enumerate([1, 2, 3, 4]):
        im.paste(fg, (x[i], y), digits[value])
    for dy in (-10, 10):
        for a in range(-4, 5):
            for b in range(-4, 5):
                if a*a + b*b <= 16:
                    draw.point((120 + a, cy + dy + b), accent)
    im.paste(fg, (8, ty), text)
    for i in range(60):
        draw.rectangle((30+i*3, 213, 31+i*3, 218 if i % 5 == 0 else 215), fill=accent if i <= 38 else "#344952")
    folder.mkdir(exist_ok=True, parents=True)
    preview = folder / "preview.png"
    im.save(preview)
    if header:
        with header.open("w", encoding="ascii") as f:
            f.write("namespace face {\n")
            f.write(f"constexpr int w={w},h={h},y={y},cy={cy},ty={ty},mh={mh};\n")
            f.write("constexpr int pos[]={" + ",".join(map(str, x)) + "};\n")
            f.write(f"constexpr int bg=0x{bg[1:]},fg=0x{fg[1:]},accent=0x{accent[1:]};\n")
            for name, masks in (("digits", digits), ("text", [text]), ("label", [caption, wait])):
                raw = b"".join(m.tobytes() for m in masks)
                f.write("constexpr uint8_t " + name + "[]={\n")
                for i in range(0, len(raw), 64):
                    f.write(",".join(map(str, raw[i:i+64])) + ",\n")
                f.write("};\n")
            f.write("}\n")
    return preview
