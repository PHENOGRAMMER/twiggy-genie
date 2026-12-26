from __future__ import annotations

from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
    Text,
    BigInteger,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from twiggy_genie.db.base import Base


class Restaurant(Base):
    __tablename__ = "restaurants"

    __table_args__ = (
        CheckConstraint(
            "latitude >= -90 AND latitude <= 90",
            name="valid_latitude",
        ),
        CheckConstraint(
            "longitude >= -180 AND longitude <= 180",
            name="valid_longitude",
        ),
        CheckConstraint(
            "rating >= 0 AND rating <= 5",
            name="valid_rating",
        ),
        CheckConstraint(
            "price_band >= 1",
            name="valid_price_band",
        ),
        Index(
            "ix_restaurants_city_cuisine",
            "city",
            "cuisine",
        ),
        Index(
            "ix_restaurants_city_open",
            "city",
            "is_open",
        ),
    )

    # Preserve the original dataset ID, e.g. R001.
    id: Mapped[str] = mapped_column(
        String(16),
        primary_key=True,
    )

    name: Mapped[str] = mapped_column(
        String(160),
        nullable=False,
    )

    city: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True,
    )

    cuisine: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        index=True,
    )

    description: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    latitude: Mapped[Decimal] = mapped_column(
        Numeric(9, 6),
        nullable=False,
    )

    longitude: Mapped[Decimal] = mapped_column(
        Numeric(9, 6),
        nullable=False,
    )

    rating: Mapped[Decimal] = mapped_column(
        Numeric(2, 1),
        nullable=False,
    )

    open_hours: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )

    is_open: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
    )

    price_band: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
    )

    dishes: Mapped[list[Dish]] = relationship(
        back_populates="restaurant",
    )


class Dish(Base):
    __tablename__ = "dishes"

    __table_args__ = (
        CheckConstraint(
            "veg_type IN ('veg', 'egg', 'nonveg')",
            name="valid_veg_type",
        ),
        CheckConstraint(
            "spice_level >= 0 AND spice_level <= 5",
            name="valid_spice_level",
        ),
        CheckConstraint(
            "price_paise > 0",
            name="positive_price",
        ),
        CheckConstraint(
            "prep_minutes > 0",
            name="positive_prep_time",
        ),
        CheckConstraint(
            "rating >= 0 AND rating <= 5",
            name="valid_rating",
        ),
        Index(
            "ix_dishes_restaurant_veg_type",
            "restaurant_id",
            "veg_type",
        ),
    )

    # Preserve the original dataset ID, e.g. D0001.
    id: Mapped[str] = mapped_column(
        String(16),
        primary_key=True,
    )

    restaurant_id: Mapped[str] = mapped_column(
        String(16),
        ForeignKey("restaurants.id", ondelete="RESTRICT"),
        nullable=False,
    )

    name: Mapped[str] = mapped_column(
        String(160),
        nullable=False,
    )

    veg_type: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
    )

    jain_friendly: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
    )

    spice_level: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
    )

    # All monetary values are stored in paise.
    price_paise: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    prep_minutes: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
    )

    rating: Mapped[Decimal] = mapped_column(
        Numeric(2, 1),
        nullable=False,
    )

    restaurant: Mapped[Restaurant] = relationship(
        back_populates="dishes",
    )

    allergens: Mapped[list[DishAllergen]] = relationship(
        back_populates="dish",
        cascade="all, delete-orphan",
    )


class DishAllergen(Base):
    __tablename__ = "dish_allergens"

    __table_args__ = (
        CheckConstraint(
            "allergen IN "
            "('dairy', 'egg', 'gluten', 'peanut', "
            "'shellfish', 'soy', 'tree_nut')",
            name="valid_allergen",
        ),
    )

    dish_id: Mapped[str] = mapped_column(
        String(16),
        ForeignKey("dishes.id", ondelete="CASCADE"),
        primary_key=True,
    )

    allergen: Mapped[str] = mapped_column(
        String(32),
        primary_key=True,
    )

    dish: Mapped[Dish] = relationship(
        back_populates="allergens",
    )
