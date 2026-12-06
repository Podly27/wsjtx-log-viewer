import json
import sys
from pathlib import Path
from datetime import datetime, timezone
from PySide6.QtCore import Qt, QTimer, QSettings, QAbstractTableModel, QModelIndex, QPointF, QRectF
from PySide6.QtGui import QColor, QPainter, QPolygonF, QPen, QIcon
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QComboBox, QCheckBox, QFileDialog, QMessageBox, QTableView,
    QHeaderView, QSplitter, QButtonGroup, QToolTip, QSizePolicy, QSizeGrip, QMenu, QDialog)
from themes import apply_theme, COLORS
from detailmap import detailed_map_class
from editor import QsoEditor
from core import parse_adi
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
        self.zoom = 1.0
        self.offset = QPointF(0, 0)
        self.drag_origin = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        controls = QHBoxLayout(self); controls.setContentsMargins(10, 7, 10, 0)
        controls.addStretch()
        self.grid_toggle = QCheckBox('Grid squares'); self.grid_toggle.setChecked(True)
        self.grid_toggle.setToolTip('Maidenhead grid: four-character squares appear as you zoom in')
        self.grid_toggle.toggled.connect(self.update)
        controls.addWidget(self.grid_toggle, 0, Qt.AlignmentFlag.AlignTop)
        for text, tip, action in [('+', 'Zoom in (or use mouse wheel)', lambda: self.zoom_by(1.5)),
                                  ('−', 'Zoom out', lambda: self.zoom_by(1 / 1.5)),
                                  ('Reset', 'Show the whole world', self.reset_view)]:
            button = QPushButton(text); button.setToolTip(tip)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFixedSize(62 if text == 'Reset' else 34, 30)
            button.clicked.connect(action)
            controls.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
        data = json.loads((Path(__file__).parent / 'assets/land.geojson').read_text())
        self.rings = []
        for f in data['features']:
            g = f['geometry']
            polygons = g['coordinates'] if g['type'] == 'MultiPolygon' else [g['coordinates']]
            self.rings.extend(p[0] for p in polygons)
    def world_size(self):
        width = min(self.width(), self.height() * 2) * self.zoom
        return width, width / 2
    def clamp_offset(self):
        width, height = self.world_size()
        limit_x, limit_y = max(0, (width - self.width()) / 2), max(0, (height - self.height()) / 2)
        self.offset = QPointF(max(-limit_x, min(limit_x, self.offset.x())),
                              max(-limit_y, min(limit_y, self.offset.y())))
    def project(self, lon, lat):
        width, height = self.world_size()
        return QPointF(self.width()/2 + self.offset.x() + lon/360 * width,
                       self.height()/2 + self.offset.y() - lat/180 * height)
    def zoom_by(self, factor, anchor=None):
        anchor = anchor if anchor is not None else QPointF(self.width()/2, self.height()/2)
        previous = self.zoom
        self.zoom = max(1.0, min(64.0, self.zoom * factor))
        ratio = self.zoom / previous
        centre = QPointF(self.width()/2, self.height()/2)
        self.offset = (self.offset + centre - anchor) * ratio - centre + anchor
        self.clamp_offset(); self.update()
    def reset_view(self):
        self.zoom = 1.0; self.offset = QPointF(0, 0); self.update()
    def resizeEvent(self, event):
        self.clamp_offset(); super().resizeEvent(event)
    def wheelEvent(self, event):
        if event.angleDelta().y():
            self.zoom_by(1.25 ** (event.angleDelta().y() / 120), event.position())
        event.accept()
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_origin = event.position(); self.setCursor(Qt.CursorShape.ClosedHandCursor)
            QToolTip.hideText(); event.accept()
    def mouseReleaseEvent(self, event):
        self.drag_origin = None; self.setCursor(Qt.CursorShape.OpenHandCursor); event.accept()
    def visible_grid_cells(self):
        width, height = self.world_size()
        step_lon, step_lat = (2, 1) if width / 180 >= 38 else (20, 10)
        origin = self.project(-180, 90)
        left = max(-180, -180 - origin.x() / width * 360)
        right = min(180, -180 + (self.width()-origin.x()) / width * 360)
        bottom = max(-90, 90 - (self.height()-origin.y()) / height * 180)
        top = min(90, 90 + origin.y() / height * 180)
        cells = []
        for x in range(max(0, int((left+180)//step_lon)), min(360//step_lon, int((right+180)//step_lon)+1)):
            for y in range(max(0, int((bottom+90)//step_lat)), min(180//step_lat, int((top+90)//step_lat)+1)):
                lon, lat = -180+x*step_lon, -90+y*step_lat
                field = chr(65+int((lon+180)//20)) + chr(65+int((lat+90)//10))
                label = field + (str(int((lon+180)%20//2)) + str(int((lat+90)%10)) if step_lon == 2 else '')
                a, b = self.project(lon,lat+step_lat), self.project(lon+step_lon,lat)
                cells.append((QRectF(a,b),label))
        return cells
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(self.colors['ocean']))
        p.setPen(QPen(QColor(self.colors['grid']), 1))
        for lon in range(-180, 181, 30): p.drawLine(self.project(lon, -90), self.project(lon, 90))
        for lat in range(-60, 90, 30): p.drawLine(self.project(-180, lat), self.project(180, lat))
        p.setPen(QPen(QColor(self.colors['coast']), .5)); p.setBrush(QColor(self.colors['land']))
        for ring in self.rings: p.drawPolygon(QPolygonF([self.project(*xy[:2]) for xy in ring]))
        if self.grid_toggle.isChecked():
            p.setBrush(Qt.BrushStyle.NoBrush)
            font = p.font(); font.setPointSize(9); p.setFont(font)
            for rect, label in self.visible_grid_cells():
                p.setPen(QPen(QColor(self.colors['coast']), .5)); p.drawRect(rect)
                if rect.width() >= 38 and rect.height() >= 18:
                    p.setPen(QColor(self.colors['muted']))
                    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)
        self.hit = []
        p.setPen(QPen(QColor(self.colors['text']), 1)); p.setBrush(QColor(self.colors['marker']))
        groups = {}
        for r in self.points:
            grid = value(r, 'GRIDSQUARE'); location = grid_location(grid)
            if location:
                groups.setdefault(location, []).append(value(r, 'CALL') + ' · ' + grid)
        for location, calls in groups.items():
            point = self.project(*location)
            p.drawEllipse(point, 4, 4)
            self.hit.append((point, '\n'.join(calls[:20])))
        p.setPen(QColor(self.colors['text']))
        p.drawText(12, 21, f'STATION MAP  ·  {self.zoom:.1f}×  ·  Scroll to zoom / drag to pan')
    def mouseMoveEvent(self, event):
        if self.drag_origin is not None:
            self.offset += event.position() - self.drag_origin
            self.drag_origin = event.position(); self.clamp_offset(); self.update(); return
        for point, label in self.hit:
            if (point - event.position()).manhattanLength() < 12:
                QToolTip.showText(event.globalPosition().toPoint(), label, self); return
        QToolTip.hideText()

class Window(QMainWindow):
    def __init__(self, settings=None):
        super().__init__()
        self.setWindowTitle('WSJT-X Log Viewer'); self.resize(1240, 800)
        self.setMinimumSize(760, 560)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.settings = settings if settings is not None else QSettings('WSJTXViewer', 'LogViewer')
        self.reader, self.records = None, []
        root = QWidget(); self.setCentralWidget(root); layout = QVBoxLayout(root); layout.setContentsMargins(24, 22, 24, 18); layout.setSpacing(14)
        top = QHBoxLayout(); title = QLabel('WSJT-X  /  Log Viewer'); title.setStyleSheet('font-size:25px;font-weight:700'); top.addWidget(title); top.addStretch()
        top.addWidget(QLabel('Appearance'))
        self.theme = QComboBox(); self.theme.setAccessibleName('Appearance'); self.theme.addItems(['Light', 'Dark', 'System'])
        saved_theme = self.settings.value('theme', 'System')
        self.theme.setCurrentText(saved_theme if saved_theme in ('Light', 'Dark', 'System') else 'System')
        self.theme.currentTextChanged.connect(self.change_theme); top.addWidget(self.theme)
        layout.addLayout(top)
        actions = QHBoxLayout()
        self.open_button = QPushButton('Choose log…'); self.open_button.clicked.connect(self.choose); actions.addWidget(self.open_button)
        self.export_button = QPushButton('Export filtered ADI…'); self.export_button.clicked.connect(self.export); actions.addWidget(self.export_button); actions.addStretch(); layout.addLayout(actions)
        self.path_label = QLabel('Choose wsjtx_log.adi to start live monitoring.'); self.path_label.setTextFormat(Qt.TextFormat.PlainText); self.path_label.setWordWrap(True); layout.addWidget(self.path_label)
        filters = QHBoxLayout(); self.periods = QButtonGroup(self)
        for i, name in enumerate(['Today', 'Last 7 days', 'Last month', 'Last year', 'All']):
            button = QPushButton(name); button.setCheckable(True); button.setChecked(name == 'All'); self.periods.addButton(button, i); filters.addWidget(button)
        self.periods.buttonClicked.connect(self.refresh)
        layout.addLayout(filters)
        filters = QHBoxLayout(); filters.addWidget(QLabel('Band')); self.band = QComboBox(); self.band.addItem('All bands'); self.band.currentTextChanged.connect(self.refresh); filters.addWidget(self.band); filters.addStretch()
        self.map_toggle = QCheckBox('Show station map'); self.map_toggle.setChecked(self.settings.value('map', True, type=bool)); self.map_toggle.toggled.connect(self.toggle_map); filters.addWidget(self.map_toggle); layout.addLayout(filters)
        self.summary = QLabel(); layout.addWidget(self.summary)
        split = QSplitter(Qt.Orientation.Vertical); layout.addWidget(split, 1)
        self.table = QTableView(); self.model = Table(); self.table.setModel(self.model); self.table.setSortingEnabled(True); self.table.sortByColumn(0, Qt.SortOrder.DescendingOrder); self.table.setAlternatingRowColors(True); self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows); self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch); split.addWidget(self.table)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.qso_menu)
        self.map = detailed_map_class(Map)(); split.addWidget(self.map); split.setSizes([420, 260]); self.map.setVisible(self.map_toggle.isChecked())
        self.status = QLabel('Live monitoring · checks every second · all dates in UTC')
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.path_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        footer = QHBoxLayout(); footer.addWidget(self.status, 1)
        self.size_grip = QSizeGrip(self); footer.addWidget(self.size_grip)
        layout.addLayout(footer)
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
    def qso_menu(self, position):
        index=self.table.indexAt(position)
        if not index.isValid() or not self.reader:return
        record=self.model.records[index.row()]
        menu=QMenu(self);action=menu.addAction('Edit QSO…')
        if menu.exec(self.table.viewport().mapToGlobal(position)) != action:return
        try:
            snapshot=self.reader.path.read_bytes()
            try:text=snapshot.decode('utf-8-sig')
            except UnicodeDecodeError:text=snapshot.decode('latin-1')
            current=parse_adi(text)
            if current!=self.records:raise ValueError('The log changed. Wait for reload, then reopen the editor.')
            source_index=next(i for i,r in enumerate(self.records) if r is record)
            editor=QsoEditor(self,record,self.reader.path,snapshot,source_index)
            if editor.exec()==QDialog.DialogCode.Accepted:
                self.poll(force=True)
                self.status.setText('QSO saved · Backup: '+str(editor.backup))
        except (OSError,ValueError,StopIteration) as e:
            QMessageBox.warning(self,'Cannot edit QSO',str(e))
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
    app = QApplication(sys.argv); app.setApplicationName('WSJTX-Log-Viewer'); app.setStyle('Fusion')
    app.setWindowIcon(QIcon(str(Path(__file__).parent/'assets/icon.png')))

    window = Window(); window.show(); sys.exit(app.exec())
if __name__ == '__main__': main()
