"""The /prizepicks/* endpoint functions (route_glue's route_table calls them
with the schema's loaded kwargs).

Caching sits here, on the upstream pieces, so endpoints that read the same
thing pay one fetch:

  prizepicks.board      a league's whole board, parsed (the site sends it
                        in one answer). projections/list,
                        projections/trending, projections/details and
                        players/list are views of it, and the pages of
                        projections/list are cut from it.
  prizepicks.leagues    the league list; every `league` param is matched
                        against it, and leagues/list is a view of it
  prizepicks.games      the schedule: games/list (without the old matches
                        the site never closed: _is_left_over), and a game
                        asked by its number
  prizepicks.player / .game_logs / .history / .games_by_id
                        one record each

The three big pieces (board, leagues, schedule) also stay in this process
for their TTL, and one thread at a time builds a missing one: the board
host serves an address 2 calls a minute, so 60 request threads must not
each ask for the same cold board.

The site has no call that answers one projection. projections/details reads
it from its league's board: the league comes from the `league` param, or
from the projection's last-five history (-> its player -> the player's
league), which the site keeps for single players of some leagues only. A
projection that has left the board answers from that history alone
(`is_on_board` false, the line fields null): the site keeps it for months,
so a projection id does not die with its game.
"""
import json
import math
import threading
from collections import OrderedDict
from datetime import datetime, timedelta, timezone

import config
from cache import cached_call
from prizepicks import cache_config as ttl
from prizepicks import parsers
from prizepicks import refs
from prizepicks.fetch import (PrizePicksNotFound, fetch_board, fetch_games, fetch_last_five_games, fetch_leagues,
                              fetch_player, fetch_projection_history)
from prizepicks.schemas import GAMES_PER_PAGE, ROWS_PER_PAGE
from scraper_utils import memo

MEMO_MAX = 8            # boards, the league list and the schedule kept in this process (a large board is ~10 MB parsed)

_memo = OrderedDict()
_memo_lock = threading.Lock()
_builders = {}
_builders_lock = threading.Lock()


# ---- shared pieces --------------------------------------------------------------------

def _one_at_a_time(key, fn):
    """fn() while holding the lock of `key`: the threads that want the same
    missing piece wait for the first one to bring it."""
    with _builders_lock:
        lock = _builders.setdefault(key, threading.Lock())
    with lock:
        return fn()


def _memoized(key, fn, ttl):
    return _one_at_a_time(key, lambda: memo.memoized(_memo, _memo_lock, MEMO_MAX, key, fn, ttl))


def _shared(name, params, build, cache_ttl):
    """An upstream piece several endpoints read: this process's copy, then
    the service's response cache (the pods share it), then build()."""
    seconds = cache_ttl.total_seconds()
    return memo.shared_raw(_memoized, "prizepicks.", seconds, name, params, build, cache_ttl)


def _leagues(state=None):
    return _shared("leagues", {"state": state}, lambda: parsers.parse_leagues(fetch_leagues(state)),
                   ttl.LEAGUES_CACHE)


def _league(ref):
    """A `league` param (an id or a name, any case) -> the league's record."""
    leagues = _leagues()
    if refs.ID_RE.match(ref):
        found = [lg for lg in leagues if lg["id"] == ref]
    else:
        wanted = ref.casefold()
        found = [lg for lg in leagues
                 if (lg["name"] or "").casefold() == wanted or (lg["display_name"] or "").casefold() == wanted]
    if not found:
        raise PrizePicksNotFound(f"league {ref} not found; leagues/list?include_empty=true names every league")
    return found[0]


def _league_stub(league):
    return {"id": league["id"], "name": league["name"]}


def _board(league_id, state=None):
    return _shared("board", {"league": league_id, "state": state},
                   lambda: parsers.parse_board(fetch_board(league_id, state)), ttl.BOARD_CACHE)


def _all_games():
    return _shared("games", {}, lambda: parsers.parse_games(fetch_games()), ttl.GAMES_CACHE)


def _pagination(page, per_page, total):
    return {"page": page, "items_per_page": per_page, "total_pages": math.ceil(total / per_page),
            "total_count": total}


def _page_of(rows, page, per_page):
    start = (page - 1) * per_page
    return rows[start:start + per_page]


# ---- leagues/list ---------------------------------------------------------------------

def leagues_list(state=None, include_empty=None):
    leagues = _leagues(state)
    if not include_empty:
        leagues = [lg for lg in leagues if (lg["projections_count"] or 0) > 0]
    return {"state": state, "count": len(leagues), "leagues": leagues}


# ---- projections ----------------------------------------------------------------------

def _stat_filter(board, league, wanted):
    """The stat a `stat_type` param names, folded for matching. A name the
    league does not have is a wrong value (the site would answer the whole
    board): ValueError -> 400, naming the stats on the board now."""
    on_board = []
    for row in board["projections"]:
        for name in (row["stat_type"], row["stat_display_name"]):
            if name and name not in on_board:
                on_board.append(name)
    known = set(n.casefold() for n in on_board)
    for stat in list(board["stat_types"]) + list(league["stat_types"]):
        for name in (stat["name"], stat["short_name"]):
            if name:
                known.add(name.casefold())
    folded = wanted.casefold()
    if known and folded not in known:
        listed = ", ".join(sorted(on_board, key=str.casefold)[:40]) or "none"
        raise ValueError(f"stat_type: {league['name']} has no stat named {wanted!r}. On its board now: {listed}.")
    return folded


def _team_matches(player, wanted):
    """True when a player's team is the one asked for: its abbreviation,
    name or market, any case. A combo's "MIA/WAS" matches either side."""
    team = (player or {}).get("team") or {}
    for value in (team.get("abbreviation"), team.get("name"), team.get("market")):
        if not value:
            continue
        if any(part.strip().casefold() == wanted for part in [value] + value.split("/")):
            return True
    return False


def _filtered(board, league, stat_type=None, odds_type=None, player=None, team=None, game=None, live_only=None,
              promo_only=None, trending_only=False):
    rows = board["projections"]
    players = board["players"]
    if stat_type:
        stat = _stat_filter(board, league, stat_type)
        # A stat's own name wins: "Points" is the Points lines alone, though
        # "Points (Combo)" is printed as "Points" too. A printed name
        # ("PRA", "3PTM") is matched only when no stat is called that.
        named = [r for r in rows if (r["stat_type"] or "").casefold() == stat]
        rows = named or [r for r in rows if (r["stat_display_name"] or "").casefold() == stat]
    if odds_type:
        rows = [r for r in rows if r["odds_type"] == odds_type]
    if player:
        if refs.ID_RE.match(player):
            rows = [r for r in rows if r["player_id"] == str(int(player))]
        else:
            part = player.casefold()
            rows = [r for r in rows if part in ((players.get(r["player_id"] or "") or {}).get("name") or "").casefold()]
    if team:
        wanted = team.casefold()
        rows = [r for r in rows if _team_matches(players.get(r["player_id"] or ""), wanted)]
    if game:
        key = "game_id" if refs.is_number_id(game) else "game_external_id"
        rows = [r for r in rows if r[key] == game]
    if live_only:
        rows = [r for r in rows if r["is_live"]]
    if promo_only:
        rows = [r for r in rows if r["is_promo"]]
    if trending_only:
        rows = [r for r in rows if r["trending_count"]]
    return rows


def _sorted(rows, sort):
    if sort == "trending":
        return sorted(rows, key=lambda r: (-(r["trending_count"] or 0), r["rank"] or 0))
    if sort == "start_time":
        return sorted(rows, key=lambda r: (r["start_time"] is None, r["start_time"] or "", r["rank"] or 0))
    return rows     # the board's own order


def _board_page(board, rows, page):
    return [parsers.board_row(r, board) for r in _page_of(rows, page, ROWS_PER_PAGE)]


def projections_list(league, stat_type=None, odds_type=None, player=None, team=None, game=None, live_only=None,
                     promo_only=None, state=None, sort="board", page=1):
    record = _league(league)
    board = _board(record["id"], state)
    rows = _sorted(_filtered(board, record, stat_type, odds_type, player, team, game, live_only, promo_only), sort)
    return {
        "league": _league_stub(record),
        "state": state,
        "sort": sort,
        "projections": _board_page(board, rows, page),
        "pagination": _pagination(page, ROWS_PER_PAGE, len(rows)),
    }


def projections_trending(league, state=None, page=1):
    record = _league(league)
    board = _board(record["id"], state)
    rows = _sorted(_filtered(board, record, trending_only=True), "trending")
    return {
        "league": _league_stub(record),
        "state": state,
        "projections": _board_page(board, rows, page),
        "pagination": _pagination(page, ROWS_PER_PAGE, len(rows)),
    }


def _fetch_history(projection):
    """The projection's last-five history, or {"missing": True} where the
    site has none (HTTP 404: a combo, esports, golf, F1, or an id that is
    no projection). The site keeps it after the projection has left the
    board (a September 2026 MLB line still answered in December). The miss
    is cached too: each ask is one of the 20 calls an address gets on the
    watched paths."""
    try:
        return parsers.parse_history(fetch_projection_history(projection), projection)
    except PrizePicksNotFound:
        return {"missing": True}


def _history_or_none(projection):
    history = cached_call("prizepicks.history", {"projection": projection}, _fetch_history, ttl.HISTORY_CACHE)
    return None if history.get("missing") else history


def _last_five(history):
    if not history:
        return None
    return {"stat_type": history["stat_type"], "period": history["period"], "league": history["league"],
            "games": history["games"]}


def _league_or_stub(league_id):
    """The league record of an id a player names, or a bare one when the
    league list no longer carries it."""
    try:
        return _league(league_id)
    except PrizePicksNotFound:
        return {"id": league_id, "name": None, "stat_types": []}


def _with_board_flag(out, on_board):
    """`is_on_board` second, after the id: the first thing a reader of one
    projection needs to know."""
    return {"id": out["id"], "is_on_board": on_board, **{k: v for k, v in out.items() if k != "id"}}


def _row_on(league_id, projection):
    """(row, board) where the board of `league_id` carries the projection."""
    board = _board(league_id)
    row = next((r for r in board["projections"] if r["id"] == projection), None)
    return (row, board) if row is not None else None


def projections_details(projection, league=None):
    """One projection: its row of its league's board with the whole player
    and game records, and the stat in the player's last five games.

    The board is the `league` asked for, or the one of the player its
    last-five history names (a quarter or half line's player belongs to that
    period's league, NBA1Q). A projection that has left the board (its game
    has started, or the line was taken down) still answers, from that
    history: the player, the league and the stat, `is_on_board` false and
    the line fields null. The site keeps the history for months, so a
    projection id stays answerable long after its game; one with no history
    (a combo, esports, golf, F1) is a 404 once it is off the board."""
    history = _history_or_none(projection)
    player_id = history["player"]["id"] if history else None
    asked = _league(league)["id"] if league else None
    if asked is None and not player_id:
        raise PrizePicksNotFound(
            f"projection {projection}: the site keeps no last-five history for it (a combo, esports, golf or F1 "
            "line has none, nor does an id that is no projection), and the league is found through that history. "
            "Pass league= (the league of its row in projections/list) to read it from that league's board.")
    player = _player_or_none(player_id) if asked is None else None
    first = asked or (player or {}).get("league_id")
    found = _row_on(first, projection) if first else None
    if found is None and asked and player_id:
        # the league asked for may not be the projection's own: try its player's
        player = _player_or_none(player_id)
        own = (player or {}).get("league_id")
        if own and own != asked:
            found = _row_on(own, projection)
    if found is not None:
        row, board = found
        out = _with_board_flag(parsers.board_row(row, board, full=True), True)
    elif history is not None:
        league_id = (player or {}).get("league_id") or asked
        record = _league_or_stub(league_id) if league_id else None
        shown = ({k: v for k, v in player.items() if k not in ("created_at", "updated_at")} if player
                 else parsers.history_player(history))
        out = _with_board_flag(parsers.off_board_row(projection, history, shown, record), False)
    else:
        raise PrizePicksNotFound(
            f"projection {projection} is not on the board of league {league}: it left the board when its game "
            "started or the line was taken down, and the site keeps no last-five history for it")
    out["last_five"] = _last_five(history)
    return out


def projections_last_five(projection):
    history = _history_or_none(projection)
    if history is None:
        raise PrizePicksNotFound(
            f"no last-five history for projection {projection}: the site keeps none for a combo, esports, golf or "
            "F1 line, nor for an id that is no projection")
    return history


# ---- players --------------------------------------------------------------------------

def players_list(league):
    record = _league(league)
    players = parsers.board_players(_board(record["id"]))
    return {"league": _league_stub(record), "count": len(players), "players": players}


def _fetch_player(player):
    return parsers.parse_player_details(fetch_player(player))


def _player(player):
    try:
        return cached_call("prizepicks.player", {"player": player}, _fetch_player, ttl.PLAYER_CACHE)
    except PrizePicksNotFound:
        raise PrizePicksNotFound(f"player {player} not found")


def _player_or_none(player):
    try:
        return _player(player)
    except PrizePicksNotFound:
        return None


def players_details(player):
    return _player(player)


def _fetch_game_logs(player):
    return parsers.parse_game_logs(fetch_last_five_games(player))


def players_game_logs(player):
    try:
        logs = cached_call("prizepicks.game_logs", {"player": player}, _fetch_game_logs, ttl.GAME_LOGS_CACHE)
    except PrizePicksNotFound:
        raise PrizePicksNotFound(f"player {player} not found")
    return {"player_id": player, "count": len(logs), "game_logs": logs}


# ---- games ----------------------------------------------------------------------------

def _league_names(record):
    """The names a league's games carry: its own, and its parent's for a
    period league (NBA1Q plays NBA's games)."""
    names = {(record["name"] or "").casefold()}
    if record["parent"] and record["parent"]["name"]:
        names.add(record["parent"]["name"].casefold())
    return names


def _now():
    return datetime.now(timezone.utc)


def _left_over_before():
    """The start time before which games/list takes a match for one the site
    never closed, in the form the games carry ("2026-11-27T08:00:00Z");
    None while config.PRIZEPICKS_STALE_GAME_DAYS is 0."""
    days = config.PRIZEPICKS_STALE_GAME_DAYS
    if not days:
        return None
    return (_now() - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_left_over(game, before):
    """True for a match that started before `before`: the site's schedule
    keeps old matches it never closed, still marked live (47 of 3,251 on
    2026-12-03, started 2025-06-09 to 2026-11-08). A game without a start
    time is kept."""
    return bool(before and game["start_time"] and game["start_time"] < before)


def games_list(league=None, status=None, page=1):
    before = _left_over_before()
    games = [gm for gm in _all_games() if not _is_left_over(gm, before)]
    record = _league(league) if league else None
    if record:
        names = _league_names(record)
        games = [gm for gm in games if (gm["league"] or "").casefold() in names]
    if status == "live":
        games = [gm for gm in games if gm["is_live"]]
    elif status == "upcoming":
        games = [gm for gm in games if not gm["is_live"]]
    games = sorted(games, key=lambda gm: (gm["start_time"] is None, gm["start_time"] or "", gm["id"] or ""))
    return {
        "league": _league_stub(record) if record else None,
        "status": status,
        "games": _page_of(games, page, GAMES_PER_PAGE),
        "pagination": _pagination(page, GAMES_PER_PAGE, len(games)),
    }


def _fetch_games_by_external(ids):
    return parsers.parse_games(fetch_games(json.loads(ids)))


def _games_by_external(external_ids):
    """{external id: game} for the ids the site knows."""
    if not external_ids:
        return {}
    games = cached_call("prizepicks.games_by_id", {"ids": json.dumps(external_ids, ensure_ascii=False)},
                        _fetch_games_by_external, ttl.GAMES_BY_ID_CACHE)
    return {gm["external_id"]: gm for gm in games if gm["external_id"]}


def _find_games(ids):
    """{id as asked: game} over a mix of game numbers and external ids. A
    number is looked up in the schedule (the site filters by external id
    only); the external ids go out in one call."""
    numbers = [i for i in ids if refs.is_number_id(i)]
    externals = [i for i in ids if not refs.is_number_id(i)]
    found = {}
    if numbers:
        by_number = {gm["id"]: gm for gm in _all_games()}
        found.update({i: by_number[i] for i in numbers if i in by_number})
    found.update({i: gm for i, gm in _games_by_external(externals).items() if i in externals})
    return found


def games_details(game):
    found = _find_games([game])
    if game not in found:
        if refs.is_number_id(game):
            raise PrizePicksNotFound(
                f"game {game} is not on the schedule: a game number is found there only, and a game leaves it once "
                "it is over. Ask for it by its external id (NFL_game_…, as projections/list and games/list return "
                "it): a finished game answers by that one too")
        raise PrizePicksNotFound(f"game {game} not found")
    return found[game]


def games_bulk(games):
    found = _find_games(games)
    rows = [found[i] for i in games if i in found]
    return {
        "requested_count": len(games),
        "found_count": len(rows),
        "not_found": [i for i in games if i not in found],
        "games": rows,
    }
