# -*- mode: python ; coding: utf-8 -*-

import os
from os.path import join

block_cipher = None

a = Analysis(
    [join('beeref', '__main__.py')],
    pathex=[os.getcwd()],
    binaries=[],
    datas=[
        (join('beeref', 'documentation'), join('beeref', 'documentation')),
        (join('beeref', 'assets', '*.png'), join('beeref', 'assets')),
    ],
    hiddenimports=['PIL._webp'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'pytest', '_pytest', 'pytestqt', 'pluggy', 'iniconfig', 'pygments',
        'tkinter', 'unittest', 'pydoc', 'doctest', 'pdb', 'pip', 'setuptools',
        'PyQt6.QtWebEngine', 'PyQt6.QtWebEngineCore', 'PyQt6.QtWebEngineWidgets',
        'PyQt6.QtMultimedia', 'PyQt6.QtMultimediaWidgets', 'PyQt6.QtSql',
        'PyQt6.QtQml', 'PyQt6.QtQuick', 'PyQt6.QtQuickWidgets', 'PyQt6.QtQuick3D',
        'PyQt6.QtBluetooth', 'PyQt6.QtNfc', 'PyQt6.QtPositioning',
        'PyQt6.QtSensors', 'PyQt6.QtSerialPort', 'PyQt6.QtTest',
        'PyQt6.Qt3DCore', 'PyQt6.Qt3DRender', 'PyQt6.QtCharts',
        'PyQt6.QtDataVisualization', 'PyQt6.QtRemoteObjects', 'PyQt6.QtWebSockets',
        'PyQt6.QtDesigner', 'PyQt6.QtHelp', 'PyQt6.QtOpenGLWidgets',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='TagRef',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=join('beeref', 'assets', 'logo.ico'),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    name='TagRef',
)
