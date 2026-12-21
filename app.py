import json, os, sys, subprocess, tempfile, urllib.request, urllib.parse, webbrowser
from dataclasses import dataclass, asdict
from pathlib import Path
import imageio_ffmpeg
from PySide6.QtCore import Qt, QUrl, QSettings, QTimer
from updater import APP_VERSION, ReleaseChecker, UpdateDownloader, launch_replacement
from PySide6.QtGui import QAction
from PySide6.QtWidgets import *
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
from PySide6.QtMultimediaWidgets import QVideoWidget

@dataclass
class Clip:
    path: str
    name: str
    speed: float = 1.0
    brightness: float = 0.0

class Editor(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Gemini Video Studio")
        self.resize(1360, 820)
        self.settings = QSettings("OpenAI", "GeminiVideoStudio")
        self.key = os.getenv("JEMINI_API") or os.getenv("GEMINI_API_KEY") or self.settings.value("api_key", "")
        self.ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        self.clips, self.plan = [], []
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.build_ui()
        self.update_checker = None
        self.update_downloader = None
        self.update_progress = None
        if getattr(sys, "frozen", False):
            QTimer.singleShot(2500, lambda: self.check_for_updates(silent=True))

    def build_ui(self):
        self.setStyleSheet("QWidget,QMainWindow{background:#17191f;color:#eee} QPushButton{background:#343a49;padding:8px;border-radius:5px} QListWidget,QTextEdit,QLineEdit{background:#101319;padding:6px}")
        root=QWidget(); layout=QVBoxLayout(root); top=QHBoxLayout()
        title=QLabel("GEMINI VIDEO STUDIO"); title.setStyleSheet("color:#a99cff;font-size:20px;font-weight:bold")
        top.addWidget(title); top.addStretch()
        version_label = QLabel("버전 " + APP_VERSION)
        version_label.setStyleSheet("color:#999;font-size:11px")
        top.addWidget(version_label)
        update_button = QPushButton("업데이트 확인")
        update_button.clicked.connect(self.check_for_updates)
        top.addWidget(update_button)
        for label,fn in [("프로젝트 저장",self.save_project),("프로젝트 열기",self.load_project),("MP4 내보내기",self.export_video)]:
            b=QPushButton(label); b.clicked.connect(fn); top.addWidget(b)
        layout.addLayout(top); split=QSplitter(Qt.Horizontal)
        left=QWidget(); ll=QVBoxLayout(left)
        add=QPushButton("미디어 가져오기"); add.clicked.connect(self.add_media); ll.addWidget(add)
        self.media=QListWidget(); self.media.itemDoubleClicked.connect(self.preview); ll.addWidget(self.media)
        music=QPushButton("YouTube 음악 검색"); music.clicked.connect(self.search_music); ll.addWidget(music); split.addWidget(left)
        center=QWidget(); cc=QVBoxLayout(center)
        self.video=QVideoWidget(); self.video.setMinimumSize(480,300); self.player.setVideoOutput(self.video); cc.addWidget(self.video,5)
        bar=QHBoxLayout(); play=QPushButton("재생 / 일시정지"); play.clicked.connect(self.toggle_play); bar.addWidget(play)
        self.time=QLabel("00:00"); bar.addWidget(self.time); self.seek=QSlider(Qt.Horizontal)
        self.seek.sliderMoved.connect(self.player.setPosition); self.player.positionChanged.connect(self.update_position)
        self.player.durationChanged.connect(lambda d:self.seek.setRange(0,d)); bar.addWidget(self.seek); cc.addLayout(bar)
        cc.addWidget(QLabel("타임라인")); self.timeline=QListWidget(); self.timeline.currentRowChanged.connect(self.select_clip); cc.addWidget(self.timeline,2)
        row=QHBoxLayout()
        for label,fn in [("삭제",self.delete_clip),("위로",lambda:self.move_clip(-1)),("아래로",lambda:self.move_clip(1))]:
            b=QPushButton(label); b.clicked.connect(fn); row.addWidget(b)
        cc.addLayout(row); split.addWidget(center)
        right=QWidget(); rr=QVBoxLayout(right); rr.addWidget(QLabel("클립 설정")); form=QFormLayout()
        self.speed=QDoubleSpinBox(); self.speed.setRange(.25,4); self.speed.setValue(1); self.speed.valueChanged.connect(self.update_clip)
        self.brightness=QDoubleSpinBox(); self.brightness.setRange(-1,1); self.brightness.setSingleStep(.05); self.brightness.valueChanged.connect(self.update_clip)
        form.addRow("속도",self.speed); form.addRow("밝기",self.brightness); rr.addLayout(form)
        self.info=QLabel("클립을 선택하세요"); self.info.setWordWrap(True); rr.addWidget(self.info); rr.addStretch()
        split.addWidget(right); split.setSizes([220,900,240]); layout.addWidget(split); self.setCentralWidget(root)
        self.dock=QDockWidget("Gemini AI 편집",self); ai=QWidget(); av=QVBoxLayout(ai)
        self.chat=QTextEdit(); self.chat.setReadOnly(True); av.addWidget(self.chat,1)
        self.prompt=QLineEdit(); self.prompt.setPlaceholderText("예: 첫 클립을 1.5배속으로"); av.addWidget(self.prompt)
        buttons=QHBoxLayout()
        for label,fn in [("계획 만들기",self.ask_ai),("계획 적용",self.apply_plan),("API 키",self.set_key)]:
            b=QPushButton(label); b.clicked.connect(fn); buttons.addWidget(b)
        av.addLayout(buttons); self.dock.setWidget(ai); self.addDockWidget(Qt.RightDockWidgetArea,self.dock); self.dock.hide()
        action=QAction("Gemini 패널 열기/닫기",self); action.triggered.connect(lambda:self.dock.setVisible(not self.dock.isVisible())); self.menuBar().addAction(action)

    def check_for_updates(self, checked=False, silent=False):
        if not getattr(sys, "frozen", False):
            if not silent:
                QMessageBox.information(self, "업데이트", "자동 업데이트는 설치된 Windows 앱에서 사용할 수 있습니다.")
            return
        if self.update_checker and self.update_checker.isRunning():
            return
        self._silent_update_check = silent
        self.update_checker = ReleaseChecker(APP_VERSION, self)
        self.update_checker.completed_check.connect(self.on_update_check_complete)
        self.update_checker.failed.connect(self.on_update_check_failed)
        self.update_checker.start()

    def on_update_check_complete(self, result):
        silent = getattr(self, "_silent_update_check", False)
        if not result.get("update"):
            if not silent:
                QMessageBox.information(self, "업데이트", "현재 최신 버전입니다.")
            return
        version = result.get("version", "새 버전")
        answer = QMessageBox.question(
            self,
            "업데이트 발견",
            "새 버전 %s이(가) 있습니다. 지금 다운로드하고 업데이트할까요?\\n\\n현재 버전: %s" % (version, APP_VERSION),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        if answer == QMessageBox.Yes:
            self.start_update_download(result["download_url"])

    def on_update_check_failed(self, message):
        if not getattr(self, "_silent_update_check", False):
            QMessageBox.warning(self, "업데이트 확인 실패", message)

    def start_update_download(self, download_url):
        self.update_progress = QProgressDialog("업데이트 파일 다운로드 중...", "", 0, 100, self)
        self.update_progress.setWindowTitle("Gemini Video Studio 업데이트")
        self.update_progress.setCancelButton(None)
        self.update_progress.setWindowModality(Qt.WindowModal)
        self.update_progress.setValue(0)
        self.update_downloader = UpdateDownloader(download_url, self)
        self.update_downloader.progress.connect(self.update_progress.setValue)
        self.update_downloader.ready.connect(self.on_update_download_ready)
        self.update_downloader.failed.connect(self.on_update_download_failed)
        self.update_downloader.start()

    def on_update_download_ready(self, stage_dir, work_dir):
        if self.update_progress:
            self.update_progress.close()
        try:
            if not getattr(sys, "frozen", False):
                raise RuntimeError("설치된 앱에서만 업데이트를 적용할 수 있습니다.")
            install_dir = Path(sys.executable).resolve().parent
            launch_replacement(stage_dir, work_dir, install_dir, os.getpid())
            QMessageBox.information(
                self,
                "업데이트 준비 완료",
                "앱을 종료하면 업데이트가 적용되고 새 버전이 자동으로 실행됩니다.",
            )
            QApplication.quit()
        except Exception as exc:
            QMessageBox.critical(self, "업데이트 적용 실패", str(exc))

    def on_update_download_failed(self, message):
        if self.update_progress:
            self.update_progress.close()
        QMessageBox.critical(self, "업데이트 다운로드 실패", message)

    def add_media(self):
        paths,_=QFileDialog.getOpenFileNames(self,"미디어 가져오기","","Media (*.mp4 *.mov *.mkv *.avi *.webm *.mp3 *.wav *.m4a)")
        for p in paths:
            c=Clip(p,Path(p).name); self.clips.append(c); self.media.addItem(c.name); self.timeline.addItem(c.name)
        if self.clips and self.timeline.currentRow()<0:self.timeline.setCurrentRow(0)

    def preview(self,item):
        i=self.media.row(item)
        if 0<=i<len(self.clips):
            self.timeline.setCurrentRow(i); self.player.setSource(QUrl.fromLocalFile(self.clips[i].path)); self.player.play()

    def toggle_play(self):
        if self.player.playbackState()==QMediaPlayer.PlayingState:self.player.pause()
        else:self.player.play()

    def update_position(self,p):
        self.seek.blockSignals(True); self.seek.setValue(p); self.seek.blockSignals(False)
        self.time.setText("%02d:%02d"%(p//60000,(p//1000)%60))

    def select_clip(self,i):
        if not 0<=i<len(self.clips):return
        self.index=i; c=self.clips[i]
        self.speed.blockSignals(True); self.speed.setValue(c.speed); self.speed.blockSignals(False)
        self.brightness.blockSignals(True); self.brightness.setValue(c.brightness); self.brightness.blockSignals(False); self.info.setText(c.path)

    def update_clip(self):
        i=getattr(self,"index",-1)
        if 0<=i<len(self.clips):
            self.clips[i].speed=self.speed.value(); self.clips[i].brightness=self.brightness.value(); self.refresh()

    def refresh(self):
        i=getattr(self,"index",0); self.timeline.blockSignals(True); self.timeline.clear()
        for c in self.clips:self.timeline.addItem("%s | %.2fx | 밝기 %.2f"%(c.name,c.speed,c.brightness))
        self.timeline.blockSignals(False)
        if self.clips:self.timeline.setCurrentRow(max(0,min(i,len(self.clips)-1)))

    def delete_clip(self):
        i=getattr(self,"index",-1)
        if 0<=i<len(self.clips):self.clips.pop(i); self.refresh()

    def move_clip(self,d):
        i=getattr(self,"index",-1); j=i+d
        if 0<=i<len(self.clips) and 0<=j<len(self.clips):self.clips[i],self.clips[j]=self.clips[j],self.clips[i]; self.refresh()

    def search_music(self):
        q,ok=QInputDialog.getText(self,"YouTube 음악 검색","검색어:")
        if ok and q.strip():webbrowser.open("https://www.youtube.com/results?search_query="+urllib.parse.quote(q.strip()))

    def set_key(self):
        key,ok=QInputDialog.getText(self,"Gemini API 키","API 키:",QLineEdit.Password,self.key)
        if ok:self.key=key.strip(); self.settings.setValue("api_key",self.key)

    def ask_ai(self):
        prompt=self.prompt.text().strip()
        if not prompt:return
        if not self.key:self.set_key()
        if not self.key:QMessageBox.warning(self,"API 키","Gemini API 키를 설정하세요."); return
        context=[{"name":c.name,"speed":c.speed,"brightness":c.brightness} for c in self.clips]
        instruction=('Return only a JSON array. Allowed: {"type":"set_speed","clip":0,"value":1.5}, '
        '{"type":"set_brightness","clip":0,"value":0.1}, {"type":"delete_clip","clip":0}. '
        "Indexes start at zero. Unsupported requests return []. User: "+prompt+" Project: "+json.dumps(context,ensure_ascii=False))
        body={"contents":[{"parts":[{"text":instruction}]}],"generationConfig":{"temperature":0.2}}
        self.chat.append("요청: "+prompt+"\\n계획 생성 중...")
        try:
            url="https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key="+urllib.parse.quote(self.key,safe="")
            req=urllib.request.Request(url,data=json.dumps(body).encode("utf-8"),headers={"Content-Type":"application/json"})
            with urllib.request.urlopen(req,timeout=60) as response:data=json.loads(response.read().decode("utf-8"))
            answer=data["candidates"][0]["content"]["parts"][0]["text"].strip()
            answer=answer.replace(chr(96)*3+"json","").replace(chr(96)*3,"").strip()
            self.plan=json.loads(answer)
            if not isinstance(self.plan,list):raise ValueError("계획 형식 오류")
            self.chat.append("계획 미리보기:\\n"+json.dumps(self.plan,ensure_ascii=False,indent=2))
        except Exception as e:self.chat.append("Gemini 오류: "+str(e))

    def apply_plan(self):
        changed=0
        for op in self.plan:
            try:
                i=int(op["clip"])
                if not 0<=i<len(self.clips):continue
                if op["type"]=="set_speed":self.clips[i].speed=max(.25,min(4,float(op["value"])))
                elif op["type"]=="set_brightness":self.clips[i].brightness=max(-1,min(1,float(op["value"])))
                elif op["type"]=="delete_clip":self.clips[i]=None
                else:continue
                changed+=1
            except Exception:continue
        self.clips=[c for c in self.clips if c is not None]; self.plan=[]; self.refresh()
        self.chat.append("적용 완료: %d개 작업"%changed)

    def save_project(self):
        p,_=QFileDialog.getSaveFileName(self,"프로젝트 저장","project.gvs","Project (*.gvs)")
        if p:Path(p).write_text(json.dumps([asdict(c) for c in self.clips],ensure_ascii=False,indent=2),encoding="utf-8")

    def load_project(self):
        p,_=QFileDialog.getOpenFileName(self,"프로젝트 열기","","Project (*.gvs)")
        if p:
            try:
                self.clips=[Clip(**x) for x in json.loads(Path(p).read_text(encoding="utf-8"))]
                self.media.clear()
                for c in self.clips:self.media.addItem(c.name)
                self.refresh()
            except Exception as e:QMessageBox.critical(self,"열기 실패",str(e))

    def export_video(self):
        if not self.clips:QMessageBox.warning(self,"내보내기","미디어를 먼저 추가하세요."); return
        output,_=QFileDialog.getSaveFileName(self,"MP4 내보내기","output.mp4","MP4 (*.mp4)")
        if not output:return
        temp=tempfile.TemporaryDirectory()
        try:
            parts=[]
            for i,c in enumerate(self.clips):
                target=str(Path(temp.name)/("part%d.mp4"%i)); cmd=[self.ffmpeg,"-y","-i",c.path]; filters=[]
                if c.speed!=1:filters.append("setpts=PTS/%.3f"%c.speed)
                if c.brightness!=0:filters.append("eq=brightness=%.3f"%c.brightness)
                if filters:cmd+=["-vf",",".join(filters)]
                cmd+=["-an","-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p",target]
                result=subprocess.run(cmd,capture_output=True,text=True)
                if result.returncode:raise RuntimeError(result.stderr[-1200:])
                parts.append(target)
            listing=Path(temp.name)/"concat.txt"
            listing.write_text("".join("file '%s'\\n"%p.replace("\\\\","/") for p in parts),encoding="utf-8")
            result=subprocess.run([self.ffmpeg,"-y","-f","concat","-safe","0","-i",str(listing),"-c","copy",output],capture_output=True,text=True)
            if result.returncode:raise RuntimeError(result.stderr[-1200:])
            QMessageBox.information(self,"완료","MP4 저장 완료:\\n"+output)
        except Exception as e:QMessageBox.critical(self,"내보내기 실패",str(e))
        finally:temp.cleanup()

def main():
    app=QApplication(sys.argv); window=Editor(); window.show(); sys.exit(app.exec())

if __name__=="__main__":main()
