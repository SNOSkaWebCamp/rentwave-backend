import hashlib
import os
import secrets
from decimal import Decimal, InvalidOperation
from pathlib import Path
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload
from starlette.middleware.sessions import SessionMiddleware

from database import Base, engine, get_db
from database_models import Listing, User
from models import (
    ListingCreateResponse,
    ListingResponse,
    ProfileResponse,
    ProfileSection,
    SignInRequest,
    SignUpRequest,
    UserResponse,
)

Base.metadata.create_all(bind=engine)

UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "uploads"))
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

MAX_PHOTO_SIZE_BYTES = 5 * 1024 * 1024
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png"}
ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/jpg", "image/png"}

app = FastAPI(title="RentWave API")
app.mount("/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")

SECRET_KEY = os.getenv("SECRET_KEY", "change-me-in-production-secret-key")
app.add_middleware(
    SessionMiddleware,
    secret_key=SECRET_KEY,
    session_cookie="rental_session",
    max_age=60 * 60 * 24 * 7,
    same_site="lax",
    https_only=False,
)

ROLE_CONFIG: dict[str, tuple[str, list[ProfileSection]]] = {
    "LESSOR": (
        "Owner",
        [
            ProfileSection(
                key="equipment",
                title="My Equipment",
                endpoint="/listings",
                description="Create and manage equipment listings for rent",
            ),
            ProfileSection(
                key="incoming_rentals",
                title="Rental Requests",
                endpoint="/rentals",
                description="View and manage rental requests from lessees",
            ),
        ],
    ),
    "LESSEE": (
        "Lessee",
        [
            ProfileSection(
                key="rentals",
                title="My Rental Requests",
                endpoint="/rentals",
                description="Create new requests and track rental statuses",
            ),
            ProfileSection(
                key="catalog",
                title="Available Equipment",
                endpoint="/listings",
                description="Browse equipment available for rent",
            ),
        ],
    ),
}


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"{salt}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, hex_digest = stored_hash.split("$", 1)
    except ValueError:
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return secrets.compare_digest(candidate.hex(), hex_digest)


def get_session_user(request: Request, db: Session) -> User | None:
    user_id = request.session.get("user_id")
    if not user_id:
        return None

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        request.session.clear()
        return None

    return user


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user = get_session_user(request, db)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization is required",
        )
    return user


def require_role(*allowed_roles: str):
    def role_checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions for this action",
            )
        return current_user

    return role_checker


def build_profile_response(user: User) -> ProfileResponse:
    role_label, sections = ROLE_CONFIG.get(user.role, (user.role, []))
    return ProfileResponse(
        id=user.id,
        name=user.name,
        email=user.email,
        role=user.role,
        role_label=role_label,
        sections=sections,
    )


def build_listing_response(listing: Listing, current_user: User | None = None) -> ListingResponse:
    show_rent_button = bool(
        current_user is not None
        and current_user.role == "LESSEE"
        and current_user.id != listing.owner_id
    )
    return ListingResponse(
        id=listing.id,
        photo_url=listing.photo_url,
        title=listing.title,
        category=listing.category,
        price=listing.price,
        description=listing.description,
        owner_id=listing.owner_id,
        owner_name=listing.owner.name if listing.owner else "",
        show_rent_button=show_rent_button,
        rent_button_disabled=True,
    )


def parse_and_validate_price(raw_price: str) -> Decimal:
    cleaned = raw_price.strip().replace(",", ".")
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Price is required and must be greater than 0",
        )
    try:
        parsed = Decimal(cleaned)
    except InvalidOperation:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Price must be a valid number greater than 0",
        )
    if parsed.is_nan() or parsed.is_infinite() or parsed <= 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Price must be greater than 0",
        )
    return parsed.quantize(Decimal("0.01"))


async def save_validated_photo(photo: UploadFile) -> str:
    if not photo or not photo.filename:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Photo is required",
        )

    extension = Path(photo.filename).suffix.lower()
    content_type = (photo.content_type or "").lower()
    if extension not in ALLOWED_EXTENSIONS or content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid photo file format: only JPG and PNG files are allowed",
        )

    content = await photo.read()
    if not content or len(content) > MAX_PHOTO_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid photo file size: file must be up to 5 MB",
        )

    safe_name = f"{secrets.token_hex(16)}{extension}"
    target_path = UPLOAD_DIR / safe_name
    target_path.write_bytes(content)
    return f"/uploads/{safe_name}"


@app.post("/signup", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def signup(payload: SignUpRequest, request: Request, db: Session = Depends(get_db)):
    normalized_email = payload.email.lower().strip()
    existing_user = db.query(User).filter(User.email == normalized_email).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A user with this email already exists",
        )

    new_user = User(
        name=payload.name.strip(),
        email=normalized_email,
        password_hash=hash_password(payload.password),
        role=payload.role,
    )
    db.add(new_user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A user with this email already exists",
        )

    db.refresh(new_user)
    request.session["user_id"] = new_user.id
    return new_user


@app.post("/signin", response_model=UserResponse)
def signin(payload: SignInRequest, request: Request, db: Session = Depends(get_db)):
    normalized_email = payload.email.lower().strip()
    user = db.query(User).filter(User.email == normalized_email).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    request.session["user_id"] = user.id
    return user


@app.post("/signout", status_code=status.HTTP_200_OK)
def signout(request: Request):
    request.session.clear()
    return {"detail": "Signed out successfully"}


@app.get("/user", response_model=ProfileResponse)
def read_user_profile(current_user: User = Depends(get_current_user)):
    return build_profile_response(current_user)


@app.get("/profile")
def open_profile(request: Request, db: Session = Depends(get_db)):
    user = get_session_user(request, db)
    if not user:
        return RedirectResponse(url="/signin", status_code=status.HTTP_302_FOUND)

    accept = request.headers.get("accept", "")
    if "text/html" in accept:
        return RedirectResponse(url="/user", status_code=status.HTTP_307_TEMPORARY_REDIRECT)

    return JSONResponse(content=build_profile_response(user).model_dump())


@app.get("/listings/new")
def open_new_listing(request: Request, db: Session = Depends(get_db)):
    user = get_session_user(request, db)
    if not user:
        return RedirectResponse(url="/signin", status_code=status.HTTP_302_FOUND)
    if user.role != "LESSOR":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only owners can access the listing creation form",
        )
    return {"can_create": True, "user_id": user.id, "role": user.role}


@app.post("/listings", response_model=ListingCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_listing(
    photo: UploadFile = File(...),
    title: str = Form(...),
    category: str = Form(...),
    price: str = Form(...),
    description: str | None = Form(default=None),
    current_user: User = Depends(require_role("LESSOR")),
    db: Session = Depends(get_db),
):
    cleaned_title = title.strip()
    if not cleaned_title:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Title is required",
        )

    cleaned_category = category.strip()
    if not cleaned_category:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Category is required",
        )

    validated_price = parse_and_validate_price(price)
    photo_url = await save_validated_photo(photo)
    cleaned_description = description.strip() if description and description.strip() else None

    listing = Listing(
        photo_url=photo_url,
        title=cleaned_title,
        category=cleaned_category,
        price=validated_price,
        description=cleaned_description,
        owner_id=current_user.id,
    )
    db.add(listing)
    db.commit()
    db.refresh(listing)
    listing = (
        db.query(Listing)
        .options(joinedload(Listing.owner))
        .filter(Listing.id == listing.id)
        .first()
    )
    return ListingCreateResponse(
        message="Listing published successfully",
        redirect_to="/",
        listing=build_listing_response(listing, current_user=current_user),
    )


@app.get("/listings", response_model=list[ListingResponse])
def list_listings(
    request: Request,
    q: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    current_user = get_session_user(request, db)
    query = db.query(Listing).options(joinedload(Listing.owner)).order_by(Listing.id.desc())
    if q and q.strip():
        escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.filter(Listing.title.ilike(f"%{escaped}%", escape="\\"))
    listings = query.all()
    return [build_listing_response(item, current_user=current_user) for item in listings]


@app.get("/listings/{listing_id}", response_model=ListingResponse)
def get_listing(listing_id: int, request: Request, db: Session = Depends(get_db)):
    current_user = get_session_user(request, db)
    listing = (
        db.query(Listing)
        .options(joinedload(Listing.owner))
        .filter(Listing.id == listing_id)
        .first()
    )
    if not listing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Listing not found",
        )
    return build_listing_response(listing, current_user=current_user)