"""Reports what a blueprint builds, and each original of the settlement that a built item runs into. Argument: a folder under blueprints/."""
import logging
import math
import sys
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

from game import NAMES, originals, originals_in, read_game
from plan import CONTAINER, JsonRecord, Point, make_plan, read_blueprint, read_settings

# Pieces that only touch, such as a wall on its floor, share this much.
TOUCH = 16

log = logging.getLogger('survey')


@dataclass(frozen=True)
class Box:
    low: Point
    high: Point

    def overlap(self, other: 'Box') -> float:
        """The least depth, over the three axes, by which the boxes run into each other."""
        return min(min(self.high[axis], other.high[axis]) - max(self.low[axis], other.low[axis]) for axis in range(3))


@dataclass(frozen=True)
class Clash:
    original: str
    built: int
    depth: float


def _point(text: str) -> Point:
    x, y, z = map(float, text.split(','))
    return x, y, z


def _turned(point: Point, radians: Point) -> Point:
    """The game turns a reference clockwise about each axis."""
    x, y, z = point
    for axis, angle in enumerate(radians):
        cos, sin = math.cos(angle), math.sin(angle)
        if axis == 0:
            y, z = y * cos + z * sin, z * cos - y * sin
        elif axis == 1:
            x, z = x * cos - z * sin, z * cos + x * sin
        else:
            x, y = x * cos + y * sin, y * cos - x * sin
    return x, y, z


def box(base: JsonRecord, position: Point, radians: Point, scale: float) -> Box | None:
    """The upright box around a placed object, larger than the object where it stands at an angle."""
    bounds = base.get('ObjectBounds')
    if not bounds:
        return None
    first, second = _point(bounds.get('First', '0, 0, 0')), _point(bounds.get('Second', '0, 0, 0'))
    corners = [_turned((x, y, z), radians) for x in (first[0], second[0]) for y in (first[1], second[1]) for z in (first[2], second[2])]
    low, high = (tuple(position[axis] + scale * pick(corner[axis] for corner in corners) for axis in range(3)) for pick in (min, max))
    return Box((low[0], low[1], low[2]), (high[0], high[1], high[2]))


def clashes(built: Mapping[int, Box], standing: Mapping[str, Box]) -> Iterator[Clash]:
    """Each original that a built item runs into, with the item that it runs into deepest."""
    for original, around in standing.items():
        depth, index = max(((item.overlap(around), index) for index, item in built.items()), default=(0.0, 0))
        if depth > TOUCH:
            yield Clash(original, index, depth)


def survey(folder: Path) -> None:
    blueprint, settings = read_blueprint(folder / 'blueprint.json', NAMES), read_settings(folder / 'plan.toml')
    game = read_game(blueprint, settings.hide)
    plan = make_plan(blueprint, settings, game)
    names = {key: base['EditorID'] for key, base in game.bases.items()}
    left_out = {item.index for item, _ in plan.dropped}
    items = {item.index: item for item in blueprint.items if item.index not in left_out}

    log.info('%s: %d items in %d of the settlement\'s %d cells', settings.name, len(items), len(plan.cells), len(game.cells))
    for item, reason in plan.dropped:
        log.info('  left out %d %s: %s', item.index, names[item.base], reason)
    for base, count in Counter(item.base for item in items.values()).most_common():
        notes = [note for note, holds in (('container', game.types[base] == CONTAINER), ('no recipe', base not in game.recipes)) if holds]
        log.info('  %4d %s %s', count, names[base], ', '.join(notes))

    standing = originals_in(game.cells)
    bases = {key: found.body for key, found in originals({held['Base'] for held in standing.values() if 'Base' in held}).items()}
    boxes = {
        key: around for key, held in standing.items() if key not in settings.hide and held.get('Base') in bases and 'Position' in held
        if (around := box(bases[held['Base']], _point(held['Position']), _point(held.get('Rotation', '0, 0, 0')), held.get('Scale', 1.0)))}
    built = {
        index: around for index, item in items.items()
        if (around := box(game.bases[item.base], item.position, _radians(item.degrees), item.scale))}
    precombined = frozenset().union(*(cell.precombined for cell in game.cells))
    log.info('%d originals stand in the settlement\'s cells. A built item runs into these:', len(standing))
    for clash in sorted(clashes(built, boxes), key=lambda held: -held.depth):
        base = standing[clash.original]['Base']
        log.info('  %s %s: %d units into %d %s; %s; %s', clash.original, bases[base].get('EditorID'), clash.depth, clash.built,
                 names[items[clash.built].base], 'the player can scrap it' if base in game.recipes else 'permanent',
                 'precombined, cannot hide' if clash.original in precombined else 'can hide')


def _radians(degrees: Point) -> Point:
    return math.radians(degrees[0]), math.radians(degrees[1]), math.radians(degrees[2])


def main() -> None:
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    survey(Path(sys.argv[1]))


if __name__ == '__main__':
    main()
