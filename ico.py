# Автор: R4Y (Rimpo) 2026
import os
import urllib.request
from PIL import Image, ImageDraw, ImageFont

OUTPUT_ICO = "app_icon.ico"
TARGET_SIZES = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
FAVICON_URL = "https://r4ydevteam.xyz/favicon.ico"


def fetch_from_web():
    req = urllib.request.Request(
        FAVICON_URL,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    )
    with urllib.request.urlopen(req, timeout=5) as response:
        temp_path = "temp_web_icon.ico"
        with open(temp_path, "wb") as f:
            f.write(response.read())

        img = Image.open(temp_path).convert("RGBA")
        img.save(OUTPUT_ICO, format="ICO", sizes=TARGET_SIZES)
        
        if os.path.exists(temp_path):
            os.remove(temp_path)
        print(f"[+] Оригинальный фавикон успешно получен и сохранен в {OUTPUT_ICO}")
        return True


def generate_fallback_icon():
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    draw.rounded_rectangle(
        [(10, 10), (size - 10, size - 10)],
        radius=46,
        fill="#0f1216",
        outline="#30363d",
        width=4
    )

    draw.rounded_rectangle(
        [(24, 24), (size - 24, size - 24)],
        radius=36,
        outline="#007acc",
        width=6
    )

    center_x = size // 2
    for r in [52, 72, 92]:
        bbox = [center_x - r, 36 - r // 2, center_x + r, 36 + r // 2 + r]
        draw.arc(bbox, start=215, end=325, fill="#58a6ff", width=6)

    try:
        font = ImageFont.truetype("arialbd.ttf", 68)
    except IOError:
        font = ImageFont.load_default()

    text = "R4Y"
    bbox = draw.textbbox((0, 0), text, font=font)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]
    text_x = (size - text_w) // 2
    text_y = 130

    draw.text((text_x + 3, text_y + 3), text, font=font, fill="#003566")
    draw.text((text_x, text_y), text, font=font, fill="#ffffff")

    img.save(OUTPUT_ICO, format="ICO", sizes=TARGET_SIZES)
    print(f"[+] Сгенерирована брендовая иконка R4Y в {OUTPUT_ICO}")


if __name__ == "__main__":
    try:
        if not fetch_from_web():
            generate_fallback_icon()
    except Exception as e:
        print(f"[!] Сетевое скачивание недоступно ({e}), переключаемся на генерацию...")
        generate_fallback_icon()
