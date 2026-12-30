"""Reads the game's own records through mEdit. A mod's copy never counts: a plan ships to players with other mods."""
import json
from collections.abc import Collection, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import medit

from plan import (
    EMPTY,
    FRAMEWORK,
    RARE,
    SCRAP_FILTER,
    Blueprint,
    Cell,
    Game,
    JsonRecord,
    PlanError,
    grid_of,
)

MASTERS = (
    'Fallout4.esm', 'DLCRobot.esm', 'DLCworkshop01.esm', 'DLCCoast.esm', 'DLCworkshop02.esm', 'DLCworkshop03.esm', 'DLCNukaWorld.esm')
NAMES: dict[str, str] = {name.lower(): name for name in MASTERS}
CHILDREN = frozenset({'Temporary', 'Persistent', 'Landscape', 'NavigationMeshes'})
BATCH = 800
PLACED_OBJECT = 'refr'


@dataclass(frozen=True)
class Found:
    record_type: str
    body: JsonRecord


def _listed(values: Iterable[str]) -> str:
    return ', '.join("'" + value.replace("'", "''") + "'" for value in values)


def origin(form_key: str) -> str:
    return form_key.partition(':')[2]


def originals(form_keys: Collection[str]) -> dict[str, Found]:
    """Each record as the plugin that defines it holds it."""
    keys = sorted(form_keys)
    return {
        row['form_key']: Found(row['record_type'], json.loads(row['body']))
        for start in range(0, len(keys), BATCH)
        for row in medit.select(
            f'SELECT form_key, record_type, body FROM records WHERE form_key IN ({_listed(keys[start:start + BATCH])}) '
            f'AND plugin IN ({_listed({origin(key) for key in keys})}) AND form_key_plugin = plugin')}


def _of_type(record_type: str) -> list[JsonRecord]:
    return [json.loads(row['body']) for row in medit.select(
        f"SELECT body FROM records WHERE record_type = '{record_type}' AND plugin IN ({_listed(MASTERS)})")]


def workshop_recipes() -> dict[str, JsonRecord]:
    """The recipe that builds each object, else the one that scraps it."""
    with ThreadPoolExecutor() as reads:
        form_lists, recipes = reads.map(_of_type, ('flst', 'cobj'))
    lists = {held['FormKey']: held.get('Items') or [] for held in form_lists}
    found: dict[str, JsonRecord] = {}
    for recipe in recipes:
        created = recipe.get('CreatedObject')
        for made in lists.get(created, [created]):
            if made and (made not in found or is_scrap(found[made]) and not is_scrap(recipe)):
                found[made] = recipe
    return found


def is_scrap(recipe: JsonRecord) -> bool:
    return SCRAP_FILTER in (recipe.get('Categories') or [])


def _cell(key: str) -> Cell:
    body = medit.read(origin(key), key)
    x, y = map(int, body['Grid']['Point'].split(','))
    return Cell(
        {name: value for name, value in body.items() if name not in CHILDREN}, (x, y),
        frozenset(held['Reference'] for held in body.get('CombinedMeshReferences') or []))


def settlement_cells(blueprint: Blueprint) -> tuple[Cell, ...]:
    """The exterior cells that share the workbench cell's location, and each other cell that the blueprint builds in."""
    header_cell = blueprint.header_cell
    plugin = origin(header_cell)
    location = medit.read(plugin, header_cell).get('Location')
    if location is None:
        raise PlanError(f'{header_cell} has no location, so its settlement is unknown.')
    grids = {grid_of(position) for position in (blueprint.workshop_position, *(item.position for item in blueprint.items))}
    in_settlement = ' OR '.join([f"""body LIKE '%"Location": "{location}"%'""", *(f"""body LIKE '%"Point": "{x}, {y}"%'""" for x, y in sorted(grids))])
    found = [row['form_key'] for row in medit.select(
        f"SELECT form_key FROM records WHERE record_type = 'cell' AND plugin = '{plugin}' AND ({in_settlement})")]
    # Interiors can share the location, and each worldspace has a cell at the same grid.
    rows = medit.select(
        f"SELECT child FROM holdings WHERE plugin = '{plugin}' AND parent = '{worldspace_key(header_cell)}' AND child IN ({_listed(found)})")
    with ThreadPoolExecutor() as reads:
        return tuple(sorted(reads.map(_cell, [row['child'] for row in rows]), key=lambda cell: cell.grid))


def worldspace_key(cell: str) -> str:
    [row] = medit.select(f"SELECT parent FROM holdings WHERE plugin = '{origin(cell)}' AND child = '{cell}'")
    return row['parent']


def worldspace_of(cell: str) -> JsonRecord:
    key = worldspace_key(cell)
    return medit.read(origin(key), key)


def read_game(blueprint: Blueprint, hide: Collection[str]) -> Game:
    with ThreadPoolExecutor() as reads:
        reading_bases = reads.submit(originals, {item.base for item in blueprint.items})
        reading_components = reads.submit(_of_type, 'cmpo')
        reading_recipes = reads.submit(workshop_recipes)
        reading_cells = reads.submit(settlement_cells, blueprint)
        reading_hidden = reads.submit(originals, hide)
    bases = reading_bases.result()
    if missing := {item.base for item in blueprint.items} - bases.keys():
        raise PlanError(f'No game plugin holds {", ".join(sorted(missing))}.')
    hidden = reading_hidden.result()
    if unknown := set(hide) - hidden.keys():
        raise PlanError(f'No game plugin holds {", ".join(sorted(unknown))}, which plan.toml hides.')
    if others := sorted(key for key, found in hidden.items() if found.record_type != PLACED_OBJECT):
        raise PlanError(f'{", ".join(others)} is no placed object, so a plan cannot hide it.')
    components = {held['FormKey']: held for held in reading_components.result()}
    return Game(
        types={key: found.record_type for key, found in bases.items()}, bases={key: found.body for key, found in bases.items()},
        recipes=reading_recipes.result(), components={held['ScrapItem']: key for key, held in components.items() if 'ScrapItem' in held},
        rare=frozenset(key for key, held in components.items() if held.get('ModScrapScalar') == RARE), cells=reading_cells.result(),
        empties={row['editor_id']: row['form_key'] for row in medit.select(
            f"SELECT editor_id, form_key FROM records WHERE plugin = '{FRAMEWORK}' AND record_type = 'cont' AND suffix(editor_id, '{EMPTY}')")},
        hidden={key: found.body for key, found in hidden.items()})


def originals_in(cells: Iterable[Cell]) -> dict[str, JsonRecord]:
    """The placed references that the game shows in the cells. The worldspace's persistent ones, such as doors, are not among them."""
    parents = _listed(cell.body['FormKey'] for cell in cells)
    keys = {row['child'] for row in medit.select(
        f"SELECT child FROM holdings WHERE parent IN ({parents}) AND plugin IN ({_listed(MASTERS)}) AND slot = 'Temporary'")}
    return {
        key: found.body for key, found in originals(keys).items()
        if found.record_type == PLACED_OBJECT and 'InitiallyDisabled' not in (found.body.get('Fallout4MajorRecordFlags') or [])
        and 'EnableParent' not in found.body}
