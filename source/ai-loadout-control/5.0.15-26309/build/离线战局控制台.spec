# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

# Resolve every input from the spec location, never from a machine-specific
# absolute path. SPECPATH is provided by PyInstaller; when the spec is executed
# by a test harness without it, fall back to the current directory.
def _project_root():
    candidates = []
    try:
        spec_path = Path(SPECPATH).resolve()
    except NameError:
        spec_path = Path.cwd().resolve()
    candidates.extend([spec_path, spec_path.parent])
    for candidate in candidates:
        if (candidate / "gui" / "app.py").is_file():
            return candidate
    raise RuntimeError("Cannot locate controller project root next to spec")

ROOT = _project_root()

a = Analysis(
    [str(ROOT / "gui" / "app.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        (str(ROOT / "gui" / "data"), "data"),
        (str(ROOT / "bundled-plugin"), "bundled-plugin"),
        (str(ROOT / "payload"), "payload"),
        (str(ROOT / "release-assets"), "release-assets"),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
a.datas = [entry for entry in a.datas if '__pycache__' not in entry[0] and not entry[0].endswith('.pyc')]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='离线战局控制台',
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
