from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.auth.dependencies import get_current_user
from app.auth.jwt import create_access_token, hash_password, verify_password
from app.config import get_city_coords, normalize_city
from app.db.models import User
from app.db.session import get_db
from app.schemas import (AuthResponse, EvalTokenRequest, EvalTokenResponse, LoginRequest, ProfileUpdateRequest, SignupRequest, UserProfileResponse)
from app.services.guardrails import normalize_allergens, normalize_diet


router = APIRouter(prefix = "/api", tags = ["auth"])


def _to_profile(user: User) -> UserProfileResponse:
    """
        Convert a User model into a UserProfileResponse schema with its profile details, location, dietary preferences, allergens, and default budget.
    """
    return UserProfileResponse(id = user.id, email  = user.email, name = user.name, city = user.city, address = user.address, lat = user.lat, lng = user.lng, diet = user.diet, allergens = user.allergens or [], default_budget = user.default_budget)


@router.post("/auth/signup", response_model = AuthResponse, status_code = status.HTTP_201_CREATED)
async def signup(payload: SignupRequest, db: AsyncSession = Depends(get_db)) -> AuthResponse:
    """
        Register a new user account with normalized profile details and return an access token along with the user's profile.
    """
    email_norm = payload.email.strip().lower()
    email_norm = payload.email.strip().lower()
    existing = await db.scalar(select(User).where(User.email == email_norm))

    if existing:
        raise HTTPException(status_code = status.HTTP_409_CONFLICT, detail = "An account with this email already exists.")

    city = normalize_city(payload.city)
    lat, lng = get_city_coords(city)
    diet = normalize_diet(payload.diet)
    allergens = sorted(normalize_allergens(payload.allergens))

    user = User(email = email_norm, password_hash = hash_password(payload.password), name = payload.name.strip(), city = city, address = (payload.address or f"{city} City Center").strip(), lat = lat, lng = lng, diet = diet, allergens = allergens, default_budget = payload.default_budget, is_eval_user = False)

    db.add(user)
    await db.commit()
    await db.refresh(user)

    token = create_access_token(user.id)

    return AuthResponse(token = token, user = _to_profile(user))


@router.post("/auth/login", response_model = AuthResponse)
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)) -> AuthResponse:
    """
        Authenticate a user by email and password, returning an access token and user profile or raising 401 if invalid.
    """
    email_norm = payload.email.strip().lower()
    user = await db.scalar(select(User).where(User.email == email_norm))

    if not user or not user.password_hash or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code = status.HTTP_401_UNAUTHORIZED, detail = "Invalid email or password.")
    token = create_access_token(user.id)

    return AuthResponse(token = token, user = _to_profile(user))


@router.get("/profile", response_model = UserProfileResponse)
async def get_profile(current_user: User = Depends(get_current_user)) -> UserProfileResponse:
    """
        Return the profile details of the currently authenticated user.
    """
    return _to_profile(current_user)


@router.patch("/profile", response_model = UserProfileResponse)
async def update_profile(payload: ProfileUpdateRequest, 
                         current_user: User = Depends(get_current_user), 
                         db: AsyncSession = Depends(get_db)) -> UserProfileResponse:
    """
        Update any provided profile fields for the currently authenticated user, persist the changes, and return the updated profile.
    """
    if payload.name is not None:
        current_user.name = payload.name.strip()
    
    if payload.city is not None:
        city = normalize_city(payload.city)
        current_user.city = city
        current_user.lat, current_user.lng = get_city_coords(city)

        if payload.address is None:
            current_user.address = f"{city} City Center"
        
    if payload.address is not None:
        current_user.address = payload.address.strip()
    
    if payload.diet is not None:
        current_user.diet = normalize_diet(payload.diet)
    
    if payload.allergens is not None:
        current_user.allergens = sorted(normalize_allergens(payload.allergens))
    
    if payload.default_budget is not None:
        current_user.default_budget = payload.default_budget

    await db.commit()
    await db.refresh(current_user)

    return _to_profile(current_user)


@router.post("/eval/token", response_model = EvalTokenResponse, status_code = status.HTTP_201_CREATED)
async def create_eval_token(payload: EvalTokenRequest, db: AsyncSession = Depends(get_db)) -> EvalTokenResponse:
    """
        Required automated-test contract:
        Creates a fresh isolated user with the requested profile and returns a bearer token
        valid for both the REST API and the /mcp Streamable HTTP endpoint.
    """
    city = normalize_city(payload.city)
    lat, lng = get_city_coords(city)
    diet = normalize_diet(payload.diet)
    allergens = sorted(normalize_allergens(payload.allergens))

    user = User(email = None, password_hash = None, name = (payload.name or f"Eval User ({city})").strip(), city = city, address = (payload.address or f"{city} City Center").strip(), lat = lat, lng = lng, diet = diet, allergens = allergens, default_budget = payload.budget, is_eval_user = True)

    db.add(user)
    await db.commit()
    await db.refresh(user)

    token = create_access_token(user.id)

    return EvalTokenResponse(token = token, user_id = user.id, profile = _to_profile(user))
