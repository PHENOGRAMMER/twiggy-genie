
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from twiggy_genie.auth.passwords import (
    hash_password,
    verify_password,
)
from twiggy_genie.auth.tokens import issue_bearer_token

from twiggy_genie.db.session import get_db

from twiggy_genie.models import (
    User,
    UserProfile,
    UserAllergen,
    UserAddress,
)

from twiggy_genie.schemas.auth import (
    AuthResponse,
    EvaluationTokenRequest,
    EvaluationTokenResponse,
    LoginRequest,
    SignupRequest,
    UserSummary,
    AddressInput,
)

from twiggy_genie.api.dependencies import (
    get_current_token,
)


router = APIRouter(tags=["Authentication"])


def build_user_summary(user: User) -> UserSummary:

    if user.profile is None:
        raise RuntimeError("User profile is missing.")

    return UserSummary(
        id=str(user.id),
        email=user.email,
        is_evaluation_user=user.is_evaluation_user,
        diet=user.profile.diet,
        allergens=sorted(
            allergen.allergen
            for allergen in user.allergens
        ),
        city=user.profile.city,
        budget=user.profile.default_budget_paise // 100,
    )


def add_profile(
    user: User,
    diet: str,
    allergens: list[str],
    city: str,
    budget: int,
    address: AddressInput | None = None,
) -> None:

    user.profile = UserProfile(
        diet=diet,
        city=city,
        default_budget_paise=budget * 100,
    )

    user.allergens = [
        UserAllergen(allergen=allergen)
        for allergen in allergens
    ]

    if address is not None:

        from decimal import Decimal

        user.addresses = [
            UserAddress(
                label=address.label,
                address_line=address.address_line,
                city=address.city,
                state=address.state,
                postal_code=address.postal_code,
                latitude=(
                    Decimal(str(address.latitude))
                    if address.latitude is not None
                    else None
                ),
                longitude=(
                    Decimal(str(address.longitude))
                    if address.longitude is not None
                    else None
                ),
                is_default=True,
            )
        ]


def create_auth_response(
    user: User,
    token: str,
    expires_at: datetime,
) -> AuthResponse:

    return AuthResponse(
        token=token,
        expires_at=expires_at.isoformat(),
        user=build_user_summary(user),
    )


@router.post(
    "/api/auth/signup",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
)
def signup(
    payload: SignupRequest,
    db: Session = Depends(get_db),
):

    existing_user = db.scalar(
        select(User).where(User.email == payload.email)
    )

    if existing_user is not None:
        raise HTTPException(
            status_code=409,
            detail="An account with this email already exists.",
        )

    user = User(
        email=payload.email,
        password_hash=hash_password(payload.password),
        is_evaluation_user=False,
    )

    add_profile(
        user=user,
        diet=payload.diet,
        allergens=payload.allergens,
        city=payload.city,
        budget=payload.budget,
        address=payload.address,
    )

    db.add(user)

    try:
        db.flush()

        issued = issue_bearer_token(db, user.id)

        db.commit()
        db.refresh(user)

        return create_auth_response(
            user,
            issued.token,
            issued.expires_at,
        )

    except IntegrityError as exc:
        db.rollback()

        raise HTTPException(
            status_code=409,
            detail="Account could not be created.",
        ) from exc

    except Exception:
        db.rollback()
        raise


@router.post(
    "/api/auth/login",
    response_model=AuthResponse,
)
def login(
    payload: LoginRequest,
    db: Session = Depends(get_db),
):

    user = db.scalar(
        select(User).where(User.email == payload.email)
    )

    if (
        user is None
        or user.password_hash is None
        or not verify_password(
            payload.password,
            user.password_hash,
        )
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=403,
            detail="This account is inactive.",
        )

    issued = issue_bearer_token(db, user.id)

    try:
        db.commit()

        return create_auth_response(
            user,
            issued.token,
            issued.expires_at,
        )

    except Exception:
        db.rollback()
        raise


@router.post(
    "/api/eval/token",
    response_model=EvaluationTokenResponse,
)
def create_evaluation_token(
    payload: EvaluationTokenRequest,
    db: Session = Depends(get_db),
):

    # Every evaluation request creates a NEW identity.
    user = User(
        email=None,
        password_hash=None,
        is_evaluation_user=True,
        is_active=True,
    )

    add_profile(
        user=user,
        diet=payload.diet,
        allergens=payload.allergens,
        city=payload.city,
        budget=payload.budget,
    )

    db.add(user)

    try:
        db.flush()

        issued = issue_bearer_token(db, user.id)

        db.commit()

        # Return the plaintext token exactly once.
        return EvaluationTokenResponse(
            token=issued.token
        )

    except Exception:
        db.rollback()
        raise


@router.post(
    "/api/auth/logout",
    status_code=status.HTTP_204_NO_CONTENT,
)
def logout(
    token=Depends(get_current_token),
    db: Session = Depends(get_db),
):
    token.revoked_at = datetime.now(timezone.utc)

    db.commit()

    return Response(status_code=status.HTTP_204_NO_CONTENT)
