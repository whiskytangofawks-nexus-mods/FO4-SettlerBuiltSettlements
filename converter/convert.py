"""Writes a plan's plugin source from its blueprint. Arguments: the folders under blueprints/ to convert."""
import json
import logging
import shutil
import sys
from pathlib import Path

from game import NAMES, read_game, worldspace_of
from plan import JsonRecord, Plan, Settings, make_plan, read_blueprint, read_settings

SOURCE = Path(__file__).resolve().parents[1] / 'plugin-source'
SPRIGGIT = {'PackageName': 'Spriggit.Json.Fallout4', 'Version': '0.42.0'}
PARTIAL_FORM = {'MajorRecordFlagsRaw': 0x4000, 'Fallout4MajorRecordFlags': ['0x4000'], 'MajorFlags': ['PartialForm']}
RECORD, GROUP = 'RecordData.json', 'GroupRecordData.json'
CELLS_IN_BLOCK, CELLS_IN_SUB_BLOCK = 32, 8

log = logging.getLogger('convert')


def _file_name(record: JsonRecord) -> str:
    key = record['FormKey'].replace(':', '_')
    return f'{record["EditorID"]} - {key}' if record.get('EditorID') else key


def _group(size: int, grid: tuple[int, int], group_type: str) -> tuple[str, JsonRecord]:
    x, y = grid[0] // size, grid[1] // size
    group = {name: number for name, number in (('BlockNumberY', y), ('BlockNumberX', x)) if number}
    return f'{x}, {y}', group | {'GroupType': group_type}


def files(plan: Plan, settings: Settings, worldspace: JsonRecord) -> dict[Path, JsonRecord]:
    """Each file of the plugin source, by its path in the plugin's folder."""
    world = Path('Worldspaces', _file_name(worldspace))
    found: dict[Path, JsonRecord] = {
        Path(RECORD): {
            'SpriggitSource': SPRIGGIT, 'ModKey': settings.plugin, 'GameRelease': 'Fallout4', 'ModHeader': {'Flags': ['Small']}},
        Path('spriggit-meta.json'): {**SPRIGGIT, 'Release': 'Fallout4', 'ModKey': settings.plugin},
        world / RECORD: {'FormKey': worldspace['FormKey'], 'EditorID': worldspace['EditorID'], **PARTIAL_FORM}}
    for folder, records in (
            ('Activators', (plan.activator,)), ('ConstructibleObjects', (plan.recipe,)), ('Containers', plan.containers)):
        found |= {Path(folder, f'{_file_name(record)}.json'): record for record in records}
    for cell, children in plan.cells:
        block, block_group = _group(CELLS_IN_BLOCK, cell.grid, 'ExteriorCellBlock')
        sub_block, sub_block_group = _group(CELLS_IN_SUB_BLOCK, cell.grid, 'ExteriorCellSubBlock')
        found[world / block / GROUP] = block_group
        found[world / block / sub_block / GROUP] = sub_block_group
        found[world / block / sub_block / _file_name(cell.body) / RECORD] = cell.body | {'Temporary': list(children)}
    return found


def convert(folder: Path) -> None:
    blueprint, settings = read_blueprint(folder / 'blueprint.json', NAMES), read_settings(folder / 'plan.toml')
    game = read_game(blueprint, settings.hide)
    plan = make_plan(blueprint, settings, game)
    written = files(plan, settings, worldspace_of(blueprint.header_cell))
    target = SOURCE / settings.plugin
    if target.exists():
        shutil.rmtree(target)
    for path, record in written.items():
        (target / path).parent.mkdir(parents=True, exist_ok=True)
        (target / path).write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding='utf-8')
    for item, reason in plan.dropped:
        log.info('Left out item %d, %s: %s', item.index, game.bases[item.base]['EditorID'], reason)
    log.info('%s: %d records in %d cells, %d originals hidden, components %s', settings.plugin, sum(len(held) for _, held in plan.cells),
             len(plan.cells), len(settings.hide), {held['Component']: held['Count'] for held in plan.recipe['Components']})


def main() -> None:
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    for folder in sys.argv[1:]:
        convert(Path(folder))


if __name__ == '__main__':
    main()
