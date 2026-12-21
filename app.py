import json
import socket
import threading
import time
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pyautogui
import qrcode
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap, QFont
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QMessageBox, QSlider, QFrame
)

APP_NAME = "iPad Touchpad"


def lan_ip():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("192.0.2.1", 80))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


PAGE = r"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<meta name="apple-mobile-web-app-capable" content="yes">
<title>iPad Touchpad</title>
<style>
:root{color-scheme:dark}*{box-sizing:border-box}
body{margin:0;background:#11131a;color:#f5f6fa;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;touch-action:none;user-select:none}
header{text-align:center;padding:18px 12px 10px}header b{font-size:20px}header p{margin:7px 0 0;color:#aeb4c3;font-size:13px}
#pad{height:calc(100dvh - 156px);min-height:300px;margin:10px 12px 12px;border:1px solid #51596d;border-radius:22px;background:linear-gradient(145deg,#252a37,#1a1e29);display:flex;align-items:center;justify-content:center;color:#aeb4c3;font-size:15px;touch-action:none;position:relative;overflow:hidden}
#pad.active{border-color:#9c8cff;background:linear-gradient(145deg,#29263c,#1a1e29)}
#hint{pointer-events:none;text-align:center;line-height:1.8}
footer{display:flex;gap:10px;padding:0 12px 14px}
button{flex:1;border:0;border-radius:13px;padding:15px 8px;background:#424a5e;color:white;font-size:15px;font-weight:600}
button:active{background:#7668c9}
</style></head><body>
<header><b>PC 터치패드</b><p>손가락 또는 Apple Pencil로 조작하세요</p></header>
<div id="pad"><div id="hint">한 손가락 / Pencil: 마우스 이동<br>탭: 왼쪽 클릭 · 두 손가락 탭: 오른쪽 클릭<br>두 손가락으로 밀기: 스크롤</div></div>
<footer><button id="left">왼쪽 클릭</button><button id="right">오른쪽 클릭</button></footer>
<script>
const token=location.pathname.split('/').pop(), pad=document.getElementById('pad');
const active=new Map(); let last=null, moved=false, dragging=false, twoMoved=false, twoStart=null;
let lastSingleTap=0;
function send(data){fetch('/event/'+token,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data),keepalive:true}).catch(()=>{});}
pad.addEventListener('pointerdown',e=>{
  e.preventDefault();pad.setPointerCapture(e.pointerId);
  active.set(e.pointerId,{x:e.clientX,y:e.clientY,type:e.pointerType});
  if(active.size===1){last={x:e.clientX,y:e.clientY};moved=false;dragging=false;}
  else if(active.size===2){multiGesture=true;twoMoved=false;twoStart={y:[...active.values()].reduce((a,p)=>a+p.y,0)/2};if(dragging){send({type:'up'});dragging=false;}}
  pad.classList.add('active');
});
pad.addEventListener('pointermove',e=>{
  if(!active.has(e.pointerId))return;
  const prev=active.get(e.pointerId), dx=e.clientX-prev.x, dy=e.clientY-prev.y;
  active.set(e.pointerId,{x:e.clientX,y:e.clientY,type:e.pointerType});
  if(active.size>=2){
    twoMoved=twoMoved||Math.abs(dy)>2||Math.abs(dx)>2;
    if(twoStart){const avg=[...active.values()].reduce((a,p)=>a+p.y,0)/active.size;const delta=twoStart.y-avg;if(Math.abs(delta)>1){scrollRemainder+=delta;const steps=Math.trunc(scrollRemainder/18);if(steps!==0){send({type:'scroll',dy:steps*18});scrollRemainder-=steps*18;}twoStart.y=avg;}}
    return;
  }
  if(!last)return;
  if(Math.abs(dx)+Math.abs(dy)>1){
    moved=true;
    if(!dragging){send({type:'down'});dragging=true;}
    send({type:'move',dx,dy});
  }
  last={x:e.clientX,y:e.clientY};
});
pad.addEventListener('pointerup',e=>{
  active.delete(e.pointerId);
  if(active.size===0){
    if(multiGesture){if(!twoMoved)send({type:'click',button:'right',clicks:1});}
    else if(dragging)send({type:'up'});
    else if(!moved){const now=Date.now();send({type:'click',button:'left',clicks:now-lastSingleTap<320?2:1});lastSingleTap=now;}
    last=null;dragging=false;twoStart=null;multiGesture=false;twoMoved=false;scrollRemainder=0;
    pad.classList.remove('active');
  }else if(multiGesture){twoMoved=twoMoved||false;last=null;}
});
pad.addEventListener('pointercancel',()=>{active.clear();last=null;dragging=false;twoStart=null;send({type:'up'});pad.classList.remove('active');});
document.getElementById('left').onclick=()=>send({type:'click',button:'left'});
document.getElementById('right').onclick=()=>send({type:'click',button:'right'});
</script></body></html>"""


class TouchpadServer:
    def __init__(self, sensitivity=1.7):
        self.token = secrets.token_urlsafe(24)
        self.sensitivity = sensitivity
        self.httpd = None
        self.thread = None

    def start(self):
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def reply(self, code=200, body=b"ok", content_type="text/plain"):
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path != "/" + owner.token:
                    self.send_error(404)
                    return
                self.reply(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")

            def do_POST(self):
                if self.path != "/event/" + owner.token:
                    self.send_error(404)
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if length < 1 or length > 4096:
                        self.send_error(413)
                        return
                    data = json.loads(self.rfile.read(length).decode("utf-8"))
                    kind = data.get("type")
                    if kind == "move":
                        dx = max(-250, min(250, float(data.get("dx", 0))))
                        dy = max(-250, min(250, float(data.get("dy", 0))))
                        pyautogui.moveRel(dx * owner.sensitivity, dy * owner.sensitivity, duration=0)
                    elif kind == "down":
                        pyautogui.mouseDown(button="left")
                    elif kind == "up":
                        pyautogui.mouseUp(button="left")
                    elif kind == "scroll":
                        dy = max(-100, min(100, float(data.get("dy", 0))))
                        pyautogui.scroll(int(-dy / 12))
                    elif kind == "click":
                        button = data.get("button", "left")
                        if button not in ("left", "right", "middle"):
                            button = "left"
                        clicks = 2 if data.get("clicks") == 2 else 1
                        pyautogui.click(button=button, clicks=clicks, interval=0.08)
                    self.reply()
                except Exception:
                    self.reply(400, b"invalid request")

        self.httpd = ThreadingHTTPServer(("0.0.0.0", 8765), Handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return "http://%s:8765/%s" % (lan_ip(), self.token)

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(520, 700)
        self.server = TouchpadServer()
        self.url = self.server.start()
        self.setStyleSheet("""
            QMainWindow,QWidget{background:#171922;color:#f3f4f8}
            QLabel#title{font-size:27px;font-weight:700;color:#c5baff}
            QLabel#muted{color:#aeb3c2}
            QPushButton{background:#4b426f;border:0;border-radius:10px;padding:11px 18px;font-size:14px}
            QPushButton:hover{background:#62558f}
            QSlider::groove:horizontal{height:6px;background:#414454;border-radius:3px}
            QSlider::handle:horizontal{background:#b8aaff;width:16px;margin:-5px 0;border-radius:8px}
            QFrame#panel{background:#20232e;border-radius:16px}
        """)
        root=QWidget(); self.setCentralWidget(root); layout=QVBoxLayout(root)
        layout.setContentsMargins(26,24,26,22); layout.setSpacing(14)
        title=QLabel("iPad Touchpad"); title.setObjectName("title"); layout.addWidget(title)
        subtitle=QLabel("아이패드를 Windows PC의 무선 터치패드로 사용합니다.")
        subtitle.setObjectName("muted"); layout.addWidget(subtitle)
        panel=QFrame(); panel.setObjectName("panel"); panel_layout=QVBoxLayout(panel)
        self.qr_label=QLabel(); self.qr_label.setAlignment(Qt.AlignCenter); panel_layout.addWidget(self.qr_label)
        self.make_qr()
        self.url_label=QLabel(self.url); self.url_label.setAlignment(Qt.AlignCenter)
        self.url_label.setWordWrap(True); self.url_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        panel_layout.addWidget(self.url_label)
        layout.addWidget(panel,1)
        self.status=QLabel("● 연결 대기 중 — 아이패드에서 QR 코드를 스캔하세요")
        self.status.setObjectName("muted"); self.status.setAlignment(Qt.AlignCenter); layout.addWidget(self.status)
        row=QHBoxLayout()
        self.copy_btn=QPushButton("주소 복사"); self.copy_btn.clicked.connect(self.copy_url); row.addWidget(self.copy_btn)
        self.refresh_btn=QPushButton("QR 새로 만들기"); self.refresh_btn.clicked.connect(self.refresh_connection); row.addWidget(self.refresh_btn)
        layout.addLayout(row)
        layout.addWidget(QLabel("마우스 감도"))
        self.sensitivity=QSlider(Qt.Horizontal); self.sensitivity.setRange(5,40); self.sensitivity.setValue(17)
        self.sensitivity.valueChanged.connect(self.change_sensitivity); layout.addWidget(self.sensitivity)
        note=QLabel("연결 방법: PC와 iPad를 같은 Wi-Fi에 연결하고, iPad 카메라로 QR을 스캔하세요. USB-C 케이블은 충전용으로 꽂아두면 됩니다. 처음 연결할 때 Windows 방화벽 허용 창이 나오면 개인 네트워크 접근을 허용하세요.")
        note.setWordWrap(True); note.setObjectName("muted"); layout.addWidget(note)
        QTimer.singleShot(1500, self.show_firewall_hint)

    def make_qr(self):
        qr=qrcode.QRCode(box_size=8,border=3)
        qr.add_data(self.url); qr.make(fit=True)
        image=qr.make_image(fill_color="black",back_color="white").convert("RGB")
        raw=image.tobytes("raw","RGB")
        qimage=QImage(raw,image.width,image.height,image.width*3,QImage.Format_RGB888).copy()
        self.qr_label.setPixmap(QPixmap.fromImage(qimage).scaled(270,270,Qt.KeepAspectRatio,Qt.SmoothTransformation))

    def copy_url(self):
        QApplication.clipboard().setText(self.url)
        self.status.setText("주소를 복사했습니다.")

    def change_sensitivity(self,value):
        self.server.sensitivity=value/10

    def refresh_connection(self):
        self.server.stop()
        self.server=TouchpadServer(self.sensitivity.value()/10)
        self.url=self.server.start()
        self.url_label.setText(self.url)
        self.make_qr()
        self.status.setText("새 연결 주소가 생성되었습니다.")

    def show_firewall_hint(self):
        self.status.setText("● 실행 중 — 아이패드에서 QR 코드를 스캔하세요")

    def closeEvent(self,event):
        self.server.stop()
        super().closeEvent(event)


def main():
    pyautogui.FAILSAFE = True
    app=QApplication([])
    app.setFont(QFont("Segoe UI",10))
    window=MainWindow()
    window.show()
    app.exec()


if __name__=="__main__":
    main()
