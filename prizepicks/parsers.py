"""JSON -> clean dicts for every /prizepicks/* endpoint. Pure functions, no I/O.

The fixtures in fixtures/ are raw answers of the site's own API, taken
2026-12-03 (the boards, leagues, games, players, histories and box scores)
and 2026-12-04 (the refusals), untrimmed.

Most answers are JSON:API documents: the rows in `data`, every record they
point at once in `included`, joined by (type, id). A board row (a
projection) points at its player, game, league, stat type, duration and, in
play, a live score; a player and a game point at their teams.

What the site's values mean, as read from the fixtures:
  * Times carry the US Eastern offset (-05:00); they come out in UTC.
  * A colour is six hex digits without the hash; it comes out with one.
  * `description` on a projection is who or what the pick is against: the
    opponent's abbreviation (4,373 of 4,373 NBA rows), "WAS 1Q" for a period
    pick, the opponent's name in tennis, the event's name in golf and F1.
  * A promo row keeps the regular line in `line_score` and the discounted
    one in `flash_sale_line_score` (61.5 and 39.5 at 35% off).
  * `hr_20` is present (true) on a row whose game starts within 20 hours
    or has started, and absent on later ones: true on every row up to
    17.3 hours ahead and absent on every row 24 hours ahead or more, over
    12 boards (2026-12-03 and 2026-12-04). It comes out as
    `is_within_20_hours`. `today` is the site's own mark of today's rows
    (`is_today`): it is absent on some rows that do start the same day, so
    it is passed on as sent, not worked out here.
  * A combo ("Player A + Player B") is a player of its own, `combo` true,
    with a team like "CLE/CIN".
  * A box score keys its stats by the site's own labels ("Points",
    "Pts+Rebs+Asts", "3-PTMade"): they come out as a list of name / value,
    and the per-minute series as a list of name / values.
"""
import re
from datetime import datetime
from urllib.parse import quote

from scraper_utils.dates import iso_utc as _iso_utc
from scraper_utils.dates import wall_clock_utc
from scraper_utils.text import lower_snake, stripped
from scraper_utils.values import as_dict, as_list, bool_or_none, g, number, to_int

SITE_ZONE = "America/New_York"      # the zone of a time the site writes out in words ("Dec 02 2026 at 01:41PM ET")
_ZERO_TIME = "0001-01-01"           # the site's "no time yet"
_WORDS_TIME_RE = re.compile(r"^([A-Z][a-z]{2} \d{1,2} \d{4}) at (\d{1,2}:\d{2}[AP]M) ET$")
_BY_MINUTE = "ByMinute"


# ---- values ---------------------------------------------------------------------------

def utc(value):
    """A time the site wrote -> 'YYYY-MM-DDTHH:MM:SSZ'. Reads its ISO times
    (any offset), its "Dec 02 2026 at 01:41PM ET" and its zero time (None)."""
    text = stripped(value)
    if not text or text.startswith(_ZERO_TIME):
        return None
    match = _WORDS_TIME_RE.match(text)
    if match:
        try:
            clock = datetime.strptime(f"{match.group(1)} {match.group(2)}", "%b %d %Y %I:%M%p")
        except ValueError:
            return None
        return wall_clock_utc(clock.strftime("%Y-%m-%d %H:%M:%S"), SITE_ZONE)
    return _iso_utc(text)


def link(value):
    """An image link as the site wrote it -> one a client can open (the site
    leaves spaces in some: ".../manual/Tre Johnson.png")."""
    text = stripped(value)
    if not text:
        return None
    return quote(text, safe=":/?&=%#+,;@()!*'~$-._")


def colour(value):
    """'98002E' -> '#98002E'."""
    text = stripped(value)
    if not text:
        return None
    return text if text.startswith("#") else "#" + text


def status(value):
    """'pre-game' / 'in-progress' -> 'pre_game' / 'in_progress', so a game
    and a projection name a state the same way."""
    text = stripped(value)
    return text.lower().replace("-", "_").replace(" ", "_") if text else None


def text_id(value):
    """A record id as text ('7'), whatever type the site sent."""
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    return text or None


def _related(record, name):
    """The (type, id) a record points at under `name`, or None."""
    data = g(record, "relationships", name, "data")
    if isinstance(data, dict) and data.get("id") is not None:
        return (data.get("type"), str(data["id"]))
    return None


def index(included):
    """{(type, id): record} over an answer's `included`."""
    return {(r.get("type"), str(r.get("id"))): r for r in as_list(included) if isinstance(r, dict)}


# ---- teams and players ----------------------------------------------------------------

def parse_team(record, abbreviation=None, name=None, market=None, ppid=None):
    """A team record -> its dict; the keyword values fill what the record
    does not carry (a player names its team's abbreviation, name and market
    itself). None when there is neither a record nor a fallback."""
    attrs = as_dict(g(record, "attributes"))
    team = {
        "id": text_id(g(record, "id")),
        "abbreviation": stripped(attrs.get("abbreviation")) or stripped(abbreviation),
        "name": stripped(attrs.get("name")) or stripped(name),
        "market": stripped(attrs.get("market")) or stripped(market),
        "logo": link(attrs.get("logo")),
        "colors": {
            "primary": colour(attrs.get("primary_color")),
            "secondary": colour(attrs.get("secondary_color")),
            "tertiary": colour(attrs.get("tertiary_color")),
        },
        "ppid": stripped(attrs.get("ppid")) or stripped(ppid),
    }
    if not (team["id"] or team["abbreviation"] or team["name"] or team["ppid"]):
        return None
    return team


def is_combo_ppid(ppid):
    """True for the id of a combo of players (CMBO_group_…), False for a
    player's, None when there is no id to read."""
    text = stripped(ppid)
    return text.startswith("CMBO_") if text else None


def parse_player(record, records=None):
    """A player record (a board's `new_player`, or the `data` of the player
    call) -> its dict. `records` is the answer's index, for the team."""
    if not isinstance(record, dict):
        return None
    attrs = as_dict(record.get("attributes"))
    team_key = _related(record, "team_data")
    team_record = (records or {}).get(team_key) if team_key else None
    if team_record is None and team_key:
        team_record = {"id": team_key[1]}
    # the player call names the id the board calls ppid by its feed's name
    ppid = stripped(attrs.get("ppid")) or stripped(attrs.get("sportsradar_id"))
    combo = bool_or_none(attrs.get("combo"))
    name = stripped(attrs.get("display_name")) or stripped(attrs.get("name"))
    return {
        "id": text_id(record.get("id")),
        "name": name,
        "is_combo": combo if combo is not None else is_combo_ppid(ppid),
        "position": stripped(attrs.get("position")),
        "jersey_number": stripped(attrs.get("jersey_number")),
        "image": link(attrs.get("image_url")),
        "league": stripped(attrs.get("league")),
        "league_id": text_id(attrs.get("league_id")) or (_related(record, "league") or (None, None))[1],
        "ppid": ppid,
        "team": parse_team(team_record, abbreviation=attrs.get("team"), name=attrs.get("team_name"),
                           market=attrs.get("market")),
    }


def parse_player_details(payload):
    """The player call's answer -> the player, with when the site made and
    last changed the record (a board's player carries neither)."""
    record = g(payload, "data")
    player = parse_player(record)
    if player is None:
        return None
    attrs = as_dict(record.get("attributes"))
    player["created_at"] = utc(attrs.get("created_at"))
    player["updated_at"] = utc(attrs.get("updated_at"))
    return player


# ---- games ----------------------------------------------------------------------------

_LIVE_RENAMES = {"tiebreak": "is_tiebreak", "finished": "is_finished"}


def _live_key(key):
    """A live block's key in snake_case: the site writes most that way and a
    few as "Sequence" or "PlayerID"."""
    key = str(key)
    return _LIVE_RENAMES.get(key) or lower_snake(re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key)) or key


def _tidy(value, key=None):
    """A live block as the site sent it -> the same data in this API's
    shapes: keys in snake_case, '' becomes null, a time becomes UTC, and a
    map keyed by numbers ({"1": {...}, "2": {...}}: sets, games, maps)
    becomes a list whose items carry their `number`."""
    if isinstance(value, dict):
        if value and all(str(k).isdigit() for k in value):
            items = []
            for k in sorted(value, key=lambda k: int(k)):
                item = _tidy(value[k])
                items.append({"number": int(k), **item} if isinstance(item, dict) else {"number": int(k), "value": item})
            return items
        return {_live_key(k): _tidy(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_tidy(v) for v in value]
    if isinstance(value, str):
        if not value.strip():
            return None
        if key and (key.endswith("_at") or key.endswith("_time")):
            return utc(value)
        return value.strip()
    return value


def _side(info, side, team_record):
    """One side of a game: the team record it points at, filled from what the
    game's own live block says about that side."""
    told = as_dict(g(info, "teams", side)) or as_dict(g(info, side))
    return parse_team(team_record, abbreviation=told.get("abbreviation"), name=told.get("name"),
                      ppid=told.get("id"))


def parse_game(record, records=None):
    """A game record -> its dict. `records` is the answer's index, for the
    two teams. A game of a sport without sides (golf, F1, a fight card)
    has no teams; an esports match names them only once it is live."""
    if not isinstance(record, dict):
        return None
    attrs = as_dict(record.get("attributes"))
    meta = as_dict(attrs.get("metadata"))
    info = as_dict(meta.get("game_info"))
    records = records or {}
    home_key, away_key = _related(record, "home_team_data"), _related(record, "away_team_data")
    live = {k: v for k, v in info.items() if k not in ("teams", "home", "away", "status", "score")}
    score = as_dict(info.get("score"))
    timing = as_dict(meta.get("timing"))
    return {
        "id": text_id(record.get("id")),
        "external_id": stripped(attrs.get("external_game_id")) or stripped(meta.get("game_id")),
        "league": stripped(meta.get("league_name")),
        "status": status(attrs.get("status")) or status(meta.get("status")) or status(info.get("status")),
        "is_live": bool_or_none(attrs.get("is_live")),
        "start_time": utc(attrs.get("start_time")),
        "end_time": utc(attrs.get("end_time")),
        "home_team": _side(info, "home", records.get(home_key) if home_key else None),
        "away_team": _side(info, "away", records.get(away_key) if away_key else None),
        "score": _tidy(score) if score else None,
        "period_type": stripped(attrs.get("period_type")),
        "sequence": to_int(attrs.get("sequence")),
        "live": _tidy(live) if live else None,
        "timing": {
            "scheduled_at": utc(timing.get("scheduled_at")),
            "started_at": utc(timing.get("started_at")),
            "completed_at": utc(timing.get("completed_at")),
            "finalized_at": utc(timing.get("finalized_at")),
        } if timing else None,
        "data_provider": stripped(meta.get("data_provider")),
        "scored_with": stripped(meta.get("scored_with")),
        "tier": stripped(meta.get("tier")),
        "event_context": stripped(meta.get("event_context")),
        "has_on_court_tracking": bool_or_none(meta.get("on_court_tracking")),
        "league_ppid": stripped(meta.get("league_id")),
        "created_at": utc(attrs.get("created_at")),
        "updated_at": utc(attrs.get("updated_at")),
        "provider_data_updated_at": utc(meta.get("provider_data_updated_at")),
    }


def parse_games(payload):
    """The games call's answer -> the games, in the site's order."""
    records = index(g(payload, "included"))
    return [game for game in (parse_game(r, records) for r in as_list(g(payload, "data"))) if game]


# ---- box scores -----------------------------------------------------------------------

def _stats(totals):
    """A box score's `Totals` -> ([{name, value}], [{name, values}]): the
    stats, and the per-minute series (keys ending in ByMinute)."""
    stats, by_minute = [], []
    for name, value in as_dict(totals).items():
        if isinstance(value, list):
            label = name[:-len(_BY_MINUTE)] if name.endswith(_BY_MINUTE) else name
            by_minute.append({"name": label, "values": [number(v) for v in value]})
        else:
            stats.append({"name": name, "value": stripped(value) if isinstance(value, str) else number(value)})
    return stats, by_minute


def parse_box_score(entry):
    """One finished game of a player (an item of the last-games call) -> its
    dict. The stats the site keys by label come out as [{name, value}], its
    per-minute series as [{name, values}]."""
    if not isinstance(entry, dict):
        return None
    stats, by_minute = _stats(entry.get("Totals"))
    return {
        "game_external_id": stripped(entry.get("GameID")),
        "game_start_time": utc(entry.get("GameStartTime")),
        "league": stripped(entry.get("League")),
        "player_name": stripped(entry.get("PlayerName")),
        "player_ppid": stripped(entry.get("PlayerID")),
        "type": stripped(entry.get("Type")),
        "team": stripped(entry.get("Team")),
        "team_abbreviation": stripped(entry.get("TeamAlias")),
        "team_ppid": stripped(entry.get("TeamID")),
        "team_aliases": [t for t in (stripped(v) for v in as_list(entry.get("TeamAliases"))) if t],
        "opponent_abbreviation": stripped(entry.get("OpponentAlias")),
        "is_away": bool_or_none(entry.get("IsAway")),
        "period": to_int(entry.get("Period")),
        "clock": stripped(entry.get("Clock")),
        "is_final": bool_or_none(entry.get("IsFinal")),
        "is_full_game": bool_or_none(entry.get("FullGame")),
        "did_not_play": bool_or_none(entry.get("DNP")),
        "stats": stats,
        "stats_by_minute": by_minute,
        "updated_at": utc(entry.get("UpdatedAt")),
    }


def parse_live_box_score(details):
    """The `details` of a live score (the player's line in the game being
    played) -> its dict; None while the site has sent none."""
    if not isinstance(details, dict):
        return None
    stats, by_minute = _stats(details.get("Totals"))
    return {
        "game_external_id": stripped(details.get("GameID")),
        "league": stripped(details.get("LeagueID")) or stripped(details.get("League")),
        "status": status(details.get("Status")),
        "player_name": stripped(details.get("PlayerName")),
        "player_ppid": stripped(details.get("PlayerID")),
        "period": to_int(details.get("Period")),
        "is_final": bool_or_none(details.get("IsFinal")),
        "stats": stats,
        "stats_by_minute": by_minute,
        "scheduled_at": utc(details.get("ScheduledAt")),
        "started_at": utc(details.get("StartedAt")),
        "completed_at": utc(details.get("CompletedAt")),
        "finalized_at": utc(details.get("FinalizedAt")),
        "updated_at": utc(details.get("UpdatedAt")),
    }


def parse_game_logs(payload):
    """The last-games call's answer (a list, newest first) -> the box scores."""
    return [log for log in (parse_box_score(e) for e in as_list(payload)) if log]


def parse_score(record):
    """A live score record of a board -> its dict."""
    if not isinstance(record, dict):
        return None
    attrs = as_dict(record.get("attributes"))
    return {
        "id": text_id(record.get("id")),
        "score": number(attrs.get("score")),
        "is_final": bool_or_none(attrs.get("is_final")),
        "is_off_the_board": bool_or_none(attrs.get("is_off_the_board")),
        "is_retired": bool_or_none(attrs.get("is_retired")),
        "is_under_win_if_dnp": bool_or_none(attrs.get("unders_win_dnp")),
        "updated_at": utc(attrs.get("updated_at")),
        "box_score": parse_live_box_score(attrs.get("details")),
    }


# ---- leagues --------------------------------------------------------------------------

def parse_stat_type(record):
    """A stat type (a board's `stat_type`, a league's `projection_filter`)."""
    attrs = as_dict(g(record, "attributes"))
    return {
        "id": text_id(g(record, "id")),
        "name": stripped(attrs.get("name")),
        "short_name": stripped(attrs.get("short_name")),
        "rank": to_int(attrs.get("rank")),
        "last_five_games_ignored_league_ids": [text_id(v) for v in as_list(attrs.get("lfg_ignored_leagues"))
                                               if text_id(v)],
    }


def parse_league(record, records=None):
    """A league record -> its dict. `records` is the answer's index, for the
    stat types the league's board can be filtered by."""
    if not isinstance(record, dict):
        return None
    attrs = as_dict(record.get("attributes"))
    records = records or {}
    filters = []
    for ref in as_list(g(record, "relationships", "projection_filters", "data")):
        found = records.get((g(ref, "type"), str(g(ref, "id")))) if isinstance(ref, dict) else None
        if found:
            filters.append(parse_stat_type(found))
    parent_id = text_id(attrs.get("parent_id"))
    name = stripped(attrs.get("name"))
    return {
        "id": text_id(record.get("id")),
        "name": name,
        "display_name": stripped(attrs.get("display_name")) or name,
        "icon": stripped(attrs.get("icon")),
        "rank": to_int(attrs.get("rank")),
        "projections_count": to_int(attrs.get("projections_count")),
        "parent": {"id": parent_id, "name": stripped(attrs.get("parent_name"))} if parent_id else None,
        "is_active": bool_or_none(attrs.get("active")),
        "has_live_projections": bool_or_none(attrs.get("has_live_projections")),
        "has_last_five_games": bool_or_none(attrs.get("last_five_games_enabled")),
        "has_trending": bool_or_none(attrs.get("show_trending")),
        "has_game_lines": bool_or_none(attrs.get("game_lines")),
        "has_featured_sections": bool_or_none(attrs.get("has_featured_sections")),
        "has_prediction_events": bool_or_none(attrs.get("has_prediction_events")),
        "is_free_to_play_enabled": bool_or_none(attrs.get("f2p_enabled")),
        "is_feed_enabled": bool_or_none(attrs.get("feed_enabled")),
        "image": link(attrs.get("image_url")),
        "logo": link(attrs.get("logo")),
        "full_logo": link(attrs.get("full_logo")),
        "player_headshot_fallback": link(attrs.get("player_headshot_fallback")),
        "league_icon_id": to_int(attrs.get("league_icon_id")),
        "stat_types": filters,
    }


def parse_leagues(payload):
    """The league call's answer -> every league, in the site's order."""
    records = index(g(payload, "included"))
    return [league for league in (parse_league(r, records) for r in as_list(g(payload, "data"))) if league]


# ---- a board --------------------------------------------------------------------------

def wager_types(value):
    """'under_or_over' -> ['under', 'over']; 'over' -> ['over']; the 590 rows
    of 14,933 that say nothing -> []."""
    text = stripped(value)
    return [part for part in text.lower().split("_or_") if part] if text else []


def parse_projection(record, records=None):
    """A board row -> its dict, with the ids of its player and game (the
    board keeps each of those once: see parse_board and board_row)."""
    if not isinstance(record, dict):
        return None
    attrs = as_dict(record.get("attributes"))
    records = records or {}
    player_key, game_key = _related(record, "new_player"), _related(record, "game")
    league_key, stat_key = _related(record, "league"), _related(record, "stat_type")
    duration_key, score_key = _related(record, "duration"), _related(record, "score")
    type_key = _related(record, "projection_type")
    league = records.get(league_key) if league_key else None
    discount = stripped(attrs.get("discount_name"))
    promo_line = number(attrs.get("flash_sale_line_score"))
    has_promo = bool(discount or promo_line is not None or attrs.get("discount_percentage") is not None)
    return {
        "id": text_id(record.get("id")),
        "player_id": player_key[1] if player_key else None,
        "league": {
            "id": league_key[1] if league_key else None,
            "name": stripped(g(league, "attributes", "name")),
            "ppid": stripped(attrs.get("league_ppid")),
        },
        "stat_type": stripped(attrs.get("stat_type")) or stripped(g(records.get(stat_key), "attributes", "name")),
        "stat_display_name": stripped(attrs.get("stat_display_name")),
        "stat_type_id": stat_key[1] if stat_key else None,
        "line_score": number(attrs.get("line_score")),
        "odds_type": stripped(attrs.get("odds_type")),
        "projection_type": (stripped(attrs.get("projection_type"))
                            or stripped(g(records.get(type_key), "attributes", "name"))),
        "event_type": stripped(attrs.get("event_type")),
        "description": stripped(attrs.get("description")),
        "duration": stripped(g(records.get(duration_key), "attributes", "name")) if duration_key else None,
        "promo": {
            "name": discount,
            "discount_percentage": number(attrs.get("discount_percentage")),
            "line_score": promo_line,
        } if has_promo else None,
        "wager_types": wager_types(attrs.get("allowed_wager_types")),
        "trending_count": to_int(attrs.get("trending_count")),
        "rank": to_int(attrs.get("rank")),
        "status": status(attrs.get("status")),
        "is_live": bool_or_none(attrs.get("is_live")),
        "is_in_game": bool_or_none(attrs.get("in_game")),
        "is_live_scored": bool_or_none(attrs.get("is_live_scored")),
        "is_promo": bool_or_none(attrs.get("is_promo")),
        "is_refundable": bool_or_none(attrs.get("refundable")),
        "has_adjusted_odds": bool_or_none(attrs.get("adjusted_odds")),
        "is_today": attrs.get("today") is True,
        "is_within_20_hours": attrs.get("hr_20") is True,
        "start_time": utc(attrs.get("start_time")),
        "board_time": utc(attrs.get("board_time")),
        "end_time": utc(attrs.get("end_time")),
        "updated_at": utc(attrs.get("updated_at")),
        "tv_channel": stripped(attrs.get("tv_channel")),
        "custom_image": link(attrs.get("custom_image")),
        "group_key": stripped(attrs.get("group_key")),
        "game_id": game_key[1] if game_key else None,
        "game_external_id": stripped(attrs.get("game_id")),
        "score": parse_score(records.get(score_key)) if score_key else None,
    }


def parse_board(payload):
    """A league's board -> {"league", "projections", "players", "games",
    "stat_types"}: the rows in the board's own order, and each player and
    game once, keyed by id (board_row puts them back into a row). A league
    with nothing on the board answers no rows and no league record."""
    records = index(g(payload, "included"))
    projections = [row for row in (parse_projection(r, records) for r in as_list(g(payload, "data"))) if row]
    players, games, stat_types, league = {}, {}, [], None
    for (kind, record_id), record in records.items():
        if kind == "new_player":
            players[record_id] = parse_player(record, records)
        elif kind == "game":
            games[record_id] = parse_game(record, records)
        elif kind == "stat_type":
            stat_types.append(parse_stat_type(record))
        elif kind == "league" and league is None:
            league = parse_league(record, records)
    stat_types.sort(key=lambda s: (s["rank"] is None, s["rank"] or 0, s["name"] or ""))
    return {"league": league, "projections": projections, "players": players, "games": games,
            "stat_types": stat_types}


def row_player(player):
    """The player as a board row shows it: who, and the team in short."""
    if not player:
        return None
    team = player.get("team") or {}
    return {
        "id": player.get("id"),
        "name": player.get("name"),
        "is_combo": player.get("is_combo"),
        "position": player.get("position"),
        "jersey_number": player.get("jersey_number"),
        "image": player.get("image"),
        "ppid": player.get("ppid"),
        "team": {
            "id": team.get("id"),
            "abbreviation": team.get("abbreviation"),
            "name": team.get("name"),
            "market": team.get("market"),
        } if team else None,
    }


def _row_side(team):
    if not team:
        return None
    return {"id": team.get("id"), "abbreviation": team.get("abbreviation"), "name": team.get("name")}


def row_game(game, external_id=None):
    """The game as a board row shows it. A row whose game the board does not
    carry (an esports map pick) keeps the external id it names."""
    if not game:
        if not external_id:
            return None
        return {"id": None, "external_id": external_id, "status": None, "is_live": None, "start_time": None,
                "home_team": None, "away_team": None}
    return {
        "id": game.get("id"),
        "external_id": game.get("external_id") or external_id,
        "status": game.get("status"),
        "is_live": game.get("is_live"),
        "start_time": game.get("start_time"),
        "home_team": _row_side(game.get("home_team")),
        "away_team": _row_side(game.get("away_team")),
    }


def board_row(row, board, full=False):
    """A parsed board row as an endpoint returns it: its player and game put
    back in. `full` keeps the whole player and game records (one projection's
    details); otherwise the short forms a list carries."""
    player = as_dict(board.get("players")).get(row.get("player_id") or "")
    game = as_dict(board.get("games")).get(row.get("game_id") or "")
    out = {"id": row.get("id")}
    out["player"] = (player or None) if full else row_player(player)
    for key, value in row.items():
        if key in ("id", "player_id", "game_id", "game_external_id", "score"):
            continue
        out[key] = value
    out["game"] = (game or row_game(None, row.get("game_external_id"))) if full else row_game(
        game, row.get("game_external_id"))
    out["score"] = row.get("score")
    return out


def board_players(board):
    """A board's players, by name."""
    players = [p for p in as_dict(board.get("players")).values() if p]
    players.sort(key=lambda p: ((p.get("name") or "").lower(), p.get("id") or ""))
    return players


# ---- a projection's history -----------------------------------------------------------

def parse_history(payload, projection_id=None):
    """The history call's answer -> the projection's stat in its player's
    last five games, newest first."""
    payload = as_dict(payload)
    games = []
    for game in as_list(payload.get("games")):
        if not isinstance(game, dict):
            continue
        games.append({
            "game_external_id": stripped(game.get("game_ppid")),
            "start_time": utc(game.get("game_start_time")),
            "opponent_abbreviation": stripped(game.get("opponent_abbreviation")),
            "is_away": bool_or_none(game.get("is_away")),
            "stat_value": number(game.get("stat_value")),
        })
    return {
        "projection_id": text_id(projection_id),
        "player": {
            "id": text_id(payload.get("new_player_id")),
            "name": stripped(payload.get("player_name")),
            "ppid": stripped(payload.get("player_ppid")),
        },
        "team": {
            "abbreviation": stripped(payload.get("team_abbreviation")),
            "name": stripped(payload.get("team_name")),
            "ppid": stripped(payload.get("team_ppid")),
        },
        "league": stripped(payload.get("league")),
        "stat_type": stripped(payload.get("stat_type")),
        "stat_type_id": text_id(payload.get("stat_type_id")),
        "period": to_int(payload.get("period")),
        "games": games,
    }


def history_player(history):
    """The player of a last-five history in the shape of a board's player
    record, for the rare projection whose player record the site no longer
    answers: who, and the team in short."""
    player, team = as_dict(history.get("player")), as_dict(history.get("team"))
    return {
        "id": player.get("id"),
        "name": player.get("name"),
        "is_combo": None,
        "position": None,
        "jersey_number": None,
        "image": None,
        "league": None,
        "league_id": None,
        "ppid": player.get("ppid"),
        "team": parse_team(None, abbreviation=team.get("abbreviation"), name=team.get("name"),
                           ppid=team.get("ppid")),
    }


def off_board_row(projection_id, history, player, league):
    """A projection that has left the board (its game has started, or the
    line was taken down) as projections/details returns it: the keys of an
    on-board row (board_row with full=True), filled from what the site
    still keeps about it, its last-five history, and the player and league
    records that history leads to. The line, its odds and its game left
    with the board row: null.

    The history names the stat its own way ("PassesAttempted",
    "FantasyScore"); the league's stat types give the name the board
    showed ("Passes Attempted"), found by the stat's id. A league that has
    no stat types today (MLB in December) keeps the history's name."""
    template = board_row(parse_projection({"id": projection_id, "attributes": {}}), {}, full=True)
    out = {key: None for key in template}
    stat_id = history.get("stat_type_id")
    stat = next((s for s in as_list((league or {}).get("stat_types"))
                 if isinstance(s, dict) and s.get("id") == stat_id), None) or {}
    out.update({
        "id": text_id(projection_id),
        "player": player,
        "league": {"id": league.get("id"), "name": league.get("name"), "ppid": None} if league else None,
        "stat_type": stat.get("name") or history.get("stat_type"),
        "stat_display_name": stat.get("short_name") or stat.get("name") or history.get("stat_type"),
        "stat_type_id": stat_id,
    })
    return out
