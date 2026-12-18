"""Game protocol 2: the server holds every answer and grades each attempt."""

# A session sends the client only what it needs to play. Each answer goes
# through `attempt`; an item is resolved once it is right or lost, and only
# then is its `reveal` returned. Completion grades from `outcomes`. Pure: each
# function takes `session_data` and returns an updated copy and the reply.

from __future__ import annotations

import random
from collections import Counter
from typing import Any

PROTOCOL = 2
# Wrong attempts are allowed until right: the learner rearranges, or tries
# another pairing. Nothing is revealed by a miss.
RETRY_GAMES = frozenset({"word_scramble", "matching"})
SECRET_KEYS = frozenset({
    "word", "pairs", "correct_answer", "explanation", "example_sentence",
    "vietnamese_translation", "grammar_tip", "match_text",
})


class PlayError(ValueError):
    """The request does not fit the session (unknown item, wrong game...)."""


def _norm(value: Any) -> str:
    return str(value or "").strip().casefold()


def _item(data: dict[str, Any], item_id: str) -> dict[str, Any]:
    for item in data.get("expected_items") or []:
        if str(item.get("id")) == item_id:
            return item
    raise PlayError("Unknown item")


def _letters(word: str) -> set[str]:
    return {c.casefold() for c in word if c.isalpha()}


def _resolve(data: dict[str, Any], item: dict[str, Any], correct: bool, answer: str) -> dict:
    outcomes = dict(data.get("outcomes") or {})
    outcomes[str(item["id"])] = {"correct": correct, "answer": answer}
    data["outcomes"] = outcomes
    return {"resolved": True, "correct": correct, "reveal": item.get("reveal") or {}}


def _resolved(data: dict[str, Any], item: dict[str, Any]) -> dict | None:
    done = (data.get("outcomes") or {}).get(str(item["id"]))
    if done is None:
        return None
    return {"resolved": True, "correct": done["correct"], "reveal": item.get("reveal") or {},
            "replayed": True}


def attempt(game_type: str, data: dict[str, Any], item_id: str, answer: str) -> tuple[dict, dict]:
    """Grade one attempt. Returns (new session_data, result for the client)."""
    data = dict(data)
    item = _item(data, item_id)
    if (done := _resolved(data, item)) is not None:
        return data, done
    if game_type == "hangman":
        return data, _guess_letter(data, item, answer)

    if _norm(answer) == _norm(item["answer"]):
        return data, _resolve(data, item, True, answer)
    if game_type in RETRY_GAMES:
        return data, {"resolved": False, "correct": False}
    if game_type == "spelling_bee" and data.get("shields", 0) > 0:
        data["shields"] -= 1
        return data, {"resolved": False, "correct": False, "shield_used": True}
    return data, _resolve(data, item, False, answer)


def give_up(data: dict[str, Any], item_id: str) -> tuple[dict, dict]:
    """Time ran out, the learner skipped or left: the item counts as missed."""
    data = dict(data)
    item = _item(data, item_id)
    if (done := _resolved(data, item)) is not None:
        return data, done
    return data, _resolve(data, item, False, "")


def _hangman_state(data: dict[str, Any]) -> dict[str, Any]:
    state = dict(data.get("hangman") or {"guessed": [], "misses": 0})
    state["guessed"] = list(state.get("guessed") or [])
    return state


def _hangman_view(data: dict[str, Any], item: dict[str, Any], state: dict[str, Any]) -> dict:
    word = str(item["answer"])
    guessed = set(state["guessed"])
    lives = int(data.get("max_lives", 6)) + int(data.get("extra_lives", 0))
    view = {
        "positions": {
            letter: [i for i, c in enumerate(word) if c.casefold() == letter]
            for letter in guessed
        },
        "misses": state["misses"],
        "lives": lives,
        "resolved": False,
        "correct": False,
    }
    if _letters(word) <= guessed:
        view.update(_resolve(data, item, True, word))
    elif state["misses"] >= lives:
        view.update(_resolve(data, item, False, ""))
    return view


def _guess_letter(data: dict[str, Any], item: dict[str, Any], letter: str) -> dict:
    letter = _norm(letter)
    if len(letter) != 1 or not letter.isalpha():
        raise PlayError("Guess one letter")
    state = _hangman_state(data)
    hit = letter in _letters(str(item["answer"]))
    if letter not in state["guessed"]:
        state["guessed"].append(letter)
        if not hit:
            if data.get("shields", 0) > 0:
                data["shields"] -= 1
            else:
                state["misses"] += 1
    data["hangman"] = state
    return {**_hangman_view(data, item, state), "hit": hit}


def reveal_letter(data: dict[str, Any], item_id: str, rng: random.Random) -> tuple[dict, dict]:
    """Hangman's paid hint 3 and its reveal_hint power-up: one unguessed letter."""
    data = dict(data)
    item = _item(data, item_id)
    if (done := _resolved(data, item)) is not None:
        return data, done
    state = _hangman_state(data)
    hidden = sorted(_letters(str(item["answer"])) - set(state["guessed"]))
    if hidden:
        state["guessed"].append(rng.choice(hidden))
    data["hangman"] = state
    return data, _hangman_view(data, item, state)


def hangman_hint(data: dict[str, Any], item_id: str, level: int, rng: random.Random) -> tuple[dict, dict]:
    """Hint 2 (the definition) or hint 3 (a letter); each is charged once at completion."""
    if level not in (2, 3):
        raise PlayError("Unknown hint")
    data = dict(data)
    item = _item(data, item_id)
    used = list(data.get("hints_used_levels") or [])
    if level not in used:
        used.append(level)
    data["hints_used_levels"] = used
    if level == 2:
        return data, {"definition": (item.get("reveal") or {}).get("definition", "")}
    return reveal_letter(data, item_id, rng)


def hint_penalty(data: dict[str, Any]) -> int:
    costs = list(data.get("hint_costs") or [])
    return sum(costs[level - 2] for level in data.get("hints_used_levels") or []
               if 0 <= level - 2 < len(costs))


def _scramble_reveal(
    data: dict, item_id: str, word: str, slots: list[str | None] | None
) -> dict:
    """Reveal one gap, or repair a full incorrect board. Never grade the snapshot."""
    # Keep the old integer counter readable during a rolling backend update.
    reveals = dict(data.get("revealed_positions") or {})
    legacy_count = (data.get("reveals") or {}).get(item_id, 0)
    shown = set(reveals.get(item_id, [])) | set(range(legacy_count))
    word = word.upper()
    board: list[str | None] = [None] * len(word)
    if slots is not None:
        board = [tile.upper() if tile is not None else None for tile in slots]
        placed = Counter(tile for tile in board if tile is not None)
        if len(board) != len(word) or placed - Counter(word):
            raise PlayError("Invalid Word Scramble tiles")
    else:
        # Older clients send no board and only know sequential reveals.
        for i in shown:
            board[i] = word[i]

    candidates = [i for i, letter in enumerate(word) if board[i] != letter]
    if not candidates:
        raise PlayError("Every letter is already shown")
    # A lost response can leave a paid tile missing. Restore it for free
    # before offering a new letter, even if the board has since changed.
    missing = next((i for i in candidates if i in shown), None)
    position = missing if missing is not None else next(
        (i for i in candidates if board[i] is None), candidates[0]
    )
    letter = word[position]
    reveal = {"position": position, "letter": letter}
    if board.count(letter) == word.count(letter):
        # All copies are on the board. Move a misplaced copy, preserving even
        # manually placed correct duplicates (e.g. the first O of ENORMOUS).
        reveal["source_position"] = next(i for i in candidates if board[i] == letter)
    if missing is not None:
        return {"reveal": reveal, "replayed": True}
    reveals[item_id] = sorted(shown | {position})
    data["revealed_positions"] = reveals
    return {"reveal": reveal}


def apply_powerup(
    game_type: str,
    data: dict[str, Any],
    item_type: str,
    item_id: str | None,
    rng: random.Random,
    effects: dict[str, Any] | None = None,
    *,
    scramble_slots: list[str | None] | None = None,
) -> tuple[dict, dict]:
    """A power-up's effect here: (new session_data, extra effects for the client)."""
    # Timer power-ups (extra_time, time_freeze) have no server state.
    data = dict(data)
    if scramble_slots is not None and (game_type != "word_scramble" or item_type != "reveal_hint"):
        raise PlayError("Unexpected Word Scramble tiles")
    if item_type == "mistake_shield":
        data["shields"] = data.get("shields", 0) + 1
        return data, {}
    if item_type == "extra_heart":
        # The shop item says how many (admins may set 1-3); the app adds the same.
        data["extra_lives"] = data.get("extra_lives", 0) + int((effects or {}).get("lives", 1))
        return data, {}
    if item_type == "pair_swap":
        open_items = [i for i in data.get("expected_items") or []
                      if str(i["id"]) not in (data.get("outcomes") or {})]
        if not open_items:
            raise PlayError("Nothing left to match")
        item = rng.choice(open_items)
        _resolve(data, item, True, str(item["answer"]))
        return data, {"pair": {"word_id": str(item["id"]), "match_text": item["answer"]}}
    if item_type not in {"reveal_hint", "translate_hint"}:
        return data, {}
    if not item_id:
        raise PlayError("Choose the item to use it on")
    item = _item(data, item_id)
    if _resolved(data, item) is not None:
        raise PlayError("Item already resolved")
    if item_type == "translate_hint":
        translated = data.get("translated_items") or []
        translation = (item.get("reveal") or {}).get("vietnamese_translation") or ""
        if not translation.strip():
            # Refused, so the item is not spent on an empty box.
            raise PlayError("No translation for this word")
        if item_id in translated:
            return data, {"translation": translation, "replayed": True}
        data["translated_items"] = [*translated, item_id]
        return data, {"translation": translation}
    if game_type == "hangman":
        data, view = reveal_letter(data, item_id, rng)
        return data, {"hangman": view}
    if game_type == "word_scramble":
        return data, _scramble_reveal(data, item_id, str(item["answer"]), scramble_slots)
    if game_type in {"fill_blank", "grammar_quiz"}:
        eliminated = dict(data.get("eliminated_options") or {})
        if item_id in eliminated:
            return data, {"eliminate": eliminated[item_id], "replayed": True}
        wrong = list(dict.fromkeys(
            o for o in item.get("options") or [] if _norm(o) and _norm(o) != _norm(item["answer"])
        ))
        if len(wrong) < 2:
            raise PlayError("No more choices to eliminate")
        eliminated[item_id] = rng.sample(wrong, min(2, len(wrong) - 1))
        data["eliminated_options"] = eliminated
        return data, {"eliminate": eliminated[item_id]}
    raise PlayError("This power-up has no effect here")


def graded_answers(data: dict[str, Any]) -> list[dict[str, str]]:
    """What completion scores: the server's own outcomes, never client answers."""
    outcomes = data.get("outcomes") or {}
    answers = []
    for item in data.get("expected_items") or []:
        done = outcomes.get(str(item["id"])) or {}
        answers.append({
            "id": str(item["id"]),
            "answer": str(item["answer"]) if done.get("correct") else str(done.get("answer") or ""),
        })
    return answers


def public(item: dict[str, Any]) -> dict[str, Any]:
    """An item as a protocol-2 client may see it before answering."""
    return {k: v for k, v in item.items() if k not in SECRET_KEYS}
