"""Cache TTL per /prizepicks/* surface (cache.py, keyed on the validated
params). The upstream pieces are cached, not the endpoint answers: a
league's board feeds projections/list, projections/trending,
projections/details and players/list, so a client that reads all four pays
one fetch.
"""
from datetime import timedelta

# a league's board: lines move through the day and promos open and close,
# and the board host serves one address 2 calls a minute, so a board is
# asked for at most once in this long
BOARD_CACHE = timedelta(seconds=45)
# the league list: the set of leagues changes with the seasons, the
# projections count on each with every board change
LEAGUES_CACHE = timedelta(minutes=5)
# the schedule (every game the site lists): it carries live scores and clocks
GAMES_CACHE = timedelta(seconds=60)
# games asked by id (games/details, games/bulk): the same live fields
GAMES_BY_ID_CACHE = timedelta(seconds=30)
# one player: name, team and position change with a trade, not with a game.
# Each call is one of the 20 an address gets on the watched paths.
PLAYER_CACHE = timedelta(hours=6)
# a player's last five box scores: they change when a game ends
GAME_LOGS_CACHE = timedelta(minutes=30)
# a projection's stat in the last five games: the same, per projection
HISTORY_CACHE = timedelta(minutes=30)
