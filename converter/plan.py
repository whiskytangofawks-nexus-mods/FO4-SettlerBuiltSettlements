"""The rules that turn a Transfer Settlements blueprint into a plan's records."""
import json
import math
import struct
import tomllib
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

JsonRecord = dict[str, Any]
Point = tuple[float, float, float]

FRAMEWORK = 'SettlerBuiltSettlements.esp'
CELL_SIZE = 4096
MARKER, SUPPLIES, RECIPE = 0x800, 0x801, 0x802
FIRST_CONTAINER, FIRST_ITEM = 0x803, 0x820
LAST_SMALL_ID = 0xFFF
X_MARKER = '00003B:Fallout4.esm'
WORKSHOP_ITEM = '054BA6:Fallout4.esm'
WORKBENCH = '091FD4:Fallout4.esm'
POWER_CONNECTION = '054BA4:Fallout4.esm'
POWER_VALUES = frozenset({'00032E:Fallout4.esm', '24A03A:Fallout4.esm'})
VENDOR_INCOME = '10C847:Fallout4.esm'
# The menu's own Special, and Building Supplies, which only a patch to the main menu shows.
MENUS = ('11FBD3:Fallout4.esm', f'000F9A:{FRAMEWORK}')
SCRAP_FILTER = '106D8F:Fallout4.esm'
RARE = '2074A6:Fallout4.esm'
CONTAINER = 'cont'
EMPTY = '_empty'
HAVOK_TYPES = frozenset({CONTAINER, 'mstt', 'misc', 'alch', 'ligh'})
INITIALLY_DISABLED = {'MajorRecordFlagsRaw': 0x800, 'Fallout4MajorRecordFlags': ['InitiallyDisabled']}
DESCRIPTION = 'Supplies for your settlers to build a larger settlement.'
# A smaller amount is not worth a trip to fetch.
LEAST_COUNT = 5
# A shorter turn or move is invisible, and the codec writes one with an exponent.
NEGLIGIBLE = 1e-4
NOWHERE = '0, 0, 0'


class PlanError(Exception):
    """The blueprint and its settings cannot make a plan."""


@dataclass(frozen=True)
class Item:
    index: int
    base: str
    position: Point
    degrees: Point
    scale: float
    player_built: bool
    turret: bool


@dataclass(frozen=True)
class Blueprint:
    workshop: str
    workshop_position: Point
    header_cell: str
    items: tuple[Item, ...]


@dataclass(frozen=True)
class Settings:
    """A plan's plan.toml: drop holds the index of each blueprint item to leave out, hide the FormKey of each original to hide."""
    name: str
    drop: frozenset[int] = frozenset()
    hide: tuple[str, ...] = ()
    components: Mapping[str, int] = field(default_factory=dict)

    @property
    def plugin(self) -> str:
        return f'SBS - {self.name}.esp'


@dataclass(frozen=True)
class Cell:
    """An exterior cell as its master holds it, without its child records."""
    body: JsonRecord
    grid: tuple[int, int]
    precombined: frozenset[str]


@dataclass(frozen=True)
class Game:
    """What the game's own plugins, and no mod, say of the things a plan names."""
    types: Mapping[str, str]
    bases: Mapping[str, JsonRecord]
    recipes: Mapping[str, JsonRecord]
    components: Mapping[str, str]
    rare: frozenset[str]
    cells: tuple[Cell, ...]
    empties: Mapping[str, str]
    hidden: Mapping[str, JsonRecord]


@dataclass(frozen=True)
class Plan:
    activator: JsonRecord
    recipe: JsonRecord
    containers: tuple[JsonRecord, ...]
    cells: tuple[tuple[Cell, tuple[JsonRecord, ...]], ...]
    dropped: tuple[tuple[Item, str], ...]


def form_key(plugin: str, hex_id: str, names: Mapping[str, str]) -> str:
    return f'{hex_id.upper()}:{names.get(plugin.lower(), plugin)}'


def _point(entry: JsonRecord, prefix: str) -> Point:
    return entry[f'{prefix}X'], entry[f'{prefix}Y'], entry[f'{prefix}Z']


def read_blueprint(path: Path, names: Mapping[str, str]) -> Blueprint:
    """names spells each plugin as the game does, by its lower-case name: blueprints vary in case."""
    text = json.loads(path.read_text(encoding='utf-8'))
    header, workshop = text['header'], text['workshop']
    items = tuple(
        Item(
            index=entry['idx'], base=form_key(entry['plugin_name'], entry['FormID'], names), position=_point(entry, 'pos'),
            degrees=_point(entry, 'rot'), scale=entry['Scale'], player_built=bool(entry['isCreated']), turret=bool(entry['isTurret']))
        for entry in text['items'])
    return Blueprint(
        workshop=form_key(workshop['plugin'], workshop['id'], names), workshop_position=_point(workshop, 'pos'),
        header_cell=form_key(header['cell_plugin'], header['cell_id'], names), items=items)


def read_settings(path: Path) -> Settings:
    text = tomllib.loads(path.read_text(encoding='utf-8'))
    return Settings(
        name=text['name'], drop=frozenset(text.get('drop', [])), hide=tuple(text.get('hide', [])), components=text.get('components', {}))


def grid_of(position: Point) -> tuple[int, int]:
    return math.floor(position[0] / CELL_SIZE), math.floor(position[1] / CELL_SIZE)


def reason_to_drop(item: Item, base: JsonRecord, settings: Settings) -> str | None:
    """Progression stays with the player, so a plan holds no workbench, shop or turret, and nothing that needs wiring."""
    keywords = set(base.get('Keywords') or [])
    values = {held.get('ActorValue') for held in base.get('Properties') or []}
    if item.index in settings.drop:
        return 'plan.toml drops it'
    if not item.player_built:
        return 'an original that the player moved'
    if item.turret:
        return 'a turret'
    if WORKBENCH in keywords:
        return 'a workbench'
    if VENDOR_INCOME in values:
        return 'a shop'
    if POWER_CONNECTION in keywords or values & POWER_VALUES:
        return 'powered'
    return None


def _single(value: float) -> float:
    return struct.unpack('f', struct.pack('f', value))[0]


def _number(value: float) -> str:
    """The fewest digits that name the value as the plugin stores it, in 32 bits. A compile refuses any other spelling."""
    stored = _single(value)
    if abs(stored) < NEGLIGIBLE:
        return '0'
    # Nine digits always name a 32-bit value.
    digits = next((digits for digits in range(1, 9) if _single(float(f'{stored:.{digits}g}')) == stored), 9)
    return f'{Decimal(f"{stored:.{digits}g}"):f}'


def _numbers(values: Iterable[float]) -> str:
    return ', '.join(map(_number, values))


def _standing(position: Point, degrees: Point = (0.0, 0.0, 0.0)) -> JsonRecord:
    where = {'Position': _numbers(position), 'Rotation': _numbers(map(math.radians, degrees))}
    # A compile refuses a value that is the format's default.
    return {name: numbers for name, numbers in where.items() if numbers != NOWHERE}


def _waits_for_marker(plugin: str, *flags: str) -> JsonRecord:
    parent: JsonRecord = {'Reference': f'{MARKER:06X}:{plugin}'}
    return parent | ({'Flags': list(flags)} if flags else {}) | {'Unknown': '0x000000'}


def placed(item: Item, base: str, base_type: str, plugin: str, workshop: str) -> JsonRecord:
    record: JsonRecord = {
        'MutagenObjectType': 'PlacedObject', 'FormKey': f'{FIRST_ITEM + item.index:06X}:{plugin}', **INITIALLY_DISABLED}
    if base_type in HAVOK_TYPES:
        record['VirtualMachineAdapter'] = {'Scripts': [{'Name': 'DefaultDisableHavokOnLoad'}]}
    record['Base'] = base
    if item.scale != 1:
        record['Scale'] = item.scale
    return record | {
        'EnableParent': _waits_for_marker(plugin),
        'LinkedReferences': [{'KeywordOrReference': WORKSHOP_ITEM, 'Reference': workshop}],
        **_standing(item.position, item.degrees)}


def hidden(original: JsonRecord, plugin: str) -> JsonRecord:
    return {'MutagenObjectType': 'PlacedObject'} | original | {'EnableParent': _waits_for_marker(plugin, 'SetEnableStateToOppositeOfParent')}


def cost(built: Iterable[str], removed: Iterable[str], game: Game, settings: Settings) -> dict[str, int]:
    """A quarter of what the player would spend, less what the hidden originals scrap for; half for a rare component."""
    total: Counter[str] = Counter()
    for bases, sign in ((built, 1), (removed, -1)):
        for base in bases:
            recipe = game.recipes.get(base)
            if recipe is None:
                continue
            share = 2 if SCRAP_FILTER in (recipe.get('Categories') or []) else 1
            for held in recipe.get('Components') or []:
                component = game.components.get(held['Component'], held['Component'])
                total[component] += sign * share * held['Count']
    counts = {component: count // (2 if component in game.rare else 4) for component, count in total.items()}
    counts = {component: count for component, count in counts.items() if count >= LEAST_COUNT} | dict(settings.components)
    return {component: count for component, count in sorted(counts.items()) if count > 0}


def _condition(function: str, record: str, value: float, *flags: str) -> JsonRecord:
    condition: JsonRecord = {'MutagenObjectType': 'ConditionFloat'}
    if flags:
        condition['Flags'] = list(flags)
    if value:
        condition['ComparisonValue'] = value
    return condition | {'Data': {'MutagenObjectType': 'FunctionConditionData', 'Function': function, 'ParameterOneRecord': record}}


def _english(text: str) -> JsonRecord:
    return {'TargetLanguage': 'English', 'Value': text}


def _activator(settings: Settings) -> JsonRecord:
    return {
        'FormKey': f'{SUPPLIES:06X}:{settings.plugin}', **INITIALLY_DISABLED, 'EditorID': f'{settings.name}_SettlementSupplies',
        'VirtualMachineAdapter': {'Scripts': [{'Name': 'SettlementAutoBuildSupplies', 'Properties': [{
            'MutagenObjectType': 'ScriptObjectProperty', 'Name': 'EnableParentRef', 'Object': f'{MARKER:06X}:{settings.plugin}'}]}]},
        'ObjectBounds': {'First': '-96, -122, 0', 'Second': '103, 112, 128'}, 'Name': _english('Settlement Building Supplies'),
        'Model': {'File': 'DLC03\\SetDressing\\FishNets\\FishNetFallenCrates01.nif'}, 'MarkerColor': '#00CC4C33', 'Flags': []}


def _recipe(settings: Settings, counts: Mapping[str, int], cells: Iterable[Cell]) -> JsonRecord:
    supplies = f'{SUPPLIES:06X}:{settings.plugin}'
    return {
        'FormKey': f'{RECIPE:06X}:{settings.plugin}', 'EditorID': f'workshop_co_{settings.name}', 'PickUpSound': '02B012:Fallout4.esm',
        'PutDownSound': '02B012:Fallout4.esm', 'Components': [{'Component': held, 'Count': count} for held, count in counts.items()],
        'Description': _english(DESCRIPTION),
        'Conditions': [
            _condition('GetWorkshopObjectCount', supplies, 0),
            *(_condition('GetInCell', cell.body['FormKey'], 1.0, 'OR') for cell in cells)],
        'CreatedObject': supplies, 'WorkbenchKeyword': '05A0C8:Fallout4.esm', 'Categories': [*MENUS],
        'CreatedObjectCounts': [{'Count': 1, 'Priority': 200}]}


def make_plan(blueprint: Blueprint, settings: Settings, game: Game) -> Plan:
    cells = {cell.grid: cell for cell in game.cells}
    children: dict[tuple[int, int], list[JsonRecord]] = {grid: [] for grid in cells}
    plugin = settings.plugin

    def put(grid: tuple[int, int], record: JsonRecord) -> None:
        if grid not in children:
            raise PlanError(f'{record["FormKey"]} is in the cell at {grid}, outside the settlement.')
        children[grid].append(record)

    put(grid_of(blueprint.workshop_position), {
        'MutagenObjectType': 'PlacedObject', 'FormKey': f'{MARKER:06X}:{plugin}', **INITIALLY_DISABLED, 'Base': X_MARKER,
        **_standing(blueprint.workshop_position)})
    containers: dict[str, JsonRecord] = {}
    dropped, built = [], []
    for item in blueprint.items:
        if FIRST_ITEM + item.index > LAST_SMALL_ID:
            raise PlanError(f'Item {item.index} is past the last FormID of a small plugin.')
        base = game.bases[item.base]
        if reason := reason_to_drop(item, base, settings):
            dropped.append((item, reason))
            continue
        shown = item.base
        if game.types[item.base] == CONTAINER:
            name = base['EditorID'] + EMPTY
            shown = game.empties.get(name) or containers.setdefault(name, {
                **{key: value for key, value in base.items() if key != 'Items'},
                'FormKey': f'{FIRST_CONTAINER + len(containers):06X}:{plugin}', 'EditorID': name})['FormKey']
        built.append(item.base)
        put(grid_of(item.position), placed(item, shown, game.types[item.base], plugin, blueprint.workshop))
    if FIRST_CONTAINER + len(containers) > FIRST_ITEM:
        raise PlanError('The plan needs more new containers than their FormIDs allow.')
    precombined = frozenset().union(*(cell.precombined for cell in game.cells))
    for key in settings.hide:
        if key in precombined:
            raise PlanError(f'{key} is in a precombined mesh, which stays visible when the reference is hidden.')
        original = game.hidden[key]
        x, y, z = map(float, original['Position'].split(','))
        put(grid_of((x, y, z)), hidden(original, plugin))
    counts = cost(built, (game.hidden[key]['Base'] for key in settings.hide), game, settings)
    return Plan(
        activator=_activator(settings), recipe=_recipe(settings, counts, game.cells), containers=tuple(containers.values()),
        cells=tuple((cell, tuple(children[cell.grid])) for cell in game.cells if children[cell.grid]), dropped=tuple(dropped))
