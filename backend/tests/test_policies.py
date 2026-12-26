
import pytest

from twiggy_genie.core.policies import (
    CommerceRuleViolation,
    assert_dish_eligible,
    assert_restaurant_orderable,
    assert_within_budget,
    evaluate_dish_eligibility,
    get_allergen_conflicts,
    is_diet_compatible,
)

from twiggy_genie.core.geo import (
    calculate_delivery_eta,
    calculate_restaurant_eta,
    estimate_travel_minutes,
    haversine_distance_km,
)


@pytest.mark.parametrize(
    "diet,dish,jain_friendly,expected",
    [
        ("veg", "veg", False, True),
        ("veg", "egg", False, False),
        ("veg", "nonveg", False, False),
        ("jain", "veg", True, True),
        ("jain", "veg", False, False),
        ("jain", "egg", True, False),
        ("eggetarian", "veg", False, True),
        ("eggetarian", "egg", False, True),
        ("eggetarian", "nonveg", False, False),
        ("nonveg", "veg", False, True),
        ("nonveg", "egg", False, True),
        ("nonveg", "nonveg", False, True),
    ],
)
def test_diet_compatibility(
    diet,
    dish,
    jain_friendly,
    expected,
):
    assert (
        is_diet_compatible(diet, dish, jain_friendly)
        is expected
    )


def test_invalid_diet_is_rejected():
    with pytest.raises(ValueError):
        is_diet_compatible("vegan", "veg", False)


def test_invalid_dish_type_is_rejected():
    with pytest.raises(ValueError):
        is_diet_compatible("veg", "plant_based", False)


def test_allergen_conflicts_are_detected():
    conflicts = get_allergen_conflicts(
        ["peanut", "dairy"],
        ["dairy", "gluten"],
    )

    assert conflicts == ("dairy",)


def test_multiple_allergen_conflicts():
    conflicts = get_allergen_conflicts(
        ["peanut", "dairy", "soy"],
        ["peanut", "soy", "egg"],
    )

    assert conflicts == ("peanut", "soy")


def test_unknown_allergen_fails_closed():
    with pytest.raises(ValueError):
        get_allergen_conflicts(
            ["unknown"],
            ["peanut"],
        )


def test_allergen_conflict_overrides_diet_compatibility():
    result = evaluate_dish_eligibility(
        user_diet="veg",
        user_allergens=["peanut"],
        dish_type="nonveg",
        jain_friendly=False,
        dish_allergens=["peanut"],
    )

    assert result.allowed is False
    assert result.reason_code == "ALLERGEN_CONFLICT"


def test_eligible_vegetarian_dish():
    result = evaluate_dish_eligibility(
        user_diet="veg",
        user_allergens=["peanut"],
        dish_type="veg",
        jain_friendly=False,
        dish_allergens=["dairy"],
    )

    assert result.allowed is True
    assert result.reason_code is None


def test_allergen_violation_blocks_dish_addition():
    with pytest.raises(CommerceRuleViolation) as exc:
        assert_dish_eligible(
            user_diet="veg",
            user_allergens=["peanut"],
            dish_type="veg",
            jain_friendly=False,
            dish_allergens=["peanut"],
        )

    assert exc.value.code == "ALLERGEN_CONFLICT"


def test_diet_violation_blocks_dish_addition():
    with pytest.raises(CommerceRuleViolation) as exc:
        assert_dish_eligible(
            user_diet="veg",
            user_allergens=[],
            dish_type="nonveg",
            jain_friendly=False,
            dish_allergens=[],
        )

    assert exc.value.code == "DIETARY_MISMATCH"


def test_closed_restaurant_is_rejected():
    with pytest.raises(CommerceRuleViolation) as exc:
        assert_restaurant_orderable(False)

    assert exc.value.code == "RESTAURANT_CLOSED"


def test_open_restaurant_is_allowed():
    assert_restaurant_orderable(True)


def test_cart_within_budget():
    assert_within_budget(
        subtotal_paise=25000,
        budget_paise=30000,
    )


def test_cart_over_budget_is_rejected():
    with pytest.raises(CommerceRuleViolation) as exc:
        assert_within_budget(
            subtotal_paise=35000,
            budget_paise=30000,
        )

    assert exc.value.code == "BUDGET_EXCEEDED"


def test_same_coordinates_have_zero_distance():
    distance = haversine_distance_km(
        19.0760,
        72.8777,
        19.0760,
        72.8777,
    )

    assert distance == pytest.approx(0, abs=0.001)


def test_haversine_distance_is_symmetric():
    first = haversine_distance_km(
        19.0760,
        72.8777,
        18.5204,
        73.8567,
    )

    second = haversine_distance_km(
        18.5204,
        73.8567,
        19.0760,
        72.8777,
    )

    assert first == pytest.approx(second)


def test_travel_time_rounds_up():
    assert estimate_travel_minutes(
        distance_km=1,
        speed_kmh=20,
    ) == 3


def test_delivery_eta_calculation():
    assert calculate_delivery_eta(
        prep_minutes=15,
        distance_km=5,
        speed_kmh=20,
    ) == 30


def test_invalid_delivery_speed_is_rejected():
    with pytest.raises(ValueError):
        estimate_travel_minutes(
            distance_km=5,
            speed_kmh=0,
        )


def test_invalid_coordinates_are_rejected():
    with pytest.raises(ValueError):
        haversine_distance_km(
            120,
            72,
            19,
            72,
        )


def test_restaurant_eta_breakdown():
    result = calculate_restaurant_eta(
        prep_minutes=10,
        restaurant_latitude=19.0760,
        restaurant_longitude=72.8777,
        delivery_latitude=19.0760,
        delivery_longitude=72.8777,
    )

    assert result["distance_km"] == 0
    assert result["prep_minutes"] == 10
    assert result["travel_minutes"] == 0
    assert result["eta_minutes"] == 10
