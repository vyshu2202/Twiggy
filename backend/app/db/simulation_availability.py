"""Preview or apply a NULL-only backfill for a supplied simulation catalog."""
import argparse
from pathlib import Path

from sqlalchemy import func, select, tuple_, update

from app.config import settings
from app.db.importer import DEFAULT_DIR, load_catalog
from app.db.models import Dish


def backfill(session, dishes, *, simulation_mode, apply=False):
    if not simulation_mode:
        raise ValueError("SIMULATION_CATALOGUE_MODE must be enabled")
    count = 0
    for start in range(0, len(dishes), 250):
        pairs = [(d["id"], d["restaurant_id"]) for d in dishes[start:start + 250]]
        scope = (tuple_(Dish.id, Dish.restaurant_id).in_(pairs), Dish.available.is_(None))
        if apply:
            count += session.execute(update(Dish).where(*scope).values(available=True)).rowcount
        else:
            count += session.scalar(select(func.count()).select_from(Dish).where(*scope))
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=DEFAULT_DIR)
    parser.add_argument("--format", choices=("json", "csv"), default="json")
    parser.add_argument("--apply", action="store_true", help="Commit the NULL-only backfill")
    args = parser.parse_args()
    if not settings.simulation_catalogue_mode:
        parser.error("SIMULATION_CATALOGUE_MODE must be enabled")
    _, dishes, errors = load_catalog(args.directory, args.format)
    if errors or not dishes:
        for error in errors:
            print(error)
        parser.error("Catalog validation failed or contains no dishes")

    from app.db.session import SessionLocal
    with SessionLocal.begin() as session:
        count = backfill(session, dishes, simulation_mode=True, apply=args.apply)
    if args.apply:
        print(f"Updated {count} catalog dishes from NULL to TRUE.")
    else:
        print(f"Dry run: {count} catalog dishes have NULL availability. No changes made.")


if __name__ == "__main__":
    main()
