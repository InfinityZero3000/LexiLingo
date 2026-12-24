"""Which accounts are real people, shared by analytics and outbound mail."""

from sqlalchemy import Select, and_, select
from sqlalchemy.orm import aliased

from app.models.rbac import Role
from app.models.user import User

SEED_EMAIL_DOMAINS = ("lexilingo.test", "lexilingo.dev")
TEST_ROLE_SLUG = "test"


def real_user_clause():
    return and_(*(~User.email.ilike(f"%@{d}") for d in SEED_EMAIL_DOMAINS))


def role_test_account_ids() -> Select:
    u = aliased(User)
    return select(u.id).join(Role, u.role_id == Role.id).where(Role.slug == TEST_ROLE_SLUG)


def analytics_user_clause():
    """Real people only: no seed email and no `test`-role account. The one filter every metric uses."""
    return and_(real_user_clause(), User.id.not_in(role_test_account_ids()))
