import os
import html
import subprocess
import json
import sys
from pathlib import Path
from datetime import datetime, timezone
from PySide6.QtCore import Qt, QTimer, QSettings, QAbstractTableModel, QModelIndex, QPointF, QRectF, QStandardPaths
from PySide6.QtGui import QColor, QPainter, QPolygonF, QPen, QIcon
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QComboBox, QCheckBox, QFileDialog, QMessageBox, QTableView,
    QHeaderView, QSplitter, QToolButton, QToolTip, QSizePolicy, QSizeGrip, QMenu, QDialog, QLineEdit)
from compact import FlowLayout
from themes import apply_theme, COLORS
from updates import Updates, VERSION
from detailmap import detailed_map_class
from editor import QsoEditor
from qrz import QrzClient,QrzDialog
from qrz_upload import QrzUploader,QrzUploadDialog
from qrz_auto import UploadLedger,AutoUpload
from qrz_resume import UploadPreferences
from qrz_enrichment import UploadEnrichment
from qrz_xml_preferences import XmlPreferences
from live_decodes import LiveConfig, LiveReceiver, LiveDialog
from qrz_data import station_details, export_records
from drafts import DraftStore
from editing import logger_running
from core import parse_adi
from core import LogReader, value, filtered, grid_location, export_adi

COLUMNS = [('Date (UTC)', 'QSO_DATE'), ('Time (UTC)', 'TIME_ON'), ('Callsign', 'CALL'),
           ('Band', 'BAND'), ('Freq. (MHz)', 'FREQ'), ('Mode', 'MODE'),
           ('Sent', 'RST_SENT'), ('Received', 'RST_RCVD'), ('Grid', 'GRIDSQUARE'), ('Name', 'NAME'), ('QRZ', '_QRZ_STATUS')]

class Table(QAbstractTableModel):
    def __init__(self):
        super().__init__()
        self.records = []
        self.changed_cells = {}
        self.qrz_status_provider=lambda record:{}
        self.profile_provider=lambda record:{}
        self.column, self.order = 0, Qt.SortOrder.DescendingOrder
    def rowCount(self, parent=QModelIndex()): return 0 if parent.isValid() else len(self.records)
    def columnCount(self, parent=QModelIndex()): return 0 if parent.isValid() else len(COLUMNS)
    def headerData(self, section, orientation, role):
        if role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section][0] if orientation == Qt.Orientation.Horizontal else section + 1
    def data(self, index, role):
        if index.isValid() and COLUMNS[index.column()][1]=='_QRZ_STATUS':
            receipt=self.qrz_status_provider(self.records[index.row()]);status=receipt.get('status','')
            if role==Qt.ItemDataRole.DisplayRole:return {'Uploaded':'✓','Duplicate':'≈','Rejected':'!','Unknown':'?','Sending':'…'}.get(status,'')
            if role==Qt.ItemDataRole.TextAlignmentRole:return Qt.AlignmentFlag.AlignCenter
            if role==Qt.ItemDataRole.ToolTipRole:
                if not status:return 'No confirmed upload of these QSO details to the current QRZ destination.'
                return status+' · '+receipt.get('utc','')[:19]+' UTC\n'+receipt.get('detail','')
            if role==Qt.ItemDataRole.ForegroundRole:
                dark=QApplication.instance() and QApplication.instance().palette().window().color().lightness()<128
                return QColor(('#78dea5' if dark else '#176438') if status=='Uploaded' else ('#ffce78' if dark else '#865000'))
            return None
        if index.isValid() and COLUMNS[index.column()][1] in self.changed_cells.get(id(self.records[index.row()]), set()):
            if role == Qt.ItemDataRole.BackgroundRole: return QColor('#fff0b3')
            if role == Qt.ItemDataRole.ForegroundRole: return QColor('#382f13')
            if role == Qt.ItemDataRole.ToolTipRole: return 'Temporary correction · not yet saved to the original log'
        if index.isValid() and role == Qt.ItemDataRole.ToolTipRole and COLUMNS[index.column()][1] in ('NAME','GRIDSQUARE'):
            record=self.records[index.row()];key=COLUMNS[index.column()][1]
            details=station_details(record,self.profile_provider(record))
            displayed=details['name' if key=='NAME' else 'grid']
            if displayed and displayed!=value(record,key):
                return 'QRZ profile · '+displayed+(' · ADI export uses 4 characters' if key=='GRIDSQUARE' else '')
        if index.isValid() and role == Qt.ItemDataRole.DisplayRole:
            record=self.records[index.row()];key=COLUMNS[index.column()][1]
            details=station_details(record,self.profile_provider(record)) if key in ('NAME','GRIDSQUARE') else {}
            v = details.get('name' if key=='NAME' else 'grid',value(record,key))
            if index.column() == 0 and len(v) == 8: return f'{v[:4]}-{v[4:6]}-{v[6:]}'
            if index.column() == 1 and len(v) >= 4: return ':'.join([v[:2], v[2:4]] + ([v[4:6]] if len(v) == 6 else []))
            return v
    def replace(self, records, changed_cells=None):
        self.changed_cells = changed_cells or {}
        self.beginResetModel()
        self.records = list(records)
        self._sort()
        self.endResetModel()
    def _sort(self):
        key = COLUMNS[self.column][1]
        def sortkey(r):
            v = self.qrz_status_provider(r).get('status','') if key=='_QRZ_STATUS' else (station_details(r,self.profile_provider(r))['name' if key=='NAME' else 'grid'] if key in ('NAME','GRIDSQUARE') else value(r, key))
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
                QToolTip.showText(event.globalPosition().toPoint(), '<qt>'+html.escape(label).replace('\n','<br>')+'</qt>', self); return
        QToolTip.hideText()

class Window(QMainWindow):
    def __init__(self, settings=None):
        super().__init__()
        self.setWindowTitle('WSJT-X Log Viewer'); self.resize(1240, 800)
        self.setMinimumSize(760, 560)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.settings = settings if settings is not None else QSettings('WSJTXViewer', 'LogViewer')
        self.reader, self.records = None, []
        self.drafts = None; self.origins = {}; self.logger_was_running = None; self.prompt_active = False
        root = QWidget(); self.setCentralWidget(root); layout = QVBoxLayout(root); layout.setContentsMargins(12, 10, 12, 10); layout.setSpacing(6)
        self.toolbar=QWidget();self.toolbar.setObjectName('compactToolbar');bars=QVBoxLayout(self.toolbar);bars.setContentsMargins(0,0,0,0);bars.setSpacing(6);layout.addWidget(self.toolbar)
        top = QHBoxLayout();top.setSpacing(6);title = QLabel('WSJT-X Log Viewer'); title.setStyleSheet('font-size:18px;font-weight:700'); top.addWidget(title)
        self.open_button = QPushButton('Open log…'); self.open_button.clicked.connect(self.choose); top.addWidget(self.open_button)
        self.export_button = QPushButton('Export ADI…'); self.export_button.setToolTip('Export filtered QSOs to an ADI file');self.export_button.clicked.connect(self.export); top.addWidget(self.export_button)
        self.edits_button=QToolButton();self.edits_button.setText('Edits');self.edits_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        edits=QMenu(self.edits_button);self.edits_button.setMenu(edits)
        self.save_pending=edits.addAction('Save to original…');self.save_pending.triggered.connect(self.offer_save)
        self.discard_pending=edits.addAction('Discard edits…');self.discard_pending.triggered.connect(self.discard_edits);top.addWidget(self.edits_button)
        qrz_menu_button=QToolButton();qrz_menu_button.setText('QRZ.com');qrz_menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        qrz_menu=QMenu(qrz_menu_button);qrz_menu_button.setMenu(qrz_menu)
        self.qrz_button=qrz_menu.addAction('QRZ.com…');self.qrz_button.triggered.connect(self.configure_qrz)
        self.upload_qrz_button=qrz_menu.addAction('Upload to QRZ…');self.upload_qrz_button.triggered.connect(self.upload_qrz);top.addWidget(qrz_menu_button);top.addStretch()
        self.theme = QComboBox(); self.theme.setAccessibleName('Appearance'); self.theme.addItems(['Light', 'Dark', 'System'])
        saved_theme = self.settings.value('theme', 'System')
        self.theme.setCurrentText(saved_theme if saved_theme in ('Light', 'Dark', 'System') else 'System')
        self.theme.currentTextChanged.connect(self.change_theme);self.theme.setToolTip('Appearance');top.addWidget(self.theme);bars.addLayout(top)
        self.path_label = QLabel('Choose wsjtx_log.adi to start live monitoring.',root);self.path_label.hide()
        self.open_button.setToolTip(self.path_label.text())
        controls=QWidget();search=FlowLayout(controls);bars.addWidget(controls)
        self.period=QComboBox();self.period.setAccessibleName('Date range');self.period.addItems(['Today','Last 7 days','Last month','Last year','All'])
        saved_period=self.settings.value('filters/period','All');self.period.setCurrentText(saved_period if isinstance(saved_period,str) and self.period.findText(saved_period)>=0 else 'All');self.period.currentTextChanged.connect(self.refresh);search.addWidget(self.period)
        self.band = QComboBox();self.band.setAccessibleName('Band'); self.band.addItem('All bands')
        saved_band=self.settings.value('filters/band','All bands')
        if isinstance(saved_band,str) and saved_band and saved_band!='All bands':self.band.addItem(saved_band);self.band.setCurrentText(saved_band)
        self.band.currentTextChanged.connect(self.refresh); search.addWidget(self.band)
        self.callsign_search=QLineEdit();self.callsign_search.setObjectName('callsignSearch')
        self.callsign_search.setPlaceholderText('Search callsign…');self.callsign_search.setClearButtonEnabled(True)
        self.callsign_search.setFixedWidth(140);self.callsign_search.setAccessibleName('Search callsign')
        self.callsign_search.setToolTip('Case-insensitive partial callsign search; combines with date and band filters')
        saved_callsign=self.settings.value('filters/callsign','');self.callsign_search.setText(saved_callsign if isinstance(saved_callsign,str) else '')
        self.callsign_search.textChanged.connect(self.refresh);search.addWidget(self.callsign_search)
        self.map_toggle = QCheckBox('Map');self.map_toggle.setAccessibleName('Show station map'); self.map_toggle.setChecked(self.settings.value('map', True, type=bool)); self.map_toggle.toggled.connect(self.toggle_map); search.addWidget(self.map_toggle)
        self.live_toggle=QCheckBox('Live decodes');self.live_toggle.toggled.connect(self.toggle_live);search.addWidget(self.live_toggle)
        self.live_only=QCheckBox('Live stations only');self.live_only.setChecked(self.settings.value('map/live_only',False,type=bool))
        self.live_only.setToolTip('Hide logged QSOs on the map. Live decodes follow the currently tuned WSJT-X band; the QSO table and export stay unchanged.')
        self.live_only.toggled.connect(self.toggle_live_only);search.addWidget(self.live_only)
        self.live_button=QPushButton('UDP…');self.live_button.setToolTip('Live WSJT-X UDP settings');self.live_button.clicked.connect(self.configure_live);search.addWidget(self.live_button)
        stats=QHBoxLayout();stats.setSpacing(12)
        self.summary = QLabel();self.summary.setTextFormat(Qt.TextFormat.PlainText);stats.addWidget(self.summary,1)
        self.live_status=QLabel();self.live_status.setTextFormat(Qt.TextFormat.PlainText);self.live_status.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred);self.live_status.hide();stats.addWidget(self.live_status,1);layout.addLayout(stats)
        split = self.splitter = QSplitter(Qt.Orientation.Vertical); layout.addWidget(split, 1)
        self.table = QTableView(); self.model = Table(); self.table.setModel(self.model); self.table.setSortingEnabled(True); self.table.sortByColumn(0, Qt.SortOrder.DescendingOrder); self.table.setAlternatingRowColors(True); self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows); self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch); split.addWidget(self.table)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.qso_menu)
        self.map = detailed_map_class(Map)(); split.addWidget(self.map); split.setSizes([420, 260])
        self.map.restore_view(self.settings)
        qrz_directory=os.environ.get('WSJTX_VIEWER_QRZ_DIR',str(Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))/'qrz'))
        self.qrz_uploader=QrzUploader(self)
        self.upload_ledger=UploadLedger(Path(qrz_directory)/'upload-status.json',self)
        self.model.qrz_status_provider=self.upload_ledger.receipt
        self.auto_upload=AutoUpload(self.qrz_uploader,self.upload_ledger,self.auto_upload_source,self)
        self.upload_ledger.changed.connect(self.update_upload_column)
        self.qrz_uploader.verified_changed.connect(lambda:self.upload_ledger.select(self.qrz_uploader.key))
        self.auto_upload.changed.connect(self.auto_upload_changed)
        self.auto_upload.message.connect(self.show_auto_status)
        self.upload_preferences=UploadPreferences(self.qrz_uploader,self.auto_upload,self.settings,Path(qrz_directory)/'auto-upload.json',parent=self)
        self.upload_preferences.notice.connect(self.show_auto_status)
        self._close_after_upload=False;self.qrz_uploader.finished.connect(self.finish_upload_before_close)
        self.table.horizontalHeader().setSectionResizeMode(len(COLUMNS)-1,QHeaderView.ResizeMode.ResizeToContents)
        self.qrz=QrzClient(Path(qrz_directory)/'positions.json',self);self.qrz.changed.connect(self.refresh_qrz)
        self.xml_preferences=XmlPreferences(self.qrz,self.settings,parent=self)
        self.xml_preferences.notice.connect(self.show_lookup_status)
        self.enrichment=UploadEnrichment(self.qrz,self.qrz_uploader,self.settings,self)
        self.enrichment.notice.connect(self.show_lookup_status)
        self.live_receiver=LiveReceiver(self);self.live_receiver.changed.connect(self.update_live)
        self.live_config=LiveConfig.load(self.settings)
        self.live_toggle.blockSignals(True);self.live_toggle.setChecked(self.live_config.enabled);self.live_toggle.blockSignals(False)
        self.refresh_qrz()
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
        self.logger_timer = QTimer(self); self.logger_timer.timeout.connect(self.check_logger); self.logger_timer.start(2000)
        self.timer = QTimer(self); self.timer.timeout.connect(self.poll); self.timer.start(1000)
        self.refresh()
        path = self.settings.value('path', '')
        if not path:
            candidates = [Path.home()/'.local/share/WSJT-X/wsjtx_log.adi', Path.home()/'Library/Application Support/WSJT-X/wsjtx_log.adi', Path.home()/'AppData/Local/WSJT-X/wsjtx_log.adi']
            path = next((str(p) for p in candidates if p.exists()), '')
        if path: self.watch(path)
        QTimer.singleShot(0,self.upload_preferences.startup)
        QTimer.singleShot(0,self.xml_preferences.startup)
        QTimer.singleShot(0,lambda:self.apply_live(self.live_config))
        self.updates = Updates(self, self.settings)
        update_action = self.menuBar().addMenu('Help').addAction('Check for updates…')
        update_action.triggered.connect(lambda: self.updates.check(manual=True))
        self.setWindowTitle(f'WSJT-X Log Viewer {VERSION}')
        self.restore_window_layout()
        self.map.setVisible(self.map_toggle.isChecked())
        self.splitter.splitterMoved.connect(self.save_splitter)
    def restore_window_layout(self):
        for key,restore in (('window/geometry',self.restoreGeometry),('window/splitter',self.splitter.restoreState)):
            try:
                state=self.settings.value(key)
                if state:restore(state)
            except (TypeError,ValueError):pass
        screens=QApplication.screens()
        if screens and not any(screen.availableGeometry().intersects(self.frameGeometry()) for screen in screens):
            available=QApplication.primaryScreen().availableGeometry()
            self.move(available.topLeft())
    def save_splitter(self,*args):
        # Hiding the map temporarily gives it zero space; keep the last visible ratio.
        if self.map_toggle.isChecked():self.settings.setValue('window/splitter',self.splitter.saveState())
    def configure_live(self):
        dialog=LiveDialog(self,self.live_config,self.apply_live);dialog.exec();dialog.deleteLater()
    def toggle_live_only(self,enabled):
        self.settings.setValue('map/live_only',enabled)
        if enabled and not self.live_toggle.isChecked():self.live_toggle.setChecked(True)
        self.refresh()
    def toggle_live(self,enabled):
        config=LiveConfig.load(self.settings);config.enabled=enabled;self.apply_live(config)
    def apply_live(self,config):
        config.save(self.settings);self.live_config=config
        self.live_toggle.blockSignals(True);self.live_toggle.setChecked(config.enabled);self.live_toggle.blockSignals(False)
        self.live_receiver.start(config);self.update_live()
    def update_live(self):
        if not hasattr(self,'live_receiver'):return
        search=self.callsign_search.text().strip().upper()
        heard=[s for s in self.live_receiver.visible_spots() if not search or search in s['call']]
        points=[]
        for spot in heard:
            record={'CALL':(spot['call'],'')}
            profile=self.qrz.positions.get(spot['call']) if self.settings.value('qrz/enabled',True,type=bool) else None
            if spot['grid']:record['GRIDSQUARE']=(spot['grid'],'')
            elif not station_details(record,profile)['location']:record=getattr(self,'known_live_grids',{}).get(spot['call'],record)
            details=station_details(record,profile)
            if details['location']:
                source='Cached QRZ profile' if details['qrz_location'] else spot['grid_source'] if spot['grid'] else 'Logged QSO grid'
                points.append(dict(spot,location=details['location'],name=details['name'],location_source=source+' · '+details['grid']))
        self.map.set_live_points(points,self.live_receiver.config.lifetime,self.live_receiver.clock)
        self.live_status.setVisible(self.live_receiver.config.enabled)
        self.live_status.setText(self.live_receiver.description(len(points),len(heard)))
        self.live_status.setToolTip(self.live_status.text())
    def configure_qrz(self):
        self.xml_preferences.startup()
        def calls(selected):
            if selected:
                rows=[self.model.records[index.row()] for index in self.table.selectionModel().selectedRows()]
            else:rows=self.model.records
            return [value(r,'CALL').upper().strip() for r in rows if value(r,'CALL')]
        dialog=QrzDialog(self,self.qrz,self.settings,calls,self.enrichment,self.xml_preferences)
        dialog.exec();dialog.deleteLater()
    def upload_qrz(self):
        def rows(selected):
            if self.drafts and self.drafts.conflicts:
                raise ValueError('Resolve the temporary-edit conflicts before uploading.')
            if selected:
                records=[self.model.records[index.row()] for index in self.table.selectionModel().selectedRows()]
            else:records=self.model.records
            return [dict(record) for record in records]
        dialog=QrzUploadDialog(self,self.qrz_uploader,self.settings,rows,self.auto_upload,self.upload_preferences)
        dialog.exec();dialog.deleteLater()
    def show_lookup_status(self,message):
        self.qrz_button.setToolTip(message)
        pending=len(self.enrichment.pending)
        self.qrz_button.setText(f'QRZ.com · {pending} pending…' if pending else 'QRZ.com…')
    def auto_upload_source(self):
        corrected=self.corrected_records()
        return (str(self.reader.path.resolve()) if self.reader else '',self.records,corrected,bool(self.drafts and self.drafts.conflicts))
    def update_upload_column(self):
        if self.model.rowCount():
            self.model.dataChanged.emit(self.model.index(0,len(COLUMNS)-1),self.model.index(self.model.rowCount()-1,len(COLUMNS)-1))
    def auto_upload_changed(self,enabled):
        self.upload_qrz_button.setText('QRZ upload · Auto' if enabled else ('QRZ upload · Paused' if self.auto_upload.pause_reason.startswith('Automatic upload paused') else 'Upload to QRZ…'))
        if hasattr(self,'summary'):self.refresh()
    def show_auto_status(self,message):
        self.upload_qrz_button.setToolTip(message)
        if hasattr(self,'status'):self.status.setText(message)
    def refresh_qrz(self):
        self.map.qrz_positions=self.qrz.positions
        self.model.profile_provider=lambda record:self.qrz.positions.get(value(record,'CALL').strip().upper(),{}) if self.settings.value('qrz/enabled',True,type=bool) else {}
        self.map.use_qrz_positions=self.settings.value('qrz/enabled',True,type=bool)
        self.map.update()
        if hasattr(self,'summary'):self.refresh()
    def qso_menu(self, position):
        index=self.table.indexAt(position)
        if not index.isValid() or not self.reader:return
        record=self.model.records[index.row()]
        menu=QMenu(self);action=menu.addAction('Edit QSO…')
        if menu.exec(self.table.viewport().mapToGlobal(position)) != action:return
        try:
            source_index=self.origins[id(record)]
            base=dict(self.records[source_index])
            def save_temporary(fields):
                # Incoming QSOs may have arrived while the editor was open.
                if source_index >= len(self.records) or self.records[source_index] != base:
                    raise RuntimeError('The source QSO changed. Reopen the editor before saving.')
                self.drafts.stage(self.records,source_index,fields)
            editor=QsoEditor(self,record,save_temporary)
            if editor.exec()==QDialog.DialogCode.Accepted:
                self.refresh()
                self.status.setText('Temporary changes saved · original log unchanged')
        except (OSError,ValueError,KeyError) as e:
            QMessageBox.warning(self,'Cannot edit QSO',str(e))
    def check_logger(self):
        if not self.drafts or not self.drafts.entries: return
        try: running=logger_running()
        except (OSError,RuntimeError,subprocess.SubprocessError): return
        previous=self.logger_was_running; self.logger_was_running=running
        if previous is True and not running: self.offer_save()
    def offer_save(self):
        if self.prompt_active or not self.drafts or not self.drafts.entries: return False
        self.prompt_active=True
        try:
            if logger_running():
                QMessageBox.information(self,'Temporary edits kept','Close WSJT-X to save changes to the original log. Export already includes the corrections.')
                return False
            answer=QMessageBox.question(self,'Save corrections to original log?',
                f'Save {len(self.drafts.entries)} corrected QSOs and overwrite the original log? A backup will be created.\n\nNo keeps the temporary changes for later and for export.',
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes: return False
            backup=self.drafts.commit()
            self.poll(force=True); self.refresh()
            self.status.setText('Changes saved to original · Backup: '+str(backup))
            return True
        except (OSError,RuntimeError,ValueError,subprocess.SubprocessError) as e:
            QMessageBox.warning(self,'Original log not changed',str(e)); return False
        finally: self.prompt_active=False
    def discard_edits(self):
        if not self.drafts or not self.drafts.entries:return
        if QMessageBox.question(self,'Discard temporary edits?','Discard all temporary corrections for this log? The original log will not be changed.',
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes:
            try:self.drafts.discard(); self.refresh()
            except OSError as e:QMessageBox.warning(self,'Cannot discard edits',str(e))
    def finish_upload_before_close(self):
        if self._close_after_upload:
            self._close_after_upload=False;QTimer.singleShot(0,self.close)
    def closeEvent(self,event):
        if self.qrz_uploader.busy:
            self.upload_preferences.prepare_shutdown();self._close_after_upload=True
            self.qrz_uploader.stop_after_current()
            self.status.setText('Waiting for the current QRZ request before closing…')
            event.ignore();return
        if self.drafts and self.drafts.entries:
            box=QMessageBox(self);box.setWindowTitle('Temporary corrections');box.setText('Keep temporary corrections for next time, or save them to the original log?')
            save=box.addButton('Save to original…',QMessageBox.ButtonRole.AcceptRole)
            keep=box.addButton('Keep temporary changes',QMessageBox.ButtonRole.ActionRole)
            cancel=box.addButton(QMessageBox.StandardButton.Cancel);box.setDefaultButton(keep);box.exec()
            if box.clickedButton()==cancel or (box.clickedButton()==save and not self.offer_save()):self.upload_preferences.cancel_shutdown();event.ignore();return
        if self.qrz.busy:self.qrz.cancel()
        self.upload_preferences.shutdown()
        self.settings.setValue('window/geometry',self.saveGeometry());self.save_splitter()
        self.map.save_view();self.settings.sync()
        self.live_receiver.stop()
        event.accept()
    def change_theme(self, mode):
        self.settings.setValue('theme', mode)
        self.map.colors = apply_theme(QApplication.instance(), mode)
        self.map.update()
    def system_theme_changed(self, scheme):
        if self.theme.currentText() == 'System':
            self.change_theme('System')
    def toggle_map(self, checked):
        if not checked:self.settings.setValue('window/splitter',self.splitter.saveState())
        self.map.setVisible(checked); self.settings.setValue('map', checked)
    def choose(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Choose WSJT-X live log', str(Path.home()), 'ADIF logs (*.adi *.adif);;All files (*)')
        if path: self.watch(path)
    def watch(self, path):
        try:
            directory=os.environ.get('WSJTX_VIEWER_DRAFT_DIR',str(Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))/'pending-edits'))
            drafts=DraftStore(path,directory)
        except (OSError,ValueError) as e:
            QMessageBox.warning(self,'Cannot load temporary corrections',str(e));return
        self.drafts=drafts; self.logger_was_running=None
        try:self.logger_was_running=logger_running()
        except (OSError,RuntimeError,subprocess.SubprocessError):pass
        self.reader = LogReader(path); self.settings.setValue('path', path); self.path_label.setText('LIVE LOG  ·  ' + path);self.open_button.setToolTip(self.path_label.text()); self.poll(force=True)
        if self.drafts.entries and self.logger_was_running is False: QTimer.singleShot(0,self.offer_save)
    def poll(self, force=False):
        if not self.reader: return
        try:
            records = self.reader.read_if_changed(force)
            if records is not None:
                self.records = records
                old = self.band.currentText(); bands = sorted({value(r, 'BAND').lower() for r in self.corrected_records() if value(r, 'BAND')})
                self.band.blockSignals(True); self.band.clear(); self.band.addItems(['All bands'] + sorted(set(bands + ([old] if old != 'All bands' else [])))); self.band.setCurrentText(old); self.band.blockSignals(False)
                self.refresh()
            self.status.setText('Watching for changes · Last checked ' + datetime.now(timezone.utc).strftime('%H:%M:%S UTC'))
        except (OSError, ValueError) as e:
            self.status.setText('Waiting for readable log · ' + str(e) + ' · Displaying last successful snapshot')
    def corrected_records(self):
        if self.drafts:
            records,self.changed_cells,self.origins=self.drafts.overlay(self.records)
            return records
        self.changed_cells={};self.origins={id(r):i for i,r in enumerate(self.records)}
        return self.records
    def refresh(self, *args):
        period = self.period.currentText()
        corrected=self.corrected_records()
        self.known_live_grids={}
        for record in sorted(corrected,key=lambda r:(value(r,'QSO_DATE'),value(r,'TIME_ON'))):
            if grid_location(value(record,'GRIDSQUARE')):self.known_live_grids[value(record,'CALL').strip().upper()]=record
        selected_band=self.band.currentText()
        self.settings.setValue('filters/period',period);self.settings.setValue('filters/band',selected_band);self.settings.setValue('filters/callsign',self.callsign_search.text())
        bands=sorted({value(r,'BAND').lower() for r in corrected if value(r,'BAND')})
        if selected_band != 'All bands' and selected_band not in bands: bands.append(selected_band)
        self.band.blockSignals(True);self.band.clear();self.band.addItems(['All bands']+bands);self.band.setCurrentText(selected_band);self.band.blockSignals(False)
        self.visible = filtered(corrected, period, selected_band, callsign=self.callsign_search.text())
        self.model.replace(self.visible,self.changed_cells); self.map.points = [] if self.live_only.isChecked() else self.visible; self.map.update();self.update_live()
        mapped = sum(self.map.station_location(r) is not None for r in self.visible)
        self.summary.setText(f'{len(self.visible):,} / {len(self.records):,} QSOs  ·  {len({value(r, "CALL").upper() for r in self.visible}):,} stations  ·  {mapped:,} QSOs with map location')
        pending=len(self.drafts.entries) if self.drafts else 0
        conflicts=len(self.drafts.conflicts) if self.drafts else 0
        if hasattr(self,'auto_upload') and self.auto_upload.enabled:self.summary.setText(self.summary.text()+'  ·  QRZ auto: On')
        if pending:self.summary.setText(self.summary.text()+f'  ·  {pending} temporary edits (yellow)')
        if conflicts:self.summary.setText(self.summary.text()+f'  ·  {conflicts} source conflicts: edits kept, export paused')
        self.save_pending.setEnabled(bool(pending));self.discard_pending.setEnabled(bool(pending))
        self.edits_button.setVisible(bool(pending));self.edits_button.setText(f'Edits ({pending})')
        self.summary.setToolTip(self.summary.text())
        self.export_button.setEnabled(bool(self.visible) and not conflicts)
    def export(self):
        if self.drafts and self.drafts.conflicts:
            QMessageBox.warning(self,'Export paused','An edited source QSO changed or disappeared. Resolve or discard the temporary edits first.');return
        path, _ = QFileDialog.getSaveFileName(self, 'Export filtered QSOs', 'wsjtx_filtered.adi', 'ADIF log (*.adi)')
        if not path: return
        if not Path(path).suffix: path += '.adi'
        if self.reader and Path(path).resolve() == self.reader.path.resolve():
            QMessageBox.warning(self, 'Protected live log', 'Choose a different file. The monitored WSJT-X log cannot be overwritten.'); return
        try:
            profiles=self.qrz.positions if self.settings.value('qrz/enabled',True,type=bool) else {}
            Path(path).write_text(export_adi(export_records(self.model.records,profiles)), encoding='utf-8')
            self.status.setText(f'Exported {len(self.visible):,} QSOs to {path}')
        except OSError as e: QMessageBox.critical(self, 'Export failed', str(e))

def main():
    app = QApplication(sys.argv); app.setApplicationName('WSJTX-Log-Viewer'); app.setStyle('Fusion')
    app.setWindowIcon(QIcon(str(Path(__file__).parent/'assets/icon.png')))

    window = Window(); window.show(); sys.exit(app.exec())
if __name__ == '__main__': main()
