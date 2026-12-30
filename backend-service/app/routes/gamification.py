"""
Gamification API Routes
Phase 4: Endpoints for Achievements, Leaderboards, Shop, and Social Features
"""

from typing import Optional, List
from uuid import UUID
from datetime import datetime, timedelta, timezone
from math import radians, sin, cos, sqrt, atan2
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.xp_service import invalidate_reward_caches
from app.services.shop_item_validation import registry_payload
from app.core.database import get_db
from app.core.dependencies import get_current_user, get_current_user_optional, get_current_verified_user
from app.core.cache import (
    build_cache_key,
    compute_cache_version,
    delete_cached,
    get_cached,
    set_cached,
)
from app.core.public_profile import public_name, public_username
from app.models.user import User
from app.models.gamification import LeaderboardEntry, ShopItem, UserInventory
from app.models.reward_grant import UserRewardGrant
from app.crud.gamification import (
    AchievementCRUD, WalletCRUD, LeaderboardCRUD, ShopCRUD, SocialCRUD
)
from app.schemas.gamification import (
    AchievementResponse, UserAchievementResponse,
    WalletResponse, WalletTransactionResponse,
    LastWeekResult, LeaderboardResponse, LeaderboardUserEntry, UserLeagueStatusResponse,
    BundleContent, ShopItemResponse, PurchaseRequest, PurchaseResponse,
    EquipAvatarRequest, EquipAvatarResponse,
    InventoryResponse, UserInventoryItemResponse, UseItemRequest, UseItemResponse,
    FollowResponse, PublicProfileResponse, UserSocialProfile, FollowersListResponse,
    ActivityFeedResponse, ActivityFeedItem, FriendSuggestionsResponse,
    LocationUpdateRequest, LocationUpdateResponse, NearbyUsersResponse,
    StarterRewardResponse,
)
from app.routes.challenges import DAILY_CHALLENGE_TEMPLATES
from app.schemas.response import ApiResponse
from app.core.shop_catalog import BUNDLE_PACKS
from app.services.rank_service import heal_stored_rank, rank_for_user, rank_proficiency_level
from app.services.starter_reward_service import StarterRewardService
from app.services import level_rewards as level_rewards_service
from app.services.request_facts import release_after_read
from app.services.social_profiles import public_profile, social_cards, visible_user
from app.services.wallet_subjects import wallet_subjects

router = APIRouter(prefix="/gamification", tags=["Gamification"])


SOCIAL_LOCATION_TTL_SECONDS = 6 * 60 * 60
REWARD_PLACES = 10


def _social_location_key(user_id: UUID) -> str:
    return build_cache_key("social_location", user_id=str(user_id))


def _round_coarse(value: float) -> float:
    # 2 decimals ~= 1.1km. This keeps nearby useful while protecting privacy.
    return round(value, 2)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    earth_radius_km = 6371.0
    d_lat = radians(lat2 - lat1)
    d_lon = radians(lon2 - lon1)
    a = (
        sin(d_lat / 2) ** 2
        + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lon / 2) ** 2
    )
    c = 2 * atan2(sqrt(a), sqrt(1 - a))
    return earth_radius_km * c


# ============================================================================
# Achievements Endpoints
# ============================================================================

@router.get("/achievements", response_model=ApiResponse[List[AchievementResponse]])
async def get_all_achievements(
    response: Response,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: Optional[User] = Depends(get_current_user_optional)
):
    """
    Get all available achievements.

    Returns all achievement definitions. If authenticated, includes
    unlock status for the current user.

    Hidden achievements stay secret until the current user unlocks them.
    """
    achievements = await AchievementCRUD.get_all_achievements(db)

    unlocked_ids: set = set()
    if current_user is not None:
        unlocked_ids = await AchievementCRUD.get_unlocked_achievement_ids(
            db, current_user.id
        )

    response_data = []
    for achievement in achievements:
        if achievement.is_hidden and achievement.id not in unlocked_ids:
            continue
        response_data.append(AchievementResponse.model_validate(achievement))

    response.headers["X-Cache-Version"] = compute_cache_version(response_data)
    response.headers["X-Cache-Source"] = "origin"
    
    return ApiResponse(
        success=True,
        message="Achievements retrieved successfully",
        data=response_data
    )


@router.get("/achievements/me", response_model=ApiResponse[List[UserAchievementResponse]])
async def get_my_achievements(
    response: Response,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """Current user's unlocked achievements.

    Not cached: one small per-user join, and every unlock path (lessons, games,
    vocabulary, streaks, challenges) would otherwise have to invalidate it.
    The ones that did not made a newly earned badge missing for 30 s.
    """
    user_achievements = await AchievementCRUD.get_user_achievements_with_details(db, current_user.id)
    
    response_data = []
    for ua, achievement in user_achievements:
        response_data.append({
            "id": ua.id,
            "achievement": AchievementResponse.model_validate(achievement).model_dump(mode="json"),
            "unlocked_at": ua.unlocked_at.isoformat() if ua.unlocked_at else None,
            "progress": ua.progress,
            "is_showcased": ua.is_showcased
        })
    
    response.headers["X-Cache-Version"] = compute_cache_version(response_data)
    return ApiResponse(
        success=True,
        message=f"Retrieved {len(response_data)} achievements",
        data=response_data
    )


@router.get("/achievements/recent", response_model=ApiResponse[List[UserAchievementResponse]])
async def get_recent_achievements(
    limit: int = Query(4, ge=1, le=10, description="Number of recent badges to return"),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Get user's most recently earned achievements.
    
    Following agent-skills/language-learning-patterns:
    - gamification-achievement-badges: Display recent badges for engagement (25-40% boost)
    
    Returns badges sorted by unlocked_at DESC, limited to specified count.
    Used for profile page "Recent Badges" section.
    """
    user_achievements = await AchievementCRUD.get_user_achievements_with_details(
        db, current_user.id, 
        order_by_recent=True, 
        limit=limit
    )
    
    response_data = []
    for ua, achievement in user_achievements:
        response_data.append({
            "id": ua.id,
            "achievement": AchievementResponse.model_validate(achievement),
            "unlocked_at": ua.unlocked_at,
            "progress": ua.progress,
            "is_showcased": ua.is_showcased
        })
    
    return ApiResponse(
        success=True,
        message=f"Retrieved {len(response_data)} recent badges",
        data=response_data
    )


@router.post("/achievements/check", response_model=ApiResponse[List[dict]])
async def check_all_achievements(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Force check all achievements for current user.
    
    Evaluates all achievement conditions and unlocks any that are met.
    Useful for catching up on achievements that might have been missed.
    
    Returns list of newly unlocked achievements.
    """
    from app.services import AchievementCheckerService
    
    checker = AchievementCheckerService(db)
    unlocked = await checker.check_all(current_user.id)
    if unlocked:
        await db.commit()
        await invalidate_reward_caches(current_user.id)

    response_data = [
        {
            "id": str(a.id),
            "slug": a.slug,
            "name": a.name,
            "description": a.description,
            "badge_icon": a.badge_icon,
            "badge_color": a.badge_color,
            "category": a.category,
            "rarity": a.rarity,
            "xp_reward": a.xp_reward,
            "gems_reward": a.gems_reward,
        }
        for a in unlocked
    ]

    return ApiResponse(
        success=True,
        message=f"Checked all achievements. Unlocked {len(response_data)} new badges!",
        data=response_data
    )


# ============================================================================
# Wallet Endpoints
# ============================================================================

@router.get(
    "/rewards/starter/pending",
    response_model=ApiResponse[Optional[StarterRewardResponse]],
)
async def get_pending_starter_reward(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    grant = await StarterRewardService.get_pending(db, current_user.id)
    if not grant:
        return ApiResponse(
            success=True,
            message="No pending starter reward",
            data=None,
        )

    wallet = await WalletCRUD.get_or_create_wallet(db, current_user.id)
    return ApiResponse(
        success=True,
        message="Pending starter reward retrieved",
        data=StarterRewardResponse(
            reward_key=grant.reward_key,
            gems_awarded=grant.gems_awarded,
            current_balance=wallet.gems,
            title="Welcome gift",
            body=f"{grant.gems_awarded} Gems have been added to your wallet.",
        ),
    )


@router.post(
    "/rewards/starter/seen",
    response_model=ApiResponse[bool],
)
async def mark_starter_reward_seen(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    grant = await StarterRewardService.mark_seen(db, current_user.id)
    return ApiResponse(
        success=True,
        message="Starter reward acknowledged",
        data=grant is not None,
    )

@router.get("/level-rewards", response_model=ApiResponse[dict])
async def get_level_rewards(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """Milestone levels, the gems each pays and whether it can be claimed."""
    data = await level_rewards_service.level_rewards_overview(db, current_user)
    return ApiResponse(success=True, message="Level rewards retrieved", data=data)


@router.post("/level-rewards/{level}/claim", response_model=ApiResponse[dict])
async def claim_level_reward(
    level: int,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """Claim one milestone once; a repeat pays nothing."""
    data = await level_rewards_service.claim_level_reward(db, current_user, level)
    return ApiResponse(success=True, message="Level reward processed", data=data)


@router.get("/wallet", response_model=ApiResponse[WalletResponse])
async def get_my_wallet(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Get current user's wallet balance.
    
    Returns gem balance and totals.
    """
    wallet = await WalletCRUD.get_or_create_wallet(db, current_user.id)
    wallet_data = WalletResponse.model_validate(wallet).model_dump(mode="json")
    await release_after_read(db)
    
    return ApiResponse(
        success=True,
        message="Wallet retrieved successfully",
        data=wallet_data
    )


@router.get("/wallet/history", response_model=ApiResponse[List[WalletTransactionResponse]])
async def get_wallet_history(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Get wallet transaction history, newest first, one page at a time.

    Rows older than a year are pruned (``wallet_retention_service``); the
    balance and lifetime totals live on the wallet and are unaffected.
    """
    transactions = await WalletCRUD.get_transactions(
        db, current_user.id, limit, offset
    )
    
    subjects = await wallet_subjects(
        db, transactions, {t["title"]: t["id"] for t in DAILY_CHALLENGE_TEMPLATES}
    )
    response_data = []
    for t in transactions:
        row = WalletTransactionResponse.model_validate(t)
        row.subject_key, row.subject_effects = subjects.get(t.id, (None, None))
        response_data.append(row)
    
    return ApiResponse(
        success=True,
        message=f"Retrieved {len(response_data)} transactions",
        data=response_data
    )


# ============================================================================
# Leaderboard Endpoints
# ============================================================================

def _board_payload(
    rows: list, *, league: str, scope: str, cohort: Optional[int],
    week_start: datetime, week_end: datetime,
) -> dict:
    ranks = LeaderboardCRUD.rank_scores([entry.xp_earned or 0 for entry, _ in rows])
    return LeaderboardResponse(
        league=league,
        week_start=week_start,
        week_end=week_end,
        entries=[
            LeaderboardUserEntry(
                rank=rank,
                user_id=user.id,
                username=public_username(user),
                display_name=public_name(user),
                avatar_url=user.avatar_url,
                # The tier the row competes in, not one reached since.
                user_rank=entry.league,
                xp_earned=entry.xp_earned or 0,
                lessons_completed=entry.lessons_completed or 0,
            )
            for rank, (entry, user) in zip(ranks, rows)
        ],
        total_participants=len(rows),
        scope=scope,
        cohort=cohort,
        reward_places=REWARD_PLACES,
    ).model_dump(mode="json")


def _shows_current_xp(board: dict, own: LeaderboardEntry) -> bool:
    """A learner who just earned XP sees it at once; other people's rows may be 30 s old."""
    shown = next((e["xp_earned"] for e in board["entries"] if e["user_id"] == str(own.user_id)), 0)
    return shown == (own.xp_earned or 0)


@router.get("/leaderboard", response_model=ApiResponse[LeaderboardResponse])
async def get_leaderboard(
    response: Response,
    league: str = Query("bronze", description="Rank: bronze, silver, gold, platinum, sapphire, ruby, amethyst, master"),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """This week's board for a tier.

    The tier the viewer competes in shows their cohort (at most 30 people, the
    top 10 win gems when the week settles). Any other tier shows its best weeks.
    Nobody appears before earning XP this week.
    """
    normalized_league = league.lower().strip()
    week_start, week_end = LeaderboardCRUD.get_current_week_range()
    own = await LeaderboardCRUD.get_entry(db, current_user.id, week_start)
    in_cohort = own is not None and own.league == normalized_league
    scope, cohort = ("cohort", own.cohort) if in_cohort else ("tier", None)

    cache_key = build_cache_key(
        "leaderboard",
        week=week_start.date().isoformat(),
        league=normalized_league,
        cohort=cohort if in_cohort else "tier",
    )
    cached = await get_cached(cache_key)
    if (
        isinstance(cached, dict)
        and cached.get("league") == normalized_league
        and (not in_cohort or _shows_current_xp(cached, own))
    ):
        data = cached
        response.headers["X-Cache-Source"] = "redis"
    else:
        rows = (
            await LeaderboardCRUD.cohort_board(db, week_start, normalized_league, cohort)
            if in_cohort
            else await LeaderboardCRUD.tier_board(db, week_start, normalized_league)
        )
        data = _board_payload(
            rows, league=normalized_league, scope=scope, cohort=cohort,
            week_start=week_start, week_end=week_end,
        )
        await set_cached(cache_key, data, ttl=30)
        response.headers["X-Cache-Source"] = "origin"
    response.headers["X-Cache-Version"] = compute_cache_version(data)

    viewer = str(current_user.id)
    entries = [
        {**entry, "is_current_user": str(entry.get("user_id")) == viewer}
        for entry in data.get("entries", [])
    ]
    return ApiResponse(
        success=True,
        message="Leaderboard retrieved successfully",
        data={
            **data,
            "entries": entries,
            "current_user_rank": next(
                (entry["rank"] for entry in entries if entry["is_current_user"]), None
            ),
            "joined": own is not None,
        },
    )


async def _last_week_result(db: AsyncSession, user_id: UUID, week_start: datetime) -> Optional[LastWeekResult]:
    from app.services.league_settlement import reward_key

    entry = await LeaderboardCRUD.get_entry(db, user_id, week_start)
    if entry is None:
        return None
    gems = await db.scalar(
        select(UserRewardGrant.gems_awarded).where(
            UserRewardGrant.user_id == user_id,
            UserRewardGrant.reward_key == reward_key(week_start),
        )
    )
    return LastWeekResult(
        league=entry.league,
        rank=entry.current_rank,
        xp_earned=entry.xp_earned or 0,
        gems=gems or 0,
        settled=entry.current_rank is not None,
    )


@router.get("/leaderboard/me", response_model=ApiResponse[UserLeagueStatusResponse])
async def get_my_league_status(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """The learner's tier, their place in this week's cohort and last week's result."""
    rank_info = rank_for_user(current_user)
    current_user = await heal_stored_rank(db, current_user, rank_info)
    rank_info = rank_for_user(current_user)

    week_start, week_end = LeaderboardCRUD.get_current_week_range()
    entry = await LeaderboardCRUD.get_entry(db, current_user.id, week_start)
    rank = None
    if entry is not None:
        board = await LeaderboardCRUD.cohort_board(db, week_start, entry.league, entry.cohort)
        rank = LeaderboardCRUD.rank_for_score(
            entry.xp_earned or 0, [row.xp_earned or 0 for row, _ in board]
        )
    hours_remaining = int((week_end - datetime.now(timezone.utc)).total_seconds() / 3600)

    return ApiResponse(
        success=True,
        message="League status retrieved successfully",
        data=UserLeagueStatusResponse(
            league=current_user.rank,
            rank_name=rank_info.name,
            rank_score=rank_info.score,
            rank_level_score=rank_info.level_score,
            rank_proficiency_score=rank_info.proficiency_score,
            total_xp=current_user.total_xp or 0,
            numeric_level=current_user.numeric_level or 1,
            proficiency_level=rank_proficiency_level(current_user),
            current_rank=rank,
            xp_earned=entry.xp_earned if entry else 0,
            lessons_completed=entry.lessons_completed if entry else 0,
            board_league=entry.league if entry else current_user.rank,
            joined=entry is not None,
            is_in_promotion_zone=rank is not None and rank <= REWARD_PLACES,
            last_week=await _last_week_result(
                db, current_user.id, week_start - timedelta(days=7)
            ),
            week_ends_in_hours=max(0, hours_remaining),
            rank_icon_url=rank_info.icon_url,
            next_rank=rank_info.next_rank,
            xp_to_next_rank=(
                max(0, rank_info.next_rank_xp - (current_user.total_xp or 0))
                if rank_info.next_rank_xp is not None
                else None
            ),
            cefr_required=rank_info.cefr_required,
            blocked_by_cefr=rank_info.blocked_by_cefr,
        )
    )


# ============================================================================
# Shop Endpoints
# ============================================================================

@router.get("/item-types", response_model=ApiResponse[List[dict]])
async def get_item_types(current_user: User = Depends(get_current_user)):
    """Every item type the shop can sell: where it is used and the effect
    parameters an admin may set. The admin forms build from this list."""
    return ApiResponse(
        success=True,
        message="Item types retrieved",
        data=registry_payload(),
    )


@router.get("/shop", response_model=ApiResponse[List[ShopItemResponse]])
async def get_shop_items(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Get all available shop items.
    
    Returns items that can be purchased with gems.
    """
    items = await ShopCRUD.get_available_items(db)
    
    response_data = [ShopItemResponse.model_validate(item) for item in items]
    packs = {
        item.id: BUNDLE_PACKS.get((item.effects or {}).get("pack"), {})
        for item in items
        if item.item_type == "bundle"
    }
    parts = (
        await ShopCRUD.items_by_name(db, {name for pack in packs.values() for name in pack})
        if packs else {}
    )
    listed = []
    for entry in response_data:
        pack = packs.get(entry.id)
        if pack is not None:
            # A bundle that checkout would refuse is not offered.
            if not pack or any(name not in parts for name in pack):
                continue
            entry.contents = [
                BundleContent(
                    name=name,
                    quantity=quantity,
                    item_type=parts[name].item_type,
                    effects=parts[name].effects,
                    icon_url=parts[name].icon_url,
                )
                for name, quantity in pack.items()
            ]
            stocks = [
                parts[name].stock_quantity // quantity
                for name, quantity in pack.items()
                if parts[name].stock_quantity is not None
            ]
            if entry.stock_quantity is not None:
                stocks.append(entry.stock_quantity)
            entry.stock_quantity = min(stocks, default=None)
        listed.append(entry)
    
    return ApiResponse(
        success=True,
        message=f"Retrieved {len(listed)} shop items",
        data=listed
    )


@router.post("/shop/purchase", response_model=ApiResponse[PurchaseResponse])
async def purchase_item(
    request: PurchaseRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_verified_user)
):
    """
    Purchase an item from the shop.
    
    Spends gems and adds item to inventory.
    """
    inventory, message = await ShopCRUD.purchase_item(
        db, current_user.id, request.item_id, request.quantity
    )
    
    if not inventory:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=message
        )
    
    item = await ShopCRUD.get_item(db, request.item_id)
    wallet = await WalletCRUD.get_or_create_wallet(db, current_user.id)

    return ApiResponse(
        success=True,
        message="Purchase successful",
        data=PurchaseResponse(
            success=True,
            item=ShopItemResponse.model_validate(item),
            quantity=request.quantity,
            total_cost=item.price_gems * request.quantity,
            new_balance=wallet.gems,
            message=message
        )
    )


@router.get("/inventory", response_model=ApiResponse[InventoryResponse])
async def get_my_inventory(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Get current user's inventory.
    
    Returns all purchased items with quantities.
    """
    inventory_items = await ShopCRUD.get_user_inventory_with_items(db, current_user.id)
    
    response_items = []
    for inv, item in inventory_items:
        response_items.append(UserInventoryItemResponse(
            id=inv.id,
            item=ShopItemResponse.model_validate(item),
            quantity=inv.quantity,
            is_active=inv.is_active,
            activated_at=inv.activated_at,
            expires_at=inv.expires_at,
            purchased_at=inv.purchased_at
        ))
    
    return ApiResponse(
        success=True,
        message=f"Retrieved {len(response_items)} inventory items",
        data=InventoryResponse(
            items=response_items,
            total_items=len(response_items)
        )
    )


@router.post(
    "/inventory/avatar/equip",
    response_model=ApiResponse[EquipAvatarResponse],
)
async def equip_owned_avatar(
    request: EquipAvatarRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(UserInventory, ShopItem)
        .join(ShopItem, ShopItem.id == UserInventory.shop_item_id)
        .where(
            and_(
                UserInventory.id == request.inventory_id,
                UserInventory.user_id == current_user.id,
                ShopItem.item_type == "avatar",
            )
        )
    )
    owned = result.first()
    if not owned:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Owned avatar not found",
        )

    inventory, item = owned
    avatar_url = (item.effects or {}).get("avatar_url") or item.icon_url
    if not avatar_url:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Avatar item has no image URL",
        )

    current_user.avatar_url = avatar_url
    await db.commit()
    await db.refresh(current_user)

    return ApiResponse(
        success=True,
        message=f"{item.name} equipped",
        data=EquipAvatarResponse(
            avatar_url=avatar_url,
            inventory_id=inventory.id,
        ),
    )


@router.post("/inventory/game-use/{use_id}", response_model=ApiResponse[UseItemResponse])
async def use_game_powerup(
    use_id: UUID,
    request: UseItemRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """One id per tap. Transport retries reuse it and never buy or consume twice."""
    return await _consume_inventory(request, db, current_user, use_id)


@router.post("/inventory/use", response_model=ApiResponse[UseItemResponse])
async def use_inventory_item(
    request: UseItemRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Use an item from inventory.
    
    Activates the item's effect (e.g., double XP, streak freeze).
    Decrements quantity and marks activation time if applicable.
    
    Item types and effects:
    - streak_freeze: Adds freeze protection to user's streak
    - double_xp: Activates 2x XP multiplier for specified duration
    - hint_pack: Adds hints to user's account
    - heart_refill: Restores lives/hearts to maximum
    """
    return await _consume_inventory(request, db, current_user)


async def _consume_inventory(
    request: UseItemRequest, db: AsyncSession, current_user: User, use_id: UUID | None = None
):
    from app.services.item_effects_service import ItemEffectsService
    
    effects_service = ItemEffectsService(db)
    success, message, effects = await effects_service.use_item(
        current_user.id, request.inventory_id, request.game_session_id,
        game_item_id=request.game_item_id,
        scramble_slots=request.scramble_slots,
        game_use_id=use_id,
        lesson_attempt_id=request.lesson_attempt_id,
    )
    
    if not success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=message
        )

    return ApiResponse(
        success=True,
        message=message,
        data=UseItemResponse(
            success=True,
            effects_applied=effects,
            message=message
        )
    )


# ============================================================================
# Social Endpoints
# ============================================================================

@router.post("/users/{user_id}/follow", response_model=ApiResponse[FollowResponse])
async def follow_user(
    user_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Follow a user.
    
    Creates a following relationship between current user and target user.
    """
    if user_id != current_user.id:
        await visible_user(db, current_user.id, user_id)
    success, message = await SocialCRUD.follow_user(db, current_user.id, user_id)

    if success:
        from app.models.notification import Notification
        follower_name = public_name(current_user)
        notification = Notification(
            user_id=user_id,
            title="New Follower",
            body=f"{follower_name} started following you",
            type="social",
            data={"follower_id": str(current_user.id), "follower_username": follower_name},
        )
        db.add(notification)
        await db.commit()

    return ApiResponse(
        success=success,
        message=message,
        data=FollowResponse(
            success=success,
            is_following=success,
            message=message
        )
    )


@router.get("/users/{user_id}/followers", response_model=ApiResponse[FollowersListResponse])
async def get_user_followers(
    user_id: UUID,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Get a user's followers.
    
    Returns list of users following the specified user.
    """
    await visible_user(db, current_user.id, user_id)
    followers, total = await SocialCRUD.get_followers(db, user_id, current_user.id, limit, offset)
    profiles = await social_cards(db, current_user.id, followers)

    return ApiResponse(
        success=True,
        message=f"Retrieved {len(profiles)} followers",
        data=FollowersListResponse(users=profiles, total=total)
    )


@router.get("/users/{user_id}/following", response_model=ApiResponse[FollowersListResponse])
async def get_user_following(
    user_id: UUID,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Get users that a user is following.
    
    Returns list of users the specified user follows.
    """
    await visible_user(db, current_user.id, user_id)
    following, total = await SocialCRUD.get_following(db, user_id, current_user.id, limit, offset)
    profiles = await social_cards(db, current_user.id, following)

    return ApiResponse(
        success=True,
        message=f"Retrieved {len(profiles)} following",
        data=FollowersListResponse(users=profiles, total=total)
    )


@router.get("/users/{user_id}/profile", response_model=ApiResponse[PublicProfileResponse])
async def get_public_profile(
    user_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """Another learner's public page: name, picture, level, streak and badges."""
    return ApiResponse(
        success=True, message="Profile retrieved", data=await public_profile(db, current_user.id, user_id)
    )


@router.get("/feed", response_model=ApiResponse[ActivityFeedResponse])
async def get_activity_feed(
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Get social activity feed.
    
    Returns activities from followed users and own activities.
    """
    activities = await SocialCRUD.get_activity_feed(
        db, current_user.id, limit, offset
    )
    
    feed_items = []
    for activity, user in activities:
        feed_items.append(ActivityFeedItem(
            id=activity.id,
            user_id=user.id,
            username=public_username(user),
            display_name=public_name(user),
            avatar_url=user.avatar_url,
            activity_type=activity.activity_type,
            message=activity.message,
            activity_data=activity.activity_data,
            created_at=activity.created_at
        ))
    
    return ApiResponse(
        success=True,
        message=f"Retrieved {len(feed_items)} activities",
        data=ActivityFeedResponse(
            activities=feed_items,
            total=len(feed_items),
            has_more=len(feed_items) == limit
        )
    )


@router.get("/users/suggestions", response_model=ApiResponse[FriendSuggestionsResponse])
async def get_friend_suggestions(
    limit: int = Query(10, ge=1, le=30),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """Get friend suggestions for the current user based on profile similarity."""
    suggestions = await SocialCRUD.get_friend_suggestions(db, current_user.id, limit, offset)

    cards = await social_cards(db, current_user.id, [user for user, *_ in suggestions])
    users = [
        card.model_copy(update={"mutual_connections": mutual, "suggestion_reasons": reasons, "similarity_score": score})
        for card, (_, score, mutual, reasons) in zip(cards, suggestions, strict=True)
    ]

    return ApiResponse(
        success=True,
        message=f"Retrieved {len(users)} friend suggestions",
        data=FriendSuggestionsResponse(users=users, total=len(users)),
    )


@router.post("/users/location", response_model=ApiResponse[LocationUpdateResponse])
async def update_social_location(
    request: LocationUpdateRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """
    Update nearby location sharing for current user using hybrid privacy model.

    - Stores only coarse location (rounded coordinates)
    - Uses short TTL to avoid persistent tracking
    - Allows explicit opt-out via enabled=false
    """
    _ = db
    location_key = _social_location_key(current_user.id)

    if not request.enabled:
        await delete_cached(location_key)
        return ApiResponse(
            success=True,
            message="Nearby location sharing disabled",
            data=LocationUpdateResponse(
                enabled=False,
                expires_in_seconds=0,
            ),
        )

    if request.latitude is None or request.longitude is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="latitude and longitude are required when enabled=true",
        )

    payload = {
        "user_id": str(current_user.id),
        "latitude": _round_coarse(request.latitude),
        "longitude": _round_coarse(request.longitude),
        "accuracy_meters": request.accuracy_meters,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    await set_cached(location_key, payload, ttl=SOCIAL_LOCATION_TTL_SECONDS)

    return ApiResponse(
        success=True,
        message="Nearby location sharing updated",
        data=LocationUpdateResponse(
            enabled=True,
            stored_latitude=payload["latitude"],
            stored_longitude=payload["longitude"],
            expires_in_seconds=SOCIAL_LOCATION_TTL_SECONDS,
        ),
    )


@router.get("/users/nearby", response_model=ApiResponse[NearbyUsersResponse])
async def get_nearby_users(
    limit: int = Query(10, ge=1, le=30),
    radius_km: float = Query(25.0, ge=1, le=100),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """Get nearby learners from short-lived coarse location cache."""
    location_key = _social_location_key(current_user.id)
    current_location = await get_cached(location_key)
    if not current_location:
        return ApiResponse(
            success=True,
            message="Location sharing is disabled or expired",
            data=NearbyUsersResponse(
                users=[],
                total=0,
                radius_km=radius_km,
                location_enabled=False,
            ),
        )

    current_lat = float(current_location["latitude"])
    current_lon = float(current_location["longitude"])
    suggestions = await SocialCRUD.get_friend_suggestions(db, current_user.id, limit * 4)

    cards = await social_cards(db, current_user.id, [user for user, *_ in suggestions])
    nearby_users: List[UserSocialProfile] = []
    for card, (user, score, mutual_count, reasons) in zip(cards, suggestions, strict=True):
        user_location = await get_cached(_social_location_key(user.id))
        if not user_location:
            continue

        candidate_lat = float(user_location["latitude"])
        candidate_lon = float(user_location["longitude"])
        distance = _haversine_km(current_lat, current_lon, candidate_lat, candidate_lon)
        if distance > radius_km:
            continue

        suggestion_reasons = list(reasons)
        if "nearby" not in suggestion_reasons:
            suggestion_reasons.append("nearby")

        nearby_users.append(
            card.model_copy(
                update={
                    "mutual_connections": mutual_count,
                    "suggestion_reasons": suggestion_reasons,
                    "similarity_score": score,
                    "distance_km": round(distance, 2),
                }
            )
        )

    nearby_users.sort(
        key=lambda p: (
            p.distance_km if p.distance_km is not None else 9999.0,
            -(p.similarity_score or 0.0),
        )
    )
    nearby_users = nearby_users[:limit]

    return ApiResponse(
        success=True,
        message=f"Retrieved {len(nearby_users)} nearby learners",
        data=NearbyUsersResponse(
            users=nearby_users,
            total=len(nearby_users),
            radius_km=radius_km,
            location_enabled=True,
        ),
    )


@router.post("/users/{user_id}/unfollow", response_model=ApiResponse[FollowResponse])
async def unfollow_user_compat(
    user_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """Backward-compatible unfollow endpoint for clients still using POST."""
    success, message = await SocialCRUD.unfollow_user(db, current_user.id, user_id)

    return ApiResponse(
        success=success,
        message=message,
        data=FollowResponse(
            success=success,
            is_following=not success,
            message=message
        )
    )
