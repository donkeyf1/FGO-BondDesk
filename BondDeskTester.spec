# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
p=Path(SPECPATH)
media=[(str(p/name),'.') for name in ('gear.npz','controls.npz','filters.npz','grand_empty.npy','lantern.npz','embers.npz','ember_filter.npz','nav.npz','bond_ocr.py','BondDesk.ico')]
media.append((str(p/'web'),'web'))
media.append((str(p/'widget_art'),'widget_art'))
import runpy
identity = Path(workpath) / 'build-id.txt'
identity.write_text(runpy.run_path(str(p/'build_identity.py'))['fingerprint'](p), encoding='ascii')
media.append((str(identity),'.'))
panel=runpy.run_path(str(p/'tools'/'module_panel.py'))
offline=[]
for key in panel['GROUPS']:
    for item in panel['files'](key):
        if key in panel['JS']:media.append((str(item),'tests'))
        else:offline.append(item.stem)
a=Analysis([str(p/'live_tester.py')],pathex=[str(p),str(p/'tests')],binaries=[],datas=media,
   hiddenimports=offline+['tools.module_panel','tkinter.filedialog','tkinter.messagebox','tkinter.ttk','tkinter.scrolledtext','lantern','cv2','numpy'],hookspath=[],hooksconfig={},
   runtime_hooks=[],excludes=['IPython','matplotlib','pandas','scipy','pytest','sphinx','notebook','win32com','torch','tensorflow','pytz','tornado','jupyter','numpy.tests','setuptools','pydoc','idlelib','onnxruntime','pip','PyQt5','PyQt6','PySide6'],noarchive=False,optimize=0)
a.binaries=[item for item in a.binaries if 'opencv_videoio_ffmpeg' not in item[0].lower()]
a.datas=[item for item in a.datas if '__pycache__' not in item[0] and not item[0].lower().endswith('.pyc')]
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,[],exclude_binaries=True,name='BondDeskTester',debug=False,bootloader_ignore_signals=False,
    strip=False,upx=False,console=False,icon=str(p/'BondDesk.ico'),version=str(p/'tester_version.txt'),contents_directory='runtime')
coll=COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='BondDeskTester')

