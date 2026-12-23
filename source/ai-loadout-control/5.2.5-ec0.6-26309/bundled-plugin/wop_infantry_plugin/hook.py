"""Install the infantry-scenario patches when the backend's infantry module loads.

Imported by ``runner.py`` before the backend is touched: it does not import the
backend itself, so the server starts exactly as before and the plugin only
attaches when ``backend.infantry`` is actually imported.
"""
import importlib
import importlib.abc
import sys
import traceback

from wop_infantry_plugin import patcher

_TARGET = 'infantry'


class _InstallLoader(importlib.abc.Loader):
    def __init__(self, wrapped):
        self._wrapped = wrapped

    def create_module(self, spec):
        return self._wrapped.create_module(spec)

    def exec_module(self, module):
        self._wrapped.exec_module(module)
        try:
            _install(module)
        except Exception:  # noqa: BLE001 - a broken patch must not break the server
            patcher._log('patch installation failed\n' + traceback.format_exc())


def _install(module):
    required = ('make_match', 'selection', 'ERA_DATA', 'EVENT_ID', '_load_deployment')
    missing = [name for name in required if not hasattr(module, name)]
    if missing:
        patcher._log(f'infantry module lacks {missing}; plugin left inactive')
        return
    patcher.install(module)


class _InstallFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname != _TARGET:
            return None
        for finder in sys.meta_path:
            if finder is self or not hasattr(finder, 'find_spec'):
                continue
            spec = finder.find_spec(fullname, path, target)
            if spec is not None:
                spec.loader = _InstallLoader(spec.loader)
                return spec
        return None


def install():
    if _TARGET in sys.modules:
        _install(sys.modules[_TARGET])
        return
    if any(isinstance(finder, _InstallFinder) for finder in sys.meta_path):
        return
    sys.meta_path.insert(0, _InstallFinder())
    patcher._log('import hook armed for backend infantry module')
