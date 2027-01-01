# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
p=Path(SPECPATH)
media=[(str(p/name),'.') for name in ('gear.npz','controls.npz','filters.npz','grand_empty.npy','lantern.npz','embers.npz','ember_filter.npz','nav.npz','bond_ocr.py')]
media.append((str(p/'web'),'web'))
media.append((str(p/'widget_art'),'widget_art'))
import runpy
identity = Path(workpath) / 'build-id.txt'
identity.write_text(runpy.run_path(str(p/'build_identity.py'))['fingerprint'](p), encoding='ascii')
media.append((str(identity),'.'))
# Independently bootable so Windows can release BondDesk.exe and every loaded runtime DLL.
u=Analysis([str(p/'update_worker.py')],pathex=[str(p)],binaries=[],datas=[],
           hiddenimports=[],hookspath=[],hooksconfig={},runtime_hooks=[],
           excludes=['tkinter','numpy','cv2','PIL','win32com','pip','setuptools','IPython'],noarchive=False,optimize=0)
worker=EXE(PYZ(u.pure),u.scripts,u.binaries,u.datas,[],name='BondDeskUpdate',console=False,
           strip=False,upx=False,icon=str(p/'BondDesk.ico'))
media.append((worker.name,'.'))
a=Analysis([str(p/'desktop.py')],pathex=[str(p)],binaries=[],datas=media,
   hiddenimports=['tkinter.filedialog','lantern','cv2','numpy'],hookspath=[],hooksconfig={},
   runtime_hooks=[],excludes=['IPython','matplotlib','pandas','scipy','pytest','sphinx','notebook','win32com','torch','tensorflow','pytz','tornado','jupyter','numpy.tests','setuptools','pydoc','idlelib','onnxruntime','pip','PyQt5','PyQt6','PySide6'],noarchive=False,optimize=0)
a.binaries=[item for item in a.binaries if 'opencv_videoio_ffmpeg' not in item[0].lower()]
a.datas=[item for item in a.datas if '__pycache__' not in item[0] and not item[0].lower().endswith('.pyc')]
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,[],exclude_binaries=True,name='BondDesk',debug=False,bootloader_ignore_signals=False,
    strip=False,upx=False,console=False,icon=str(p/'BondDesk.ico'),version=str(p/'version_info.txt'),contents_directory='runtime')
coll=COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='BondDesk')

