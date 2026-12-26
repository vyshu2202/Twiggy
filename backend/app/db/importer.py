"""Validate and import the supplied JSON or CSV catalog without changing source files."""
import argparse
import csv
import json
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from app.db.models import Dish, Restaurant

DEFAULT_DIR = Path(__file__).resolve().parents[3] / "twiggy_genie_v1"
RESTAURANT_FIELDS = {
    "id", "name", "city", "cuisine", "description", "lat", "lng",
    "rating", "open_hours", "is_open", "price_band",
}
DISH_FIELDS = {
    "id", "restaurant_id", "name", "veg_type", "jain_friendly", "spice_level",
    "allergens", "price", "prep_minutes", "rating",
}


def read_records(path: Path, kind: str):
    if path.suffix == ".json":
        records = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(records, list):
            raise ValueError(f"{path.name}: expected an array")
        return records
    if path.suffix != ".csv":
        raise ValueError("Expected JSON or CSV")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    for index, row in enumerate(rows):
        try:
            for key in (("lat", "lng", "rating") if kind == "restaurants" else ("price", "rating")):
                row[key] = float(row[key])
            for key in (("price_band",) if kind == "restaurants" else ("spice_level", "prep_minutes")):
                row[key] = int(row[key])
            key = "is_open" if kind == "restaurants" else "jain_friendly"
            value = row[key].lower()
            if value not in ("true", "false"):
                raise ValueError(f"invalid boolean in {key}")
            row[key] = value == "true"
            if kind == "dishes":
                row["allergens"] = [v.strip() for v in row["allergens"].split(";") if v.strip()]
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            rows[index] = {"_error": str(exc)}
    return rows


def validate(records, kind, parent_ids=None):
    errors, valid, seen = [], [], set()
    fields = RESTAURANT_FIELDS if kind == "restaurants" else DISH_FIELDS
    for position, row in enumerate(records, 1):
        try:
            if isinstance(row, dict) and "_error" in row:
                raise ValueError(row["_error"])
            if not isinstance(row, dict) or not fields <= row.keys():
                raise ValueError("missing fields")
            for key in ("id", "name"):
                if not isinstance(row[key], str) or not row[key].strip():
                    raise ValueError(f"invalid {key}")
            if row["id"] in seen:
                raise ValueError("duplicate id")
            seen.add(row["id"])
            if kind == "restaurants":
                for key in ("city", "cuisine", "description", "open_hours"):
                    if not isinstance(row[key], str):
                        raise ValueError(f"invalid {key}")
                if type(row["is_open"]) is not bool:
                    raise ValueError("invalid is_open")
                for key, low, high in (("lat", -90, 90), ("lng", -180, 180),
                                       ("rating", 0, 5), ("price_band", 1, 4)):
                    if type(row[key]) not in (int, float) or not low <= row[key] <= high:
                        raise ValueError(f"invalid {key}")
                if type(row["price_band"]) is not int:
                    raise ValueError("invalid price_band")
            else:
                if row["restaurant_id"] not in parent_ids:
                    raise ValueError("unknown restaurant_id")
                if row["veg_type"] not in ("veg", "egg", "nonveg"):
                    raise ValueError("invalid veg_type")
                if type(row["jain_friendly"]) is not bool:
                    raise ValueError("invalid jain_friendly")
                if not isinstance(row["allergens"], list) or not all(
                    isinstance(a, str) and a.strip() for a in row["allergens"]
                ):
                    raise ValueError("invalid allergens")
                if type(row["spice_level"]) is not int or not 0 <= row["spice_level"] <= 5:
                    raise ValueError("invalid spice_level")
                if type(row["prep_minutes"]) is not int or row["prep_minutes"] <= 0:
                    raise ValueError("invalid prep_minutes")
                if type(row["price"]) not in (int, float) or not 0 < row["price"] < 1e9:
                    raise ValueError("invalid price")
                if type(row["rating"]) not in (int, float) or not 0 <= row["rating"] <= 5:
                    raise ValueError("invalid rating")
            valid.append({key: row[key] for key in fields})
        except (ValueError, TypeError, KeyError) as exc:
            errors.append(f"{kind} record {position}: {exc}")
    return valid, errors


def upsert(session, model, rows, *, simulation_mode=False):
    for start in range(0, len(rows), 250):
        batch = rows[start:start + 250]
        if model is Dish and simulation_mode:
            batch = [{**row, "available": True} for row in batch]
        statement = insert(model).values(batch)
        updates = {c.name: statement.excluded[c.name] for c in model.__table__.columns
                   if c.name not in ("id", "available")}
        session.execute(statement.on_conflict_do_update(index_elements=["id"], set_=updates))


def load_catalog(directory, format):
    restaurants, errors = validate(read_records(directory / f"restaurants.{format}", "restaurants"), "restaurants")
    dishes, dish_errors = validate(read_records(directory / f"dishes.{format}", "dishes"),
                                   "dishes", {r["id"] for r in restaurants})
    errors.extend(dish_errors)
    return restaurants, dishes, errors


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", type=Path, default=DEFAULT_DIR)
    parser.add_argument("--format", choices=("json", "csv"), default="json")
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    restaurants, dishes, errors = load_catalog(args.directory, args.format)
    print(f"Valid restaurants: {len(restaurants)}; valid dishes: {len(dishes)}; rejected: {len(errors)}")
    for error in errors:
        print(error)
    if errors:
        raise SystemExit("Import aborted; no database changes made.")
    if args.validate_only:
        return
    from app.config import settings
    from app.db.session import SessionLocal
    with SessionLocal.begin() as session:
        upsert(session, Restaurant, restaurants)
        upsert(session, Dish, dishes, simulation_mode=settings.simulation_catalogue_mode)
        for model, rows in ((Restaurant, restaurants), (Dish, dishes)):
            ids = [r["id"] for r in rows]
            count = sum(session.scalar(select(func.count()).select_from(model).where(model.id.in_(ids[i:i+500])))
                        for i in range(0, len(ids), 500))
            if count != len(rows):
                raise RuntimeError(f"Verification failed for {model.__tablename__}")
            print(f"Verified {model.__tablename__}: {count}")
        orphans = session.scalar(select(func.count()).select_from(Dish).outerjoin(Restaurant)
                                 .where(Restaurant.id.is_(None)))
        print(f"Orphan dishes: {orphans}; duplicate IDs: 0")
        if orphans:
            raise RuntimeError("Orphan dishes found")
    print("Import committed.")


if __name__ == "__main__":
    main()
