"""Complete palettes: never mix system text colours with custom backgrounds."""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette

COLORS = {
    'Light': dict(window='#edf2f6', base='#ffffff', alternate='#f1f5f9', text='#172b3a',
                  muted='#526475', border='#b6c6d3', header='#dce6ee', hover='#e1ecf3',
                  accent='#09665f', selected='#09665f', disabled='#667786', disabled_bg='#e2e8ee',
                  ocean='#e4eff7', land='#a8c3d2', coast='#54788e', grid='#c3d7e4', marker='#006d63'),
    'Dark': dict(window='#151e29', base='#1e2b3a', alternate='#253447', text='#edf4fa',
                 muted='#b4c5d5', border='#536b80', header='#304356', hover='#354c61',
                 accent='#087e74', selected='#08766e', disabled='#a0afbd', disabled_bg='#2b3948',
                 ocean='#101f31', land='#355669', coast='#6a8b9f', grid='#284357', marker='#42dfbb'),
}

def effective_theme(mode, scheme):
    return ('Dark' if scheme == Qt.ColorScheme.Dark else 'Light') if mode == 'System' else mode

def apply_theme(app, mode):
    name = effective_theme(mode, app.styleHints().colorScheme())
    c = dict(COLORS[name])
    c['check_icon'] = (Path(__file__).parent / 'assets/check.svg').resolve().as_posix()
    palette = QPalette()
    roles = {
        'Window': c['window'], 'WindowText': c['text'], 'Base': c['base'],
        'AlternateBase': c['alternate'], 'Text': c['text'], 'Button': c['base'],
        'ButtonText': c['text'], 'ToolTipBase': c['base'], 'ToolTipText': c['text'],
        'Highlight': c['selected'], 'HighlightedText': '#ffffff', 'Link': c['accent'],
        'PlaceholderText': c['muted'], 'Light': c['border'], 'Mid': c['border'],
        'Dark': c['border'], 'Shadow': c['border'], 'BrightText': '#ffffff',
        'Accent': c['accent'],
    }
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive, QPalette.ColorGroup.Disabled):
        for role, color in roles.items():
            palette.setColor(group, getattr(QPalette.ColorRole, role), QColor(color))
    for role in ('WindowText', 'Text', 'ButtonText'):
        palette.setColor(QPalette.ColorGroup.Disabled, getattr(QPalette.ColorRole, role), QColor(c['disabled']))
    app.setPalette(palette)
    app.setStyleSheet('''
        QWidget { color: %(text)s; font-size: 13px; }
        QMainWindow, QDialog { background: %(window)s; }
        QLabel, QCheckBox { background: transparent; }
        QPushButton { color: %(text)s; background: %(base)s; padding: 9px 14px;
            border: 1px solid %(border)s; border-radius: 6px; }
        QPushButton:hover { background: %(hover)s; }
        QPushButton:checked, QPushButton:pressed { color: white; background: %(accent)s; border-color: %(accent)s; }
        QPushButton:disabled { color: %(disabled)s; background: %(disabled_bg)s; }
        QPushButton:focus, QComboBox:focus, QLineEdit#callsignSearch:focus { border: 2px solid %(accent)s; }
        QLineEdit#callsignSearch { color: %(text)s; background: %(base)s; padding: 7px;
            border: 1px solid %(border)s; border-radius: 5px; }
        QComboBox { color: %(text)s; background: %(base)s; padding: 7px; min-width: 80px;
            border: 1px solid %(border)s; border-radius: 5px; }
        QComboBox QAbstractItemView { color: %(text)s; background: %(base)s;
            selection-color: white; selection-background-color: %(selected)s; border: 1px solid %(border)s; }
        QTableView { color: %(text)s; background: %(base)s; alternate-background-color: %(alternate)s;
            gridline-color: %(border)s; border: 1px solid %(border)s;
            selection-color: white; selection-background-color: %(selected)s; }
        QTableView::item:selected { color: white; background: %(selected)s; }
        QHeaderView, QHeaderView::section { color: %(text)s; background: %(header)s; }
        QHeaderView::section { padding: 9px 5px; border: 0; font-weight: 600; }
        QTableCornerButton::section { background: %(header)s; border: 0; }
        QCheckBox { spacing: 9px; padding: 4px; }
        QCheckBox::indicator { width: 20px; height: 20px;
            border: 2px solid %(muted)s; border-radius: 4px; background: %(base)s; }
        QCheckBox::indicator:hover { border-color: %(accent)s; background: %(hover)s; }
        QCheckBox::indicator:checked { background: %(accent)s; border-color: %(accent)s;
            image: url("%(check_icon)s"); }
        QCheckBox::indicator:disabled { border-color: %(border)s; background: %(disabled_bg)s; }
        QCheckBox:focus { outline: 1px solid %(accent)s; }
        QWidget#compactToolbar QPushButton, QWidget#compactToolbar QToolButton {
            color: %(text)s; background: %(base)s; padding: 5px 9px;
            border: 1px solid %(border)s; border-radius: 5px; }
        QWidget#compactToolbar QToolButton:hover { background: %(hover)s; }
        QWidget#compactToolbar QToolButton::menu-indicator { subcontrol-position: right center; }
        QWidget#compactToolbar QComboBox { padding: 4px; min-width: 70px; }
        QWidget#compactToolbar QLineEdit#callsignSearch { padding: 4px; }
        QWidget#compactToolbar QCheckBox { spacing: 5px; padding: 2px; }
        QWidget#compactToolbar QCheckBox::indicator { width: 17px; height: 17px; }
        QMenu { color: %(text)s; background: %(base)s; border: 1px solid %(border)s; }
        QMenu::item { padding: 6px 16px; }
        QMenu::item:selected { color: white; background: %(selected)s; }
        QMenu::item:disabled { color: %(disabled)s; }

        QToolTip { color: %(text)s; background: %(base)s; border: 1px solid %(border)s; padding: 6px; }
        QSplitter::handle { background: %(border)s; height: 5px; }
    ''' % c)
    return c
