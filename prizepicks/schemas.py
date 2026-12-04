"""Marshmallow request schemas for every /prizepicks/* route.

ONE param per input (never a sibling `url` / `id` pair):

    league       a league name (NBA, "La Liga"), a league id (7) OR a
                 PrizePicks board link that names the league
    projection   a projection id (17781259) OR a board link that carries one
                 (projections/details also takes the projection's `league`:
                 the site has no call that answers one projection, so it is
                 read from its league's board)
    player       a player id (353191)
    game         a game id (201711) OR an external game id
                 (NBA_game_DeaWKdIIlEqlJGLrFtS5BiZz)
    games        up to 400 of those, comma-separated
    state        a two-letter US state code: the board as a visitor in that
                 state sees it

The board endpoints (projections/list, projections/trending) answer 250
rows a page: the site sends a league's whole board in one answer, and the
pages are cut here.
"""
from marshmallow import ValidationError

from schema_fields import BaseSchema, ChoiceField, Flag, PageField, RefField, StrippedString
from prizepicks import refs
from scraper_utils.schema import max_length as _max_length

ROWS_PER_PAGE = 250         # projections per page (the page size the site's own board asks for)
GAMES_PER_PAGE = 100        # games per page
MAX_PAGE = 200              # the largest board read was 8,409 rows (34 pages); a page past the end is an empty page
MAX_NAME_LENGTH = 80


class LeagueRefField(RefField):
    resolver = staticmethod(refs.resolve_league)


class ProjectionRefField(RefField):
    resolver = staticmethod(refs.resolve_projection)


class PlayerRefField(RefField):
    resolver = staticmethod(refs.resolve_player)


class GameRefField(RefField):
    resolver = staticmethod(refs.resolve_game)


class GamesRefField(RefField):
    """'201711, NBA_game_…' -> the ids, in order, repeats dropped."""
    resolver = staticmethod(refs.resolve_games)


class StateField(StrippedString):
    """A US state code, any case -> capitals; an unknown one is refused
    (the site would ignore it and answer the full board)."""

    def __init__(self, **kwargs):
        kwargs.setdefault("required", False)
        kwargs.setdefault("load_default", None)
        super().__init__(**kwargs)

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        if value is None:
            return None
        try:
            return refs.resolve_state(value)
        except ValueError as e:
            raise ValidationError(str(e))


class DefaultedChoice(ChoiceField):
    """A choice whose empty value means its default, as a missing one does
    (StrippedString hands back None for `?sort=`)."""

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        if value is None and isinstance(self.load_default, str):
            return self.load_default
        return value


def _league_field(**kwargs):
    kwargs.setdefault("metadata", {"description": "league name (NBA, NFL, La Liga), league id (7) or a PrizePicks "
                                                  "board link; leagues/list names them all"})
    return LeagueRefField(**kwargs)


def _state_field():
    return StateField(metadata={"description": "two-letter US state code (NY, CA): the board as a visitor in that "
                                               "state sees it; some states hide college leagues"})


def _page_field(what, per_page):
    return PageField(max_page=MAX_PAGE, metadata={"description": f"page number, from 1 ({per_page} {what} a page)"})


def _name_field(description):
    return StrippedString(load_default=None, validate=_max_length(MAX_NAME_LENGTH),
                          metadata={"description": description})


# ---- leagues --------------------------------------------------------------------------

class LeaguesListSchema(BaseSchema):
    state = _state_field()
    include_empty = Flag(metadata={"description": "true also lists the leagues with nothing on the board now "
                                                  "(142 leagues in all); by default only leagues with projections"})


# ---- projections ----------------------------------------------------------------------

class ProjectionsListSchema(BaseSchema):
    league = _league_field()
    stat_type = _name_field("only this stat, as the board names it (Points, Pts+Rebs+Asts, Rush Yards)")
    odds_type = ChoiceField(refs.ODDS_TYPES,
                            metadata={"description": "standard, goblin (an easier line, lower payout) or demon "
                                                     "(a harder line, higher payout)"})
    player = _name_field("only this player: a player id (353191) or a part of the name (antetokounmpo)")
    team = _name_field("only this team: its abbreviation (MIA), name (Heat) or market (Miami)")
    game = GameRefField(required=False, load_default=None,
                        metadata={"description": "only this game: a game id (201711) or an external game id"})
    live_only = Flag(metadata={"description": "true keeps only projections of games in play"})
    promo_only = Flag(metadata={"description": "true keeps only promo projections (a discounted line)"})
    state = _state_field()
    sort = DefaultedChoice(refs.SORTS, load_default="board",
                           metadata={"description": "board (the site's own order), trending (most picked first) "
                                                    "or start_time (soonest game first)"})
    page = _page_field("projections", ROWS_PER_PAGE)


class ProjectionsTrendingSchema(BaseSchema):
    league = _league_field()
    state = _state_field()
    page = _page_field("projections", ROWS_PER_PAGE)


def _projection_field():
    return ProjectionRefField(metadata={"description": "projection id (17781259), as projections/list returns it, "
                                                       "or a PrizePicks board link that carries one"})


class ProjectionsDetailsSchema(BaseSchema):
    projection = _projection_field()
    league = _league_field(required=False, load_default=None,
                           metadata={"description": "the projection's league (name, id or board link), as its row in "
                                                    "projections/list names it. Needed for a projection the site "
                                                    "keeps no last-five history for (a combo, esports, golf, F1); "
                                                    "without it the league is found through that history"})


class ProjectionsLastFiveSchema(BaseSchema):
    projection = _projection_field()


# ---- players --------------------------------------------------------------------------

class PlayersListSchema(BaseSchema):
    league = _league_field()


class PlayerSchema(BaseSchema):
    player = PlayerRefField(metadata={"description": "player id (353191), as projections/list and players/list "
                                                     "return it"})


# ---- games ----------------------------------------------------------------------------

class GamesListSchema(BaseSchema):
    league = _league_field(required=False, load_default=None,
                           metadata={"description": "only this league's games: a league name (NBA), a league id (7) "
                                                    "or a PrizePicks board link"})
    status = ChoiceField(refs.GAME_STATUSES,
                         metadata={"description": "upcoming (not started) or live (in play now). A match that "
                                                  "started more than 7 days ago is left out of this list"})
    page = _page_field("games", GAMES_PER_PAGE)


class GameSchema(BaseSchema):
    game = GameRefField(metadata={"description": "game id (201711) or external game id "
                                                 "(NBA_game_DeaWKdIIlEqlJGLrFtS5BiZz), as projections/list and "
                                                 "games/list return them"})


class GamesBulkSchema(BaseSchema):
    games = GamesRefField(metadata={"description": "up to 400 game ids or external game ids, comma-separated"})
