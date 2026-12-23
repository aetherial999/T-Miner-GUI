"""Тема оформления T-Miner."""

from __future__ import annotations

# Палитра
BG = "#09090E"
BG_ELEV = "#0E0E15"
SURFACE = "#13131C"
CARD = "#171721"
CARD_HOVER = "#1E1E2B"
BORDER = "#232333"
BORDER_LIGHT = "#303044"
TEXT = "#F4F4F8"
MUTED = "#A0A0B4"
DIM = "#6C6C80"
PURPLE = "#9146FF"
PURPLE_LIGHT = "#B993FF"
PURPLE_DARK = "#7335DB"
GREEN = "#3EE0A0"
RED = "#FF5E7D"
AMBER = "#FFB43D"
BLUE = "#67AEFF"

LEVEL_COLORS = {
    "DEBUG": DIM,
    "INFO": "#CFCFDD",
    "WARNING": AMBER,
    "ERROR": RED,
    "CRITICAL": "#FF3B5C",
}

TAG_COLORS = {
    "[BONUS]": "#FFCB6B",
    "[POINTS]": BLUE,
    "[WATCH]": GREEN,
    "[LIVE]": PURPLE_LIGHT,
    "[OFFLINE]": DIM,
    "[RAID]": "#FF9A76",
    "[PREDICT]": "#C9A7FF",
    "[CHAT]": "#5FE3D0",
    "[ERROR]": RED,
}


def stylesheet() -> str:
    return f"""
    * {{
        font-family: "Segoe UI", "Inter", sans-serif;
        font-size: 10pt;
        color: {TEXT};
        outline: none;
    }}
    QWidget#Root, QDialog {{
        background: {BG};
    }}
    QScrollArea {{
        background: transparent;
        border: none;
    }}
    QScrollArea > QWidget > QWidget {{
        background: transparent;
    }}
    QFrame#Header {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
            stop:0 #151126, stop:0.42 {BG_ELEV}, stop:1 {BG_ELEV});
        border-bottom: 1px solid {BORDER};
    }}
    QFrame#Sidebar {{
        background: {BG_ELEV};
        border-right: 1px solid {BORDER};
    }}
    QFrame#Card {{
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
            stop:0 #191925, stop:1 #15151F);
        border: 1px solid {BORDER};
        border-radius: 14px;
    }}
    QFrame#Card:hover {{
        border-color: {BORDER_LIGHT};
    }}
    QFrame#Divider {{
        background: {BORDER};
        max-height: 1px;
        min-height: 1px;
        border: none;
    }}
    QLabel {{
        background: transparent;
    }}
    QLabel#AppTitle {{
        font-size: 15pt;
        font-weight: 700;
        color: {TEXT};
    }}
    QLabel#AppSubtitle {{
        font-size: 8.5pt;
        color: {DIM};
    }}
    QLabel#SectionTitle {{
        font-size: 14pt;
        font-weight: 700;
    }}
    QLabel#Muted {{
        color: {MUTED};
    }}
    QLabel#Dim {{
        color: {DIM};
    }}
    QLabel#CardTitle {{
        color: {MUTED};
        font-size: 8pt;
        font-weight: 700;
        letter-spacing: 0.5px;
    }}
    QLabel#CardValue {{
        font-size: 20pt;
        font-weight: 700;
    }}
    QLabel#CardHint {{
        color: {DIM};
        font-size: 8.5pt;
    }}
    QLabel#Badge {{
        background: {CARD};
        border: 1px solid {BORDER_LIGHT};
        border-radius: 12px;
        padding: 4px 14px;
        color: {MUTED};
        font-size: 9pt;
        font-weight: 600;
    }}
    QLabel#BadgeLive {{
        background: rgba(62, 224, 160, 0.12);
        border: 1px solid rgba(62, 224, 160, 0.36);
        border-radius: 12px;
        padding: 4px 14px;
        color: {GREEN};
        font-size: 9pt;
        font-weight: 600;
    }}
    QLabel#BadgeError {{
        background: rgba(255, 94, 125, 0.12);
        border: 1px solid rgba(255, 94, 125, 0.36);
        border-radius: 12px;
        padding: 4px 14px;
        color: {RED};
        font-size: 9pt;
        font-weight: 600;
    }}
    QLabel#BadgeWarn {{
        background: rgba(255, 180, 61, 0.12);
        border: 1px solid rgba(255, 180, 61, 0.36);
        border-radius: 12px;
        padding: 4px 14px;
        color: {AMBER};
        font-size: 9pt;
        font-weight: 600;
    }}

    QPushButton {{
        background: {CARD};
        border: 1px solid {BORDER_LIGHT};
        border-radius: 10px;
        padding: 7px 15px;
        color: {TEXT};
        font-weight: 600;
    }}
    QPushButton:hover {{
        background: {CARD_HOVER};
        border-color: #3D3D56;
    }}
    QPushButton:pressed {{
        background: #111119;
    }}
    QPushButton:disabled {{
        color: {DIM};
        background: #12121A;
        border-color: {BORDER};
    }}
    QPushButton:focus {{
        border-color: {PURPLE};
    }}
    QPushButton[variant="primary"] {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
            stop:0 #A66BFF, stop:1 #7A3BF0);
        border: 1px solid #B38BFF;
        color: white;
    }}
    QPushButton[variant="primary"]:hover {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
            stop:0 #B680FF, stop:1 #8A4CFF);
        border-color: #C9A9FF;
    }}
    QPushButton[variant="primary"]:pressed {{
        background: {PURPLE_DARK};
    }}
    QPushButton[variant="primary"]:disabled {{
        background: #2A2140;
        border-color: #35294F;
        color: #8B80A8;
    }}
    QPushButton[variant="danger"] {{
        background: rgba(255, 94, 125, 0.12);
        border: 1px solid rgba(255, 94, 125, 0.48);
        color: {RED};
    }}
    QPushButton[variant="danger"]:hover {{
        background: rgba(255, 94, 125, 0.22);
        border-color: rgba(255, 94, 125, 0.7);
    }}
    QPushButton[variant="ghost"] {{
        background: transparent;
        border: 1px solid transparent;
        color: {MUTED};
        padding: 6px 11px;
    }}
    QPushButton[variant="ghost"]:hover {{
        background: rgba(255, 255, 255, 0.05);
        color: {TEXT};
    }}
    QPushButton[variant="ghost"][attention="true"] {{
        background: rgba(145, 70, 255, 0.16);
        border: 1px solid rgba(145, 70, 255, 0.38);
        color: {PURPLE_LIGHT};
    }}
    QPushButton[variant="success"] {{
        background: rgba(62, 224, 160, 0.10);
        border: 1px solid rgba(62, 224, 160, 0.42);
        color: {GREEN};
    }}
    QPushButton[variant="success"]:hover {{
        background: rgba(62, 224, 160, 0.20);
        border-color: rgba(62, 224, 160, 0.65);
    }}
    QPushButton[variant="segment"] {{
        background: #11111A;
        border: 1px solid {BORDER_LIGHT};
        border-radius: 9px;
        padding: 6px 10px;
        color: {MUTED};
        font-weight: 600;
    }}
    QPushButton[variant="segment"]:hover {{
        background: {CARD_HOVER};
        border-color: #3D3D56;
        color: {TEXT};
    }}
    QPushButton[variant="segment"]:checked {{
        background: rgba(145, 70, 255, 0.24);
        border-color: {PURPLE};
        color: {PURPLE_LIGHT};
    }}
    QPushButton[variant="segment"][segment="on"]:checked {{
        background: rgba(62, 224, 160, 0.16);
        border-color: rgba(62, 224, 160, 0.70);
        color: {GREEN};
    }}
    QPushButton[variant="segment"][segment="off"]:checked {{
        background: rgba(255, 94, 125, 0.14);
        border-color: rgba(255, 94, 125, 0.65);
        color: {RED};
    }}
    QFrame#LanguageSwitch {{
        background: #101018;
        border: 1px solid {BORDER};
        border-radius: 10px;
    }}
    QFrame#LanguageSwitch QPushButton[variant="segment"] {{
        padding: 1px 4px;
        border-radius: 7px;
        font-size: 8.5pt;
        min-height: 0;
    }}
    QPushButton#IconButton {{
        padding: 6px;
        border-radius: 10px;
        background: transparent;
        border: 1px solid transparent;
    }}
    QPushButton#IconButton:hover {{
        background: {CARD};
        border-color: {BORDER_LIGHT};
    }}

    QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
        background: #11111A;
        border: 1px solid {BORDER_LIGHT};
        border-radius: 10px;
        padding: 8px 11px;
        selection-background-color: {PURPLE_DARK};
        selection-color: white;
    }}
    QLineEdit:hover, QPlainTextEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover,
    QComboBox:hover {{
        border-color: #3B3B52;
    }}
    QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus,
    QDoubleSpinBox:focus, QComboBox:focus {{
        border-color: {PURPLE};
        background: #14141F;
    }}
    QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{
        color: {DIM};
        background: #0F0F16;
    }}
    QLineEdit#Search {{
        padding-left: 32px;
        background-image: none;
    }}
    QComboBox {{
        padding-right: 28px;
    }}
    QComboBox::drop-down {{
        border: none;
        width: 26px;
    }}
    QComboBox QAbstractItemView {{
        background: {CARD};
        border: 1px solid {BORDER_LIGHT};
        border-radius: 10px;
        padding: 4px;
        outline: none;
        selection-background-color: rgba(145, 70, 255, 0.28);
    }}
    QComboBox QAbstractItemView::item {{
        padding: 6px 8px;
        border-radius: 6px;
        min-height: 24px;
    }}
    QSpinBox::up-button, QDoubleSpinBox::up-button {{
        subcontrol-origin: border;
        subcontrol-position: top right;
        width: 20px;
        background: #1C1C29;
        border-left: 1px solid {BORDER};
        border-top-right-radius: 9px;
    }}
    QSpinBox::down-button, QDoubleSpinBox::down-button {{
        subcontrol-origin: border;
        subcontrol-position: bottom right;
        width: 20px;
        background: #1C1C29;
        border-left: 1px solid {BORDER};
        border-bottom-right-radius: 9px;
    }}
    QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
    QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{
        background: #27273A;
    }}

    QCheckBox {{
        spacing: 9px;
        color: {TEXT};
        padding: 2px 0;
    }}
    QCheckBox::indicator {{
        width: 18px;
        height: 18px;
        border-radius: 6px;
        border: 1px solid {BORDER_LIGHT};
        background: #11111A;
    }}
    QCheckBox::indicator:hover {{
        border-color: {PURPLE};
    }}
    QCheckBox::indicator:checked {{
        background: {PURPLE};
        border-color: {PURPLE_LIGHT};
    }}
    QCheckBox::indicator:disabled {{
        border-color: {BORDER};
        background: #0F0F16;
    }}

    QTableView {{
        background: transparent;
        border: none;
        gridline-color: transparent;
        selection-background-color: rgba(145, 70, 255, 0.16);
        selection-color: {TEXT};
    }}
    QTableView::item {{
        border-bottom: 1px solid {BORDER};
        padding: 4px 8px;
    }}
    QTableView::item:hover {{
        background: rgba(255, 255, 255, 0.025);
    }}
    QTableView::item:selected {{
        background: rgba(145, 70, 255, 0.18);
    }}
    QHeaderView {{
        background: transparent;
        border: none;
    }}
    QHeaderView::section {{
        background: #14141E;
        color: {DIM};
        border: none;
        border-bottom: 1px solid {BORDER};
        border-top: 1px solid {BORDER};
        padding: 9px 8px;
        font-size: 8pt;
        font-weight: 700;
        letter-spacing: 0.4px;
    }}
    QHeaderView::section:hover {{
        color: {MUTED};
        background: #171724;
    }}
    QTableCornerButton::section {{
        background: #14141E;
        border: none;
        border-top: 1px solid {BORDER};
    }}

    QScrollBar:vertical {{
        background: transparent;
        width: 9px;
        margin: 2px 2px 2px 0;
    }}
    QScrollBar::handle:vertical {{
        background: #2C2C3D;
        border-radius: 4px;
        min-height: 28px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: #3D3D54;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: none;
        height: 0;
    }}
    QScrollBar:horizontal {{
        background: transparent;
        height: 9px;
        margin: 0 2px 2px 2px;
    }}
    QScrollBar::handle:horizontal {{
        background: #2C2C3D;
        border-radius: 4px;
        min-width: 28px;
    }}
    QScrollBar::handle:horizontal:hover {{
        background: #3D3D54;
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
        background: none;
        width: 0;
    }}

    QSplitter::handle {{
        background: transparent;
        height: 8px;
    }}
    QSplitter::handle:hover {{
        background: rgba(145, 70, 255, 0.28);
        border-radius: 3px;
    }}

    QListWidget#Accounts {{
        background: transparent;
        border: none;
        padding: 2px;
    }}
    QListWidget#Accounts::item {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: 12px;
        margin: 3px 2px;
    }}
    QListWidget#Accounts::item:hover {{
        background: rgba(255, 255, 255, 0.035);
    }}
    QListWidget#Accounts::item:selected {{
        background: rgba(145, 70, 255, 0.15);
        border: 1px solid rgba(145, 70, 255, 0.42);
    }}

    QTextEdit#LogView {{
        background: #0C0C13;
        border: 1px solid {BORDER};
        border-radius: 12px;
        padding: 6px;
        font-family: "Cascadia Mono", "Consolas", monospace;
        font-size: 9pt;
        selection-background-color: {PURPLE_DARK};
    }}

    QTabWidget::pane {{
        border: 1px solid {BORDER};
        border-radius: 12px;
        background: {SURFACE};
        top: 8px;
    }}
    QTabBar::tab {{
        background: transparent;
        color: {MUTED};
        padding: 8px 16px;
        margin: 2px 5px 6px 0;
        border: 1px solid transparent;
        border-radius: 9px;
        font-weight: 600;
    }}
    QTabBar::tab:hover {{
        color: {TEXT};
        background: rgba(255, 255, 255, 0.04);
    }}
    QTabBar::tab:selected {{
        color: {TEXT};
        background: rgba(145, 70, 255, 0.18);
        border: 1px solid rgba(145, 70, 255, 0.45);
    }}

    QGroupBox {{
        border: 1px solid {BORDER};
        border-radius: 12px;
        margin-top: 14px;
        padding: 14px 12px 10px 12px;
        font-weight: 600;
        color: {MUTED};
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        left: 12px;
        padding: 0 6px;
        color: {DIM};
        font-size: 8.5pt;
    }}

    QMenu {{
        background: {CARD};
        border: 1px solid {BORDER_LIGHT};
        border-radius: 10px;
        padding: 6px;
    }}
    QMenu::item {{
        padding: 7px 28px 7px 12px;
        border-radius: 7px;
        color: {TEXT};
    }}
    QMenu::item:selected {{
        background: rgba(145, 70, 255, 0.22);
    }}
    QMenu::item:disabled {{
        color: {DIM};
    }}
    QMenu::separator {{
        height: 1px;
        background: {BORDER};
        margin: 5px 8px;
    }}
    QToolTip {{
        background: {CARD};
        color: {TEXT};
        border: 1px solid {BORDER_LIGHT};
        border-radius: 8px;
        padding: 7px 9px;
    }}

    QProgressBar {{
        background: {SURFACE};
        border: 1px solid {BORDER};
        border-radius: 5px;
        height: 8px;
        text-align: center;
        color: transparent;
    }}
    QProgressBar::chunk {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {PURPLE}, stop:1 {PURPLE_LIGHT});
        border-radius: 4px;
    }}

    QMessageBox {{
        background: {BG};
    }}
    QStatusBar {{
        background: {BG_ELEV};
        border-top: 1px solid {BORDER};
        color: {DIM};
        padding: 3px 10px;
    }}
    QStatusBar::item {{
        border: none;
    }}
    """
