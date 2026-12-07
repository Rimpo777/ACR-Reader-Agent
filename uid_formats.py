# Автор: R4Y (Rimpo) 2026
import re

OUTPUT_FORMATS = (
    'Wiegand 26 ("Номер карты")',
    "Wiegand 26 (Прямой)",
    "Wiegand 26 (DEC Прямой)",
    "HEX 4B Direct",
    "HEX 4B Reverse",
    "HEX 7B Direct",
    "HEX 7B Reverse",
    "HEX to DEC 4B Direct",
    "HEX to DEC 4B Reverse",
    "HEX to DEC 7B Direct",
    "HEX to DEC 7B Reverse",
)

RAW_KEY = "RAW_HEX"
DEFAULT_FORMAT = "HEX 4B Direct"

LEGACY_ALIASES = {
    "Номер карты": 'Wiegand 26 ("Номер карты")',
    "Номер карты Wiegand 26": 'Wiegand 26 ("Номер карты")',
    'Wiegand 26 ("Номер карты")': 'Wiegand 26 ("Номер карты")',
    "Wiegand 26 (FC,Card)": "Wiegand 26 (Прямой)",
    "Wiegand 26 (FC, Card)": "Wiegand 26 (Прямой)",
    "Wiegand 26 (Decimal)": "Wiegand 26 (DEC Прямой)",
}

ERROR_TEXTS = {
    "E-UID1": "UID может содержать только цифры 0–9 и буквы A–F.",
    "E-UID2": "UID должен содержать чётное число HEX-символов.",
    "E-UID3b": "UID 10 байт (20 HEX) в этой версии не поддерживается. Используйте 4–14 HEX (2–7 байт).",
    "E-UID6": "Считыватель не найден. Подключите ACR1252U и повторите.",
}


def normalize_text(text):
    if text is None:
        return ""
    value = text.strip()
    value = re.sub(r"^0[xX]", "", value)
    value = re.sub(r"[\s:\-.]", "", value)
    return value.upper()


def validate_uid(text):
    raw = normalize_text(text)
    if raw == "":
        return b"", None
    if re.search(r"[^0-9A-F]", raw):
        return None, "E-UID1"
    if len(raw) % 2 != 0:
        return None, "E-UID2"
    if len(raw) == 20:
        return None, "E-UID3b"
    if len(raw) < 4 or len(raw) > 14:
        return None, "E-UID3"
    try:
        return bytes.fromhex(raw), None
    except ValueError:
        return None, "E-UID1"


def parse_uid(text):
    uid, error = validate_uid(text)
    if error or not uid:
        return None
    return uid


def error_text(error_id, length=None):
    if error_id == "E-UID3":
        return f"UID должен содержать от 4 до 14 HEX-символов (2–7 байт). Введено: {length}."
    if error_id == "E-UID4":
        return f"Нестандартная длина UID ({length} байт): Wiegand 26 считается по трём последним байтам."
    return ERROR_TEXTS.get(error_id, "")


def calculate_formats(uid_bytes, pad_4b_to_7b=True):
    if uid_bytes is not None and len(uid_bytes) > 7:
        raise ValueError("UID длиннее 7 байт не поддерживается")
    if not uid_bytes:
        data = {"RAW_HEX": ""}
        for name in OUTPUT_FORMATS:
            data[name] = "—"
        return data

    raw_len = len(uid_bytes)
    byte_arr = bytearray(uid_bytes)
    raw_hex = byte_arr.hex().upper()

    if raw_len >= 3:
        u_fc = byte_arr[2]
        u_card = (byte_arr[1] << 8) | byte_arr[0]
        card_number_str = f"{u_fc:03d},{u_card:05d}"
    else:
        card_number_str = "—"

    hex_4b_direct = byte_arr[:4].hex().upper()
    hex_4b_reverse = byte_arr[:4][::-1].hex().upper()

    if raw_len == 4 and pad_4b_to_7b:
        padded_7b = bytearray([0x00, 0x00, 0x00]) + byte_arr
    elif raw_len >= 7:
        padded_7b = byte_arr[:7]
    else:
        padded_7b = byte_arr.ljust(7, b"\x00")

    hex_7b_direct = padded_7b.hex().upper()
    hex_7b_reverse = padded_7b[::-1].hex().upper()

    dec_4b_direct = str(int(hex_4b_direct, 16)) if hex_4b_direct else "—"
    dec_4b_reverse = str(int(hex_4b_reverse, 16)) if hex_4b_reverse else "—"
    dec_7b_direct = str(int(hex_7b_direct, 16)) if hex_7b_direct else "—"
    dec_7b_reverse = str(int(hex_7b_reverse, 16)) if hex_7b_reverse else "—"

    slice_3b = byte_arr[-3:] if len(byte_arr) >= 3 else byte_arr.rjust(3, b"\x00")
    fc = slice_3b[0]
    card_num = (slice_3b[1] << 8) | slice_3b[2]
    wiegand_26_fc = f"{fc:03d},{card_num:05d}"
    wiegand_26_dec = str((fc << 16) | card_num)

    return {
        "RAW_HEX": raw_hex,
        'Wiegand 26 ("Номер карты")': card_number_str,
        "HEX 4B Direct": hex_4b_direct,
        "HEX 4B Reverse": hex_4b_reverse,
        "HEX 7B Direct": hex_7b_direct,
        "HEX 7B Reverse": hex_7b_reverse,
        "HEX to DEC 4B Direct": dec_4b_direct,
        "HEX to DEC 4B Reverse": dec_4b_reverse,
        "HEX to DEC 7B Direct": dec_7b_direct,
        "HEX to DEC 7B Reverse": dec_7b_reverse,
        "Wiegand 26 (Прямой)": wiegand_26_fc,
        "Wiegand 26 (DEC Прямой)": wiegand_26_dec,
    }


def output_value(data, fmt):
    return data.get(fmt, data.get(DEFAULT_FORMAT, "—"))


def migrate_format_name(name):
    if not isinstance(name, str):
        return DEFAULT_FORMAT
    if name in OUTPUT_FORMATS:
        return name
    if name in LEGACY_ALIASES:
        return LEGACY_ALIASES[name]
    return DEFAULT_FORMAT


def display_rows():
    return [(name, name) for name in OUTPUT_FORMATS]
