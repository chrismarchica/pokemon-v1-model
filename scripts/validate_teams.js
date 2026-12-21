#!/usr/bin/env node
// Validate many Showdown teams at once and print the legal ones, packed.
//
//   node scripts/validate_teams.js ~/pokemon-showdown gen9ou < teams.jsonl > valid.jsonl
//
// Input: one JSON object per line, {"name": ..., "team": "<export text>"}.
// Output: one JSON object per line, {"name": ..., "packed": ...} for legal
// teams, or {"name": ..., "errors": [...]} for illegal ones.

const path = require("path");
const readline = require("readline");

const [showdownDir, format] = process.argv.slice(2);
if (!showdownDir || !format) {
  console.error("usage: validate_teams.js SHOWDOWN_DIR FORMAT < teams.jsonl");
  process.exit(2);
}
const { Teams, TeamValidator } = require(path.resolve(showdownDir, "dist/sim"));
const validator = TeamValidator.get(format);

const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
rl.on("line", (line) => {
  if (!line.trim()) return;
  const { name, team } = JSON.parse(line);
  const sets = Teams.import(team);
  let out;
  if (!sets || sets.length !== 6) {
    out = { name, errors: [`expected 6 Pokémon, got ${sets ? sets.length : 0}`] };
  } else {
    const errors = validator.validateTeam(sets);
    out = errors ? { name, errors } : { name, packed: Teams.pack(sets) };
  }
  process.stdout.write(JSON.stringify(out) + "\n");
});
