
from __future__ import annotations

import argparse
import csv
import sys

from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterator

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

# --------------------------------------------------
# Project paths
# --------------------------------------------------

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent

SRC_DIR = BACKEND_ROOT / "src"

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

DATA_DIR = (
    PROJECT_ROOT
    / "data"
    / "raw"
    / "extracted"
    / "twiggy_genie_v1"
)

RESTAURANTS_CSV = DATA_DIR / "restaurants.csv"
DISHES_CSV = DATA_DIR / "dishes.csv"


# --------------------------------------------------
# Application imports
# --------------------------------------------------

from twiggy_genie.db.session import SessionLocal
from twiggy_genie.models import (
    Restaurant,
    Dish,
    DishAllergen,
)


# --------------------------------------------------
# Expected dataset contract
# --------------------------------------------------

EXPECTED_RESTAURANTS = 120
EXPECTED_DISHES = 3000

VALID_VEG_TYPES = {
    "veg",
    "egg",
    "nonveg",
}

VALID_ALLERGENS = {
    "dairy",
    "egg",
    "gluten",
    "peanut",
    "shellfish",
    "soy",
    "tree_nut",
}

RESTAURANT_FIELDS = {
    "id",
    "name",
    "city",
    "cuisine",
    "description",
    "lat",
    "lng",
    "rating",
    "open_hours",
    "is_open",
    "price_band",
}

DISH_FIELDS = {
    "id",
    "restaurant_id",
    "name",
    "veg_type",
    "jain_friendly",
    "spice_level",
    "allergens",
    "price",
    "prep_minutes",
    "rating",
}

BATCH_SIZE = 500


# --------------------------------------------------
# Parsing utilities
# --------------------------------------------------

class DatasetError(ValueError):
    """Raised when source catalogue data is invalid."""


def read_csv_file(
    path: Path,
    required_fields: set[str],
) -> list[dict[str, str]]:
    """Read a CSV file and verify its headers."""

    if not path.is_file():
        raise DatasetError(f"Dataset file not found: {path}")

    with path.open(
        mode="r",
        encoding="utf-8-sig",
        newline="",
    ) as file:

        reader = csv.DictReader(file)

        if reader.fieldnames is None:
            raise DatasetError(f"Empty CSV file: {path.name}")

        actual_fields = set(reader.fieldnames)

        missing = required_fields - actual_fields

        if missing:
            raise DatasetError(
                f"{path.name} is missing fields: {sorted(missing)}"
            )

        rows = []

        for line_number, row in enumerate(reader, start=2):

            if None in row:
                raise DatasetError(
                    f"Unexpected extra CSV columns in "
                    f"{path.name}, line {line_number}."
                )

            normalized = {
                key: (value or "").strip()
                for key, value in row.items()
                if key is not None
            }

            rows.append(normalized)

    return rows


def required_text(
    value: str,
    field: str,
    record_id: str,
) -> str:

    result = value.strip()

    if not result:
        raise DatasetError(
            f"{record_id}: {field} cannot be empty."
        )

    return result


def parse_integer(
    value: str,
    field: str,
    record_id: str,
) -> int:

    try:
        return int(value)
    except (ValueError, TypeError) as exc:
        raise DatasetError(
            f"{record_id}: invalid integer for {field}: {value!r}"
        ) from exc


def parse_decimal(
    value: str,
    field: str,
    record_id: str,
) -> Decimal:

    try:
        return Decimal(value)
    except (InvalidOperation, TypeError) as exc:
        raise DatasetError(
            f"{record_id}: invalid decimal for {field}: {value!r}"
        ) from exc


def parse_boolean(
    value: str,
    field: str,
    record_id: str,
) -> bool:

    normalized = value.strip().lower()

    if normalized == "true":
        return True

    if normalized == "false":
        return False

    raise DatasetError(
        f"{record_id}: invalid boolean for {field}: {value!r}"
    )


def parse_allergens(
    value: str,
    dish_id: str,
) -> list[str]:
    """Normalize semicolon-separated allergen labels."""

    if not value.strip():
        return []

    allergens = {
        item.strip().lower()
        for item in value.split(";")
        if item.strip()
    }

    invalid = allergens - VALID_ALLERGENS

    if invalid:
        raise DatasetError(
            f"{dish_id}: unknown allergens: {sorted(invalid)}"
        )

    return sorted(allergens)


def chunks(
    records: list[dict[str, Any]],
    size: int = BATCH_SIZE,
) -> Iterator[list[dict[str, Any]]]:

    for start in range(0, len(records), size):
        yield records[start:start + size]


def validate_unique_ids(
    records: list[dict[str, Any]],
    dataset_name: str,
) -> None:

    ids = [record["id"] for record in records]

    if len(ids) != len(set(ids)):
        raise DatasetError(
            f"{dataset_name} contains duplicate IDs."
        )


# --------------------------------------------------
# Restaurant transformation
# --------------------------------------------------

def prepare_restaurants(
    rows: list[dict[str, str]],
) -> list[dict[str, Any]]:

    records = []

    for row in rows:

        restaurant_id = required_text(
            row["id"],
            "id",
            "Restaurant",
        )

        record = {
            "id": restaurant_id,
            "name": required_text(
                row["name"], "name", restaurant_id
            ),
            "city": required_text(
                row["city"], "city", restaurant_id
            ),
            "cuisine": required_text(
                row["cuisine"], "cuisine", restaurant_id
            ),
            "description": row["description"],
            "latitude": parse_decimal(
                row["lat"], "lat", restaurant_id
            ),
            "longitude": parse_decimal(
                row["lng"], "lng", restaurant_id
            ),
            "rating": parse_decimal(
                row["rating"], "rating", restaurant_id
            ),
            "open_hours": required_text(
                row["open_hours"], "open_hours", restaurant_id
            ),
            "is_open": parse_boolean(
                row["is_open"], "is_open", restaurant_id
            ),
            "price_band": parse_integer(
                row["price_band"], "price_band", restaurant_id
            ),
        }

        if not -90 <= record["latitude"] <= 90:
            raise DatasetError(
                f"{restaurant_id}: latitude outside valid range."
            )

        if not -180 <= record["longitude"] <= 180:
            raise DatasetError(
                f"{restaurant_id}: longitude outside valid range."
            )

        if not Decimal("0") <= record["rating"] <= Decimal("5"):
            raise DatasetError(
                f"{restaurant_id}: rating outside valid range."
            )

        if record["price_band"] < 1:
            raise DatasetError(
                f"{restaurant_id}: invalid price band."
            )

        records.append(record)

    validate_unique_ids(records, "Restaurants")

    if len(records) != EXPECTED_RESTAURANTS:
        raise DatasetError(
            f"Expected {EXPECTED_RESTAURANTS} restaurants, "
            f"found {len(records)}."
        )

    return records


# --------------------------------------------------
# Dish transformation
# --------------------------------------------------

def prepare_dishes(
    rows: list[dict[str, str]],
    restaurant_ids: set[str],
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, str]],
]:

    records = []
    allergen_records = []

    for row in rows:

        dish_id = required_text(
            row["id"],
            "id",
            "Dish",
        )

        restaurant_id = required_text(
            row["restaurant_id"],
            "restaurant_id",
            dish_id,
        )

        if restaurant_id not in restaurant_ids:
            raise DatasetError(
                f"{dish_id}: unknown restaurant {restaurant_id}."
            )

        veg_type = row["veg_type"].strip().lower()

        if veg_type not in VALID_VEG_TYPES:
            raise DatasetError(
                f"{dish_id}: invalid veg_type {veg_type!r}."
            )

        spice_level = parse_integer(
            row["spice_level"], "spice_level", dish_id
        )

        if not 0 <= spice_level <= 5:
            raise DatasetError(
                f"{dish_id}: spice level must be between 0 and 5."
            )

        original_price = parse_integer(
            row["price"], "price", dish_id
        )

        if original_price <= 0:
            raise DatasetError(
                f"{dish_id}: price must be positive."
            )

        prep_minutes = parse_integer(
            row["prep_minutes"], "prep_minutes", dish_id
        )

        if prep_minutes <= 0:
            raise DatasetError(
                f"{dish_id}: prep time must be positive."
            )

        rating = parse_decimal(
            row["rating"], "rating", dish_id
        )

        if not Decimal("0") <= rating <= Decimal("5"):
            raise DatasetError(
                f"{dish_id}: invalid rating."
            )

        allergens = parse_allergens(
            row["allergens"],
            dish_id,
        )

        records.append({
            "id": dish_id,
            "restaurant_id": restaurant_id,
            "name": required_text(
                row["name"], "name", dish_id
            ),
            "veg_type": veg_type,
            "jain_friendly": parse_boolean(
                row["jain_friendly"],
                "jain_friendly",
                dish_id,
            ),
            "spice_level": spice_level,

            # CSV price is in rupees.
            # Database price is in integer paise.
            "price_paise": original_price * 100,

            "prep_minutes": prep_minutes,
            "rating": rating,
        })

        for allergen in allergens:
            allergen_records.append({
                "dish_id": dish_id,
                "allergen": allergen,
            })

    validate_unique_ids(records, "Dishes")

    if len(records) != EXPECTED_DISHES:
        raise DatasetError(
            f"Expected {EXPECTED_DISHES} dishes, "
            f"found {len(records)}."
        )

    return records, allergen_records


# --------------------------------------------------
# PostgreSQL bulk upsert
# --------------------------------------------------

def upsert_records(
    session,
    model,
    records: list[dict[str, Any]],
    primary_key: str,
) -> None:
    """Insert records or update existing records by primary key."""

    if not records:
        return

    table = model.__table__

    for batch in chunks(records):

        statement = pg_insert(table).values(batch)

        update_values = {
            column.name: getattr(statement.excluded, column.name)
            for column in table.columns
            if column.name != primary_key
        }

        statement = statement.on_conflict_do_update(
            index_elements=[table.c[primary_key]],
            set_=update_values,
        )

        session.execute(statement)


# --------------------------------------------------
# Main seeding operation
# --------------------------------------------------

def seed_catalogue(
    apply_changes: bool,
) -> None:

    print("=" * 60)
    print("          TWIGGY GENIE - CATALOGUE SEEDER")
    print("=" * 60)

    print(f"\nDataset directory: {DATA_DIR}")

    restaurant_rows = read_csv_file(
        RESTAURANTS_CSV,
        RESTAURANT_FIELDS,
    )

    dish_rows = read_csv_file(
        DISHES_CSV,
        DISH_FIELDS,
    )

    restaurants = prepare_restaurants(restaurant_rows)

    restaurant_ids = {
        record["id"]
        for record in restaurants
    }

    dishes, allergens = prepare_dishes(
        dish_rows,
        restaurant_ids,
    )

    cuisine_counts = Counter(
        record["cuisine"]
        for record in restaurants
    )

    diet_counts = Counter(
        record["veg_type"]
        for record in dishes
    )

    open_count = sum(
        record["is_open"]
        for record in restaurants
    )

    print("\nSOURCE VALIDATION PASSED")

    print(f"  Restaurants:       {len(restaurants)}")
    print(f"  Dishes:             {len(dishes)}")
    print(f"  Allergen links:     {len(allergens)}")
    print(f"  Open restaurants:   {open_count}")
    print(f"  Closed restaurants: {len(restaurants) - open_count}")

    print("\nDISH DIETARY DISTRIBUTION")

    for diet, count in sorted(diet_counts.items()):
        print(f"  {diet:<12} {count}")

    print("\nCUISINE DISTRIBUTION")

    for cuisine, count in sorted(cuisine_counts.items()):
        print(f"  {cuisine:<16} {count}")

    print("\nPRICE CONVERSION EXAMPLE")

    sample_price = dishes[0]["price_paise"]

    print(f"  First dish: {dishes[0]['id']}")
    print(f"  Database price: {sample_price} paise")
    print(f"  Display price: Rs. {sample_price / 100:.2f}")

    if not apply_changes:
        print("\nDRY RUN PASSED")
        print("No database records have been modified.")
        print("\nRun with --apply to commit the catalogue.")
        print("=" * 60)
        return

    # All catalogue changes are committed together.
    # Any failure rolls back the complete transaction.

    with SessionLocal() as session:

        with session.begin():

            # Restaurants must exist before dishes.
            upsert_records(
                session,
                Restaurant,
                restaurants,
                "id",
            )

            # Insert or update dishes.
            upsert_records(
                session,
                Dish,
                dishes,
                "id",
            )

            # Replace allergen mappings for imported dishes.
            dish_ids = [record["id"] for record in dishes]

            session.execute(
                delete(DishAllergen).where(
                    DishAllergen.dish_id.in_(dish_ids)
                )
            )

            for batch in chunks(allergens):
                session.execute(
                    pg_insert(DishAllergen)
                    .values(batch)
                    .on_conflict_do_nothing()
                )

            # Verify database counts before commit.
            restaurant_count = session.scalar(
                select(func.count()).select_from(Restaurant)
            )

            dish_count = session.scalar(
                select(func.count()).select_from(Dish)
            )

            allergen_count = session.scalar(
                select(func.count()).select_from(DishAllergen)
            )

            if restaurant_count != EXPECTED_RESTAURANTS:
                raise DatasetError(
                    f"Restaurant count mismatch: {restaurant_count}"
                )

            if dish_count != EXPECTED_DISHES:
                raise DatasetError(
                    f"Dish count mismatch: {dish_count}"
                )

            if allergen_count != len(allergens):
                raise DatasetError(
                    f"Allergen relationship count mismatch: "
                    f"{allergen_count} != {len(allergens)}"
                )

    print("\nDATABASE SEEDING SUCCESSFUL")

    print(f"  Restaurants inserted/updated: {len(restaurants)}")
    print(f"  Dishes inserted/updated:      {len(dishes)}")
    print(f"  Allergen relationships:       {len(allergens)}")

    print("\nDATABASE VALIDATION PASSED")
    print("=" * 60)


def main() -> int:

    parser = argparse.ArgumentParser(
        description="Seed the Twiggy Genie PostgreSQL catalogue."
    )

    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write catalogue records to PostgreSQL.",
    )

    args = parser.parse_args()

    try:
        seed_catalogue(apply_changes=args.apply)
        return 0

    except Exception as exc:
        print("\nCATALOGUE SEEDING FAILED")
        print(f"Error: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
