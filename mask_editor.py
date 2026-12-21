import subprocess
from pathlib import Path

from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QImage, QPainter, QPen, QColor, QPixmap
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QSlider,
    QComboBox, QMessageBox, QScrollArea, QWidget, QFileDialog
)


class MaskCanvas(QWidget):
    def __init__(self, image, parent=None):
        super().__init__(parent)
        self.image = image
        self.mask = QImage(image.size(), QImage.Format_Grayscale8)
        self.mask.fill(0)
        self.tool = "원형"
        self.brush_size = max(12, min(80, image.width() // 18))
        self.drawing = False
        self.last = None
        self.setFixedSize(image.size())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.drawImage(0, 0, self.image)
        overlay = QImage(self.mask.size(), QImage.Format_ARGB32)
        overlay.fill(Qt.transparent)
        op = QPainter(overlay)
        op.setCompositionMode(QPainter.CompositionMode_Source)
        for y in range(self.mask.height()):
            for x in range(self.mask.width()):
                if self.mask.pixelColor(x, y).red() > 0:
                    overlay.setPixelColor(x, y, QColor(40, 220, 130, 105))
        op.end()
        painter.drawImage(0, 0, overlay)

    def stamp(self, point):
        p = QPainter(self.mask)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255))
        size = self.brush_size
        rect_x, rect_y = point.x() - size // 2, point.y() - size // 2
        if self.tool == "사각형":
            p.drawRect(rect_x, rect_y, size, size)
        elif self.tool == "직선":
            p.setPen(QPen(QColor(255, 255, 255), size, Qt.SolidLine, Qt.RoundCap))
            if self.last is not None:
                p.drawLine(self.last, point)
            else:
                p.drawPoint(point)
        else:
            p.drawEllipse(rect_x, rect_y, size, size)
        p.end()
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.drawing = True
            self.last = event.position().toPoint()
            self.stamp(self.last)

    def mouseMoveEvent(self, event):
        if self.drawing and event.buttons() & Qt.LeftButton:
            point = event.position().toPoint()
            if self.tool == "직선":
                self.stamp(point)
            else:
                self.stamp(point)
            self.last = point

    def mouseReleaseEvent(self, event):
        self.drawing = False
        self.last = None


class MaskEditor(QDialog):
    def __init__(self, video_path, output_path, ffmpeg, parent=None):
        super().__init__(parent)
        self.setWindowTitle("마스크 편집 - 칠한 영역만 남기기")
        self.resize(1000, 760)
        self.output_path = output_path
        self.ffmpeg = ffmpeg
        self.canvas = None
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.tool = QComboBox()
        self.tool.addItems(["원형", "사각형", "직선"])
        self.tool.currentTextChanged.connect(self.set_tool)
        controls.addWidget(QLabel("브러시"))
        controls.addWidget(self.tool)
        self.size = QSlider(Qt.Horizontal)
        self.size.setRange(2, 240)
        self.size.setValue(36)
        self.size.valueChanged.connect(self.set_size)
        controls.addWidget(QLabel("크기"))
        controls.addWidget(self.size, 1)
        clear = QPushButton("전체 지우기")
        clear.clicked.connect(self.clear_mask)
        controls.addWidget(clear)
        layout.addLayout(controls)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        layout.addWidget(self.scroll, 1)
        actions = QHBoxLayout()
        save = QPushButton("마스크 저장")
        save.clicked.connect(self.save_mask)
        cancel = QPushButton("취소")
        cancel.clicked.connect(self.reject)
        actions.addStretch()
        actions.addWidget(cancel)
        actions.addWidget(save)
        layout.addLayout(actions)
        frame = self.extract_frame(video_path)
        if frame.isNull():
            QMessageBox.critical(self, "프레임 오류", "영상 미리보기 프레임을 불러오지 못했습니다.")
            self.reject()
            return
        self.canvas = MaskCanvas(frame)
        self.canvas.brush_size = self.size.value()
        self.scroll.setWidget(self.canvas)

    def extract_frame(self, path):
        cmd = [self.ffmpeg, "-y", "-ss", "0.5", "-i", path, "-frames:v", "1", "-f", "image2", "-vcodec", "png", "pipe:1"]
        try:
            result = subprocess.run(cmd, capture_output=True, timeout=30)
            image = QImage()
            image.loadFromData(result.stdout)
            return image
        except Exception:
            return QImage()

    def set_tool(self, value):
        if self.canvas:
            self.canvas.tool = value

    def set_size(self, value):
        if self.canvas:
            self.canvas.brush_size = value

    def clear_mask(self):
        if self.canvas:
            self.canvas.mask.fill(0)
            self.canvas.update()

    def save_mask(self):
        if not self.canvas or self.canvas.mask.isNull():
            return
        if not self.canvas.mask.save(self.output_path, "PNG"):
            QMessageBox.critical(self, "저장 실패", "마스크 파일을 저장하지 못했습니다.")
            return
        self.accept()
