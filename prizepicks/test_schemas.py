"""Offline tests for the /prizepicks/* request schemas and the reference
resolvers.

    python -m pytest prizepicks/test_schemas.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from prizepicks import refs, schemas  # noqa: E402
from schema_fields import load_query  # noqa: E402

BOARD_LINK = "https://app.prizepicks.com/board?league=NBA&projection_id=17781259"


# ---- refs --------------------------------------------------------------------------

@pytest.mark.parametrize("value, expected", [
    ("NBA", "NBA"), (" nba ", "nba"), ("La Liga", "La Liga"), ("La   Liga", "La Liga"), ("NFL1H", "NFL1H"),
    ("Ligue 1", "Ligue 1"), ("7", "7"), ("007", "7"), ("531", "531"),
    (BOARD_LINK, "NBA"),
    ("https://app.prizepicks.com/board?league=La%20Liga", "La Liga"),
    ("app.prizepicks.com/board?league=NFL", "NFL"),
    ("//app.prizepicks.com/board?league_id=9", "9"),
])
def test_resolve_league(value, expected):
    assert refs.resolve_league(value) == expected


@pytest.mark.parametrize("value", [
    "", "   ", "N" * 41, "nba;drop", "<b>", "https://app.prizepicks.com/board", "https://example.com/board?league=NBA",
    "https://prizepicks.com.evil.io/board?league=NBA",
])
def test_resolve_league_rejects(value):
    with pytest.raises(ValueError) as e:
        refs.resolve_league(value)
    assert "league" in str(e.value).lower() or "prizepicks.com" in str(e.value)


@pytest.mark.parametrize("value, expected", [
    ("17781259", "17781259"), (" 17781259 ", "17781259"), (BOARD_LINK, "17781259"),
    ("app.prizepicks.com/board?projection_id=5", "5"),
])
def test_resolve_projection(value, expected):
    assert refs.resolve_projection(value) == expected


@pytest.mark.parametrize("value", ["", "abc", "17781259a", "1" * 13, "-5", "1.5",
                                   "https://app.prizepicks.com/board?league=NBA",
                                   "https://example.com/?projection_id=5"])
def test_resolve_projection_rejects(value):
    with pytest.raises(ValueError):
        refs.resolve_projection(value)


def test_resolve_player():
    assert refs.resolve_player(" 353191 ") == "353191"
    for bad in ("", "giannis", "353191x", "NBA_player_pax9mc7B36xGIuRF8eR0Cf2i"):
        with pytest.raises(ValueError, match="player id"):
            refs.resolve_player(bad)


@pytest.mark.parametrize("value, expected", [
    ("201711", "201711"), (" 0201711 ", "201711"),
    ("NBA_game_DeaWKdIIlEqlJGLrFtS5BiZz", "NBA_game_DeaWKdIIlEqlJGLrFtS5BiZz"),
    ("Natus VincereVitality46360.1458333333", "Natus VincereVitality46360.1458333333"),
    ("Barça eSportsUCAM Esports Club46359.5625", "Barça eSportsUCAM Esports Club46359.5625"),
    ("2026F1AbuGP20261", "2026F1AbuGP20261"),
])
def test_resolve_game(value, expected):
    assert refs.resolve_game(value) == expected
    assert refs.is_number_id(refs.resolve_game(value)) == expected.isdigit()


@pytest.mark.parametrize("value", ["", "  ", "a,b", "x" * 121, "1" * 13])
def test_resolve_game_rejects(value):
    with pytest.raises(ValueError, match="game id"):
        refs.resolve_game(value)


def test_resolve_games():
    assert refs.resolve_games("201711, NBA_game_x ,201711,,") == ["201711", "NBA_game_x"]
    with pytest.raises(ValueError):
        refs.resolve_games(" , ")
    ids = ",".join(str(100000 + n) for n in range(refs.MAX_BULK_GAMES))
    assert len(refs.resolve_games(ids)) == 400
    with pytest.raises(ValueError, match="At most 400"):
        refs.resolve_games(ids + ",999999")


def test_resolve_state():
    assert refs.resolve_state("ny") == "NY" and refs.resolve_state(" Ca ") == "CA" and refs.resolve_state("dc") == "DC"
    assert len(refs.US_STATES) == 51
    for bad in ("", "ZZ", "New York", "N", "ON"):
        with pytest.raises(ValueError, match="US state"):
            refs.resolve_state(bad)


# ---- schemas -----------------------------------------------------------------------

def ok(schema, query):
    data, error = load_query(schema, query)
    assert error is None, error
    return data


def bad(schema, query, field):
    data, error = load_query(schema, query)
    assert data is None and field in error["errors"], error
    return error["errors"][field]


def test_every_field_has_a_description():
    for name in dir(schemas):
        schema = getattr(schemas, name)
        if isinstance(schema, type) and issubclass(schema, schemas.BaseSchema) and schema is not schemas.BaseSchema:
            for field_name, field in schema().fields.items():
                assert field.metadata.get("description"), f"{name}.{field_name}"


def test_leagues_list():
    assert ok(schemas.LeaguesListSchema, {}) == {"state": None, "include_empty": None}
    assert ok(schemas.LeaguesListSchema, {"state": "ny", "include_empty": "true"}) == {
        "state": "NY", "include_empty": True}
    assert "US state" in bad(schemas.LeaguesListSchema, {"state": "ZZ"}, "state")[0]
    assert "true or false" in bad(schemas.LeaguesListSchema, {"include_empty": "maybe"}, "include_empty")[0]
    bad(schemas.LeaguesListSchema, {"league": "NBA"}, "league")           # an unknown param is refused


def test_projections_list_defaults():
    assert ok(schemas.ProjectionsListSchema, {"league": "NBA"}) == {
        "league": "NBA", "stat_type": None, "odds_type": None, "player": None, "team": None, "game": None,
        "live_only": None, "promo_only": None, "state": None, "sort": "board", "page": 1}


def test_projections_list_filters():
    data = ok(schemas.ProjectionsListSchema, {
        "league": BOARD_LINK, "stat_type": " Pts+Rebs+Asts ", "odds_type": "Demon", "player": "Giannis",
        "team": "mia", "game": "NBA_game_DeaWKdIIlEqlJGLrFtS5BiZz", "live_only": "1", "promo_only": "false",
        "state": "tx", "sort": "TRENDING", "page": "3"})
    assert data == {"league": "NBA", "stat_type": "Pts+Rebs+Asts", "odds_type": "demon", "player": "Giannis",
                    "team": "mia", "game": "NBA_game_DeaWKdIIlEqlJGLrFtS5BiZz", "live_only": True,
                    "promo_only": False, "state": "TX", "sort": "trending", "page": 3}
    assert ok(schemas.ProjectionsListSchema, {"league": "7", "sort": ""})["sort"] == "board"
    assert ok(schemas.ProjectionsListSchema, {"league": "7", "stat_type": ""})["stat_type"] is None


def test_projections_list_rejects():
    assert "Missing data" in bad(schemas.ProjectionsListSchema, {}, "league")[0]
    assert "league name" in bad(schemas.ProjectionsListSchema, {"league": "<x>"}, "league")[0]
    assert "standard, goblin, demon" in bad(schemas.ProjectionsListSchema,
                                            {"league": "NBA", "odds_type": "angel"}, "odds_type")[0]
    assert "board, trending, start_time" in bad(schemas.ProjectionsListSchema,
                                                {"league": "NBA", "sort": "price"}, "sort")[0]
    bad(schemas.ProjectionsListSchema, {"league": "NBA", "page": "0"}, "page")
    bad(schemas.ProjectionsListSchema, {"league": "NBA", "page": "201"}, "page")
    bad(schemas.ProjectionsListSchema, {"league": "NBA", "page": "two"}, "page")
    bad(schemas.ProjectionsListSchema, {"league": "NBA", "player": "x" * 81}, "player")
    bad(schemas.ProjectionsListSchema, {"league": "NBA", "team": "x" * 81}, "team")
    bad(schemas.ProjectionsListSchema, {"league": "NBA", "stat_type": "x" * 81}, "stat_type")
    bad(schemas.ProjectionsListSchema, {"league": "NBA", "game": "a,b"}, "game")
    bad(schemas.ProjectionsListSchema, {"league": "NBA", "live_only": "maybe"}, "live_only")
    bad(schemas.ProjectionsListSchema, {"league": "NBA", "state": "Texas"}, "state")
    bad(schemas.ProjectionsListSchema, {"league": "NBA", "limit": "10"}, "limit")


def test_projections_trending():
    assert ok(schemas.ProjectionsTrendingSchema, {"league": "nfl"}) == {"league": "nfl", "state": None, "page": 1}
    assert ok(schemas.ProjectionsTrendingSchema, {"league": "9", "state": "fl", "page": "2"}) == {
        "league": "9", "state": "FL", "page": 2}
    bad(schemas.ProjectionsTrendingSchema, {}, "league")
    bad(schemas.ProjectionsTrendingSchema, {"league": "NFL", "sort": "board"}, "sort")


def test_projection_schemas():
    assert ok(schemas.ProjectionsDetailsSchema, {"projection": "17781259"}) == {
        "projection": "17781259", "league": None}
    assert ok(schemas.ProjectionsDetailsSchema, {"projection": BOARD_LINK, "league": "nba"}) == {
        "projection": "17781259", "league": "nba"}
    assert ok(schemas.ProjectionsLastFiveSchema, {"projection": BOARD_LINK}) == {"projection": "17781259"}
    assert "projection id" in bad(schemas.ProjectionsDetailsSchema, {"projection": "abc"}, "projection")[0]
    assert "Missing data" in bad(schemas.ProjectionsLastFiveSchema, {}, "projection")[0]
    assert "Must not be empty" in bad(schemas.ProjectionsLastFiveSchema, {"projection": " "}, "projection")[0]
    bad(schemas.ProjectionsLastFiveSchema, {"projection": "1", "league": "NBA"}, "league")
    bad(schemas.ProjectionsDetailsSchema, {"projection": "1", "league": "<"}, "league")


def test_player_schemas():
    assert ok(schemas.PlayersListSchema, {"league": "La Liga"}) == {"league": "La Liga"}
    bad(schemas.PlayersListSchema, {}, "league")
    assert ok(schemas.PlayerSchema, {"player": "353191"}) == {"player": "353191"}
    assert "player id" in bad(schemas.PlayerSchema, {"player": "giannis"}, "player")[0]
    bad(schemas.PlayerSchema, {}, "player")


def test_game_schemas():
    assert ok(schemas.GamesListSchema, {}) == {"league": None, "status": None, "page": 1}
    assert ok(schemas.GamesListSchema, {"league": "nba", "status": "LIVE", "page": "2"}) == {
        "league": "nba", "status": "live", "page": 2}
    assert "upcoming, live" in bad(schemas.GamesListSchema, {"status": "final"}, "status")[0]
    bad(schemas.GamesListSchema, {"league": "<"}, "league")
    assert ok(schemas.GameSchema, {"game": "201711"}) == {"game": "201711"}
    assert ok(schemas.GameSchema, {"game": "Natus VincereVitality46360.1458333333"}) == {
        "game": "Natus VincereVitality46360.1458333333"}
    assert "game id" in bad(schemas.GameSchema, {"game": "a,b"}, "game")[0]
    bad(schemas.GameSchema, {}, "game")
    assert ok(schemas.GamesBulkSchema, {"games": "201711, NBA_game_x"}) == {"games": ["201711", "NBA_game_x"]}
    assert "At most 400" in bad(schemas.GamesBulkSchema, {"games": ",".join(str(n) for n in range(1, 402))},
                                "games")[0]
    bad(schemas.GamesBulkSchema, {}, "games")
    bad(schemas.GamesBulkSchema, {"games": " , "}, "games")
