"""Start the local profile service with the infantry-scenario patches installed.

The bundled Python is embedded (``python314._pth`` with ``isolated=1`` and
``no_site=1``), so ``PYTHONPATH``/``sitecustomize`` are ignored. This runner is the
supported injection point: it puts the plugin and ``backend`` on ``sys.path``,
installs the import hook, imports the backend's ``infantry`` module through it,
then runs the stock ``service.py`` unchanged.

Command line mirrors ``backend/service.py`` (``--data``, ``--catalog``, ``--port``,
``--native-login``, ``--account-root``) so the stock launcher's health probe can
reuse the process.
"""
import argparse
import sys
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent      # ...\wop_infantry_plugin
PLUGIN_ROOT = PACKAGE_DIR.parent                    # ...\redekr's fix\infantry-plugin
BACKEND = PLUGIN_ROOT / '..' / '..' / 'backend'


def _bootstrap():
    # ``python <script>`` puts the script's own directory on sys.path[0], not its
    # parent, so the package is only importable after adding the plugin root.
    for entry in (str(PLUGIN_ROOT), str(BACKEND.resolve())):
        if entry not in sys.path:
            sys.path.insert(0, entry)
    from wop_infantry_plugin import hook

    hook.install()


def main(argv=None):
    _bootstrap()
    import infantry  # noqa: F401 - imported so the hook can wrap it
    import service

    if not getattr(infantry, '__file_plugin_patched__', False):
        # Importing service must never be blocked by a failed patch.
        print('infantry-scenario plugin: patch not applied; running stock service', file=sys.stderr)

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--catalog', type=Path, required=True)
    parser.add_argument('--port', type=int, default=43173)
    parser.add_argument('--native-login', action='store_true')
    parser.add_argument('--account-root', type=Path)
    args = parser.parse_args(argv)
    service.serve(args.data, args.catalog, args.port, args.native_login, args.account_root)


if __name__ == '__main__':
    main()
