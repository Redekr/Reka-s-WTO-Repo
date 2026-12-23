from pathlib import Path
import hashlib, shutil, zipfile

ROOT = Path(__file__).resolve().parent
PREV = ROOT.parent / '5.2.3-ec0.3-26309-integrated'
EXE = ROOT / 'dist-ec-ai-route-pyi' / '离线战局控制台.exe'
REL = ROOT / 'release'
TOP = REL / '离线战局控制台-5.2.4-ec0.3-26309-海战无间断EC整合版'
INNER = TOP / '离线战局控制台-5.2.4-ec0.3-26309'
ZIP = REL / '离线战局控制台-5.2.4-ec0.3-26309-海战无间断EC整合版.zip'


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


if TOP.exists():
    shutil.rmtree(TOP)
INNER.mkdir(parents=True)
if not EXE.is_file():
    raise SystemExit('missing exe: ' + str(EXE))
shutil.copy2(EXE, INNER / EXE.name)
for name in ('CHANGELOG.md', 'LICENSE.txt', '使用说明.txt', '海战首发说明.txt'):
    shutil.copy2(ROOT / name, INNER / name)
shutil.copytree(ROOT / 'presets', INNER / 'presets')
decal_src = PREV / 'release' / '离线战局控制台-5.2.3-26309-海战无间断EC整合版' / '离线战局控制台-5.2.3-26309' / 'decal-fix-2.63'
if not decal_src.is_dir():
    raise SystemExit('missing decal-fix source: ' + str(decal_src))
shutil.copytree(decal_src, INNER / 'decal-fix-2.63')

# Zip exactly the inner folder contents, matching the 5.2.3 delivery layout.
with zipfile.ZipFile(ZIP, 'w', zipfile.ZIP_DEFLATED) as z:
    for f in sorted(INNER.rglob('*')):
        if f.is_file():
            z.write(f, '离线战局控制台-5.2.4-ec0.3-26309/' + f.relative_to(INNER).as_posix())
with zipfile.ZipFile(ZIP) as z:
    assert z.testzip() is None
    for f in INNER.rglob('*'):
        if f.is_file():
            arc = '离线战局控制台-5.2.4-ec0.3-26309/' + f.relative_to(INNER).as_posix()
            assert z.read(arc) == f.read_bytes(), arc
print('EXE', sha(INNER / EXE.name), (INNER / EXE.name).stat().st_size)
print('ZIP', ZIP, ZIP.stat().st_size, sha(ZIP))
