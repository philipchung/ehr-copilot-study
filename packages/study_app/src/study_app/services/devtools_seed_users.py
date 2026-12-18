"""Devtools helpers for seeding users and admin accounts."""

import re
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path

from sqlmodel import Session, delete, select
from study_app.config import Settings
from study_app.db import create_engine_for_settings, create_session_factory
from study_app.models import (
    SessionToken,
    User,
    UserNotificationPreference,
    UserRole,
    UserRoleEligibility,
    UserRoleLink,
)
from study_app.services.devtools_core import SeedUser, create_or_update_user
from study_app.sqltypes import sql_attr


def _demo_password(username: str) -> str:
    return f"{username}-pass"


def _demo_email(username: str) -> str:
    local_part = re.sub(r"[^a-z0-9]+", ".", username.lower()).strip(".")
    return f"demo+{local_part}@example.org"


DEMO_LOGIN_SPECS: tuple[tuple[str, SeedUser], ...] = (
    (
        "admin",
        SeedUser(
            username="admin",
            email=_demo_email("admin"),
            display_name="Demo Admin",
            password=_demo_password("admin"),
            roles=(UserRole.ADMIN,),
            active_secondary_review_pool=False,
        ),
    ),
    (
        "rater_a",
        SeedUser(
            username="rater-a",
            email=_demo_email("rater-a"),
            display_name="Avery Chen",
            password=_demo_password("rater-a"),
            roles=(UserRole.RATER,),
            active_secondary_review_pool=True,
        ),
    ),
    (
        "rater_b",
        SeedUser(
            username="rater-b",
            email=_demo_email("rater-b"),
            display_name="Jordan Patel",
            password=_demo_password("rater-b"),
            roles=(UserRole.RATER,),
            active_secondary_review_pool=True,
        ),
    ),
    (
        "dual",
        SeedUser(
            username="dual",
            email=_demo_email("dual"),
            display_name="Priya Shah",
            password=_demo_password("dual"),
            roles=(UserRole.ADMIN, UserRole.RATER),
            active_secondary_review_pool=True,
        ),
    ),
    (
        "rater_c",
        SeedUser(
            username="rater-c",
            email=_demo_email("rater-c"),
            display_name="Maria Gomez",
            password=_demo_password("rater-c"),
            roles=(UserRole.RATER,),
            active_secondary_review_pool=True,
        ),
    ),
    (
        "rater_d",
        SeedUser(
            username="rater-d",
            email=_demo_email("rater-d"),
            display_name="Daniel Brooks",
            password=_demo_password("rater-d"),
            roles=(UserRole.RATER,),
            active_secondary_review_pool=True,
        ),
    ),
    (
        "rater_e",
        SeedUser(
            username="rater-e",
            email=_demo_email("rater-e"),
            display_name="Lena Ortiz",
            password=_demo_password("rater-e"),
            roles=(UserRole.RATER,),
            active_secondary_review_pool=True,
        ),
    ),
    (
        "rater_f",
        SeedUser(
            username="rater-f",
            email=_demo_email("rater-f"),
            display_name="Marcus Lee",
            password=_demo_password("rater-f"),
            roles=(UserRole.RATER,),
            active_secondary_review_pool=True,
        ),
    ),
    (
        "rater_g",
        SeedUser(
            username="rater-g",
            email=_demo_email("rater-g"),
            display_name="Sonia Wright",
            password=_demo_password("rater-g"),
            roles=(UserRole.RATER,),
            active_secondary_review_pool=True,
        ),
    ),
    (
        "rater_h",
        SeedUser(
            username="rater-h",
            email=_demo_email("rater-h"),
            display_name="Owen Murphy",
            password=_demo_password("rater-h"),
            roles=(UserRole.RATER,),
            active_secondary_review_pool=True,
        ),
    ),
    (
        "rater_i",
        SeedUser(
            username="rater-i",
            email=_demo_email("rater-i"),
            display_name="Camila Rivera",
            password=_demo_password("rater-i"),
            roles=(UserRole.RATER,),
            active_secondary_review_pool=True,
        ),
    ),
    (
        "rater_j",
        SeedUser(
            username="rater-j",
            email=_demo_email("rater-j"),
            display_name="Nikhil Rao",
            password=_demo_password("rater-j"),
            roles=(UserRole.RATER,),
            active_secondary_review_pool=True,
        ),
    ),
)

LEGACY_DEMO_USERNAME_MAP: dict[str, str] = {
    "rater_a": "rater-a",
    "rater_b": "rater-b",
    "rater_c": "rater-c",
    "rater_d": "rater-d",
}

STALE_DEMO_USERNAMES = {"rater-b2"}


def demo_login_credentials() -> tuple[tuple[str, str], ...]:
    return tuple((seed_user.username, seed_user.password) for _key, seed_user in DEMO_LOGIN_SPECS)


def demo_usernames() -> tuple[str, ...]:
    return tuple(seed_user.username for _key, seed_user in DEMO_LOGIN_SPECS)


def _default_display_name(username: str) -> str:
    words = username.replace("-", " ").replace("_", " ").split()
    if not words:
        return username
    return " ".join(word.capitalize() for word in words)


def _coerce_string(
    value: object,
    *,
    field_name: str,
    entry_index: int,
    allow_empty: bool = False,
) -> str:
    if not isinstance(value, str):
        raise ValueError(f"users[{entry_index}].{field_name} must be a string")
    normalized = value.strip()
    if not allow_empty and not normalized:
        raise ValueError(f"users[{entry_index}].{field_name} must not be empty")
    return normalized


def _coerce_roles(value: object, *, entry_index: int) -> tuple[UserRole, ...]:
    if value is None:
        return (UserRole.RATER,)
    if not isinstance(value, Sequence) or isinstance(value, str):
        raise ValueError(f"users[{entry_index}].roles must be a list of role names")
    roles: list[UserRole] = []
    for raw_role in value:
        role_name = _coerce_string(raw_role, field_name="roles[]", entry_index=entry_index)
        try:
            roles.append(UserRole(role_name.lower()))
        except ValueError as exc:
            valid_roles = ", ".join(role.value for role in UserRole)
            raise ValueError(
                f"users[{entry_index}].roles contains invalid role {role_name!r}; "
                f"expected one of: {valid_roles}"
            ) from exc
    if not roles:
        raise ValueError(f"users[{entry_index}].roles must not be empty")
    return tuple(dict.fromkeys(roles))


def load_seed_users_from_file(users_file: Path) -> tuple[SeedUser, ...]:
    with users_file.open("rb") as handle:
        payload = tomllib.load(handle)
    if not isinstance(payload, Mapping):
        raise ValueError("custom users file must contain a top-level TOML table")

    raw_users = payload.get("users")
    if not isinstance(raw_users, list) or not raw_users:
        raise ValueError("custom users file must define at least one [[users]] entry")

    seen_usernames: set[str] = set()
    seed_users: list[SeedUser] = []
    for index, raw_entry in enumerate(raw_users):
        entry_index = index + 1
        if not isinstance(raw_entry, Mapping):
            raise ValueError(f"users[{entry_index}] must be a TOML table")

        username = _coerce_string(
            raw_entry.get("username"), field_name="username", entry_index=entry_index
        )
        username = username.lower()
        email = _coerce_string(raw_entry.get("email"), field_name="email", entry_index=entry_index)
        password = _coerce_string(
            raw_entry.get("password"),
            field_name="password",
            entry_index=entry_index,
        )
        display_name_value = raw_entry.get("display_name")
        if display_name_value is None:
            display_name = _default_display_name(username)
        else:
            display_name = _coerce_string(
                display_name_value,
                field_name="display_name",
                entry_index=entry_index,
            )
        roles = _coerce_roles(raw_entry.get("roles"), entry_index=entry_index)

        raw_secondary_pool = raw_entry.get("active_secondary_review_pool")
        if raw_secondary_pool is None:
            active_secondary_review_pool = UserRole.RATER in roles
        elif isinstance(raw_secondary_pool, bool):
            active_secondary_review_pool = raw_secondary_pool
        else:
            raise ValueError(
                f"users[{entry_index}].active_secondary_review_pool must be true or false"
            )

        raw_force_password_reset = raw_entry.get("force_password_reset")
        if raw_force_password_reset is None:
            force_password_reset = False
        elif isinstance(raw_force_password_reset, bool):
            force_password_reset = raw_force_password_reset
        else:
            raise ValueError(f"users[{entry_index}].force_password_reset must be true or false")

        if username in seen_usernames:
            raise ValueError(f"duplicate username in custom users file: {username}")
        seen_usernames.add(username)
        seed_users.append(
            SeedUser(
                username=username,
                email=email,
                display_name=display_name,
                password=password,
                roles=roles,
                active_secondary_review_pool=active_secondary_review_pool,
                force_password_reset=force_password_reset,
            )
        )

    return tuple(seed_users)


def _remove_legacy_demo_users(session: Session) -> None:
    legacy_users = session.exec(
        select(User).where(sql_attr(User.username).in_(tuple(LEGACY_DEMO_USERNAME_MAP)))
    ).all()
    for user in legacy_users:
        canonical_username = LEGACY_DEMO_USERNAME_MAP[user.username]
        canonical_user = session.exec(
            select(User).where(User.username == canonical_username)
        ).first()
        if canonical_user is None:
            user.username = canonical_username
            session.add(user)
            session.flush()
            continue
        session.exec(delete(SessionToken).where(sql_attr(SessionToken.user_id) == user.id))
        session.exec(delete(UserRoleLink).where(sql_attr(UserRoleLink.user_id) == user.id))
        session.exec(
            delete(UserRoleEligibility).where(sql_attr(UserRoleEligibility.user_id) == user.id)
        )
        session.exec(
            delete(UserNotificationPreference).where(
                sql_attr(UserNotificationPreference.user_id) == user.id
            )
        )
        session.delete(user)
        session.flush()

    stale_demo_users = session.exec(
        select(User).where(sql_attr(User.username).in_(tuple(STALE_DEMO_USERNAMES)))
    ).all()
    for user in stale_demo_users:
        session.exec(delete(SessionToken).where(sql_attr(SessionToken.user_id) == user.id))
        session.exec(delete(UserRoleLink).where(sql_attr(UserRoleLink.user_id) == user.id))
        session.exec(
            delete(UserRoleEligibility).where(sql_attr(UserRoleEligibility.user_id) == user.id)
        )
        session.exec(
            delete(UserNotificationPreference).where(
                sql_attr(UserNotificationPreference.user_id) == user.id
            )
        )
        session.delete(user)
        session.flush()


def create_or_update_admin_user(
    *,
    settings: Settings,
    username: str,
    email: str,
    display_name: str,
    password: str,
) -> User:
    engine = create_engine_for_settings(settings)
    session_factory = create_session_factory(engine)
    with session_factory() as session:
        user = create_or_update_user(
            session,
            settings=settings,
            seed_user=SeedUser(
                username=username,
                email=email,
                display_name=display_name,
                password=password,
                roles=(UserRole.ADMIN,),
                active_secondary_review_pool=False,
            ),
        )
        session.commit()
        session.refresh(user)
        return user


def seed_default_users(session: Session, *, settings: Settings) -> dict[str, User]:
    _remove_legacy_demo_users(session)
    return {
        key: create_or_update_user(session, settings=settings, seed_user=seed_user)
        for key, seed_user in DEMO_LOGIN_SPECS
    }


def seed_demo_users(*, settings: Settings) -> tuple[str, ...]:
    engine = create_engine_for_settings(settings)
    session_factory = create_session_factory(engine)
    with session_factory() as session:
        users = seed_default_users(session, settings=settings)
        session.commit()
        return tuple(user.username for user in users.values())


def seed_users_from_file(*, settings: Settings, users_file: Path) -> tuple[SeedUser, ...]:
    seed_users = load_seed_users_from_file(users_file)
    engine = create_engine_for_settings(settings)
    session_factory = create_session_factory(engine)
    with session_factory() as session:
        for seed_user in seed_users:
            create_or_update_user(session, settings=settings, seed_user=seed_user)
        session.commit()
    return seed_users
