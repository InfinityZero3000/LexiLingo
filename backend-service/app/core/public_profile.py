"""What one learner may see of another: the one place that decides a name and who is visible."""

import re
from uuid import UUID

from sqlalchemy import and_, or_

from app.models.user import User

PUBLIC = "public"
PRIVATE = "private"


def _from_email(username: str, email: str) -> bool:
    """Google sign-ups once took their username from the address, plus a number when it was taken."""
    local = (email or "").split("@", 1)[0].lower()
    return "@" in username or bool(local) and re.fullmatch(rf"{re.escape(local)}\d*", username.lower()) is not None


def public_username(user: User) -> str:
    username = user.username or ""
    if username and not _from_email(username, user.email or ""):
        return username
    return f"learner_{str(user.id).replace('-', '')[:6]}"


def public_name(user: User) -> str:
    name = (user.display_name or "").strip()
    if name and "@" not in name and name != user.username:
        return name
    return public_username(user)


def visible_to(viewer_id: UUID):
    """Accounts this learner may find or read: active and public, and always their own."""
    return and_(
        User.is_active.is_(True),
        or_(User.profile_visibility == PUBLIC, User.id == viewer_id),
    )
