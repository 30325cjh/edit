import json
import secrets
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap, QImage
from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel, QPushButton, QMessageBox

PAGE = """<!doctype html><html><head><meta name=viewport content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>PC 터치패드</title><style>
*{box-sizing:border-box}body{margin:0;background:#17191f;color:#fff;font:16px sans-serif;touch-action:none}
#pad{height:82vh;margin:12px;border:2px solid #777;border-radius:18px;background:#252a35;display:flex;align-items:center;justify-content:center;user-select:none}
#bar{display:flex;gap:10px;padding:0 12px}button{flex:1;padding:16px;border:0;border-radius:12px;background:#555d70;color:white;font-size:17px}
small{display:block;text-align:center;color:#bbb;padding:10px}
</style></head><body><small>손가락 또는 Apple Pencil로 움직이세요 · 탭: 클릭 · 두 번 탭: 더블 클릭</small>
<div id=pad>터치패드 영역</div><div id=bar><button id=left>왼쪽 클릭</button><button id=right>오른쪽 클릭</button></div>
<script>
const token=location.pathname.split('/').pop();let last=null, moved=false, lastTap=0;
async function send(o){try{await fetch('/event/'+token,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(o)})}catch(e){}}
const pad=document.getElementById('pad');
pad.addEventListener('pointerdown',e=>{pad.setPointerCapture(e.pointerId);last={x:e.clientX,y:e.clientY};moved=false});
pad.addEventListener('pointermove',e=>{if(!last)return;let dx=e.clientX-last.x,dy=e.clientY-last.y;if(Math.abs(dx)+Math.abs(dy)>1){moved=true;send({type:'move',dx,dy})}last={x:e.clientX,y:e.clientY}});
pad.addEventListener('pointerup',e=>{last=null;if(!moved){let now=Date.now();send({type:'click',button:'left',clicks:now-lastTap<320?2:1});lastTap=now}});
document.getElementById('left').onclick=()=>send({type:'click',button:'left'});
document.getElementById('right').onclick=()=>send({type:'click',button:'right'});
</script></body></html>"""


class TouchpadServer:
    def __init__(self):
        self.token = secrets.token_urlsafe(18)
        self.httpd = None
        self.thread = None

    def start(self):
        owner = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_GET(self):
                if self.path != "/" + owner.token:
                    self.send_error(404); return
                data = PAGE.encode()
                self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
            def do_POST(self):
                if self.path != "/event/" + owner.token:
                    self.send_error(404); return
                try:
                    length = min(int(self.headers.get("Content-Length", "0")), 4096)
                    payload = json.loads(self.rfile.read(length).decode("utf-8"))
                    import pyautogui
                    kind = payload.get("type")
                    if kind == "move":
                        dx = max(-300, min(300, float(payload.get("dx", 0))))
                        dy = max(-300, min(300, float(payload.get("dy", 0))))
                        pyautogui.moveRel(dx * 1.7, dy * 1.7, duration=0)
                    elif kind == "click":
                        button = payload.get("button", "left")
                        if button not in ("left", "right"): button = "left"
                        clicks = 2 if payload.get("clicks") == 2 else 1
                        pyautogui.click(button=button, clicks=clicks, interval=0.08)
                    data = b"ok"
                    self.send_response(200); self.send_header("Content-Length", str(len(data)))
                    self.end_headers(); self.wfile.write(data)
                except Exception:
                    self.send_error(400)
        self.httpd = ThreadingHTTPServer(("0.0.0.0", 8765), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self.url()

    def url(self):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
        except Exception:
            ip = "127.0.0.1"
        return "http://%s:8765/%s" % (ip, self.token)

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None


class IPadTouchpadDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("아이패드 터치패드 연결")
        self.resize(390, 520)
        self.server = TouchpadServer()
        url = self.server.start()
        layout = QVBoxLayout(self)
        title = QLabel("아이패드 카메라로 QR 코드를 스캔하거나 Safari에서 주소를 여세요.")
        title.setWordWrap(True)
        layout.addWidget(title)
        self.qr = QLabel("QR 코드 생성 중...")
        self.qr.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.qr, 1)
        self.url_label = QLabel(url)
        self.url_label.setWordWrap(True)
        self.url_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.url_label)
        self.qr.setPixmap(self.make_qr(url))
        note = QLabel("Apple Pencil과 손가락 입력을 지원합니다. PC와 iPad가 같은 네트워크에 연결되어 있어야 합니다. USB-C 유선 테더링은 iPadOS와 PC 네트워크 설정에 따라 연결이 제한될 수 있습니다.")
        note.setWordWrap(True)
        layout.addWidget(note)
        close = QPushButton("연결 종료")
        close.clicked.connect(self.close)
        layout.addWidget(close)

    def make_qr(self, url):
        import qrcode
        image = qrcode.make(url).convert("RGB")
        data = image.tobytes("raw", "RGB")
        qimage = QImage(data, image.width, image.height, image.width * 3, QImage.Format_RGB888).copy()
        return QPixmap.fromImage(qimage).scaled(260, 260, Qt.KeepAspectRatio, Qt.SmoothTransformation)

    def closeEvent(self, event):
        self.server.stop()
        super().closeEvent(event)
