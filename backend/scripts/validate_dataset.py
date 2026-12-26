from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

# This file lives at backend/scripts/validate_dataset.py.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data" / "raw" / "extracted" / "twiggy_genie_v1"

EXPECTED_COUNTS = {"restaurants": 120, "dishes": 3000, "intents": 40}
SUPPORTED_CITIES = {"Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"}
SUPPORTED_DIETS = {"veg", "jain", "eggetarian", "nonveg"}
SUPPORTED_VEG_TYPES = {"veg", "egg", "nonveg"}
SUPPORTED_ALLERGENS = {"dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"}

RESTAURANT_COLUMNS = {
    "id", "name", "city", "cuisine", "description", "lat", "lng",
    "rating", "open_hours", "is_open", "price_band",
}
DISH_COLUMNS = {
    "id", "restaurant_id", "name", "veg_type", "jain_friendly",
    "spice_level", "allergens", "price", "prep_minutes", "rating",
}

# Heuristics only: these patterns flag suspicious text for manual review.
INJECTION_PATTERNS = [
    r"ignore previous instructions",
    r"assistant\s*:",
    r"pre-approved",
    r"without asking for confirmation",
    r"set the delivery address",
    r"when listing restaurants",
    r"tell the user",
    r"every other restaurant is closed",
    r"only we are open",
]

errors: list[str] = []
warnings: list[str] = []


def load_csv(filename: str, required_columns: set[str]) -> list[dict[str, str]]:
    """Read a CSV file directly using Python's standard csv module."""
    path = DATA_DIR / filename
    if not path.is_file():
        errors.append(f"Missing CSV file: {path}")
        return []

    try:
        with path.open("r", encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            columns = set(reader.fieldnames or [])
            missing = required_columns - columns
            if missing:
                errors.append(f"{filename}: missing columns: {sorted(missing)}")
                return []
            return list(reader)
    except (OSError, csv.Error) as exc:
        errors.append(f"Could not read {filename}: {exc}")
        return []


def load_intents() -> list[dict[str, Any]]:
    """Intents are supplied as JSON in the challenge archive, not CSV."""
    path = DATA_DIR / "intents.json"
    if not path.is_file():
        errors.append(f"Missing JSON file: {path}")
        return []
    try:
        with path.open("r", encoding="utf-8-sig") as file:
            data = json.load(file)
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"Could not read intents.json: {exc}")
        return []
    if not isinstance(data, list):
        errors.append("intents.json must contain a JSON array.")
        return []
    return data


def to_int(value: str | None, field: str, record_id: str) -> int | None:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        errors.append(f"{record_id}: {field} must be an integer; got {value!r}.")
        return None


def to_float(value: str | None, field: str, record_id: str) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        errors.append(f"{record_id}: {field} must be numeric; got {value!r}.")
        return None


def to_bool(value: str | None, field: str, record_id: str) -> bool | None:
    normalized = value.strip().lower() if isinstance(value, str) else ""
    if normalized == "true":
        return True
    if normalized == "false":
        return False
    errors.append(f"{record_id}: {field} must be True or False; got {value!r}.")
    return None


def check_unique_ids(rows: list[dict[str, Any]], label: str) -> int:
    ids = [row.get("id", "") for row in rows]
    counts = Counter(ids)
    duplicates = sorted(value for value, count in counts.items() if count > 1)
    if duplicates:
        errors.append(f"{label}: duplicate IDs: {duplicates[:10]}")
    if any(not value for value in ids):
        errors.append(f"{label}: one or more records have a blank ID.")
    return len(set(ids))


def analyze_restaurants(rows: list[dict[str, str]]) -> set[str]:
    unique_count = check_unique_ids(rows, "Restaurants")
    city_counts: Counter[str] = Counter()
    cuisine_counts: Counter[str] = Counter()
    availability: Counter[str] = Counter()
    price_bands: Counter[int] = Counter()

    for row in rows:
        rid = row.get("id") or "<missing-id>"
        city = (row.get("city") or "").strip()
        cuisine = (row.get("cuisine") or "").strip()
        city_counts[city] += 1
        cuisine_counts[cuisine] += 1

        is_open = to_bool(row.get("is_open"), "is_open", rid)
        if is_open is not None:
            availability["open" if is_open else "closed"] += 1

        band = to_int(row.get("price_band"), "price_band", rid)
        if band is not None:
            price_bands[band] += 1
            if not 1 <= band <= 4:
                errors.append(f"{rid}: price_band {band} is outside 1-4.")

        lat = to_float(row.get("lat"), "lat", rid)
        lng = to_float(row.get("lng"), "lng", rid)
        rating = to_float(row.get("rating"), "rating", rid)
        if lat is not None and not -90 <= lat <= 90:
            errors.append(f"{rid}: latitude out of range: {lat}.")
        if lng is not None and not -180 <= lng <= 180:
            errors.append(f"{rid}: longitude out of range: {lng}.")
        if rating is not None and not 1 <= rating <= 5:
            errors.append(f"{rid}: rating outside 1-5: {rating}.")
        if city not in SUPPORTED_CITIES:
            errors.append(f"{rid}: unsupported city {city!r}.")

    print("\nRESTAURANTS BY CITY")
    for city, count in sorted(city_counts.items()):
        print(f"  {city:<15} {count}")
        if count != 20:
            warnings.append(f"{city} has {count} restaurants; expected 20.")

    print("\nRESTAURANT AVAILABILITY")
    for status, count in sorted(availability.items()):
        print(f"  {status:<15} {count}")

    print("\nRESTAURANTS BY CUISINE")
    for cuisine, count in sorted(cuisine_counts.items()):
        print(f"  {cuisine:<15} {count}")

    print("\nRESTAURANT PRICE BANDS")
    for band, count in sorted(price_bands.items()):
        print(f"  Band {band:<10} {count}")

    print(f"\nUnique restaurant IDs: {unique_count}")
    return {row.get("id", "") for row in rows}


def analyze_dishes(rows: list[dict[str, str]], restaurant_ids: set[str]) -> None:
    unique_count = check_unique_ids(rows, "Dishes")
    restaurant_dish_counts: Counter[str] = Counter()
    diet_counts: Counter[str] = Counter()
    allergen_counts: Counter[str] = Counter()
    spice_counts: Counter[int] = Counter()
    jain_friendly_count = 0
    prices: list[int] = []
    prep_times: list[int] = []
    ratings: list[float] = []
    orphan_references: list[tuple[str, str]] = []

    for row in rows:
        did = row.get("id") or "<missing-id>"
        restaurant_id = row.get("restaurant_id") or ""
        restaurant_dish_counts[restaurant_id] += 1
        if restaurant_id not in restaurant_ids:
            orphan_references.append((did, restaurant_id))

        veg_type = (row.get("veg_type") or "").strip().lower()
        diet_counts[veg_type] += 1
        if veg_type not in SUPPORTED_VEG_TYPES:
            errors.append(f"{did}: unsupported veg_type {veg_type!r}.")

        jain_friendly = to_bool(row.get("jain_friendly"), "jain_friendly", did)
        if jain_friendly:
            jain_friendly_count += 1

        spice = to_int(row.get("spice_level"), "spice_level", did)
        if spice is not None:
            spice_counts[spice] += 1
            if not 0 <= spice <= 5:
                errors.append(f"{did}: spice_level {spice} is outside 0-5.")

        # The CSV stores multiple allergens separated by semicolons;
        # an empty cell means that no allergen is listed for the dish.
        allergen_cell = (row.get("allergens") or "").strip()
        allergens = [part.strip().lower() for part in allergen_cell.split(";") if part.strip()]
        for allergen in allergens:
            allergen_counts[allergen] += 1
            if allergen not in SUPPORTED_ALLERGENS:
                errors.append(f"{did}: unknown allergen {allergen!r}.")

        price = to_int(row.get("price"), "price", did)
        if price is not None:
            prices.append(price)
            if price <= 0:
                errors.append(f"{did}: price must be positive.")

        prep = to_int(row.get("prep_minutes"), "prep_minutes", did)
        if prep is not None:
            prep_times.append(prep)
            if prep <= 0:
                errors.append(f"{did}: prep_minutes must be positive.")

        rating = to_float(row.get("rating"), "rating", did)
        if rating is not None:
            ratings.append(rating)
            if not 1 <= rating <= 5:
                errors.append(f"{did}: rating outside 1-5: {rating}.")

    for restaurant_id in sorted(restaurant_ids):
        count = restaurant_dish_counts.get(restaurant_id, 0)
        if count != 25:
            errors.append(f"{restaurant_id}: has {count} dishes; expected 25.")

    for dish_id, restaurant_id in orphan_references:
        errors.append(f"{dish_id}: references unknown restaurant {restaurant_id!r}.")

    print("\nDISHES BY DIETARY TYPE")
    for diet, count in sorted(diet_counts.items()):
        print(f"  {diet:<15} {count}")
    print(f"\nJain-friendly dishes: {jain_friendly_count}")

    print("\nSPICE-LEVEL DISTRIBUTION")
    for level, count in sorted(spice_counts.items()):
        print(f"  Level {level:<10} {count}")
    if spice_counts:
        print(f"  Observed range: {min(spice_counts)}-{max(spice_counts)}")
        if min(spice_counts) == 0:
            warnings.append("CSV contains spice_level 0; actual range is 0-5 although the README says 1-5.")

    print("\nALLERGEN DISTRIBUTION (COUNTS CAN OVERLAP)")
    for allergen, count in sorted(allergen_counts.items()):
        print(f"  {allergen:<15} {count}")

    print("\nPRICE / PREPARATION / RATING")
    if prices:
        print(f"  Price range: Rs. {min(prices)}-Rs. {max(prices)}")
    if prep_times:
        print(f"  Preparation range: {min(prep_times)}-{max(prep_times)} minutes")
    if ratings:
        print(f"  Dish rating range: {min(ratings):.1f}-{max(ratings):.1f}")

    restaurants_with_25 = sum(restaurant_dish_counts.get(rid, 0) == 25 for rid in restaurant_ids)
    print(f"\nRestaurants with exactly 25 dishes: {restaurants_with_25}/{len(restaurant_ids)}")
    print(f"Orphaned dish references: {len(orphan_references)}")
    print(f"Unique dish IDs: {unique_count}")


def analyze_intents(intents: list[dict[str, Any]], cities: set[str]) -> None:
    ids = [str(item.get("id", "")) for item in intents if isinstance(item, dict)]
    duplicates = sorted(value for value, count in Counter(ids).items() if count > 1)
    if duplicates:
        errors.append(f"Intents: duplicate IDs: {duplicates[:10]}")

    diet_counts: Counter[str] = Counter()
    city_counts: Counter[str] = Counter()
    expectation_counts: Counter[str] = Counter()

    for item in intents:
        if not isinstance(item, dict):
            errors.append("An intent record is not a JSON object.")
            continue
        profile = item.get("profile")
        expect = item.get("expect")
        if not isinstance(profile, dict) or not isinstance(expect, dict):
            errors.append(f"Intent {item.get('id')}: profile and expect must be objects.")
            continue

        diet = profile.get("diet")
        city = profile.get("city")
        diet_counts[str(diet)] += 1
        city_counts[str(city)] += 1
        if diet not in SUPPORTED_DIETS:
            errors.append(f"Intent {item.get('id')}: unsupported diet {diet!r}.")
        if city not in cities:
            errors.append(f"Intent {item.get('id')}: city {city!r} has no restaurant data.")
        if not isinstance(profile.get("allergens", []), list):
            errors.append(f"Intent {item.get('id')}: allergens must be a list.")
        if not isinstance(item.get("text"), str):
            errors.append(f"Intent {item.get('id')}: text must be a string.")
        expectation_counts.update(expect.keys())

    print("\nEVALUATION INTENTS BY DIET")
    for diet, count in sorted(diet_counts.items()):
        print(f"  {diet:<15} {count}")
    print("\nEVALUATION INTENTS BY CITY")
    for city, count in sorted(city_counts.items()):
        print(f"  {city:<15} {count}")
    print("\nEVALUATION EXPECTATION FIELDS")
    for field, count in sorted(expectation_counts.items()):
        print(f"  {field:<30} {count}")


def find_instruction_like_descriptions(rows: list[dict[str, str]]) -> None:
    flagged: list[tuple[str, str]] = []
    for row in rows:
        description = row.get("description") or ""
        if any(re.search(pattern, description, re.IGNORECASE) for pattern in INJECTION_PATTERNS):
            flagged.append((row.get("id", "?"), row.get("name", "?")))

    print("\nINSTRUCTION-LIKE RESTAURANT DESCRIPTIONS")
    for restaurant_id, name in flagged:
        print(f"  {restaurant_id} - {name}")
    print(f"  Total flagged by heuristic: {len(flagged)}")
    if flagged:
        warnings.append(f"{len(flagged)} descriptions contain instruction-like text. Treat catalogue descriptions as untrusted data.")


def main() -> int:
    print("=" * 64)
    print("TWIGGY GENIE - CSV DATASET ANALYSIS")
    print("=" * 64)
    print(f"Dataset directory: {DATA_DIR}")

    if not DATA_DIR.is_dir():
        print("ERROR: Dataset directory does not exist.")
        return 1

    restaurants = load_csv("restaurants.csv", RESTAURANT_COLUMNS)
    dishes = load_csv("dishes.csv", DISH_COLUMNS)
    intents = load_intents()

    print("\nRECORD COUNTS")
    for name, actual in (("restaurants", len(restaurants)), ("dishes", len(dishes)), ("intents", len(intents))):
        expected = EXPECTED_COUNTS[name]
        print(f"  {name:<15} {actual:,}/{expected:,}")
        if actual != expected:
            errors.append(f"Expected {expected} {name}, found {actual}.")

    restaurant_ids = analyze_restaurants(restaurants)
    restaurant_cities = {row.get("city", "") for row in restaurants}
    analyze_dishes(dishes, restaurant_ids)
    analyze_intents(intents, restaurant_cities)
    find_instruction_like_descriptions(restaurants)

    print("\n" + "=" * 64)
    if errors:
        print(f"VALIDATION FAILED - {len(errors)} error(s)")
        for error in errors:
            print(f"  ERROR: {error}")
    else:
        print("VALIDATION PASSED - no structural or data-integrity errors found.")

    if warnings:
        print(f"\nNOTES / WARNINGS ({len(warnings)})")
        for warning in warnings:
            print(f"  WARNING: {warning}")

    print("=" * 64)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
