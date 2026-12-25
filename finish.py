"""Copy release documents. Never walk a user directory to gather release files."""
from pathlib import Path
import sys,shutil
ROOT=Path(__file__).resolve().parent
def finish(dest):
    dest=dest.resolve()
    if not (dest/'BondDesk.exe').is_file() or not (dest/'runtime/web/index.html').is_file():
        raise SystemExit('未找到本次桌面构建的程序或资源。')
    for name in ('使用说明.txt','NOTICE.txt'):
        (dest/name).write_bytes((ROOT/name).read_text('utf-8-sig').replace('\n','\r\n').encode('utf-8-sig'))
    shutil.copyfile(ROOT/'LICENSE',dest/'LICENSE')
    shutil.copyfile(ROOT/'首装自检.cmd',dest/'首装自检.cmd')
    (dest/'notices').mkdir(exist_ok=True)
    for f in sorted((ROOT/'notices').glob('*.txt')):
        shutil.copyfile(f,dest/'notices'/f.name)
if __name__=='__main__':
    finish(Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/'dist/BondDesk')

