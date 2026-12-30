"""Game protocol 2: the server holds every answer and grades each attempt."""

# A session sends the client only what it needs to play. Each answer goes
# through `attempt`; an item is resolved once it is right or lost, and only
# then is its `reveal` returned. Completion grades from `outcomes`. Pure: each
# function takes `session_data` and returns an updated copy and the reply.

from __future__ import annotations

import hashlib
import random
from collections import Counter
from typing import Any

PROTOCOL = 2
# Wrong attempts are allowed until right: the learner rearranges, or tries
# another pairing. Nothing is revealed by a miss, up to a limit: unlimited
# free retries let a script enumerate arrangements to a perfect score.
RETRY_GAMES = frozenset({"word_scramble", "matching"})
MAX_RETRY_MISSES = 3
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


def _resolve(
    data: dict[str, Any], item: dict[str, Any], correct: bool, answer: str, *, answered: bool = True
) -> dict:
    outcomes = dict(data.get("outcomes") or {})
    outcomes[str(item["id"])] = {"correct": correct, "answer": answer, "answered": answered}
    data["outcomes"] = outcomes
    return {"resolved": True, "correct": correct, "reveal": item.get("reveal") or {}}


def _resolved(data: dict[str, Any], item: dict[str, Any]) -> dict | None:
    done = (data.get("outcomes") or {}).get(str(item["id"]))
    if done is None:
        return None
    result = {"resolved": True, "correct": done["correct"], "reveal": item.get("reveal") or {},
              "replayed": True}
    if str(item["id"]) in data.get("clover_rescues", []):
        result["rescued"] = True
    return result


def attempt(
    game_type: str, data: dict[str, Any], item_id: str, answer: str, *, attempt_id: str | None = None
) -> tuple[dict, dict]:
    """Grade one attempt. Returns (new session_data, result for the client)."""
    data = dict(data)
    item = _item(data, item_id)
    if (done := _resolved(data, item)) is not None:
        if game_type == "matching" and not done["correct"]:
            # Without the flag the app takes a resent last miss for a rescue of its own.
            done.setdefault("rescued", False)
        return data, done
    # A transport retry of a miss must not cost a second life, count a second
    # miss or finish the word. A deliberate resubmission has a new attempt ID.
    last = data.get("protected_attempt")
    if attempt_id and last and last["id"] == attempt_id:
        if (item_id, answer) != (last["item"], last["answer"]):
            raise PlayError("Attempt changed")
        return data, last["result"]

    def protected(result: dict) -> tuple[dict, dict]:
        if attempt_id and (result.get("shield_used") or game_type in RETRY_GAMES):
            data["protected_attempt"] = {
                "id": attempt_id, "item": item_id, "answer": answer, "result": result,
            }
        return data, result

    if game_type == "hangman":
        return protected(_guess_letter(data, item, answer))

    if _norm(answer) == _norm(item["answer"]):
        return data, _resolve(data, item, True, answer)
    # A Clover belongs to the next wrong attempt. Correct answers, skips
    # and timeouts leave it armed. A rescued pair must also leave the board.
    if game_type in {"grammar_quiz", "fill_blank", "matching"} and "active_clover" in data:
        if data.pop("active_clover"):
            data["clover_rescues"] = [*data.get("clover_rescues", []), item_id]
            result = _resolve(data, item, False, answer, answered=bool(_norm(answer)))
            return data, {**result, "rescued": True}
    if game_type in RETRY_GAMES:
        misses = dict(data.get("misses") or {})
        misses[item_id] = misses.get(item_id, 0) + 1
        data["misses"] = misses
        if misses[item_id] >= MAX_RETRY_MISSES:
            lost = _resolve(data, item, False, answer)
            if game_type == "matching":
                lost["rescued"] = False
            return data, lost
        miss = {"resolved": False, "correct": False}
        if game_type == "matching":
            # An earlier rescue may have succeeded even if its reply was lost.
            # Explicitly disallow a second client-side rescue on this miss.
            miss["rescued"] = False
        return protected(miss)
    if game_type == "spelling_bee" and data.get("shields", 0) > 0:
        data["shields"] -= 1
        return protected({"resolved": False, "correct": False, "shield_used": True})
    return data, _resolve(data, item, False, answer, answered=bool(_norm(answer)))


def reward_key(item: dict[str, Any]) -> str:
    """What an item teaches, the same in every game and session.

    Item ids cannot be used: quiz items are numbered per session. A word is the
    word itself (shared by scramble, spelling, hangman and matching); a question
    is its prompt, answer and sorted options.
    """
    if item.get("options") is not None:
        material = "|".join([
            _norm(item.get("prompt")), _norm(item.get("answer")),
            *sorted(_norm(o) for o in item["options"]),
        ])
        return "q:" + hashlib.sha1(material.encode("utf-8")).hexdigest()[:16]
    return "w:" + _norm((item.get("reveal") or {}).get("word") or item.get("answer"))


def decayed_xp(xp: int, times_paid: int) -> int:
    """The k-th payout of one item within a day: xp, xp/2, xp/4 ... then 0."""
    return max(0, xp) >> min(max(times_paid, 0), 31)


def give_up(data: dict[str, Any], item_id: str) -> tuple[dict, dict]:
    """Time ran out, the learner skipped or left: the item counts as missed."""
    data = dict(data)
    item = _item(data, item_id)
    if (done := _resolved(data, item)) is not None:
        return data, done
    return data, _resolve(data, item, False, "", answered=False)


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
    shield_used = False
    if letter not in state["guessed"]:
        state["guessed"].append(letter)
        if not hit:
            if data.get("shields", 0) > 0:
                data["shields"] -= 1
                shield_used = True
            else:
                state["misses"] += 1
    data["hangman"] = state
    return {**_hangman_view(data, item, state), "hit": hit, "shield_used": shield_used,
            "shield_active": bool(data.get("shields"))}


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
    # A retried level-3 hint must not reveal a second letter for one fee.
    if level == 3 and level in used:
        return data, _resolved(data, item) or _hangman_view(data, item, _hangman_state(data))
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


def validate_powerup_target(game: str, data: dict, item_id: str | None, item_type: str) -> None:
    """Refuse late requests before changing the session or inventory."""
    if game == "matching":
        remaining = sum(str(i["id"]) not in data.get("outcomes", {}) for i in data["expected_items"])
        if remaining == 0:
            raise PlayError("No pairs left")
        if remaining < 2 and item_type == "lucky_clover":
            raise PlayError("No wrong pair left to protect")
    elif not item_id or _resolved(data, _item(data, item_id)) is not None:
        raise PlayError("Choose an unanswered item")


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
        if data.get("shields", 0) > 0:
            raise PlayError("A shield is already active")
        data["shields"] = 1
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
        _resolve(data, item, True, str(item["answer"]), answered=False)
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


def answered_ids(data: dict[str, Any]) -> set[str]:
    """Items the learner answered themselves: the only ones that are evidence.

    An item never reached, given up, timed out, skipped or solved by a power-up
    still counts for the score, but says nothing about what the learner knows.
    """
    skipped = set(data.get("skipped_items") or [])
    return {
        item_id
        for item_id, done in (data.get("outcomes") or {}).items()
        # Sessions opened before `answered` existed: a give-up stored an empty answer.
        if item_id not in skipped
        and done.get("answered", bool(done.get("correct") or _norm(done.get("answer"))))
    }


def public(item: dict[str, Any]) -> dict[str, Any]:
    """An item as a protocol-2 client may see it before answering."""
    return {k: v for k, v in item.items() if k not in SECRET_KEYS}
