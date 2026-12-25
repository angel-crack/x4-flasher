"""One page of the reader's "Pantallas eink", drawn for the web the way the firmware
lays it out (renderScreen in EinkActivity.cpp): 480×800, title, lines, foot and buttons."""

from PIL import Image, ImageDraw

from .drawing import fit, font, text_line

WIDTH, HEIGHT, SIDE = 480, 800, 20
TOP, LINE_H, FOOT_Y = 101, 33, 731
BUTTONS = ("Salir", "Actualizar", "Anterior", "Siguiente")


def render(screen: dict, page: int = 1, total: int = 1) -> Image.Image:
    img = Image.new("L", (WIDTH, HEIGHT), 255)
    d = ImageDraw.Draw(img)
    title, size = screen.get("title") or "", 34
    while size > 24 and d.textlength(title, font=font(size, True)) > WIDTH - 2 * SIDE:
        size -= 1
    d.text((SIDE, 66), fit(d, title, font(size, True), WIDTH - 2 * SIDE), font=font(size, True), fill=0, anchor="lm")
    y, f = TOP, font(25)
    for line in screen.get("lines") or []:
        if y + LINE_H > FOOT_Y:
            break
        if line.strip():
            text_line(d, SIDE, WIDTH - SIDE, y, line, f)
        y += LINE_H if line else LINE_H // 2
    foot = f"{page}/{total}" + (f"  ·  act. {screen['updatedAt']}" if screen.get("updatedAt") else "")
    d.text((SIDE, FOOT_Y), foot, font=font(17), fill=0)
    w = WIDTH / len(BUTTONS)
    for i, b in enumerate(BUTTONS):
        d.rounded_rectangle((i * w + 6, HEIGHT - 36, (i + 1) * w - 6, HEIGHT - 6), 6, outline=0, width=1)
        d.text((i * w + w / 2, HEIGHT - 21), b, font=font(17), fill=0, anchor="mm")
    return img
