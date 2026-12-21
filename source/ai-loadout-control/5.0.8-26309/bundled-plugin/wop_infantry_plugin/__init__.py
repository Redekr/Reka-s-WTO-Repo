"""WOP infantry-scenario plugin (runtime patches, no game files modified).

Entry points
------------
* ``runner.py``  – start the local profile service with the patches installed.
* ``cli.py``     – validate / enable-disable the stored scenario.
* ``tools/InfantryScenarioLauncher/`` – the player-facing launcher.

The plugin never imports the game backend at module import time; the runner adds
``backend`` to ``sys.path`` and installs the patches before importing ``service``.
"""
__version__ = '1.4.1'
