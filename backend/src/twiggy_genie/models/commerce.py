
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from twiggy_genie.db.base import Base


ORDER_STATUSES = (
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "CANCELLED",
)


class Cart(Base):
    __tablename__ = "carts"

    __table_args__ = (
        CheckConstraint(
            "status IN ('ACTIVE', 'CHECKED_OUT', 'ABANDONED')",
            name="valid_status",
        ),
        CheckConstraint(
            "version >= 1",
            name="valid_version",
        ),
        CheckConstraint(
            "budget_paise > 0",
            name="positive_budget",
        ),
        Index(
            "uq_carts_one_active_per_user",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )

    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Set when the first item is added.
    restaurant_id: Mapped[str | None] = mapped_column(
        String(16),
        ForeignKey("restaurants.id", ondelete="RESTRICT"),
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(16),
        default="ACTIVE",
        server_default=text("'ACTIVE'"),
        nullable=False,
    )

    # Increment after every cart modification.
    # Existing order confirmations become invalid.
    version: Mapped[int] = mapped_column(
        default=1,
        server_default=text("1"),
        nullable=False,
    )

    budget_paise: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    items: Mapped[list[CartItem]] = relationship(
        back_populates="cart",
        cascade="all, delete-orphan",
        order_by="CartItem.created_at",
    )


class CartItem(Base):
    __tablename__ = "cart_items"

    __table_args__ = (
        CheckConstraint(
            "quantity > 0 AND quantity <= 99",
            name="valid_quantity",
        ),
        CheckConstraint(
            "unit_price_paise > 0",
            name="positive_unit_price",
        ),
        UniqueConstraint(
            "cart_id",
            "dish_id",
            name="uq_cart_items_cart_dish",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )

    cart_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("carts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    dish_id: Mapped[str] = mapped_column(
        String(16),
        ForeignKey("dishes.id", ondelete="RESTRICT"),
        nullable=False,
    )

    quantity: Mapped[int] = mapped_column(
        SmallInteger,
        default=1,
        server_default=text("1"),
        nullable=False,
    )

    # Price captured when the dish is added.
    unit_price_paise: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    cart: Mapped[Cart] = relationship(
        back_populates="items",
    )

    dish: Mapped[Dish] = relationship()


class OrderConfirmation(Base):
    __tablename__ = "order_confirmations"

    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'CONSUMED', 'INVALIDATED')",
            name="valid_status",
        ),
        CheckConstraint(
            "total_paise > 0",
            name="positive_total",
        ),
        CheckConstraint(
            "cart_version >= 1",
            name="valid_cart_version",
        ),
        Index(
            "ix_confirmations_user_status",
            "user_id",
            "status",
        ),
    )

    # UUID4 is the opaque confirmation ID returned to the client.
    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )

    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    cart_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("carts.id", ondelete="RESTRICT"),
        nullable=False,
    )

    cart_version: Mapped[int] = mapped_column(
        nullable=False,
    )

    # SHA-256 fingerprint of the exact cart snapshot.
    snapshot_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    total_paise: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    high_value_acknowledged: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("false"),
        nullable=False,
    )

    initial_confirmed_at: Mapped[datetime | None] = mapped_column(
    DateTime(timezone=True),
    nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(16),
        default="PENDING",
        server_default=text("'PENDING'"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    invalidated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )


class Order(Base):
    __tablename__ = "orders"

    __table_args__ = (
        CheckConstraint(
            "status IN "
            "('PLACED', 'ACCEPTED', 'PREPARING', "
            "'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')",
            name="valid_status",
        ),
        CheckConstraint(
            "subtotal_paise >= 0",
            name="nonnegative_subtotal",
        ),
        CheckConstraint(
            "delivery_fee_paise >= 0",
            name="nonnegative_delivery_fee",
        ),
        CheckConstraint(
            "total_paise = subtotal_paise + delivery_fee_paise",
            name="valid_total",
        ),
        CheckConstraint(
            "estimated_delivery_minutes > 0",
            name="positive_delivery_eta",
        ),
        CheckConstraint(
            "delivery_latitude IS NULL OR "
            "(delivery_latitude >= -90 AND delivery_latitude <= 90)",
            name="valid_delivery_latitude",
        ),
        CheckConstraint(
            "delivery_longitude IS NULL OR "
            "(delivery_longitude >= -180 AND delivery_longitude <= 180)",
            name="valid_delivery_longitude",
        ),
        Index(
            "ix_orders_user_placed",
            "user_id",
            "placed_at",
        ),
        Index(
            "ix_orders_restaurant_status",
            "restaurant_id",
            "status",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )

    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    cart_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("carts.id", ondelete="RESTRICT"),
        nullable=False,
    )

    restaurant_id: Mapped[str] = mapped_column(
        String(16),
        ForeignKey("restaurants.id", ondelete="RESTRICT"),
        nullable=False,
    )

    confirmation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("order_confirmations.id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(24),
        default="PLACED",
        server_default=text("'PLACED'"),
        nullable=False,
    )

    subtotal_paise: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    delivery_fee_paise: Mapped[int] = mapped_column(
        BigInteger,
        default=0,
        server_default=text("0"),
        nullable=False,
    )

    total_paise: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    # Delivery address snapshot. Historical orders must not
    # change if the user edits their saved address later.
    delivery_address: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    delivery_city: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    delivery_postal_code: Mapped[str | None] = mapped_column(
        String(12),
        nullable=True,
    )

    delivery_latitude: Mapped[Decimal | None] = mapped_column(
        Numeric(9, 6),
        nullable=True,
    )

    delivery_longitude: Mapped[Decimal | None] = mapped_column(
        Numeric(9, 6),
        nullable=True,
    )

    estimated_delivery_minutes: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
    )

    placed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    cancelled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    delivered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    items: Mapped[list[OrderItem]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
    )

    status_events: Mapped[list[OrderStatusEvent]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderStatusEvent.created_at",
    )


class OrderItem(Base):
    __tablename__ = "order_items"

    __table_args__ = (
        CheckConstraint(
            "quantity > 0",
            name="positive_quantity",
        ),
        CheckConstraint(
            "unit_price_paise > 0",
            name="positive_unit_price",
        ),
        CheckConstraint(
            "line_total_paise = quantity * unit_price_paise",
            name="valid_line_total",
        ),
        CheckConstraint(
            "veg_type IN ('veg', 'egg', 'nonveg')",
            name="valid_veg_type",
        ),
        CheckConstraint(
            "spice_level >= 0 AND spice_level <= 5",
            name="valid_spice_level",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )

    order_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Nullable so the order snapshot survives catalogue deletion.
    dish_id: Mapped[str | None] = mapped_column(
        String(16),
        ForeignKey("dishes.id", ondelete="SET NULL"),
        nullable=True,
    )

    dish_name: Mapped[str] = mapped_column(
        String(160),
        nullable=False,
    )

    veg_type: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
    )

    spice_level: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
    )

    quantity: Mapped[int] = mapped_column(
        SmallInteger,
        nullable=False,
    )

    unit_price_paise: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    line_total_paise: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    order: Mapped[Order] = relationship(
        back_populates="items",
    )


class OrderStatusEvent(Base):
    __tablename__ = "order_status_events"

    __table_args__ = (
        CheckConstraint(
            "status IN "
            "('PLACED', 'ACCEPTED', 'PREPARING', "
            "'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')",
            name="valid_status",
        ),
        CheckConstraint(
            "actor IN ('USER', 'SYSTEM', 'SIMULATOR', 'ADMIN')",
            name="valid_actor",
        ),
        Index(
            "ix_order_events_order_created",
            "order_id",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )

    order_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
    )

    actor: Mapped[str] = mapped_column(
        String(16),
        default="SIMULATOR",
        server_default=text("'SIMULATOR'"),
        nullable=False,
    )

    note: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    order: Mapped[Order] = relationship(
        back_populates="status_events",
    )
