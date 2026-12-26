#!/usr/bin/env node
// Export what the website's team builder offers, from a Showdown checkout: the Pokémon legal
// in gen9ou with their abilities, base stats and movepools, plus moves, items and natures.
// Banned species, abilities, items and moves are left out, so the builder only offers legal
// choices (the server's validator still checks the finished team).
//
//   node scripts/export_builder.js ~/pokemon-showdown > web/api/battles/builder.json

const path = require("path");

const [showdownDir] = process.argv.slice(2);
if (!showdownDir) {
  console.error("usage: export_builder.js SHOWDOWN_DIR > builder.json");
  process.exit(2);
}
const { Dex } = require(path.resolve(showdownDir, "dist/sim"));
const text = (file) => require(path.resolve(showdownDir, "dist/data/text", file));
const MovesText = text("moves.js").MovesText;
const AbilitiesText = text("abilities.js").AbilitiesText;
const ItemsText = text("items.js").ItemsText;

const FORMAT = "gen9ou";
const dex = Dex.forGen(9);
const rules = dex.formats.getRuleTable(dex.formats.get(FORMAT));
const legal = (x) => x.exists && !x.isNonstandard;

const moves = {};
const abilities = {};
const species = [];
for (const s of dex.species.all()) {
  if (!legal(s) || s.battleOnly || s.isCosmeticForme || rules.isBannedSpecies(s)) continue;
  const moveIds = [...dex.species.getMovePool(s.id)]
    .map((id) => dex.moves.get(id))
    .filter((m) => legal(m) && !rules.isBanned(`move:${m.id}`))
    .map((m) => m.id)
    .sort();
  const abilityIds = [...new Set(Object.values(s.abilities))]
    .map((name) => dex.abilities.get(name))
    .filter((a) => a.exists && !rules.isBanned(`ability:${a.id}`))
    .map((a) => a.id);
  if (!moveIds.length || !abilityIds.length) continue;
  for (const id of moveIds) {
    if (moves[id]) continue;
    const m = dex.moves.get(id);
    moves[id] = {
      name: m.name, type: m.type.toLowerCase(), category: m.category.toLowerCase(), power: m.basePower,
      accuracy: m.accuracy === true ? null : m.accuracy, pp: m.pp, desc: MovesText[id]?.shortDesc ?? "",
    };
  }
  for (const id of abilityIds) {
    abilities[id] ??= { name: dex.abilities.get(id).name, desc: AbilitiesText[id]?.shortDesc ?? "" };
  }
  species.push({
    id: s.id, name: s.name, sprite: s.spriteid, types: s.types.map((t) => t.toLowerCase()), tier: s.tier,
    stats: s.baseStats, abilities: abilityIds, moves: moveIds,
    ...(s.requiredItem ? { item: dex.items.get(s.requiredItem).id } : {}),
    ...(s.forceTeraType ? { tera: s.forceTeraType.toLowerCase() } : {}),
  });
}

const items = dex.items
  .all()
  .filter((i) => legal(i) && !rules.isBanned(`item:${i.id}`))
  .map((i) => ({ id: i.id, name: i.name, desc: ItemsText[i.id]?.shortDesc ?? "" }))
  .sort((a, b) => a.name.localeCompare(b.name));

const natures = dex.natures
  .all()
  .map((n) => ({ name: n.name, plus: n.plus ?? null, minus: n.minus ?? null }))
  .sort((a, b) => a.name.localeCompare(b.name));

species.sort((a, b) => a.name.localeCompare(b.name));
process.stdout.write(JSON.stringify({ format: FORMAT, species, moves, abilities, items, natures }) + "\n");
