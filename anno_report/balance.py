"""Supply balance per island: what local factories make and use, per minute.

The live stock trend only shows a shortage once the stock moves, and the 30-minute run-out warning fires late
for a slow leak. This counts the rates from the game data, so a chain that uses more than it makes is flagged
while the stock is still high.

Factory rate: 60 / CycleTime x amount x productivity. CycleTime missing from an asset means the template
default, 30 s (5 Furnaces at 200% = 20 steel/min, the figure in the game's own statistics).

Not counted: residents, trade routes, traders, construction, power plants, and items that change a factory's
inputs or outputs. Residents are left out on purpose: residents x PopulationInputs Amount was 1.2 to 1.6 times
below the measured stock change on five goods in one save, so the unit is not known yet (docs/save-format.md).
"""
from __future__ import annotations

import collections
from dataclasses import dataclass, field

from .save import HUMAN, Island, Save, StockTrend

DEFAULT_CYCLE_S = 30.0
IMPORT_HORIZON_MINUTES = 120   # a good a route brings is flagged only if it empties within this
MISSING_GOODS = "Missing Goods"
OUTPUT_FULL = "Full Output Storage"


@dataclass
class Flow:
    made: float = 0.0
    used: float = 0.0
    made_by: collections.Counter = field(default_factory=collections.Counter)   # building name -> per minute
    used_by: collections.Counter = field(default_factory=collections.Counter)
    count: collections.Counter = field(default_factory=collections.Counter)     # building name -> how many
    output_full: bool = False   # a producer shows Full Output Storage: the good is at the cap, output is throttled

    @property
    def balance(self) -> float:
        return self.made - self.used


@dataclass
class Deficit:
    product: int
    flow: Flow
    stock: StockTrend | None
    imported: bool          # a route with a ship unloads it on this island
    exported: bool          # a route with a ship loads it here
    minutes_left: float | None


def _cycle_minutes(save: Save, guid: int) -> float:
    try:
        c = float(save.n.field(guid, "cycle_time") or DEFAULT_CYCLE_S)
    except ValueError:
        c = DEFAULT_CYCLE_S
    return (c if c > 0 else DEFAULT_CYCLE_S) / 60.0


def _items(save: Save, guid: int, key: str) -> list[tuple[int, float]]:
    out = []
    for x in save.n.field(guid, key) or []:
        try:
            out.append((int(x["Product"]), float(x.get("Amount") or 1)))
        except (KeyError, ValueError):
            continue
    return out


def island_balance(save: Save, isl: Island) -> dict[int, Flow]:
    """Product -> made and used per minute by the island's own factories."""
    flows: dict[int, Flow] = collections.defaultdict(Flow)
    running = [b for b in isl.factories() if not b.paused]
    # A factory short of an input runs below its potential. Count its use at the best rate of its kind here,
    # so a starved consumer still shows the demand it would have.
    peak: dict[int, float] = {}
    for b in running:
        peak[b.guid] = max(peak.get(b.guid, 0.0), b.productivity or 0.0)
    for b in running:
        prod = max(b.productivity or 0.0, 0.0)
        per = _cycle_minutes(save, b.guid)
        starved = any(save.n(i) == MISSING_GOODS for i in b.icons)
        demand = max(prod, peak[b.guid]) if starved else prod
        for p, a in _items(save, b.guid, "outputs"):
            f = flows[p]
            f.made += a * prod / per
            f.made_by[b.name] += a * prod / per
            f.count[b.name] += 1
            f.output_full |= any(save.n(i) == OUTPUT_FULL for i in b.icons)
        for p, a in _items(save, b.guid, "inputs"):
            f = flows[p]
            f.used += a * demand / per
            f.used_by[b.name] += a * demand / per
            f.count[b.name] += 1
    return dict(flows)


def route_goods(save: Save, isl: Island) -> tuple[set[int], set[int]]:
    """(products unloaded here, products loaded here) by the human's routes that have a ship."""
    unload, load = set(), set()
    for r in save.routes:
        if r["owner"] != HUMAN or not r["ships"]:
            continue
        for st in r["stations"]:
            if st["area_id"] != isl.area_id:
                continue
            for g, _, is_load in st["goods"]:
                (load if is_load else unload).add(g)
    return unload, load


def deficits(save: Save, isl: Island, flows: dict[int, Flow] | None = None) -> list[Deficit]:
    """Goods the island uses faster than it makes them, worst first.

    Only goods the island stores or makes count (not services or deposits). A good no route brings is flagged
    on the rates alone. A good a route brings is flagged only when its stock is also falling and empties within
    IMPORT_HORIZON_MINUTES, since the deliveries are not counted. A full store is never flagged: stock at
    the registered cap, or a producer showing Full Output Storage (its rate is then throttled, not short).
    """
    flows = island_balance(save, isl) if flows is None else flows
    unload, load = route_goods(save, isl)
    cap = isl.storage_capacity
    out = []
    for p, f in flows.items():
        if f.used <= 0 or f.balance > -max(0.5, 0.05 * f.used):
            continue
        t = isl.stock.get(p)
        if t is None and not f.made:
            continue
        # The registered cap can be wrong (see CLAUDE.md), so a producer's Full Output Storage icon also counts as full.
        if f.output_full or (t is not None and cap and t.amount >= cap):
            continue
        imported = p in unload
        if imported and (t is None or t.delta >= 0):
            continue
        left = None
        if t is not None and t.amount > 0:
            rate = -f.balance if not imported else -t.delta / t.minutes if t.minutes else None
            left = t.amount / rate if rate else None
        if imported and (left is None or left > IMPORT_HORIZON_MINUTES):
            continue
        out.append(Deficit(p, f, t, imported, p in load, left))
    return sorted(out, key=lambda d: (d.minutes_left is None, d.minutes_left or 0, d.flow.balance))


def _who(f: Flow, by: collections.Counter, limit: int = 4) -> str:
    parts = []
    for name, rate in by.most_common(limit):
        k = f.count.get(name, 0)
        parts.append(f"{name}{f' x{k}' if k > 1 else ''} {rate:.1f}")
    if len(by) > limit:
        parts.append(f"{len(by) - limit} more")
    return ", ".join(parts)


def describe(save: Save, isl: Island, d: Deficit) -> str:
    f, name = d.flow, save.n(d.product)
    s = f"{isl.name}: {name} used faster than made: {f.made:.1f}/min made, {f.used:.1f}/min used ({_who(f, f.used_by)}): {f.balance:+.1f}/min"
    if d.imported:
        s += f"; routes bring it, but stock fell {d.stock.points[0]} → {d.stock.amount} in {d.stock.minutes:.0f} min"
    elif not f.made:
        s += "; nothing here makes it and no route brings it"
    if d.exported:
        s += "; routes also load it here"
    if d.stock is not None and d.stock.amount <= 0:
        s += "; stock 0, so its users are starved"
    elif d.minutes_left is not None:
        s += f"; stock {d.stock.amount} lasts about {d.minutes_left:.0f} min"
    return s + "."
