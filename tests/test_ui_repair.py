# Автор: R4Y (Rimpo) 2026
import json
import os
import sys
import tempfile
import unittest

try:
    from PyQt6 import QtWidgets
except ImportError:
    raise unittest.SkipTest("PyQt6 не установлен")


class UiRepairTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def _window(self, module_name):
        if module_name == "reader":
            if sys.platform != "win32":
                self.skipTest("Windows-only reader.py")
            import reader as module
        else:
            import reader_linux as module
        window = module.MainWindow()
        window.show()
        self.app.processEvents()
        return window

    def _check_paste(self, module_name):
        from PyQt6.QtCore import QMimeData
        window = self._window(module_name)
        try:
            window.uid_input.setText("04A1B2C3")
            self.app.processEvents()
            values = [window.table_formats.item(row, 1).text() for row in range(11)]
            buttons = [window.table_formats.cellWidget(row, 2).isEnabled() for row in range(11)]
            for pasted in ("04A1B2C3D4E5F6A7B8C9", "04A1B2C3D4E5F6A7"):
                source = QMimeData()
                source.setText(pasted)
                window.uid_input.insertFromMimeData(source)
                self.app.processEvents()
                self.assertEqual(window.uid_input.text(), "04A1B2C3")
                self.assertEqual(
                    [window.table_formats.item(row, 1).text() for row in range(11)],
                    values,
                )
                self.assertEqual(
                    [window.table_formats.cellWidget(row, 2).isEnabled() for row in range(11)],
                    buttons,
                )
                self.assertTrue(window.lbl_uid_message.text())
        finally:
            window.worker.stop()

    def test_windows_paste_keeps_table(self):
        self._check_paste("reader")

    def test_linux_paste_keeps_table(self):
        self._check_paste("reader_linux")

    def test_wiegand_rows_first(self):
        for module_name in ("reader", "reader_linux"):
            if module_name == "reader" and sys.platform != "win32":
                continue
            window = self._window(module_name)
            try:
                labels = [window.table_formats.item(row, 0).text() for row in range(11)]
                self.assertEqual(labels[0], 'Wiegand 26 ("Номер карты")')
                self.assertEqual(labels[1], "Wiegand 26 (Прямой)")
                self.assertEqual(labels[2], "Wiegand 26 (DEC Прямой)")
                self.assertEqual(labels[3], "HEX 4B Direct")
            finally:
                window.worker.stop()

    def test_windows_scale_preview_defers_restyle(self):
        if sys.platform != "win32":
            self.skipTest("Windows-only preview")
        import reader
        old_path = reader.CONFIG_FILE
        try:
            with tempfile.TemporaryDirectory() as tmp:
                reader.CONFIG_FILE = os.path.join(tmp, "config.json")
                window = reader.MainWindow()
                try:
                    window.show()
                    self.app.processEvents()
                    window._preview_ready = True
                    calls = []
                    window.apply_theme_and_scale = lambda: calls.append(1)
                    window.resize(840, 1000)
                    self.app.processEvents()
                    self.assertTrue(window._preview_active)
                    self.assertFalse(window._preview_label.isHidden())
                    self.assertFalse(window._preview_label.pixmap().isNull())
                    self.assertEqual(calls, [])
                    scale = window.current_scale
                    window._finish_scale_preview(force=True)
                    self.assertEqual(calls, [1])
                    self.assertFalse(window._preview_active)
                    self.assertTrue(window._preview_label.isHidden())
                    self.assertEqual(
                        (window.width(), window.height()),
                        (round(window._base_total_width() * scale), round(reader.MainWindow.BASE_HEIGHT * scale)),
                    )
                finally:
                    window._cancel_scale_preview()
                    window.worker.stop()
        finally:
            reader.CONFIG_FILE = old_path

    def test_windows_scale_preview_waits_for_release(self):
        if sys.platform != "win32":
            self.skipTest("Windows-only preview")
        import reader
        old_path = reader.CONFIG_FILE
        try:
            with tempfile.TemporaryDirectory() as tmp:
                reader.CONFIG_FILE = os.path.join(tmp, "config.json")
                window = reader.MainWindow()
                try:
                    window.show()
                    self.app.processEvents()
                    window._preview_ready = True
                    window.apply_theme_and_scale = lambda: None
                    window.resize(800, 1000)
                    self.app.processEvents()
                    self.assertTrue(window._preview_active)
                    window._is_left_button_down = lambda: True
                    window._finish_scale_preview()
                    self.assertTrue(window._preview_active)
                    window._is_left_button_down = lambda: False
                    window._finish_scale_preview()
                    self.assertFalse(window._preview_active)
                finally:
                    window._cancel_scale_preview()
                    window.worker.stop()
        finally:
            reader.CONFIG_FILE = old_path

    def test_linux_config_drops_warn_no_focus(self):
        import reader_linux
        old_path = reader_linux.CONFIG_FILE
        try:
            with tempfile.TemporaryDirectory() as tmp:
                reader_linux.CONFIG_FILE = os.path.join(tmp, "config.json")
                window = reader_linux.MainWindow()
                try:
                    window.cfg["warn_no_focus"] = True
                    window.save_settings()
                    with open(reader_linux.CONFIG_FILE, encoding="utf-8") as stream:
                        self.assertNotIn("warn_no_focus", json.load(stream))
                    with open(reader_linux.CONFIG_FILE, "w", encoding="utf-8") as stream:
                        json.dump({"warn_no_focus": True, "theme": "dark"}, stream)
                    self.assertNotIn("warn_no_focus", reader_linux.ConfigManager.load())
                finally:
                    window.worker.stop()
        finally:
            reader_linux.CONFIG_FILE = old_path


if __name__ == "__main__":
    unittest.main()
