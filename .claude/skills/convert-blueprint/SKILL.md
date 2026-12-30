---
name: convert-blueprint
description: Judging a Transfer Settlements blueprint for Settler Built Settlements and turning it into a plan. Use when a user submits a blueprint, or when a plan needs a change to what it builds or hides.
---

# Convert a blueprint

A plan is what settlers could build with hand tools in a couple of weeks. It improves the basics of a settlement and leaves progression to the player.

`blueprints/<name>/` holds the submitted `blueprint.json` and `plan.toml`, whose fields are `Settings` in `converter/plan.py`. The converter writes the plan's plugin source from them, so a change goes there and never in `plugin-source/`. Run both commands with the variables that Modbench's `script_environment` returns.

## Steps

1. Take the blueprint. The submitter made it, or has open permission to share it. Name the folder and the plugin for the author and the settlement, such as `PermaFrostDaltonFarm`. Done when both files are in place.
2. Survey: `python3 converter/survey.py blueprints/<name>`. Judge it against the criteria below. Done when each criterion has a verdict and the user has accepted the blueprint.
3. Choose what to hide. A blueprint lists what the player built and never what they scrapped first. The candidates are the survey's originals that the player can scrap. A permanent original stood there while the author built. The survey compares upright boxes, so a tree or a leaning piece can be reported where nothing touches: look in the game. Done when each candidate is in `hide`, or was seen to stand clear.
4. Convert: `python3 converter/convert.py blueprints/<name>`. Done when each item that it left out is one that a plan leaves out.
5. Add the plugin to `build.json`, and its option to `fomod/ModuleConfig.xml` with each DLC among its masters. Build with `mod_build`.
6. Look at the plan in the game, before and after it is built. Done when nothing floats, clips or shows twice, and the recipe shows in each part of the settlement.

## Criteria

- Vanilla look: worn and improvised, not spotless and not scrapped bare.
- Theme: it uses what the settlement already is, such as one more train car at Oberland Station or the standing houses in Sanctuary.
- Basics only: beds, food, water, shelter, light and guard posts. The converter leaves out workbenches, shops, turrets and powered objects. Judge what remains without them: an empty shop floor or a dark room is a reason to change the plan.
- No new mod requirement, unless the mod makes something unique possible.
- Size: within the settlement's build limit. The Castle, Sanctuary and Boston Airport can be larger.
- Player homes leave room for the player's own display: empty racks over filled ones.
- Worth asking the author for: a build in levels, or one split into parts such as homes, walls and crops.
