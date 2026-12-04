"""Offline tests for prizepicks/parsers.py against the raw captures in
fixtures/ (taken 2026-12-03 and 2026-12-04, untrimmed; the large ones are
kept packed).

    python -m pytest prizepicks/test_parsers.py -q
"""
import gzip
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from prizepicks import parsers  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def load(name):
    opener = gzip.open if name.endswith(".gz") else open
    with opener(os.path.join(FIXTURES, name), "rt", encoding="utf-8") as f:
        return json.load(f)


def board(name):
    return parsers.parse_board(load(name))


def row(parsed, projection_id, full=False):
    found = next(r for r in parsed["projections"] if r["id"] == projection_id)
    return parsers.board_row(found, parsed, full=full)


# ---- values ---------------------------------------------------------------------------

@pytest.mark.parametrize("value, expected", [
    ("2026-12-03T19:30:00.000-05:00", "2026-12-04T00:30:00Z"),      # the site's clock is US Eastern
    ("2026-12-02T18:15:00Z", "2026-12-02T18:15:00Z"),
    ("2026-12-02T16:12:53.915645134Z", "2026-12-02T16:12:53Z"),
    ("Dec 02 2026 at 01:41PM ET", "2026-12-02T18:41:00Z"),          # a live score's own wording
    ("Jul 04 2026 at 09:05AM ET", "2026-07-04T13:05:00Z"),          # summer time
    ("0001-01-01T00:00:00Z", None),                                 # the site's "no time yet"
    ("", None), (None, None), ("soon", None), (12, None),
])
def test_utc(value, expected):
    assert parsers.utc(value) == expected


def test_link_colour_status_and_wager_types():
    assert parsers.link("https://static.prizepicks.com/images/manual/Tre Johnson.png") == (
        "https://static.prizepicks.com/images/manual/Tre%20Johnson.png")
    assert parsers.link("https://static.prizepicks.com/production/x-NBA%20%281%29.png") == (
        "https://static.prizepicks.com/production/x-NBA%20%281%29.png")
    assert parsers.link("") is None and parsers.link(None) is None
    assert parsers.colour("98002E") == "#98002E" and parsers.colour("#0fc6bb") == "#0fc6bb"
    assert parsers.colour(None) is None
    assert parsers.status("pre-game") == "pre_game" and parsers.status("in-progress") == "in_progress"
    assert parsers.status("scheduled") == "scheduled" and parsers.status("") is None
    assert parsers.wager_types("under_or_over") == ["under", "over"]
    assert parsers.wager_types("over") == ["over"] and parsers.wager_types(None) == []
    assert parsers.is_combo_ppid("CMBO_group_x") is True and parsers.is_combo_ppid("NBA_player_x") is False
    assert parsers.is_combo_ppid(None) is None


# ---- leagues --------------------------------------------------------------------------

def test_leagues():
    leagues = parsers.parse_leagues(load("leagues.json"))
    assert len(leagues) == 142
    assert sum(1 for lg in leagues if lg["projections_count"]) == 27
    nba = next(lg for lg in leagues if lg["id"] == "7")
    assert nba["name"] == "NBA" and nba["display_name"] == "NBA" and nba["icon"] == "basketball"
    assert nba["rank"] == 3 and nba["projections_count"] == 4414 and nba["parent"] is None
    assert nba["is_active"] is True and nba["has_last_five_games"] is True and nba["has_trending"] is True
    assert nba["has_live_projections"] is False and nba["is_free_to_play_enabled"] is True
    assert nba["image"] == "https://static.prizepicks.com/images/leagues/production/128.svg"
    assert nba["logo"].endswith("-NBA%20%281%29.png") and nba["full_logo"].endswith("onDkBkgd.png")
    assert nba["league_icon_id"] == 128 and nba["player_headshot_fallback"] is None
    assert len(nba["stat_types"]) == 28
    assert nba["stat_types"][0] == {"id": "19", "name": "Points", "short_name": None, "rank": 1,
                                    "last_five_games_ignored_league_ids": ["305"]}
    assert nba["stat_types"][1]["name"] == "Pts+Rebs+Asts" and nba["stat_types"][1]["short_name"] == "PRA"


def test_a_period_league_names_its_parent():
    leagues = parsers.parse_leagues(load("leagues.json"))
    half = next(lg for lg in leagues if lg["id"] == "80")
    assert half["name"] == "NBA2H" and half["parent"] == {"id": "7", "name": "NBA"}
    assert half["projections_count"] == 0 and half["stat_types"] == [] and half["full_logo"] is None


def test_leagues_of_a_state_leave_out_what_it_hides():
    names = [lg["name"] for lg in parsers.parse_leagues(load("leagues_state_ny.json"))]
    assert len(names) == 100 and "NBA" in names and "CFB" not in names and "CBB" not in names


# ---- boards ---------------------------------------------------------------------------

def test_board_nba():
    parsed = board("board_nba.json.gz")
    assert len(parsed["projections"]) == 4424 and len(parsed["players"]) == 130 and len(parsed["games"]) == 7
    assert len(parsed["stat_types"]) == 28 and parsed["league"]["name"] == "NBA"
    assert [r["rank"] for r in parsed["projections"][:3]] == [1, 2, 3]
    first = row(parsed, "17781259")
    assert list(first)[:3] == ["id", "player", "league"] and list(first)[-2:] == ["game", "score"]
    assert first["player"] == {
        "id": "353191", "name": "Giannis Antetokounmpo", "is_combo": False, "position": "F", "jersey_number": "7",
        "image": ("https://static.prizepicks.com/images/players/NBA/"
                  "Giannis_Antetokounmpo_NBA_player_pax9mc7B36xGIuRF8eR0Cf2i-450.webp"),
        "ppid": "NBA_player_pax9mc7B36xGIuRF8eR0Cf2i",
        "team": {"id": "212", "abbreviation": "MIA", "name": "Heat", "market": "Miami"},
    }
    assert first["league"] == {"id": "7", "name": "NBA", "ppid": "NBA"}
    assert first["stat_type"] == "Pts+Rebs+Asts" and first["stat_display_name"] == "PRA"
    assert first["stat_type_id"] == "106" and first["line_score"] == 69.5 and first["odds_type"] == "demon"
    assert first["projection_type"] == "Single Stat" and first["event_type"] == "team"
    assert first["description"] == "WAS" and first["duration"] == "Full" and first["promo"] is None
    assert first["wager_types"] == ["over"] and first["trending_count"] is None and first["rank"] == 1
    assert first["status"] == "pre_game" and first["is_live"] is False and first["is_in_game"] is False
    assert first["is_live_scored"] is True and first["is_promo"] is False and first["is_refundable"] is True
    assert first["has_adjusted_odds"] is True and first["is_today"] is True and first["is_within_20_hours"] is True
    assert first["start_time"] == "2026-12-04T00:30:00Z" and first["board_time"] == "2026-12-03T05:46:21Z"
    assert first["end_time"] is None and first["updated_at"] == "2026-12-03T12:40:15Z"
    assert first["group_key"] == "353191-106-NBA_game_DeaWKdIIlEqlJGLrFtS5BiZz-11-false"
    assert first["game"] == {
        "id": "201711", "external_id": "NBA_game_DeaWKdIIlEqlJGLrFtS5BiZz", "status": "scheduled", "is_live": False,
        "start_time": "2026-12-04T00:30:00Z",
        "home_team": {"id": "212", "abbreviation": "MIA", "name": "Heat"},
        "away_team": {"id": "198", "abbreviation": "WAS", "name": "Wizards"},
    }
    assert first["score"] is None


def test_board_counts_by_kind():
    parsed = board("board_nba.json.gz")
    rows = parsed["projections"]
    assert sum(1 for r in rows if r["odds_type"] == "demon") == 2325
    assert sum(1 for r in rows if r["odds_type"] == "goblin") == 1381
    assert sum(1 for r in rows if r["odds_type"] == "standard") == 718
    assert sum(1 for r in rows if r["trending_count"]) == 277
    assert sum(1 for r in rows if r["is_today"]) == 2727 == sum(1 for r in rows if r["is_within_20_hours"])
    assert sum(1 for r in rows if r["event_type"] == "combo") == 51
    assert sum(1 for p in parsed["players"].values() if p["is_combo"]) == 41
    assert sum(1 for r in rows if r["wager_types"] == ["under", "over"]) == 1018
    assert sum(1 for r in rows if r["wager_types"] == []) == 72
    assert {s["name"] for s in parsed["stat_types"]} >= {"Points", "Rebounds", "Pts+Rebs+Asts", "FG Attempted"}
    assert parsed["stat_types"][0]["rank"] <= parsed["stat_types"][1]["rank"]


def test_board_row_in_full_keeps_the_whole_player_and_game():
    parsed = board("board_nba.json.gz")
    full = row(parsed, "17781259", full=True)
    assert full["player"]["league"] == "NBA" and full["player"]["league_id"] == "7"
    assert full["player"]["team"]["colors"] == {"primary": "#98002E", "secondary": "#000000", "tertiary": "#98002E"}
    assert full["player"]["team"]["ppid"] == "NBA_team_tvgB9UbLXTIZiPJDlTUSmaFl"
    assert full["game"]["league"] == "NBA" and full["game"]["created_at"] == "2026-11-04T05:11:07Z"
    assert full["game"]["away_team"]["market"] == "Washington"
    assert full["game"]["away_team"]["logo"].endswith("WWizards_Primary_Icon%20%281%29.png")
    assert full["game"]["live"] is None and full["game"]["score"] is None and full["game"]["timing"] is None


def test_an_image_with_a_space_is_encoded():
    parsed = board("board_nba.json.gz")
    player = parsed["players"]["271616"]
    assert player["name"] == "Tre Johnson" and player["jersey_number"] == "12"
    assert player["image"] == "https://static.prizepicks.com/images/manual/Tre%20Johnson.png"
    assert player["team"]["abbreviation"] == "WAS" and player["team"]["market"] == "Washington"


def test_board_promo_fantasy_and_combo():
    parsed = board("board_nfl_promo.json.gz")
    assert len(parsed["projections"]) == 5843 and len(parsed["players"]) == 412 and len(parsed["games"]) == 14
    promos = [r for r in parsed["projections"] if r["is_promo"]]
    assert [r["id"] for r in promos] == ["17707500"]
    promo = row(parsed, "17707500")
    assert promo["promo"] == {"name": "taco", "discount_percentage": 35, "line_score": 39.5}
    assert promo["line_score"] == 61.5 and promo["end_time"] == "2026-12-04T01:15:00Z"
    assert promo["trending_count"] == 127252 and promo["wager_types"] == ["under", "over"]
    assert promo["player"]["name"] == "Kenneth Walker III" and promo["league"]["ppid"] is None
    assert promo["game"]["status"] == "created" and promo["game"]["home_team"]["abbreviation"] == "LA"
    assert sum(1 for r in parsed["projections"] if r["projection_type"] == "Fantasy Score") == 387
    assert all(r["promo"] is None for r in parsed["projections"] if r["id"] != "17707500")
    combo = parsed["players"]["371346"]
    assert combo["name"] == "Quinshon Judkins + Chase Brown" and combo["is_combo"] is True
    assert combo["jersey_number"] == "10 + 30" and combo["ppid"] == "CMBO_group_SM3F5twq6S44843NBau9Gr3l"
    assert combo["team"] == {"id": "13775", "abbreviation": "CLE/CIN", "name": "Browns/Bengals", "market": None,
                             "logo": None, "colors": {"primary": None, "secondary": None, "tertiary": None},
                             "ppid": None}


def test_board_live_rows_carry_their_score():
    parsed = board("board_tennis_live.json")
    rows = parsed["projections"]
    assert len(rows) == 130 and sum(1 for r in rows if r["is_live"]) == 22
    assert {r["event_type"] for r in rows} == {"matchup"}
    assert {r["duration"] for r in rows} == {"Full", "1st Set", "2nd Set"}
    live = row(parsed, "17716602")
    assert live["status"] == "in_progress" and live["is_live"] is True and live["is_in_game"] is True
    assert live["description"] == "Laura Pigossi" and live["is_today"] is False and live["is_within_20_hours"] is True
    assert live["player"]["image"] == "https://static.prizepicks.com/images/manual/Maria%20Head.png"
    score = live["score"]
    assert list(score)[0] == "id" and score["id"].isdigit()
    assert score["score"] == 4 and score["is_final"] is False and score["is_off_the_board"] is False
    assert score["is_retired"] is False and score["is_under_win_if_dnp"] is False
    assert score["updated_at"] == "2026-12-02T18:41:27Z"
    box = score["box_score"]
    assert box["game_external_id"] == "TNS_game_H7zIchEErin1Y5f3JS9jsLUq" and box["league"] == "TENNIS"
    assert box["status"] == "in_progress" and box["player_name"] == "Tatjana Maria" and box["is_final"] is False
    assert {"name": "TotalGames", "value": 4} in box["stats"] and box["stats_by_minute"] == []
    assert box["scheduled_at"] == "2026-12-02T18:15:00Z" and box["started_at"] == "2026-12-02T18:25:11Z"
    assert box["updated_at"] == "2026-12-02T18:41:00Z" and box["completed_at"] is None
    without = next(r for r in rows if r["score"] and r["score"]["box_score"] is None)
    assert without["score"]["score"] == 0


def test_board_game_in_play():
    game = board("board_tennis_live.json")["games"]["208189"]
    assert game["status"] == "in_progress" and game["period_type"] == "regulation" and game["sequence"] == 1
    assert game["home_team"]["name"] == "Tatjana Maria"
    assert game["home_team"]["ppid"] == "TNS_player_MXUXC3d7ioj4TwYH0OGFKITs"
    assert game["away_team"]["name"] == "Laura Pigossi" and game["league_ppid"] == "TENNIS"
    assert game["live"]["current_period"] == {"number": 1, "sequence": 1, "type": "regulation", "unit": "set"}
    assert game["live"]["match_score"]["sets"] == [
        {"number": 1, "away": 3, "games": None, "home": 1, "scheduled_at": None, "is_tiebreak": False}]
    assert game["live"]["progress"] == {"remaining": 2, "total": 3, "unit": "set"}
    assert game["timing"] == {"scheduled_at": "2026-12-02T18:15:00Z", "started_at": "2026-12-02T18:25:11Z",
                              "completed_at": None, "finalized_at": None}
    assert game["provider_data_updated_at"] == "2026-12-02T18:41:25Z"


def test_board_event_leagues_have_no_sides():
    golf = board("board_pga.json")
    assert len(golf["projections"]) == 79 and {r["event_type"] for r in golf["projections"]} == {"event"}
    assert golf["projections"][0]["description"] == "Albany"
    f1 = board("board_f1.json")
    first = parsers.board_row(f1["projections"][0], f1)
    assert first["tv_channel"] == "Piastri" and first["description"] == "Abu Dhabi GP"
    assert first["line_score"] == 2.65 and first["wager_types"] == [] and first["league"]["ppid"] is None
    assert first["is_today"] is False and first["is_within_20_hours"] is False and first["has_adjusted_odds"] is False
    assert first["player"]["ppid"] is None and first["player"]["team"]["abbreviation"] == "McLaren Mercedes"
    assert first["game"] == {"id": "208366", "external_id": "2026F1AbuGP20261", "status": "pre_game",
                             "is_live": False, "start_time": "2026-12-06T13:00:00Z", "home_team": None,
                             "away_team": None}


def test_board_row_without_a_game_keeps_the_id_it_names():
    parsed = board("board_cs2.json.gz")
    assert len(parsed["projections"]) == 262 and sum(1 for r in parsed["projections"] if not r["game_id"]) == 28
    orphan = row(parsed, "17776665")
    assert orphan["game"] == {"id": None, "external_id": "BORRACHEIROSShindeN46359.7083333333", "status": None,
                              "is_live": None, "start_time": None, "home_team": None, "away_team": None}
    assert orphan["duration"] == "MAPS 1-2" and orphan["description"] == "BORRACHEIROS MAPS 1-2"
    assert row(parsed, "17776665", full=True)["game"]["external_id"] == "BORRACHEIROSShindeN46359.7083333333"
    combo = parsed["players"]["323186"]
    assert combo["is_combo"] is True and combo["ppid"] is None and combo["team"]["colors"]["primary"] == "#0fc6bb"


def test_board_period_combo_and_fight_leagues():
    quarter = board("board_nba1q.json.gz")
    assert {r["event_type"] for r in quarter["projections"]} == {"team_with_duration"}
    assert {r["duration"] for r in quarter["projections"]} == {"1Q"} and quarter["league"]["name"] == "NBA1Q"
    assert quarter["projections"][0]["description"] == "WAS 1Q"
    specials = board("board_specials_combos.json")
    assert len(specials["projections"]) == 13 and all(p["is_combo"] for p in specials["players"].values())
    boxing = board("board_boxing.json")
    assert {r["event_type"] for r in boxing["projections"]} == {"matchup"}
    assert boxing["projections"][0]["line_score"] == 35.99


@pytest.mark.parametrize("name", ["board_empty.json", "board_hidden_in_state.json"])
def test_board_with_nothing_on_it(name):
    parsed = board(name)
    assert parsed == {"league": None, "projections": [], "players": {}, "games": {}, "stat_types": []}
    assert parsers.board_players(parsed) == []


def test_board_players_come_by_name():
    players = parsers.board_players(board("board_nba.json.gz"))
    assert len(players) == 130
    names = [p["name"].lower() for p in players]
    assert names == sorted(names)
    assert set(players[0]) == {"id", "name", "is_combo", "position", "jersey_number", "image", "league", "league_id",
                               "ppid", "team"}


@pytest.mark.parametrize("name", [
    "board_nba.json.gz", "board_nfl_promo.json.gz", "board_tennis_live.json", "board_pga.json", "board_f1.json",
    "board_cs2.json.gz", "board_specials_combos.json", "board_boxing.json", "board_nba1q.json.gz",
])
def test_every_board_row_is_whole(name):
    parsed = board(name)
    ids = [r["id"] for r in parsed["projections"]]
    assert len(ids) == len(set(ids))
    keys = None
    for parsed_row in parsed["projections"]:
        out = parsers.board_row(parsed_row, parsed)
        keys = keys or list(out)
        assert list(out) == keys
        assert out["id"] and out["player"] and out["player"]["name"] and out["stat_type"]
        assert isinstance(out["line_score"], (int, float)) and out["odds_type"] in ("standard", "goblin", "demon")
        assert out["start_time"].endswith("Z") and out["status"] in ("pre_game", "in_progress")
        assert out["game"] is None or out["game"]["external_id"]


# ---- games ----------------------------------------------------------------------------

def test_games_all():
    games = parsers.parse_games(load("games_all.json.gz"))
    assert len(games) == 3251 and sum(1 for gm in games if gm["is_live"]) == 47
    assert {gm["status"] for gm in games} == {"scheduled", "pre_game", "live", "in_progress", "created"}
    assert sum(1 for gm in games if gm["home_team"] is None) == 127
    assert len({gm["league"] for gm in games}) == 27
    keys = list(games[0])
    assert all(list(gm) == keys for gm in games)


def test_game_scheduled():
    [game] = parsers.parse_games(load("games_one_nba.json"))
    assert game["id"] == "201711" and game["external_id"] == "NBA_game_DeaWKdIIlEqlJGLrFtS5BiZz"
    assert game["league"] == "NBA" and game["status"] == "scheduled" and game["is_live"] is False
    assert game["start_time"] == "2026-12-04T00:30:00Z" and game["end_time"] is None
    assert game["home_team"] == {
        "id": "212", "abbreviation": "MIA", "name": "Heat", "market": "Miami",
        "logo": "https://static.prizepicks.com/production/2zrhl7kum3t6h1hc6w0des5lckah-MHeat_Primary_Icon.png",
        "colors": {"primary": "#98002E", "secondary": "#000000", "tertiary": "#98002E"},
        "ppid": "NBA_team_tvgB9UbLXTIZiPJDlTUSmaFl"}
    assert game["away_team"]["abbreviation"] == "WAS" and game["score"] is None and game["live"] is None


def test_game_live_soccer_baseball_and_esports():
    games = {gm["id"]: gm for gm in parsers.parse_games(load("games_all.json.gz"))}
    soccer = games["176668"]
    assert soccer["score"] == {"away": 0, "home": 1} and soccer["live"]["clock"] == "90:00+2"
    assert soccer["live"]["injury_time"]["announced_injury_time_mins"] == 3
    assert soccer["live"]["progress"] == {"remaining": 0, "total": 90, "unit": "minute"}
    assert soccer["home_team"]["market"] == "FC Salzburg" and soccer["league_ppid"].startswith("SCR_league_")
    baseball = games["72207"]
    assert baseball["scored_with"] == "sportradar" and baseball["live"]["count"]["outs"] == 1
    assert baseball["live"]["pitchers"]["away"]["first_name"] is None      # the site sends ''
    assert baseball["live"]["pitchers"]["home"]["last_name"] == "Pallante"
    assert baseball["timing"]["started_at"] == "2025-06-09T23:45:01Z"
    lineup = games["136054"]["live"]["current_lineup"]["away"]["order"]      # the site writes "Sequence"
    assert lineup[0] == {"number": 0, "sequence": 0, "first_name": "Paul", "id": "MLB_player_VBU9ezO4wyL3hzBua3diKyhh",
                         "jersey_number": "58", "last_name": "Blackburn", "order": 0, "position": 1,
                         "preferred_name": "Paul"}
    esports = games["83587"]
    assert esports["home_team"] is None and esports["away_team"] is None
    assert esports["score"] == {"team1": 1, "team2": 1} and esports["data_provider"] == "GRID"
    assert esports["live"]["games"][1] == {"number": 2, "is_finished": True, "map": "nuke",
                                           "score": {"team1": 12, "team2": 16}}
    assert esports["live"]["map_votes"][-1]["team_id"] is None
    assert esports["live"]["team1_name"] == "TPuDCATb TPu"
    tennis = games["77681"]
    first_set = tennis["live"]["match_score"]["sets"][0]
    assert first_set["number"] == 1 and first_set["scheduled_at"] == "2025-06-26T14:08:33Z"
    assert first_set["games"][0] == {"number": 1, "away": 15, "home": 40, "server": "home", "is_tiebreak": False,
                                     "winner": "home"}
    assert len(first_set["games"]) == 9


def test_games_by_id_esports_and_unknown():
    [game] = parsers.parse_games(load("games_esports.json"))
    assert game["external_id"] == "Natus VincereVitality46360.1458333333" and game["league"] == "CS2"
    assert game["status"] == "pre_game" and game["home_team"] is None
    assert len(parsers.parse_games(load("games_soccer_nine.json"))) == 9
    assert parsers.parse_games(load("games_unknown.json")) == []


# ---- players --------------------------------------------------------------------------

def test_player_details():
    player = parsers.parse_player_details(load("player_353191.json"))
    assert player == {
        "id": "353191", "name": "Giannis Antetokounmpo", "is_combo": False, "position": "F", "jersey_number": None,
        "image": ("https://static.prizepicks.com/images/players/NBA/"
                  "Giannis_Antetokounmpo_NBA_player_pax9mc7B36xGIuRF8eR0Cf2i-450.webp"),
        "league": "NBA", "league_id": "7", "ppid": "NBA_player_pax9mc7B36xGIuRF8eR0Cf2i",
        "team": {"id": "212", "abbreviation": "MIA", "name": "Heat", "market": "Miami", "logo": None,
                 "colors": {"primary": None, "secondary": None, "tertiary": None}, "ppid": None},
        "created_at": "2026-10-14T10:22:45Z", "updated_at": "2026-12-01T01:24:00Z",
    }


def test_player_details_leaves_out_the_feed_ids():
    text = json.dumps(parsers.parse_player_details(load("player_353191.json")))
    assert "DD8C4485A3FE" not in text       # the odds feed's id of the player
    assert "oddsjam" not in text and "swish" not in text and "fantasy_data" not in text


def test_player_details_combo_and_single_name_sport():
    combo = parsers.parse_player_details(load("player_combo_371306.json"))
    assert combo["name"] == "Bam Adebayo + Kyshawn George" and combo["is_combo"] is True
    assert combo["team"]["abbreviation"] == "MIA/WAS" and combo["team"]["name"] == "Heat/Wizards"
    tennis = parsers.parse_player_details(load("player_tennis_203183.json"))
    assert tennis["position"] == "Player" and tennis["league"] == "TENNIS" and tennis["league_id"] == "5"
    assert tennis["image"] == "https://static.prizepicks.com/images/manual/Maria%20Head.png"
    assert parsers.parse_player_details(load("player_not_found.json")) is None


# ---- history and box scores -----------------------------------------------------------

def test_history():
    history = parsers.parse_history(load("history_17781259.json"), "17781259")
    assert history["projection_id"] == "17781259"
    assert history["player"] == {"id": "353191", "name": "Giannis Antetokounmpo",
                                 "ppid": "NBA_player_pax9mc7B36xGIuRF8eR0Cf2i"}
    assert history["team"] == {"abbreviation": "MIA", "name": "Heat", "ppid": "NBA_team_tvgB9UbLXTIZiPJDlTUSmaFl"}
    assert history["league"] == "NBA" and history["stat_type"] == "Pts+Rebs+Asts"
    assert history["stat_type_id"] == "106" and history["period"] == 0
    assert [gm["stat_value"] for gm in history["games"]] == [41, 49, 48, 50, 50]
    assert history["games"][0] == {"game_external_id": "NBA_game_Y1wgtn2WcwOp3mcK7THQqvGB",
                                   "start_time": "2026-12-02T00:30:00Z", "opponent_abbreviation": "ATL",
                                   "is_away": False, "stat_value": 41}


def test_history_other_sports():
    soccer = parsers.parse_history(load("history_laliga.json"), "1")
    assert soccer["league"] == "Spanish Copa Del Rey" and soccer["player"]["name"] == "Antonio Martínez López"
    assert soccer["games"][0]["is_away"] is True and soccer["games"][0]["start_time"] == "2026-12-01T20:00:00Z"
    tennis = parsers.parse_history(load("history_tennis.json"), "2")
    assert tennis["stat_type"] == "TotalGames" and len(tennis["games"]) == 5
    promo = parsers.parse_history(load("history_nfl_promo.json"), "17707500")
    assert promo["player"]["id"] == "320186" and len(promo["games"]) == 5
    missing = parsers.parse_history(load("history_not_found.json"), "9")
    assert missing["games"] == [] and missing["player"]["id"] is None


def test_off_board_row_has_the_keys_of_an_on_board_one():
    nba = board("board_nba.json.gz")
    on_board = parsers.board_row(nba["projections"][0], nba, full=True)
    history = parsers.parse_history(load("history_off_board_mlb.json"), "15000000")
    player = parsers.parse_player_details(load("player_off_board_mlb.json"))
    out = parsers.off_board_row("15000000", history, player, {"id": "2", "name": "MLB", "stat_types": []})
    assert list(out) == list(on_board)
    assert out["id"] == "15000000" and out["player"]["name"] == "Juan Brito"
    assert out["league"] == {"id": "2", "name": "MLB", "ppid": None}
    assert (out["stat_type"], out["stat_display_name"], out["stat_type_id"]) == ("Runs", "Runs", "58")
    assert all(out[key] is None for key in out if key not in ("id", "player", "league", "stat_type",
                                                              "stat_display_name", "stat_type_id"))
    # without a league record (none is known) the league is null
    assert parsers.off_board_row("15000000", history, player, None)["league"] is None


def test_off_board_row_takes_the_boards_stat_name_by_id():
    tennis = parsers.parse_history(load("history_tennis.json"), "2")
    league = {"id": "5", "name": "TENNIS",
              "stat_types": [{"id": "62", "name": "Total Games", "short_name": None}]}
    out = parsers.off_board_row("2", tennis, parsers.history_player(tennis), league)
    assert out["stat_type"] == out["stat_display_name"] == "Total Games"
    shown = {"id": "106", "name": "Pts+Rebs+Asts", "short_name": "PRA"}
    nba = parsers.off_board_row("1", parsers.parse_history(load("history_17781259.json"), "1"), None,
                                {"id": "7", "name": "NBA", "stat_types": [shown]})
    assert (nba["stat_type"], nba["stat_display_name"]) == ("Pts+Rebs+Asts", "PRA")


def test_history_player_has_the_keys_of_a_board_player():
    history = parsers.parse_history(load("history_off_board_mlb.json"), "15000000")
    board_player = parsers.parse_player_details(load("player_off_board_mlb.json"))
    out = parsers.history_player(history)
    assert set(out) == set(board_player) - {"created_at", "updated_at"}
    assert out["id"] == "340139" and out["name"] == "Juan Brito" and out["is_combo"] is None
    assert out["team"]["abbreviation"] == "CIN" and out["team"]["ppid"] == "MLB_team_qsuJRyYaAtxRgI1LM62BYM8S"


def test_game_logs():
    logs = parsers.parse_game_logs(load("game_logs_353191.json"))
    assert len(logs) == 5
    first = logs[0]
    assert first["game_external_id"] == "NBA_game_Y1wgtn2WcwOp3mcK7THQqvGB"
    assert first["game_start_time"] == "2026-12-02T00:30:00Z" and first["league"] == "NBA"
    assert first["player_name"] == "Giannis Antetokounmpo" and first["type"] == "Player"
    assert first["team"] == "Heat" and first["team_abbreviation"] == "MIA" and first["team_aliases"] == ["MIA"]
    assert first["opponent_abbreviation"] == "ATL" and first["clock"] == "00:00" and first["period"] == 0
    assert first["is_final"] is True and first["is_full_game"] is False
    assert first["updated_at"] == "2026-12-02T16:12:53Z"
    assert len(first["stats"]) == 90 and len(first["stats_by_minute"]) == 14
    stats = {s["name"]: s["value"] for s in first["stats"]}
    assert stats["Points"] == 27 and stats["FantasyScore"] == 47.3 and stats["Pts+Rebs+Asts"] == 41
    assert stats["Minutes"] == "32:00" and stats["3-PTMade"] == 2 and stats["Tip-offsWon"] is None
    points = first["stats_by_minute"][0]
    assert points["name"] == "Points" and len(points["values"]) == 48 and sum(points["values"]) == 27


def test_game_logs_other_sports_and_none():
    nfl = parsers.parse_game_logs(load("game_logs_nfl.json"))[0]
    assert nfl["is_away"] is False and nfl["team_abbreviation"] == "KC" and nfl["opponent_abbreviation"] == "NYJ"
    assert {"name": "RushingYards", "value": 102} in nfl["stats"]
    tennis = parsers.parse_game_logs(load("game_logs_tennis.json"))[0]
    assert tennis["did_not_play"] is False and tennis["clock"] is None
    assert tennis["team_aliases"] == ["Tatjana Maria", "Sol Ailin Larraya Guidi"]
    assert {"name": "FinalFinishingPlace", "value": None} in tennis["stats"]
    assert parsers.parse_game_logs(load("game_logs_none.json")) == []
    assert parsers.parse_game_logs(load("game_logs_not_found.json")) == []


@pytest.mark.parametrize("key, expected", [
    ("Sequence", "sequence"), ("PlayerID", "player_id"), ("round_time_remaining", "round_time_remaining"),
    ("tiebreak", "is_tiebreak"), ("finished", "is_finished"), ("team1_name", "team1_name"), ("at-bat", "at_bat"),
])
def test_live_keys_are_snake_case(key, expected):
    assert parsers._live_key(key) == expected
