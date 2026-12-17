"""Canonical shop catalog used by migrations and development seeding."""

from dataclasses import dataclass, field
from typing import Any


def _avatar_item(seed: str, price: int) -> dict[str, Any]:
    avatar_url = f"https://api.dicebear.com/7.x/adventurer/svg?seed={seed}"
    return {
        "name": f"{seed} Avatar",
        "description": f"Exclusive {seed} profile avatar",
        "item_type": "avatar",
        "price_gems": price,
        "icon_url": avatar_url,
        "effects": {"avatar_url": avatar_url},
        "is_available": True,
    }


CONSUMABLE_SHOP_ITEMS: list[dict[str, Any]] = [
    {
        "name": "Hint Pack (2)",
        "description": "Add 2 hints to your active lesson",
        "item_type": "hint_pack",
        "price_gems": 5,
        "effects": {"quantity": 2},
        "is_available": True,
    },
    {
        "name": "Hint Pack (5)",
        "description": "Add 5 hints to your active lesson",
        "item_type": "hint_pack",
        "price_gems": 12,
        "effects": {"quantity": 5},
        "is_available": True,
    },
    {
        "name": "Hint Pack (10)",
        "description": "Add 10 hints to your active lesson",
        "item_type": "hint_pack",
        "price_gems": 20,
        "effects": {"quantity": 10},
        "is_available": True,
    },
    {
        "name": "Heart Refill",
        "description": "Restore your active lesson to 3 hearts",
        "item_type": "heart_refill",
        "price_gems": 15,
        "effects": {"hearts": 3},
        "is_available": True,
    },
    {
        "name": "Double XP (1 hour)",
        "description": "Earn double XP for 1 hour",
        "item_type": "double_xp",
        "price_gems": 25,
        "effects": {"duration_hours": 1, "multiplier": 2},
        "is_available": True,
    },
    {
        "name": "Double XP (2 hours)",
        "description": "Earn double XP for 2 hours",
        "item_type": "double_xp",
        "price_gems": 40,
        "effects": {"duration_hours": 2, "multiplier": 2},
        "is_available": True,
    },
    {
        "name": "Double XP (4 hours)",
        "description": "Earn double XP for 4 hours",
        "item_type": "double_xp",
        "price_gems": 65,
        "effects": {"duration_hours": 4, "multiplier": 2},
        "is_available": True,
    },
    {
        "name": "Triple XP (1 hour)",
        "description": "Earn triple XP for 1 hour",
        "item_type": "double_xp",
        "price_gems": 50,
        "effects": {"duration_hours": 1, "multiplier": 3},
        "is_available": True,
    },
    {
        "name": "Streak Freeze",
        "description": "Add one streak freeze",
        "item_type": "streak_freeze",
        "price_gems": 25,
        "effects": {"quantity": 1},
        "is_available": True,
    },
    {
        "name": "Streak Freeze Pack (3)",
        "description": "Add three streak freezes",
        "item_type": "streak_freeze",
        "price_gems": 60,
        "effects": {"quantity": 3},
        "is_available": True,
    },
    {
        "name": "Time Freeze",
        "description": "Pause the countdown timer for 10 seconds in any timed game",
        "item_type": "time_freeze",
        "price_gems": 10,
        "effects": {"seconds": 10},
        "is_available": True,
    },
    {
        "name": "Extra Time",
        "description": "Add 20 seconds straight to the clock in any timed game",
        "item_type": "extra_time",
        "price_gems": 15,
        "effects": {"seconds": 20},
        "is_available": True,
    },
    {
        "name": "Skip Token",
        "description": "Skip the current word or question and keep its XP",
        "item_type": "skip_token",
        "price_gems": 12,
        "effects": {},
        "is_available": True,
    },
    {
        "name": "Magnifying Glass",
        "description": "Free reveal: the next letter, or eliminate 2 wrong options",
        "item_type": "reveal_hint",
        "price_gems": 8,
        "effects": {"mode": "letter"},
        "is_available": True,
    },
    {
        "name": "Quick Translate",
        "description": "Reveal the Vietnamese translation of the current word",
        "item_type": "translate_hint",
        "price_gems": 8,
        "effects": {"mode": "translation"},
        "is_available": True,
    },
    {
        "name": "Shield",
        "description": "Negate the next wrong answer or life loss",
        "item_type": "mistake_shield",
        "price_gems": 18,
        "effects": {},
        "is_available": True,
    },
    {
        "name": "Extra Heart",
        "description": "Start Hangman with one extra life",
        "item_type": "extra_heart",
        "price_gems": 15,
        "effects": {"lives": 1},
        "is_available": True,
    },
    {
        "name": "Lucky Clover",
        "description": "30% chance to keep the XP for your next wrong answer",
        "item_type": "lucky_clover",
        "price_gems": 20,
        "effects": {"chance": 0.3},
        "is_available": True,
    },
    {
        "name": "Score Multiplier",
        "description": "Double the XP of this game",
        "item_type": "score_multiplier",
        "price_gems": 22,
        "effects": {"multiplier": 2},
        "is_available": True,
    },
    {
        "name": "Pair Swap",
        "description": "Complete one remaining pair in Matching Game",
        "item_type": "pair_swap",
        "price_gems": 10,
        "effects": {},
        "is_available": True,
    },
]

# A bundle is never held in the inventory: buying it grants these catalog items.
BUNDLE_PACKS: dict[str, dict[str, int]] = {
    "starter": {"Hint Pack (5)": 1, "Heart Refill": 1, "Streak Freeze": 1},
    "streak": {"Streak Freeze Pack (3)": 1, "Double XP (1 hour)": 1, "Heart Refill": 1},
    "gamer": {"Time Freeze": 3, "Skip Token": 2, "Magnifying Glass": 3, "Shield": 1},
    "xp_rush": {"Double XP (1 hour)": 2, "Triple XP (1 hour)": 1, "Score Multiplier": 2},
}

BUNDLE_SHOP_ITEMS: list[dict[str, Any]] = [
    {
        "name": name,
        "description": ", ".join(
            f"{quantity} x {item}" for item, quantity in BUNDLE_PACKS[pack].items()
        ),
        "item_type": "bundle",
        "price_gems": price,
        "effects": {"pack": pack},
        "is_available": True,
    }
    for name, pack, price in (
        ("Starter Bundle", "starter", 40),
        ("Streak Guard Bundle", "streak", 80),
        ("Gamer Bundle", "gamer", 70),
        ("XP Rush Bundle", "xp_rush", 110),
    )
]


@dataclass(frozen=True, slots=True)
class EffectParam:
    """One key an item's ``effects`` may carry, and the range it must stay in."""

    kind: str  # "int" | "float" | "str"
    default: Any
    min: float | None = None
    max: float | None = None
    choices: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class ItemTypeSpec:
    """What an ``item_type`` does and where a learner can use it.

    This is the single list of item types. Admin create/update is validated
    against it (``shop_item_validation``), the admin forms build their type
    picker and parameter fields from ``GET /gamification/item-types``, and the
    app hides a type it has no code for. A *variant* of a type (Time Freeze
    20 s, Hint Pack 15) needs only an admin; a *new* type needs code — see
    docs/SHOP_ITEMS.md.
    """

    category: str  # "boost" | "power_up" | "cosmetic" | "special"
    usable_in: tuple[str, ...]  # "lesson" | "streak" | "profile" | "game:<game_type>"
    consumable: bool
    params: dict[str, EffectParam] = field(default_factory=dict)


_GAMES_BY_POWERUP: dict[str, tuple[str, ...]] = {
    "time_freeze": ("word_scramble", "fill_blank", "grammar_quiz", "matching"),
    "extra_time": ("word_scramble", "fill_blank", "grammar_quiz", "matching"),
    "skip_token": ("word_scramble", "fill_blank", "grammar_quiz", "spelling_bee", "hangman"),
    "reveal_hint": ("word_scramble", "fill_blank", "grammar_quiz", "hangman"),
    "translate_hint": ("word_scramble", "spelling_bee", "hangman"),
    "mistake_shield": ("spelling_bee", "hangman"),
    "extra_heart": ("hangman",),
    "lucky_clover": ("fill_blank", "grammar_quiz", "matching"),
    "score_multiplier": (
        "word_scramble", "fill_blank", "grammar_quiz", "matching", "spelling_bee",
    ),
    "pair_swap": ("matching",),
}


def _power_up(item_type: str, **params: EffectParam) -> ItemTypeSpec:
    return ItemTypeSpec(
        category="power_up",
        usable_in=tuple(f"game:{g}" for g in _GAMES_BY_POWERUP[item_type]),
        consumable=True,
        params=params,
    )


ITEM_TYPE_REGISTRY: dict[str, ItemTypeSpec] = {
    "streak_freeze": ItemTypeSpec(
        "boost", ("streak",), True,
        {"quantity": EffectParam("int", 1, 1, 10)},
    ),
    "double_xp": ItemTypeSpec(
        "boost", ("lesson", "game:*"), True,
        {
            "multiplier": EffectParam("int", 2, 2, 3),
            "duration_hours": EffectParam("int", 1, 1, 24),
        },
    ),
    "hint_pack": ItemTypeSpec(
        "boost", ("lesson",), True,
        {"quantity": EffectParam("int", 5, 1, 20)},
    ),
    "heart_refill": ItemTypeSpec(
        "boost", ("lesson",), True,
        {"hearts": EffectParam("int", 3, 1, 5)},
    ),
    "avatar": ItemTypeSpec(
        "cosmetic", ("profile",), False,
        {"avatar_url": EffectParam("str", "")},
    ),
    "bundle": ItemTypeSpec(
        "special", ("shop",), True,
        {"pack": EffectParam("str", "starter", choices=tuple(BUNDLE_PACKS))},
    ),
    "time_freeze": _power_up("time_freeze", seconds=EffectParam("int", 10, 5, 30)),
    "extra_time": _power_up("extra_time", seconds=EffectParam("int", 20, 5, 60)),
    "skip_token": _power_up("skip_token"),
    "reveal_hint": _power_up(
        "reveal_hint", mode=EffectParam("str", "letter", choices=("letter",))
    ),
    "translate_hint": _power_up(
        "translate_hint",
        mode=EffectParam("str", "translation", choices=("translation",)),
    ),
    "mistake_shield": _power_up("mistake_shield"),
    "extra_heart": _power_up("extra_heart", lives=EffectParam("int", 1, 1, 3)),
    "lucky_clover": _power_up(
        "lucky_clover", chance=EffectParam("float", 0.3, 0.05, 0.9)
    ),
    "score_multiplier": _power_up(
        "score_multiplier", multiplier=EffectParam("int", 2, 2, 3)
    ),
    "pair_swap": _power_up("pair_swap"),
}

GAME_POWERUP_ITEM_TYPES: list[str] = list(_GAMES_BY_POWERUP)

GAME_POWERUPS_BY_GAME: dict[str, frozenset[str]] = {
    game: frozenset(t for t, games in _GAMES_BY_POWERUP.items() if game in games)
    for game in sorted({g for games in _GAMES_BY_POWERUP.values() for g in games})
}

COSMETIC_ITEM_TYPES: frozenset[str] = frozenset(
    t for t, spec in ITEM_TYPE_REGISTRY.items() if spec.category == "cosmetic"
)


_AVATAR_SEEDS_BY_TIER = {
    10: [
        "Sunny",
        "Coco",
        "Pip",
        "Mochi",
        "Daisy",
        "Benji",
        "Kiki",
        "Toby",
        "Poppy",
        "Remy",
        "Skye",
        "Winnie",
    ],
    15: [
        "Sage",
        "Indie",
        "Raven",
        "Maple",
        "Echo",
        "River",
        "Juno",
        "Orion",
        "Cleo",
        "Phoenix",
        "Robin",
        "Storm",
    ],
    20: [
        "Cosmo",
        "Galaxy",
        "Comet",
        "Solstice",
        "Velvet",
        "Onyx",
        "Saffron",
        "Zephyr",
        "Lyric",
        "Quest",
        "Vesper",
        "Zenith",
    ],
}

AVATAR_SHOP_ITEMS = [
    _avatar_item(seed, price)
    for price, seeds in _AVATAR_SEEDS_BY_TIER.items()
    for seed in seeds
]

SHOP_CATALOG = CONSUMABLE_SHOP_ITEMS + BUNDLE_SHOP_ITEMS + AVATAR_SHOP_ITEMS

