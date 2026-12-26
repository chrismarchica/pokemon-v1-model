"""Species facts the page needs: display names, types and Showdown sprite ids. No Django here."""

from __future__ import annotations

from poke_env.data import GenData

from pokeml.parse import to_id

DEX = GenData.from_gen(9).pokedex


def display_name(species: str) -> str:
    """"weezinggalar" or "Weezing-Galar" -> "Weezing-Galar" """
    return DEX.get(to_id(species), {}).get("name", species)


def types(species: str) -> list[str]:
    """Base types, lowercase: ["poison", "fairy"]."""
    return [t.lower() for t in DEX.get(to_id(species), {}).get("types", [])]


def sprite(species: str) -> str:
    """Showdown's sprite file name: the base species, plus "-" and the forme if there is one.

    "weezinggalar" -> "weezing-galar", "urshifurapidstrike" -> "urshifu-rapidstrike",
    "chiyu" -> "chiyu" (Chi-Yu has no forme, so its hyphen goes).
    """
    entry = DEX.get(to_id(species))
    if not entry:
        return to_id(species)
    base = to_id(entry.get("baseSpecies") or entry["name"])
    forme = to_id(entry.get("forme") or "")
    return f"{base}-{forme}" if forme else base
