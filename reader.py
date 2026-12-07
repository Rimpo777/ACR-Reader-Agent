# Автор: R4Y (Rimpo) 2026
import sys
import os
import json
import time
import winreg
import ctypes
from ctypes import wintypes
import winsound
import re

from PyQt6 import QtCore, QtGui, QtWidgets
from pynput.keyboard import Controller as KeyboardController, Key

from smartcard.System import readers
from smartcard.Exceptions import NoCardException, CardConnectionException

from uid_formats import OUTPUT_FORMATS, calculate_formats, display_rows, error_text, migrate_format_name, normalize_text, output_value, validate_uid

APP_NAME = "ACR Reader Agent"
CONFIG_FILE = "acr_config.json"
REG_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
ICON_FILENAME = "app_icon.ico"
MUTEX_NAME = "Global\\ACR_Reader_Agent_SingleInstance_Mutex"
MAX_LOG_ENTRIES = 100



def resource_path(relative_path):
    base_path = getattr(sys, "_MEIPASS", os.path.abspath("."))
    return os.path.join(base_path, relative_path)


def _read_pe_version(exe_path):
    try:
        ver = ctypes.windll.version
        ver.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
        ver.GetFileVersionInfoSizeW.restype = wintypes.DWORD
        ver.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
        ver.GetFileVersionInfoW.restype = wintypes.BOOL
        ver.VerQueryValueW.argtypes = [
            ctypes.c_void_p,
            wintypes.LPCWSTR,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.UINT),
        ]
        ver.VerQueryValueW.restype = wintypes.BOOL

        handle = wintypes.DWORD(0)
        size = ver.GetFileVersionInfoSizeW(exe_path, ctypes.byref(handle))
        if not size:
            return None

        buf = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(exe_path, 0, size, buf):
            return None

        trans_ptr = ctypes.c_void_p()
        trans_len = wintypes.UINT()
        sub_blocks = []
        if (
            ver.VerQueryValueW(buf, r"\VarFileInfo\Translation", ctypes.byref(trans_ptr), ctypes.byref(trans_len))
            and trans_len.value >= 4
        ):
            lang, codepage = ctypes.cast(trans_ptr, ctypes.POINTER(wintypes.WORD * 2)).contents
            sub_blocks.append(f"{lang:04x}{codepage:04x}")
        sub_blocks.extend(["041904b0", "040904b0"])

        for block in dict.fromkeys(sub_blocks):
            for field in ("ProductVersion", "FileVersion"):
                val_ptr = ctypes.c_void_p()
                val_len = wintypes.UINT()
                query = f"\\StringFileInfo\\{block}\\{field}"
                if ver.VerQueryValueW(buf, query, ctypes.byref(val_ptr), ctypes.byref(val_len)) and val_len.value:
                    val = ctypes.wstring_at(val_ptr.value, val_len.value).rstrip("\x00").strip()
                    if val:
                        return val
    except Exception:
        pass
    return None


def _read_version_txt():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    for path in (os.path.join(base_dir, "version.txt"), resource_path("version.txt")):
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    text = f.read()
                for field in ("ProductVersion", "FileVersion"):
                    m = re.search(rf"StringStruct\s*\(\s*['\"]{field}['\"]\s*,\s*['\"]([^'\"]+)['\"]\s*\)", text)
                    if m:
                        return m.group(1).strip()
                m_tuple = re.search(r"filevers\s*=\s*\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", text)
                if m_tuple:
                    return ".".join(m_tuple.groups())
            except Exception:
                pass
    return None


def get_app_version(default="1.7.2"):
    if getattr(sys, "frozen", False):
        ver = _read_pe_version(sys.executable)
        if ver:
            return ver
    ver = _read_version_txt()
    return ver or default


APP_VERSION = get_app_version()


ERROR_ALREADY_EXISTS = 183


def check_single_instance(mutex_name=MUTEX_NAME):
    kernel32 = ctypes.windll.kernel32
    mutex = kernel32.CreateMutexW(None, False, mutex_name)
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        if mutex:
            kernel32.CloseHandle(mutex)
        return True, None
    return False, mutex



class RussianLineEdit(QtWidgets.QLineEdit):
    def contextMenuEvent(self, event):
        menu = QtWidgets.QMenu(self)
        act_undo = menu.addAction("Отменить")
        act_undo.setEnabled(self.isUndoAvailable())
        act_undo.triggered.connect(self.undo)

        act_redo = menu.addAction("Повторить")
        act_redo.setEnabled(self.isRedoAvailable())
        act_redo.triggered.connect(self.redo)

        menu.addSeparator()

        act_cut = menu.addAction("Вырезать")
        act_cut.setEnabled(not self.isReadOnly() and bool(self.selectedText()))
        act_cut.triggered.connect(self.cut)

        act_copy = menu.addAction("Копировать")
        act_copy.setEnabled(bool(self.selectedText()))
        act_copy.triggered.connect(self.copy)

        act_paste = menu.addAction("Вставить")
        act_paste.setEnabled(not self.isReadOnly() and bool(QtWidgets.QApplication.clipboard().text()))
        act_paste.triggered.connect(self.paste)

        act_delete = menu.addAction("Удалить")
        act_delete.setEnabled(not self.isReadOnly() and bool(self.selectedText()))
        act_delete.triggered.connect(lambda: self.insert(""))

        menu.addSeparator()

        act_select_all = menu.addAction("Выделить всё")
        act_select_all.setEnabled(bool(self.text()))
        act_select_all.triggered.connect(self.selectAll)

        menu.exec(event.globalPos())


class UidLineEdit(QtWidgets.QLineEdit):
    paste_rejected = QtCore.pyqtSignal(str)

    def insertFromMimeData(self, source):
        text = normalize_text(source.text())
        uid, error = validate_uid(text)
        if error:
            self.paste_rejected.emit(error_text(error, len(text)))
            return
        self.setText(text)
        self.setCursorPosition(len(text))


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT)
    ]


_EDIT_CLASS_HINTS = ("edit", "richedit", "tedit", "tmaskedit", "scintilla", "textbox")


def has_active_caret_focus(own_hwnd=None):
    user32 = ctypes.windll.user32
    active_window = user32.GetForegroundWindow()
    if not active_window:
        return False

    if own_hwnd and active_window == own_hwnd:
        fw = QtWidgets.QApplication.focusWidget()
        return isinstance(fw, QtWidgets.QLineEdit) and not fw.isReadOnly()

    gui_info = GUITHREADINFO(cbSize=ctypes.sizeof(GUITHREADINFO))
    thread_id = user32.GetWindowThreadProcessId(active_window, None)
    if user32.GetGUIThreadInfo(thread_id, ctypes.byref(gui_info)):
        if gui_info.hwndCaret != 0:
            return True
        if gui_info.hwndFocus != 0 and gui_info.hwndFocus != active_window:
            cls_buf = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(gui_info.hwndFocus, cls_buf, 64)
            cls_name = cls_buf.value.lower()
            if any(hint in cls_name for hint in _EDIT_CLASS_HINTS):
                return True
    return False


class CursorWarningPopup(QtWidgets.QDialog):
    def __init__(self, theme_name="dark", parent=None):
        super().__init__(parent)
        self.setWindowTitle(APP_NAME)
        self.setWindowFlags(
            QtCore.Qt.WindowType.Dialog
            | QtCore.Qt.WindowType.WindowStaysOnTopHint
            | QtCore.Qt.WindowType.CustomizeWindowHint
            | QtCore.Qt.WindowType.WindowTitleHint
        )
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
        self.setFixedSize(410, 175)

        icon_path = resource_path(ICON_FILENAME)
        if os.path.exists(icon_path):
            self.setWindowIcon(QtGui.QIcon(icon_path))

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)

        self.lbl_msg = QtWidgets.QLabel("Установите курсор в место записи UID!")
        self.lbl_msg.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.lbl_msg.setWordWrap(True)
        layout.addWidget(self.lbl_msg)

        self.lbl_countdown = QtWidgets.QLabel("")
        self.lbl_countdown.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.lbl_countdown)

        self.btn_ok = QtWidgets.QPushButton("OK")
        self.btn_ok.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.btn_ok.setFixedHeight(32)
        self.btn_ok.clicked.connect(self.accept)
        layout.addWidget(self.btn_ok)

        self.apply_theme(theme_name)

        self.remaining_sec = 3
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._on_tick)

    def apply_theme(self, theme_name):
        if theme_name == "dark":
            self.setStyleSheet("""
                QDialog { background-color: #161b22; border: 2px solid #f85149; }
                QLabel { color: #f0f3f6; font-family: Arial; }
                QPushButton { background-color: #238636; color: #ffffff; border: 1px solid #2ea043; border-radius: 6px; font-family: Arial; font-weight: bold; font-size: 13px; }
                QPushButton:hover { background-color: #2ea043; }
            """)
            self.lbl_msg.setStyleSheet("font-family: Arial; font-size: 15px; font-weight: bold; color: #ff7b72;")
            self.lbl_countdown.setStyleSheet("font-family: Arial; font-size: 12px; color: #8b949e;")
        else:
            self.setStyleSheet("""
                QDialog { background-color: #ffffff; border: 2px solid #cf222e; }
                QLabel { color: #24292f; font-family: Arial; }
                QPushButton { background-color: #1f883d; color: #ffffff; border: 1px solid #1a7f37; border-radius: 6px; font-family: Arial; font-weight: bold; font-size: 13px; }
                QPushButton:hover { background-color: #2da44e; }
            """)
            self.lbl_msg.setStyleSheet("font-family: Arial; font-size: 15px; font-weight: bold; color: #cf222e;")
            self.lbl_countdown.setStyleSheet("font-family: Arial; font-size: 12px; color: #57606a;")

    def trigger(self, theme_name="dark"):
        self.apply_theme(theme_name)
        self.remaining_sec = 3
        self.lbl_countdown.setText(f"Окно закроется через: {self.remaining_sec} сек.")

        screen = QtGui.QGuiApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            self.move(
                geo.center().x() - self.width() // 2,
                geo.center().y() - self.height() // 2
            )

        self.show()
        self.raise_()
        self.activateWindow()

        hwnd = int(self.winId())
        HWND_TOPMOST = -1
        SWP_NOMOVE = 0x0002
        SWP_NOSIZE = 0x0001
        SWP_SHOWWINDOW = 0x0040
        ctypes.windll.user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)

        self.timer.start()

    def _on_tick(self):
        self.remaining_sec -= 1
        if self.remaining_sec <= 0:
            self.timer.stop()
            self.accept()
        else:
            self.lbl_countdown.setText(f"Окно закроется через: {self.remaining_sec} сек.")

    def closeEvent(self, event):
        self.timer.stop()
        super().closeEvent(event)

    def accept(self):
        self.timer.stop()
        super().accept()


class ConfigManager:
    DEFAULT_CONFIG = {
        "autorun": False,
        "minimize_to_tray_on_startup": True,
        "minimize_to_tray_on_manual_launch": False,
        "minimize_to_tray_on_close": True,
        "append_enter": False,
        "pad_4b_to_7b": True,
        "output_format": "HEX 4B Direct",
        "warn_no_focus": True,
        "sound_feedback": False,
        "uid_autofill": True,
        "theme": "dark",
        "window_scale": 1.0
    }

    LEGACY_PREFIXES = ("custom_key", "dump_")

    @staticmethod
    def load():
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                    res = ConfigManager.DEFAULT_CONFIG.copy()
                    res.update(cfg)
                    for key in list(res):
                        if key.startswith(ConfigManager.LEGACY_PREFIXES):
                            res.pop(key)
                    res["output_format"] = migrate_format_name(res.get("output_format"))
                    return res
            except Exception:
                pass
        return ConfigManager.DEFAULT_CONFIG.copy()

    @staticmethod
    def save(cfg):
        data = dict(cfg)
        for key in list(data):
            if key.startswith(ConfigManager.LEGACY_PREFIXES):
                data.pop(key)
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)


class ReaderWorker(QtCore.QThread):
    card_scanned = QtCore.pyqtSignal(list, object)
    card_removed = QtCore.pyqtSignal()
    readers_list_updated = QtCore.pyqtSignal(list, str)

    def __init__(self):
        super().__init__()
        self.running = True
        self.paused = False
        self.last_uid = None
        self.target_reader_name = None
        self._lock = QtCore.QMutex()
        self._current_reader_name = None

    def set_target_reader(self, name):
        self._lock.lock()
        if self.target_reader_name != name:
            self.target_reader_name = name
            self.last_uid = None
        self._lock.unlock()

    def set_paused(self, paused):
        self.paused = paused

    def get_current_reader(self):
        self._lock.lock()
        target = self.target_reader_name
        self._lock.unlock()
        try:
            r_list = readers()
            for r in r_list:
                if str(r) == target:
                    return r
            return r_list[0] if r_list else None
        except Exception:
            return None

    def run(self):
        last_reader_names = []
        GET_UID = [0xFF, 0xCA, 0x00, 0x00, 0x00]

        while self.running:
            if self.paused:
                time.sleep(0.2)
                continue

            try:
                r_list = readers()
                reader_names = [str(r) for r in r_list]

                if not r_list:
                    if last_reader_names:
                        last_reader_names = []
                        self._current_reader_name = None
                        self.last_uid = None
                        self.readers_list_updated.emit([], "")
                    time.sleep(1.0)
                    continue

                self._lock.lock()
                if not self.target_reader_name or self.target_reader_name not in reader_names:
                    self.target_reader_name = reader_names[0]
                active_name = self.target_reader_name
                self._lock.unlock()

                if reader_names != last_reader_names or self._current_reader_name != active_name:
                    last_reader_names = reader_names
                    self._current_reader_name = active_name
                    self.readers_list_updated.emit(reader_names, active_name)

                selected_reader = next((r for r in r_list if str(r) == active_name), None)
                if not selected_reader:
                    time.sleep(0.3)
                    continue

                try:
                    connection = selected_reader.createConnection()
                    connection.connect()
                    data, sw1, sw2 = connection.transmit(GET_UID)

                    if sw1 == 0x90 and sw2 == 0x00:
                        if data != self.last_uid:
                            self.last_uid = data
                            self.card_scanned.emit(data, connection)
                    else:
                        self.last_uid = None
                except (NoCardException, CardConnectionException):
                    if self.last_uid is not None:
                        self.last_uid = None
                        self.card_removed.emit()
                except Exception:
                    self.last_uid = None

            except Exception:
                time.sleep(0.5)

            time.sleep(0.3)

    def stop(self):
        self.running = False
        self.wait()


class MainWindow(QtWidgets.QMainWindow):
    BASE_LEFT_WIDTH = 740
    BASE_DRAWER_WIDTH = 450
    BASE_HEIGHT = 920
    MIN_SCALE = 0.85
    MAX_SCALE = 1.60

    FOOTER_COPYRIGHT = "R4Y (Rimpo777) 2026 ©"
    FOOTER_GITHUB_URL = "https://github.com/Rimpo777"
    FOOTER_SITE_URL = "https://r4ydevteam.xyz/"

    UID_HINT_EMPTY = "UID можно прочитать картой или ввести вручную: 4–14 HEX (2–7 байт)."
    UID_HINT_4B = "4 байта · 7B-форматы дополнены тремя нулями в начало."

    def _footer_html(self):
        if self.cfg["theme"] == "dark":
            link_color = "#58a6ff"
            sep_color = "#8b949e"
        else:
            link_color = "#0969da"
            sep_color = "#57606a"
        sep = f'<span style="color:{sep_color};">&nbsp;·&nbsp;</span>'
        link_style = f"color:{link_color}; text-decoration:underline; white-space:nowrap;"
        return (
            f'<span style="white-space:nowrap;">{self.FOOTER_COPYRIGHT}</span>'
            + sep
            + f'<a href="{self.FOOTER_GITHUB_URL}" style="{link_style}">Github</a>'
            + sep
            + f'<a href="{self.FOOTER_SITE_URL}" style="{link_style}">Сайт команды разработчиков</a>'
        )

    def __init__(self):
        super().__init__()
        self.cfg = ConfigManager.load()
        self.keyboard = KeyboardController()
        self.last_scanned_bytes = None
        self._current_uid = None
        self._format_values = {}
        self.drawer_visible = False
        self.current_scale = max(self.MIN_SCALE, min(self.MAX_SCALE, float(self.cfg.get("window_scale", 1.0))))
        self._is_adjusting_geometry = False
        self._cursor_popup = None
        self._preview_pixmap = None
        self._preview_active = False
        self._preview_ready = False
        self._preview_label = QtWidgets.QLabel(self)
        self._preview_label.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._preview_label.setAttribute(QtCore.Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self._preview_label.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self._preview_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self._preview_label.setStyleSheet("background: transparent; border: none; padding: 0px;")
        self._preview_label.hide()

        self._preview_timer = QtCore.QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(160)
        self._preview_timer.timeout.connect(self._finish_scale_preview)

        self._preview_arm_timer = QtCore.QTimer(self)
        self._preview_arm_timer.setSingleShot(True)
        self._preview_arm_timer.setInterval(250)
        self._preview_arm_timer.timeout.connect(self._arm_scale_preview)

        self.init_ui()
        self.init_tray()
        self._update_window_bounds(apply_resize=True)
        self.apply_theme_and_scale()

        self.worker = ReaderWorker()
        self.worker.card_scanned.connect(self.on_card_scanned)
        self.worker.card_removed.connect(self.on_card_removed)
        self.worker.readers_list_updated.connect(self.on_readers_list_updated)
        self.worker.start()

    def _arm_scale_preview(self):
        if self.isVisible():
            self._preview_ready = True

    def _save_window_scale(self):
        self.cfg["window_scale"] = round(self.current_scale, 3)
        ConfigManager.save(self.cfg)

    def _begin_scale_preview(self):
        if self._preview_active or not self.isVisible():
            return
        self._preview_label.hide()
        pixmap = self.grab()
        if pixmap.isNull():
            return
        self._preview_pixmap = pixmap
        self._preview_active = True
        self._preview_label.setGeometry(self.rect())
        self._update_scale_preview()
        self._preview_label.show()
        self._preview_label.raise_()

    def _update_scale_preview(self):
        if not self._preview_active or self._preview_pixmap is None:
            return
        size = self.size()
        if size.width() <= 0 or size.height() <= 0:
            return
        dpr = max(1.0, float(self.devicePixelRatioF()))
        target_w = max(1, round(size.width() * dpr))
        target_h = max(1, round(size.height() * dpr))
        scaled = self._preview_pixmap.scaled(
            target_w,
            target_h,
            QtCore.Qt.AspectRatioMode.IgnoreAspectRatio,
            QtCore.Qt.TransformationMode.SmoothTransformation,
        )
        scaled.setDevicePixelRatio(dpr)
        self._preview_label.setGeometry(0, 0, size.width(), size.height())
        self._preview_label.setPixmap(scaled)

    def _is_left_button_down(self):
        try:
            return bool(ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000)
        except Exception:
            return bool(QtWidgets.QApplication.mouseButtons() & QtCore.Qt.MouseButton.LeftButton)

    def _finish_scale_preview(self, force=False):
        if not self._preview_active:
            return
        if not force and self._is_left_button_down():
            self._preview_timer.start()
            return
        self._preview_timer.stop()
        base_w = self._base_total_width()
        exact_w = round(base_w * self.current_scale)
        exact_h = round(self.BASE_HEIGHT * self.current_scale)
        self._is_adjusting_geometry = True
        try:
            self.resize(exact_w, exact_h)
            self.apply_theme_and_scale()
        finally:
            self._is_adjusting_geometry = False
        self._preview_label.hide()
        self._preview_label.clear()
        self._preview_pixmap = None
        self._preview_active = False
        self._save_window_scale()

    def _cancel_scale_preview(self):
        self._preview_timer.stop()
        self._preview_label.hide()
        self._preview_label.clear()
        self._preview_pixmap = None
        self._preview_active = False

    def _base_total_width(self):
        return self.BASE_LEFT_WIDTH + (self.BASE_DRAWER_WIDTH if self.drawer_visible else 0)

    def _update_window_bounds(self, apply_resize=False):
        base_w = self._base_total_width()
        min_w = round(base_w * self.MIN_SCALE)
        min_h = round(self.BASE_HEIGHT * self.MIN_SCALE)
        max_w = round(base_w * self.MAX_SCALE)
        max_h = round(self.BASE_HEIGHT * self.MAX_SCALE)

        self._is_adjusting_geometry = True
        self.setMinimumSize(min_w, min_h)
        self.setMaximumSize(max_w, max_h)
        if apply_resize:
            target_w = round(base_w * self.current_scale)
            target_h = round(self.BASE_HEIGHT * self.current_scale)
            self.resize(target_w, target_h)
        self._is_adjusting_geometry = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._is_adjusting_geometry or not self._preview_ready:
            return
        if not self.isVisible():
            return

        new_w = event.size().width()
        new_h = event.size().height()
        if new_w <= 0 or new_h <= 0:
            return
        old_w = event.oldSize().width()
        old_h = event.oldSize().height()

        base_w = self._base_total_width()
        scale_w = new_w / base_w
        scale_h = new_h / self.BASE_HEIGHT

        if old_w > 0 and old_h > 0:
            if abs(new_w - old_w) >= abs(new_h - old_h):
                scale = scale_w
            else:
                scale = scale_h
        else:
            scale = (scale_w + scale_h) / 2.0

        self.current_scale = max(self.MIN_SCALE, min(self.MAX_SCALE, scale))
        if not self._preview_active:
            self._begin_scale_preview()
        else:
            self._update_scale_preview()
        self._preview_timer.start()

    def init_ui(self):
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")

        central_widget = QtWidgets.QWidget()
        self.setCentralWidget(central_widget)
        self.root_layout = QtWidgets.QHBoxLayout(central_widget)
        self.root_layout.setContentsMargins(16, 16, 16, 14)
        self.root_layout.setSpacing(14)

        self.left_container = QtWidgets.QWidget()
        left_layout = QtWidgets.QVBoxLayout(self.left_container)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(9)

        top_bar = QtWidgets.QHBoxLayout()
        top_bar.setSpacing(8)

        self.lbl_status = QtWidgets.QLabel("Поиск считывателя...")
        self.lbl_status.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Preferred)
        top_bar.addWidget(self.lbl_status, 1)

        self.combo_readers = QtWidgets.QComboBox()
        self.combo_readers.setVisible(False)
        self.combo_readers.currentTextChanged.connect(self.on_reader_selected_by_user)
        top_bar.addWidget(self.combo_readers)

        self.btn_journal = QtWidgets.QPushButton("Журнал")
        self.btn_journal.setCheckable(True)
        self.btn_journal.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.btn_journal.toggled.connect(self.toggle_journal_drawer)
        top_bar.addWidget(self.btn_journal)

        self.btn_theme = QtWidgets.QPushButton("Сменить тему")
        self.btn_theme.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.btn_theme.clicked.connect(self.toggle_theme)
        top_bar.addWidget(self.btn_theme)

        left_layout.addLayout(top_bar)

        self.uid_group = QtWidgets.QGroupBox("UID карты")
        uid_layout = QtWidgets.QVBoxLayout(self.uid_group)
        uid_layout.setSpacing(6)

        uid_row = QtWidgets.QHBoxLayout()
        uid_row.setSpacing(8)

        self.uid_input = UidLineEdit()
        self.uid_input.setObjectName("uid_input")
        self.uid_input.setAccessibleName("UID карты (RAW HEX)")
        self.uid_input.setMaxLength(32)
        self.uid_input.setClearButtonEnabled(True)
        self.uid_input.setPlaceholderText("4–14 HEX, например 04A1B2C3D4E5F6")
        validator = QtGui.QRegularExpressionValidator(QtCore.QRegularExpression("^[0-9A-Fa-f]{0,32}$"), self)
        self.uid_input.setValidator(validator)
        self.uid_input.textChanged.connect(self.on_uid_text_changed)
        self.uid_input.paste_rejected.connect(self.on_uid_paste_rejected)
        self.uid_input.inputRejected.connect(self.on_uid_input_rejected)
        self.uid_input.editingFinished.connect(self.normalize_uid_input)
        uid_row.addWidget(self.uid_input, 1)

        self.btn_take_uid = QtWidgets.QPushButton("Взять из считывателя")
        self.btn_take_uid.setObjectName("btn_take_uid")
        self.btn_take_uid.setAccessibleName("Взять UID из считывателя")
        self.btn_take_uid.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.btn_take_uid.setEnabled(False)
        self.btn_take_uid.setToolTip(error_text("E-UID6"))
        self.btn_take_uid.clicked.connect(self.take_uid_from_reader)
        uid_row.addWidget(self.btn_take_uid)

        uid_layout.addLayout(uid_row)

        self.lbl_uid_message = QtWidgets.QLabel(self.UID_HINT_EMPTY)
        self.lbl_uid_message.setObjectName("uid_hint")
        self.lbl_uid_message.setWordWrap(True)
        uid_layout.addWidget(self.lbl_uid_message)

        left_layout.addWidget(self.uid_group)

        self.formats_group = QtWidgets.QGroupBox("Форматы UID")
        formats_layout = QtWidgets.QVBoxLayout(self.formats_group)
        formats_layout.setSpacing(6)

        self.table_formats = QtWidgets.QTableWidget(len(OUTPUT_FORMATS), 3)
        self.table_formats.setObjectName("uid_formats")
        self.table_formats.setAccessibleName("Форматы UID")
        self.table_formats.setHorizontalHeaderLabels(["Формат", "Значение", "Копировать"])
        self.table_formats.verticalHeader().setVisible(False)
        self.table_formats.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table_formats.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table_formats.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.table_formats.setAlternatingRowColors(True)
        self.table_formats.setShowGrid(False)
        self.table_formats.setWordWrap(False)
        self.table_formats.setVerticalScrollMode(QtWidgets.QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table_formats.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        header = self.table_formats.horizontalHeader()
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Fixed)
        self.table_formats.setColumnWidth(0, 150)
        self.table_formats.setColumnWidth(2, 96)

        for row, (label, key) in enumerate(display_rows()):
            item_label = QtWidgets.QTableWidgetItem(label)
            item_label.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled | QtCore.Qt.ItemFlag.ItemIsSelectable)
            item_value = QtWidgets.QTableWidgetItem("—")
            item_value.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled | QtCore.Qt.ItemFlag.ItemIsSelectable)
            self.table_formats.setItem(row, 0, item_label)
            self.table_formats.setItem(row, 1, item_value)
            btn_copy = QtWidgets.QToolButton()
            btn_copy.setText("Копировать")
            btn_copy.setObjectName("uid_copy")
            btn_copy.setAccessibleName(f"Копировать {label}")
            btn_copy.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            btn_copy.setEnabled(False)
            btn_copy.setFixedSize(88, 24)
            btn_copy.clicked.connect(lambda checked=False, k=key: self.copy_format(k))
            self.table_formats.setCellWidget(row, 2, btn_copy)

        self.table_formats.cellDoubleClicked.connect(self.on_format_double_clicked)
        self.table_formats.installEventFilter(self)
        formats_layout.addWidget(self.table_formats)

        self.lbl_copy_toast = QtWidgets.QLabel("")
        self.lbl_copy_toast.setObjectName("copy_toast")
        self.lbl_copy_toast.setVisible(False)
        formats_layout.addWidget(self.lbl_copy_toast)

        self._toast_timer = QtCore.QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self.hide_copy_toast)

        left_layout.addWidget(self.formats_group, 1)

        self.settings_group = QtWidgets.QGroupBox("Настройки")
        settings_layout = QtWidgets.QVBoxLayout(self.settings_group)
        settings_layout.setSpacing(4)

        fmt_row = QtWidgets.QHBoxLayout()
        self.lbl_output_fmt = QtWidgets.QLabel("Формат вывода считывателя (в место установки курсора):")
        fmt_row.addWidget(self.lbl_output_fmt, 1)
        self.combo_format = QtWidgets.QComboBox()
        self.combo_format.addItems(OUTPUT_FORMATS)
        saved_fmt = migrate_format_name(self.cfg.get("output_format"))
        idx = self.combo_format.findText(saved_fmt)
        if idx < 0:
            idx = 0
        self.combo_format.setCurrentIndex(idx)
        self.combo_format.currentIndexChanged.connect(self.save_settings)
        fmt_row.addWidget(self.combo_format)
        settings_layout.addLayout(fmt_row)

        self.chk_uid_autofill = QtWidgets.QCheckBox("Автозаполнять UID при чтении карты")
        self.chk_uid_autofill.setChecked(bool(self.cfg.get("uid_autofill", True)))
        self.chk_uid_autofill.stateChanged.connect(self.save_settings)
        settings_layout.addWidget(self.chk_uid_autofill)

        self.chk_pad_7b = QtWidgets.QCheckBox("Дополнять 4-байтовый UID до 7 байт (Direct)")
        self.chk_pad_7b.setChecked(bool(self.cfg.get("pad_4b_to_7b", True)))
        self.chk_pad_7b.stateChanged.connect(self.on_pad_changed)
        settings_layout.addWidget(self.chk_pad_7b)

        self.chk_append_enter = QtWidgets.QCheckBox("Автоматически нажимать Enter после ввода")
        self.chk_append_enter.setChecked(bool(self.cfg.get("append_enter", False)))
        self.chk_append_enter.stateChanged.connect(self.save_settings)
        settings_layout.addWidget(self.chk_append_enter)

        self.chk_warn_focus = QtWidgets.QCheckBox("Предупреждать, если курсор не в поле ввода")
        self.chk_warn_focus.setChecked(bool(self.cfg.get("warn_no_focus", True)))
        self.chk_warn_focus.stateChanged.connect(self.save_settings)
        settings_layout.addWidget(self.chk_warn_focus)

        self.chk_sound = QtWidgets.QCheckBox("Звуковой сигнал при чтении")
        self.chk_sound.setChecked(bool(self.cfg.get("sound_feedback", False)))
        self.chk_sound.stateChanged.connect(self.save_settings)
        settings_layout.addWidget(self.chk_sound)

        self.chk_autorun = QtWidgets.QCheckBox("Запускать при старте Windows")
        self.chk_autorun.setChecked(bool(self.cfg.get("autorun", False)))
        self.chk_autorun.stateChanged.connect(self.toggle_autorun)
        settings_layout.addWidget(self.chk_autorun)

        self.chk_tray_startup = QtWidgets.QCheckBox("Сворачивать в трей при автозапуске")
        self.chk_tray_startup.setChecked(bool(self.cfg.get("minimize_to_tray_on_startup", True)))
        self.chk_tray_startup.stateChanged.connect(self.save_settings)
        settings_layout.addWidget(self.chk_tray_startup)

        self.chk_tray_manual = QtWidgets.QCheckBox("Сворачивать в трей при ручном запуске")
        self.chk_tray_manual.setChecked(bool(self.cfg.get("minimize_to_tray_on_manual_launch", False)))
        self.chk_tray_manual.stateChanged.connect(self.save_settings)
        settings_layout.addWidget(self.chk_tray_manual)

        self.chk_tray_close = QtWidgets.QCheckBox("Сворачивать в трей при закрытии")
        self.chk_tray_close.setChecked(bool(self.cfg.get("minimize_to_tray_on_close", True)))
        self.chk_tray_close.stateChanged.connect(self.save_settings)
        settings_layout.addWidget(self.chk_tray_close)

        left_layout.addWidget(self.settings_group)

        self.lbl_copyright = QtWidgets.QLabel()
        self.lbl_copyright.setObjectName("lbl_copyright")
        self.lbl_copyright.setTextFormat(QtCore.Qt.TextFormat.RichText)
        self.lbl_copyright.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.lbl_copyright.setWordWrap(True)
        self.lbl_copyright.setOpenExternalLinks(True)
        self.lbl_copyright.setAccessibleName("Копирайт R4Y (Rimpo777) и ссылки проекта")
        self.lbl_copyright.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed)
        self.lbl_copyright.setText(self._footer_html())
        left_layout.addWidget(self.lbl_copyright)

        self.root_layout.addWidget(self.left_container, 55)

        self.journal_group = QtWidgets.QGroupBox("Журнал")
        self.journal_group.setVisible(False)
        journal_layout = QtWidgets.QVBoxLayout(self.journal_group)

        self.table_journal = QtWidgets.QTableWidget(0, 3)
        self.table_journal.setHorizontalHeaderLabels(["Прочитан UID:", "Конвертирован в:", "Время:"])
        self.table_journal.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table_journal.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table_journal.setAlternatingRowColors(True)
        self.table_journal.verticalHeader().setVisible(False)
        self.table_journal.setVerticalScrollMode(QtWidgets.QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table_journal.setWordWrap(False)
        header = self.table_journal.horizontalHeader()
        header.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        journal_layout.addWidget(self.table_journal, 1)

        journal_btns = QtWidgets.QHBoxLayout()
        journal_btns.setSpacing(6)

        self.btn_copy_all = QtWidgets.QPushButton("Копировать все")
        self.btn_copy_all.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.btn_copy_all.clicked.connect(self.copy_all_journal)
        journal_btns.addWidget(self.btn_copy_all)

        self.btn_clear_all = QtWidgets.QPushButton("Очистить все")
        self.btn_clear_all.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.btn_clear_all.clicked.connect(self.clear_all_journal)
        journal_btns.addWidget(self.btn_clear_all)

        self.btn_export_journal = QtWidgets.QPushButton("Экспорт")
        self.btn_export_journal.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.btn_export_journal.clicked.connect(self.export_journal)
        journal_btns.addWidget(self.btn_export_journal)

        journal_layout.addLayout(journal_btns)

        self.root_layout.addWidget(self.journal_group, 45)

    def toggle_journal_drawer(self, checked):
        if self._preview_active:
            self._finish_scale_preview(force=True)
        self.drawer_visible = checked
        self.journal_group.setVisible(checked)
        self._update_window_bounds(apply_resize=True)
        self.apply_theme_and_scale()

    def append_journal_entry(self, raw_uid, converted_uid, scan_time):
        while self.table_journal.rowCount() >= MAX_LOG_ENTRIES:
            self.table_journal.removeRow(self.table_journal.rowCount() - 1)

        self.table_journal.insertRow(0)
        items = (
            QtWidgets.QTableWidgetItem(raw_uid),
            QtWidgets.QTableWidgetItem(converted_uid),
            QtWidgets.QTableWidgetItem(scan_time),
        )
        for col, item in enumerate(items):
            item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            self.table_journal.setItem(0, col, item)

        self.table_journal.resizeRowToContents(0)

    def _format_journal_text(self):
        lines = ["Прочитан UID:\tКонвертирован в:\tВремя:"]
        for row in range(self.table_journal.rowCount()):
            c0 = self.table_journal.item(row, 0).text() if self.table_journal.item(row, 0) else ""
            c1 = self.table_journal.item(row, 1).text() if self.table_journal.item(row, 1) else ""
            c2 = self.table_journal.item(row, 2).text() if self.table_journal.item(row, 2) else ""
            lines.append(f"{c0}\t{c1}\t{c2}")
        return "\n".join(lines)

    def copy_all_journal(self):
        if self.table_journal.rowCount() == 0:
            return
        QtWidgets.QApplication.clipboard().setText(self._format_journal_text())
        orig_text = self.btn_copy_all.text()
        self.btn_copy_all.setText("Скопировано!")
        QtCore.QTimer.singleShot(1200, lambda: self.btn_copy_all.setText(orig_text))

    def clear_all_journal(self):
        if self.table_journal.rowCount() == 0:
            return
        msg = QtWidgets.QMessageBox(self)
        msg.setWindowTitle("Подтверждение")
        msg.setIcon(QtWidgets.QMessageBox.Icon.Question)
        msg.setText("Точно очистить?")
        btn_yes = msg.addButton("Да", QtWidgets.QMessageBox.ButtonRole.YesRole)
        msg.addButton("Нет", QtWidgets.QMessageBox.ButtonRole.NoRole)
        msg.exec()

        if msg.clickedButton() == btn_yes:
            self.table_journal.setRowCount(0)

    def export_journal(self):
        if self.table_journal.rowCount() == 0:
            QtWidgets.QMessageBox.information(self, "Журнал пуст", "Нет записей для экспорта.")
            return

        answer = QtWidgets.QMessageBox.question(
            self,
            "Экспорт журнала",
            "Журнал содержит UID прочитанных карт и может быть связан с людьми. Передавайте файл только при наличии правового основания. Продолжить?",
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.Cancel,
            QtWidgets.QMessageBox.StandardButton.Cancel
        )
        if answer != QtWidgets.QMessageBox.StandardButton.Yes:
            return

        default_name = f"uid_journal_{time.strftime('%Y%m%d_%H%M%S')}.txt"
        save_path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Экспорт журнала прочитанных UID",
            default_name,
            "Текстовые файлы (*.txt);;Все файлы (*)"
        )
        if not save_path:
            return

        with open(save_path, "w", encoding="utf-8") as f:
            f.write(self._format_journal_text() + "\n")

        QtWidgets.QMessageBox.information(
            self,
            "Экспорт завершён",
            f"Журнал успешно сохранён в файл:\n{os.path.abspath(save_path)}"
        )

    def on_readers_list_updated(self, reader_names, active_name):
        if not reader_names:
            self.lbl_status.setText(f"{error_text('E-UID6')} Ожидание...")
            self.lbl_status.setVisible(True)
            self.combo_readers.setVisible(False)
            self.btn_take_uid.setEnabled(False)
            self.btn_take_uid.setToolTip(error_text("E-UID6"))
            return

        self.btn_take_uid.setEnabled(True)
        self.btn_take_uid.setToolTip("")

        if len(reader_names) == 1:
            self.lbl_status.setText(f"Подключен: {reader_names[0]}")
            self.lbl_status.setVisible(True)
            self.combo_readers.setVisible(False)
        else:
            self.lbl_status.setText("Считыватель:")
            self.lbl_status.setVisible(True)
            self.combo_readers.blockSignals(True)
            self.combo_readers.clear()
            self.combo_readers.addItems(reader_names)
            self.combo_readers.setCurrentText(active_name)
            self.combo_readers.blockSignals(False)
            self.combo_readers.setVisible(True)

    def on_reader_selected_by_user(self, reader_name):
        if reader_name:
            self.worker.set_target_reader(reader_name)

    def init_tray(self):
        self.tray_icon = QtWidgets.QSystemTrayIcon(self)

        icon_path = resource_path(ICON_FILENAME)
        if os.path.exists(icon_path):
            app_icon = QtGui.QIcon(icon_path)
        else:
            pixmap = QtGui.QPixmap(32, 32)
            pixmap.fill(QtCore.Qt.GlobalColor.transparent)
            painter = QtGui.QPainter(pixmap)
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            painter.setBrush(QtGui.QBrush(QtGui.QColor("#007acc")))
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.drawRoundedRect(4, 4, 24, 24, 5, 5)
            painter.end()
            app_icon = QtGui.QIcon(pixmap)

        self.setWindowIcon(app_icon)
        self.tray_icon.setIcon(app_icon)
        self.tray_icon.setToolTip(f"{APP_NAME} v{APP_VERSION}")

        tray_menu = QtWidgets.QMenu()
        tray_menu.setStyleSheet("font-family: Arial;")
        act_show = tray_menu.addAction("Развернуть окно")
        act_show.triggered.connect(self.show_window)
        tray_menu.addSeparator()
        act_exit = tray_menu.addAction("Выход")
        act_exit.triggered.connect(self.close_application)

        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.activated.connect(self.on_tray_activated)
        self.tray_icon.show()

    def on_tray_activated(self, reason):
        if reason in (QtWidgets.QSystemTrayIcon.ActivationReason.DoubleClick, QtWidgets.QSystemTrayIcon.ActivationReason.Trigger):
            if self.isVisible() and not self.isMinimized():
                self._hide_to_tray()
            else:
                self.show_window()

    def show_window(self):
        self.show()
        self.setWindowState(self.windowState() & ~QtCore.Qt.WindowState.WindowMinimized | QtCore.Qt.WindowState.WindowActive)
        self.activateWindow()

    def _hide_to_tray(self):
        if self._preview_active:
            self._finish_scale_preview(force=True)
        self.hide()
        self.tray_icon.showMessage(
            APP_NAME,
            "Программа свернута в системный трей.",
            QtWidgets.QSystemTrayIcon.MessageIcon.Information,
            2000
        )

    def showEvent(self, event):
        super().showEvent(event)
        if not self._preview_ready:
            self._preview_arm_timer.start()

    def changeEvent(self, event):
        if event.type() == QtCore.QEvent.Type.WindowStateChange and self.isMinimized():
            QtCore.QTimer.singleShot(0, self._hide_to_tray)
        super().changeEvent(event)

    def closeEvent(self, event):
        if self.cfg.get("minimize_to_tray_on_close", True):
            event.ignore()
            self._hide_to_tray()
        else:
            event.accept()
            self.close_application()

    def close_application(self):
        self._preview_arm_timer.stop()
        self._cancel_scale_preview()
        self._save_window_scale()
        self.worker.stop()
        QtWidgets.QApplication.instance().quit()

    def save_settings(self):
        self.cfg["output_format"] = self.combo_format.currentText()
        self.cfg["uid_autofill"] = self.chk_uid_autofill.isChecked()
        self.cfg["pad_4b_to_7b"] = self.chk_pad_7b.isChecked()
        self.cfg["append_enter"] = self.chk_append_enter.isChecked()
        self.cfg["warn_no_focus"] = self.chk_warn_focus.isChecked()
        self.cfg["sound_feedback"] = self.chk_sound.isChecked()
        self.cfg["minimize_to_tray_on_startup"] = self.chk_tray_startup.isChecked()
        self.cfg["minimize_to_tray_on_manual_launch"] = self.chk_tray_manual.isChecked()
        self.cfg["minimize_to_tray_on_close"] = self.chk_tray_close.isChecked()
        ConfigManager.save(self.cfg)

    def toggle_autorun(self, state):
        self.cfg["autorun"] = state
        ConfigManager.save(self.cfg)

        exe_path = f'"{os.path.abspath(sys.argv[0])}" --tray'
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_RUN_KEY, 0, winreg.KEY_ALL_ACCESS)
            if state:
                winreg.SetValueEx(key, "ACR Reader Agent", 0, winreg.REG_SZ, exe_path)
            else:
                try:
                    winreg.DeleteValue(key, "ACR Reader Agent")
                except FileNotFoundError:
                    pass
            winreg.CloseKey(key)
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, "Ошибка реестра", f"Не удалось изменить автозапуск: {e}")

    def on_uid_text_changed(self, text):
        uid, error = validate_uid(text)
        if error:
            self.set_uid_message(error_text(error, len(normalize_text(text))), True)
            self.fill_formats(None)
            return
        if not uid:
            self.set_uid_message(self.UID_HINT_EMPTY, False)
            self.fill_formats(None)
            return
        if len(uid) == 4 and self.chk_pad_7b.isChecked():
            self.set_uid_message(self.UID_HINT_4B, False)
        elif len(uid) not in (4, 7):
            self.set_uid_message(error_text("E-UID4", len(uid)), False)
        else:
            self.set_uid_message(self.UID_HINT_EMPTY, False)
        self.fill_formats(uid)

    def on_uid_paste_rejected(self, message):
        self.set_uid_message(message, True)

    def on_uid_input_rejected(self):
        text = normalize_text(self.uid_input.text())
        if len(text) >= 14:
            self.set_uid_message(error_text("E-UID3", len(text)), True)
        else:
            self.set_uid_message(error_text("E-UID1"), True)

    def normalize_uid_input(self):
        text = self.uid_input.text()
        normalized = normalize_text(text)
        if normalized != text:
            self.uid_input.setText(normalized)

    def set_uid_message(self, text, is_error):
        self.lbl_uid_message.setText(text)
        name = "uid_error" if is_error else "uid_hint"
        if self.lbl_uid_message.objectName() != name:
            self.lbl_uid_message.setObjectName(name)
            self.lbl_uid_message.style().unpolish(self.lbl_uid_message)
            self.lbl_uid_message.style().polish(self.lbl_uid_message)
        self.uid_input.setProperty("invalid", "true" if is_error else "false")
        self.uid_input.style().unpolish(self.uid_input)
        self.uid_input.style().polish(self.uid_input)

    def fill_formats(self, uid_bytes):
        self._current_uid = uid_bytes
        if not uid_bytes:
            self._format_values = {}
            for row in range(self.table_formats.rowCount()):
                self.table_formats.item(row, 1).setText("—")
                btn = self.table_formats.cellWidget(row, 2)
                if btn is not None:
                    btn.setEnabled(False)
            self.update_card_row_style()
            return
        data = calculate_formats(uid_bytes, self.chk_pad_7b.isChecked())
        self._format_values = data
        for row, (label, key) in enumerate(display_rows()):
            value = output_value(data, key)
            self.table_formats.item(row, 1).setText(value)
            btn = self.table_formats.cellWidget(row, 2)
            if btn is not None:
                btn.setEnabled(value not in ("", "—"))
        self.update_card_row_style()

    def update_card_row_style(self):
        row = self.card_number_row()
        if row < 0:
            return
        item = self.table_formats.item(row, 1)
        font = item.font()
        font.setBold(True)
        item.setFont(font)
        color = "#3fb950" if self.cfg.get("theme") == "dark" else "#1a7f37"
        item.setForeground(QtGui.QBrush(QtGui.QColor(color)))

    def card_number_row(self):
        for row, (label, key) in enumerate(display_rows()):
            if key == 'Wiegand 26 ("Номер карты")':
                return row
        return -1

    def on_pad_changed(self):
        self.save_settings()
        self.on_uid_text_changed(self.uid_input.text())

    def take_uid_from_reader(self):
        if self.last_scanned_bytes is None:
            self.set_uid_message("Считыватель ещё не прочитал карту. Приложите карту к считывателю и повторите.", True)
            return
        if len(self.last_scanned_bytes) > 7:
            self.set_uid_message(error_text("E-UID3b"), True)
            return
        self.uid_input.setText(bytes(self.last_scanned_bytes).hex().upper())

    def copy_format(self, key):
        value = output_value(self._format_values, key)
        if not value or value == "—":
            return
        QtWidgets.QApplication.clipboard().setText(value)
        self.show_copy_toast(f"Скопировано: {key}")

    def copy_row(self, row):
        if row < 0:
            return
        item = self.table_formats.item(row, 1)
        if item is None:
            return
        value = item.text()
        if not value or value == "—":
            return
        QtWidgets.QApplication.clipboard().setText(value)
        label = self.table_formats.item(row, 0).text()
        self.show_copy_toast(f"Скопировано: {label}")

    def show_copy_toast(self, text):
        self.lbl_copy_toast.setText(text)
        self.lbl_copy_toast.setVisible(True)
        self._toast_timer.start(2000)

    def hide_copy_toast(self):
        self.lbl_copy_toast.setVisible(False)

    def on_format_double_clicked(self, row, column):
        self.copy_row(row)

    def eventFilter(self, obj, event):
        if obj is self.table_formats and event.type() == QtCore.QEvent.Type.KeyPress:
            key = event.key()
            is_copy = event.matches(QtGui.QKeySequence.StandardKey.Copy) or (
                key == QtCore.Qt.Key.Key_C and event.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier
            )
            if is_copy or key in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
                self.copy_row(self.table_formats.currentRow())
                return True
        return super().eventFilter(obj, event)

    def show_cursor_warning_popup(self):
        if self._cursor_popup is None:
            self._cursor_popup = CursorWarningPopup(self.cfg["theme"], self)
        self._cursor_popup.trigger(self.cfg["theme"])

    def on_card_scanned(self, uid_bytes, connection):
        uid_bytes = bytes(uid_bytes)
        self.last_scanned_bytes = uid_bytes
        scan_time = time.strftime("%H:%M:%S")

        if len(uid_bytes) > 7:
            self.set_uid_message(error_text("E-UID3b"), True)
            return

        data = calculate_formats(uid_bytes, self.chk_pad_7b.isChecked())
        target_str = output_value(data, self.cfg["output_format"])

        if self.cfg.get("uid_autofill", True):
            self.uid_input.setText(uid_bytes.hex().upper())

        self.append_journal_entry(data["RAW_HEX"], target_str, scan_time)

        focus = QtWidgets.QApplication.focusWidget()
        text_inputs = (QtWidgets.QLineEdit, QtWidgets.QTextEdit, QtWidgets.QPlainTextEdit)
        if focus is not None and self.isActiveWindow() and isinstance(focus, text_inputs) and self.isAncestorOf(focus):
            return

        if self.cfg["warn_no_focus"]:
            own_hwnd = int(self.winId())
            has_focus = has_active_caret_focus(own_hwnd)

            if not has_focus:
                if self.cfg["sound_feedback"]:
                    winsound.Beep(800, 300)

                if not self.isVisible() or self.isMinimized():
                    self.tray_icon.showMessage(
                        "Внимание",
                        "Курсор не стоит в поле ввода, чтение UID отменено!",
                        QtWidgets.QSystemTrayIcon.MessageIcon.Warning,
                        3000
                    )
                else:
                    self.show_cursor_warning_popup()
                return

        if self.cfg["sound_feedback"]:
            winsound.Beep(2400, 120)

        self.keyboard.type(target_str)

        if self.cfg.get("append_enter", False):
            self.keyboard.press(Key.enter)
            self.keyboard.release(Key.enter)

    def on_card_removed(self):
        pass

    def toggle_theme(self):
        if self._preview_active:
            self._finish_scale_preview(force=True)
        new_theme = "light" if self.cfg["theme"] == "dark" else "dark"
        self.cfg["theme"] = new_theme
        ConfigManager.save(self.cfg)
        self.apply_theme_and_scale()

    def apply_theme_and_scale(self):
        s = self.current_scale
        f_base = max(8, round(12 * s))
        f_small = max(8, round(11 * s))
        f_hint = max(7, round(10 * s))
        f_big = max(11, round(14 * s))
        f_table = max(8, round(11 * s))
        pad_v = max(3, round(5 * s))
        pad_h = max(6, round(10 * s))
        chk_sz = max(13, round(16 * s))
        btn_h = max(28, round(34 * s))

        self.btn_take_uid.setFixedHeight(btn_h)
        self.uid_input.setStyleSheet(f"font-size: {f_big}px; font-weight: 700;")
        self.table_formats.setMinimumHeight(max(182, round(196 * s)))
        self.table_formats.setColumnWidth(0, max(150, round(170 * s)))
        self.table_formats.setColumnWidth(2, max(96, round(96 * s)))

        self.lbl_status.setStyleSheet(f"font-family: Arial; font-size: {f_small}px; font-weight: bold;")

        self.lbl_copyright.setStyleSheet(f"""
            QLabel#lbl_copyright {{
                font-family: Arial;
                font-size: {f_small}px;
                font-weight: 600;
                letter-spacing: 0.2px;
                padding-top: {max(6, round(8 * s))}px;
                padding-bottom: {max(3, round(4 * s))}px;
                padding-left: {max(4, round(6 * s))}px;
                padding-right: {max(4, round(6 * s))}px;
                background: transparent;
            }}
        """)
        self.lbl_copyright.setMinimumHeight(max(24, round(28 * s)))

        if self.cfg["theme"] == "dark":
            self.setStyleSheet(f"""
                QMainWindow, QWidget {{ background-color: #0f1216; color: #f0f3f6; font-family: Arial, sans-serif; font-size: {f_base}px; }}
                QGroupBox {{ border: 1px solid #232931; border-radius: 8px; margin-top: {round(10 * s)}px; font-weight: bold; font-size: {f_base}px; padding-top: {round(14 * s)}px; font-family: Arial, sans-serif; }}
                QGroupBox::title {{ subcontrol-origin: margin; left: 14px; padding: 0 5px; color: #58a6ff; font-family: Arial, sans-serif; }}
                QLineEdit, QSpinBox {{ background-color: #161b22; border: 1px solid #30363d; border-radius: 5px; padding: {pad_v}px; color: #58a6ff; font-family: Arial, sans-serif; font-size: {f_base}px; }}
                QLineEdit#uid_input {{ background-color: #161b22; border: 1px solid #30363d; border-radius: 6px; padding: {pad_v}px {pad_h}px; color: #f0f3f6; selection-background-color: #1f6feb; }}
                QLineEdit#uid_input[invalid="true"] {{ border-color: #f85149; }}
                QLabel#uid_hint {{ color: #8b949e; font-size: {f_hint}px; padding: 1px 0px 2px 0px; }}
                QLabel#uid_error {{ color: #f85149; font-size: {f_hint}px; padding: 1px 0px 2px 0px; }}
                QLabel#copy_toast {{ color: #3fb950; font-size: {f_hint}px; padding: 2px 0px; }}
                QLabel#lbl_copyright {{ font-family: Arial; font-size: {f_small}px; font-weight: 600; letter-spacing: 0.2px; padding-top: {max(6, round(8 * s))}px; padding-bottom: {max(3, round(4 * s))}px; padding-left: {max(4, round(6 * s))}px; padding-right: {max(4, round(6 * s))}px; background: transparent; }}
                QComboBox, QPushButton {{ background-color: #21262d; border: 1px solid #30363d; border-radius: 6px; padding: {pad_v}px {pad_h}px; font-weight: 500; font-family: Arial, sans-serif; font-size: {f_base}px; }}
                QPushButton:hover {{ background-color: #30363d; }}
                QPushButton:checked {{ background-color: #1f6feb; border-color: #58a6ff; color: #ffffff; }}
                QPushButton#btn_take_uid {{ background-color: #1f6feb; border-color: #1f6feb; color: #ffffff; font-weight: 600; }}
                QPushButton#btn_take_uid:hover {{ background-color: #388bfd; }}
                QCheckBox {{ spacing: {round(8 * s)}px; font-size: {f_base}px; font-family: Arial, sans-serif; }}
                QCheckBox::indicator {{ width: {chk_sz}px; height: {chk_sz}px; border-radius: 3px; border: 1px solid #30363d; background: #161b22; }}
                QCheckBox::indicator:checked {{ background-color: #238636; border-color: #2ea043; }}
                QTableWidget {{ background-color: #161b22; alternate-background-color: #1c2128; color: #f0f3f6; gridline-color: #30363d; border: 1px solid #30363d; border-radius: 5px; font-family: Arial, sans-serif; font-size: {f_table}px; }}
                QTableWidget#uid_formats {{ border: 1px solid #30363d; border-radius: 6px; }}
                QHeaderView::section {{ background-color: #21262d; color: #58a6ff; border: 1px solid #30363d; padding: {pad_v}px; font-weight: bold; font-family: Arial, sans-serif; font-size: {f_table}px; }}
                QToolButton#uid_copy {{ background: transparent; border: none; color: #58a6ff; font-size: 11px; padding: 0px; }}
                QToolButton#uid_copy:hover {{ background-color: #30363d; border-radius: 4px; }}
                QToolButton#uid_copy:disabled {{ color: #6e7681; background: transparent; }}
                QToolButton#uid_copy:disabled:hover {{ background: transparent; }}
                QMenu {{ background-color: #161b22; color: #f0f3f6; border: 1px solid #30363d; font-family: Arial, sans-serif; }}
                QMenu::item:selected {{ background-color: #1f6feb; }}
            """)
        else:
            self.setStyleSheet(f"""
                QMainWindow, QWidget {{ background-color: #f6f8fa; color: #24292f; font-family: Arial, sans-serif; font-size: {f_base}px; }}
                QGroupBox {{ border: 1px solid #d0d7de; border-radius: 8px; margin-top: {round(10 * s)}px; font-weight: bold; font-size: {f_base}px; padding-top: {round(14 * s)}px; font-family: Arial, sans-serif; }}
                QGroupBox::title {{ subcontrol-origin: margin; left: 14px; padding: 0 5px; color: #0969da; font-family: Arial, sans-serif; }}
                QLineEdit, QSpinBox {{ background-color: #ffffff; border: 1px solid #d0d7de; border-radius: 5px; padding: {pad_v}px; color: #0969da; font-family: Arial, sans-serif; font-size: {f_base}px; }}
                QLineEdit#uid_input {{ background-color: #ffffff; border: 1px solid #d0d7de; border-radius: 6px; padding: {pad_v}px {pad_h}px; color: #24292f; selection-background-color: #0969da; }}
                QLineEdit#uid_input[invalid="true"] {{ border-color: #cf222e; }}
                QLabel#uid_hint {{ color: #57606a; font-size: {f_hint}px; padding: 1px 0px 2px 0px; }}
                QLabel#uid_error {{ color: #cf222e; font-size: {f_hint}px; padding: 1px 0px 2px 0px; }}
                QLabel#copy_toast {{ color: #1a7f37; font-size: {f_hint}px; padding: 2px 0px; }}
                QLabel#lbl_copyright {{ font-family: Arial; font-size: {f_small}px; font-weight: 600; letter-spacing: 0.2px; padding-top: {max(6, round(8 * s))}px; padding-bottom: {max(3, round(4 * s))}px; padding-left: {max(4, round(6 * s))}px; padding-right: {max(4, round(6 * s))}px; background: transparent; }}
                QComboBox, QPushButton {{ background-color: #ffffff; border: 1px solid #d0d7de; border-radius: 6px; padding: {pad_v}px {pad_h}px; font-family: Arial, sans-serif; font-size: {f_base}px; }}
                QPushButton:hover {{ background-color: #f3f4f6; }}
                QPushButton:checked {{ background-color: #0969da; border-color: #0969da; color: #ffffff; }}
                QPushButton#btn_take_uid {{ background-color: #0969da; border-color: #0969da; color: #ffffff; font-weight: 600; }}
                QPushButton#btn_take_uid:hover {{ background-color: #0a5fc0; }}
                QCheckBox {{ spacing: {round(8 * s)}px; font-size: {f_base}px; font-family: Arial, sans-serif; }}
                QCheckBox::indicator {{ width: {chk_sz}px; height: {chk_sz}px; border-radius: 3px; border: 1px solid #d0d7de; background: #ffffff; }}
                QCheckBox::indicator:checked {{ background-color: #1f883d; border-color: #1f883d; }}
                QTableWidget {{ background-color: #ffffff; alternate-background-color: #f6f8fa; color: #24292f; gridline-color: #d0d7de; border: 1px solid #d0d7de; border-radius: 5px; font-family: Arial, sans-serif; font-size: {f_table}px; }}
                QTableWidget#uid_formats {{ border: 1px solid #d0d7de; border-radius: 6px; }}
                QHeaderView::section {{ background-color: #eaeef2; color: #0969da; border: 1px solid #d0d7de; padding: {pad_v}px; font-weight: bold; font-family: Arial, sans-serif; font-size: {f_table}px; }}
                QToolButton#uid_copy {{ background: transparent; border: none; color: #0969da; font-size: 11px; padding: 0px; }}
                QToolButton#uid_copy:hover {{ background-color: #eaeef2; border-radius: 4px; }}
                QToolButton#uid_copy:disabled {{ color: #8c959f; background: transparent; }}
                QToolButton#uid_copy:disabled:hover {{ background: transparent; }}
                QMenu {{ background-color: #ffffff; color: #24292f; border: 1px solid #d0d7de; font-family: Arial, sans-serif; }}
                QMenu::item:selected {{ background-color: #0969da; color: #ffffff; }}
            """)

        self.lbl_copyright.setText(self._footer_html())
        self.update_card_row_style()

_instance_mutex = None


if __name__ == "__main__":
    app = QtWidgets.QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setFont(QtGui.QFont("Arial", 9))

    already_running, _instance_mutex = check_single_instance()
    if already_running:
        msg_box = QtWidgets.QMessageBox()
        msg_box.setWindowTitle("Программа уже запущена")
        msg_box.setIcon(QtWidgets.QMessageBox.Icon.Warning)
        msg_box.setText(
            "Экземпляр программы уже запущен и работает в системе!\n\n"
            "Пожалуйста, закройте предыдущий экземпляр перед запуском нового."
        )
        msg_box.setStandardButtons(QtWidgets.QMessageBox.StandardButton.Ok)

        icon_path = resource_path(ICON_FILENAME)
        if os.path.exists(icon_path):
            msg_box.setWindowIcon(QtGui.QIcon(icon_path))

        msg_box.exec()
        sys.exit(0)

    window = MainWindow()

    if "--tray" in sys.argv:
        if window.cfg.get("minimize_to_tray_on_startup", True):
            window.hide()
        else:
            window.show()
    else:
        if window.cfg.get("minimize_to_tray_on_manual_launch", False):
            window.hide()
            window.tray_icon.showMessage(
                APP_NAME,
                "Программа запущена и свернута в системный трей.",
                QtWidgets.QSystemTrayIcon.MessageIcon.Information,
                2500
            )
        else:
            window.show()

    if window.isVisible():
        window.uid_input.setFocus()

    sys.exit(app.exec())
