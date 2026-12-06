import json
import sys
from pathlib import Path
from datetime import datetime, timezone
from PySide6.QtCore import Qt, QTimer, QSettings, QAbstractTableModel, QModelIndex, QPointF
from PySide6.QtGui import QColor, QPainter, QPolygonF, QPen
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QComboBox, QCheckBox, QFileDialog, QMessageBox, QTableView,
    QHeaderView, QSplitter, QButtonGroup, QToolTip)
from themes import apply_theme, COLORS
from core import LogReader, value, filtered, grid_location, export_adi

COLUMNS = [('Date (UTC)', 'QSO_DATE'), ('Time (UTC)', 'TIME_ON'), ('Callsign', 'CALL'),
           ('Band', 'BAND'), ('Freq. (MHz)', 'FREQ'), ('Mode', 'MODE'),
           ('Sent', 'RST_SENT'), ('Received', 'RST_RCVD'), ('Grid', 'GRIDSQUARE'), ('Name', 'NAME')]

class Table(QAbstractTableModel):
    def __init__(self):
        super().__init__()
        self.records = []
        self.column, self.order = 0, Qt.SortOrder.DescendingOrder
    def rowCount(self, parent=QModelIndex()): return 0 if parent.isValid() else len(self.records)
    def columnCount(self, parent=QModelIndex()): return 0 if parent.isValid() else len(COLUMNS)
    def headerData(self, section, orientation, role):
        if role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section][0] if orientation == Qt.Orientation.Horizontal else section + 1
    def data(self, index, role):
        if index.isValid() and role == Qt.ItemDataRole.DisplayRole:
            v = value(self.records[index.row()], COLUMNS[index.column()][1])
            if index.column() == 0 and len(v) == 8: return f'{v[:4]}-{v[4:6]}-{v[6:]}'
            if index.column() == 1 and len(v) >= 4: return ':'.join([v[:2], v[2:4]] + ([v[4:6]] if len(v) == 6 else []))
            return v
    def replace(self, records):
        self.beginResetModel()
        self.records = list(records)
        self._sort()
        self.endResetModel()
    def _sort(self):
        key = COLUMNS[self.column][1]
        def sortkey(r):
            v = value(r, key)
            if key == 'FREQ':
                try: return float(v)
                except ValueError: return -1
            return (v.upper(), value(r, 'TIME_ON'))
        self.records.sort(key=sortkey, reverse=self.order == Qt.SortOrder.DescendingOrder)
    def sort(self, column, order):
        self.layoutAboutToBeChanged.emit()
        self.column, self.order = column, order
        self._sort()
        self.layoutChanged.emit()

class Map(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(210)
        self.setMouseTracking(True)
        self.points, self.hit = [], []
        self.colors = COLORS['Light']
        data = json.loads((Path(__file__).parent / 'assets/land.geojson').read_text())
        self.rings = []
        for f in data['features']:
            g = f['geometry']
            polygons = g['coordinates'] if g['type'] == 'MultiPolygon' else [g['coordinates']]
            self.rings.extend(p[0] for p in polygons)
    def project(self, lon, lat):
        return QPointF((lon + 180) / 360 * self.width(), (90 - lat) / 180 * self.height())
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(self.colors['ocean']))
        p.setPen(QPen(QColor(self.colors['grid']), 1))
        for lon in range(-180, 181, 30): p.drawLine(self.project(lon, -90), self.project(lon, 90))
        for lat in range(-60, 90, 30): p.drawLine(self.project(-180, lat), self.project(180, lat))
        p.setPen(QPen(QColor(self.colors['coast']), .5)); p.setBrush(QColor(self.colors['land']))
        for ring in self.rings: p.drawPolygon(QPolygonF([self.project(*xy[:2]) for xy in ring]))
        self.hit = []
        p.setPen(QPen(QColor(self.colors['text']), 1)); p.setBrush(QColor(self.colors['marker']))
        groups = {}
        for r in self.points:
            grid = value(r, 'GRIDSQUARE'); location = grid_location(grid)
            if location: groups.setdefault(location, []).append(value(r, 'CALL') + ' · ' + grid)
        for location, calls in groups.items():
            point = self.project(*location)
            p.drawEllipse(point, 4, 4)
            self.hit.append((point, '\n'.join(calls[:20])))
        p.setPen(QColor(self.colors['text']))
        p.drawText(12, 21, 'STATION MAP  /  Maidenhead grid centres  /  Natural Earth')
    def mouseMoveEvent(self, event):
        for point, label in self.hit:
            if (point - event.position()).manhattanLength() < 12:
                QToolTip.showText(event.globalPosition().toPoint(), label, self); return
        QToolTip.hideText()

class Window(QMainWindow):
    def __init__(self, settings=None):
        super().__init__()
        self.setWindowTitle('WSJT-X Log Viewer'); self.resize(1240, 800)
        self.settings = settings if settings is not None else QSettings('WSJTXViewer', 'LogViewer')
        self.reader, self.records = None, []
        root = QWidget(); self.setCentralWidget(root); layout = QVBoxLayout(root); layout.setContentsMargins(24, 22, 24, 18); layout.setSpacing(14)
        top = QHBoxLayout(); title = QLabel('WSJT-X  /  Log Viewer'); title.setStyleSheet('font-size:25px;font-weight:700'); top.addWidget(title); top.addStretch()
        top.addWidget(QLabel('Appearance'))
        self.theme = QComboBox(); self.theme.setAccessibleName('Appearance'); self.theme.addItems(['Light', 'Dark', 'System'])
        saved_theme = self.settings.value('theme', 'System')
        self.theme.setCurrentText(saved_theme if saved_theme in ('Light', 'Dark', 'System') else 'System')
        self.theme.currentTextChanged.connect(self.change_theme); top.addWidget(self.theme)
        self.open_button = QPushButton('Choose log…'); self.open_button.clicked.connect(self.choose); top.addWidget(self.open_button)
        self.export_button = QPushButton('Export filtered ADI…'); self.export_button.clicked.connect(self.export); top.addWidget(self.export_button); layout.addLayout(top)
        self.path_label = QLabel('Choose wsjtx_log.adi to start live monitoring.'); self.path_label.setTextFormat(Qt.TextFormat.PlainText); self.path_label.setWordWrap(True); layout.addWidget(self.path_label)
        filters = QHBoxLayout(); self.periods = QButtonGroup(self)
        for i, name in enumerate(['Today', 'Last 7 days', 'Last month', 'Last year', 'All']):
            button = QPushButton(name); button.setCheckable(True); button.setChecked(name == 'All'); self.periods.addButton(button, i); filters.addWidget(button)
        self.periods.buttonClicked.connect(self.refresh)
        filters.addSpacing(15); filters.addWidget(QLabel('Band')); self.band = QComboBox(); self.band.addItem('All bands'); self.band.currentTextChanged.connect(self.refresh); filters.addWidget(self.band); filters.addStretch()
        self.map_toggle = QCheckBox('Show station map'); self.map_toggle.setChecked(self.settings.value('map', True, type=bool)); self.map_toggle.toggled.connect(self.toggle_map); filters.addWidget(self.map_toggle); layout.addLayout(filters)
        self.summary = QLabel(); layout.addWidget(self.summary)
        split = QSplitter(Qt.Orientation.Vertical); layout.addWidget(split, 1)
        self.table = QTableView(); self.model = Table(); self.table.setModel(self.model); self.table.setSortingEnabled(True); self.table.sortByColumn(0, Qt.SortOrder.DescendingOrder); self.table.setAlternatingRowColors(True); self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows); self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch); split.addWidget(self.table)
        self.map = Map(); split.addWidget(self.map); split.setSizes([420, 260]); self.map.setVisible(self.map_toggle.isChecked())
        self.status = QLabel('Live monitoring · checks every second · all dates in UTC'); layout.addWidget(self.status)
        QApplication.instance().styleHints().colorSchemeChanged.connect(self.system_theme_changed)
        self.change_theme(self.theme.currentText())
        self.table.verticalHeader().setDefaultSectionSize(32)
        self.timer = QTimer(self); self.timer.timeout.connect(self.poll); self.timer.start(1000)
        self.refresh()
        path = self.settings.value('path', '')
        if not path:
            candidates = [Path.home()/'.local/share/WSJT-X/wsjtx_log.adi', Path.home()/'Library/Application Support/WSJT-X/wsjtx_log.adi', Path.home()/'AppData/Local/WSJT-X/wsjtx_log.adi']
            path = next((str(p) for p in candidates if p.exists()), '')
        if path: self.watch(path)
    def change_theme(self, mode):
        self.settings.setValue('theme', mode)
        self.map.colors = apply_theme(QApplication.instance(), mode)
        self.map.update()
    def system_theme_changed(self, scheme):
        if self.theme.currentText() == 'System':
            self.change_theme('System')
    def toggle_map(self, checked):
        self.map.setVisible(checked); self.settings.setValue('map', checked)
    def choose(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Choose WSJT-X live log', str(Path.home()), 'ADIF logs (*.adi *.adif);;All files (*)')
        if path: self.watch(path)
    def watch(self, path):
        self.reader = LogReader(path); self.settings.setValue('path', path); self.path_label.setText('LIVE LOG  ·  ' + path); self.poll(force=True)
    def poll(self, force=False):
        if not self.reader: return
        try:
            records = self.reader.read_if_changed(force)
            if records is not None:
                self.records = records
                old = self.band.currentText(); bands = sorted({value(r, 'BAND').lower() for r in records if value(r, 'BAND')})
                self.band.blockSignals(True); self.band.clear(); self.band.addItems(['All bands'] + sorted(set(bands + ([old] if old != 'All bands' else [])))); self.band.setCurrentText(old); self.band.blockSignals(False)
                self.refresh()
            self.status.setText('Watching for changes · Last checked ' + datetime.now(timezone.utc).strftime('%H:%M:%S UTC'))
        except (OSError, ValueError) as e:
            self.status.setText('Waiting for readable log · ' + str(e) + ' · Displaying last successful snapshot')
    def refresh(self, *args):
        button = self.periods.checkedButton(); period = button.text() if button else 'All'
        self.visible = filtered(self.records, period, self.band.currentText())
        self.model.replace(self.visible); self.map.points = self.visible; self.map.update()
        mapped = sum(grid_location(value(r, 'GRIDSQUARE')) is not None for r in self.visible)
        self.summary.setText(f'{len(self.visible):,} / {len(self.records):,} QSOs  ·  {len({value(r, "CALL").upper() for r in self.visible}):,} stations  ·  {mapped:,} QSOs with map location')
        self.export_button.setEnabled(bool(self.visible))
    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, 'Export filtered QSOs', 'wsjtx_filtered.adi', 'ADIF log (*.adi)')
        if not path: return
        if not Path(path).suffix: path += '.adi'
        if self.reader and Path(path).resolve() == self.reader.path.resolve():
            QMessageBox.warning(self, 'Protected live log', 'Choose a different file. The monitored WSJT-X log cannot be overwritten.'); return
        try:
            Path(path).write_text(export_adi(self.model.records), encoding='utf-8')
            self.status.setText(f'Exported {len(self.visible):,} QSOs to {path}')
        except OSError as e: QMessageBox.critical(self, 'Export failed', str(e))

def main():
    app = QApplication(sys.argv); app.setStyle('Fusion')

    window = Window(); window.show(); sys.exit(app.exec())
if __name__ == '__main__': main()
