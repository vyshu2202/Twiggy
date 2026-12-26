"""Explicitly set catalog availability from operator-supplied dish IDs."""
import argparse

from sqlalchemy import update

from app.db.models import Dish


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("state", choices=("available", "unavailable"))
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--ids", nargs="+")
    group.add_argument("--all", action="store_true", help="Apply to every dish")
    args = parser.parse_args()
    from app.db.session import SessionLocal
    with SessionLocal.begin() as db:
        statement = update(Dish)
        if args.ids:
            statement = statement.where(Dish.id.in_(args.ids))
        result = db.execute(statement.values(available=args.state == "available"))
        if args.ids and result.rowcount != len(set(args.ids)):
            raise SystemExit("Unknown dish IDs; changes rolled back.")
        print(f"Updated {result.rowcount} dishes.")


if __name__ == "__main__":
    main()
