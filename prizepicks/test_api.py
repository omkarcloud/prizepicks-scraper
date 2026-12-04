"""Offline tests for prizepicks/api.py: how a `league` is looked up, the
filters, sorts and pages cut from a board, where a projection's league
comes from, and which upstream calls each endpoint makes. Every upstream
call is answered from fixtures/.

    python -m pytest prizepicks/test_api.py -q
"""
import gzip
import json
import os
import sys
from datetime import datetime, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from prizepicks import api, fetch  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")

BOARDS = {
    "7": "board_nba.json.gz",
    "9": "board_nfl_promo.json.gz",
    "5": "board_tennis_live.json",
    "125": "board_f1.json",
    "265": "board_cs2.json.gz",
    "192": "board_nba1q.json.gz",
}


FIXTURE_DAY = datetime(2026, 12, 3, 8, 0, tzinfo=timezone.utc)     # when fixtures/games_all.json.gz was saved


def load(name):
    opener = gzip.open if name.endswith(".gz") else open
    with opener(os.path.join(FIXTURES, name), "rt", encoding="utf-8") as f:
        return json.load(f)


def not_found(what):
    raise fetch.PrizePicksNotFound(f"{what} not found")


@pytest.fixture
def site(monkeypatch):
    """api.py with the cache bypassed and every upstream call answered from
    a fixture; `calls` records what was asked."""
    calls = []

    def record(name, answer):
        def fake(*args, **kwargs):
            calls.append((name, args))
            return answer(*args, **kwargs)
        monkeypatch.setattr(api, name, fake)

    def board(league_id, state=None):
        if state == "NY" and league_id == "184":
            return load("board_hidden_in_state.json")
        return load(BOARDS.get(league_id, "board_empty.json"))

    def games(external_ids=None):
        if not external_ids:
            return load("games_all.json.gz")
        if "NBA_game_DeaWKdIIlEqlJGLrFtS5BiZz" in external_ids:
            return load("games_one_nba.json")
        if "Natus VincereVitality46360.1458333333" in external_ids:
            return load("games_esports.json")
        return load("games_unknown.json")

    histories = {"17781259": "history_17781259.json", "17707500": "history_nfl_promo.json",
                 "15000000": "history_off_board_mlb.json", "16000000": "history_tennis.json",
                 "17000001": "history_17781259.json"}
    players = {"353191": "player_353191.json", "371306": "player_combo_371306.json",
               "340139": "player_off_board_mlb.json",
               "203183": "player_tennis_203183.json"}
    logs = {"353191": "game_logs_353191.json", "371306": "game_logs_none.json"}

    monkeypatch.setattr(api, "cached_call", lambda namespace, data, fn, ttl, **kw: fn(**data))
    monkeypatch.setattr(api, "_shared", lambda name, params, build, cache_ttl: api._memoized(
        (name, json.dumps(params, sort_keys=True)), build, 60))
    api._memo.clear()
    monkeypatch.setattr(api, "_now", lambda: FIXTURE_DAY)
    record("fetch_leagues", lambda state=None: load("leagues_state_ny.json" if state == "NY" else "leagues.json"))
    record("fetch_board", board)
    record("fetch_games", games)
    record("fetch_projection_history",
           lambda pid: load(histories[pid]) if pid in histories else not_found(f"projection {pid}"))
    record("fetch_player", lambda pid: load(players[pid]) if pid in players else not_found(f"player {pid}"))
    record("fetch_last_five_games", lambda pid: load(logs[pid]) if pid in logs else not_found(f"player {pid}"))
    yield calls
    api._memo.clear()


def asked(calls, name):
    return [args for called, args in calls if called == name]


# ---- leagues --------------------------------------------------------------------------

def test_leagues_list(site):
    out = api.leagues_list()
    assert out["state"] is None and out["count"] == 27 == len(out["leagues"])
    assert all(lg["projections_count"] > 0 for lg in out["leagues"])
    assert api.leagues_list(include_empty=True)["count"] == 142
    assert len(asked(site, "fetch_leagues")) == 1          # both answers are views of one fetch


def test_leagues_list_of_a_state(site):
    out = api.leagues_list(state="NY", include_empty=True)
    assert out["state"] == "NY" and out["count"] == 100
    assert asked(site, "fetch_leagues") == [("NY",)]


@pytest.mark.parametrize("ref, league_id", [("NBA", "7"), ("nba", "7"), ("7", "7"), ("La Liga", "531"),
                                            ("la liga", "531"), ("NBA1Q", "192")])
def test_a_league_by_name_or_id(site, ref, league_id):
    assert api._league(ref)["id"] == league_id


@pytest.mark.parametrize("ref", ["NBAA", "999999", "Premier"])
def test_an_unknown_league_is_not_found(site, ref):
    with pytest.raises(fetch.PrizePicksNotFound, match=f"league {ref} not found"):
        api.projections_list(league=ref)
    assert asked(site, "fetch_board") == []


# ---- projections/list -----------------------------------------------------------------

def test_projections_list_first_page(site):
    out = api.projections_list(league="nba")
    assert out["league"] == {"id": "7", "name": "NBA"} and out["state"] is None and out["sort"] == "board"
    assert out["pagination"] == {"page": 1, "items_per_page": 250, "total_pages": 18, "total_count": 4424}
    assert len(out["projections"]) == 250
    assert [r["rank"] for r in out["projections"][:3]] == [1, 2, 3]
    assert out["projections"][0]["id"] == "17781259"
    assert out["projections"][0]["player"]["name"] == "Giannis Antetokounmpo"
    assert asked(site, "fetch_board") == [("7", None)]


def test_projections_list_pages_are_cut_from_one_board(site):
    last = api.projections_list(league="7", page=18)
    assert len(last["projections"]) == 4424 - 17 * 250 and last["pagination"]["page"] == 18
    past = api.projections_list(league="7", page=19)
    assert past["projections"] == [] and past["pagination"]["total_count"] == 4424
    assert len(asked(site, "fetch_board")) == 1


def test_projections_list_filters(site):
    demons = api.projections_list(league="NBA", odds_type="demon")
    assert demons["pagination"]["total_count"] == 2325
    assert {r["odds_type"] for r in demons["projections"]} == {"demon"}
    points = api.projections_list(league="NBA", stat_type="points", odds_type="standard")
    assert points["pagination"]["total_count"] > 0
    assert {r["stat_type"] for r in points["projections"]} == {"Points"}
    by_short_name = api.projections_list(league="NBA", stat_type="PRA")
    assert {r["stat_type"] for r in by_short_name["projections"]} == {"Pts+Rebs+Asts"}
    by_name = api.projections_list(league="NBA", player="antetokounmpo")
    by_id = api.projections_list(league="NBA", player="353191")
    # a name also finds the combos the player is part of; an id is that one player
    assert by_name["pagination"]["total_count"] == 72 and by_id["pagination"]["total_count"] == 71
    assert all("antetokounmpo" in r["player"]["name"].lower() for r in by_name["projections"])
    assert {r["player"]["id"] for r in by_id["projections"]} == {"353191"}
    for team in ("MIA", "heat", "Miami"):
        rows = api.projections_list(league="NBA", team=team, odds_type="standard")["projections"]
        assert rows and all("MIA" in r["player"]["team"]["abbreviation"].split("/") for r in rows)
    game = api.projections_list(league="NBA", game="201711")
    same = api.projections_list(league="NBA", game="NBA_game_DeaWKdIIlEqlJGLrFtS5BiZz")
    assert game["pagination"]["total_count"] == same["pagination"]["total_count"] > 0
    assert {r["game"]["id"] for r in game["projections"]} == {"201711"}
    assert api.projections_list(league="NBA", player="nobody at all")["projections"] == []
    assert api.projections_list(league="NBA", live_only=False)["pagination"]["total_count"] == 4424
    assert len(asked(site, "fetch_board")) == 1


def test_projections_list_live_and_promo(site):
    live = api.projections_list(league="TENNIS", live_only=True)
    assert live["pagination"]["total_count"] == 22 and all(r["is_live"] for r in live["projections"])
    assert live["projections"][0]["score"]["score"] == 4
    promo = api.projections_list(league="NFL", promo_only=True)
    assert [r["id"] for r in promo["projections"]] == ["17707500"]
    assert promo["projections"][0]["promo"]["line_score"] == 39.5


def test_projections_list_sorts(site):
    trending = api.projections_list(league="NBA", sort="trending")["projections"]
    counts = [r["trending_count"] or 0 for r in trending]
    assert counts == sorted(counts, reverse=True) and counts[0] > 0
    soonest = api.projections_list(league="NFL", sort="start_time")["projections"]
    starts = [r["start_time"] for r in soonest]
    assert starts == sorted(starts)
    board = api.projections_list(league="NFL", sort="board")["projections"]
    assert [r["rank"] for r in board] == sorted(r["rank"] for r in board)


def test_projections_list_of_a_state(site):
    out = api.projections_list(league="CFB1H", state="NY")
    assert out["state"] == "NY" and out["projections"] == [] and out["pagination"]["total_count"] == 0
    assert out["pagination"]["total_pages"] == 0
    assert asked(site, "fetch_board") == [("184", "NY")]


def test_an_unknown_stat_type_is_a_wrong_value(site):
    with pytest.raises(ValueError) as e:
        api.projections_list(league="NBA", stat_type="Pionts")
    message = str(e.value)
    assert message.startswith("stat_type: NBA has no stat named 'Pionts'") and "Points" in message
    # a stat the league has, with no line today, is an empty answer
    assert api.projections_list(league="F1", stat_type="1st Pit Stop Time (sec)")["pagination"]["total_count"] == 16
    # an empty board knows no stats: nothing to check against
    assert api.projections_list(league="WNBA", stat_type="Points")["projections"] == []


# ---- projections/trending -------------------------------------------------------------

def test_projections_trending(site):
    out = api.projections_trending(league="NBA")
    assert out["league"] == {"id": "7", "name": "NBA"}
    assert out["pagination"] == {"page": 1, "items_per_page": 250, "total_pages": 2, "total_count": 277}
    counts = [r["trending_count"] for r in out["projections"]]
    assert all(counts) and counts == sorted(counts, reverse=True)
    assert len(api.projections_trending(league="NBA", page=2)["projections"]) == 27
    none = api.projections_trending(league="F1")
    assert none["projections"] == [] and none["pagination"]["total_count"] == 0


# ---- projections/details and last-five ------------------------------------------------

def test_projection_details_through_its_history(site):
    out = api.projections_details(projection="17781259")
    assert list(out)[:2] == ["id", "is_on_board"] and out["is_on_board"] is True
    assert out["id"] == "17781259" and out["line_score"] == 69.5
    assert out["player"]["team"]["colors"]["primary"] == "#98002E"       # the whole player record
    assert out["game"]["away_team"]["market"] == "Washington"            # the whole game record
    assert list(out)[-1] == "last_five"
    assert out["last_five"]["stat_type"] == "Pts+Rebs+Asts" and out["last_five"]["league"] == "NBA"
    assert [gm["stat_value"] for gm in out["last_five"]["games"]] == [41, 49, 48, 50, 50]
    assert asked(site, "fetch_projection_history") == [("17781259",)]
    assert asked(site, "fetch_player") == [("353191",)]
    assert asked(site, "fetch_board") == [("7", None)]


def test_projection_details_with_its_league(site):
    out = api.projections_details(projection="17773431", league="f1")
    assert out["id"] == "17773431" and out["tv_channel"] == "Piastri" and out["last_five"] is None
    assert asked(site, "fetch_player") == [] and asked(site, "fetch_board") == [("125", None)]
    promo = api.projections_details(projection="17707500", league="9")
    assert promo["promo"]["name"] == "taco" and len(promo["last_five"]["games"]) == 5


def test_projection_details_without_a_history_asks_for_the_league(site):
    with pytest.raises(fetch.PrizePicksNotFound, match="Pass league="):
        api.projections_details(projection="17773431")
    assert asked(site, "fetch_board") == []


def test_projection_details_off_the_board_without_a_history(site):
    with pytest.raises(fetch.PrizePicksNotFound, match="projection 5 is not on the board of league nba: it left"):
        api.projections_details(projection="5", league="nba")
    with pytest.raises(fetch.PrizePicksNotFound, match="league nope not found"):
        api.projections_details(projection="5", league="nope")


def test_a_projection_off_the_board_answers_from_its_history(site):
    """A September MLB line, asked in December: the site keeps its history
    and its player; the line went with the board."""
    on_board = api.projections_details(projection="17781259")
    out = api.projections_details(projection="15000000")
    assert list(out) == list(on_board)                                        # the same keys, in the same order
    assert out["id"] == "15000000" and out["is_on_board"] is False
    assert out["player"]["name"] == "Juan Brito" and out["player"]["team"]["market"] == "Cincinnati"
    assert "created_at" not in out["player"]                                 # the board's player record shape
    assert out["league"] == {"id": "2", "name": "MLB", "ppid": None}
    assert out["stat_type"] == out["stat_display_name"] == "Runs" and out["stat_type_id"] == "58"
    for key in ("line_score", "odds_type", "start_time", "status", "is_live", "game", "score", "promo"):
        assert out[key] is None, key
    assert out["last_five"]["stat_type"] == "Runs" and len(out["last_five"]["games"]) == 5
    assert out["last_five"]["games"][0]["game_external_id"] == "MLB_game_5vFmVTsGgLnl3i8IjDDe3u"
    assert asked(site, "fetch_board")[-1] == ("2", None)


def test_an_off_board_stat_keeps_the_name_the_board_showed(site):
    # the history writes "TotalGames"; the tennis league's stat 62 is "Total Games"
    tennis = api.projections_details(projection="16000000")
    assert tennis["is_on_board"] is False and tennis["league"]["name"] == "TENNIS"
    assert tennis["stat_type"] == "Total Games" and tennis["last_five"]["stat_type"] == "TotalGames"
    # a stat with a short name on the board ("PRA") keeps it
    nba = api.projections_details(projection="17000001")
    assert nba["is_on_board"] is False and (nba["stat_type"], nba["stat_display_name"]) == ("Pts+Rebs+Asts", "PRA")


def test_the_league_asked_for_need_not_be_the_projections_own(site):
    out = api.projections_details(projection="17781259", league="NFL")
    assert out["is_on_board"] is True and out["league"]["name"] == "NBA"
    assert asked(site, "fetch_board") == [("9", None), ("7", None)]


def test_an_off_board_projection_whose_player_is_gone(site, monkeypatch):
    monkeypatch.setattr(api, "fetch_player", lambda pid: not_found(f"player {pid}"))
    out = api.projections_details(projection="15000000", league="MLB")
    assert out["is_on_board"] is False and out["league"]["name"] == "MLB"
    assert out["player"]["name"] == "Juan Brito" and out["player"]["team"]["abbreviation"] == "CIN"
    assert out["player"]["image"] is None


def test_projection_last_five(site):
    out = api.projections_last_five(projection="17781259")
    assert out["projection_id"] == "17781259" and out["player"]["id"] == "353191" and len(out["games"]) == 5
    with pytest.raises(fetch.PrizePicksNotFound, match="no last-five history for projection 17773431"):
        api.projections_last_five(projection="17773431")


def test_a_missing_history_is_cached_as_missing(site, monkeypatch):
    store = {}

    def cached_call(namespace, data, fn, ttl, **kw):
        key = (namespace, json.dumps(data, sort_keys=True))
        if key not in store:
            store[key] = fn(**data)
        return store[key]
    monkeypatch.setattr(api, "cached_call", cached_call)
    for _ in range(3):
        with pytest.raises(fetch.PrizePicksNotFound):
            api.projections_last_five(projection="17773431")
    assert len(asked(site, "fetch_projection_history")) == 1


# ---- players --------------------------------------------------------------------------

def test_players_list(site):
    out = api.players_list(league="NBA")
    assert out["league"] == {"id": "7", "name": "NBA"} and out["count"] == 130 == len(out["players"])
    names = [p["name"].lower() for p in out["players"]]
    assert names == sorted(names)
    assert api.players_list(league="WNBA") == {"league": {"id": "3", "name": "WNBA"}, "count": 0, "players": []}


def test_players_details(site):
    out = api.players_details(player="353191")
    assert out["name"] == "Giannis Antetokounmpo" and out["league_id"] == "7"
    assert out["created_at"] == "2026-10-14T10:22:45Z"
    with pytest.raises(fetch.PrizePicksNotFound, match="player 1 not found"):
        api.players_details(player="1")


def test_players_game_logs(site):
    out = api.players_game_logs(player="353191")
    assert out["player_id"] == "353191" and out["count"] == 5 and len(out["game_logs"]) == 5
    assert out["game_logs"][0]["opponent_abbreviation"] == "ATL"
    assert api.players_game_logs(player="371306") == {"player_id": "371306", "count": 0, "game_logs": []}
    with pytest.raises(fetch.PrizePicksNotFound, match="player 1 not found"):
        api.players_game_logs(player="1")


# ---- games ----------------------------------------------------------------------------

def test_games_list(site):
    out = api.games_list()
    assert out["league"] is None and out["status"] is None and len(out["games"]) == 100
    # the schedule's 3,251 games without the 47 old matches the site never closed
    assert out["pagination"] == {"page": 1, "items_per_page": 100, "total_pages": 33, "total_count": 3204}
    starts = [gm["start_time"] for gm in out["games"]]
    assert starts == sorted(starts) and starts[0] == "2026-12-03T13:00:00Z"
    assert api.games_list(page=34)["games"] == []
    assert len(asked(site, "fetch_games")) == 1


def test_games_list_filters(site):
    nba = api.games_list(league="nba")
    assert nba["league"] == {"id": "7", "name": "NBA"} and nba["pagination"]["total_count"] == 189
    assert {gm["league"] for gm in nba["games"]} == {"NBA"}
    quarter = api.games_list(league="NBA1Q")                 # a period league plays its parent's games
    assert quarter["pagination"]["total_count"] == 189 and quarter["league"]["name"] == "NBA1Q"
    upcoming = api.games_list(status="upcoming")
    assert upcoming["pagination"]["total_count"] == 3204 and not any(gm["is_live"] for gm in upcoming["games"])
    assert api.games_list(status="live")["games"] == []      # no match was in play when the fixture was saved
    assert api.games_list(league="WNBA")["games"] == []
    with pytest.raises(fetch.PrizePicksNotFound):
        api.games_list(league="nope")


def test_games_list_leaves_out_matches_the_site_never_closed(site, monkeypatch):
    """Old matches still marked live stand in the site's schedule (the oldest
    started 2025-06-09, the newest 2026-11-08): a match that started more than
    config.PRIZEPICKS_STALE_GAME_DAYS days ago is not listed."""
    ids = {gm["id"] for page in range(1, 34) for gm in api.games_list(page=page)["games"]}
    assert len(ids) == 3204 and "72207" not in ids                           # the 2025-06-09 baseball game
    # the cut moves with the clock: a week after the newest old match started, it is still listed
    monkeypatch.setattr(api, "_now", lambda: datetime(2026, 11, 15, 7, 29, tzinfo=timezone.utc))
    live = api.games_list(status="live")
    assert live["pagination"]["total_count"] == 8 and {gm["start_time"] for gm in live["games"]} == {
        "2026-11-08T07:30:00Z"}
    monkeypatch.setattr(api, "_now", lambda: datetime(2026, 11, 15, 7, 31, tzinfo=timezone.utc))
    assert api.games_list(status="live")["games"] == []
    # 0 days = every match the site sends
    monkeypatch.setattr(api.config, "PRIZEPICKS_STALE_GAME_DAYS", 0)
    everything = api.games_list()
    assert everything["pagination"]["total_count"] == 3251 and everything["games"][0]["id"] == "72207"
    live = api.games_list(status="live")
    assert live["pagination"]["total_count"] == 47 and all(gm["is_live"] for gm in live["games"])
    assert api.games_list(status="upcoming")["pagination"]["total_count"] == 3204
    assert api.games_list(league="NBA")["pagination"]["total_count"] == 190


def test_an_old_match_still_answers_by_its_id(site):
    assert api.games_details(game="72207")["start_time"] == "2025-06-09T23:45:00Z"
    assert api.games_bulk(games=["72207"])["found_count"] == 1


def test_games_details_by_either_id(site):
    by_number = api.games_details(game="201711")
    assert by_number["external_id"] == "NBA_game_DeaWKdIIlEqlJGLrFtS5BiZz"
    assert asked(site, "fetch_games") == [()]                       # a number is looked up in the schedule
    by_external = api.games_details(game="NBA_game_DeaWKdIIlEqlJGLrFtS5BiZz")
    assert by_external["id"] == "201711" and by_external["home_team"]["abbreviation"] == "MIA"
    assert asked(site, "fetch_games")[-1] == (["NBA_game_DeaWKdIIlEqlJGLrFtS5BiZz"],)
    esports = api.games_details(game="Natus VincereVitality46360.1458333333")
    assert esports["league"] == "CS2"


def test_games_details_unknown(site):
    with pytest.raises(fetch.PrizePicksNotFound, match="game NBA_game_nope not found"):
        api.games_details(game="NBA_game_nope")
    # a number is looked up in the schedule, which a game leaves once it is over
    with pytest.raises(fetch.PrizePicksNotFound) as e:
        api.games_details(game="999999999")
    assert str(e.value).startswith("game 999999999 is not on the schedule") and "external id" in str(e.value)


def test_games_bulk(site):
    asked_for = ["201711", "NBA_game_DeaWKdIIlEqlJGLrFtS5BiZz", "999999999", "NBA_game_nope", "72207"]
    out = api.games_bulk(games=asked_for)
    assert out["requested_count"] == 5 and out["found_count"] == 3
    assert out["not_found"] == ["999999999", "NBA_game_nope"]
    assert [gm["id"] for gm in out["games"]] == ["201711", "201711", "72207"]
    assert asked(site, "fetch_games") == [(), (["NBA_game_DeaWKdIIlEqlJGLrFtS5BiZz", "NBA_game_nope"],)]


# ---- shared pieces --------------------------------------------------------------------

def test_one_thread_builds_a_missing_piece(site, monkeypatch):
    import threading
    import time
    built = []

    def slow_board(league_id, state=None):
        built.append(league_id)
        time.sleep(0.05)
        return load("board_f1.json")
    monkeypatch.setattr(api, "fetch_board", slow_board)
    api._leagues()
    threads = [threading.Thread(target=api.projections_list, kwargs={"league": "F1"}) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert built == ["125"]
