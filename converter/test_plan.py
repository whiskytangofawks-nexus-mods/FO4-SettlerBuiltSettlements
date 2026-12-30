import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from convert import files
from plan import (
    CONTAINER,
    POWER_CONNECTION,
    SCRAP_FILTER,
    VENDOR_INCOME,
    WORKBENCH,
    Blueprint,
    Cell,
    Game,
    Item,
    JsonRecord,
    PlanError,
    Settings,
    make_plan,
    read_blueprint,
)

WALL, TRUNK, STOVE = '000001:Fallout4.esm', '000002:Fallout4.esm', '000003:Fallout4.esm'
WOOD, WOOD_SCRAP, CRYSTAL = '000010:Fallout4.esm', '000011:Fallout4.esm', '000012:Fallout4.esm'
RUBBLE = '000020:Fallout4.esm'
SETTINGS = Settings('Farm')
HERE = Cell({'FormKey': '000030:Fallout4.esm', 'EditorID': 'Farm01'}, (0, 0), frozenset())
EDGE = Cell({'FormKey': '000031:Fallout4.esm'}, (1, 0), frozenset())


def item(index: int = 0, base: str = WALL, **changes: Any) -> Item:
    return replace(Item(index, base, (100.0, 200.0, 3.5), (0.0, 0.0, 180.0), 1.0, True, False), **changes)


def blueprint(*items: Item) -> Blueprint:
    return Blueprint('000040:Fallout4.esm', (10.0, 10.0, 0.0), HERE.body['FormKey'], items)


def recipe(component: str, count: int, *categories: str) -> JsonRecord:
    return {'Components': [{'Component': component, 'Count': count}], 'Categories': list(categories)}


def game(**changes: Any) -> Game:
    return replace(Game(
        types={WALL: 'stat', TRUNK: CONTAINER, STOVE: 'furn'},
        bases={WALL: {'EditorID': 'Wall'}, TRUNK: {'EditorID': 'Trunk', 'Items': [{}]}, STOVE: {'EditorID': 'Stove'}},
        recipes={WALL: recipe(WOOD_SCRAP, 40), RUBBLE: recipe(WOOD, 10, SCRAP_FILTER)}, components={WOOD_SCRAP: WOOD},
        rare=frozenset({CRYSTAL}), cells=(HERE, EDGE), empties={},
        hidden={RUBBLE: {'FormKey': RUBBLE, 'Base': RUBBLE, 'Position': '1, 2, 3'}}), **changes)


def components(plan_recipe: JsonRecord) -> dict[str, int]:
    return {held['Component']: held['Count'] for held in plan_recipe['Components']}


def test_a_built_item_waits_for_the_marker_and_belongs_to_the_workbench() -> None:
    [(cell, [marker, wall])] = make_plan(blueprint(item(7)), SETTINGS, game()).cells
    assert cell is HERE
    assert marker['FormKey'] == '000800:SBS - Farm.esp'
    assert wall['FormKey'] == '000827:SBS - Farm.esp'
    assert wall['EnableParent'] == {'Reference': marker['FormKey'], 'Unknown': '0x000000'}
    assert wall['LinkedReferences'] == [{'KeywordOrReference': '054BA6:Fallout4.esm', 'Reference': '000040:Fallout4.esm'}]
    assert (wall['Position'], wall['Rotation']) == ('100, 200, 3.5', '0, 0, 3.1415927')


def test_a_position_has_the_digits_that_the_plugin_stores() -> None:
    held = item(position=(1187.0999755859375, 1930.86718, -0.00001), degrees=(0.2, 0.0, 251.94789))
    [(_, [_, wall])] = make_plan(blueprint(held), SETTINGS, game()).cells
    assert (wall['Position'], wall['Rotation']) == ('1187.1, 1930.8672, 0', '0.0034906585, 0, 4.3973203')


def test_an_unturned_item_has_no_rotation() -> None:
    [(_, [_, wall])] = make_plan(blueprint(item(degrees=(0.0, 0.0, 0.0))), SETTINGS, game()).cells
    assert 'Rotation' not in wall


def test_the_recipe_shows_in_every_cell_of_the_settlement_until_it_is_built() -> None:
    first, *cells = make_plan(blueprint(item()), SETTINGS, game()).recipe['Conditions']
    assert (first['Data']['Function'], first.get('ComparisonValue')) == ('GetWorkshopObjectCount', None)
    assert [(held['Data']['ParameterOneRecord'], held['Flags']) for held in cells] == [
        ('000030:Fallout4.esm', ['OR']), ('000031:Fallout4.esm', ['OR'])]


@pytest.mark.parametrize(('base', 'changes'), [
    ({'Keywords': [WORKBENCH]}, {}),
    ({'Keywords': [POWER_CONNECTION]}, {}),
    ({'Properties': [{'ActorValue': WOOD}, {'ActorValue': VENDOR_INCOME}]}, {}),
    ({}, {'turret': True}),
    ({}, {'player_built': False}),
])
def test_a_plan_leaves_out_progression_and_moved_originals(base: JsonRecord, changes: dict[str, Any]) -> None:
    held = item(base=STOVE, **changes)
    plan = make_plan(blueprint(held), SETTINGS, game(bases={STOVE: {'EditorID': 'Stove', **base}}))
    assert [left for left, _ in plan.dropped] == [held]
    assert [len(children) for _, children in plan.cells] == [1]


def test_settings_drop_an_item_and_replace_a_component() -> None:
    settings = Settings('Farm', drop=frozenset({1}), components={CRYSTAL: 9})
    plan = make_plan(blueprint(item(0), item(1)), settings, game())
    assert [left.index for left, _ in plan.dropped] == [1]
    assert components(plan.recipe) == {WOOD: 10, CRYSTAL: 9}


def test_a_container_is_the_frameworks_empty_one_or_a_new_one() -> None:
    items = blueprint(item(0, TRUNK), item(1, TRUNK))
    plan = make_plan(items, SETTINGS, game())
    [made] = plan.containers
    assert (made['EditorID'], 'Items' in made) == ('Trunk_empty', False)
    assert [held['Base'] for held in plan.cells[0][1][1:]] == [made['FormKey']] * 2
    known = make_plan(items, SETTINGS, game(empties={'Trunk_empty': '000816:SettlerBuiltSettlements.esp'}))
    assert not known.containers


def test_a_hidden_original_shows_until_the_plan_is_built_and_lowers_the_cost() -> None:
    plan = make_plan(blueprint(item(0), item(1)), Settings('Farm', hide=(RUBBLE,)), game())
    [(_, children)] = plan.cells
    assert (children[-1]['MutagenObjectType'], children[-1]['FormKey']) == ('PlacedObject', RUBBLE)
    assert children[-1]['EnableParent']['Flags'] == ['SetEnableStateToOppositeOfParent']
    assert components(plan.recipe) == {WOOD: (80 - 20) // 4}


def test_a_rare_component_costs_half_and_a_small_amount_nothing() -> None:
    recipes = {WALL: {'Components': [{'Component': CRYSTAL, 'Count': 12}, {'Component': WOOD, 'Count': 19}]}}
    assert components(make_plan(blueprint(item()), SETTINGS, game(recipes=recipes)).recipe) == {CRYSTAL: 6}


def test_a_precombined_original_cannot_hide() -> None:
    cells = (replace(HERE, precombined=frozenset({RUBBLE})),)
    with pytest.raises(PlanError, match='precombined'):
        make_plan(blueprint(item()), Settings('Farm', hide=(RUBBLE,)), game(cells=cells))


def test_an_item_outside_the_settlement_is_refused() -> None:
    with pytest.raises(PlanError, match='outside the settlement'):
        make_plan(blueprint(item(position=(-1.0, 0.0, 0.0))), SETTINGS, game())


def test_cells_are_filed_by_block_and_sub_block() -> None:
    cell = Cell({'FormKey': '000032:Fallout4.esm'}, (-6, 21), frozenset())
    held = item(position=(-6 * 4096 + 1.0, 21 * 4096 + 1.0, 0.0))
    plan = make_plan(replace(blueprint(held), workshop_position=held.position), SETTINGS, game(cells=(cell,)))
    world = Path('Worldspaces/Commonwealth - 00003C_Fallout4.esm')
    written = files(plan, SETTINGS, {'FormKey': '00003C:Fallout4.esm', 'EditorID': 'Commonwealth'})
    assert written[world / '-1, 0/GroupRecordData.json'] == {'BlockNumberX': -1, 'GroupType': 'ExteriorCellBlock'}
    assert written[world / '-1, 0/-1, 2/GroupRecordData.json'] == {
        'BlockNumberY': 2, 'BlockNumberX': -1, 'GroupType': 'ExteriorCellSubBlock'}
    assert len(written[world / '-1, 0/-1, 2/000032_Fallout4.esm/RecordData.json']['Temporary']) == 2


def test_a_blueprint_names_plugins_as_the_game_does(tmp_path: Path) -> None:
    where = {'posX': 1.0, 'posY': 2.0, 'posZ': 3.0, 'rotX': 0.0, 'rotY': 0.0, 'rotZ': 90.0}
    entry = {'idx': 4, 'FormID': '0e0b98', 'plugin_name': 'dlccoast.ESM', 'Scale': 0.5, 'isCreated': 1, 'isTurret': 0, **where}
    path = tmp_path / 'blueprint.json'
    path.write_text(json.dumps({
        'header': {'cell_id': '000CCC', 'cell_plugin': 'DLCCoast.esm'}, 'workshop': {'id': '038EA8', 'plugin': 'DLCCoast.esm', **where},
        'items': [entry]}))
    read = read_blueprint(path, {'dlccoast.esm': 'DLCCoast.esm'})
    assert read.items == (Item(4, '0E0B98:DLCCoast.esm', (1.0, 2.0, 3.0), (0.0, 0.0, 90.0), 0.5, True, False),)
    assert (read.workshop, read.header_cell) == ('038EA8:DLCCoast.esm', '000CCC:DLCCoast.esm')
