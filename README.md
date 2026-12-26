# 🚀 PrizePicks Scraper

PrizePicks Scraper is a **free and open-source** scraper that gets you **unlimited** detailed PrizePicks data for free.

## ✨ What Can I Get?

- 📊 **40,000+ lines a day** — every projection on the board: player, stat, line, standard / goblin / demon odds, opponent, start time, promos and pick counts
- 🏀 **4,600+ players with their last 5 games** — headshot, position, team colors and every stat of every recent game, down to stats by minute
- 🗓️ **3,200+ games** — teams with logos and colors, start times, live score by period, clock, down & distance and final results
- 🏆 **140+ leagues** — NBA, NFL, NHL, college football and hoops, soccer, tennis, golf, UFC, F1 and esports, each with its stat types

## 🏀 Example: A Full PrizePicks Board

```json
{
  "count": 2784,
  "per_page": 250,
  "total_pages": 12,
  "league": { "id": "7", "name": "NBA" },
  "projections": [
    {
      "id": "17778557",
      "player": {
        "name": "LeBron James",
        "position": "F",
        "jersey_number": "23",
        "image": "https://static.prizepicks.com/images/manual/LeBronJames.webp",
        "team": { "abbreviation": "PHI", "name": "76ers", "market": "Philadelphia" }
      },
      "stat_type": "Points",
      "line_score": 19,
      "odds_type": "standard",
      "wager_types": ["under", "over"],
      "description": "ATL",
      "trending_count": 9663,
      "status": "pre_game",
      "start_time": "2026-12-05T00:00:00Z",
      "game": { "id": "207290", "home_team": { "abbreviation": "ATL", "name": "Hawks" }, "away_team": { "abbreviation": "PHI", "name": "76ers" } }
    }
  ]
}
```

*Trimmed for readability.*

## 🚀 Unlimited Free PrizePicks Data — Get It in 60 Seconds

1️⃣ Clone and install:
```bash
git clone https://github.com/omkarcloud/prizepicks-scraper
cd prizepicks-scraper
python -m pip install -r requirements.txt
```

2️⃣ Start the API:
```bash
python run.py
```

PrizePicks serves the United States only. From a US home connection the boards, the leagues and the schedule work with no proxy.

PrizePicks' DataDome bot manager refuses an address after about 20 player calls, and a board answers each address about 2 times a minute. Outside the US, or for volume, set `PRIZEPICKS_PROXY=http://user:pass@host:port` to a rotating US residential proxy, so every call leaves from a fresh US address.

3️⃣ Get your first data:
```bash
curl "http://localhost:8000/projections/list?league=NBA"
```

```json
{
  "count": 2784,
  "per_page": 250,
  "current_page": 1,
  "total_pages": 12,
  "league": { "id": "7", "name": "NBA" },
  "projections": [
    {
      "id": "17778623",
      "player": { "id": "187996", "name": "Joel Embiid", "position": "C-F", "team": { "abbreviation": "PHI", "name": "76ers" } },
      "stat_type": "Pts+Rebs+Asts",
      "stat_display_name": "PRA",
      "line_score": 58.5,
      "odds_type": "demon",
      "description": "ATL",
      "start_time": "2026-12-05T00:00:00Z",
      "game": { "id": "207290", "external_id": "NBA_game_CyRLSXEnZBQbpgBMlPG8M6Ia", "status": "scheduled" }
    }
  ]
}
```

All 11 endpoints are now live at `http://localhost:8000`.

## 📚 Endpoints

11 endpoints cover everything you need.

| Endpoint | Path | Returns |
|---|---|---|
| League Projections | `/projections/list` | A league's whole board, filtered and sorted your way |
| Trending Projections | `/projections/trending` | The lines people pick most, with their pick counts |
| Projection Details / Last 5 Games | `/projections/details`, `/projections/last-five` | One line in full, and its stat in the player's last 5 games |
| League Players | `/players/list` | Every player on a league's board today |
| Player Details / Game Logs | `/players/details`, `/players/game-logs` | A player's profile and last 5 box scores |
| Game Schedule | `/games/list` | Upcoming and live games with live scores |
| Game Details / Bulk Game Details | `/games/details`, `/games/bulk` | One game, or 400 at once: score by period and live state |
| Leagues | `/leagues/list` | Every league with its stat types and line count |

## 🔍 Exploring Parameters

The same API is hosted on Omkar Cloud, and its playground is the easiest place to try parameters and see raw responses. Once a request looks right, run it locally for **unlimited free** data.

1. [Try the endpoints in the playground](https://www.omkar.cloud/tools/prizepicks-scraper/playground?utm_source=github&utm_medium=readme&utm_campaign=prizepicks-scraper&utm_content=exploring-parameters). Every parameter is pre-filled, so you see real data in one click. No sign-up needed.
2. [Sign up free](https://www.omkar.cloud/auth/sign-up?redirect=/tools/prizepicks-scraper/playground&utm_source=github&utm_medium=readme&utm_campaign=prizepicks-scraper&utm_content=exploring-parameters-sign-up) for 1,000 calls every month, no credit card.
3. Open the **Code** tab, copy the code, replace `https://prizepicks-scraper.omkar.cloud` with `http://localhost:8000` and drop the `API-Key` header. It now runs against your local API.

```python
import requests

# copied from the playground, host swapped for the local API
response = requests.get(
    "http://localhost:8000/projections/list",
    params={"league": "NBA"},
)
print(response.json())
```

## 💬 Have Questions? We Have Answers.

You're a developer — we know how hard completing a project can be. So we offer full support: just message us and we'll reply ✅ with a solution within 1 working day.

[![Message Us on WhatsApp about PrizePicks Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/whatsapp-us.png)](https://www.omkar.cloud/l/prizepicks-scraper-github-whatsapp)

[![Ask Us by Email about PrizePicks Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/ask-on-email.png)](mailto:happy.to.help@omkar.cloud?subject=Help%20with%20PrizePicks%20Scraper%20API&body=I%20need%20help%20using%20the%20PrizePicks%20Scraper%20API.)

## ⚡ Popular Scrapers by Omkar Cloud

- [**Google Maps Scraper (3,100+ GitHub Stars)**](https://github.com/omkarcloud/google-maps-scraper) — type "dentists in New York", get every business as a ready-to-call lead list: phones, emails, websites & reviews. Up to 100K free leads/month.
- [**G2 Scraper**](https://www.omkar.cloud/tools/g2-scraper) — G2 product details, ratings & AI-found contacts
- [**Website Email Contact Scraper**](https://www.omkar.cloud/tools/website-email-contact-scraper) — emails, phones & socials from any website
- [**AliExpress Scraper**](https://www.omkar.cloud/tools/aliexpress-scraper-api) — live product details, SKU variants, stock & shipping
- [**Booking Scraper**](https://www.omkar.cloud/tools/booking-scraper) — Booking.com hotels: prices, ratings, rooms & amenities
- [**Etsy Scraper**](https://www.omkar.cloud/tools/etsy-scraper) — Etsy products: prices, discounts, shops & variations

## ⭐ Love It? [Star It ⭐!](https://github.com/omkarcloud/prizepicks-scraper)

Star the repo ⭐ and become my star hero!

It's just 1 click, but it means the world to me.

[![Star us on GitHub](https://raw.githubusercontent.com/omkarcloud/google-maps-scraper/master/screenshots/star-us.png)](https://github.com/omkarcloud/prizepicks-scraper)
