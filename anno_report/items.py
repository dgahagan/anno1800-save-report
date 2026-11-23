"""Items: what the player holds, what each one does, and where it would do the most.

Everything about an item comes from assets.xml (see gamedata._item_fields): where it fits (`Item/Allocation`),
what it changes (the `*Upgrade` nodes) and which buildings it affects (`ItemEffect/EffectTargets`, usually pools).
The save says where the items are: island item storage, ship cargo slots, and the sockets of ships and buildings.
"""
from __future__ import annotations

import collections
import math
import re
from dataclasses import dataclass, field

from .gamedata import Names
from .save import HUMAN, Building, Island, Save

# Item templates whose assets carry no Item/Allocation: the template default applies. Read off the game data by
# example (animals without Allocation are zoo exhibits; ship specialists fit any ship). templates.xml is not extracted.
_DEFAULT_ALLOCATION = {"GuildhouseItem": "GuildHouse", "TownhallItem": "TownHall", "HarborOfficeItem": "HarborOffice",
                       "CultureItem": "Zoo", "VehicleItem": "Ship", "ShipSpecialist": "Ship", "ActiveItem": "Ship",
                       "ItemSpecialAction": "Ship", "ItemSpecialActionVisualEffect": "Ship"}
# Allocation -> the building that holds the socket (asset GUID; variants in other regions share its display name).
SOCKET_BUILDING = {"GuildHouse": 1010516, "TownHall": 100415, "HarborOffice": 100586, "Zoo": 1010470, "Museum": 1010471,
                   "BotanicGarden": 110935}
# Effect radius in tiles. The Trade Union's is in assets.xml (SocketScopeRadius); the other two come from the
# template, which is not extracted: these are the commonly quoted values, not verified against the game data.
_FALLBACK_RADIUS = {"TownHall": 20.0, "HarborOffice": 40.0}
SHIP_ALLOCATIONS = {"Ship", "Tradeship", "Warship", "SailShip", "SteamShip"}
_COMBAT = ("AttackerUpgrade", "AttackableUpgrade")
_GUID_KEYS = {"Product", "NewInput", "OldInput", "ProvidedNeed", "SubstituteNeed", "ItemSet", "ReplacingWorkforce",
              "AddedFertility", "NewOption", "GenPool", "StatusEffect", "UseProjectile"}


def _item(n: Names, guid) -> dict:
    return n.field(guid, "item") or {}


def is_item(n: Names, guid) -> bool:
    return n.field(guid, "item") is not None


def allocation(n: Names, guid) -> str | None:
    """Where the item fits: GuildHouse (Trade Union), TownHall, HarborOffice, Zoo, Museum, a ship class... None for
    quest and story items, which fit nowhere."""
    return (n.field(guid, "item") or {}).get("allocation") or _DEFAULT_ALLOCATION.get(n.template(guid))


def fits_label(n: Names, guid) -> str:
    a = allocation(n, guid)
    if a in SOCKET_BUILDING:
        return n(SOCKET_BUILDING[a])
    return {"Ship": "any ship", "Tradeship": "trade ship", "Warship": "warship", "SailShip": "sailing ship",
            "SteamShip": "steam ship", None: "no socket (quest or story item)"}.get(a, a)


def targets(n: Names, guid) -> set[int]:
    """Building (or ship) GUIDs the item affects, with target pools expanded."""
    out: set[int] = set()
    todo, seen = list(n.field(guid, "effect_targets") or []), set()
    while todo:
        g = todo.pop()
        if g in seen:
            continue
        seen.add(g)
        pool = n.entry(g).get("pool")
        if pool:
            todo += pool
        else:
            out.add(g)
    return out


def target_label(n: Names, guid) -> str:
    return ", ".join(n(g) for g in n.field(guid, "effect_targets") or [])


def _words(tag: str) -> str:
    tag = re.sub(r"(Upgrade|InPercent|Percent)$", "", tag) or tag
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", tag).lower()


def _num(text: str) -> str:
    try:
        f = float(text)
    except ValueError:
        return text
    return f"{f:+g}"


def _upgrade_phrases(n: Names, guid) -> list[str]:
    out = []
    for path, leaves in n.field(guid, "upgrades") or []:
        parts = path.split("/")
        last = parts[-2] if parts[-1] == "Item" and len(parts) > 1 else parts[-1]
        name = {k: n(v) for k, v in leaves.items() if k in _GUID_KEYS and v.isdigit()}
        if "Value" in leaves:
            out.append(f"{_words(last)} {_num(leaves['Value'])}{'%' if leaves.get('Percental') == '1' else ''}")
        elif last == "AdditionalOutput":
            what = name.get("Product") or "its own product"
            out.append(f"extra output: {leaves.get('Amount', '1')} {what} every {leaves.get('AdditionalOutputCycle', '?')} cycles")
        elif last == "ReplaceInputs":
            out.append(f"uses {name.get('NewInput', '?')} instead of {name.get('OldInput', '?')}")
        elif last == "InputAmountUpgrade":
            out.append(f"input {name.get('Product', '?')} {_num(leaves.get('Amount', '0'))}")
        elif last == "NeedProvideNeedUpgrade":
            out.append(f"provides the need {name.get('ProvidedNeed', '?')} (replaces {name.get('SubstituteNeed', '?')})")
        elif last == "GoodConsumptionUpgrade":
            out.append(f"{name.get('ProvidedNeed', '?')} consumption {_num(leaves.get('AmountInPercent', '0'))}%")
        elif last == "InputBenefitModifier":
            bits = [f"{_words(k[10:])} {_num(v)}" for k, v in leaves.items() if k.startswith("Additional")]
            out.append(f"{name.get('Product', '?')}: " + ", ".join(bits))
        elif last == "ItemSetUpgrade":
            out.append(f"with the set {name.get('ItemSet', '?')}: attractiveness {_num(leaves.get('AttractivenessUpgradePercent', '0'))}%")
        else:
            prefix = "".join(_words(x) + " " for x in parts[1:] if x != "Item")   # top-level leaves need no prefix
            for k, v in leaves.items():
                shown = name.get(k) or (_num(v) + ("%" if k.endswith("Percent") else "") if re.fullmatch(r"-?[\d.]+", v) else v)
                out.append(f"{prefix}{_words(k)} {shown}")
    return out


def effects(n: Names, guid) -> list[str]:
    """One short phrase per effect. Unknown upgrade shapes are printed as raw `tag value` text, never dropped.
    An item used by hand lists the effects of its buff, with how long the buff lasts."""
    out = _upgrade_phrases(n, guid)
    buff = n.field(guid, "active_buff")
    if buff:
        ms = n.field(guid, "active_ms")
        out += [f"when used{f', for {ms // 60000} min' if ms else ''}: " + ("; ".join(_upgrade_phrases(n, buff)) or "a buff with no numbers in the data")]
    return out


def expedition(n: Names, guid) -> str:
    a = n.field(guid, "expedition") or {}
    return ", ".join(f"{k} {v}" for k, v in a.items() if not k.startswith("Perk") and v not in ("0", ""))


def best_cluster(points: list[tuple[float, float]], radius: float) -> tuple[int, tuple[float, float] | None]:
    """Most points one circle of this radius can cover, and its centre. Centres tried: every point and (for small
    sets) every midpoint of two points. An estimate: the game measures from building edges, the save holds one
    position per building."""
    if not points:
        return 0, None
    cands = list(points)
    if len(points) <= 80:
        cands += [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for i, a in enumerate(points) for b in points[i + 1:]
                  if math.dist(a, b) <= 2 * radius]
    best = max(cands, key=lambda c: sum(math.dist(c, p) <= radius for p in points))
    return sum(math.dist(best, p) <= radius for p in points), best


def radius_of(n: Names, alloc: str) -> float | None:
    r = n.field(SOCKET_BUILDING.get(alloc), "socket_radius") if alloc in SOCKET_BUILDING else None
    return float(r) if r else _FALLBACK_RADIUS.get(alloc)


@dataclass
class Placement:
    island: str
    total: int                      # buildings of the target kinds on the island
    covered: int                    # most of them inside one effect radius
    names: list[str]                # target building names present, most common first
    near: str = ""                  # building nearest the best centre


@dataclass
class Held:
    guid: int
    where: str                      # "Northaven storage", "cargo of <ship>", "<ship> (<type>)"...
    equipped: bool = False
    placements: list[Placement] = field(default_factory=list)   # radius buildings: best island first
    ships: list[str] = field(default_factory=list)              # ship items: ships that fit and have a free socket
    have_building: list[str] = field(default_factory=list)      # islands that already have the socket building


def _own(isl: Island) -> list[Building]:
    return [b for b in isl.buildings if not b.blueprint and b.owner in (HUMAN, None)]


def _placements(save: Save, guid: int, alloc: str) -> list[Placement]:
    n, tg, radius = save.n, targets(save.n, guid), radius_of(save.n, alloc)
    out = []
    for isl in save.human_islands():
        hit = [b for b in _own(isl) if b.guid in tg and b.pos]
        if not hit:
            continue
        covered, centre = best_cluster([b.pos for b in hit], radius) if radius else (len(hit), None)
        # landmark for the player: the nearest building with upkeep (so no house, road or farm field)
        marks = [b for b in _own(isl) if b.pos and b.maintenance and b.residents is None]
        near = min(marks, key=lambda b: math.dist(b.pos, centre)).name if centre and marks else ""
        out.append(Placement(isl.name, len(hit), covered, [k for k, _ in collections.Counter(b.name for b in hit).most_common(4)], near))
    return sorted(out, key=lambda p: (-p.covered, -p.total))


def ship_fits(n: Names, alloc: str, sh) -> bool:
    perks = n.field(sh.guid, "expedition") or {}
    return {"Ship": True, "Tradeship": "TradeShip" in sh.template, "Warship": "WarShip" in sh.template,
            "SailShip": "PerkSailingShip" in perks, "SteamShip": "PerkSteamShip" in perks}.get(alloc, False)


def _ship_candidates(save: Save, guid: int, alloc: str) -> list[str]:
    n = save.n
    combat = any(path.startswith(_COMBAT) for path, _ in n.field(guid, "upgrades") or [])
    fit = [sh for sh in save.ships if sh.owner == HUMAN and ship_fits(n, alloc, sh) and None in sh.sockets]
    # combat items to warships first; everything else to ships on a route, dearest upkeep first (the busiest hulls)
    fit.sort(key=lambda sh: (("WarShip" in sh.template) != combat, sh.route_id is None, -sh.upkeep, sh.name))
    return [f"{sh.name} ({sh.kind})" for sh in fit]


def holdings(save: Save) -> list[Held]:
    """Every item the human holds: loose ones first (with where they would work best), then equipped ones."""
    n, out = save.n, []
    built = {a: [i.name for i in save.human_islands() if any(b.name == n(g) for b in _own(i))] for a, g in SOCKET_BUILDING.items()}

    def add(guid, where, equipped=False):
        if not is_item(n, guid):
            return
        h, alloc = Held(guid, where, equipped), allocation(n, guid)
        if not equipped:
            if alloc in SOCKET_BUILDING:
                h.have_building = built[alloc]
                if n.field(guid, "effect_targets"):
                    h.placements = _placements(save, guid, alloc)
            elif alloc in SHIP_ALLOCATIONS:
                h.ships = _ship_candidates(save, guid, alloc)
        out.append(h)

    for isl in save.human_islands():
        for g in isl.items:
            add(g, f"{isl.name} storage")
    for sh in save.ships:
        if sh.owner == HUMAN:
            for g, _ in sh.cargo:
                add(g, f"cargo of {sh.name}")
    for sh in save.ships:
        if sh.owner == HUMAN:
            for g in sh.sockets:
                if g:
                    add(g, f"{sh.name} ({sh.kind})", True)
    for isl in save.human_islands():
        for b in _own(isl):
            for g in b.sockets:
                if g and not b.template.endswith("Ship"):
                    add(g, f"{b.name} on {isl.name}", True)
    return out


def _line(save: Save, h: Held, sets: collections.Counter) -> str:
    n = save.n
    e = _item(n, h.guid)
    alloc = allocation(n, h.guid)
    head = f"- **{n(h.guid)}** ({', '.join(x for x in (e.get('rarity', 'Common'), e.get('type'), fits_label(n, h.guid)) if x)})"
    bits = ["; ".join(effects(n, h.guid)) or "no gameplay effect in the data"]
    tl = target_label(n, h.guid)
    if tl:
        bits.append("affects " + tl)
    if e.get("set"):
        bits.append(f"set {n(e['set'])} ({sets[e['set']]} held)")
    if h.equipped:
        return head + ": " + " · ".join(bits)
    if alloc in SOCKET_BUILDING:
        b = n(SOCKET_BUILDING[alloc])
        if h.placements:
            r = radius_of(n, alloc)
            bits.append("best: " + "; ".join(
                f"{p.island} {p.covered} of {p.total} in one radius" + (f" near {p.near}" if p.near else "") + f" ({', '.join(p.names)})"
                for p in h.placements[:2]) + (f" [radius {r:g}]" if r else ""))
        elif n.field(h.guid, "effect_targets"):
            bits.append("no building of these kinds on your islands")
        bits.append(f"{b} on: {', '.join(h.have_building)}" if h.have_building else f"no {b} built")
    elif alloc in SHIP_ALLOCATIONS:
        bits.append("free socket on: " + ", ".join(h.ships[:5]) + (f" (+{len(h.ships) - 5} more)" if len(h.ships) > 5 else "")
                    if h.ships else "no fitting ship with a free socket")
    ex = expedition(n, h.guid)
    if ex:
        bits.append("expedition: " + ex)
    return head + ": " + " · ".join(bits)


def render(save: Save) -> list[str]:
    """Markdown lines of the Items section; empty when the player holds none."""
    held = holdings(save)
    if not held:
        return []
    n = save.n
    sets = collections.Counter(_item(n, h.guid).get("set") for h in held)
    L = ["## Items",
         "Effects and targets come from the game data. `best` = the island where one building's radius would cover the most "
         "target buildings (an estimate from building positions)."]
    groups: dict[str, list[Held]] = collections.defaultdict(list)
    for h in held:
        groups["Equipped" if h.equipped else h.where].append(h)
    for where, hs in groups.items():
        L.append(f"### {where} ({len(hs)})")
        for h in sorted(hs, key=lambda h: (fits_label(n, h.guid), n(h.guid))):
            L.append(_line(save, h, sets) + (f" · in {h.where}" if h.equipped else ""))
    free = [f"{sh.name} ({sh.sockets.count(None)})" for sh in save.ships if sh.owner == HUMAN and None in sh.sockets]
    if free:
        L.append("")
        L.append("Ships with free sockets: " + ", ".join(sorted(free)) + ".")
    L.append("")
    return L


def to_json(save: Save) -> list[dict]:
    n = save.n
    return [{"name": n(h.guid), "guid": h.guid, "where": h.where, "equipped": h.equipped,
             "rarity": _item(n, h.guid).get("rarity", "Common"), "type": _item(n, h.guid).get("type"),
             "allocation": allocation(n, h.guid), "fits": fits_label(n, h.guid), "effects": effects(n, h.guid),
             "affects": target_label(n, h.guid), "expedition": n.field(h.guid, "expedition") or {},
             "trade_price": _item(n, h.guid).get("price"),
             "placements": [vars(p) for p in h.placements], "ships_with_free_socket": h.ships,
             "socket_building_on": h.have_building} for h in holdings(save)]
