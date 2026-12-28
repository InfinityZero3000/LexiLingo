"""What Lexi knows about the learner before a turn: recap, learner card, suggested practice."""

import asyncio
import logging
from typing import (
    Any,
    Dict,
    List,
    NamedTuple,
    Optional,
    Tuple,
)

from motor.motor_asyncio import AsyncIOMotorDatabase

from api.services.lexi_chat_schemas import LexiCourseSuggestion, LexiSuggestedPractice

logger = logging.getLogger(__name__)

async def _build_session_recap(
    db: AsyncIOMotorDatabase,
    user_id: str,
    current_session_id: str,
) -> Optional[str]:
    """A short reminder of what the learner was talking about last time,
    fed into the system prompt so Lexi can open a fresh session like it
    remembers them — mirrors what a human tutor would naturally do.

    Only meaningful on a genuinely fresh conversation (empty history), so
    callers should skip this for any session that already has turns.
    """
    try:
        last_session = await db["lexi_sessions"].find_one(
            {
                "user_id": user_id,
                "session_id": {"$ne": current_session_id},
                "message_count": {"$gt": 0},
            },
            sort=[("updated_at", -1)],
        )
        if not last_session:
            return None

        last_user_message = await db["lexi_messages"].find_one(
            {"session_id": last_session["session_id"], "role": "user"},
            sort=[("timestamp", -1)],
        )
        if not last_user_message:
            return None

        content = str(last_user_message.get("content") or "").strip()
        if not content:
            return None
        return content[:150]
    except Exception as exc:
        # warning, not debug: this is a purely optional enhancement, but a
        # silent debug-level swallow here would hide a real bug (wrong
        # field name, schema drift) with zero production visibility.
        logger.warning("[lexi_chat] session recap lookup failed: %s", exc)
        return None


def concept_labels(concept_ids: List[str]) -> Dict[str, str]:
    """Concept id -> KG title; many ids (hashed slugs) cannot be turned into a label client-side."""
    if not concept_ids:
        return {}
    try:
        from api.services.kg_service_v3 import get_kg_service

        known = get_kg_service().get_concepts()
    except Exception:
        return {}
    labels: Dict[str, str] = {}
    for cid in concept_ids:
        title = (known.get(cid) or {}).get("title")
        if isinstance(title, str) and title.strip():
            labels[cid] = title.strip()
    return labels


def _build_suggested_practice(
    weak_concepts: List[str],
    has_correction: bool,
) -> Optional[LexiSuggestedPractice]:
    """One-tap practice follow-up tied to the concept behind *this turn's*
    mistake — not a generic "you're weak at X" scan (a generic scan has no
    idea what the learner just got wrong). Only offered when there actually
    was a correction this turn, so a clean sentence doesn't get nagged.
    """
    if not has_correction or not weak_concepts:
        return None
    try:
        from api.services.kg_service_v3 import get_kg_service

        concept_id = str(weak_concepts[0])
        meta = get_kg_service().get_concepts().get(concept_id, {})
        title = str(meta.get("title") or concept_id)
        return LexiSuggestedPractice(
            concept_id=concept_id,
            concept_title=title,
            prompt=f'Quiz me with one short question on "{title}". Don\'t give the answer until I reply.',
        )
    except Exception as exc:
        # warning, not debug: same reasoning as _build_session_recap above —
        # this must stay visible in production logs, not silently vanish.
        logger.warning("[lexi_chat] suggested_practice lookup failed: %s", exc)
        return None


_CARD_UNAVAILABLE_FACTS = (
    "The learner asked about their own profile or the app's courses, but their "
    "data could not be loaded right now. Say that in one short sentence and "
    "suggest the Courses tab or trying again in a moment. Never claim the app "
    "has no courses.\n"
)


# A turn that did not ask about the learner never waits longer than this for
# the card; the fetch carries on and fills the cache for the next turn.
_PROFILE_WAIT_SECONDS = 0.6


class _CardContext(NamedTuple):
    facts: str = ""
    courses: Tuple[Any, ...] = ()
    # Merged into learner_profile: level, goal, interest, profile_brief.
    profile: Dict[str, str] = {}
    # False when the card did not arrive in time: this turn's prompt lacks part of the profile.
    resolved: bool = False


async def _resolve_learner_card(user_id: str, user_text: str) -> _CardContext:
    """What the database says about this learner, for this turn.

    Two layers from one cached card:
      - every turn: a short profile (level, goal, interest, first name, what
        they are studying, weakest skill) so ordinary replies are personal;
      - only when the message asks about the learner or courses: the full fact
        block and real course rows.

    Never raises. Both callers run this as a task alongside orchestrator
    warmup, so an exception here would either derail an otherwise fine turn
    into the degraded retry path or be left unretrieved on a timeout — losing
    the learner's name is not worth either.
    """
    from api.services.learner_card import (
        course_suggestions,
        detect_learner_intents,
        get_learner_card,
        profile_defaults,
        render_card_facts,
        render_profile_brief,
    )
    from api.utils.languages import iso_to_language_name

    try:
        intents = detect_learner_intents(user_text)
        # A recall question is answered from memory and history, which the card does not hold.
        data_intents = intents - {"recall"}
        # Course availability and enrollment can change between chat turns.
        fetch = asyncio.ensure_future(
            get_learner_card(user_id, refresh=True) if "course" in intents else get_learner_card(user_id)
        )
        try:
            card = await asyncio.wait_for(
                asyncio.shield(fetch), timeout=None if data_intents else _PROFILE_WAIT_SECONDS
            )
        except asyncio.TimeoutError:
            card = None
        # INFO, not debug: this is how you tell from production logs whether
        # the feature is reaching learners at all, or silently degrading
        # because the internal channel is misconfigured.
        logger.info(
            "[lexi_chat] learner card intents=%s resolved=%s",
            sorted(intents),
            bool(card),
        )
        if not card:
            # Silence here made the tutor improvise "I don't have a list of
            # courses" as if the app had none.
            return _CardContext(
                facts=_CARD_UNAVAILABLE_FACTS if data_intents else render_card_facts({}, intents)
            )

        profile = dict(profile_defaults(card))
        brief = render_profile_brief(
            card, iso_to_language_name(str(card.get("native_language") or ""))
        )
        if brief:
            profile["profile_brief"] = brief
        return _CardContext(
            facts=render_card_facts(card, intents) if intents else "",
            courses=tuple(
                LexiCourseSuggestion(**item)
                for item in course_suggestions(card, intents)
            ),
            profile=profile,
            resolved=True,
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning("[lexi_chat] learner card unavailable (non-fatal): %s", exc)
        return _CardContext()
