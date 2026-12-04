"""Configuration for the PrizePicks Scraper. Everything can be set with an environment
variable; the defaults work out of the box.

    PORT               port the API listens on (default 8000)
    PRIZEPICKS_PROXY   proxy URL for every request, e.g. http://user:pass@host:port
                       (default: none, requests go out from your own connection).
                       PrizePicks serves the United States only and refuses an address
                       after about 20 player calls, so set it to a rotating US
                       residential proxy. From a US home connection the boards, the
                       leagues and the schedule work without one.
    CACHE              0 fetches anew on every call (default 1: an answer is kept in memory for
                       a while)

Everything else below is a plain constant with a working default.
"""
import os

PORT = int(os.environ.get("PORT", "8000"))

PRIZEPICKS_PROXY = os.environ.get("PRIZEPICKS_PROXY") or None


# ---- what the code reads off config: defaults for a direct run ----
CACHE_ENABLED = os.environ.get("CACHE", "1").lower() not in ("0", "false", "no", "off")   # answers kept in memory for a while (cache.py)
MAX_RETRIES = 3
PRIZEPICKS_BOARD_EXITS = ()
PRIZEPICKS_CALLS_PER_EXIT = 15
PRIZEPICKS_EXIT = PRIZEPICKS_PROXY      # the exit every session leaves through: your proxy, or direct
PRIZEPICKS_FALLBACK_EXITS = ()
PRIZEPICKS_IMPERSONATE = 'chrome150'
PRIZEPICKS_PROXY_RETRY_PAUSE = 0.3
PRIZEPICKS_PROXY_TRIES = 4
PRIZEPICKS_STALE_GAME_DAYS = 7
PRIZEPICKS_WATCHED_EXITS = ()
RETRY_BACKOFF = 2
