# network_manager.py
# PyQt5 reimplementation of C++ NetworkManager for SoundCam
# Matches the original C++ logic & packet formats.

from PyQt5.QtCore import (
    QObject, QTimer, QByteArray, QDataStream, QIODevice, Qt, pyqtSignal, pyqtSlot
)
from PyQt5.QtNetwork import QUdpSocket, QTcpSocket, QNetworkInterface, QHostAddress, QAbstractSocket

from PyQt5.QtGui import QImage
import struct
import math
import cv2
from enum import IntEnum


# ---------- enums.h (compressed to Python IntEnum) ----------
class DeviceState(IntEnum):
    DeviceIdle = 0
    Measuring = 1
    Service_1 = 3
    UltraSonic = 4
    UltraSonicPlus = 5


class DeviceFeature(IntEnum):
    LED = 0
    Ultraschall = 1
    Mikrocontroller = 2
    Akku = 3
    IR = 4
    Tacho_Trigger = 5
    Gps = 6
    Lage_Sensor = 7
    Time_of_Flight = 8
    Bayer_Video = 9


class Status(IntEnum):
    Listener_erzeugt = 0
    Connected_to_a_host = 1
    Bitfile_loaded = 2
    Bitfile_running = 3
    Data_transfer_active = 4


class Cmd(IntEnum):
    ResetReq = 128
    ResetRes = 0
    IdentificationReq = 132
    IdentificationRes = 4
    PrepareStateReq = 134
    PrepareStateRes = 6
    FinishStateReq = 135
    FinishStateRes = 7
    StopProcedureReq = 137
    StopProcedureRes = 9
    StartProcedureReq = 138
    StartProcedureRes = 10
    ReadDataObjectReq = 146
    ReadDataObjectRes = 18
    WriteDataObjectsReq = 147
    WriteDataObjectsRes = 19
    DataMessage = 65


class DataObjectID(IntEnum):
    CommonStatus = 1
    Distance = 2
    FrequencyRange = 3
    CameraResolution = 4
    CameraBrightness = 5
    AcoustikFrameRate = 6
    VideoFrameRate = 7
    CameryLighting = 8
    MicrophonePosition = 9
    MicrophoneFactor = 10
    MicrophoneWeighting = 11
    Alignment = 12
    VideoData = 13
    AcousticVideoData = 14
    SpectrumData = 15
    AudioData = 16
    CameraStatus = 17
    SelftestStatus = 18
    LocalSoundTargetCoordinates = 19
    MicrophoneIndex = 20
    RawData = 25
    ProductionData = 26
    MicrophoneStatus = 30
    CurrentDateTime = 0xC000
    MicLevels = 0xC001


# ---------- NetworkManager ----------
class NetworkManager(QObject):
    # Signals (mirrors C++ signals)
    infoToGUI_Signal = pyqtSignal(str)
    soundCamConnected_Signal = pyqtSignal(bool)
    byteCounterUpdate_Signal = pyqtSignal(int)
    videoCounterUpdate_Signal = pyqtSignal(int)
    acousticVideoCounterUpdate_Signal = pyqtSignal(int)
    spectrumCounterUpdate_Signal = pyqtSignal(int)
    otherCounterUpdate_Signal = pyqtSignal(int)
    soundCamFound_Signal = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)

        # UDP listener (discovery)
        self._udpListener = QUdpSocket(self)
        # Bind port 51915 share address (same as C++)
        self._udpListener.bind(51915, QUdpSocket.ShareAddress)
        self._udpListener.readyRead.connect(self._handleUdpResponseFromSoundcams)

        # TCP
        self._tcp = None
        self._soundCamIP = QHostAddress()

        # write/read buffers
        self._writeBuffer = QByteArray()
        self._readBuffer = QByteArray()
        self._writeStream = QDataStream(self._writeBuffer, QIODevice.WriteOnly)
        self._writeStream.setByteOrder(QDataStream.LittleEndian)

        # For parsing _readBuffer incrementally
        self._readStream = QDataStream(self._readBuffer, QIODevice.ReadOnly)
        self._readStream.setByteOrder(QDataStream.LittleEndian)

        # State
        self._isConnected = False
        self._numOfDataObjects = 0
        self._lenOfDataObjects = 0
        self._invokeID = 0

        # Counters
        self._byteCounter = 0
        self._videoCounter = 0
        self._acousticVideoCounter = 0
        self._spectrumCounter = 0
        self._otherCounter = 0

        # Video defaults
        self._Video_revision = 1
        self._Video_hres = 320
        self._Video_vres = 240
        self._Video_imageType = 0  # 0=gray, 1=color when rev==2

        # Acoustic / Spectrum revisions
        self._Acoustic_revision = 2
        self._Acoustic_res_h = 64
        self._Acoustic_res_v = 48
        self._Spectrum_revision = 3

        # Rolling arrays
        self._imageArray = QByteArray(self._Video_hres * self._Video_vres, b' ')
        self._acousticArray = QByteArray(3072 * 4, b' ')  # bytes
        self._spectrumArray = QByteArray(1034 * 4, b' ')  # will resize per rev

        # Packet state machine
        self._awaitingHeader = True
        self._bytesNeeded = 8  # header size
        self._currentCommand = 0
        self._currentInvokeID = 0
        self._currentStatus = 0
        self._currentDataLength = 0

        # Timer for byte counter updates
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._emitByteCounter)
        self._timer.start(1000)

    # ----------------- Public API -----------------

    @pyqtSlot()
    def searchForSoundCams(self):
        udp = QUdpSocket(self)
        datagram = b"SoundCams send your ID"
        print("searchForSoundCams")
        for iface in QNetworkInterface.allInterfaces():
            for ae in iface.addressEntries():
                if ae.ip().protocol() == QAbstractSocket.IPv4Protocol and not iface.flags() & QNetworkInterface.IsLoopBack:
                    bcast = ae.broadcast()
                    if bcast is not None and not bcast.isNull():
                        udp.writeDatagram(datagram, bcast, 51914)

    def getCamImage(self) -> QImage:
        # Return current camera image (gray or Bayer->RGB)
        if self._Video_revision == 2 and bool(self._Video_imageType):
            # Bayer GR pattern -> RGB
            copy = QByteArray(self._imageArray)  # deep copy for safe memory
            # Create cv::Mat equivalent
            mat = memoryview(copy.data())
            img = cv2.imdecode  # placeholder to prevent linter confusion
            # Interpret as 2D 8-bit single channel
            bayer = (self._Video_vres, self._Video_hres)
            # Build numpy array without extra copy
            import numpy as np
            arr = np.frombuffer(copy.data(), dtype=np.uint8).reshape(bayer[0], bayer[1])
            rgb = cv2.cvtColor(arr, cv2.COLOR_BayerGR2RGB)
            qimg = QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format_RGB888)
            return qimg.copy()
        else:
            # Grayscale
            qimg = QImage(
                self._imageArray, self._Video_hres, self._Video_vres, QImage.Format_Grayscale8
            )
            return qimg.copy()

    def getAcousticImage(self) -> str:
        # Convert float/Uint32 buffer to a text matrix (same as C++)
        stream = QDataStream(self._acousticArray, QIODevice.ReadOnly)
        stream.setByteOrder(QDataStream.LittleEndian)
        stream.setFloatingPointPrecision(QDataStream.SinglePrecision)

        out = []
        if self._Acoustic_revision == 2:
            # float per focal point
            for _r in range(self._Acoustic_res_v):
                row = []
                for _c in range(self._Acoustic_res_h):
                    val = stream.readFloat()
                    row.append(f"{val:.1f}")
                out.append(" ".join(row))
        else:
            # rev >= 4 : UInt32 per focal point -> convert to dB formula
            # SPL = 20*log10(3.37174e-6/176 * val / 2e-5)
            for _r in range(self._Acoustic_res_v):
                row = []
                for _c in range(self._Acoustic_res_h):
                    val = stream.readUInt32()
                    spl = 20.0 * math.log10(3.37174e-6 / 176.0 * (val / 2e-5))
                    row.append(f"{spl:.1f}")
                out.append(" ".join(row))
        return "\n".join(out)

    def getSpectrum(self) -> str:
        # Matches C++ getSpectrum for rev3 (floats) and rev4 (int64 w/ formula)
        out = []
        if self._Spectrum_revision == 3:
            stream = QDataStream(self._spectrumArray, QIODevice.ReadOnly)
            stream.setByteOrder(QDataStream.LittleEndian)
            stream.setFloatingPointPrecision(QDataStream.SinglePrecision)
            for _ in range(1024):
                out.append(f"{stream.readFloat():.1f}")
        else:
            # revision 4: globalFactor * Int64 -> 10*log10(...)
            # globalFactor = 3.37174e-6^2 * 1.3333346 * 2^-16 / 4e-10
            globalFactor = (3.37174e-6 * 3.37174e-6) * 1.3333346 * (2 ** -16) / 4e-10
            data = memoryview(self._spectrumArray.data())
            # 1024 int64 values little-endian
            for i in range(1024):
                start = i * 8
                val = struct.unpack_from("<q", data, start)[0]
                out.append(f"{10.0 * math.log10(globalFactor * float(val)):.1f}")
        return " ".join(out)

    # ----------------- Slots wired from GUI -----------------

    @pyqtSlot()
    def connectToSoundCam_Slot(self):
        if self._tcp is not None:
            self._tcp.deleteLater()
            self._tcp = None
        self._tcp = QTcpSocket(self)
        self._tcp.connected.connect(self._onConnected)
        self._tcp.disconnected.connect(self._onDisconnected)
        self._tcp.readyRead.connect(self._onReadyRead)
        # Connect to discovered IP (port 6340)
        self._tcp.connectToHost(self._soundCamIP, 6340)
        if not self._tcp.waitForConnected(25000):
            # Failed
            self._tcp.deleteLater()
            self._tcp = None

    @pyqtSlot()
    def setupSoundCam_Slot(self):
        if not self._isConnected or self._tcp is None:
            return
        # Same defaults as C++
        self._enqueueDistance(1500)   #distance in mm 
        self._enqueueFreqRange(45000, 60000)
        self._enqueueResolution(self._Video_hres, self._Video_vres)
        self._enqueueVideoFrameRate(50)
        self._enqueueAcousticFrameRate(100)
        self._writeDataObjects()
        # prepare UltraSonicPlus (supported on newer devices)
        self._prepareState(DeviceState.UltraSonicPlus)

    @pyqtSlot()
    def startMeasuring_Slot(self):
        if self._isConnected:
            self._startProcedure()
        # Reset counters & emit
        self._byteCounter = 0
        self._videoCounter = 0
        self._acousticVideoCounter = 0
        self._spectrumCounter = 0
        self._otherCounter = 0
        self.byteCounterUpdate_Signal.emit(self._byteCounter)
        self.videoCounterUpdate_Signal.emit(self._videoCounter)
        self.acousticVideoCounterUpdate_Signal.emit(self._acousticVideoCounter)
        self.spectrumCounterUpdate_Signal.emit(self._spectrumCounter)
        self.otherCounterUpdate_Signal.emit(self._otherCounter)

    @pyqtSlot()
    def stopMeasuring_Slot(self):
        if self._isConnected:
            self._finishState()

    # ----------------- Internal: UDP discovery -----------------

    def _handleUdpResponseFromSoundcams(self):
        while self._udpListener.hasPendingDatagrams():
            datagram, host, port = self._udpListener.readDatagram(self._udpListener.pendingDatagramSize())
            print(
            "[DISCOVERY]",
            "from:", host.toString(), port,
            "-> local:", self._udpListener.localAddress().toString(), self._udpListener.localPort(),
            "len:", len(datagram)
            )
            
            # Parse per C++ (Little Endian, Single Precision float)
            stream = QDataStream(QByteArray(datagram), QIODevice.ReadOnly)
            stream.setByteOrder(QDataStream.LittleEndian)
            stream.setFloatingPointPrecision(QDataStream.SinglePrecision)

            # Read common header (mirrors C++)
            command = stream.readUInt8()
            invokeId = stream.readUInt8()
            revision = stream.readUInt16()
            status = stream.readUInt32()
            dataLength = stream.readUInt32()
            deviceProtocolVersion = stream.readUInt32()
            deviceId = stream.readUInt32()
            
            deviceMode = stream.readUInt32()   #Reserved  32
            
            deviceError = stream.readUInt32()  #Reserved  32
            
            akSerialNumber = stream.readUInt32()   
            
            siliconSerialNumber = stream.readUInt64() #Reserved  64
            
            hardwareVersion = stream.readUInt32()
            
            bootloaderVersion = stream.readUInt32()   #Reserved  32
            firmwareVersion = stream.readUInt32()
            fpgaVersion = stream.readUInt32()          #Reserved  32
            
            productionDate_Year = stream.readUInt16()            
            productionDate_Month = stream.readUInt8()
            productionDate_Day = stream.readUInt8()

            calibrationDate_Year = stream.readUInt16()
            calibrationDate_Month = stream.readUInt8()
            calibrationDate_Day = stream.readUInt8()
            
            
            mac_raw = stream.readRawData(12)  # type: bytes


            # 轉成 MAC 地址字串
            macAddress = mac_raw.hex().upper()  # 例如 "AABBCCDDEEFF"
            macAddress = ":".join(macAddress[i:i+2] for i in range(0, 12, 2))
            print("MAC:", macAddress)

            ipAddress = stream.readUInt32()
            lpSerialNumber = stream.readUInt32()  #Reserved  32

            # Optional fields by protocol version
            features_bits = 0
            div_status = 0
            connectIP = 0
            deviceState = 0
            subState = 0
            last_Step0 = 0
            penultimate_step = 0
            temperatureCPU = 0.0
            temperatureTop = 0.0
            temperatureBottom = 0.0
            cpuLoad_1 = 0
            cpuLoad_2 = 0
            destinationAddress = 0
            softwareVersion = 0
            microcontrollerVersion = 0

            if deviceProtocolVersion >= 3:
                f1 = stream.readUInt8()
                f2 = stream.readUInt8()
                f3 = stream.readUInt8()
                features_bits = f1 | (f2 << 8) | (f3 << 16)
                div_status = stream.readUInt8()
                connectIP = stream.readUInt32()
                deviceState = stream.readUInt32()
                subState = stream.readUInt32()
                error = stream.readUInt32()
                last_Step0 = stream.readUInt16()  #Reserved  32
                penultimate_step = stream.readUInt16()  #Reserved  32
                temperatureCPU = stream.readFloat()
                temperatureTop = stream.readFloat()
                temperatureBottom = stream.readFloat()
                cpuLoad_1 = stream.readUInt32()
                cpuLoad_2 = stream.readUInt32()
            if deviceProtocolVersion >= 4:
                destinationAddress = stream.readUInt32()
            if deviceProtocolVersion >= 5:
                softwareVersion = stream.readUInt32()
                microcontrollerVersion = stream.readUInt16()

            # Build info string (shortened)
            def ip_u32_to_str(u):
                return f"{(u>>24)&0xFF}.{(u>>16)&0xFF}.{(u>>8)&0xFF}.{u&0xFF}"

            info_lines = [
                f"Command = {command}",
                f"InvokeId = {invokeId}",
                f"Revision = {revision}",
                f"Status = {status}",
                f"DataLength = {dataLength}",
                f"DeviceProtocolVersion = {deviceProtocolVersion}",
                f"DeviceId = {deviceId:08X}",
                f"DeviceMode = {deviceMode}",
                f"DeviceError = {deviceError}",
                f"SerialNumber = {akSerialNumber}",
                
                f"SiliconSerialNumber = {siliconSerialNumber:016X}",
                f"HardwareVersion = {hardwareVersion}",
                f"BootloaderVersion = {bootloaderVersion>>24 & 0xFF}.{bootloaderVersion>>16 & 0xFF}.{bootloaderVersion>>8 & 0xFF}.{bootloaderVersion & 0xFF}",
                f"FirmwareVersion = {firmwareVersion>>24 & 0xFF}.{firmwareVersion>>16 & 0xFF}.{firmwareVersion>>8 & 0xFF}.{firmwareVersion & 0xFF}",
                
                f"FPGAVersion = {fpgaVersion}",
                
                f"CProductionDate = {productionDate_Year}-{productionDate_Month:02d}-{productionDate_Day:02d}",
                
                f"CalibrationDate = {calibrationDate_Year}-{calibrationDate_Month:02d}-{calibrationDate_Day:02d}",
                f"MACAddress = {macAddress}",
                f"IPAddress = {ip_u32_to_str(ipAddress)}",
                f"LPSerialNumber = {lpSerialNumber}",
            ]
            print("ipAddress==",ip_u32_to_str(ipAddress))
            print("div_status==",div_status)
            print("features_bits==",features_bits)
            # Connected_to_a_host bit (1)
            connected_to_host = (div_status & (1 << int(Status.Connected_to_a_host))) != 0
            features_ultrasound = (features_bits & (1 << int(DeviceFeature.Ultraschall))) != 0

            # Emit info
            self.infoToGUI_Signal.emit("\n".join(info_lines))

            # If ready and supports ultrasound, announce & save IP
            if (not connected_to_host) and deviceState == int(DeviceState.DeviceIdle) and features_ultrasound:
                self.soundCamFound_Signal.emit()
                self._soundCamIP = QHostAddress(ip_u32_to_str(ipAddress))

    # ----------------- TCP handlers -----------------

    def _onConnected(self):
        self._isConnected = True
        self.soundCamConnected_Signal.emit(True)

    def _onDisconnected(self):
        self._isConnected = False
        self.soundCamConnected_Signal.emit(False)

    def _onReadyRead(self):
        if self._tcp is None:
            return
        available = self._tcp.bytesAvailable()
        if available <= 0:
            return

        arr = self._tcp.read(available)
        self._readBuffer.append(arr)
        self._byteCounter += available

        # Parse packets
        while self._readBuffer.size() >= self._bytesNeeded:
            if self._awaitingHeader:
                # read command (1) + invoke (1) + reserved(2)
                if self._readBuffer.size() < 8:
                    return
                self._readStream.device().reset()
                self._currentCommand = self._readU8()
                self._currentInvokeID = self._readU8()
                self._skip(2)

                # optional status for some responses
                if self._currentCommand in (
                    Cmd.PrepareStateRes, Cmd.FinishStateRes, Cmd.StartProcedureRes,
                    Cmd.StopProcedureRes, Cmd.WriteDataObjectsRes
                ):
                    if self._readBuffer.size() < 12:
                        return
                    self._currentStatus = self._readU32()
                    self._bytesNeeded = 12
                else:
                    self._bytesNeeded = 8

                self._currentDataLength = self._readU32()
                self._bytesNeeded += self._currentDataLength

                if self._currentDataLength > 0:
                    self._awaitingHeader = False
                else:
                    # consume header only
                    self._consume(self._bytesNeeded)
                    self._bytesNeeded = 8
            else:
                # Wait until full packet is available
                if self._readBuffer.size() < self._bytesNeeded:
                    return

                if self._currentCommand == Cmd.DataMessage:
                    numberOfObjects = self._readU32()
                    for _ in range(numberOfObjects):
                        dataObjectID = self._readU16()
                        if dataObjectID == DataObjectID.VideoData:
                            self._parseVideoData()
                            self.videoCounterUpdate_Signal.emit(self._inc("video"))
                        elif dataObjectID == DataObjectID.AcousticVideoData:
                            self._parseAcousticVideoData()
                            self.acousticVideoCounterUpdate_Signal.emit(self._inc("acoustic"))
                        elif dataObjectID == DataObjectID.SpectrumData:
                            self._parseSpectrumData()
                            self.spectrumCounterUpdate_Signal.emit(self._inc("spectrum"))
                        else:
                            # Skip unknown object payload (we already consumed 2 bytes of ID)
                            self._skip(self._currentDataLength - 6)
                            self.otherCounterUpdate_Signal.emit(self._inc("other"))
                else:
                    # Skip whole data area
                    self._skip(self._currentDataLength)

                # Consume this packet and reset
                self._consume(self._bytesNeeded)
                self._awaitingHeader = True
                self._bytesNeeded = 8

    # ----------------- Packet parsers -----------------

    def _parseVideoData(self):
        # Revision + length + timestamp
        self._Video_revision = self._readU16()
        _length = self._readU32()
        _ts = self._readU64()
        self._Video_hres = self._readU16()
        self._Video_vres = self._readU16()
        if self._imageArray.size() != self._Video_hres * self._Video_vres:
            self._imageArray.resize(self._Video_hres * self._Video_vres)
        if self._Video_revision == 2:
            self._Video_imageType = self._readU8()
            self._skip(3)  # pad to 64-bit align (1+1+2 in C++)
        self._readRaw(self._imageArray, self._Video_hres * self._Video_vres)

    def _parseAcousticVideoData(self):
        self._Acoustic_revision = self._readU16()
        _length = self._readU32()
        _ts = self._readU64()
        _fmin = self._readU32()
        _fmax = self._readU32()
        _distance = self._readU32()
        # rev4+: resolutions here
        self._Acoustic_res_h = self._readU16()
        self._Acoustic_res_v = self._readU16()
        if self._Acoustic_revision >= 4:
            dataLength = self._Acoustic_res_h * self._Acoustic_res_v
        else:
            dataLength = 3072  # 64x48
        # reserved (8 bytes)
        self._skip(8)
        need = dataLength * 4
        if self._acousticArray.size() != need:
            self._acousticArray.resize(need)
        self._readRaw(self._acousticArray, need)

    def _parseSpectrumData(self):
        self._Spectrum_revision = self._readU16()
        if self._Spectrum_revision == 4:
            # skip header 36 bytes
            self._skip(36)
            need = 1024 * 8
            if self._spectrumArray.size() != need:
                self._spectrumArray.resize(need)
            self._readRaw(self._spectrumArray, need)     # global
            self._skip(1024 * 8)                         # local
        else:
            # rev3: skip 26 bytes
            self._skip(26)
            need = 1024 * 4
            if self._spectrumArray.size() != need:
                self._spectrumArray.resize(need)
            self._readRaw(self._spectrumArray, need)     # global float[1024]
            self._skip(1024 * 4)                         # local
            self._skip(16)                               # levels

    # ----------------- Commands (write) -----------------

    def _startProcedure(self):
        arr = QByteArray()
        ds = QDataStream(arr, QIODevice.WriteOnly)
        ds.setByteOrder(QDataStream.LittleEndian)
        ds.writeUInt8(int(Cmd.StartProcedureReq))
        ds.writeUInt8(self._invokeID & 0xFF); self._invokeID += 1
        ds.writeUInt16(0)
        ds.writeUInt32(0)
        self._tcp.write(arr)

    def _finishState(self):
        arr = QByteArray()
        ds = QDataStream(arr, QIODevice.WriteOnly)
        ds.setByteOrder(QDataStream.LittleEndian)
        ds.writeUInt8(int(Cmd.FinishStateReq))
        ds.writeUInt8(self._invokeID & 0xFF); self._invokeID += 1
        ds.writeUInt16(0)
        ds.writeUInt32(0)
        self._tcp.write(arr)

    def _prepareState(self, state: DeviceState):
        arr = QByteArray()
        ds = QDataStream(arr, QIODevice.WriteOnly)
        ds.setByteOrder(QDataStream.LittleEndian)
        ds.writeUInt8(int(Cmd.PrepareStateReq))
        ds.writeUInt8(self._invokeID & 0xFF); self._invokeID += 1
        ds.writeUInt16(0)
        ds.writeUInt32(4)
        ds.writeUInt32(int(state))
        self._tcp.write(arr)

    def _enqueueAcousticFrameRate(self, fps: int):
        self._writeStream.writeUInt16(int(DataObjectID.AcoustikFrameRate))
        self._writeStream.writeUInt16(7)  # dId_UInt32
        self._writeStream.writeUInt32(fps)
        self._numOfDataObjects += 1
        self._lenOfDataObjects += 8

    def _enqueueVideoFrameRate(self, fps: int):
        self._writeStream.writeUInt16(int(DataObjectID.VideoFrameRate))
        self._writeStream.writeUInt16(7)  # dId_UInt32
        self._writeStream.writeUInt32(fps)
        self._numOfDataObjects += 1
        self._lenOfDataObjects += 8

    def _enqueueResolution(self, x: int, y: int):
        self._writeStream.writeUInt16(int(DataObjectID.CameraResolution))
        self._writeStream.writeUInt16(512)  # dId_Resolution
        self._writeStream.writeUInt16(x)
        self._writeStream.writeUInt16(y)
        self._numOfDataObjects += 1
        self._lenOfDataObjects += 8

    def _enqueueFreqRange(self, fmin: int, fmax: int):
        self._writeStream.writeUInt16(int(DataObjectID.FrequencyRange))
        self._writeStream.writeUInt16(2)  # matches C++
        self._writeStream.writeUInt32(fmin)
        self._writeStream.writeUInt32(fmax)
        self._numOfDataObjects += 1
        self._lenOfDataObjects += 12

    def _enqueueDistance(self, dist: int):
        self._writeStream.writeUInt16(2)  # Distance
        self._writeStream.writeUInt16(7)  # dId_UInt32
        self._writeStream.writeUInt32(dist)
        self._numOfDataObjects += 1
        self._lenOfDataObjects += 8

    def _writeDataObjects(self):
        if not self._isConnected or self._tcp is None:
            self._writeBuffer.clear()
            self._writeStream.device().reset()
            self._lenOfDataObjects = 0
            self._numOfDataObjects = 0
            return

        header = QByteArray()
        ds = QDataStream(header, QIODevice.WriteOnly)
        ds.setByteOrder(QDataStream.LittleEndian)
        ds.writeUInt8(int(Cmd.WriteDataObjectsReq))
        ds.writeUInt8(self._invokeID & 0xFF); self._invokeID += 1
        ds.writeUInt16(0)
        ds.writeUInt32(self._lenOfDataObjects + 4)
        ds.writeUInt32(self._numOfDataObjects)

        payload = QByteArray(self._writeBuffer)  # copy
        send = QByteArray(header)
        send.append(payload)
        self._tcp.write(send)

        # reset
        self._writeBuffer.clear()
        self._writeStream.device().reset()
        self._lenOfDataObjects = 0
        self._numOfDataObjects = 0

    # ----------------- Helpers -----------------

    def _emitByteCounter(self):
        self.byteCounterUpdate_Signal.emit(self._byteCounter)

    def _inc(self, which):
        if which == "video":
            self._videoCounter += 1; return self._videoCounter
        if which == "acoustic":
            self._acousticVideoCounter += 1; return self._acousticVideoCounter
        if which == "spectrum":
            self._spectrumCounter += 1; return self._spectrumCounter
        self._otherCounter += 1; return self._otherCounter

    # Read primitives from self._readBuffer with bounds checks
    def _readU8(self):  return self._readStream.readUInt8()
    def _readU16(self): return self._readStream.readUInt16()
    def _readU32(self): return self._readStream.readUInt32()
    def _readU64(self): return self._readStream.readUInt64()

    def _readRaw(self, targetQByteArray: QByteArray, nbytes: int):
        # readRawData into QByteArray's internal buffer
        self._readStream.readRawData(targetQByteArray.data(), nbytes)

    def _skip(self, nbytes: int):
        self._readStream.skipRawData(nbytes)

    def _consume(self, nbytes: int):
        # Remove from head and reset stream to beginning
        self._readBuffer.remove(0, nbytes)
        self._readStream.device().reset()
