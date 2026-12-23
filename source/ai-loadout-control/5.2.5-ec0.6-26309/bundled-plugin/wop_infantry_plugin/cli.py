"""Command-line helpers for the infantry-scenario plugin.

Usage:
  py wop_infantry_plugin/cli.py status
  py wop_infantry_plugin/cli.py validate
  py wop_infantry_plugin/cli.py disable
  py wop_infantry_plugin/cli.py describe

Exit code 0 on success, 1 with a message on validation failure.
"""
import json
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

from wop_infantry_plugin import scenario  # noqa: E402


def catalog():
    return json.loads((scenario.PROJECT_ROOT / 'data/unit-catalog.json').read_text('utf8'))['units']


def map_bases(map_id):
    row = scenario.MAPS[map_id]
    deployment = json.loads((scenario.PROJECT_ROOT / row['data_dir'] / 'deployment.json').read_text('utf8'))
    return deployment['bases']


def validated(config):
    return scenario.validate(config, catalog(), map_bases=map_bases(config['mapId']))


def status():
    config = scenario.load_config()
    if config is None:
        return {'configPresent': False, 'enabled': False, 'summary': '未找到场景配置，后端使用原版固定步兵入口。'}
    result = validated(config)
    summary = scenario.describe(result) if result['enabled'] else (
        f'{scenario.MAPS[result["mapId"]]["label"]} · {result["era"]}（已保存但未启用）')
    plugin = {}
    status_path = PLUGIN_ROOT / 'status.json'
    if status_path.is_file():
        try:
            plugin = json.loads(status_path.read_text(encoding='utf8'))
        except ValueError:
            plugin = {}
    return {'configPresent': True, 'enabled': result['enabled'], 'summary': summary,
            'pluginInstalled': bool(plugin.get('installed')),
            'pluginApplied': plugin.get('applied', 0),
            'pluginError': plugin.get('lastError'),
            'config': result}


def disable():
    config = scenario.load_config() or scenario.default_config()
    config['enabled'] = False
    scenario.save_config(config)
    return {'configPresent': True, 'enabled': False, 'summary': '自定义场景已关闭。'}


def main(argv):
    command = argv[1] if len(argv) > 1 else 'status'
    explicit = Path(argv[2]) if len(argv) > 2 else None
    try:
        if command == 'status':
            payload = status()
        elif command == 'validate':
            config = scenario.load_config(explicit)
            if config is None:
                payload = {'configPresent': False, 'enabled': False,
                           'summary': '未找到场景配置；原版行为。'}
            else:
                result = validated(config)
                payload = {'configPresent': True, 'enabled': result['enabled'],
                           'summary': scenario.describe(result)}
        elif command == 'disable':
            payload = disable()
        elif command == 'describe':
            config = scenario.load_config() or scenario.default_config()
            payload = {'summary': scenario.describe(validated(config)),
                       'maps': scenario.MAPS, 'eras': scenario.ERAS,
                       'times': scenario.TIMES, 'weathers': scenario.WEATHERS}
        else:
            print(f'未知命令：{command}', file=sys.stderr)
            return 1
    except scenario.ScenarioError as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
