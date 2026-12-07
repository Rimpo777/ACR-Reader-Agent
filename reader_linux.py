# Автор: R4Y (Rimpo) 2026
import sys
import os
import json
import time
import re

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from pynput.keyboard import Controller as KeyboardController, Key

from smartcard.System import readers
from smartcard.Exceptions import NoCardException, CardConnectionException

from uid_formats import OUTPUT_FORMATS, calculate_formats, display_rows, error_text, migrate_format_name, normalize_text, output_value, validate_uid

APP_NAME = "ACR Reader Agent"
CONFIG_FILE = os.path.expanduser("~/.config/r4y_acr_config.json")
AUTOSTART_DIR = os.path.expanduser("~/.config/autostart")
DESKTOP_FILE = os.path.join(AUTOSTART_DIR, "r4y_agent.desktop")
ICON_FILENAME = "app_icon.png"
SOCKET_NAME = "ACR_Reader_Agent_SingleInstance_Socket"



def resource_path(relative_path):
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)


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
    return _read_version_txt() or default


APP_VERSION = get_app_version()


class SingleInstanceGuard:
    def __init__(self, name=SOCKET_NAME):
        self.name = name
        self.server = None

    def is_running(self):
        socket = QLocalSocket()
        socket.connectToServer(self.name)
        if socket.waitForConnected(500):
            socket.disconnectFromServer()
            return True

        QLocalServer.removeServer(self.name)
        self.server = QLocalServer()
        self.server.listen(self.name)
        return False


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


class ConfigManager:
    DEFAULT_CONFIG = {
        "autorun": False,
        "minimize_to_tray_on_startup": True,
        "minimize_to_tray_on_manual_launch": False,
        "minimize_to_tray_on_close": True,
        "append_enter": False,
        "pad_4b_to_7b": True,
        "output_format": "HEX 4B Direct",
        "sound_feedback": False,
        "uid_autofill": True,
        "theme": "dark"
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
                    res.pop("warn_no_focus", None)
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
        data.pop("warn_no_focus", None)
        os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)


class ReaderWorker(QtCore.QThread):
    card_scanned = QtCore.pyqtSignal(list, object)
    card_removed = QtCore.pyqtSignal()
    status_msg = QtCore.pyqtSignal(str)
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
        while self.running:
            if self.paused:
                time.sleep(0.2)
                continue

            try:
                r_list = readers()
                reader_names = [str(r) for r in r_list]

                if not r_list:
                    if last_reader_names != []:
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

                selected_reader = None
                for r in r_list:
                    if str(r) == active_name:
                        selected_reader = r
                        break

                if not selected_reader:
                    time.sleep(0.3)
                    continue

                try:
                    connection = selected_reader.createConnection()
                    connection.connect()
                    GET_UID = [0xFF, 0xCA, 0x00, 0x00, 0x00]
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

        self.init_ui()
        self.init_tray()
        self.apply_theme(self.cfg["theme"])

        self.worker = ReaderWorker()
        self.worker.card_scanned.connect(self.on_card_scanned)
        self.worker.card_removed.connect(self.on_card_removed)
        self.worker.readers_list_updated.connect(self.on_readers_list_updated)
        self.worker.start()

    def init_ui(self):
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        self.setFixedSize(700, 960)

        central_widget = QtWidgets.QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QtWidgets.QVBoxLayout(central_widget)
        main_layout.setContentsMargins(20, 20, 20, 15)
        main_layout.setSpacing(10)

        top_bar = QtWidgets.QHBoxLayout()
        top_bar.setSpacing(10)
        self.lbl_status = QtWidgets.QLabel("Инициализация считывателя...")
        self.lbl_status.setStyleSheet("font-family: Arial; font-size: 11px; font-weight: bold;")
        top_bar.addWidget(self.lbl_status)

        self.combo_readers = QtWidgets.QComboBox()
        self.combo_readers.setVisible(False)
        self.combo_readers.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.combo_readers.setStyleSheet("font-family: Arial;")
        self.combo_readers.currentTextChanged.connect(self.on_reader_selected_by_user)
        top_bar.addWidget(self.combo_readers)

        top_bar.addStretch()

        self.btn_theme = QtWidgets.QPushButton("Сменить тему")
        self.btn_theme.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.btn_theme.setStyleSheet("font-family: Arial;")
        self.btn_theme.clicked.connect(self.toggle_theme)
        top_bar.addWidget(self.btn_theme)
        main_layout.addLayout(top_bar)

        uid_group = QtWidgets.QGroupBox("UID карты")
        uid_layout = QtWidgets.QVBoxLayout(uid_group)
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

        main_layout.addWidget(uid_group)

        self.formats_group = QtWidgets.QGroupBox("Форматы UID")
        disp_layout = QtWidgets.QVBoxLayout(self.formats_group)
        disp_layout.setSpacing(6)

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
        self.table_formats.setMinimumHeight(380)
        disp_layout.addWidget(self.table_formats)

        self.lbl_copy_toast = QtWidgets.QLabel("")
        self.lbl_copy_toast.setObjectName("copy_toast")
        self.lbl_copy_toast.setVisible(False)
        disp_layout.addWidget(self.lbl_copy_toast)

        self._toast_timer = QtCore.QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self.hide_copy_toast)

        main_layout.addWidget(self.formats_group, 1)

        settings_group = QtWidgets.QGroupBox("Параметры и правила вывода")
        set_layout = QtWidgets.QVBoxLayout(settings_group)
        set_layout.setSpacing(6)

        fmt_layout = QtWidgets.QHBoxLayout()
        fmt_layout.addWidget(QtWidgets.QLabel("Формат ввода по курсору:"))
        self.combo_format = QtWidgets.QComboBox()
        self.combo_format.setStyleSheet("font-family: Arial;")
        self.combo_format.addItems(OUTPUT_FORMATS)
        saved_fmt = migrate_format_name(self.cfg.get("output_format"))
        idx = self.combo_format.findText(saved_fmt)
        if idx < 0:
            idx = 0
        self.combo_format.setCurrentIndex(idx)
        self.combo_format.currentIndexChanged.connect(self.save_settings)
        fmt_layout.addWidget(self.combo_format)
        set_layout.addLayout(fmt_layout)

        self.chk_uid_autofill = QtWidgets.QCheckBox("Автозаполнять UID при чтении карты")
        self.chk_uid_autofill.setChecked(bool(self.cfg.get("uid_autofill", True)))
        self.chk_uid_autofill.stateChanged.connect(self.save_settings)
        set_layout.addWidget(self.chk_uid_autofill)

        self.chk_pad_7b = QtWidgets.QCheckBox("Добивать нулями 4-байтный HEX до 7 байт (в начало)")
        self.chk_pad_7b.setChecked(self.cfg["pad_4b_to_7b"])
        self.chk_pad_7b.toggled.connect(self.on_pad_changed)
        set_layout.addWidget(self.chk_pad_7b)

        self.chk_append_enter = QtWidgets.QCheckBox("Enter, для переноса строки (аля AviT)")
        self.chk_append_enter.setChecked(self.cfg.get("append_enter", False))
        self.chk_append_enter.toggled.connect(self.save_settings)
        set_layout.addWidget(self.chk_append_enter)

        self.chk_sound = QtWidgets.QCheckBox("Звуковое подтверждение чтения (Buzzer/Beep)")
        self.chk_sound.setChecked(self.cfg["sound_feedback"])
        self.chk_sound.toggled.connect(self.save_settings)
        set_layout.addWidget(self.chk_sound)

        self.chk_autorun = QtWidgets.QCheckBox("Автозапуск программы при старте Linux")
        self.chk_autorun.setChecked(self.cfg["autorun"])
        self.chk_autorun.toggled.connect(self.toggle_autorun)
        set_layout.addWidget(self.chk_autorun)

        self.chk_tray_startup = QtWidgets.QCheckBox("Сворачивать в системный трей при автозапуске")
        self.chk_tray_startup.setChecked(self.cfg["minimize_to_tray_on_startup"])
        self.chk_tray_startup.toggled.connect(self.save_settings)
        set_layout.addWidget(self.chk_tray_startup)

        self.chk_tray_manual = QtWidgets.QCheckBox("Сворачивать в трей (при запуске программы с ярлыка)")
        self.chk_tray_manual.setChecked(self.cfg.get("minimize_to_tray_on_manual_launch", False))
        self.chk_tray_manual.toggled.connect(self.save_settings)
        set_layout.addWidget(self.chk_tray_manual)

        self.chk_tray_close = QtWidgets.QCheckBox("Сворачивать в трей при закрытии")
        self.chk_tray_close.setChecked(self.cfg.get("minimize_to_tray_on_close", True))
        self.chk_tray_close.toggled.connect(self.save_settings)
        set_layout.addWidget(self.chk_tray_close)

        main_layout.addWidget(settings_group)

        main_layout.addStretch(1)

        self.lbl_copyright = QtWidgets.QLabel()
        self.lbl_copyright.setObjectName("lbl_copyright")
        self.lbl_copyright.setTextFormat(QtCore.Qt.TextFormat.RichText)
        self.lbl_copyright.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.lbl_copyright.setWordWrap(True)
        self.lbl_copyright.setOpenExternalLinks(True)
        self.lbl_copyright.setAccessibleName("Копирайт R4Y (Rimpo777) и ссылки проекта")
        self.lbl_copyright.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed
        )
        self.lbl_copyright.setMinimumHeight(28)
        self.lbl_copyright.setText(self._footer_html())
        main_layout.addWidget(self.lbl_copyright)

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
            painter.setBrush(QtGui.QBrush(QtGui.QColor("#007acc")))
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
            if self.isVisible():
                self._hide_to_tray()
            else:
                self.show_window()

    def show_window(self):
        self.show()
        self.setWindowState(self.windowState() & ~QtCore.Qt.WindowState.WindowMinimized | QtCore.Qt.WindowState.WindowActive)
        self.activateWindow()

    def _hide_to_tray(self):
        self.hide()
        self.tray_icon.showMessage(
            APP_NAME,
            "Программа свернута в системный трей.",
            QtWidgets.QSystemTrayIcon.MessageIcon.Information,
            2000
        )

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
        self.worker.stop()
        QtWidgets.QApplication.instance().quit()

    def save_settings(self):
        self.cfg["output_format"] = self.combo_format.currentText()
        self.cfg["uid_autofill"] = self.chk_uid_autofill.isChecked()
        self.cfg["pad_4b_to_7b"] = self.chk_pad_7b.isChecked()
        self.cfg["append_enter"] = self.chk_append_enter.isChecked()
        self.cfg["sound_feedback"] = self.chk_sound.isChecked()
        self.cfg["minimize_to_tray_on_startup"] = self.chk_tray_startup.isChecked()
        self.cfg["minimize_to_tray_on_manual_launch"] = self.chk_tray_manual.isChecked()
        self.cfg["minimize_to_tray_on_close"] = self.chk_tray_close.isChecked()
        ConfigManager.save(self.cfg)

    def toggle_autorun(self, state):
        self.cfg["autorun"] = state
        ConfigManager.save(self.cfg)
        os.makedirs(AUTOSTART_DIR, exist_ok=True)
        if state:
            exec_path = os.environ.get("APPIMAGE", os.path.abspath(sys.argv[0]))
            desktop_content = f"""[Desktop Entry]
Type=Application
Name={APP_NAME}
Exec="{exec_path}" --tray
Icon=acr-reader-agent
Terminal=false
Categories=Utility;
"""
            with open(DESKTOP_FILE, "w", encoding="utf-8") as f:
                f.write(desktop_content)
        else:
            if os.path.exists(DESKTOP_FILE):
                try:
                    os.remove(DESKTOP_FILE)
                except Exception:
                    pass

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

    def on_card_scanned(self, uid_bytes, connection):
        uid_bytes = bytes(uid_bytes)
        self.last_scanned_bytes = uid_bytes

        if len(uid_bytes) > 7:
            self.set_uid_message(error_text("E-UID3b"), True)
            return

        data = calculate_formats(uid_bytes, self.chk_pad_7b.isChecked())
        target_str = output_value(data, self.cfg["output_format"])

        if self.cfg.get("uid_autofill", True):
            self.uid_input.setText(uid_bytes.hex().upper())

        focus = QtWidgets.QApplication.focusWidget()
        text_inputs = (QtWidgets.QLineEdit, QtWidgets.QTextEdit, QtWidgets.QPlainTextEdit)
        if focus is not None and self.isActiveWindow() and isinstance(focus, text_inputs) and self.isAncestorOf(focus):
            return

        if self.cfg["sound_feedback"]:
            QtWidgets.QApplication.beep()

        self.keyboard.type(target_str)

        if self.cfg.get("append_enter", False):
            self.keyboard.press(Key.enter)
            self.keyboard.release(Key.enter)

    def on_card_removed(self):
        pass

    def toggle_theme(self):
        new_theme = "light" if self.cfg["theme"] == "dark" else "dark"
        self.cfg["theme"] = new_theme
        ConfigManager.save(self.cfg)
        self.apply_theme(new_theme)

    def apply_theme(self, theme_name):
        self.lbl_copyright.setStyleSheet("""
            QLabel#lbl_copyright {
                font-family: Arial;
                font-size: 11px;
                font-weight: 600;
                letter-spacing: 0.2px;
                padding: 8px 6px 4px 6px;
                background: transparent;
            }
        """)
        self.uid_input.setStyleSheet("font-size: 14px; font-weight: 700;")

        if theme_name == "dark":
            self.setStyleSheet("""
                QMainWindow, QWidget { background-color: #0f1216; color: #f0f3f6; font-family: Arial, sans-serif; }
                QGroupBox { border: 1px solid #232931; border-radius: 8px; margin-top: 10px; font-weight: bold; font-size: 12px; padding-top: 14px; font-family: Arial, sans-serif; }
                QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 5px; color: #58a6ff; font-family: Arial, sans-serif; }
                QLineEdit, QSpinBox { background-color: #161b22; border: 1px solid #30363d; border-radius: 5px; padding: 5px; color: #58a6ff; font-family: Arial, sans-serif; }
                QLineEdit#uid_input { background-color: #161b22; border: 1px solid #30363d; border-radius: 6px; padding: 5px 12px; color: #f0f3f6; selection-background-color: #1f6feb; }
                QLineEdit#uid_input[invalid="true"] { border-color: #f85149; }
                QLabel#uid_hint { color: #8b949e; font-size: 10px; padding: 1px 0px 2px 0px; }
                QLabel#uid_error { color: #f85149; font-size: 10px; padding: 1px 0px 2px 0px; }
                QLabel#copy_toast { color: #3fb950; font-size: 10px; padding: 2px 0px; }
                QTableWidget { background-color: #161b22; alternate-background-color: #1c2128; color: #f0f3f6; gridline-color: #30363d; border: 1px solid #30363d; border-radius: 5px; font-family: Arial, sans-serif; font-size: 11px; }
                QTableWidget#uid_formats { border: 1px solid #30363d; border-radius: 6px; }
                QHeaderView::section { background-color: #21262d; color: #58a6ff; border: 1px solid #30363d; padding: 3px; font-weight: bold; font-family: Arial, sans-serif; font-size: 11px; }
                QToolButton#uid_copy { background: transparent; border: none; color: #58a6ff; font-size: 11px; padding: 0px; }
                QToolButton#uid_copy:hover { background-color: #30363d; border-radius: 4px; }
                QToolButton#uid_copy:disabled { color: #6e7681; background: transparent; }
                QToolButton#uid_copy:disabled:hover { background: transparent; }
                QLabel#lbl_copyright { font-family: Arial; font-size: 11px; font-weight: 600; letter-spacing: 0.2px; padding: 8px 6px 4px 6px; background: transparent; }
                QComboBox, QPushButton { background-color: #21262d; border: 1px solid #30363d; border-radius: 6px; padding: 5px 12px; font-weight: 500; font-family: Arial, sans-serif; }
                QPushButton:hover { background-color: #30363d; }
                QPushButton#btn_take_uid { background-color: #1f6feb; border-color: #1f6feb; color: #ffffff; font-weight: 600; }
                QPushButton#btn_take_uid:hover { background-color: #388bfd; }
                QCheckBox { spacing: 8px; font-size: 12px; font-family: Arial, sans-serif; }
                QCheckBox::indicator { width: 16px; height: 16px; border-radius: 3px; border: 1px solid #30363d; background: #161b22; }
                QCheckBox::indicator:checked { background-color: #238636; border-color: #2ea043; }
                QMenu { background-color: #161b22; color: #f0f3f6; border: 1px solid #30363d; font-family: Arial, sans-serif; }
                QMenu::item:selected { background-color: #1f6feb; }
            """)
        else:
            self.setStyleSheet("""
                QMainWindow, QWidget { background-color: #f6f8fa; color: #24292f; font-family: Arial, sans-serif; }
                QGroupBox { border: 1px solid #d0d7de; border-radius: 8px; margin-top: 10px; font-weight: bold; font-size: 12px; padding-top: 14px; font-family: Arial, sans-serif; }
                QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 5px; color: #0969da; font-family: Arial, sans-serif; }
                QLineEdit, QSpinBox { background-color: #ffffff; border: 1px solid #d0d7de; border-radius: 5px; padding: 5px; color: #0969da; font-family: Arial, sans-serif; }
                QLineEdit#uid_input { background-color: #ffffff; border: 1px solid #d0d7de; border-radius: 6px; padding: 5px 12px; color: #24292f; selection-background-color: #0969da; }
                QLineEdit#uid_input[invalid="true"] { border-color: #cf222e; }
                QLabel#uid_hint { color: #57606a; font-size: 10px; padding: 1px 0px 2px 0px; }
                QLabel#uid_error { color: #cf222e; font-size: 10px; padding: 1px 0px 2px 0px; }
                QLabel#copy_toast { color: #1a7f37; font-size: 10px; padding: 2px 0px; }
                QTableWidget { background-color: #ffffff; alternate-background-color: #f6f8fa; color: #24292f; gridline-color: #d0d7de; border: 1px solid #d0d7de; border-radius: 5px; font-family: Arial, sans-serif; font-size: 11px; }
                QTableWidget#uid_formats { border: 1px solid #d0d7de; border-radius: 6px; }
                QHeaderView::section { background-color: #eaeef2; color: #0969da; border: 1px solid #d0d7de; padding: 3px; font-weight: bold; font-family: Arial, sans-serif; font-size: 11px; }
                QToolButton#uid_copy { background: transparent; border: none; color: #0969da; font-size: 11px; padding: 0px; }
                QToolButton#uid_copy:hover { background-color: #eaeef2; border-radius: 4px; }
                QToolButton#uid_copy:disabled { color: #8c959f; background: transparent; }
                QToolButton#uid_copy:disabled:hover { background: transparent; }
                QLabel#lbl_copyright { font-family: Arial; font-size: 11px; font-weight: 600; letter-spacing: 0.2px; padding: 8px 6px 4px 6px; background: transparent; }
                QComboBox, QPushButton { background-color: #ffffff; border: 1px solid #d0d7de; border-radius: 6px; padding: 5px 12px; font-family: Arial, sans-serif; }
                QPushButton:hover { background-color: #f3f4f6; }
                QPushButton#btn_take_uid { background-color: #0969da; border-color: #0969da; color: #ffffff; font-weight: 600; }
                QPushButton#btn_take_uid:hover { background-color: #0a5fc0; }
                QCheckBox { spacing: 8px; font-size: 12px; font-family: Arial, sans-serif; }
                QCheckBox::indicator { width: 16px; height: 16px; border-radius: 3px; border: 1px solid #d0d7de; background: #ffffff; }
                QCheckBox::indicator:checked { background-color: #1f883d; border-color: #1f883d; }
                QMenu { background-color: #ffffff; color: #24292f; border: 1px solid #d0d7de; font-family: Arial, sans-serif; }
                QMenu::item:selected { background-color: #0969da; color: #ffffff; }
            """)

        self.lbl_copyright.setText(self._footer_html())
        self.update_card_row_style()

_single_instance_guard = None

if __name__ == "__main__":
    app = QtWidgets.QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setFont(QtGui.QFont("Arial", 9))

    _single_instance_guard = SingleInstanceGuard()
    if _single_instance_guard.is_running():
        msg_box = QtWidgets.QMessageBox()
        msg_box.setWindowTitle("Программа уже запущена")
        msg_box.setIcon(QtWidgets.QMessageBox.Icon.Warning)
        msg_box.setText(
            "Экземпляр программы уже запущен и работает в системе!\n\n"
            "Пожалуйста, закройте предыдущий экземпляр перед запуском нового."
        )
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
