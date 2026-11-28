"""Tests that need no savegame, no built tools and no game install. These are the ones CI runs."""
import os
import subprocess
import sys
from pathlib import Path

from anno_report import paths


def test_pairs_i32_struct_of_arrays():
    from anno_report.hexutil import pairs_i32
    # one entry: plain (guid, amount)
    assert pairs_i32("61690F0094230000") == [(1010017, 9108)]
    # two entries: keys first, then values (treasury 17,754)
    assert pairs_i32("61690F00AC0000005A450000F6FFFFFF") == [(1010017, 17754), (172, -10)]


def test_hexf_is_never_decimal():
    from anno_report.hexutil import hexf
    assert hexf("00008040") == 4.0      # all digits, still hex
    assert hexf("0000803F") == 1.0
    assert hexf("") is None and hexf("1.5") is None


def test_archive_skips_archived_saves():
    from anno_report.cli import archive
    assert archive(paths.ARCHIVE / "Some Profile" / "2026-01-01_0000_Autosave 1.a7s", "Some Profile") is None


def test_parse_library_folders():
    vdf = '''"libraryfolders"
{
\t"0"
\t{
\t\t"path"\t\t"/home/player/.local/share/Steam"
\t\t"apps"
\t\t{
\t\t\t"228980"\t\t"284763944"
\t\t}
\t}
\t"1"
\t{
\t\t"path"\t\t"/run/media/player/Games Drive/SteamLibrary"
\t\t"apps"
\t\t{
\t\t\t"916440"\t\t"104000000000"
\t\t}
\t}
\t"2"
\t{
\t\t"path"\t\t"D:\\\\SteamLibrary"
\t}
}
'''
    assert paths.parse_library_folders(vdf) == [
        Path("/home/player/.local/share/Steam"),
        Path("/run/media/player/Games Drive/SteamLibrary"),
        Path("D:\\SteamLibrary"),
    ]


def test_game_found_in_second_library(tmp_path, monkeypatch):
    main, second = tmp_path / "main", tmp_path / "second"
    (main / "steamapps/compatdata" / paths.STEAM_APPID).mkdir(parents=True)
    (second / "steamapps/common/Anno 1800/maindata").mkdir(parents=True)
    (second / "steamapps" / f"appmanifest_{paths.STEAM_APPID}.acf").write_text("")
    (main / "steamapps/libraryfolders.vdf").write_text(f'"libraryfolders"\n{{\n\t"0"\n\t{{\n\t\t"path"\t\t"{main}"\n\t}}\n\t"1"\n\t{{\n\t\t"path"\t\t"{second}"\n\t}}\n}}\n')
    monkeypatch.setattr(paths, "STEAM_ROOTS", [main])
    monkeypatch.setattr(paths, "_local_config", lambda: {})
    assert paths.steam_libraries() == [main, second]
    assert paths.game_maindata() == second / "steamapps/common/Anno 1800/maindata"
    assert paths.savegame_root().is_relative_to(main)        # the prefix stayed in the main library


def test_no_steam_raises_file_not_found(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setattr(paths, "STEAM_ROOTS", [tmp_path / "absent"])
    monkeypatch.setattr(paths, "_local_config", lambda: {})
    with pytest.raises(FileNotFoundError):
        paths.game_maindata()
    with pytest.raises(FileNotFoundError):
        paths.savegame_root()


def test_workspace_follows_env(tmp_path):
    code = "from anno_report import paths; print(paths.WORKSPACE, paths.CACHE, paths.ARCHIVE, paths.REPORTS, paths.VENDOR_BIN, sep='\\n')"
    out = subprocess.run([sys.executable, "-I", "-c", code], env={**os.environ, "ANNO_REPORT_HOME": str(tmp_path)},
                         capture_output=True, text=True, check=True).stdout.split("\n")
    assert out[0] == str(tmp_path.resolve())
    assert out[1:4] == [str(tmp_path.resolve() / d) for d in ("cache", "archive", "reports")]
    assert out[4] == str(paths.PROJECT / "vendor" / "bin")       # the tools stay with the code


def test_tiers_and_workforce_come_from_game_data():
    from anno_report.gamedata import Names
    def tier(name, product):
        return {"name": name, "template": "PopulationLevel7", "population_outputs": [{"Product": str(product), "Amount": "100"}]}
    n = Names({
        114329: tier("Africa Population 1", 114340) | {"text": "Shepherds"},
        601379: tier("Tourists", 132723),
        15000001: tier("Moderate Population 2", 1010115) | {"text": "Workers"},
        15000005: tier("Colony01 Population 1", 1010366),
        15000000: tier("Moderate Population 1", 1010052) | {"text": "Farmers"},
        118745: tier("Moderate Scholar Population", 124478),
        112642: tier("Arctic Population 1", 112653),
        999: tier("Moon Population 1", 998),                     # a region this code has never heard of
        1010052: {"name": "moderate workforce 1", "template": "Product"},
    })
    assert n.tiers == [15000000, 15000001, 118745, 601379, 15000005, 112642, 114329, 999]
    assert n.workforce_tier[114340] == 114329 and n.workforce_tier[1010052] == 15000000 and n.workforce_tier[998] == 999
    assert n(114329) == "Shepherds" and n(15000000) == "Farmers"
    assert n.tier_sorted({999, 15000000, 42}) == [15000000, 999, 42]     # an unknown guid is kept, at the end


def test_workforce_deltas_read_influence_title_buffs():
    from anno_report.gamedata import Names
    def tier(name, product):
        return {"name": name, "template": "PopulationLevel7", "population_outputs": [{"Product": str(product), "Amount": "100"}]}
    item = "DistributionUpgrade/AddDeltas/Item"
    n = Names({
        15000000: tier("Moderate Population 1", 1010052),
        15000005: tier("Colony01 Population 1", 1010366),
        191302: {"name": "ExpansionBuffModerate3", "template": "InfluenceTitleBuff",
                 "upgrades": [[item, {"Product": "1010052", "Amount": "200"}]]},
        192935: {"name": "ExpansionFakeBuff3", "template": "InfluenceTitleBuff",
                 "upgrades": [[item, {"Product": "21985", "Amount": "200"}]]},     # not a workforce good: ignored
        191296: {"name": "MaintenanceBuff", "template": "InfluenceTitleBuff",
                 "upgrades": [["BuildingUpgrade/MaintenanceUpgrade", {"Value": "-3", "Percental": "1"}]]},
    })
    assert n.workforce_deltas(191302) == {15000000: 200}
    assert n.workforce_deltas(192935) == {} and n.workforce_deltas(191296) == {}


def test_dlc_ids_reads_both_list_shapes():
    import lxml.etree as ET
    from anno_report.save import dlc_ids
    assert dlc_ids(None) == [] and dlc_ids(ET.fromstring("<ActiveDLCs />")) == []
    assert dlc_ids(ET.fromstring("<ActiveDLCs>8361000001000000</ActiveDLCs>")) == [24963, 1]
    assert dlc_ids(ET.fromstring("<ActiveDLCs><None>24963</None><None><id>7</id></None></ActiveDLCs>")) == [24963, 7]
    assert dlc_ids(ET.fromstring("<ActiveDLCs>not hex</ActiveDLCs>")) == ["not hex"]


def _item_names():
    from anno_report.gamedata import Names
    return Names({
        1: {"name": "smith", "template": "GuildhouseItem", "text": "Smith", "item": {"rarity": "Rare"}, "effect_targets": [10],
            "upgrades": [["FactoryUpgrade/ProductivityUpgrade", {"Value": "20", "Percental": "1"}],
                         ["FactoryUpgrade/AdditionalOutput/Item", {"Product": "30", "AdditionalOutputCycle": "5", "Amount": "1"}],
                         ["ResidenceUpgrade", {"TaxModifierInPercent": "-5"}]]},
        2: {"name": "stew", "template": "ItemSpecialAction", "text": "Stew", "item": {"allocation": "TownHall"},
            "active_buff": 3, "active_ms": 300000},
        3: {"name": "stew buff", "template": "TownhallBuff", "upgrades": [["ResidenceUpgrade", {"AdditionalHappiness": "5"}]]},
        4: {"name": "letter", "template": "QuestItem", "text": "Letter", "item": {}},
        10: {"name": "pool", "template": "ItemEffectTargetPool", "text": "All Forges", "pool": [11, 20]},
        11: {"name": "inner", "template": "ItemEffectTargetPool", "pool": [21, 10]},     # nested, and a cycle back to 10
        30: {"name": "steel", "template": "Product", "text": "Steel"},
        1010516: {"name": "guild_house", "template": "Guildhouse", "text": "Trade Union", "socket_radius": "15"},
    })


def test_item_effects_targets_and_fit():
    from anno_report import items
    n = _item_names()
    assert items.allocation(n, 1) == "GuildHouse" and items.fits_label(n, 1) == "Trade Union"   # template default
    assert items.targets(n, 1) == {20, 21}                      # pools expanded, cycle survived
    assert items.effects(n, 1) == ["productivity +20%", "extra output: 1 Steel every 5 cycles", "tax modifier -5%"]
    assert items.effects(n, 2) == ["when used, for 5 min: additional happiness +5"]
    assert items.allocation(n, 4) is None and items.is_item(n, 4) and not items.is_item(n, 30)
    assert items.radius_of(n, "GuildHouse") == 15.0


def test_best_cluster_uses_midpoints():
    from anno_report.items import best_cluster
    # two buildings 28 apart: no circle of radius 15 centred on one covers both, the midpoint does
    count, centre = best_cluster([(0.0, 0.0), (28.0, 0.0), (100.0, 100.0)], 15.0)
    assert count == 2 and centre == (14.0, 0.0)
    assert best_cluster([], 15.0) == (0, None)


def test_flatten_groups_sibling_leaves():
    import lxml.etree as ET
    from anno_report.gamedata import _flatten
    node = ET.fromstring("<CultureUpgrade><ChangeModule>1</ChangeModule><AttractivenessUpgrade><Value>20</Value>"
                         "</AttractivenessUpgrade></CultureUpgrade>")
    assert _flatten(node, "CultureUpgrade") == [["CultureUpgrade/AttractivenessUpgrade", {"Value": "20"}]]


def _balance_save(stock_points, routes=()):
    """A one-island save: 5 Furnaces at 200% (20 steel/min) against 3 Sewing Machine and 2 Bicycle Factories
    at 200% (12 + 8) and one Steelworks (45 s, 2.67), as on the save where steel ran out unnoticed."""
    import collections
    import types
    from anno_report.gamedata import Names
    from anno_report.save import Building, Island, StockTrend
    def fac(name, inputs, outputs, cycle=None):
        e = {"name": name, "template": "FactoryBuilding7", "text": name,
             "inputs": [{"Product": str(p), "Amount": "1"} for p in inputs],
             "outputs": [{"Product": str(p), "Amount": "1"} for p in outputs]}
        return e | ({"cycle_time": cycle} if cycle else {})
    n = Names({
        1: {"name": "steel", "template": "Product", "text": "Steel"},
        2: {"name": "iron", "template": "Product", "text": "Iron"},
        3: {"name": "beams", "template": "Product", "text": "Steel Beams"},
        9: {"name": "missing", "template": "Icon", "text": "Missing Goods"},
        10: fac("Furnace", [2], [1]),                     # no CycleTime: the 30 s template default
        11: fac("Sewing Machine Factory", [1], [4]),
        12: fac("Bicycle Factory", [1], [5]),
        13: fac("Steelworks", [1], [3], cycle="45"),
    })
    def b(guid, prod, paused=False, icons=()):
        return Building(guid, n(guid), "FactoryBuilding7", None, None, productivity=prod, paused=paused, icons=list(icons))
    blds = ([b(10, 2.0) for _ in range(5)] + [b(11, 2.0) for _ in range(3)] + [b(12, 2.0), b(12, 1.5, icons=[9])]
            + [b(13, 2.0), b(13, 0.0, paused=True)])
    isl = Island(1, 7, "Testisle", 0, [], collections.Counter(), blds, None, {},
                 stock={1: StockTrend(stock_points, 0, None)})
    save = types.SimpleNamespace(n=n, routes=list(routes))
    return save, isl


def test_factory_balance_counts_starved_and_skips_paused():
    from anno_report import balance
    save, isl = _balance_save([217] * 97 + [210])
    f = balance.island_balance(save, isl)[1]
    assert round(f.made, 2) == 20.0
    # the starved Bicycle Factory (150%, Missing Goods) counts at the best rate of its kind, 200%; the paused Steelworks counts 0
    assert round(f.used, 2) == round(12 + 8 + 60 / 45 * 2, 2)
    assert f.count["Bicycle Factory"] == 2 and "Steelworks" in f.used_by


def test_deficit_flagged_while_stock_is_high():
    from anno_report import balance
    save, isl = _balance_save([217] * 97 + [210])
    (d,) = balance.deficits(save, isl)
    assert d.product == 1 and not d.imported and 78 < d.minutes_left < 80     # 210 at -2.67/min
    assert "Steel used faster than made: 20.0/min made, 22.7/min used" in balance.describe(save, isl, d)


def test_deficit_for_imported_good_needs_falling_stock():
    from anno_report import balance
    route = {"owner": 0, "ships": 1, "stations": [{"area_id": 7, "goods": [(1, 50, False)]}]}
    save, isl = _balance_save([210] * 98, routes=[route])
    assert balance.deficits(save, isl) == []                     # a route brings it and stock holds: not flagged
    save, isl = _balance_save([210] + [150] * 97, routes=[route])
    (d,) = balance.deficits(save, isl)
    assert d.imported and "routes bring it" in balance.describe(save, isl, d)


def test_deficit_skipped_when_producer_output_is_full():
    from anno_report import balance
    save, isl = _balance_save([217] * 98)
    save.n.table[8] = {"name": "full", "template": "Icon", "text": "Full Output Storage"}
    isl.buildings[0].icons = [8]                                  # one Furnace throttled by a full store
    assert balance.deficits(save, isl) == []
