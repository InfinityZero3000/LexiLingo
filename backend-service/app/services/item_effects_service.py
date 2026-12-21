"""
Item Effects Service

Handles activation and effects of shop items like:
- Streak Freeze: Protects streak for 24 hours
- Double XP: 2x XP multiplier for specified duration
- Hint Pack: Additional hints for lessons
- Heart Refill: Restore lives/hearts
"""

import secrets
from typing import Optional, Dict, Any, Tuple, List
from uuid import UUID
from datetime import datetime, timedelta, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, update
from sqlalchemy.exc import IntegrityError

from app.core.shop_catalog import (
    COSMETIC_ITEM_TYPES,
    GAME_POWERUP_ITEM_TYPES,
    GAME_POWERUPS_BY_GAME,
    ITEM_TYPE_REGISTRY,
)
from app.models.gamification import ChallengeRewardClaim, UserInventory, ShopItem
from app.models.games import GameSession
from app.models.progress import LessonAttempt, Streak
from app.models.user import User
from app.services.shop_item_validation import validate_item
from app.services.lesson_hints import hints_remaining
from app.services.streak_service import ensure_streak_row


class ItemEffectsService:
    """Service for managing item usage and effects."""

    COSMETIC_ITEM_TYPES = COSMETIC_ITEM_TYPES

    # Item type handlers
    ITEM_HANDLERS = {
        'streak_freeze': '_handle_streak_freeze',
        'double_xp': '_handle_double_xp',
        'hint_pack': '_handle_hint_pack',
        'heart_refill': '_handle_heart_refill',
        **{item_type: '_handle_instant_game_powerup' for item_type in GAME_POWERUP_ITEM_TYPES},
    }
    
    def __init__(self, db: AsyncSession):
        self.db = db
        self._lesson_attempt_id: Optional[UUID] = None
    
    async def use_item(
        self, 
        user_id: UUID, 
        inventory_id: UUID,
        game_session_id: Optional[UUID] = None,
        game_item_id: Optional[str] = None,
        lesson_attempt_id: Optional[UUID] = None,
        scramble_slots: list[str | None] | None = None,
        game_use_id: UUID | None = None,
    ) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """
        Use an item from inventory.
        
        Args:
            user_id: User's ID
            inventory_id: Inventory item ID to use
            
        Returns:
            Tuple of (success, message, effects_applied)
        """
        self._lesson_attempt_id = lesson_attempt_id
        # Game completion locks session then user. Keep that order here as
        # well, and always acquire the user before inventory as purchases do.
        session = None
        if game_session_id is not None:
            from app.crud.games import get_game_session_for_update
            session = await get_game_session_for_update(
                self.db, session_id=game_session_id, user_id=user_id
            )
            if session is None or session.user_id != user_id:
                return False, "Game session not found", None
        # It also serialises boost activations. NO KEY UPDATE still lets inserts reference the user.
        await self.db.execute(
            select(User.id).where(User.id == user_id).with_for_update(key_share=True)
        )
        # Get inventory item. Locked: the `quantity <= 0` check and the
        # decrement below are a read-modify-write, so two uses in flight on a
        # quantity of 1 both passed the check and both applied the effect.
        result = await self.db.execute(
            select(UserInventory)
            .where(
                and_(
                    UserInventory.id == inventory_id,
                    UserInventory.user_id == user_id
                )
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        inventory = result.scalar_one_or_none()
        
        if not inventory:
            return False, "Item not found in inventory", None
        
        replay_only = inventory.quantity <= 0
        if replay_only and game_use_id is None and (game_session_id is None or not game_item_id):
            return False, "No items remaining", None
        
        # Get shop item details
        item_result = await self.db.execute(
            select(ShopItem).where(ShopItem.id == inventory.shop_item_id)
        )
        shop_item = item_result.scalar_one_or_none()
        
        if not shop_item:
            return False, "Shop item not found", None

        if game_use_id is not None and (
            game_session_id is None or shop_item.item_type not in GAME_POWERUP_ITEM_TYPES
        ):
            return False, "Expected an in-game power-up", None
        if replay_only and game_use_id is None and shop_item.item_type not in {"reveal_hint", "translate_hint"}:
            return False, "No items remaining", None

        if shop_item.item_type in self.COSMETIC_ITEM_TYPES:
            return False, (
                f"{shop_item.item_type} items are permanent cosmetics. "
                "Equip them from the dedicated inventory endpoint."
            ), None
        
        # Get handler for this item type
        handler_name = self.ITEM_HANDLERS.get(shop_item.item_type)
        if not handler_name:
            return False, f"Unknown item type: {shop_item.item_type}", None
        
        handler = getattr(self, handler_name, None)
        if not handler:
            return False, "Item handler not implemented", None
        
        if scramble_slots is not None and (
            game_session_id is None or shop_item.item_type != "reveal_hint"
        ):
            return False, "Expected a Word Scramble reveal", None

        # Execute the handler
        if session is not None and shop_item.item_type in GAME_POWERUP_ITEM_TYPES:
            success, message, effects = self._handle_session_game_powerup(
                shop_item=shop_item,
                session=session,
                game_item_id=game_item_id,
                scramble_slots=scramble_slots,
                replay_only=replay_only,
                game_use_id=game_use_id,
                inventory_id=inventory_id,
            )
            # A retry can recover an effect already paid for in this session.
            if success and effects and effects.get("replayed") is True:
                return success, message, effects
        else:
            success, message, effects = await handler(
                user_id=user_id,
                inventory=inventory,
                shop_item=shop_item,
            )
        
        if success:
            # Decrement quantity
            inventory.quantity -= 1
            
            # Mark activation if applicable
            # The handler's duration, which has its default filled in.
            if effects and effects.get('duration_hours'):
                duration = effects['duration_hours']
                inventory.is_active = True
                inventory.activated_at = datetime.now(timezone.utc)
                inventory.expires_at = datetime.now(timezone.utc) + timedelta(hours=duration)
            
            await self.db.commit()
        
        return success, message, effects
    
    async def _handle_streak_freeze(
        self,
        user_id: UUID,
        inventory: UserInventory,
        shop_item: ShopItem,
    ) -> Tuple[bool, str, Optional[Dict]]:
        """Handle streak freeze item usage."""
        # Get user's streak
        result = await self.db.execute(
            select(Streak)
            .where(Streak.user_id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        streak = result.scalar_one_or_none()
        
        if not streak:
            await ensure_streak_row(self.db, user_id)
            result = await self.db.execute(
                select(Streak).where(Streak.user_id == user_id).with_for_update()
            )
            streak = result.scalar_one()
        
        quantity = max(1, int((shop_item.effects or {}).get("quantity", 1)))
        streak.freeze_count += quantity
        
        return True, f"Streak freeze added! You now have {streak.freeze_count} freezes.", {
            "freeze_count": streak.freeze_count,
            "effect": "streak_protection"
        }
    
    async def _handle_double_xp(
        self,
        user_id: UUID,
        inventory: UserInventory,
        shop_item: ShopItem,
    ) -> Tuple[bool, str, Optional[Dict]]:
        """Handle double XP boost activation."""
        # Only the highest multiplier applies, so a second boost would burn unused.
        if await self.get_xp_multiplier(user_id) > 1.0:
            return False, "An XP boost is already active", None
        effects = shop_item.effects or {}
        duration = effects.get('duration_hours', 1)
        multiplier = effects.get('multiplier', 2)
        
        expires_at = datetime.now(timezone.utc) + timedelta(hours=duration)
        
        return True, f"Double XP activated! {multiplier}x XP for {duration} hour(s)", {
            "multiplier": multiplier,
            "duration_hours": duration,
            "expires_at": expires_at.isoformat(),
            "effect": "xp_boost"
        }
    
    async def _handle_hint_pack(
        self,
        user_id: UUID,
        inventory: UserInventory,
        shop_item: ShopItem,
    ) -> Tuple[bool, str, Optional[Dict]]:
        """Add purchased hints to the user's unfinished lesson attempt."""
        effects = shop_item.effects or {}
        hint_count = max(1, int(effects.get('quantity', 5)))
        attempt = await self._get_active_lesson_attempt(user_id)
        if not attempt:
            return False, "Start a lesson before using a hint pack", None

        attempt.bonus_hints = (attempt.bonus_hints or 0) + hint_count
        hints_used = attempt.hints_used or 0
        return True, f"Added {hint_count} hints to your active lesson!", {
            "hints_added": hint_count,
            "hints_remaining": hints_remaining(attempt.bonus_hints, hints_used),
            "effect": "hints"
        }
    
    async def _handle_heart_refill(
        self,
        user_id: UUID,
        inventory: UserInventory,
        shop_item: ShopItem,
    ) -> Tuple[bool, str, Optional[Dict]]:
        """Restore hearts on the user's unfinished lesson attempt."""
        attempt = await self._get_active_lesson_attempt(user_id)
        if not attempt:
            return False, "Start a lesson before using a heart refill", None

        max_hearts = max(1, int((shop_item.effects or {}).get("hearts", 3)))
        # A second tap, or a resend, must not burn another refill.
        if attempt.lives_remaining >= max_hearts:
            return False, "Hearts are already full", None
        attempt.lives_remaining = max_hearts
        return True, "Hearts refilled to maximum!", {
            "hearts_restored": max_hearts,
            "effect": "hearts"
        }

    async def _get_active_lesson_attempt(
        self,
        user_id: UUID,
    ) -> Optional[LessonAttempt]:
        query = select(LessonAttempt).where(
            LessonAttempt.user_id == user_id,
            LessonAttempt.finished_at.is_(None),
        )
        if self._lesson_attempt_id is not None:
            query = query.where(LessonAttempt.id == self._lesson_attempt_id)
        result = await self.db.execute(
            query.order_by(LessonAttempt.started_at.desc()).limit(1).with_for_update()
        )
        return result.scalars().first()
    
    async def _handle_instant_game_powerup(
        self,
        user_id: UUID,
        inventory: UserInventory,
        shop_item: ShopItem,
    ) -> Tuple[bool, str, Optional[Dict]]:
        """Handle one-shot in-game power-ups (time freeze, skip, reveal, shield, etc.).

        Older clients that provide no session ID receive only the local effect.
        """
        return True, f"{shop_item.name} ready!", {
            **(shop_item.effects or {}),
            "item_type": shop_item.item_type,
        }
    
    def _handle_session_game_powerup(
        self,
        shop_item: ShopItem,
        session: GameSession,
        game_item_id: Optional[str] = None,
        scramble_slots: list[str | None] | None = None,
        replay_only: bool = False,
        game_use_id: UUID | None = None,
        inventory_id: UUID | None = None,
    ) -> Tuple[bool, str, Optional[Dict]]:
        """Validate and apply a power-up in the inventory-consumption transaction."""
        from app.crud.games import GAME_SESSION_TTL_SECONDS
        from app.services import game_play_service as game_play

        if session.completed_at is not None or session.xp_awarded:
            return False, "Game session is already completed", None
        item_type = shop_item.item_type
        if item_type not in GAME_POWERUPS_BY_GAME.get(session.game_type, ()):
            return False, "This power-up is unavailable for this game", None
        started_at = session.started_at or session.created_at
        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=timezone.utc)
        elapsed = datetime.now(timezone.utc) - started_at
        if int(elapsed.total_seconds()) > GAME_SESSION_TTL_SECONDS:
            return False, "Game session has expired", None

        data = dict(session.session_data or {})
        # A retried HTTP request must return the original effect even if it
        # used the final copy or resolved the last question in the meantime.
        receipts = data.get("powerup_receipts", {})
        request = [str(inventory_id), game_item_id, scramble_slots]
        if game_use_id is not None:
            receipt = receipts.get(str(game_use_id))
            if receipt is not None:
                if request != receipt["request"]:
                    return False, "Power-up request changed", None
                return True, "Already applied", {**receipt["effect"], "replayed": True}
            if data.get("protocol") != game_play.PROTOCOL:
                return False, "Start a new game session", None

        # Validate the configured amount before debit. Historic catalog
        # entries may also carry unrelated presentation metadata.
        params = ITEM_TYPE_REGISTRY[item_type].params
        catalog = shop_item.effects or {}
        effects = {k: catalog[k] for k in params if k in catalog}
        if validate_item(item_type, effects):
            return False, "Invalid power-up settings", None
        for key, spec in params.items():
            if spec.kind == "int" and key in effects:
                effects[key] = int(effects[key])
        effects["item_type"] = item_type

        current = data.get("protocol") == game_play.PROTOCOL
        try:
            if current:
                game_play.validate_powerup_target(session.game_type, data, game_item_id, item_type)
            if item_type == "lucky_clover":
                if "active_clover" in data:
                    raise game_play.PlayError("A clover is already active")
                rescue = secrets.SystemRandom().random() < float(effects.get("chance", 0.3))
                if current:
                    data["active_clover"] = rescue
                else:
                    data["lucky_clovers"] = [*data.get("lucky_clovers", []), rescue]
                effects["rescue"] = rescue
            elif item_type == "skip_token":
                if current:
                    data, effects["skip_result"] = game_play.give_up(data, game_item_id)
                    data["skipped_items"] = [*data.get("skipped_items", []), game_item_id]
                else:
                    data["skip_tokens"] = data.get("skip_tokens", 0) + 1
                    if catalog.get("skip") is True:  # Legacy response flag.
                        effects["skip"] = True
            elif item_type == "score_multiplier":
                multiplier = effects.get("multiplier", 2)
                if multiplier <= data.get("score_multiplier", 1):
                    raise game_play.PlayError("A score multiplier is already active")
                data["score_multiplier"] = multiplier
                effects["multiplier"] = multiplier
            else:
                data, extra = game_play.apply_powerup(
                    session.game_type, data, item_type, game_item_id,
                    secrets.SystemRandom(), effects, scramble_slots=scramble_slots,
                )
                if extra.get("replayed") is True:
                    return True, f"{shop_item.name} restored!", {**effects, **extra}
                effects.update(extra)
        except game_play.PlayError as exc:
            return False, str(exc), None

        if replay_only:
            return False, "No items remaining", None
        if game_use_id is not None:
            data["powerup_receipts"] = {
                **receipts, str(game_use_id): {"request": request, "effect": effects},
            }
        session.session_data = data
        return True, f"{shop_item.name} ready!", effects

    async def get_active_boosts(self, user_id: UUID) -> List[Dict[str, Any]]:
        """
        Get all currently active boosts for a user.
        
        Returns list of active boosts with their effects and expiration times.
        """
        now = datetime.now(timezone.utc)
        
        result = await self.db.execute(
            select(UserInventory, ShopItem)
            .join(ShopItem, UserInventory.shop_item_id == ShopItem.id)
            .where(
                and_(
                    UserInventory.user_id == user_id,
                    UserInventory.is_active.is_(True),
                    UserInventory.expires_at > now
                )
            )
        )
        
        active_boosts = []
        for inventory, shop_item in result:
            remaining_seconds = (inventory.expires_at - now).total_seconds()
            
            active_boosts.append({
                "item_id": str(shop_item.id),
                "item_name": shop_item.name,
                "item_type": shop_item.item_type,
                "effects": shop_item.effects,
                "activated_at": inventory.activated_at.isoformat() if inventory.activated_at else None,
                "expires_at": inventory.expires_at.isoformat() if inventory.expires_at else None,
                "remaining_seconds": max(0, int(remaining_seconds)),
            })
        
        return active_boosts
    
    async def get_xp_multiplier(self, user_id: UUID) -> float:
        """
        Calculate current XP multiplier for a user.
        
        Checks for active double_xp boosts and returns the multiplier.
        Default is 1.0 (no boost).
        """
        now = datetime.now(timezone.utc)
        result = await self.db.execute(
            select(ShopItem.effects)
            .join(UserInventory, UserInventory.shop_item_id == ShopItem.id)
            .where(
                UserInventory.user_id == user_id,
                UserInventory.is_active.is_(True),
                UserInventory.expires_at > now,
                ShopItem.item_type == "double_xp",
            )
        )
        multiplier = 1.0
        for effects in result.scalars():
            multiplier = max(multiplier, (effects or {}).get("multiplier", 2.0))

        return multiplier
    
    async def cleanup_expired_boosts(self, user_id: UUID) -> int:
        """
        Deactivate expired boosts for a user.
        
        Returns number of boosts deactivated.
        """
        now = datetime.now(timezone.utc)
        
        result = await self.db.execute(
            update(UserInventory)
            .where(
                and_(
                    UserInventory.user_id == user_id,
                    UserInventory.is_active.is_(True),
                    UserInventory.expires_at <= now
                )
            )
            .values(is_active=False)
        )
        
        await self.db.commit()
        return result.rowcount


class DailyChallengeService:
    """Service for managing daily challenge rewards."""
    
    def __init__(self, db: AsyncSession):
        self.db = db
    
    async def claim_challenge_reward(
        self,
        user_id: UUID,
        challenge_id: str,
        xp_reward: int,
        gems_reward: int = 0
    ) -> Tuple[bool, str, Dict[str, Any]]:
        """
        Claim reward for completing a daily challenge.
        
        Checks if already claimed today and awards XP/gems if not.
        """
        from app.crud.gamification import WalletCRUD
        
        from app.models.user import User
        from app.services.xp_service import lock_reward_user, record_xp_reward, invalidate_reward_caches
        user = await self.db.get(User, user_id)
        if user is None:
            return False, "User not found", {}
        user = await lock_reward_user(self.db, user)

        today = datetime.now(timezone.utc).date()
        claim_date = datetime.combine(
            today,
            datetime.min.time(),
            tzinfo=timezone.utc,
        )

        existing_claim = await self.db.execute(
            select(ChallengeRewardClaim).where(
                and_(
                    ChallengeRewardClaim.user_id == user_id,
                    ChallengeRewardClaim.challenge_id == challenge_id,
                    ChallengeRewardClaim.claim_date == claim_date,
                )
            )
        )
        if existing_claim.scalar_one_or_none():
            return False, "Reward already claimed today", {
                "challenge_id": challenge_id,
                "already_claimed": True,
            }

        if xp_reward > 0:
            await record_xp_reward(
                db=self.db, user=user, source="daily_challenge",
                source_id=f"{challenge_id}:{today.isoformat()}", amount=xp_reward,
                source_detail=challenge_id,
            )

        # Award gems if applicable
        if gems_reward > 0:
            await WalletCRUD.add_gems(
                self.db,
                user_id,
                gems_reward,
                source="daily_challenge",
                description=f"Challenge reward: {challenge_id}",
                commit=False,
            )

        self.db.add(ChallengeRewardClaim(
            user_id=user_id,
            challenge_id=challenge_id,
            claim_date=claim_date,
            xp_reward=xp_reward,
            gems_reward=gems_reward,
        ))

        try:
            await self.db.commit()
        except IntegrityError:
            await self.db.rollback()
            return False, "Reward already claimed today", {
                "challenge_id": challenge_id,
                "already_claimed": True,
            }
        
        await invalidate_reward_caches(user_id)
        return True, f"Claimed! +{xp_reward} XP" + (f" +{gems_reward} gems" if gems_reward else ""), {
            "xp_earned": xp_reward,
            "gems_earned": gems_reward,
            "challenge_id": challenge_id,
            "claimed_at": datetime.now(timezone.utc).isoformat()
        }
