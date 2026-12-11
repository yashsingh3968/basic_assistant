# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = [
    ('config.json', '.'),
    ('assets', 'assets'),
    ('models/sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01',
     'models/sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01'),
    ('models/vosk-model-small-en-us-0.15-runtime',
     'models/vosk-model-small-en-us-0.15-runtime'),
    ('models/faster-whisper-tiny.en', 'models/faster-whisper-tiny.en'),
    ('models/faster-whisper-cache', 'models/faster-whisper-cache'),
]
datas += [
    ('.packaging/tcl/tcl_library', 'assets/tcl/tcl_library'),
    ('.packaging/tcl/tk_library', 'assets/tcl/tk_library'),
]
binaries = []
hiddenimports = []
tmp_ret = collect_all('sherpa_onnx')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('sherpa_onnx_core')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('sounddevice')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('vosk')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]

a = Analysis(
    ['chaos.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='Chaos',
    icon='assets/chaos_spiral.ico',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
