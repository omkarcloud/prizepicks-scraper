"""Offline tests for prizepicks/fetch.py: how an answer is read into the
error taxonomy, the links and headers of each call, and the exits a call
rides. Nothing here touches the network (the session is a stand-in).

    python -m pytest prizepicks/test_fetch.py -q
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from prizepicks import fetch  # noqa: E402
from scraper_errors import BadRequest, Blocked, NotFound, UpstreamError  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def raw(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as f:
        return f.read()


class Response:
    def __init__(self, text="", status=200, content_type="application/json"):
        self.status_code, self.text = status, text
        self.headers = {"content-type": content_type}

    def json(self):
        return json.loads(self.text)


class Cookies:
    def __init__(self):
        self.cleared = 0

    def clear(self):
        self.cleared += 1


class Session:
    """Answers from the test's one queue and records its requests."""

    def __init__(self, exit_name, queue, calls):
        self.exit_name, self.queue, self.calls = exit_name, queue, calls
        self.cookies, self.headers, self.closed = Cookies(), {}, False

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"exit": self.exit_name, "url": url, "params": params, "headers": headers,
                           "timeout": timeout, "session": self, "cookies_cleared": self.cookies.cleared})
        answer = self.queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def close(self):
        self.closed = True


@pytest.fixture
def wired(monkeypatch):
    """fetch.py on stand-in sessions: `wired(answers)` queues them and
    returns the state (the exits asked for, the sessions, the calls)."""
    state = {"exits": [], "profiles": [], "sessions": [], "calls": []}

    def install(answers):
        queue = list(answers)

        def exit_session(exit_name=None, impersonate="chrome", **kw):
            state["exits"].append(exit_name)
            state["profiles"].append(impersonate)
            sess = Session(exit_name, queue, state["calls"])
            state["sessions"].append(sess)
            return sess
        monkeypatch.setattr(fetch.egress, "exit_session", exit_session)
        return state

    monkeypatch.setattr(fetch.retry.time, "sleep", lambda s: None)
    monkeypatch.setattr(config, "MAX_RETRIES", 3)
    monkeypatch.setattr(config, "PRIZEPICKS_EXIT", "direct")
    monkeypatch.setattr(config, "PRIZEPICKS_FALLBACK_EXITS", ("datacenter:us", "us"))
    monkeypatch.setattr(config, "PRIZEPICKS_WATCHED_EXITS", ("us", "us", "datacenter:us"))
    monkeypatch.setattr(config, "PRIZEPICKS_BOARD_EXITS", ("datacenter:us", "datacenter:us", "us", "us"))
    monkeypatch.setattr(config, "PRIZEPICKS_CALLS_PER_EXIT", 15)
    monkeypatch.setattr(config, "PRIZEPICKS_PROXY_TRIES", 4)
    fetch._local.sessions = None
    yield install
    fetch._local.sessions = None


def ok(name):
    return Response(raw(name))


# ---- reading an answer ----------------------------------------------------------------

def test_error_classes_fit_the_shared_taxonomy():
    assert issubclass(fetch.PrizePicksUpstreamError, UpstreamError)
    assert issubclass(fetch.PrizePicksBlocked, Blocked) and issubclass(fetch.PrizePicksBlocked, UpstreamError)
    assert issubclass(fetch.PrizePicksBadRequest, BadRequest) and issubclass(fetch.PrizePicksNotFound, NotFound)
    assert not issubclass(fetch.PrizePicksNotFound, UpstreamError)


def test_classify_passes_a_200():
    assert fetch.classify(Response("{}"), "x") is None


@pytest.mark.parametrize("name", ["player_not_found.json", "history_not_found.json", "game_logs_not_found.json"])
def test_classify_not_found(name):
    with pytest.raises(fetch.PrizePicksNotFound, match="player 9 not found"):
        fetch.classify(Response(raw(name), 404), "player 9")


@pytest.mark.parametrize("name, content_type, says", [
    ("refused_bot_manager.json", "application/json", "bot manager"),
    ("refused_address.json", "application/json", "refused this address"),
    ("refused_location.json", "application/json", "outside the United States"),
    ("refused_firewall.html", "text/html", "firewall"),
])
def test_classify_refusals(name, content_type, says):
    with pytest.raises(fetch.PrizePicksBlocked, match=says):
        fetch.classify(Response(raw(name), 403, content_type), "the board of league 7")


def test_classify_rate_limit_bad_request_and_the_rest():
    with pytest.raises(fetch.PrizePicksBlocked, match="rate limit"):
        fetch.classify(Response("<html>error 1015</html>", 429, "text/html"), "the board of league 7")
    with pytest.raises(fetch.PrizePicksBadRequest, match="bad league"):
        fetch.classify(Response('{"error": "bad league"}', 400), "the board")
    with pytest.raises(fetch.PrizePicksUpstreamError) as e:
        fetch.classify(Response("oops", 502, "text/html"), "the game list")
    assert not isinstance(e.value, Blocked)
    with pytest.raises(fetch.PrizePicksUpstreamError):                 # an HTML 404 is no record's answer
        fetch.classify(Response("<html>", 404, "text/html"), "x")


def test_refusal_wording():
    assert fetch.refusal("") == "no body"
    assert fetch.refusal("  something\n else ") == "something else"
    assert "rate limit" in fetch.refusal("Error 1015 You are being rate limited")


# ---- the calls ------------------------------------------------------------------------

def test_board_call(wired):
    state = wired([ok("board_f1.json")])
    payload = fetch.fetch_board("125")
    assert len(payload["data"]) == 16
    [call] = state["calls"]
    assert call["url"] == "https://partner-api.prizepicks.com/projections"
    assert call["params"] == {"league_id": "125", "in_game": "true"}
    assert call["timeout"] == fetch.BOARD_TIMEOUT and call["exit"] == "datacenter:us"
    assert call["headers"] == fetch.API_HEADERS
    assert state["profiles"] == [config.PRIZEPICKS_IMPERSONATE] == ["chrome150"]


def test_board_call_with_a_state(wired):
    state = wired([ok("board_hidden_in_state.json")])
    assert fetch.fetch_board(184, "NY")["data"] == []
    assert state["calls"][0]["params"] == {"league_id": "184", "in_game": "true", "state_code": "NY"}


def test_the_page_headers():
    assert fetch.API_HEADERS["origin"] == "https://app.prizepicks.com"
    assert fetch.API_HEADERS["referer"] == "https://app.prizepicks.com/"
    assert fetch.API_HEADERS["sec-fetch-site"] == "same-site" and fetch.API_HEADERS["accept"] == "application/json"
    assert not any(k.lower() == "accept-language" for k in fetch.API_HEADERS)
    assert not any(k.lower() in ("cookie", "user-agent") for k in fetch.API_HEADERS)


def test_a_session_gets_a_new_visitor(wired):
    state = wired([ok("board_f1.json"), ok("board_f1.json")])
    fetch.fetch_board("125")
    fetch.fetch_board("125")
    first, second = state["sessions"]
    assert first.headers["x-device-id"] != second.headers["x-device-id"]
    assert len(first.headers["x-device-id"]) == 36
    assert first.headers["x-device-info"].startswith("anonymousId=,name=,os=mac,osVersion=10.15.7,platform=web,")
    assert ",fbp=fb.1." in first.headers["x-device-info"]


def test_every_board_call_rides_a_new_exit(wired):
    state = wired([ok("board_f1.json")] * 3)
    for _ in range(3):
        fetch.fetch_board("125")
    assert state["exits"] == ["datacenter:us"] * 3
    assert len(state["sessions"]) == 3 and all(s.closed for s in state["sessions"])


def test_a_refused_board_call_moves_down_its_exits(wired):
    refused = Response(raw("refused_address.json"), 403)
    limited = Response("error 1015", 429, "text/html")
    state = wired([refused, limited, refused, ok("board_f1.json")])
    assert len(fetch.fetch_board("125")["data"]) == 16
    assert state["exits"] == ["datacenter:us", "datacenter:us", "us", "us"]
    assert all(s.closed for s in state["sessions"])


def test_a_board_call_refused_on_every_try_is_blocked(wired):
    state = wired([Response(raw("refused_address.json"), 403)] * 4)
    with pytest.raises(fetch.PrizePicksBlocked):
        fetch.fetch_board("125")
    assert len(state["calls"]) == 4


def test_leagues_and_games_ride_the_own_address_and_keep_the_session(wired):
    state = wired([ok("leagues.json"), ok("games_one_nba.json"), ok("games_esports.json"), ok("games_unknown.json")])
    assert len(fetch.fetch_leagues()["data"]) == 142
    fetch.fetch_games(["NBA_game_DeaWKdIIlEqlJGLrFtS5BiZz"])
    fetch.fetch_games(["Natus VincereVitality46360.1458333333", "x"])
    assert fetch.fetch_games()["data"] == []
    assert state["exits"] == ["direct"] and not state["sessions"][0].closed
    leagues, one, two, every = state["calls"]
    assert leagues["url"] == "https://api.prizepicks.com/leagues"
    assert leagues["params"] == {"state_code": "", "game_mode": "pickem"}
    assert one["url"] == "https://api.prizepicks.com/games"
    assert one["params"] == {"external_game_ids": "NBA_game_DeaWKdIIlEqlJGLrFtS5BiZz", "limit": "50"}
    assert two["params"]["external_game_ids"] == "Natus VincereVitality46360.1458333333,x"
    assert every["params"] is None


def test_games_limit_follows_a_long_list(wired):
    state = wired([ok("games_unknown.json")])
    fetch.fetch_games([f"g{n}" for n in range(120)])
    assert state["calls"][0]["params"]["limit"] == "120"


def test_leagues_of_a_state(wired):
    state = wired([ok("leagues_state_ny.json")])
    assert len(fetch.fetch_leagues("NY")["data"]) == 100
    assert state["calls"][0]["params"] == {"state_code": "NY", "game_mode": "pickem"}


def test_a_refused_open_call_falls_back_to_the_proxy_exits(wired):
    state = wired([Response(raw("refused_location.json"), 403), Response(raw("refused_address.json"), 403),
                   ok("leagues.json")])
    assert len(fetch.fetch_leagues()["data"]) == 142
    assert state["exits"] == ["direct", "datacenter:us", "us"]


def test_watched_calls(wired):
    state = wired([ok("player_353191.json"), ok("game_logs_353191.json"), ok("history_17781259.json")])
    assert fetch.fetch_player("353191")["data"]["id"] == "353191"
    assert len(fetch.fetch_last_five_games("353191")) == 5
    assert fetch.fetch_projection_history("17781259")["new_player_id"] == 353191
    assert [c["url"] for c in state["calls"]] == [
        "https://api.prizepicks.com/players/353191",
        "https://api.prizepicks.com/players/353191/last_five_games",
        "https://api.prizepicks.com/projections/17781259/history",
    ]
    assert state["exits"] == ["us"]                     # one exit, kept for the three calls
    assert all(c["params"] is None and c["headers"] == fetch.API_HEADERS for c in state["calls"])


def test_every_call_goes_out_without_cookies(wired):
    state = wired([ok("player_353191.json")] * 3)
    for _ in range(3):
        fetch.fetch_player("353191")
    assert [c["cookies_cleared"] for c in state["calls"]] == [1, 2, 3]


def test_a_watched_exit_is_replaced_after_its_calls(wired, monkeypatch):
    monkeypatch.setattr(config, "PRIZEPICKS_CALLS_PER_EXIT", 3)
    state = wired([ok("player_353191.json")] * 7)
    for _ in range(7):
        fetch.fetch_player("353191")
    assert state["exits"] == ["us", "us", "us"]
    assert [s.closed for s in state["sessions"]] == [True, True, False]
    assert [c["session"] for c in state["calls"]].count(state["sessions"][0]) == 3


def test_a_not_found_answer_counts_as_one_of_an_exits_calls(wired, monkeypatch):
    monkeypatch.setattr(config, "PRIZEPICKS_CALLS_PER_EXIT", 3)
    missing = Response(raw("history_not_found.json"), 404)
    state = wired([missing, ok("player_353191.json"), missing, ok("player_353191.json")])
    for call in (fetch.fetch_projection_history, fetch.fetch_player, fetch.fetch_projection_history):
        try:
            call("5")
        except fetch.PrizePicksNotFound:
            pass
    assert state["sessions"][0].closed                  # three calls on the address, two of them not found
    fetch.fetch_player("353191")
    assert state["exits"] == ["us", "us"] and not state["sessions"][1].closed


def test_a_refused_watched_call_takes_a_new_exit(wired):
    state = wired([Response(raw("refused_bot_manager.json"), 403), Response(raw("refused_address.json"), 403),
                   ok("player_353191.json")])
    assert fetch.fetch_player("353191")["data"]["id"] == "353191"
    assert state["exits"] == ["us", "us", "datacenter:us"]
    assert [s.closed for s in state["sessions"]] == [True, True, False]


def test_not_found_is_not_retried(wired):
    state = wired([Response(raw("player_not_found.json"), 404)])
    with pytest.raises(fetch.PrizePicksNotFound, match="player 1 not found"):
        fetch.fetch_player("1")
    assert len(state["calls"]) == 1
    state = wired([Response(raw("history_not_found.json"), 404)])
    with pytest.raises(fetch.PrizePicksNotFound, match="projection 5 not found"):
        fetch.fetch_projection_history("5")


def test_a_transport_failure_is_retried(wired):
    state = wired([RuntimeError("connection reset"), ok("game_logs_none.json")])
    assert fetch.fetch_last_five_games("371306") == []
    assert len(state["calls"]) == 2 and state["sessions"][0].closed


def test_a_page_where_json_was_expected_is_a_block(wired):
    wired([Response(raw("refused_firewall.html"), 200, "text/html")] * 4)
    with pytest.raises(fetch.PrizePicksBlocked, match="non-JSON"):
        fetch.fetch_player("353191")


def test_an_unexpected_payload_is_an_upstream_error(wired):
    wired([Response('{"data": {}}')])
    with pytest.raises(fetch.PrizePicksUpstreamError, match="unexpected payload"):
        fetch.fetch_board("7")
    wired([Response('{"data": []}')])
    with pytest.raises(fetch.PrizePicksUpstreamError, match="unexpected payload"):
        fetch.fetch_player("7")
    wired([Response('{"error": "x"}')])
    with pytest.raises(fetch.PrizePicksUpstreamError, match="unexpected payload"):
        fetch.fetch_last_five_games("7")
    wired([Response("[]")])
    with pytest.raises(fetch.PrizePicksUpstreamError, match="unexpected payload"):
        fetch.fetch_projection_history("7")


def test_exits_and_attempts(monkeypatch):
    monkeypatch.setattr(config, "PRIZEPICKS_EXIT", "direct")
    monkeypatch.setattr(config, "PRIZEPICKS_FALLBACK_EXITS", ())
    monkeypatch.setattr(config, "PRIZEPICKS_BOARD_EXITS", ("datacenter:us", "us"))
    monkeypatch.setattr(config, "PRIZEPICKS_PROXY_TRIES", 4)
    monkeypatch.setattr(config, "MAX_RETRIES", 3)
    assert fetch.exits(fetch.OPEN) == ("direct",) and fetch.attempts(fetch.OPEN) == 3
    assert fetch.exit_for(fetch.OPEN, 2) == "direct"
    assert fetch.attempts(fetch.BOARD) == 4
    assert [fetch.exit_for(fetch.BOARD, n) for n in range(4)] == ["datacenter:us", "us", "us", "us"]
