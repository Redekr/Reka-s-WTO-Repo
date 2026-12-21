"""Build the portable Windows application: py -3.13 build_tool.py"""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
NAME = 'NuclearLoadoutTool'
PACKAGE = NAME + '-1.4.5-26309'


def main():
    subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-q'], cwd=ROOT, check=True)
    dist = ROOT / 'release'
    dist.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT, prefix='build-') as temp:
        work = Path(temp)
        subprocess.run([sys.executable, '-m', 'PyInstaller', '--log-level', 'WARN', '--onedir', '--windowed', '--uac-admin',
                        '--name', NAME, '--distpath', str(work / 'dist'), '--workpath', str(work / 'work'),
                        '--specpath', str(work), str(ROOT / 'nuclear_loadout_gui.py')], cwd=ROOT, check=True)
        stage = work / 'dist' / NAME
        for rel in ('loader_bridge.py', 'nuclear_loadout_core.py', 'README.md', 'field-catalog.json',
                    'data/country-names-zh.json', 'data/unit-names-zh.json'):
            src = ROOT / rel
            if src.suffix == '.json':
                json.loads(src.read_text(encoding='utf-8-sig'))
            (stage / rel).parent.mkdir(exist_ok=True)
            shutil.copy2(src, stage / rel)
        loader_src = ROOT / 'patchloader'
        if loader_src.is_dir():
            shutil.copytree(loader_src, stage / 'patchloader')
        archive = dist / (PACKAGE + '-portable.zip')
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for file in sorted(stage.rglob('*')):
                if not file.is_file():
                    continue
                data = file.read_bytes().lower()
                for folder in (Path.home(), ROOT):
                    for text in (str(folder), folder.as_posix()):
                        if any(text.lower().encode(enc) in data for enc in ('utf-8', 'utf-16-le')):
                            raise ValueError(f'Build path in {file.name}')
                z.write(file, PACKAGE + '/' + file.relative_to(stage).as_posix())
        with zipfile.ZipFile(archive) as z:
            assert z.testzip() is None
        dest = dist / PACKAGE
        if dest.exists():
            raise FileExistsError('Move previous release directory before rebuilding: ' + str(dest))
        shutil.copytree(stage, dest)
        print(archive, archive.stat().st_size)


if __name__ == '__main__':
    main()
