"""
Authentication and security utilities for YunoPuck
JWT tokens + password hashing with bcrypt
"""
from datetime import datetime, timedelta, timezone
from typing import Mapping, Optional
from jose import JWTError, jwt
from passlib.context import CryptContext
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session
import logging
import os
import secrets
from local_env import load_local_env

from database import get_db, User

load_local_env()
logger = logging.getLogger(__name__)

# Example values that appear in this repo's docs and compose files. Anything
# signed with one of these can be forged by anyone who reads the repo.
PLACEHOLDER_SECRETS = {
    "your-secret-key-change-this-in-production",
    "your-secret-key-change-in-production",
    "your-super-secret-key-change-this-in-production",
    "your-jwt-secret-key-here",
    "changeme",
    "secret",
}


def resolve_secret_key(env: Mapping[str, str]) -> str:
    """JWT signing key: JWT_SECRET_KEY, else SECRET_KEY.

    Production refuses to start without a real key. Elsewhere a random key is
    generated per process (logins reset on restart) instead of a public default."""
    for name in ("JWT_SECRET_KEY", "SECRET_KEY"):
        value = (env.get(name) or "").strip()
        if value and value not in PLACEHOLDER_SECRETS:
            return value
    if (env.get("ENVIRONMENT") or "").lower() == "production":
        raise RuntimeError("Set JWT_SECRET_KEY to a random value (not a placeholder) before starting in production")
    logger.warning("JWT_SECRET_KEY not set; using a random per-process key (tokens reset on restart)")
    return secrets.token_urlsafe(48)


# Security configuration
SECRET_KEY = resolve_secret_key(os.environ)
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7  # 7 days

# Password hashing
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# OAuth2 scheme for token extraction
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/auth/login", auto_error=False)


# ============================================================================
# PASSWORD UTILITIES
# ============================================================================

def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plain password against its hash"""
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    """Hash a password for storage"""
    return pwd_context.hash(password)


# ============================================================================
# JWT TOKEN UTILITIES
# ============================================================================

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    """Create a JWT access token"""
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt


def decode_access_token(token: str) -> Optional[dict]:
    """Decode and validate a JWT token"""
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload
    except JWTError:
        return None


# ============================================================================
# USER AUTHENTICATION
# ============================================================================

def authenticate_user(db: Session, username: str, password: str) -> Optional[User]:
    """Authenticate a user by username and password"""
    user = db.query(User).filter(User.username == username).first()
    if not user:
        return None
    if not verify_password(password, user.hashed_password):
        return None
    return user


def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db)
) -> Optional[User]:
    """
    Get the current user from JWT token
    Returns None if not authenticated (for optional auth)
    """
    if not token:
        return None
    
    payload = decode_access_token(token)
    if not payload:
        return None
    
    username: str = payload.get("sub")
    if not username:
        return None
    
    user = db.query(User).filter(User.username == username).first()
    return user


def require_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db)
) -> User:
    """
    Get the current user from JWT token
    Raises 401 if not authenticated (for required auth)
    """
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    payload = decode_access_token(token)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    username: str = payload.get("sub")
    if not username:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    user = db.query(User).filter(User.username == username).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Inactive user"
        )

    return user


def require_admin(user: User = Depends(require_current_user)) -> User:
    """401 if not logged in (via require_current_user), 403 if logged in but not an admin."""
    if not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin only")
    return user


# ============================================================================
# USER CREATION
# ============================================================================

def create_user(db: Session, username: str, email: str, password: str) -> User:
    """Create a new user account"""
    # Check if user already exists
    if db.query(User).filter(User.username == username).first():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username already registered"
        )
    
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered"
        )
    
    # Create new user
    hashed_password = get_password_hash(password)
    user = User(
        username=username,
        email=email,
        hashed_password=hashed_password,
        is_active=True,
        is_premium=False
    )
    
    db.add(user)
    db.commit()
    db.refresh(user)

    return user


def set_admin(db: Session, username: str, is_admin: bool = True) -> User:
    """Grant or revoke admin rights (CLI: python auth.py make-admin <username>)."""
    user = db.query(User).filter(User.username == username).first()
    if not user:
        raise ValueError(f"No user named {username!r}")
    user.is_admin = is_admin
    db.commit()
    return user


if __name__ == "__main__":
    import sys
    from database import SessionLocal, init_db

    if len(sys.argv) == 3 and sys.argv[1] in ("make-admin", "revoke-admin"):
        init_db()
        session = SessionLocal()
        try:
            u = set_admin(session, sys.argv[2], sys.argv[1] == "make-admin")
            print(f"{u.username}: is_admin={u.is_admin}")
        finally:
            session.close()
    else:
        print("Usage: python auth.py make-admin|revoke-admin <username>")
