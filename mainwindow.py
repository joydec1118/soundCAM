# mainwindow.py
from PyQt5.QtCore import Qt, pyqtSignal, pyqtSlot, QThread
from PyQt5.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QGridLayout,
    QPushButton, QLabel, QLineEdit, QTextEdit, QSpacerItem, QSizePolicy
)
from PyQt5.QtGui import QPixmap
from network_manager import NetworkManager  # 先確保同資料夾有 network_manager.py

class MainWindow(QMainWindow):
    # 往 NetworkManager 發送的控制訊號（跨執行緒）
    scanNetwork_Signal = pyqtSignal()
    connectToSoundCam_Signal = pyqtSignal()
    setupSoundCam_Signal = pyqtSignal()
    startMeasuring_Signal = pyqtSignal()
    stopMeasuring_Signal = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("SoundCam Sample (PyQt)")
        self.resize(900, 640)

        # -------- 左側控制區 --------
        left = QVBoxLayout()
        left.setContentsMargins(0, -1, -1, -1)

        self.scanNetworkButton = QPushButton("scan network")
        self.connectButton = QPushButton("connect")
        self.setupButton = QPushButton("setup")
        self.startButton = QPushButton("start")
        self.stopButton = QPushButton("stop")
        self.refreshButton = QPushButton("refresh screens")

        for b in (self.scanNetworkButton, self.connectButton, self.setupButton,
                  self.startButton, self.stopButton, self.refreshButton):
            b.setMinimumSize(100, 40)
        self.connectButton.setEnabled(False)
        self.setupButton.setEnabled(False)
        self.startButton.setEnabled(False)
        self.stopButton.setEnabled(False)
        self.refreshButton.setEnabled(False)

        left.addWidget(self.scanNetworkButton)
        left.addWidget(self.connectButton)
        left.addWidget(self.setupButton)
        left.addWidget(self.startButton)
        left.addWidget(self.stopButton)
        left.addWidget(self.refreshButton)

        left.addItem(QSpacerItem(20, 40, QSizePolicy.Minimum, QSizePolicy.Expanding))

        self.counter_label = QLabel("Counter")
        left.addWidget(self.counter_label)

        self.video_label = QLabel("Video:")
        left.addWidget(self.video_label)
        self.video_lineEdit = QLineEdit(); self._setupSmallRO(self.video_lineEdit); left.addWidget(self.video_lineEdit)

        self.acousticVideo_label = QLabel("AcousticVideo:")
        left.addWidget(self.acousticVideo_label)
        self.acousticVideo_lineEdit = QLineEdit(); self._setupSmallRO(self.acousticVideo_lineEdit); left.addWidget(self.acousticVideo_lineEdit)

        self.spectrum_label = QLabel("Spectrum:")
        left.addWidget(self.spectrum_label)
        self.spectrum_lineEdit = QLineEdit(); self._setupSmallRO(self.spectrum_lineEdit); left.addWidget(self.spectrum_lineEdit)

        self.other_label = QLabel("Other:")
        left.addWidget(self.other_label)
        self.other_lineEdit = QLineEdit(); self._setupSmallRO(self.other_lineEdit); left.addWidget(self.other_lineEdit)

        left.addItem(QSpacerItem(20, 40, QSizePolicy.Minimum, QSizePolicy.Expanding))

        self.bytes_label = QLabel("bytes received")
        left.addWidget(self.bytes_label)
        self.byteCounter = QLineEdit(); self._setupSmallRO(self.byteCounter); left.addWidget(self.byteCounter)

        # -------- 右側顯示區 --------
        grid = QGridLayout()
        grid.setContentsMargins(0, -1, -1, -1)

        self.camPicNameLabel = QLabel("Camera Image")
        self.acousticDataNameLabel = QLabel("Acoustic Image Data")
        self.spectrumNameLabel = QLabel("Spectrum Data")
        self.textEditNameLabel = QLabel("Info")

        self.camPicLabel = QLabel()
        self.camPicLabel.setMinimumSize(320, 240)
        self.camPicLabel.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        self.acousticDataTexEdit = QTextEdit()
        self.acousticDataTexEdit.setLineWrapMode(QTextEdit.NoWrap)
        self.spectrumDataTextEdit = QTextEdit()
        self.textEdit = QTextEdit()

        grid.addWidget(self.camPicNameLabel,        0, 0, 1, 1)
        grid.addWidget(self.acousticDataNameLabel,  0, 1, 1, 1)
        grid.addWidget(self.camPicLabel,            1, 0, 1, 1)
        grid.addWidget(self.acousticDataTexEdit,    1, 1, 1, 1)
        grid.addWidget(self.textEditNameLabel,      2, 0, 1, 1)
        grid.addWidget(self.spectrumNameLabel,      2, 1, 1, 1)
        grid.addWidget(self.textEdit,               3, 0, 1, 1)
        grid.addWidget(self.spectrumDataTextEdit,   3, 1, 1, 1)
        grid.setColumnStretch(1, 1)

        # -------- 佈局合併 --------
        root = QHBoxLayout()
        root.addLayout(left)
        root.addLayout(grid)
        root.setStretch(1, 1)

        w = QWidget()
        w.setLayout(root)
        self.setCentralWidget(w)

        # -------- 啟動 NetworkManager 及 Thread --------
        self.net_manager = NetworkManager()
        self.net_thread = QThread(self, objectName="SoundCam_NetManager")
        self.net_manager.moveToThread(self.net_thread)
        self.net_thread.finished.connect(self.net_manager.deleteLater)
        self.net_thread.start()

        # -------- 對接 signals (GUI -> Manager) --------
        self.scanNetwork_Signal.connect(self.net_manager.searchForSoundCams)
        self.connectToSoundCam_Signal.connect(self.net_manager.connectToSoundCam_Slot)
        self.setupSoundCam_Signal.connect(self.net_manager.setupSoundCam_Slot)
        self.startMeasuring_Signal.connect(self.net_manager.startMeasuring_Slot)
        self.stopMeasuring_Signal.connect(self.net_manager.stopMeasuring_Slot)

        # -------- 對接 signals (Manager -> GUI) --------
        self.net_manager.infoToGUI_Signal.connect(self.infoToGUI_Slot)
        self.net_manager.soundCamConnected_Signal.connect(self.soundCamConnected_Slot)
        self.net_manager.byteCounterUpdate_Signal.connect(self.byteCounterUpdate_Slot)
        self.net_manager.videoCounterUpdate_Signal.connect(self.videoCounterUpdate_Slot, type=Qt.QueuedConnection)
        self.net_manager.acousticVideoCounterUpdate_Signal.connect(self.acousticVideoCounterUpdate_Slot, type=Qt.QueuedConnection)
        self.net_manager.spectrumCounterUpdate_Signal.connect(self.spectrumCounterUpdate_Slot, type=Qt.QueuedConnection)
        self.net_manager.otherCounterUpdate_Signal.connect(self.otherCounterUpdate_Slot, type=Qt.QueuedConnection)
        self.net_manager.soundCamFound_Signal.connect(self.soundCamFound_Slot)

        # -------- 綁定按鈕 --------
        self.scanNetworkButton.clicked.connect(self.on_scanNetworkButton_clicked)
        self.connectButton.clicked.connect(self.on_connectButton_clicked)
        self.setupButton.clicked.connect(self.on_setupButton_clicked)
        self.startButton.clicked.connect(self.on_startButton_clicked)
        self.stopButton.clicked.connect(self.on_stopButton_clicked)
        self.refreshButton.clicked.connect(self.on_refreshButton_clicked)

    # ---- 小工具 ----
    def _setupSmallRO(self, line: QLineEdit):
        line.setMaximumWidth(120)
        line.setReadOnly(True)
        line.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

    # ---- Slots: Manager -> GUI ----
    @pyqtSlot(str)
    def infoToGUI_Slot(self, info: str):
        # 與原 C++ 行為相近，覆寫/追加各一次以便看最新
        self.textEdit.setPlainText(info)

    @pyqtSlot(bool)
    def soundCamConnected_Slot(self, connected: bool):
        if connected:
            self.textEdit.append("SoundCam connected.")
            self.setupButton.setEnabled(True)
            self.startButton.setEnabled(True)
            self.stopButton.setEnabled(True)
            self.refreshButton.setEnabled(True)
            self.connectButton.setEnabled(False)
        else:
            self.textEdit.append("SoundCam disconnected.")
            self.setupButton.setEnabled(False)
            self.startButton.setEnabled(False)
            self.stopButton.setEnabled(False)
            self.refreshButton.setEnabled(False)
            self.connectButton.setEnabled(True)  # 允許重新連

    @pyqtSlot(int)
    def byteCounterUpdate_Slot(self, n: int):
        self.byteCounter.setText(str(n))

    @pyqtSlot(int)
    def videoCounterUpdate_Slot(self, n: int):
        self.video_lineEdit.setText(str(n))

    @pyqtSlot(int)
    def acousticVideoCounterUpdate_Slot(self, n: int):
        self.acousticVideo_lineEdit.setText(str(n))

    @pyqtSlot(int)
    def spectrumCounterUpdate_Slot(self, n: int):
        self.spectrum_lineEdit.setText(str(n))

    @pyqtSlot(int)
    def otherCounterUpdate_Slot(self, n: int):
        self.other_lineEdit.setText(str(n))

    @pyqtSlot()
    def soundCamFound_Slot(self):
        self.connectButton.setEnabled(True)

    # ---- Slots: GUI -> Manager ----
    @pyqtSlot()
    def on_scanNetworkButton_clicked(self):
        self.scanNetwork_Signal.emit()

    @pyqtSlot()
    def on_setupButton_clicked(self):
        self.setupSoundCam_Signal.emit()

    @pyqtSlot()
    def on_connectButton_clicked(self):
        self.connectToSoundCam_Signal.emit()

    @pyqtSlot()
    def on_startButton_clicked(self):
        self.startMeasuring_Signal.emit()
        self.connectButton.setEnabled(False)
        self.refreshButton.setEnabled(True)

    @pyqtSlot()
    def on_stopButton_clicked(self):
        self.stopMeasuring_Signal.emit()

    @pyqtSlot()
    def on_refreshButton_clicked(self):
        # 取影像與資料（與原 C++ 一樣在 GUI thread 呼叫 get*）
        img = self.net_manager.getCamImage()
        if not img.isNull():
            self.camPicLabel.setPixmap(QPixmap.fromImage(img))
        self.acousticDataTexEdit.setPlainText(self.net_manager.getAcousticImage())
        self.spectrumDataTextEdit.setPlainText(self.net_manager.getSpectrum())

    # ---- 關閉視窗時回收 thread ----
    def closeEvent(self, e):
        if self.net_thread and self.net_thread.isRunning():
            self.net_thread.quit()
            self.net_thread.wait(5000)
        super().closeEvent(e)
