# PyInstaller spec - one-folder portable build (starts faster than one-file and old antivirus likes it more)
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

datas = (
    collect_data_files("faster_whisper")  # Silero VAD model
    + collect_data_files("g4f")
    + collect_data_files("curl_cffi")
)

excludes = ["tkinter", "matplotlib", "torch", "tensorflow", "scipy", "pandas", "IPython",
            "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick", "PySide6.Qt3DCore",
            "PySide6.Qt3DRender", "PySide6.QtQuick3D", "PySide6.QtCharts", "PySide6.QtDataVisualization",
            "PySide6.QtGraphs", "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtBluetooth", "PySide6.QtNfc",
            "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtLocation", "PySide6.QtPositioning",
            "PySide6.QtRemoteObjects", "PySide6.QtScxml", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtDesigner",
            "PySide6.QtHelp", "PySide6.QtQuickWidgets", "PySide6.QtSpatialAudio", "PySide6.QtTextToSpeech",
            "PySide6.QtWebSockets", "PySide6.QtWebChannel", "PySide6.QtHttpServer", "PySide6.QtVirtualKeyboard",
            "nvidia"]

a = Analysis(["run.py"], pathex=["."], datas=datas,
             hiddenimports=["acs.ui", "acs.exporter", "curl_cffi", "ddgs"] + collect_submodules("acs") + collect_submodules("g4f"),
             excludes=excludes, noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="MrCaptions", console=False, icon="app.ico",
          upx=False)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="MrCaptions")
