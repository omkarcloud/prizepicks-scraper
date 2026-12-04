"""Reference resolvers and the choice tables for /prizepicks/*.

ONE param per input: `league` accepts a league's name (NBA, "La Liga"), its
id (7) OR a board link that names it (app.prizepicks.com/board?league=NBA);
`projection` a projection id OR a board link that carries one
(...&projection_id=17781259); `player` a player id; `game` either id of a
game. Resolvers raise ValueError with a user-facing message (RefField turns
it into a 400).

Identifier shapes (api.prizepicks.com, 2026-12-03, 142 leagues, 3,251 games
and 12 boards read):
  * league      a number (NBA 7, NFL 9, La Liga 531) and a name the board
                prints (NBA, NFL1H, "La Liga"). A period league is a league
                of its own with a parent (NBA1Q 192 -> NBA 7). api.py maps a
                name through the league list, any case.
  * projection  digits (17781259). The id lives as long as the line is on
                the board.
  * player      digits (353191). A combo ("Player A + Player B") is a player
                of its own with its own id.
  * game        two ids. The number (201711) is what a projection links to;
                the external id (NBA_game_DeaWKdIIlEqlJGLrFtS5BiZz) is the
                only one the site's games call filters by. An esports
                external id is free text with spaces and accents
                ("Barça eSportsUCAM Esports Club46359.5625"), so anything
                that is not all digits is taken as an external id. None
                holds a comma (3,251 read), which lets `games` be a
                comma-separated list.
"""
import re
from urllib.parse import parse_qs, urlparse

SITE = "https://app.prizepicks.com"
HOSTS = ("prizepicks.com",)

ID_RE = re.compile(r"^[0-9]{1,12}$")
LEAGUE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .&'+/-]{0,39}$")
MAX_GAME_ID_LENGTH = 120     # the longest external id read was 47 characters
MAX_BULK_GAMES = 400         # 400 external ids answered in one call (2026-12-03); the link grows past what a server takes after that

_LEAGUE_HELP = ("Must be a league name (NBA, NFL, La Liga), a league id (7) or a PrizePicks board link "
                "(https://app.prizepicks.com/board?league=NBA).")
_PROJECTION_HELP = ("Must be a projection id (17781259) or a PrizePicks board link that carries one "
                    "(https://app.prizepicks.com/board?league=NBA&projection_id=17781259).")
_PLAYER_HELP = "Must be a PrizePicks player id (353191), as the projections and players endpoints return it."
_GAME_HELP = ("Must be a PrizePicks game id (201711) or external game id (NBA_game_DeaWKdIIlEqlJGLrFtS5BiZz), "
              "as the projections and games endpoints return them.")
_STATE_HELP = "Must be a two-letter US state code (NY, CA, TX) or DC."


def _site_query(value):
    """The query of a prizepicks.com link as {name: first value} (None when
    the value is no link); a link to another host raises ValueError."""
    if not value.startswith(("http://", "https://", "//", "app.prizepicks.com/", "www.prizepicks.com/",
                             "prizepicks.com/")):
        return None
    url = value
    if url.startswith("//"):
        url = "https:" + url
    elif not url.startswith("http"):
        url = "https://" + url
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if not any(host == h or host.endswith("." + h) for h in HOSTS):
        raise ValueError("Must be a prizepicks.com link.")
    return {name: values[0].strip() for name, values in parse_qs(parsed.query).items() if values}


def resolve_league(value):
    """League name, league id or board link -> the id (digits) or the name,
    which api.py matches against the league list."""
    value = " ".join((value or "").split())
    query = _site_query(value)
    if query is not None:
        value = " ".join((query.get("league") or query.get("league_id") or "").split())
    if ID_RE.match(value):
        return str(int(value))
    if LEAGUE_NAME_RE.match(value):
        return value
    raise ValueError(_LEAGUE_HELP)


def resolve_projection(value):
    """Projection id or a board link that carries one -> the id."""
    value = (value or "").strip()
    query = _site_query(value)
    if query is not None:
        value = query.get("projection_id") or ""
    if ID_RE.match(value):
        return str(int(value))
    raise ValueError(_PROJECTION_HELP)


def resolve_player(value):
    """Player id -> the id."""
    value = (value or "").strip()
    if ID_RE.match(value):
        return str(int(value))
    raise ValueError(_PLAYER_HELP)


def resolve_game(value):
    """Game id or external game id -> the value, trimmed. All digits is the
    site's own number; anything else is an external id."""
    value = " ".join((value or "").split())
    if not value or len(value) > MAX_GAME_ID_LENGTH or "," in value:
        raise ValueError(_GAME_HELP)
    if value.isdigit():
        if not ID_RE.match(value):
            raise ValueError(_GAME_HELP)
        return str(int(value))
    return value


def resolve_games(value):
    """'201711, NBA_game_…' -> the ids in the order given, repeats dropped.
    At most MAX_BULK_GAMES."""
    ids = []
    for raw in str(value or "").split(","):
        item = raw.strip()
        if not item:
            continue
        game = resolve_game(item)
        if game not in ids:
            ids.append(game)
    if not ids:
        raise ValueError(_GAME_HELP)
    if len(ids) > MAX_BULK_GAMES:
        raise ValueError(f"At most {MAX_BULK_GAMES} games per call.")
    return ids


def is_number_id(value):
    """True for the site's own numeric id, False for an external id."""
    return bool(value) and value.isdigit()


def resolve_state(value):
    """'ny' -> 'NY'. The site reads the code only in capitals and ignores
    one it does not know (the full board comes back), so an unknown code is
    refused here."""
    code = (value or "").strip().upper()
    if code in US_STATES:
        return code
    raise ValueError(_STATE_HELP)


# ---- choice tables ------------------------------------------------------------

# the three kinds of line the board carries (15,077 rows read, 2026-12-03)
ODDS_TYPES = ("standard", "goblin", "demon")

# projections/list orders: the board's own (its `rank`), most picked first,
# soonest game first
SORTS = ("board", "trending", "start_time")

# games/list: the site marks a game it is scoring right now `is_live`
GAME_STATUSES = ("upcoming", "live")

# The site takes a visitor's state as `state_code` and leaves out what that
# state does not allow (NY, WA and MI answered an empty college board).
US_STATES = frozenset("""
AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI
SC SD TN TX UT VT VA WA WV WI WY
""".split())
