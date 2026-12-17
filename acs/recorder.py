"""Record voiceover: a microphone recorder over the editor - pick the input device, set the input gain, watch the
level meter, press Record (3-2-1 countdown) and Stop. The take is written as a WAV file and the window puts it on
the audio track at the playhead where recording started."""
import os
import time
import wave

import numpy as np
from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QSlider,
                               QVBoxLayout)

from .i18n import tr

RATE = 48000


def to_int16(raw, fmt_name, channels, gain=1.0):
    """Raw input bytes (any common sample format) -> mono int16 samples with the gain applied, and the peak 0..1."""
    if not raw:
        return np.zeros(0, dtype=np.int16), 0.0
    if fmt_name == "Float":
        a = np.frombuffer(raw, dtype=np.float32).astype(np.float32)
    elif fmt_name == "Int32":
        a = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    elif fmt_name == "UInt8":
        a = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        a = np.frombuffer(raw[: len(raw) // 2 * 2], dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        n = a.size // channels * channels
        a = a[:n].reshape(-1, channels).mean(axis=1)
    a = np.clip(a * gain, -1.0, 1.0)
    peak = float(np.abs(a).max()) if a.size else 0.0
    return (a * 32767.0).astype(np.int16), peak


def write_wav(path, samples, rate=RATE):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.asarray(samples, dtype=np.int16).tobytes())
    return path


class VoiceRecorder(QDialog):
    """recorded(path, start time on the timeline) when a take is saved."""
    recorded = Signal(str, float)
    started = Signal()   # recording begins (the window plays the timeline, muted)
    stopped = Signal()

    def __init__(self, win, out_dir):
        super().__init__(win)
        self.win, self.out_dir = win, out_dir
        self.setWindowTitle("\U0001F399  " + tr("rec_voice"))
        self.setModal(False)
        self.src = self.io = None
        self.fmt_name, self.channels, self.rate = "Int16", 1, RATE
        self.rec = False
        self.chunks = []
        self.t0 = 0.0
        self.count = 0
        v = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("rec_device")))
        self.dev = QComboBox()
        row.addWidget(self.dev, 1)
        v.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("rec_gain")))
        self.gain = QSlider(Qt.Horizontal)
        self.gain.setRange(0, 300)
        self.gain.setValue(100)
        self.gain_lbl = QLabel("100%")
        self.gain.valueChanged.connect(lambda x: self.gain_lbl.setText("%d%%" % x))
        row.addWidget(self.gain, 1)
        row.addWidget(self.gain_lbl)
        v.addLayout(row)
        self.meter = QProgressBar()
        self.meter.setRange(0, 1000)
        self.meter.setTextVisible(False)
        self.meter.setFixedHeight(12)
        self.meter.setStyleSheet("QProgressBar{background:#222;border-radius:4px}"
                                 "QProgressBar::chunk{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,"
                                 "stop:0 #3FD425, stop:0.75 #FFD600, stop:1 #FF5252);border-radius:4px}")
        v.addWidget(self.meter)
        self.big = QLabel("")
        self.big.setAlignment(Qt.AlignCenter)
        self.big.setStyleSheet("font-size:54px;font-weight:bold;color:#ff5252;")
        self.big.setMinimumHeight(80)
        v.addWidget(self.big)
        self.info = QLabel(tr("rec_tip"))
        self.info.setObjectName("hint")
        self.info.setWordWrap(True)
        v.addWidget(self.info)
        row = QHBoxLayout()
        self.go = QPushButton("\u25cf  " + tr("rec_start"))
        self.go.setObjectName("accent")
        self.go.clicked.connect(self.toggle)
        close = QPushButton(tr("close"))
        close.clicked.connect(self.close)
        row.addStretch(1)
        row.addWidget(close)
        row.addWidget(self.go)
        v.addLayout(row)
        self.cd = QTimer(self)
        self.cd.setInterval(1000)
        self.cd.timeout.connect(self._count)
        self.clock = QTimer(self)
        self.clock.setInterval(200)
        self.clock.timeout.connect(self._clock)
        self.decay = 0.0
        self._fill_devices()
        self.dev.currentIndexChanged.connect(lambda _i: self._open())
        self.resize(440, 300)
        self._open()

    # ---------------------------------------------------------------- input device
    def _fill_devices(self):
        try:
            from PySide6.QtMultimedia import QMediaDevices
            devs = QMediaDevices.audioInputs()
            default = QMediaDevices.defaultAudioInput()
        except Exception:
            devs, default = [], None
        self._devs = list(devs)
        for d in self._devs:
            self.dev.addItem(d.description())
        if default is not None:
            for n, d in enumerate(self._devs):
                if d.id() == default.id():
                    self.dev.setCurrentIndex(n)
        if not self._devs:
            self.dev.addItem(tr("rec_no_device"))
            self.go.setEnabled(False)

    def _open(self):
        """Listen to the picked microphone (the meter moves before recording too)."""
        self._close_src()
        i = self.dev.currentIndex()
        if not (0 <= i < len(self._devs)):
            return
        from PySide6.QtMultimedia import QAudioFormat, QAudioSource
        d = self._devs[i]
        fmt = QAudioFormat()
        fmt.setSampleRate(RATE)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(QAudioFormat.Int16)
        if not d.isFormatSupported(fmt):
            fmt = d.preferredFormat()
        self.rate, self.channels = fmt.sampleRate(), max(1, fmt.channelCount())
        self.fmt_name = {QAudioFormat.Float: "Float", QAudioFormat.Int32: "Int32",
                         QAudioFormat.UInt8: "UInt8"}.get(fmt.sampleFormat(), "Int16")
        try:
            self.src = QAudioSource(d, fmt, self)
            self.io = self.src.start()
            self.io.readyRead.connect(self._read)
        except Exception as e:
            self.info.setText("\u26a0 " + str(e))

    def _close_src(self):
        if self.src is not None:
            try:
                self.src.stop()
            except Exception:
                pass
        self.src = self.io = None

    def _read(self):
        if self.io is None:
            return
        self.feed(bytes(self.io.readAll()))

    def feed(self, raw):
        """New input bytes: meter, and kept while recording."""
        s, peak = to_int16(raw, self.fmt_name, self.channels, self.gain.value() / 100.0)
        self.decay = max(peak, self.decay * 0.85)
        self.meter.setValue(int(self.decay * 1000))
        if self.rec and s.size:
            self.chunks.append(s)

    # ---------------------------------------------------------------- recording
    def toggle(self):
        if self.rec:
            self.stop()
        elif self.cd.isActive():
            self.cd.stop()
            self.big.setText("")
        else:
            self.count = 3
            self.big.setText("3")
            self.cd.start()

    def _count(self):
        self.count -= 1
        if self.count > 0:
            self.big.setText(str(self.count))
            return
        self.cd.stop()
        self.start()

    def start(self):
        self.chunks = []
        self.t0 = self.win.cur_t()
        self.rec = True
        self._started = time.monotonic()
        self.go.setText("\u25a0  " + tr("rec_stop"))
        self.big.setText("\u25cf REC")
        self.clock.start()
        self.started.emit()

    def _clock(self):
        s = time.monotonic() - self._started
        self.big.setText("\u25cf %d:%02d" % (s // 60, s % 60))

    def stop(self, save=True):
        if not self.rec:
            return None
        self.rec = False
        self.clock.stop()
        self._read()
        self.go.setText("\u25cf  " + tr("rec_start"))
        self.big.setText("")
        self.stopped.emit()
        if not save or not self.chunks:
            return None
        n = 1
        while os.path.exists(os.path.join(self.out_dir, "Voiceover %d.wav" % n)):
            n += 1
        path = write_wav(os.path.join(self.out_dir, "Voiceover %d.wav" % n), np.concatenate(self.chunks), self.rate)
        self.chunks = []
        self.recorded.emit(path, self.t0)
        self.info.setText("\u2714 " + tr("rec_saved") + "  " + os.path.basename(path))
        return path

    def closeEvent(self, e):
        if self.rec:
            self.stop()
        self.cd.stop()
        self._close_src()
        super().closeEvent(e)
