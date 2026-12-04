"""PrizePicks transport: plain curl_cffi with browser-impersonated TLS. No
browser, no login, no cookie, no token.

Two hosts, both the JSON API of the site's own board (app.prizepicks.com).
Most answers are JSON:API documents: `data` plus `included`, joined by type
and id.

  partner-api.prizepicks.com
    /projections?league_id=<id>&in_game=true[&state_code=NY]
        a league's whole board in ONE answer (NBA: 4,424 rows, 5 MB), with
        its players, teams, games, stat types and live scores. per_page,
        page, single_stat and game_mode change nothing there. An unknown
        league answers 200 with no rows.
  api.prizepicks.com
    /leagues?state_code=&game_mode=pickem   every league (142) with its stat filters
    /games[?external_game_ids=a,b]          the schedule: every game (3,251), or the ones named
    /players/<id>                           one player
    /players/<id>/last_five_games           a player's last five box scores
    /projections/<id>/history               the stat of a projection in the player's last five games

What the site counts, and what this module does about it (measured
2026-12-03 and 2026-12-04; notes/config/prizepicks.md has the numbers):

  * It serves the United States only: an exit elsewhere gets HTTP 403
    ("currently unavailable in your location"). Every exit is a US one.
  * The board host serves one address 2 calls a minute; the third is HTTP
    429 for 60 s, whatever the league. So every board call rides a NEW exit
    (config.PRIZEPICKS_BOARD_EXITS) and api.py keeps each league's board
    for under a minute.
  * /players/<id>, its last_five_games and /projections/<id>/history are
    watched by a bot manager: one address is served 20 calls that carry no
    cookie, then refused (HTTP 403 with a captcha link). So those calls
    ride an exit (config.PRIZEPICKS_WATCHED_EXITS) that is replaced after
    config.PRIZEPICKS_CALLS_PER_EXIT calls.
  * That bot manager sets a cookie on the first answer and refuses a curl
    call that brings it back. So every call goes out with no cookie at all.
  * /leagues and /games are not counted (30 and 40 calls in a row passed):
    they ride config.PRIZEPICKS_EXIT, the server's own address.
  * Only the TLS profile config.PRIZEPICKS_IMPERSONATE passes the watched
    paths from the server.

A fresh exit is itself refused now and then (HTTP 403, a 94-byte "There was
a problem processing your request", or the firewall's "Attention Required"
page): 15 to 19 of 20 fresh exits passed. A refused call is asked again on
the next exit of its list.

Failure taxonomy (scraper_errors; route_glue maps it to HTTP):
  PrizePicksUpstreamError  transport failure, 5xx, unexpected payload   retryable
  PrizePicksBlocked        401 / 403 / 429, or a page where JSON was expected   retryable
  PrizePicksBadRequest     the site rejected the parameters (400)       never retried
  PrizePicksNotFound       unknown player / projection                  never retried
"""
import random
import threading
import time
import uuid
from types import SimpleNamespace

import config
import egress
from scraper_errors import BadRequest, Blocked, NotFound, UpstreamError
from scraper_utils import retry, sessions
from prizepicks.refs import SITE

IMPERSONATE = config.PRIZEPICKS_IMPERSONATE   # chrome150: the server's plain "chrome" profile is refused on the watched paths
API = "https://api.prizepicks.com"
PARTNER = "https://partner-api.prizepicks.com"
API_TIMEOUT = 25
BOARD_TIMEOUT = 45          # the largest board is 6.7 MB before compression, through a proxy exit

# What app.prizepicks.com sends with every call to its API
# (samples/calls/p4-17-api_projections.request.json). The session adds the
# browser's own headers and the exit's Accept-Language.
API_HEADERS = {
    "accept": "application/json",
    "content-type": "application/json",
    "origin": SITE,
    "priority": "u=1, i",
    "referer": SITE + "/",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-site",
}

# The kinds of call, by what the site counts on them (see the docstring).
OPEN = "open"            # /leagues, /games
WATCHED = "watched"      # a player, a player's last games, a projection's history
BOARD = "board"          # a league's board on the partner host


class PrizePicksUpstreamError(UpstreamError):
    """Transport failure, 5xx or an unexpected payload — retryable."""


class PrizePicksBlocked(PrizePicksUpstreamError, Blocked):
    """401 / 403 / 429, or a page where JSON was expected — retryable."""


class PrizePicksBadRequest(BadRequest):
    """The site rejected the parameters (HTTP 400) — never retried."""


class PrizePicksNotFound(NotFound):
    """No such player or projection — never retried."""


# ---- exits and sessions ---------------------------------------------------------------

def exits(kind):
    """The exits a call of `kind` rides, one per attempt; a call with more
    attempts than exits stays on the last one (a new address each time)."""
    if kind == BOARD:
        ladder = tuple(config.PRIZEPICKS_BOARD_EXITS)
    elif kind == WATCHED:
        ladder = tuple(config.PRIZEPICKS_WATCHED_EXITS)
    else:
        ladder = (config.PRIZEPICKS_EXIT, *config.PRIZEPICKS_FALLBACK_EXITS)
    return ladder or (config.PRIZEPICKS_EXIT,)


def exit_for(kind, attempt):
    """The exit of a call's `attempt` (0 = the first try)."""
    ladder = exits(kind)
    return ladder[min(attempt, len(ladder) - 1)]


def attempts(kind):
    """How many times a call of `kind` is tried. The open calls keep the
    service's own count; a call that rides proxy exits takes the site's
    (config.PRIZEPICKS_PROXY_TRIES), because one fresh exit in five is
    refused and the retry costs only a new address."""
    if kind == OPEN:
        return max(config.MAX_RETRIES, 1)
    return max(config.PRIZEPICKS_PROXY_TRIES, len(exits(kind)), 1)


def _pause(kind):
    return config.RETRY_BACKOFF if kind == OPEN else config.PRIZEPICKS_PROXY_RETRY_PAUSE


def _visitor_headers():
    """The two headers the board makes up for a new visitor: a device id and
    the device line that repeats the visitor's analytics id."""
    stamp = int(time.time() * 1000)
    visitor = f"fb.1.{stamp}.{random.randrange(10 ** 17, 10 ** 18)}"
    return {
        "x-device-id": str(uuid.uuid4()),
        "x-device-info": ("anonymousId=,name=,os=mac,osVersion=10.15.7,platform=web,appVersion=,gameMode=pickem,"
                          f"stateCode=,fbp={visitor}"),
    }


def _new_session(exit_name):
    sess = egress.exit_session(exit_name, impersonate=IMPERSONATE)
    sess.headers.update(_visitor_headers())
    return sess


# One curl session per request thread and exit (a curl handle must not be
# shared across threads). The thread-local holds sessions only; nothing is
# carried from one call to the next: the cookies are cleared before each.
_local = threading.local()
_SESSIONS_PER_THREAD = 4


def _session(kind, exit_name):
    """The thread's session for a call of `kind` on `exit_name`. A board call
    gets a new one (a new address) every time."""
    store = sessions.thread_store(_local)
    key = (kind, exit_name)
    if kind == BOARD:
        sessions.drop_keyed(store, key)
    sess = sessions.keyed(store, key, lambda: _new_session(exit_name), _SESSIONS_PER_THREAD)
    sess.cookies.clear()
    return sess


def _drop_session(kind, exit_name):
    """Close the thread's session on that exit, so the next call rides a new
    connection (and, on a proxy exit, a new address)."""
    sessions.drop_keyed(sessions.thread_store(_local), (kind, exit_name))


def _count_call(kind, exit_name, sess):
    """After a call the site answered (a not-found answer is one too): a
    board session is spent at once, a watched one after
    config.PRIZEPICKS_CALLS_PER_EXIT calls (the site refuses an address
    from its 21st)."""
    if kind == BOARD:
        _drop_session(kind, exit_name)
        return
    if kind != WATCHED:
        return
    used = getattr(sess, "prizepicks_calls", 0) + 1
    sess.prizepicks_calls = used
    if used >= config.PRIZEPICKS_CALLS_PER_EXIT:
        _drop_session(kind, exit_name)


# ---- one request ----------------------------------------------------------------------

def _is_json(resp):
    return "json" in (resp.headers.get("content-type") or "").lower()


def refusal(text):
    """What a refusal's body says, in a few words (the four bodies seen)."""
    text = text or ""
    low = text.lower()
    if "captcha-delivery.com" in low:
        return "the site's bot manager refused this address"
    if "unavailable in your location" in low:
        return "the exit is outside the United States"
    if "problem processing your request" in low:
        return "the site refused this address"
    if "attention required" in low or "cloudflare" in low:
        return "the site's firewall refused this address"
    if "error 1015" in low or "rate limited" in low:
        return "this address is over the site's rate limit"
    return " ".join(text.split())[:120] or "no body"


def _message(resp):
    """The `message` or `error` of a JSON error body, or ''."""
    try:
        body = resp.json()
    except Exception:
        return ""
    if not isinstance(body, dict):
        return ""
    return str(body.get("message") or body.get("error") or "")[:200]


def classify(resp, label):
    """A 200 passes. A JSON 404 -> NotFound ({"error":"Record not found"} for
    a player, {"message":"Not Found"} for a projection); 400 -> BadRequest
    with the site's message; 401 / 403 / 429 -> Blocked, naming what refused;
    anything else -> upstream error."""
    status = resp.status_code
    if status == 200:
        return
    if status == 404 and _is_json(resp):
        raise PrizePicksNotFound(f"{label} not found")
    if status == 400 and _is_json(resp):
        raise PrizePicksBadRequest(_message(resp) or f"the site rejected {label}")
    if status == 429:
        raise PrizePicksBlocked(f"HTTP 429 for {label}: this address is over the site's rate limit")
    if status in (401, 403):
        raise PrizePicksBlocked(f"HTTP {status} for {label}: {refusal(resp.text)}")
    raise PrizePicksUpstreamError(f"HTTP {status} for {label}")


def _get(kind, url, params, label, timeout=API_TIMEOUT):
    """GET `url` -> the decoded JSON, tried on the exits of `kind` in turn."""
    state = {"attempt": 0}

    def once():
        exit_name = exit_for(kind, state["attempt"])
        state["exit"] = exit_name
        sess = _session(kind, exit_name)
        try:
            resp = sess.get(url, params=params or None, headers=API_HEADERS, timeout=timeout)
        except Exception as e:
            raise PrizePicksUpstreamError(f"request failed for {label}: {type(e).__name__}: {e}")
        try:
            classify(resp, label)
        except (PrizePicksNotFound, PrizePicksBadRequest):
            _count_call(kind, exit_name, sess)      # the site answered: the address has spent one of its calls all the same
            raise
        try:
            payload = resp.json()
        except Exception:
            raise PrizePicksBlocked(f"non-JSON answer for {label}: {refusal(resp.text)}")
        _count_call(kind, exit_name, sess)
        return payload

    def failed(error):
        _drop_session(kind, state.get("exit"))
        state["attempt"] += 1

    policy = SimpleNamespace(MAX_RETRIES=attempts(kind), RETRY_BACKOFF=_pause(kind))
    return retry.run(once, policy, PrizePicksUpstreamError, failed)


def _document(payload, label, kind=list):
    """A JSON:API answer whose `data` is of the kind expected."""
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), kind):
        raise PrizePicksUpstreamError(f"unexpected payload for {label}: {str(payload)[:160]!r}")
    return payload


# ---- the calls ------------------------------------------------------------------------

def fetch_board(league_id, state=None):
    """A league's whole board: {"data": [projection…], "included": [players,
    teams, games, stat types, scores…]}. `state` is a US state code in
    capitals; the site then leaves out what that state does not allow. An
    unknown league answers no rows."""
    params = {"league_id": str(league_id), "in_game": "true"}
    if state:
        params["state_code"] = state
    label = f"the board of league {league_id}"
    return _document(_get(BOARD, f"{PARTNER}/projections", params, label, timeout=BOARD_TIMEOUT), label)


def fetch_leagues(state=None):
    """Every league with its stat filters, as the board's own first call
    asks for them (state_code empty unless a state is given)."""
    params = {"state_code": state or "", "game_mode": "pickem"}
    return _document(_get(OPEN, f"{API}/leagues", params, "the league list"), "the league list")


def fetch_games(external_ids=None):
    """The schedule: every game the site lists, or the ones whose external
    ids are given (an unknown id is simply not in the answer). The site
    filters by external id only."""
    params = None
    label = "the game list"
    if external_ids:
        # the board asks with limit=50; the site reads no limit, so it is sent as the number asked
        params = {"external_game_ids": ",".join(external_ids), "limit": str(max(50, len(external_ids)))}
        label = f"{len(external_ids)} game(s)"
    return _document(_get(OPEN, f"{API}/games", params, label, timeout=BOARD_TIMEOUT), label)


def fetch_player(player_id):
    """One player: {"data": {"id", "type": "new_player", "attributes": …}}."""
    label = f"player {player_id}"
    return _document(_get(WATCHED, f"{API}/players/{player_id}", None, label), label, kind=dict)


def fetch_last_five_games(player_id):
    """A player's last five box scores: a list (empty for a player whose
    league the site keeps no box scores for)."""
    label = f"the last games of player {player_id}"
    payload = _get(WATCHED, f"{API}/players/{player_id}/last_five_games", None, label)
    if not isinstance(payload, list):
        raise PrizePicksUpstreamError(f"unexpected payload for {label}: {str(payload)[:160]!r}")
    return payload


def fetch_projection_history(projection_id):
    """A projection's stat in its player's last five games:
    {"games": […], "new_player_id", "stat_type", …}."""
    label = f"projection {projection_id}"
    payload = _get(WATCHED, f"{API}/projections/{projection_id}/history", None, label)
    if not isinstance(payload, dict) or not isinstance(payload.get("games"), list):
        raise PrizePicksUpstreamError(f"unexpected payload for {label}: {str(payload)[:160]!r}")
    return payload
