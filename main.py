"""Use the scraper straight from Python, no server needed.

    python main.py

Each call validates its params with the same schema the API uses (so the
defaults apply) and returns the same JSON the API does, except that a list
keeps its `pagination` block instead of next / previous links. The results
are written to output/*.json.
"""
import json
import os

from prizepicks import api, schemas
from schema_fields import load_query

os.makedirs("output", exist_ok=True)


def run(schema_cls, impl, **params):
    data, error = load_query(schema_cls, {k: str(v) for k, v in params.items()})
    if error:
        raise ValueError(error)
    return impl(**data)


def save(name, data):
    path = os.path.join("output", name)
    with open(path, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"saved {path}")


if __name__ == "__main__":
    # The NBA's whole board: every line with its player, stat, odds type, opponent, game and start time.
    save("projections_list.json", run(schemas.ProjectionsListSchema, api.projections_list, league='NBA'))

    # The NBA lines people pick most, with how many picked each one.
    save("projections_trending.json", run(schemas.ProjectionsTrendingSchema, api.projections_trending, league='NBA'))

    # One line in full (Dak Prescott's pass yards): the player, the game, and the stat in his last 5 games.
    save("projections_details.json", run(schemas.ProjectionsDetailsSchema, api.projections_details, projection='17656898'))
