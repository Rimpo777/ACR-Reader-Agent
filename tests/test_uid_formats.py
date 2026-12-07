# Автор: R4Y (Rimpo) 2026
import unittest

import uid_formats


class UidFormatsTest(unittest.TestCase):
    def test_formats_order(self):
        self.assertEqual(len(uid_formats.OUTPUT_FORMATS), 11)
        self.assertEqual(uid_formats.OUTPUT_FORMATS[0], 'Wiegand 26 ("Номер карты")')
        self.assertEqual(uid_formats.OUTPUT_FORMATS[1], "Wiegand 26 (Прямой)")
        self.assertEqual(uid_formats.OUTPUT_FORMATS[2], "Wiegand 26 (DEC Прямой)")
        self.assertEqual(uid_formats.OUTPUT_FORMATS[3], "HEX 4B Direct")
        self.assertEqual(uid_formats.OUTPUT_FORMATS[-1], "HEX to DEC 7B Reverse")

    def test_four_bytes(self):
        data = uid_formats.calculate_formats(bytes.fromhex("04A1B2C3"), True)
        self.assertEqual(data["HEX 4B Direct"], "04A1B2C3")
        self.assertEqual(data['Wiegand 26 ("Номер карты")'], "178,41220")
        self.assertEqual(data["HEX 4B Reverse"], "C3B2A104")
        self.assertEqual(data["HEX 7B Direct"], "00000004A1B2C3")
        self.assertEqual(data["HEX 7B Reverse"], "C3B2A104000000")
        self.assertEqual(data["HEX to DEC 4B Direct"], "77705923")
        self.assertEqual(data["HEX to DEC 4B Reverse"], "3283263748")
        self.assertEqual(data["HEX to DEC 7B Direct"], "77705923")
        self.assertEqual(data["HEX to DEC 7B Reverse"], "55084025085165568")
        self.assertEqual(data["Wiegand 26 (Прямой)"], "161,45763")
        self.assertEqual(data["Wiegand 26 (DEC Прямой)"], "10597059")
        self.assertEqual(data["RAW_HEX"], "04A1B2C3")

    def test_four_bytes_no_pad(self):
        data = uid_formats.calculate_formats(bytes.fromhex("04A1B2C3"), False)
        self.assertEqual(data["HEX 7B Direct"], "04A1B2C3000000")
        self.assertEqual(data["HEX 7B Reverse"], "000000C3B2A104")
        self.assertEqual(data["HEX to DEC 7B Direct"], "1303689054650368")
        self.assertEqual(data["HEX to DEC 7B Reverse"], "3283263748")

    def test_seven_bytes(self):
        data = uid_formats.calculate_formats(bytes.fromhex("04A1B2C3D4E5F6"), True)
        self.assertEqual(data["HEX 7B Direct"], "04A1B2C3D4E5F6")
        self.assertEqual(data["HEX 7B Reverse"], "F6E5D4C3B2A104")
        self.assertEqual(data["HEX to DEC 7B Direct"], "1303689068602870")
        self.assertEqual(data["HEX to DEC 7B Reverse"], "69495546249912580")
        self.assertEqual(data["Wiegand 26 (Прямой)"], "212,58870")
        self.assertEqual(data["Wiegand 26 (DEC Прямой)"], "13952502")

    def test_two_bytes(self):
        data = uid_formats.calculate_formats(bytes.fromhex("DEAD"), True)
        self.assertEqual(data['Wiegand 26 ("Номер карты")'], "—")
        self.assertEqual(data["HEX 4B Direct"], "DEAD")
        self.assertEqual(data["HEX 4B Reverse"], "ADDE")
        self.assertEqual(data["HEX 7B Direct"], "DEAD0000000000")
        self.assertEqual(data["HEX 7B Reverse"], "0000000000ADDE")
        self.assertEqual(data["HEX to DEC 4B Direct"], "57005")
        self.assertEqual(data["HEX to DEC 4B Reverse"], "44510")
        self.assertEqual(data["HEX to DEC 7B Direct"], "62677660341370880")
        self.assertEqual(data["HEX to DEC 7B Reverse"], "44510")
        self.assertEqual(data["Wiegand 26 (Прямой)"], "000,57005")
        self.assertEqual(data["Wiegand 26 (DEC Прямой)"], "57005")

    def test_parse_uid(self):
        self.assertEqual(uid_formats.parse_uid("04:a1:b2:c3"), bytes.fromhex("04A1B2C3"))
        self.assertEqual(uid_formats.parse_uid("0x04 A1 B2 C3"), bytes.fromhex("04A1B2C3"))
        self.assertEqual(uid_formats.parse_uid("04-A1-B2-C3"), bytes.fromhex("04A1B2C3"))
        self.assertEqual(uid_formats.parse_uid("04A1B2C3"), bytes.fromhex("04A1B2C3"))
        self.assertEqual(uid_formats.parse_uid("04A1B2C3D4E5F6"), bytes.fromhex("04A1B2C3D4E5F6"))
        self.assertIsNone(uid_formats.parse_uid(""))
        self.assertIsNone(uid_formats.parse_uid("GGGG"))
        self.assertIsNone(uid_formats.parse_uid("04A1B2C"))
        self.assertIsNone(uid_formats.parse_uid("04A1B2C3D"))
        self.assertIsNone(uid_formats.parse_uid("04A1B2C3D4E5F6A7"))
        self.assertIsNone(uid_formats.parse_uid("04A1B2C3D4E5F6A7B8C9"))

    def test_error_ids(self):
        self.assertEqual(uid_formats.validate_uid("GGGG")[1], "E-UID1")
        self.assertEqual(uid_formats.validate_uid("04A1B2C")[1], "E-UID2")
        self.assertEqual(uid_formats.validate_uid("04A1B2C3D4E5F6A7")[1], "E-UID3")
        self.assertEqual(uid_formats.validate_uid("04A1B2C3D4E5F6A7B8C9")[1], "E-UID3b")
        self.assertEqual(uid_formats.validate_uid("")[0], b"")
        self.assertIsNone(uid_formats.validate_uid("")[1])

    def test_aliases(self):
        self.assertEqual(uid_formats.migrate_format_name("Wiegand 26 (FC,Card)"), "Wiegand 26 (Прямой)")
        self.assertEqual(uid_formats.migrate_format_name("Wiegand 26 (Decimal)"), "Wiegand 26 (DEC Прямой)")
        self.assertEqual(uid_formats.migrate_format_name("Номер карты Wiegand 26"), 'Wiegand 26 ("Номер карты")')
        self.assertEqual(uid_formats.migrate_format_name("Номер карты"), 'Wiegand 26 ("Номер карты")')
        self.assertEqual(uid_formats.migrate_format_name("HEX 4B Direct"), "HEX 4B Direct")
        self.assertEqual(uid_formats.migrate_format_name("unknown"), "HEX 4B Direct")
        self.assertEqual(uid_formats.migrate_format_name(None), "HEX 4B Direct")

    def test_output_value_and_rows(self):
        data = uid_formats.calculate_formats(bytes.fromhex("04A1B2C3"), True)
        self.assertEqual(uid_formats.output_value(data, "HEX 4B Reverse"), "C3B2A104")
        self.assertEqual(uid_formats.output_value(data, "unknown"), "04A1B2C3")
        rows = uid_formats.display_rows()
        self.assertEqual(len(rows), 11)
        self.assertEqual(rows[0][1], 'Wiegand 26 ("Номер карты")')

    def test_empty(self):
        data = uid_formats.calculate_formats(b"", True)
        self.assertEqual(data["RAW_HEX"], "")
        self.assertEqual(data["HEX 4B Direct"], "—")

    def test_too_long_raises(self):
        with self.assertRaises(ValueError):
            uid_formats.calculate_formats(bytes.fromhex("04A1B2C3D4E5F6A7"), True)
        with self.assertRaises(ValueError):
            uid_formats.calculate_formats(bytes.fromhex("04A1B2C3D4E5F6A7B8C9"), True)


if __name__ == "__main__":
    unittest.main()
