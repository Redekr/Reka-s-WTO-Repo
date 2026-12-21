"""Run the unchanged bundled engine with the selected installation's state."""
from pathlib import Path
import sys

ENGINE = Path(__file__).resolve().parent / 'patchloader' / 'WOP-PatchLoader' / '3.0.0-26309'


def bind(state):
    state = Path(state).resolve()
    sys.path.insert(0, str(ENGINE))
    import wop_patch as wop
    import wop_profile
    for mod in (wop, wop_profile):
        if Path(mod.__file__).resolve().parent != ENGINE:
            raise RuntimeError('无法加载内置 PatchLoader 模块')
    # WOP resolves patch references against TOOL_DIR.parent, not cwd.
    wop.TOOL_DIR = state
    wop.BASELINE_DIR = state / 'baselines'
    wop.BASELINE_STATE = state / 'baselines.json'
    wop.STATE_FILE = state / 'patches.json'
    wop.ROOT_SETTING = state / 'wop-root.txt'
    wop.BUILTIN_DIR = state / 'builtin'
    return wop


if __name__ == '__main__':
    raise SystemExit(bind(sys.argv[1]).main(sys.argv[2:]))
