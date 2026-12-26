"""Native Qt slippy map. Only visible OSM tiles, identified requests and HTTP disk cache."""
import os
import json
import math
import time
from collections import OrderedDict
from pathlib import Path
from PySide6.QtCore import Qt, QPointF, QRectF, QUrl, QStandardPaths, QDateTime, QTimer
from PySide6.QtGui import QPainter, QColor, QPen, QPolygonF, QPixmap, QDesktopServices
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkDiskCache, QNetworkReply
from PySide6.QtWidgets import QComboBox, QLabel
from core import value, grid_location
from qrz_data import station_details
from bands import normalized_band, band_color, band_sort_key, band_label

MAX_LAT = 85.05112878

def world_point(lon, lat, size):
    lat = max(-MAX_LAT, min(MAX_LAT, lat))
    return QPointF((lon+180)/360*size, (1-math.asinh(math.tan(math.radians(lat)))/math.pi)/2*size)

def coordinates(point, size):
    return point.x()/size*360-180, math.degrees(math.atan(math.sinh(math.pi*(1-2*point.y()/size))))

def detailed_map_class(base):
    class DetailedMap(base):
        def __init__(self):
            super().__init__()
            self.qrz_positions={};self.use_qrz_positions=True
            self.live_points=[];self.live_lifetime=300;self.live_clock=time.monotonic
            self.live_animation=QTimer(self);self.live_animation.setInterval(75)
            self.live_animation.timeout.connect(self.animate_live)
            self.level = 2
            self.center = world_point(0, 20, 1024)
            self.network = QNetworkAccessManager(self)
            cache = QNetworkDiskCache(self)
            directory = Path(os.environ.get('WSJTX_VIEWER_CACHE_DIR', QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)))/'osm-tiles'
            directory.mkdir(parents=True, exist_ok=True)
            cache.setCacheDirectory(str(directory)); cache.setMaximumCacheSize(128*1024*1024)
            self.network.setCache(cache)
            self.tiles, self.pending, self.retry = OrderedDict(), set(), {}
            self.tile_error = False
            self.source = QComboBox(self); self.source.addItems(['OpenStreetMap', 'Offline'])
            self.source.setToolTip('OpenStreetMap needs internet; downloaded tiles are cached locally')
            self.layout().insertWidget(0, self.source, 0, Qt.AlignmentFlag.AlignTop)
            self.source.currentTextChanged.connect(lambda _: self.update())
            self.grid_toggle.setStyleSheet('QCheckBox {background: white; color: #172b3a; padding: 5px;}')
            self.attribution = QLabel('<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a>', self)
            self.attribution.setOpenExternalLinks(True)
            self.attribution.setStyleSheet('QLabel {background: white; color: #172b3a; padding: 3px;} a {color: #064d85;}')
            self.attribution.adjustSize()
        def resizeEvent(self, event):
            if hasattr(self, 'center'):
                self.clamp_offset()
                self.attribution.move(8, max(0,self.height()-self.attribution.height()-5))
            # QWidget's layout handles map controls.
        def restore_view(self,settings):
            """Store the world-relative centre so resizing preserves geography."""
            try:
                state=json.loads(settings.value('map/view','{}'))
                level=state['level'];x=float(state['x']);y=float(state['y'])
                if type(level) is not int or not 1<=level<=18 or not all(math.isfinite(v) and 0<=v<=1 for v in (x,y)):raise ValueError('Invalid map view')
                self.level=level;self.zoom=2**(level-2);self.center=QPointF(x*self.size_world(),y*self.size_world())
                source=state.get('source','OpenStreetMap')
                if source in ('OpenStreetMap','Offline'):self.source.setCurrentText(source)
                if type(state.get('grid')) is bool:self.grid_toggle.setChecked(state['grid'])
            except (ValueError,TypeError,KeyError):pass
            self.view_settings=settings
            self.source.currentTextChanged.connect(self.save_view)
            self.grid_toggle.toggled.connect(self.save_view)
            self.update()
        def save_view(self,*args):
            if not hasattr(self,'view_settings'):return
            size=self.size_world()
            self.view_settings.setValue('map/view',json.dumps({'level':self.level,'x':self.center.x()/size,'y':self.center.y()/size,
                'source':self.source.currentText(),'grid':self.grid_toggle.isChecked()}))
        def size_world(self): return 256 * 2**self.level
        def project(self, lon, lat):
            if not hasattr(self,'center'): return QPointF(0,0)
            return world_point(lon,lat,self.size_world()) - self.center + QPointF(self.width()/2,self.height()/2)
        def unproject(self, point):
            return coordinates(point + self.center - QPointF(self.width()/2,self.height()/2),self.size_world())
        def clamp_offset(self):
            if not hasattr(self,'center'): return
            size = self.size_world()
            self.center.setX(max(0,min(size,self.center.x())))
            self.center.setY(max(0,min(size,self.center.y())))
        def zoom_by(self, factor, anchor=None):
            anchor = anchor if anchor is not None else QPointF(self.width()/2,self.height()/2)
            old = self.level
            delta = max(1,round(abs(math.log2(factor)))) if factor != 1 else 0
            self.level = max(1,min(18,old+(delta if factor>1 else -delta)))
            offset = anchor - QPointF(self.width()/2,self.height()/2)
            self.center = (self.center + offset)*2**(self.level-old)-offset
            self.zoom = 2**(self.level-2)
            self.clamp_offset(); self.update();self.save_view()
        def reset_view(self):
            self.level = max(1,min(3,int(math.log2(max(256,min(self.width(),self.height()))/256))))
            self.center = world_point(0,20,self.size_world()); self.zoom=2**(self.level-2); self.update();self.save_view()
        def mouseReleaseEvent(self,event):
            super().mouseReleaseEvent(event);self.save_view()
        def mouseMoveEvent(self,event):
            if self.drag_origin is not None:
                self.center -= event.position()-self.drag_origin
                self.drag_origin=event.position(); self.clamp_offset(); self.update(); return
            super().mouseMoveEvent(event)
        def visible_grid_cells(self):
            if not hasattr(self,'center'): return []
            left, top = self.unproject(QPointF(0,0)); right,bottom=self.unproject(QPointF(self.width(),self.height()))
            step_lon, step_lat=(2,1) if self.size_world()/180>=48 else (20,10)
            cells=[]
            for x in range(max(0,int((left+180)//step_lon)),min(360//step_lon,int((right+180)//step_lon)+1)):
                for y in range(max(0,int((bottom+90)//step_lat)),min(180//step_lat,int((top+90)//step_lat)+1)):
                    lon,lat=-180+x*step_lon,-90+y*step_lat
                    label=chr(65+int((lon+180)//20))+chr(65+int((lat+90)//10))
                    if step_lon==2: label+=str(int((lon+180)%20//2))+str(int((lat+90)%10))
                    cells.append((QRectF(self.project(lon,lat+step_lat),self.project(lon+step_lon,lat)),label))
            return cells
        def request_tile(self,key):
            if key in self.pending or len(self.pending)>=6 or self.retry.get(key,0)>time.monotonic(): return
            z,x,y=key
            request=QNetworkRequest(QUrl(f'https://tile.openstreetmap.org/{z}/{x}/{y}.png'))
            request.setRawHeader(b'User-Agent',b'WSJTX-Log-Viewer/0.2.0 (+https://github.com/Podly27/wsjtx-log-viewer)')
            request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute,QNetworkRequest.CacheLoadControl.PreferCache)
            request.setTransferTimeout(15000)
            self.pending.add(key); reply=self.network.get(request)
            reply.finished.connect(lambda: self.tile_finished(key,reply))
        def tile_finished(self,key,reply):
            self.pending.discard(key)
            pixmap=QPixmap()
            if reply.error()==QNetworkReply.NetworkError.NoError and pixmap.loadFromData(bytes(reply.readAll())):
                self.tiles[key]=pixmap; self.tile_error=False
                while len(self.tiles)>256: self.tiles.popitem(last=False)
                cache=self.network.cache(); metadata=cache.metaData(reply.url())
                if metadata.isValid() and not metadata.expirationDate().isValid():
                    metadata.setExpirationDate(QDateTime.currentDateTimeUtc().addDays(7)); cache.updateMetaData(metadata)
            else:
                self.retry[key]=time.monotonic()+60; self.tile_error=True
            reply.deleteLater(); self.update()
        def station_location(self,record):
            call=value(record,'CALL').strip().upper()
            position=self.qrz_positions.get(call) if self.use_qrz_positions else None
            return station_details(record,position)['location']
        def marker_groups(self):
            groups={}
            for record in self.points:
                loc=self.station_location(record)
                if loc:
                    profile=self.qrz_positions.get(value(record,'CALL').strip().upper()) if self.use_qrz_positions else None
                    details=station_details(record,profile)
                    source=('QRZ profile · '+details['grid']+' · '+str(details['source'])+' · '+profile.get('updated','')[:10]) if details['qrz_location'] else ('Grid centre · '+details['grid'])
                    if details['name']:source=details['name']+' · '+source
                    band=normalized_band(value(record,'BAND'))
                    text=value(record,'CALL')+' · '+band_label(band)+' · '+source+f' · {loc[1]:.5f}, {loc[0]:.5f}'
                    groups.setdefault(loc,{}).setdefault(band,[]).append(text)
            return groups
        def band_legend(self,groups=None):
            groups=self.marker_groups() if groups is None else groups
            bands={band for by_band in groups.values() for band in by_band}
            bands.update(s['band'] for s in self.live_points if s.get('location') and self.live_clock()-s['seen']<self.live_lifetime)
            return [(band_label(band),band_color(band)) for band in sorted(bands,key=band_sort_key)]
        def draw_band_legend(self,painter,groups):
            entries=self.band_legend(groups)
            if not entries:return
            painter.save()
            wanted=sum(painter.fontMetrics().horizontalAdvance(label)+30 for label,color in entries)+20
            available=max(80,min(wanted,500,self.width()-16));x=10;y=22;chips=[]
            for label,color in entries:
                width=painter.fontMetrics().horizontalAdvance(label)+30
                if x+width>available and x>10:x=10;y+=22
                chips.append((x,y,label,color));x+=width
            height=y+20
            bottom=self.attribution.height()+10 if self.source.currentText()=='OpenStreetMap' else 6
            left=max(8,self.width()-available-8);top=max(48,self.height()-bottom-height)
            background=QColor(self.colors['base']);background.setAlpha(240)
            painter.setBrush(background);painter.setPen(QPen(QColor(self.colors['border']),1))
            painter.drawRoundedRect(QRectF(left,top,available,height),5,5)
            painter.setPen(QColor(self.colors['text']));painter.drawText(left+10,top+15,'Bands')
            for x,y,label,color in chips:
                painter.setPen(QPen(QColor(self.colors['text']),.5));painter.setBrush(QColor(color))
                painter.drawEllipse(QRectF(left+x,top+y+1,10,10))
                painter.setPen(QColor(self.colors['text']));painter.drawText(left+x+15,top+y+11,label)
            painter.restore()
        def set_live_points(self,points,lifetime=300,clock=time.monotonic):
            self.live_points=list(points);self.live_lifetime=lifetime;self.live_clock=clock
            if self.isVisible() and any(0<=clock()-s['seen']<1.6 for s in points):self.live_animation.start()
            else:self.live_animation.stop()
            self.update()
        def animate_live(self):
            if not self.isVisible() or not any(0<=self.live_clock()-s['seen']<1.6 for s in self.live_points):self.live_animation.stop()
            self.update()
        def draw_live_points(self,p):
            now=self.live_clock();groups={}
            for spot in self.live_points:
                if spot.get('location') and now-spot['seen']<self.live_lifetime:groups.setdefault(spot['location'],[]).append(spot)
            p.save()
            for location,spots in groups.items():
                spots.sort(key=lambda s:s['seen'],reverse=True);spot=spots[0];age=max(0,now-spot['seen'])
                point=self.project(*location);color=QColor(band_color(spot['band']))
                color.setAlphaF(.35+.65*max(0,1-age/self.live_lifetime))
                # A small radio mast stays visible; only the signal waves brighten briefly.
                segments=[((0,-7),(0,5)),((-3,5),(0,-1)),((0,-1),(3,5)),((-4,5),(4,5))]
                for stroke,width in [(QColor('#ffffff'),3.6),(color,1.8)]:
                    stroke.setAlphaF(color.alphaF());pen=QPen(stroke,width);pen.setCapStyle(Qt.PenCapStyle.RoundCap);p.setPen(pen)
                    for a,b in segments:p.drawLine(point+QPointF(*a),point+QPointF(*b))
                head=point+QPointF(0,-9)
                p.setBrush(color);p.setPen(QPen(QColor('#ffffff'),.8));p.drawEllipse(head,2,2)
                signal=QColor(band_color(spot['band']))
                if age<1.6:
                    signal=signal.lighter(130);signal.setAlphaF(color.alphaF()*(1-.5*age/1.6))
                else:signal.setAlphaF(color.alphaF()*.4)
                p.setPen(QPen(signal,1.5));p.setBrush(Qt.BrushStyle.NoBrush)
                for radius in (5,8):
                    bounds=QRectF(head.x()-radius,head.y()-radius,2*radius,2*radius)
                    p.drawArc(bounds,135*16,90*16);p.drawArc(bounds,-45*16,90*16)
                lines=[]
                for s in spots[:20]:
                    seconds=max(0,math.ceil(self.live_lifetime-(now-s['seen'])))
                    text=f'LIVE · {s["call"]} · {s["band"]} · {s["mode"]} · {s["snr"]:+d} dB · {s["frequency"]/1e6:.6f} MHz'
                    if s.get('name'):text+=' · '+s['name']
                    text+=f'\nLast decoded {s["utc"]} UTC · {seconds}s remaining · '+s.get('location_source','')
                    if s.get('low_confidence'):text+=' · Low-confidence decode'
                    lines.append(text+'\n'+s['message'])
                self.hit.insert(0,(point,'\n\n'.join(lines)))
            p.restore()
        def paintEvent(self,event):
            if not hasattr(self,'center'): return
            p=QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.fillRect(self.rect(),QColor(self.colors['ocean']))
            origin=QPointF(self.width()/2,self.height()/2)-self.center
            if self.source.currentText()=='OpenStreetMap':
                n=2**self.level
                for x in range(max(0,math.floor(-origin.x()/256)),min(n,math.ceil((self.width()-origin.x())/256))):
                    for y in range(max(0,math.floor(-origin.y()/256)),min(n,math.ceil((self.height()-origin.y())/256))):
                        key=(self.level,x,y); point=origin+QPointF(x*256,y*256)
                        if key in self.tiles: p.drawPixmap(point,self.tiles[key])
                        else: self.request_tile(key)
            else:
                p.setPen(QPen(QColor(self.colors['coast']),.5));p.setBrush(QColor(self.colors['land']))
                for ring in self.rings: p.drawPolygon(QPolygonF([self.project(*xy[:2]) for xy in ring]))
            self.attribution.setVisible(self.source.currentText()=='OpenStreetMap')
            if self.grid_toggle.isChecked():
                p.setBrush(Qt.BrushStyle.NoBrush)
                for rect,label in self.visible_grid_cells():
                    p.setPen(QPen(QColor('#647580'),.7));p.drawRect(rect)
                    if rect.width()>40 and rect.height()>22:
                        box=QRectF(rect.center().x()-19,rect.center().y()-8,38,16)
                        p.fillRect(box,QColor(255,255,255,215));p.setPen(QColor('#233644'));p.drawText(box,Qt.AlignmentFlag.AlignCenter,label)
            self.hit=[]
            groups=self.marker_groups()
            for loc,by_band in groups.items():
                point=self.project(*loc);bands=sorted(by_band,key=band_sort_key)
                radius=7 if len(bands)>1 else 5
                circle=QRectF(point.x()-radius,point.y()-radius,2*radius,2*radius)
                p.setPen(QPen(QColor('#ffffff'),1.3))
                for i,band in enumerate(bands):
                    p.setBrush(QColor(band_color(band)))
                    if len(bands)==1:p.drawEllipse(circle)
                    else:
                        start=round(i*5760/len(bands));end=round((i+1)*5760/len(bands))
                        p.drawPie(circle,start,end-start)
                calls=[text for band in bands for text in by_band[band]]
                self.hit.append((point,'\n'.join(calls[:20])))
            self.draw_live_points(p)
            self.draw_band_legend(p,groups)
            if self.tile_error and self.source.currentText()=='OpenStreetMap':
                p.fillRect(QRectF(8,45,330,24),QColor('#ffffff'));p.setPen(QColor('#172b3a'))
                p.drawText(14,62,'Map unavailable · retry by panning, or select Offline')
    return DetailedMap
