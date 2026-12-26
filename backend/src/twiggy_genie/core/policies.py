
from __future__ import annotations

from dataclasses import dataclass


VALID_DIETS = {
    "veg",
    "jain",
    "eggetarian",
    "nonveg",
}

VALID_DISH_TYPES = {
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


class CommerceRuleViolation(Exception):
    """A deterministic commerce policy violation."""

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class DishEligibility:
    allowed: bool
    reason_code: str | None = None
    conflicting_allergens: tuple[str, ...] = ()


def is_diet_compatible(
    user_diet: str,
    dish_type: str,
    jain_friendly: bool,
) -> bool:
    """Determine whether a dish satisfies a user's dietary profile."""

    diet = user_diet.strip().lower()
    dish = dish_type.strip().lower()

    if diet not in VALID_DIETS:
        raise ValueError(f"Unsupported user diet: {user_diet}")

    if dish not in VALID_DISH_TYPES:
        raise ValueError(f"Unsupported dish type: {dish_type}")

    if diet == "veg":
        return dish == "veg"

    if diet == "jain":
        return dish == "veg" and jain_friendly

    if diet == "eggetarian":
        return dish in {"veg", "egg"}

    if diet == "nonveg":
        return dish in VALID_DISH_TYPES

    return False


def get_allergen_conflicts(
    user_allergens: set[str] | list[str],
    dish_allergens: set[str] | list[str],
) -> tuple[str, ...]:
    """Return the allergens shared by the user and a dish."""

    user_set = {
        allergen.strip().lower()
        for allergen in user_allergens
    }

    dish_set = {
        allergen.strip().lower()
        for allergen in dish_allergens
    }

    if not user_set.issubset(VALID_ALLERGENS):
        raise ValueError("Unknown user allergen encountered.")

    if not dish_set.issubset(VALID_ALLERGENS):
        raise ValueError("Unknown dish allergen encountered.")

    return tuple(sorted(user_set.intersection(dish_set)))


def evaluate_dish_eligibility(
    *,
    user_diet: str,
    user_allergens: set[str] | list[str],
    dish_type: str,
    jain_friendly: bool,
    dish_allergens: set[str] | list[str],
) -> DishEligibility:
    """Evaluate all mandatory dietary and allergen restrictions."""

    conflicts = get_allergen_conflicts(
        user_allergens,
        dish_allergens,
    )

    # Allergens take priority because they represent safety restrictions.
    if conflicts:
        return DishEligibility(
            allowed=False,
            reason_code="ALLERGEN_CONFLICT",
            conflicting_allergens=conflicts,
        )

    if not is_diet_compatible(
        user_diet,
        dish_type,
        jain_friendly,
    ):
        return DishEligibility(
            allowed=False,
            reason_code="DIETARY_MISMATCH",
        )

    return DishEligibility(allowed=True)


def assert_dish_eligible(
    **kwargs,
) -> None:
    """Reject a dish that violates a user's restrictions."""

    result = evaluate_dish_eligibility(**kwargs)

    if result.allowed:
        return

    if result.reason_code == "ALLERGEN_CONFLICT":
        raise CommerceRuleViolation(
            code="ALLERGEN_CONFLICT",
            message="This dish contains an allergen excluded by the user.",
        )

    raise CommerceRuleViolation(
        code="DIETARY_MISMATCH",
        message="This dish does not satisfy the user's dietary profile.",
    )


def assert_restaurant_orderable(is_open: bool) -> None:
    """Reject ordering from a closed restaurant."""

    if not is_open:
        raise CommerceRuleViolation(
            code="RESTAURANT_CLOSED",
            message="This restaurant is currently not accepting orders.",
        )


def assert_within_budget(
    subtotal_paise: int,
    budget_paise: int,
) -> None:
    """Ensure a cart does not exceed its applicable budget."""

    if subtotal_paise < 0 or budget_paise <= 0:
        raise ValueError("Invalid monetary amount.")

    if subtotal_paise > budget_paise:
        raise CommerceRuleViolation(
            code="BUDGET_EXCEEDED",
            message="The requested cart exceeds the applicable budget.",
        )
