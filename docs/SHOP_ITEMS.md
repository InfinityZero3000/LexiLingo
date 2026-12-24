# Shop items: how they work and how to add one

Every item the shop sells has an `item_type`. The type decides what the item
does; the item row (name, price, `effects`) decides how much of it. The single
list of types is `ITEM_TYPE_REGISTRY` in
`backend-service/app/core/shop_catalog.py`.

## What uses the registry

| Reader | What it does with it |
|---|---|
| `POST`/`PUT /admin/shop` | Refuses (422) a type not in the registry, an `effects` key the type does not read, or a value outside its range (`shop_item_validation.validate_item`). |
| `GET /gamification/item-types` | Serves the registry. The web admin (`ShopPage.tsx`) and the mobile admin (`shop_form.dart`) build their type picker, "Used in" line and per-parameter fields from it. |
| `GAME_POWERUPS_BY_GAME` | Derived from the registry: which games accept which power-up. |
| `ItemEffectsService` | Has one handler per non-cosmetic type; a test fails if the registry and the handlers disagree. |
| The app | `ShopItemEntity.appSupportedTypes` lists the types this build has code for. The shop hides any other type, so an old app never sells an item it cannot use. |

## Adding a variant of an existing type (admin only)

A longer Time Freeze, a bigger Hint Pack, a 3-hour Triple XP: no code.

1. Web admin → Shop → **+ Add Item**, pick the type.
2. Fill the effect fields; each shows its allowed range.
3. Save. It works on every installed app straight away, because every effect
   is read from `effects` at use time.

| Type | Used in | Effect fields |
|---|---|---|
| `streak_freeze` | streak (applied automatically on one missed day) | `quantity` 1–10 |
| `double_xp` | every capped XP source: lessons, vocabulary review, games, challenges, reading/listening/video | `multiplier` 2–3, `duration_hours` 1–24 |
| `hint_pack` | lessons (adds hints to the active lesson) | `quantity` 1–20 |
| `heart_refill` | lessons (offered when hearts run out) | `hearts` 1–5 |
| `avatar` | profile | `avatar_url` |
| `bundle` | shop (opened at purchase: its items go straight into the inventory) | `pack`, one of `BUNDLE_PACKS` |
| `time_freeze`, `extra_time` | timed games | `seconds` |
| `extra_heart` | Hangman | `lives` 1–3 |
| `lucky_clover` | Fill Blank, Grammar Quiz, Matching | `chance` 0.05–0.9 |
| `score_multiplier` | all games but Hangman: multiplies that game's XP | `multiplier` 2–3 |
| `skip_token`, `reveal_hint`, `translate_hint`, `mistake_shield`, `pair_swap` | see `_GAMES_BY_POWERUP` | none / `mode` |

Double XP and Score Multiplier stack in a game up to `MAX_COMBINED_ITEM_MULTIPLIER`
(3) in `routes/games.py`. The 500 XP/day cap still applies.

A bundle is granted from `BUNDLE_PACKS` by catalog item **name**: renaming or
deleting a component stops that bundle from selling (no gems are taken). A new
pack or different contents is a code change.

## Adding a new type (a new mechanic): code in four places

1. **Registry** — an `ItemTypeSpec` in `ITEM_TYPE_REGISTRY` (category, where it
   is used, effect parameters with ranges). For a game power-up, add it to
   `_GAMES_BY_POWERUP` too.
2. **Backend handler** — a method in `ItemEffectsService.ITEM_HANDLERS`, or the
   game power-up path. `test_shop_item_registry.py` fails until both exist.
3. **App** — the effect itself (for a power-up: a `case` in each game's
   `_onPowerUpUsed`, the type in `gamePowerUpsFor`, an icon in
   `gamePowerUpIcons`, a caption under `games.fx.*` in all seven locales), and
   the type in `ShopItemEntity.appSupportedTypes`.
4. **Tests** — backend handler and validation; a widget test that the effect
   shows.

Until a release with step 3 is installed, that app hides the new type in the
shop. Nothing is sold that cannot be used.

## Item art

The app bundles one picture per catalog item in `flutter-app/assets/shop/`,
chosen by `shopItemAsset` from `item_type` and the amounts in `effects`, not by
name. An `icon_url` set by an admin (`/media/...` or http) wins over the bundled
picture. A new type needs a case there and a PNG (256px, under 60KB).

## Lesson hints

- Each lesson attempt has 3 free hints plus whatever Hint Packs added
  (`bonus_hints`).
- `POST /learning/attempts/{id}/hint` spends one hint and returns what it
  reveals (`app/services/lesson_hints.py`):
  - choice questions strike up to two wrong options, always leaving two;
  - typed answers show the first letter and the length;
  - sentence building shows the first word;
  - matching shows one pair;
  - true/false, free writing, speaking and flashcards have no hint.
- Asking again for the same question is free.
- The answer to that question earns 3 XP less, decided from
  `lesson_attempts.hinted_question_ids` rather than the client's `hint_used`
  flag.

## Item registry (from CLAUDE.md)

_Moved verbatim from `CLAUDE.md` on 2026-12-24: CLAUDE.md keeps the rule, this keeps the reason. Bracketed numbers are line ranges of `CLAUDE.md` at commit `c7bb6abf`._

[203-209]

- **Shop item types live in one list, `ITEM_TYPE_REGISTRY`** (`app/core/shop_catalog.py`).
  Admin create/update is refused (422) for a type or effect it does not know, the admin
  forms build from `GET /gamification/item-types`, and the app hides a type it has no code
  for (`ShopItemEntity.appSupportedTypes`). Double XP scales every capped XP source
  (`award_xp_transaction` looks it up; `apply_xp_boost` for lessons and reviews). Lesson
  hints are bought server-side (`POST /learning/attempts/{id}/hint`). How to add a variant
  or a new type: `docs/SHOP_ITEMS.md`.
