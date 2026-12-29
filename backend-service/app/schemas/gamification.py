"""
Gamification Schemas
Phase 4: Schemas for Achievements, Leaderboards, Shop, and Social Features
"""

import re
from datetime import datetime
from typing import Annotated, Optional, List, Dict, Any
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, model_validator
from enum import Enum


# ============================================================================
# Enums
# ============================================================================

class League(str, Enum):
    """Leaderboard leagues"""
    BRONZE = "bronze"
    SILVER = "silver"
    GOLD = "gold"
    PLATINUM = "platinum"
    SAPPHIRE = "sapphire"
    RUBY = "ruby"
    AMETHYST = "amethyst"
    MASTER = "master"


class AchievementCategory(str, Enum):
    """Achievement categories"""
    STREAK = "streak"
    LESSONS = "lessons"
    VOCABULARY = "vocabulary"
    SOCIAL = "social"
    SPECIAL = "special"


class AchievementRarity(str, Enum):
    """Achievement rarity levels"""
    COMMON = "common"
    RARE = "rare"
    EPIC = "epic"
    LEGENDARY = "legendary"


class TransactionType(str, Enum):
    """Wallet transaction types"""
    EARN = "earn"
    SPEND = "spend"
    PURCHASE = "purchase"
    REWARD = "reward"
    REFUND = "refund"


# ============================================================================
# Achievement Schemas
# ============================================================================

class AchievementBase(BaseModel):
    """Base achievement schema"""
    name: str
    description: str
    category: Optional[str] = None
    rarity: str = "common"
    xp_reward: int = 0
    gems_reward: int = 0


class AchievementResponse(AchievementBase):
    """Achievement response"""
    id: UUID
    slug: Optional[str] = None
    badge_icon: Optional[str] = None
    badge_color: Optional[str] = None
    condition_type: Optional[str] = None
    condition_value: Optional[int] = None
    is_hidden: bool = False
    created_at: datetime
    
    model_config = ConfigDict(from_attributes=True)


class UserAchievementResponse(BaseModel):
    """User's unlocked achievement"""
    id: UUID
    achievement: AchievementResponse
    unlocked_at: datetime
    progress: int = 0
    is_showcased: bool = False
    
    model_config = ConfigDict(from_attributes=True)


class AchievementProgressResponse(BaseModel):
    """Achievement progress for user"""
    achievement_id: UUID
    name: str
    description: str
    category: Optional[str] = None
    rarity: str
    badge_icon: Optional[str] = None
    is_unlocked: bool = False
    progress: int = 0
    target: int = 0
    progress_percentage: float = 0.0
    unlocked_at: Optional[datetime] = None
    
    model_config = ConfigDict(from_attributes=True)


# ============================================================================
# Wallet Schemas
# ============================================================================

class WalletResponse(BaseModel):
    """User wallet response"""
    id: UUID
    user_id: UUID
    gems: int
    total_gems_earned: int
    total_gems_spent: int
    updated_at: datetime
    
    model_config = ConfigDict(from_attributes=True)


class WalletTransactionResponse(BaseModel):
    """Wallet transaction"""
    id: UUID
    transaction_type: str
    amount: int
    balance_after: int
    source: Optional[str] = None
    description: Optional[str] = None
    # Achievement slug, challenge id or shop item type, for the app to translate.
    subject_key: Optional[str] = None
    subject_effects: Optional[Dict[str, Any]] = None
    created_at: datetime
    
    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode="after")
    def _hide_usernames(self) -> "WalletTransactionResponse":
        if self.source == "referral_reward" and self.description:
            # Rows written before 2026-12-28 name the invited account.
            self.description = re.sub(r"^(Referral reward for inviting) .*$", r"\1 a friend", self.description)
        # Rows written before 2026-12-16 name the admin account.
        if self.source in ("admin_gift", "admin_adjust") and self.description:
            text = re.sub(r"^Gifted by admin .*$", "Quà từ LexiLingo", self.description)
            self.description = re.sub(r"^Admin adjustment by [^:]+", "LexiLingo điều chỉnh", text)
        return self


class StarterRewardResponse(BaseModel):
    reward_key: str
    gems_awarded: int
    current_balance: int
    title: str
    body: str


class WalletHistoryResponse(BaseModel):
    """Wallet with transaction history"""
    wallet: WalletResponse
    transactions: List[WalletTransactionResponse]
    
    model_config = ConfigDict(from_attributes=True)


# ============================================================================
# Leaderboard Schemas
# ============================================================================

class LeaderboardUserEntry(BaseModel):
    """Individual leaderboard entry"""
    rank: int
    user_id: UUID
    username: str
    display_name: Optional[str] = None
    avatar_url: Optional[str] = None
    user_rank: str = "bronze"
    xp_earned: int
    lessons_completed: int
    is_current_user: bool = False
    
    model_config = ConfigDict(from_attributes=True)


class LeaderboardResponse(BaseModel):
    """Weekly leaderboard"""
    league: str
    week_start: datetime
    week_end: datetime
    entries: List[LeaderboardUserEntry]
    current_user_rank: Optional[int] = None
    total_participants: int
    # "cohort": the viewer's own group of at most 30; "tier": the best weeks of a
    # tier the viewer is not competing in this week.
    scope: str = "tier"
    cohort: Optional[int] = None
    joined: bool = False
    # Top N of a cohort win gems when the week settles (league_settlement).
    reward_places: int = 10
    
    model_config = ConfigDict(from_attributes=True)


class LastWeekResult(BaseModel):
    """Where the learner finished last week; `settled` once the week has been paid."""
    league: str
    rank: Optional[int] = None
    xp_earned: int
    gems: int = 0
    settled: bool = False


class UserLeagueStatusResponse(BaseModel):
    """User's current league status"""
    league: str
    rank_name: str = "Bronze"
    rank_score: float = 0.0
    rank_level_score: float = 0.0
    rank_proficiency_score: float = 0.0
    total_xp: int = 0
    numeric_level: int = 1
    proficiency_level: str = "A1"
    current_rank: Optional[int] = None
    xp_earned: int
    lessons_completed: int
    # The tier the learner competes in this week (fixed when they joined), and
    # whether they have joined yet: a learner joins with their first XP.
    board_league: Optional[str] = None
    joined: bool = False
    # True in a cohort's top 10, the places that win gems at settlement.
    is_in_promotion_zone: bool = False
    is_in_demotion_zone: bool = False
    last_week: Optional[LastWeekResult] = None
    week_ends_in_hours: int
    rank_icon_url: str = ""
    # The next tier and what stands between: XP still to earn, or the certified
    # CEFR level it needs (blocked_by_cefr: the XP is already there).
    next_rank: Optional[str] = None
    xp_to_next_rank: Optional[int] = None
    cefr_required: Optional[str] = None
    blocked_by_cefr: bool = False

    model_config = ConfigDict(from_attributes=True)


# ============================================================================
# Shop Schemas
# ============================================================================

class BundleContent(BaseModel):
    """One item a bundle grants."""
    name: str
    quantity: int
    item_type: str
    effects: Optional[Dict[str, Any]] = None
    icon_url: Optional[str] = None


class ShopItemResponse(BaseModel):
    """Shop item"""
    id: UUID
    name: str
    description: str
    item_type: str
    price_gems: int
    icon_url: Optional[str] = None
    effects: Optional[Dict[str, Any]] = None
    is_available: bool = True
    stock_quantity: Optional[int] = None
    # Set on bundles only, for the shop to show what is inside.
    contents: Optional[List[BundleContent]] = None
    
    model_config = ConfigDict(from_attributes=True)


class ShopItemAdminCreate(BaseModel):
    """Admin payload to create a shop item, including effects/icon_url."""
    name: str = Field(..., min_length=1, max_length=100)
    description: str
    item_type: str = Field(..., min_length=1, max_length=50)
    # A negative price makes a purchase credit the wallet.
    price_gems: int = Field(..., ge=0, le=1_000_000)
    icon_url: Optional[str] = None
    effects: Optional[Dict[str, Any]] = None
    is_available: bool = True
    stock_quantity: Optional[int] = Field(None, ge=0)


class ShopItemAdminUpdate(BaseModel):
    """Admin payload to update a shop item. All fields optional (partial update)."""
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    description: Optional[str] = None
    item_type: Optional[str] = Field(None, min_length=1, max_length=50)
    price_gems: Optional[int] = Field(None, ge=0, le=1_000_000)
    icon_url: Optional[str] = None
    effects: Optional[Dict[str, Any]] = None
    is_available: Optional[bool] = None
    stock_quantity: Optional[int] = Field(None, ge=0)


class PurchaseRequest(BaseModel):
    """Purchase request"""
    item_id: UUID
    # ge=1 is the only thing between a negative quantity and free gems: the
    # cost is price × quantity, so quantity=-1000 made spend_gems *credit* the
    # wallet. le=99 keeps price × quantity inside a Postgres INTEGER.
    quantity: int = Field(1, ge=1, le=99)


class PurchaseResponse(BaseModel):
    """Purchase result"""
    success: bool
    item: ShopItemResponse
    quantity: int
    total_cost: int
    new_balance: int
    message: str
    
    model_config = ConfigDict(from_attributes=True)


class EquipAvatarRequest(BaseModel):
    """Equip an avatar owned in the user's inventory."""
    inventory_id: UUID


class EquipAvatarResponse(BaseModel):
    """Result of equipping a permanent avatar cosmetic."""
    avatar_url: str
    inventory_id: UUID


class UserInventoryItemResponse(BaseModel):
    """User's inventory item"""
    id: UUID
    item: ShopItemResponse
    quantity: int
    is_active: bool = False
    activated_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    purchased_at: datetime
    
    model_config = ConfigDict(from_attributes=True)


class InventoryResponse(BaseModel):
    """User's full inventory"""
    items: List[UserInventoryItemResponse]
    total_items: int
    
    model_config = ConfigDict(from_attributes=True)


class UseItemRequest(BaseModel):
    """Request to use/activate an item"""
    inventory_id: UUID
    game_session_id: Optional[UUID] = None
    # The lesson a Hint Pack or Heart Refill is for; the newest unfinished one if omitted.
    lesson_attempt_id: Optional[UUID] = None
    # The word or question a hint is for (protocol-2 game sessions).
    game_item_id: Optional[str] = Field(None, max_length=100)
    # Word Scramble only. Nulls preserve gaps after a tile is removed.
    scramble_slots: list[Annotated[str, Field(min_length=1, max_length=1)] | None] | None = Field(
        None, min_length=1, max_length=100
    )


class UseItemResponse(BaseModel):
    """Result of using an item"""
    success: bool
    message: str
    # Was required, but POST /inventory/use never set it, so every successful
    # use answered 500 *after* the item had been consumed and committed. No
    # client reads it.
    item_name: Optional[str] = None
    effects_applied: Optional[Dict[str, Any]] = None
    expires_at: Optional[datetime] = None
    
    model_config = ConfigDict(from_attributes=True)


# ============================================================================
# Social Schemas
# ============================================================================

class FollowRequest(BaseModel):
    """Follow/Unfollow request"""
    user_id: UUID


class FollowResponse(BaseModel):
    """Follow result"""
    success: bool
    is_following: bool
    message: str


class UserSocialProfile(BaseModel):
    """User's social profile"""
    user_id: UUID
    username: str
    display_name: Optional[str] = None
    avatar_url: Optional[str] = None
    total_xp: int = 0
    current_streak: int = 0
    league: str = "bronze"
    achievements_count: int = 0
    is_following: Optional[bool] = None  # Only for authenticated user
    mutual_connections: int = 0
    suggestion_reasons: List[str] = Field(default_factory=list)
    similarity_score: Optional[float] = None
    distance_km: Optional[float] = None
    
    model_config = ConfigDict(from_attributes=True)


class PublicBadge(BaseModel):
    name: str
    slug: Optional[str] = None
    description: str
    badge_icon: Optional[str] = None
    badge_color: Optional[str] = None
    rarity: str = "common"

    model_config = ConfigDict(from_attributes=True)


class PublicProfileResponse(BaseModel):
    """What any signed-in learner may see of another. Never an email address or a location."""
    user_id: UUID
    username: str
    display_name: str
    avatar_url: Optional[str] = None
    level: int
    rank: str
    total_xp: int
    current_streak: int
    followers: int
    following: int
    is_following: bool
    is_self: bool
    badges: List[PublicBadge]
    badge_count: int


class FollowersListResponse(BaseModel):
    """List of followers/following"""
    users: List[UserSocialProfile]
    total: int
    
    model_config = ConfigDict(from_attributes=True)


class FriendSuggestionsResponse(BaseModel):
    """Friend suggestions payload"""
    users: List[UserSocialProfile]
    total: int

    model_config = ConfigDict(from_attributes=True)


class LocationUpdateRequest(BaseModel):
    """Hybrid location update request (coarse + optional consent)."""
    enabled: bool = True
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    accuracy_meters: Optional[float] = Field(default=None, ge=0)


class LocationUpdateResponse(BaseModel):
    """Stored location sharing status for social nearby feature."""
    enabled: bool
    stored_latitude: Optional[float] = None
    stored_longitude: Optional[float] = None
    expires_in_seconds: int = 0

    model_config = ConfigDict(from_attributes=True)


class NearbyUsersResponse(BaseModel):
    """Nearby learners payload."""
    users: List[UserSocialProfile]
    total: int
    radius_km: float
    location_enabled: bool

    model_config = ConfigDict(from_attributes=True)


class ActivityFeedItem(BaseModel):
    """Activity feed item"""
    id: UUID
    user_id: UUID
    username: str
    display_name: Optional[str] = None
    avatar_url: Optional[str] = None
    activity_type: str
    message: str
    activity_data: Optional[Dict[str, Any]] = None
    created_at: datetime
    
    model_config = ConfigDict(from_attributes=True)


class ActivityFeedResponse(BaseModel):
    """Activity feed"""
    activities: List[ActivityFeedItem]
    total: int
    has_more: bool = False
    
    model_config = ConfigDict(from_attributes=True)
