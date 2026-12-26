#!/usr/bin/env node
// Export display names for items, abilities and side conditions from a Showdown checkout,
// so the website can show "Heavy-Duty Boots" where poke-env only keeps "heavydutyboots".
//
//   node scripts/export_names.js ~/pokemon-showdown > web/api/battles/names.json

const path = require("path");

const [showdownDir] = process.argv.slice(2);
if (!showdownDir) {
  console.error("usage: export_names.js SHOWDOWN_DIR > names.json");
  process.exit(2);
}
const { Dex } = require(path.resolve(showdownDir, "dist/sim"));
const dex = Dex.forGen(9);

const names = (list) =>
  Object.fromEntries(list.filter((x) => x.exists).map((x) => [x.id, x.name]).sort(([a], [b]) => a.localeCompare(b)));

const out = {
  items: names(dex.items.all()),
  abilities: names(dex.abilities.all()),
};
process.stdout.write(JSON.stringify(out, null, 1) + "\n");
