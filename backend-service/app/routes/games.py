"""Game API routes.

The monolithic router remains the registered implementation. Game constants,
content endpoints, and scoring endpoints intentionally live here together.
"""

import logging
import math
import random
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Annotated, Callable, Optional, List

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import select, func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.services import game_play_service as game_play
from app.crud.games import (
    GAME_SESSION_TTL_SECONDS,
    create_game_session,
    get_game_session_for_update,
)
from app.clients.ai_service_client import AIServiceClient
from app.services.audio_rate_limit import enforce_tts_rate_limit
from app.models.user import User
from app.models.games import GameSession, GameWord
from app.schemas.games import (
    GameAttemptRequest,
    GameItemRequest,
    GameSessionCompleteRequest,
    GameSessionCompleteResponse,
    HangmanHintRequest,
)
from app.services.game_scoring_service import (
    GameScoringError,
    score_game,
)
from app.services.learner_error_service import record_learner_error
from app.services.mistake_notebook_service import game_mistake_entry, upsert_mistake
from app.services.game_fsrs_service import (
    record_game_grammar_lapse,
    record_game_vocab_lapse,
)
from app.services.item_effects_service import ItemEffectsService
from app.services.xp_service import (
    award_xp_transaction,
    get_existing_xp_award,
    invalidate_reward_caches,
    lock_reward_user,
)
from app.services import check_achievements_for_user, unit_milestones
from app.services.streak_service import update_user_streak
from app.services.proficiency_service import ProficiencyService
from app.schemas.proficiency import GradedBatch, ProficiencyLevel
from app.services.exercise_evidence import record_exercise_results_for_user

logger = logging.getLogger(__name__)



# Ceiling for Double XP x Score Multiplier on one game.
MAX_COMBINED_ITEM_MULTIPLIER = 3.0


def combined_item_multiplier(xp_boost: float, session_data: dict) -> float:
    """Double XP and this session's Score Multiplier stack, up to a ceiling,
    so two 2x items cannot quadruple a game."""
    score_multiplier = max(1, session_data.get("score_multiplier", 1) or 1)
    return min(MAX_COMBINED_ITEM_MULTIPLIER, max(1.0, xp_boost) * score_multiplier)

router = APIRouter(prefix="/games", tags=["Games"])

def _session_id(session) -> str:
    return str(session.id)

# ── CEFR Timer / XP Config ────────────────────────────────────────────────────

TIMER_BY_LEVEL = {
    "A1": 90, "A2": 90,
    "B1": 60, "B2": 60,
    "C1": 45, "C2": 45,
}

XP_BY_LEVEL = {
    "A1": 10, "A2": 10,
    "B1": 15, "B2": 20,
    "C1": 25, "C2": 30,
}

VALID_CEFR_LEVELS = {"A1", "A2", "B1", "B2", "C1", "C2"}

# ── Embedded Seed Words ───────────────────────────────────────────────────────
# Used to auto-seed the DB and supplement sparse Word Scramble levels.

GAME_WORDS_SEED = [
    # ── A1 ───────────────────────────────────────────────────────────────────
    {"word": "cat",    "definition": "A small furry animal kept as a pet",            "hint": "Common house pet",                    "cefr_level": "A1", "category": "animals",    "letter_count": 3,  "xp_value": 5,  "ipa_pronunciation": "/kæt/",              "example_sentence": "The cat sat on the mat.",                "synonyms": ["kitten"],              "vietnamese_translation": "con mèo"},
    {"word": "dog",    "definition": "A domestic animal often kept as a pet",          "hint": "Man's best friend",                   "cefr_level": "A1", "category": "animals",    "letter_count": 3,  "xp_value": 5,  "ipa_pronunciation": "/dɒɡ/",              "example_sentence": "My dog likes to play fetch.",            "synonyms": ["puppy"],               "vietnamese_translation": "con chó"},
    {"word": "book",   "definition": "A set of printed pages bound together",          "hint": "You read it",                         "cefr_level": "A1", "category": "objects",    "letter_count": 4,  "xp_value": 5,  "ipa_pronunciation": "/bʊk/",              "example_sentence": "I read a book every night.",             "synonyms": ["volume"],              "vietnamese_translation": "quyển sách"},
    {"word": "house",  "definition": "A building where people live",                   "hint": "A place where you live",              "cefr_level": "A1", "category": "home",       "letter_count": 5,  "xp_value": 8,  "ipa_pronunciation": "/haʊs/",             "example_sentence": "We live in a big house.",                "synonyms": ["home", "dwelling"],    "vietnamese_translation": "ngôi nhà"},
    {"word": "apple",  "definition": "A round fruit with red or green skin",           "hint": "A common fruit",                      "cefr_level": "A1", "category": "food",       "letter_count": 5,  "xp_value": 8,  "ipa_pronunciation": "/ˈæpl/",             "example_sentence": "She eats an apple every day.",           "synonyms": [],                      "vietnamese_translation": "quả táo"},
    {"word": "water",  "definition": "A clear liquid that we drink",                   "hint": "You drink this every day",            "cefr_level": "A1", "category": "food",       "letter_count": 5,  "xp_value": 8,  "ipa_pronunciation": "/ˈwɔːtər/",          "example_sentence": "Drink eight glasses of water a day.",    "synonyms": ["liquid"],              "vietnamese_translation": "nước"},
    {"word": "school", "definition": "A place where children go to learn",             "hint": "Where students study",               "cefr_level": "A1", "category": "education",  "letter_count": 6,  "xp_value": 8,  "ipa_pronunciation": "/skuːl/",             "example_sentence": "The school opens at eight o'clock.",     "synonyms": ["academy"],             "vietnamese_translation": "trường học"},
    {"word": "happy",  "definition": "Feeling or showing pleasure",                    "hint": "Opposite of sad",                     "cefr_level": "A1", "category": "emotions",   "letter_count": 5,  "xp_value": 8,  "ipa_pronunciation": "/ˈhæpi/",            "example_sentence": "I am happy to meet you.",                "synonyms": ["glad", "joyful"],      "vietnamese_translation": "vui vẻ"},
    {"word": "chair",  "definition": "A piece of furniture to sit on",                 "hint": "You sit on this",                     "cefr_level": "A1", "category": "home",       "letter_count": 5,  "xp_value": 8,  "ipa_pronunciation": "/tʃeər/",            "example_sentence": "Please take a chair and sit down.",      "synonyms": ["seat"],                "vietnamese_translation": "cái ghế"},
    {"word": "bread",  "definition": "A food made from flour and baked",               "hint": "A staple food",                       "cefr_level": "A1", "category": "food",       "letter_count": 5,  "xp_value": 8,  "ipa_pronunciation": "/bred/",              "example_sentence": "I had bread and butter for breakfast.",  "synonyms": [],                      "vietnamese_translation": "bánh mì"},
    {"word": "table",  "definition": "A piece of furniture with a flat top and legs",  "hint": "You eat meals at this",               "cefr_level": "A1", "category": "home",       "letter_count": 5,  "xp_value": 8,  "ipa_pronunciation": "/ˈteɪbl/",           "example_sentence": "Put the books on the table.",            "synonyms": ["desk"],                "vietnamese_translation": "cái bàn"},
    {"word": "car",    "definition": "A motor vehicle with four wheels",               "hint": "A common means of transport",         "cefr_level": "A1", "category": "transport",  "letter_count": 3,  "xp_value": 5,  "ipa_pronunciation": "/kɑːr/",             "example_sentence": "He drives his car to work.",             "synonyms": ["automobile"],          "vietnamese_translation": "xe ô tô"},
    # ── A2 ───────────────────────────────────────────────────────────────────
    {"word": "travel",   "definition": "To go from one place to another",               "hint": "What tourists do",                    "cefr_level": "A2", "category": "travel",     "letter_count": 6,  "xp_value": 10, "ipa_pronunciation": "/ˈtrævl/",           "example_sentence": "She loves to travel around Asia.",       "synonyms": ["journey", "trip"],     "vietnamese_translation": "du lịch"},
    {"word": "garden",   "definition": "An area of land for growing plants",            "hint": "You grow flowers here",               "cefr_level": "A2", "category": "home",       "letter_count": 6,  "xp_value": 10, "ipa_pronunciation": "/ˈɡɑːdn/",          "example_sentence": "My grandmother has a beautiful garden.", "synonyms": ["yard"],                "vietnamese_translation": "khu vườn"},
    {"word": "family",   "definition": "A group of related people living together",     "hint": "Parents and children",               "cefr_level": "A2", "category": "people",     "letter_count": 6,  "xp_value": 10, "ipa_pronunciation": "/ˈfæmɪli/",         "example_sentence": "My family gathers every Sunday.",        "synonyms": ["relatives"],           "vietnamese_translation": "gia đình"},
    {"word": "kitchen",  "definition": "A room where food is prepared",                 "hint": "You cook here",                       "cefr_level": "A2", "category": "home",       "letter_count": 7,  "xp_value": 10, "ipa_pronunciation": "/ˈkɪtʃɪn/",         "example_sentence": "She is cooking in the kitchen.",         "synonyms": [],                      "vietnamese_translation": "nhà bếp"},
    {"word": "museum",   "definition": "A building displaying objects of history or art","hint": "A cultural place to visit",           "cefr_level": "A2", "category": "travel",     "letter_count": 6,  "xp_value": 10, "ipa_pronunciation": "/mjuːˈziːəm/",       "example_sentence": "We visited the natural history museum.", "synonyms": ["gallery"],             "vietnamese_translation": "bảo tàng"},
    {"word": "weather",  "definition": "The climate conditions at a given time",        "hint": "Rain, sun, or snow",                  "cefr_level": "A2", "category": "nature",     "letter_count": 7,  "xp_value": 10, "ipa_pronunciation": "/ˈweðər/",           "example_sentence": "The weather today is very cold.",        "synonyms": ["climate"],             "vietnamese_translation": "thời tiết"},
    {"word": "healthy",  "definition": "In good physical condition",                    "hint": "The opposite of sick",                "cefr_level": "A2", "category": "health",     "letter_count": 7,  "xp_value": 10, "ipa_pronunciation": "/ˈhelθi/",           "example_sentence": "Eating vegetables keeps you healthy.",   "synonyms": ["fit", "well"],         "vietnamese_translation": "khỏe mạnh"},
    {"word": "library",  "definition": "A building where books are kept for public use","hint": "Borrow books here",                    "cefr_level": "A2", "category": "education",  "letter_count": 7,  "xp_value": 10, "ipa_pronunciation": "/ˈlaɪbrəri/",        "example_sentence": "She goes to the library every week.",    "synonyms": [],                      "vietnamese_translation": "thư viện"},
    # ── B1 ───────────────────────────────────────────────────────────────────
    {"word": "adventure",    "definition": "An exciting experience or undertaking",          "hint": "Something exciting",               "cefr_level": "B1", "category": "travel",     "letter_count": 9,  "xp_value": 15, "ipa_pronunciation": "/ədˈventʃər/",       "example_sentence": "Life is a great adventure.",             "synonyms": ["expedition"],                    "vietnamese_translation": "cuộc phiêu lưu"},
    {"word": "knowledge",    "definition": "Information and skills acquired through experience","hint": "What you gain by learning",     "cefr_level": "B1", "category": "education",  "letter_count": 9,  "xp_value": 15, "ipa_pronunciation": "/ˈnɒlɪdʒ/",         "example_sentence": "Knowledge is power.",                    "synonyms": ["wisdom", "understanding"],       "vietnamese_translation": "kiến thức"},
    {"word": "necessary",    "definition": "Needed or required",                              "hint": "Cannot be done without",           "cefr_level": "B1", "category": "adjectives", "letter_count": 9,  "xp_value": 15, "ipa_pronunciation": "/ˈnesəseri/",        "example_sentence": "It is necessary to wear a helmet.",      "synonyms": ["essential", "required"],         "vietnamese_translation": "cần thiết"},
    {"word": "environment",  "definition": "The natural world around us",                    "hint": "Nature and surroundings",          "cefr_level": "B1", "category": "nature",     "letter_count": 11, "xp_value": 18, "ipa_pronunciation": "/ɪnˈvaɪrənmənt/",    "example_sentence": "We must protect the environment.",       "synonyms": ["surroundings", "nature"],        "vietnamese_translation": "môi trường"},
    {"word": "government",   "definition": "The group of people who control a country",      "hint": "Rules a country",                  "cefr_level": "B1", "category": "society",    "letter_count": 10, "xp_value": 18, "ipa_pronunciation": "/ˈɡʌvərnmənt/",      "example_sentence": "The government raised taxes.",           "synonyms": ["administration", "authority"],   "vietnamese_translation": "chính phủ"},
    {"word": "education",    "definition": "The process of teaching and learning",           "hint": "What schools provide",             "cefr_level": "B1", "category": "education",  "letter_count": 9,  "xp_value": 15, "ipa_pronunciation": "/ˌedʒʊˈkeɪʃn/",      "example_sentence": "Education is the key to success.",       "synonyms": ["schooling", "training"],         "vietnamese_translation": "giáo dục"},
    {"word": "beautiful",    "definition": "Pleasing the senses or mind aesthetically",      "hint": "Very attractive",                  "cefr_level": "B1", "category": "adjectives", "letter_count": 9,  "xp_value": 15, "ipa_pronunciation": "/ˈbjuːtɪfl/",        "example_sentence": "What a beautiful sunset!",               "synonyms": ["gorgeous", "lovely"],            "vietnamese_translation": "đẹp"},
    {"word": "successful",   "definition": "Achieving a desired goal or result",             "hint": "Having achieved your goals",       "cefr_level": "B1", "category": "adjectives", "letter_count": 10, "xp_value": 18, "ipa_pronunciation": "/səkˈsesfʊl/",       "example_sentence": "She became a successful author.",        "synonyms": ["accomplished", "prosperous"],    "vietnamese_translation": "thành công"},
    # ── B2 ───────────────────────────────────────────────────────────────────
    {"word": "enormous",      "definition": "Extremely large in size or amount",             "hint": "Very big",                         "cefr_level": "B2", "category": "adjectives", "letter_count": 8,  "xp_value": 20, "ipa_pronunciation": "/ɪˈnɔːməs/",        "example_sentence": "An enormous crowd gathered outside.",    "synonyms": ["huge", "gigantic", "vast"],       "vietnamese_translation": "khổng lồ"},
    {"word": "purchase",      "definition": "To buy something",                              "hint": "To acquire by paying",             "cefr_level": "B2", "category": "business",   "letter_count": 8,  "xp_value": 20, "ipa_pronunciation": "/ˈpɜːtʃəs/",        "example_sentence": "I need to purchase a new laptop.",       "synonyms": ["buy", "acquire"],                "vietnamese_translation": "mua"},
    {"word": "ancient",       "definition": "Very old, belonging to the distant past",       "hint": "From long ago",                    "cefr_level": "B2", "category": "history",    "letter_count": 7,  "xp_value": 20, "ipa_pronunciation": "/ˈeɪnʃənt/",        "example_sentence": "They explored the ancient ruins.",       "synonyms": ["old", "archaic"],                "vietnamese_translation": "cổ đại"},
    {"word": "journey",       "definition": "An act of traveling from one place to another", "hint": "A long trip",                      "cefr_level": "B2", "category": "travel",     "letter_count": 7,  "xp_value": 20, "ipa_pronunciation": "/ˈdʒɜːni/",         "example_sentence": "The journey took over ten hours.",       "synonyms": ["trip", "voyage"],                "vietnamese_translation": "hành trình"},
    {"word": "accomplish",    "definition": "To achieve or complete something successfully", "hint": "To reach a goal",                  "cefr_level": "B2", "category": "verbs",      "letter_count": 10, "xp_value": 20, "ipa_pronunciation": "/əˈkɒmplɪʃ/",       "example_sentence": "She accomplished her dream.",            "synonyms": ["achieve", "fulfill"],            "vietnamese_translation": "hoàn thành"},
    {"word": "accommodation", "definition": "A place to stay such as a room or house",      "hint": "Where you stay when travelling",   "cefr_level": "B2", "category": "travel",     "letter_count": 13, "xp_value": 25, "ipa_pronunciation": "/əˌkɒməˈdeɪʃn/",    "example_sentence": "The hotel accommodation was excellent.", "synonyms": ["lodging", "housing"],            "vietnamese_translation": "chỗ ở"},
    # ── C1 ───────────────────────────────────────────────────────────────────
    {"word": "sophisticated", "definition": "Having refined knowledge or tastes",            "hint": "Cultured and worldly",             "cefr_level": "C1", "category": "adjectives", "letter_count": 13, "xp_value": 30, "ipa_pronunciation": "/səˈfɪstɪkeɪtɪd/",  "example_sentence": "Her taste in art is very sophisticated.","synonyms": ["refined", "worldly"],            "vietnamese_translation": "tinh tế"},
    {"word": "unprecedented", "definition": "Never done or known before",                    "hint": "Totally new and unique",           "cefr_level": "C1", "category": "adjectives", "letter_count": 13, "xp_value": 30, "ipa_pronunciation": "/ʌnˈpresɪdentɪd/",  "example_sentence": "The storm caused unprecedented damage.", "synonyms": ["unheard-of", "novel"],           "vietnamese_translation": "chưa từng có"},
    {"word": "conscientious", "definition": "Wishing to do one's work or duty well",        "hint": "Careful and thorough",             "cefr_level": "C1", "category": "adjectives", "letter_count": 13, "xp_value": 30, "ipa_pronunciation": "/ˌkɒnʃiˈenʃəs/",    "example_sentence": "She is a conscientious worker.",         "synonyms": ["diligent", "thorough"],          "vietnamese_translation": "tận tâm"},
    {"word": "ambiguous",     "definition": "Open to more than one interpretation",         "hint": "Can mean more than one thing",     "cefr_level": "C1", "category": "adjectives", "letter_count": 9,  "xp_value": 25, "ipa_pronunciation": "/æmˈbɪɡjuəs/",      "example_sentence": "The contract clause was ambiguous.",     "synonyms": ["unclear", "vague"],              "vietnamese_translation": "mơ hồ"},
    {
        "word": "meticulous",
        "definition": "Showing great care for small details",
        "hint": "Very careful about details",
        "cefr_level": "C1",
        "category": "adjectives",
        "letter_count": 10,
        "xp_value": 25,
        "ipa_pronunciation": None,
        "example_sentence": "She kept meticulous records of every experiment.",
        "synonyms": ["thorough"],
        "vietnamese_translation": "tỉ mỉ",
    },
    # ── C2 ───────────────────────────────────────────────────────────────────
    {
        "word": "intransigent",
        "definition": "Unwilling to change one's views or agree to a compromise",
        "hint": "Refusing to compromise",
        "cefr_level": "C2",
        "category": "adjectives",
        "letter_count": 12,
        "xp_value": 30,
        "ipa_pronunciation": None,
        "example_sentence": "The negotiators remained intransigent.",
        "synonyms": ["inflexible"],
        "vietnamese_translation": "không chịu nhượng bộ",
    },
    {
        "word": "perspicacious",
        "definition": "Able to understand things quickly and accurately",
        "hint": "Showing keen judgment",
        "cefr_level": "C2",
        "category": "adjectives",
        "letter_count": 13,
        "xp_value": 30,
        "ipa_pronunciation": None,
        "example_sentence": "Her perspicacious analysis exposed an overlooked assumption.",
        "synonyms": ["perceptive"],
        "vietnamese_translation": "sắc sảo",
    },
    {
        "word": "recalcitrant",
        "definition": "Stubbornly resisting rules or authority",
        "hint": "Defiant toward authority",
        "cefr_level": "C2",
        "category": "adjectives",
        "letter_count": 12,
        "xp_value": 30,
        "ipa_pronunciation": None,
        "example_sentence": "Several recalcitrant members refused to follow the new rules.",
        "synonyms": ["defiant"],
        "vietnamese_translation": "ngoan cố",
    },
    {
        "word": "obfuscate",
        "definition": "To make something deliberately difficult to understand",
        "hint": "Make the meaning unclear",
        "cefr_level": "C2",
        "category": "verbs",
        "letter_count": 9,
        "xp_value": 30,
        "ipa_pronunciation": None,
        "example_sentence": "Technical jargon can obfuscate a simple argument.",
        "synonyms": ["obscure"],
        "vietnamese_translation": "làm tối nghĩa",
    },
    {
        "word": "vicissitude",
        "definition": "An unexpected change in circumstances, especially an unwelcome one",
        "hint": "An unforeseen reversal",
        "cefr_level": "C2",
        "category": "nouns",
        "letter_count": 11,
        "xp_value": 30,
        "ipa_pronunciation": None,
        "example_sentence": "The small company survived every vicissitude of the market.",
        "synonyms": ["upheaval"],
        "vietnamese_translation": "sự thăng trầm",
    },
]

# ── Hangman Fallback Words ─────────────────────────────────────────────────────
# Used when the game_words table is completely empty.

HANGMAN_FALLBACK_WORDS = [
    {"word": "cat",     "category": "animals",   "hint": "Common house pet",            "definition": "A small furry animal kept as a pet",             "letter_count": 3,  "xp_value": 5,  "cefr_level": "A1"},
    {"word": "book",    "category": "objects",   "hint": "You read it",                 "definition": "A set of printed pages bound together",           "letter_count": 4,  "xp_value": 5,  "cefr_level": "A1"},
    {"word": "apple",   "category": "food",      "hint": "A red or green fruit",        "definition": "A round fruit with red or green skin",            "letter_count": 5,  "xp_value": 8,  "cefr_level": "A1"},
    {"word": "school",  "category": "education", "hint": "Where students go to learn",  "definition": "A place where children go to learn",              "letter_count": 6,  "xp_value": 8,  "cefr_level": "A1"},
    {"word": "garden",  "category": "home",      "hint": "Outdoor area with plants",    "definition": "An area of land for growing plants",              "letter_count": 6,  "xp_value": 10, "cefr_level": "A2"},
    {"word": "travel",  "category": "travel",    "hint": "What tourists do",            "definition": "To go from one place to another",                 "letter_count": 6,  "xp_value": 10, "cefr_level": "A2"},
    {"word": "museum",  "category": "travel",    "hint": "Cultural place to visit",     "definition": "A building displaying objects of history or art", "letter_count": 6,  "xp_value": 10, "cefr_level": "A2"},
    {"word": "journey", "category": "travel",    "hint": "A long trip",                 "definition": "An act of traveling from one place to another",   "letter_count": 7,  "xp_value": 20, "cefr_level": "B2"},
]

# ── Fill in the Blank Question Bank ───────────────────────────────────────────
# Completely separate from the grammar quiz bank.
# Topics per level:
#   A1 → present simple, to be, possessives
#   A2 → past simple, going to
#   B1 → present perfect, modals
#   B2 → passive, conditionals
#
# Each entry: sentence (with '___'), options (4), correct_answer (str),
#             grammar_tip, cefr_level

FILL_BLANK_BANK: dict = {
    "A1": [
        {
            "sentence": "She ___ a teacher.",
            "options": ["is", "are", "am", "be"],
            "correct_answer": "is",
            "grammar_tip": "To be: I am / You are / He/She/It is.",
            "cefr_level": "A1",
        },
        {
            "sentence": "I ___ from Vietnam.",
            "options": ["am", "is", "are", "be"],
            "correct_answer": "am",
            "grammar_tip": "To be: always use 'am' with 'I'.",
            "cefr_level": "A1",
        },
        {
            "sentence": "They ___ students.",
            "options": ["are", "is", "am", "be"],
            "correct_answer": "are",
            "grammar_tip": "To be: They/We/You are (plural subjects).",
            "cefr_level": "A1",
        },
        {
            "sentence": "He ___ to school every day.",
            "options": ["goes", "go", "going", "gone"],
            "correct_answer": "goes",
            "grammar_tip": "Present Simple: He/She/It + verb + -s/-es.",
            "cefr_level": "A1",
        },
        {
            "sentence": "We ___ tennis on weekends.",
            "options": ["play", "plays", "playing", "played"],
            "correct_answer": "play",
            "grammar_tip": "Present Simple: I/You/We/They + base verb (no -s).",
            "cefr_level": "A1",
        },
        {
            "sentence": "___ you like coffee?",
            "options": ["Do", "Does", "Did", "Are"],
            "correct_answer": "Do",
            "grammar_tip": "Yes/No questions: Do + I/you/we/they + base verb?",
            "cefr_level": "A1",
        },
        {
            "sentence": "This is ___ book.",
            "options": ["my", "me", "I", "mine"],
            "correct_answer": "my",
            "grammar_tip": "Possessive adjectives: my, your, his, her, its, our, their.",
            "cefr_level": "A1",
        },
        {
            "sentence": "That bag is ___.",
            "options": ["hers", "her", "she", "herself"],
            "correct_answer": "hers",
            "grammar_tip": "Possessive pronouns: mine, yours, his, hers, ours, theirs.",
            "cefr_level": "A1",
        },
        {
            "sentence": "I have ___ apple.",
            "options": ["an", "a", "the", "—"],
            "correct_answer": "an",
            "grammar_tip": "Use 'an' before vowel sounds (a, e, i, o, u).",
            "cefr_level": "A1",
        },
        {
            "sentence": "She doesn't ___ football.",
            "options": ["like", "likes", "liked", "liking"],
            "correct_answer": "like",
            "grammar_tip": "After doesn't/don't, always use the base form of the verb.",
            "cefr_level": "A1",
        },
        {
            "sentence": "There ___ a cat on the chair.",
            "options": ["is", "are", "am", "be"],
            "correct_answer": "is",
            "grammar_tip": "There is (singular noun) / There are (plural noun).",
            "cefr_level": "A1",
        },
        {
            "sentence": "___ coat is this?",
            "options": ["Whose", "Who", "Which", "What"],
            "correct_answer": "Whose",
            "grammar_tip": "'Whose' asks about ownership of something.",
            "cefr_level": "A1",
        },
        {
            "sentence": "The cat drinks ___ milk.",
            "options": ["its", "it", "their", "his"],
            "correct_answer": "its",
            "grammar_tip": "Use 'its' (no apostrophe) for an animal or thing.",
            "cefr_level": "A1",
        },
        {
            "sentence": "He ___ a doctor.",
            "options": ["is", "are", "am", "be"],
            "correct_answer": "is",
            "grammar_tip": "To be: He/She/It is (3rd person singular).",
            "cefr_level": "A1",
        },
    ],
    "A2": [
        {
            "sentence": "She ___ her homework yesterday.",
            "options": ["did", "do", "does", "done"],
            "correct_answer": "did",
            "grammar_tip": "Past Simple: use 'did' as auxiliary in questions/negatives.",
            "cefr_level": "A2",
        },
        {
            "sentence": "I ___ to Paris last year.",
            "options": ["went", "go", "gone", "going"],
            "correct_answer": "went",
            "grammar_tip": "Past Simple of 'go' is the irregular form 'went'.",
            "cefr_level": "A2",
        },
        {
            "sentence": "He ___ TV all evening.",
            "options": ["watched", "watch", "watching", "watches"],
            "correct_answer": "watched",
            "grammar_tip": "Past Simple regular verbs: base verb + -ed.",
            "cefr_level": "A2",
        },
        {
            "sentence": "We ___ not eat out last night.",
            "options": ["did", "do", "does", "were"],
            "correct_answer": "did",
            "grammar_tip": "Negative Past Simple: did not (didn't) + base verb.",
            "cefr_level": "A2",
        },
        {
            "sentence": "She ___ going to visit her parents next Sunday.",
            "options": ["is", "are", "am", "be"],
            "correct_answer": "is",
            "grammar_tip": "Be going to: am/is/are + going to + base verb (future plan).",
            "cefr_level": "A2",
        },
        {
            "sentence": "They ___ going to study tonight.",
            "options": ["are", "is", "am", "be"],
            "correct_answer": "are",
            "grammar_tip": "Be going to with plural subject: They/We/You are going to.",
            "cefr_level": "A2",
        },
        {
            "sentence": "I ___ going to cook dinner later.",
            "options": ["am", "is", "are", "be"],
            "correct_answer": "am",
            "grammar_tip": "Be going to: I am going to.",
            "cefr_level": "A2",
        },
        {
            "sentence": "___ you at school yesterday?",
            "options": ["Were", "Was", "Are", "Did"],
            "correct_answer": "Were",
            "grammar_tip": "Past of 'to be': I/He/She/It was; You/We/They were.",
            "cefr_level": "A2",
        },
        {
            "sentence": "The film ___ very long.",
            "options": ["was", "were", "is", "are"],
            "correct_answer": "was",
            "grammar_tip": "Past of 'to be' for singular: was.",
            "cefr_level": "A2",
        },
        {
            "sentence": "She is the ___ student in class.",
            "options": ["best", "better", "good", "most good"],
            "correct_answer": "best",
            "grammar_tip": "Superlative of 'good' is 'best' (irregular form).",
            "cefr_level": "A2",
        },
        {
            "sentence": "He ran ___ than his brother.",
            "options": ["faster", "fast", "fastest", "more fast"],
            "correct_answer": "faster",
            "grammar_tip": "Comparative of short adjectives/adverbs: add -er.",
            "cefr_level": "A2",
        },
        {
            "sentence": "I will call you ___ I arrive.",
            "options": ["when", "while", "during", "since"],
            "correct_answer": "when",
            "grammar_tip": "Time clauses: use 'when' + present simple for future events.",
            "cefr_level": "A2",
        },
        {
            "sentence": "We ___ going to buy a new car next month.",
            "options": ["are", "is", "am", "were"],
            "correct_answer": "are",
            "grammar_tip": "Be going to: We are going to (future plan).",
            "cefr_level": "A2",
        },
        {
            "sentence": "___ did you go on holiday last summer?",
            "options": ["Where", "When", "What", "Who"],
            "correct_answer": "Where",
            "grammar_tip": "'Where' asks about a place.",
            "cefr_level": "A2",
        },
    ],
    "B1": [
        {
            "sentence": "I ___ never been to Japan.",
            "options": ["have", "has", "had", "did"],
            "correct_answer": "have",
            "grammar_tip": "Present Perfect: have/has + past participle. 'Never' is common with PP.",
            "cefr_level": "B1",
        },
        {
            "sentence": "She ___ just finished her project.",
            "options": ["has", "have", "had", "did"],
            "correct_answer": "has",
            "grammar_tip": "Present Perfect: He/She/It has + past participle.",
            "cefr_level": "B1",
        },
        {
            "sentence": "They ___ lived here since 2010.",
            "options": ["have", "has", "had", "did"],
            "correct_answer": "have",
            "grammar_tip": "Use Present Perfect with 'since' (a point in time).",
            "cefr_level": "B1",
        },
        {
            "sentence": "You ___ wear a seatbelt — it's the law.",
            "options": ["must", "might", "could", "would"],
            "correct_answer": "must",
            "grammar_tip": "'Must' expresses strong obligation or necessity.",
            "cefr_level": "B1",
        },
        {
            "sentence": "She ___ speak three languages fluently.",
            "options": ["can", "must", "should", "would"],
            "correct_answer": "can",
            "grammar_tip": "'Can' expresses ability.",
            "cefr_level": "B1",
        },
        {
            "sentence": "You ___ study harder if you want to pass.",
            "options": ["should", "would", "might", "can"],
            "correct_answer": "should",
            "grammar_tip": "'Should' gives advice or recommendation.",
            "cefr_level": "B1",
        },
        {
            "sentence": "He ___ have been working all day — he looks exhausted.",
            "options": ["must", "can", "should", "would"],
            "correct_answer": "must",
            "grammar_tip": "'Must have + PP' = strong deduction about the past.",
            "cefr_level": "B1",
        },
        {
            "sentence": "How long ___ you known her?",
            "options": ["have", "has", "had", "did"],
            "correct_answer": "have",
            "grammar_tip": "Present Perfect question: How long have you...?",
            "cefr_level": "B1",
        },
        {
            "sentence": "I ___ already eaten, thank you.",
            "options": ["have", "had", "has", "did"],
            "correct_answer": "have",
            "grammar_tip": "Present Perfect with 'already': have/has + already + PP.",
            "cefr_level": "B1",
        },
        {
            "sentence": "We ___ finish this project by Friday.",
            "options": ["need to", "needs to", "needed to", "need"],
            "correct_answer": "need to",
            "grammar_tip": "'Need to' expresses necessity (We = plural, no -s).",
            "cefr_level": "B1",
        },
        {
            "sentence": "Have you ___ seen such a beautiful sunset?",
            "options": ["ever", "never", "already", "yet"],
            "correct_answer": "ever",
            "grammar_tip": "'Ever' in PP questions = at any time in your life.",
            "cefr_level": "B1",
        },
        {
            "sentence": "She ___ not come tomorrow — she has a fever.",
            "options": ["might", "can", "shall", "must"],
            "correct_answer": "might",
            "grammar_tip": "'Might' expresses possibility (less certain than 'may').",
            "cefr_level": "B1",
        },
        {
            "sentence": "He has been learning English ___ five years.",
            "options": ["for", "since", "during", "from"],
            "correct_answer": "for",
            "grammar_tip": "Use 'for' with duration; 'since' with a starting point.",
            "cefr_level": "B1",
        },
    ],
    "B2": [
        {
            "sentence": "The letter ___ by the manager yesterday.",
            "options": ["was signed", "signed", "has signed", "is signed"],
            "correct_answer": "was signed",
            "grammar_tip": "Past Passive: was/were + past participle.",
            "cefr_level": "B2",
        },
        {
            "sentence": "This bridge ___ in the 19th century.",
            "options": ["was built", "built", "has built", "is built"],
            "correct_answer": "was built",
            "grammar_tip": "Past Passive singular subject: was + past participle.",
            "cefr_level": "B2",
        },
        {
            "sentence": "If I ___ more time, I would travel the world.",
            "options": ["had", "have", "will have", "having"],
            "correct_answer": "had",
            "grammar_tip": "2nd Conditional: If + past simple, would + base verb.",
            "cefr_level": "B2",
        },
        {
            "sentence": "If she ___ studied harder, she would have passed the exam.",
            "options": ["had", "has", "would", "did"],
            "correct_answer": "had",
            "grammar_tip": "3rd Conditional: If + had + PP, would have + PP.",
            "cefr_level": "B2",
        },
        {
            "sentence": "New policies ___ being introduced next month.",
            "options": ["are", "is", "were", "has been"],
            "correct_answer": "are",
            "grammar_tip": "Present Continuous Passive: am/is/are + being + PP.",
            "cefr_level": "B2",
        },
        {
            "sentence": "The results have ___ yet been announced.",
            "options": ["not", "never", "already", "just"],
            "correct_answer": "not",
            "grammar_tip": "Passive Present Perfect with 'yet': have not + been + PP.",
            "cefr_level": "B2",
        },
        {
            "sentence": "If I were you, I ___ take that job offer.",
            "options": ["would", "will", "could", "should"],
            "correct_answer": "would",
            "grammar_tip": "2nd Conditional advice: If I were you, I would...",
            "cefr_level": "B2",
        },
        {
            "sentence": "A new hospital ___ built in our city right now.",
            "options": ["is being", "is be", "was being", "has been"],
            "correct_answer": "is being",
            "grammar_tip": "Present Continuous Passive: is/are + being + PP.",
            "cefr_level": "B2",
        },
        {
            "sentence": "Unless you hurry, you ___ miss the train.",
            "options": ["will", "would", "might", "could"],
            "correct_answer": "will",
            "grammar_tip": "'Unless' = if not. Use present simple + will in main clause.",
            "cefr_level": "B2",
        },
        {
            "sentence": "The package ___ delivered by noon tomorrow.",
            "options": ["will be", "is", "was", "has been"],
            "correct_answer": "will be",
            "grammar_tip": "Future Passive: will be + past participle.",
            "cefr_level": "B2",
        },
        {
            "sentence": "She ___ have warned us if she had known.",
            "options": ["would", "will", "could", "can"],
            "correct_answer": "would",
            "grammar_tip": "3rd Conditional result clause: would have + PP.",
            "cefr_level": "B2",
        },
        {
            "sentence": "The experiment ___ conducted under strict conditions.",
            "options": ["was", "is", "has", "did"],
            "correct_answer": "was",
            "grammar_tip": "Past Passive: was + past participle.",
            "cefr_level": "B2",
        },
        {
            "sentence": "Provided that you ___ hard, you will succeed.",
            "options": ["work", "worked", "will work", "working"],
            "correct_answer": "work",
            "grammar_tip": "'Provided that' acts like 'if': use present simple for future.",
            "cefr_level": "B2",
        },
    ],
}

# ── Grammar Quiz Question Bank ────────────────────────────────────────────────
# Separate from FILL_BLANK_BANK. Organized by CEFR level and grammar topic.
# Topics per level:
#   A1 → present_simple, to_be
#   A2 → past_simple, future
#   B1 → present_perfect, modals
#   B2 → passive, conditional
#
# Each entry: question (str), options (4), correct_answer (str),
#             explanation, topic, cefr_level

GRAMMAR_QUIZ_BANK: dict = {
    "A1": [
        {
            "question": "She ___ a teacher.",
            "options": ["is", "are", "am", "be"],
            "correct_answer": "is",
            "explanation": "'She' is 3rd person singular → use 'is'.",
            "topic": "to_be",
            "cefr_level": "A1",
        },
        {
            "question": "There ___ two cats in the garden.",
            "options": ["are", "is", "am", "be"],
            "correct_answer": "are",
            "explanation": "'Two cats' is plural → 'are'.",
            "topic": "to_be",
            "cefr_level": "A1",
        },
        {
            "question": "I ___ a student.",
            "options": ["am", "is", "are", "be"],
            "correct_answer": "am",
            "explanation": "With 'I', always use 'am'.",
            "topic": "to_be",
            "cefr_level": "A1",
        },
        {
            "question": "They ___ from France.",
            "options": ["are", "is", "am", "been"],
            "correct_answer": "are",
            "explanation": "'They' is plural → 'are'.",
            "topic": "to_be",
            "cefr_level": "A1",
        },
        {
            "question": "She ___ to school every day.",
            "options": ["goes", "go", "going", "gone"],
            "correct_answer": "goes",
            "explanation": "3rd person singular Present Simple: add -s/-es to the verb.",
            "topic": "present_simple",
            "cefr_level": "A1",
        },
        {
            "question": "___ you like coffee?",
            "options": ["Do", "Does", "Did", "Are"],
            "correct_answer": "Do",
            "explanation": "Yes/No questions with 'you' → Do + you + base verb?",
            "topic": "present_simple",
            "cefr_level": "A1",
        },
        {
            "question": "He doesn't ___ pizza.",
            "options": ["like", "likes", "liked", "liking"],
            "correct_answer": "like",
            "explanation": "After 'doesn't', use the bare infinitive (base form).",
            "topic": "present_simple",
            "cefr_level": "A1",
        },
        {
            "question": "___ is your name?",
            "options": ["What", "Where", "Who", "Why"],
            "correct_answer": "What",
            "explanation": "'What' asks for information about a thing or fact.",
            "topic": "present_simple",
            "cefr_level": "A1",
        },
        {
            "question": "I have ___ apple.",
            "options": ["an", "a", "the", "—"],
            "correct_answer": "an",
            "explanation": "'Apple' starts with a vowel sound → use 'an'.",
            "topic": "to_be",
            "cefr_level": "A1",
        },
        {
            "question": "We ___ happy today.",
            "options": ["are", "is", "am", "be"],
            "correct_answer": "are",
            "explanation": "'We' is plural → 'are'.",
            "topic": "to_be",
            "cefr_level": "A1",
        },
        {
            "question": "He ___ football every Saturday.",
            "options": ["plays", "play", "playing", "played"],
            "correct_answer": "plays",
            "explanation": "He/She/It + verb + -s in Present Simple.",
            "topic": "present_simple",
            "cefr_level": "A1",
        },
        {
            "question": "This is ___ book.",
            "options": ["a", "an", "the", "—"],
            "correct_answer": "a",
            "explanation": "'Book' starts with a consonant sound → 'a'.",
            "topic": "to_be",
            "cefr_level": "A1",
        },
    ],
    "A2": [
        {
            "question": "She ___ her homework yesterday.",
            "options": ["did", "do", "does", "done"],
            "correct_answer": "did",
            "explanation": "'Yesterday' signals Past Simple; auxiliary for questions/negatives is 'did'.",
            "topic": "past_simple",
            "cefr_level": "A2",
        },
        {
            "question": "I ___ to Paris next week.",
            "options": ["am going", "go", "went", "gone"],
            "correct_answer": "am going",
            "explanation": "'Next week' = future plan → 'am going to'.",
            "topic": "future",
            "cefr_level": "A2",
        },
        {
            "question": "She is ___ than her sister.",
            "options": ["taller", "tall", "tallest", "most tall"],
            "correct_answer": "taller",
            "explanation": "Comparing two people → comparative form: adjective + -er.",
            "topic": "past_simple",
            "cefr_level": "A2",
        },
        {
            "question": "I ___ watch TV when I was young.",
            "options": ["used to", "use to", "am used to", "would"],
            "correct_answer": "used to",
            "explanation": "'Used to' expresses a past habit that no longer happens.",
            "topic": "past_simple",
            "cefr_level": "A2",
        },
        {
            "question": "This is ___ book I told you about.",
            "options": ["the", "a", "an", "—"],
            "correct_answer": "the",
            "explanation": "'The' is used for specific items previously mentioned.",
            "topic": "past_simple",
            "cefr_level": "A2",
        },
        {
            "question": "___ you at the party last night?",
            "options": ["Were", "Was", "Are", "Did"],
            "correct_answer": "Were",
            "explanation": "Past of 'to be' with 'you' → were.",
            "topic": "past_simple",
            "cefr_level": "A2",
        },
        {
            "question": "It's the ___ movie I've ever seen.",
            "options": ["best", "better", "good", "more good"],
            "correct_answer": "best",
            "explanation": "Superlative of 'good' is 'best' (irregular).",
            "topic": "past_simple",
            "cefr_level": "A2",
        },
        {
            "question": "I will call you ___ I arrive.",
            "options": ["when", "while", "during", "since"],
            "correct_answer": "when",
            "explanation": "'When' introduces a time clause; use present simple for future.",
            "topic": "future",
            "cefr_level": "A2",
        },
        {
            "question": "She ___ going to start a new job next month.",
            "options": ["is", "are", "am", "be"],
            "correct_answer": "is",
            "explanation": "'She' (3rd person singular) → is going to.",
            "topic": "future",
            "cefr_level": "A2",
        },
        {
            "question": "He ___ the window — it was cold.",
            "options": ["closed", "close", "closing", "closes"],
            "correct_answer": "closed",
            "explanation": "Regular Past Simple: base verb + -d/-ed.",
            "topic": "past_simple",
            "cefr_level": "A2",
        },
        {
            "question": "We ___ going to visit our grandparents.",
            "options": ["are", "is", "am", "be"],
            "correct_answer": "are",
            "explanation": "'We' (plural) → are going to.",
            "topic": "future",
            "cefr_level": "A2",
        },
    ],
    "B1": [
        {
            "question": "I ___ him since last Monday.",
            "options": ["haven't seen", "didn't see", "don't see", "wasn't seeing"],
            "correct_answer": "haven't seen",
            "explanation": "'Since' triggers Present Perfect → 'haven't seen'.",
            "topic": "present_perfect",
            "cefr_level": "B1",
        },
        {
            "question": "If I ___ more time, I would study harder.",
            "options": ["had", "have", "will have", "having"],
            "correct_answer": "had",
            "explanation": "2nd Conditional: If + past simple → would + base verb.",
            "topic": "modals",
            "cefr_level": "B1",
        },
        {
            "question": "The report ___ by the manager yesterday.",
            "options": ["was written", "wrote", "has written", "is written"],
            "correct_answer": "was written",
            "explanation": "'Yesterday' + passive → Past Passive: was + PP.",
            "topic": "present_perfect",
            "cefr_level": "B1",
        },
        {
            "question": "She asked me ___ I had finished.",
            "options": ["if", "whether or not", "what", "that"],
            "correct_answer": "if",
            "explanation": "Reported yes/no question: asked if/whether + subject + verb.",
            "topic": "modals",
            "cefr_level": "B1",
        },
        {
            "question": "By the time we arrived, they ___ already left.",
            "options": ["had", "have", "were", "did"],
            "correct_answer": "had",
            "explanation": "Past Perfect: action completed before another past action.",
            "topic": "present_perfect",
            "cefr_level": "B1",
        },
        {
            "question": "You ___ smoke here — it's not allowed.",
            "options": ["mustn't", "must", "should", "needn't"],
            "correct_answer": "mustn't",
            "explanation": "'Mustn't' expresses prohibition.",
            "topic": "modals",
            "cefr_level": "B1",
        },
        {
            "question": "I remember ___ seen that film before.",
            "options": ["having", "to have", "have", "to having"],
            "correct_answer": "having",
            "explanation": "Remember + -ing = memory of a past action.",
            "topic": "present_perfect",
            "cefr_level": "B1",
        },
        {
            "question": "It's time they ___ the problem.",
            "options": ["fixed", "fix", "will fix", "are fixing"],
            "correct_answer": "fixed",
            "explanation": "'It's time + subject + past simple' means it should happen now.",
            "topic": "modals",
            "cefr_level": "B1",
        },
        {
            "question": "She ___ to have more patience.",
            "options": ["ought", "should", "must", "can"],
            "correct_answer": "ought",
            "explanation": "'Ought to' expresses moral obligation or advice.",
            "topic": "modals",
            "cefr_level": "B1",
        },
        {
            "question": "Have you ever ___ sushi?",
            "options": ["eaten", "eat", "ate", "eating"],
            "correct_answer": "eaten",
            "explanation": "Present Perfect: have/has + past participle.",
            "topic": "present_perfect",
            "cefr_level": "B1",
        },
        {
            "question": "He ___ be a doctor — he's always in a white coat.",
            "options": ["must", "can", "should", "would"],
            "correct_answer": "must",
            "explanation": "'Must' for logical deduction: I'm sure he is a doctor.",
            "topic": "modals",
            "cefr_level": "B1",
        },
    ],
    "B2": [
        {
            "question": "Had I known, I ___ helped you.",
            "options": ["would have", "will have", "could", "had"],
            "correct_answer": "would have",
            "explanation": "3rd Conditional with inversion: Had I known... would have + PP.",
            "topic": "conditional",
            "cefr_level": "B2",
        },
        {
            "question": "The car needs ___.",
            "options": ["repairing", "to repair", "being repaired", "repaired"],
            "correct_answer": "repairing",
            "explanation": "'Need + -ing' carries a passive meaning.",
            "topic": "passive",
            "cefr_level": "B2",
        },
        {
            "question": "Rarely ___ such a beautiful sunset.",
            "options": ["have I seen", "I had seen", "I have seen", "had I seen"],
            "correct_answer": "have I seen",
            "explanation": "Negative adverb 'Rarely' at the front requires subject-auxiliary inversion.",
            "topic": "passive",
            "cefr_level": "B2",
        },
        {
            "question": "He is said ___ a genius.",
            "options": ["to be", "being", "to have been", "that he is"],
            "correct_answer": "to be",
            "explanation": "Passive reporting: is said/believed/thought + to-infinitive.",
            "topic": "passive",
            "cefr_level": "B2",
        },
        {
            "question": "If I ___ rich, I would buy a yacht.",
            "options": ["were", "was", "am", "be"],
            "correct_answer": "were",
            "explanation": "2nd Conditional: 'If I were' (formal/written English uses 'were').",
            "topic": "conditional",
            "cefr_level": "B2",
        },
        {
            "question": "The new policy ___ introduced last week.",
            "options": ["was", "is", "has", "did"],
            "correct_answer": "was",
            "explanation": "Past Passive: was + past participle.",
            "topic": "passive",
            "cefr_level": "B2",
        },
        {
            "question": "Unless it ___ rain, we'll have a picnic.",
            "options": ["doesn't", "don't", "won't", "didn't"],
            "correct_answer": "doesn't",
            "explanation": "'Unless' = if not. Use present simple in the unless-clause.",
            "topic": "conditional",
            "cefr_level": "B2",
        },
        {
            "question": "By next year, the bridge ___ completed.",
            "options": ["will have been", "will be", "has been", "is"],
            "correct_answer": "will have been",
            "explanation": "Future Perfect Passive: will have been + past participle.",
            "topic": "passive",
            "cefr_level": "B2",
        },
        {
            "question": "I wish I ___ harder when I was at school.",
            "options": ["had studied", "studied", "have studied", "would study"],
            "correct_answer": "had studied",
            "explanation": "'I wish + Past Perfect' expresses regret about the past.",
            "topic": "conditional",
            "cefr_level": "B2",
        },
        {
            "question": "The project ___ being reviewed by the committee.",
            "options": ["is", "are", "was", "has"],
            "correct_answer": "is",
            "explanation": "Present Continuous Passive: is/are + being + PP.",
            "topic": "passive",
            "cefr_level": "B2",
        },
        {
            "question": "Supposing you ___ a million dollars, what would you do?",
            "options": ["won", "win", "will win", "winning"],
            "correct_answer": "won",
            "explanation": "'Supposing/Suppose + past simple' opens a 2nd Conditional.",
            "topic": "conditional",
            "cefr_level": "B2",
        },
    ],
}

# ── Auto-seed helper ───────────────────────────────────────────────────────────

_seed_done = False  # In-process flag to avoid re-seeding on every request


def _game_hint(w: GameWord) -> str:
    # rows seeded by the crawl script carry "Category: x" as their hint, which says nothing about the word
    if w.hint and not w.hint.startswith("Category:"):
        return w.hint
    return f"Starts with \"{w.word[0].upper()}\", {len(w.word)} letters"


async def _ensure_seeded(db: AsyncSession) -> None:
    """Seed the game_words table if it is empty (runs at most once per process)."""
    global _seed_done
    if _seed_done:
        return

    count_result = await db.execute(select(func.count()).select_from(GameWord))
    count = count_result.scalar() or 0
    if count > 0:
        _seed_done = True
        return

    logger.info("game_words table is empty — seeding initial word set...")
    await _insert_seed_words(db, GAME_WORDS_SEED)
    await db.commit()
    logger.info(f"Seeded {len(GAME_WORDS_SEED)} game words.")
    _seed_done = True


async def _insert_seed_words(db: AsyncSession, entries: list[dict]) -> list[GameWord]:
    rows = [
        {
            **entry,
            "id": uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"lexilingo:game-word:{entry['cefr_level']}:{entry['word']}",
            ),
        }
        for entry in entries
    ]
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    statement = insert(GameWord).on_conflict_do_nothing(index_elements=["id"])
    await db.execute(statement, rows)
    return [GameWord(**row) for row in rows]


# Answers stay on the server (POST /sessions/{id}/attempt). Protocol 1, which
# sent the key and graded on the device, is gone: a client without protocol=2 gets a 422.
Protocol = Annotated[int, Query(ge=2, le=2)]


def _reveal(item: dict, *keys: str) -> dict:
    """What a protocol-2 client sees once the item is resolved."""
    return {key: item.get(key) for key in keys}


def _for_client(items: list[dict]) -> list[dict]:
    return [game_play.public(item) for item in items]


def _hangman_for_client(payload: dict, protocol: int) -> dict:
    word = payload["word"]
    public = {k: v for k, v in payload.items()
              if k not in {"word", "definition", "vietnamese_translation"}}
    public["hints"] = {k: v for k, v in payload["hints"].items() if k != "hint2_definition"}
    # Letters are blanks; spaces and hyphens show, as on paper.
    public["pattern"] = "".join("_" if c.isalpha() else c for c in word)
    public["protocol"] = protocol
    return public


# ============================================================================
# Game 1: Word Scramble
# ============================================================================

@router.get("/word-scramble")
async def get_word_scramble(
    protocol: Protocol,
    unit_id: uuid.UUID | None = None,
    level: str = Query("A1", description="CEFR level (A1-C2)"),
    count: int = Query(10, ge=3, le=20, description="Number of words to return"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get scrambled words for the Word Scramble game.

    Queries game_words filtered by CEFR level. Each word's letters are randomly
    shuffled so the player must reorder them to spell the correct word.

    Returns words with word_id, shuffled_letters, hint, definition, xp_value,
    and cefr_level.
    """
    if unit_id is not None:
        level = await unit_milestones.challenge_level(db, current_user.id, unit_id)
        count = unit_milestones.ROUND_SIZE
    level = level.strip().upper()
    if level not in VALID_CEFR_LEVELS:
        raise HTTPException(status_code=422, detail="Choose a CEFR level from A1 to C2.")
    await _ensure_seeded(db)

    result = await db.execute(
        select(GameWord).where(GameWord.cefr_level == level).order_by(GameWord.id)
    )
    # Shorter words keep the beginner rounds manageable on mobile.
    max_letters = {"A1": 6, "A2": 8}.get(level, 100)
    words = {}
    for word in result.scalars().all():
        if word.word.isascii() and word.word.isalpha() and len(word.word) <= max_letters:
            words.setdefault(word.word.lower(), word)

    if len(words) < count:
        missing = [
            entry for entry in GAME_WORDS_SEED
            if entry["cefr_level"] == level
            and entry["word"] not in words
            and len(entry["word"]) <= max_letters
        ]
        if missing:
            for word in await _insert_seed_words(db, missing):
                words[word.word] = word

    selected = random.sample(list(words.values()), min(count, len(words)))

    items: List[dict] = []
    for w in selected:
        letters = list(w.word.upper())
        shuffled = letters.copy()
        # Guarantee letters are reordered (up to 20 attempts)
        attempts = 0
        while shuffled == letters and len(letters) > 1 and attempts < 20:
            random.shuffle(shuffled)
            attempts += 1

        items.append({
            "word_id": str(w.id),
            "word": w.word,
            "shuffled_letters": shuffled,
            "hint": _game_hint(w),
            "category": w.category,
            "definition": w.definition,
            "xp_value": w.xp_value,
            "cefr_level": w.cefr_level,
            "ipa_pronunciation": w.ipa_pronunciation,
            "example_sentence": w.example_sentence,
            "vietnamese_translation": w.vietnamese_translation,
        })

    session = await create_game_session(
        db,
        user_id=current_user.id,
        game_type="word_scramble",
        cefr_level=level,
        expected_items=[
            {
                "id": item["word_id"],
                "answer": item["word"],
                "xp_value": item["xp_value"],
                "reveal": _reveal(item, "word", "ipa_pronunciation", "definition",
                                  "example_sentence", "vietnamese_translation"),
            }
            for item in items
        ],
        session_metadata={
            "protocol": protocol,
            **({"unit_id": str(unit_id)} if unit_id is not None else {}),
        },
    )

    return {
        "session_id": _session_id(session),
        "game": "word_scramble",
        "protocol": protocol,
        "cefr_level": level,
        "timer_seconds": TIMER_BY_LEVEL.get(level, 60),
        "base_xp_per_word": XP_BY_LEVEL.get(level, 10),
        "streak_bonus_threshold": 3,
        "words": _for_client(items),
        "total": len(items),
    }


# ============================================================================
# Game 2: Matching
# ============================================================================

@router.get("/matching")
async def get_matching_game(
    protocol: Protocol,
    level: str = Query("A1", description="CEFR level (A1-C2)"),
    count: int = Query(6, description="Number of pairs: 4, 6, or 8"),
    variant: str = Query("definition", description="Match type: definition | synonym | vietnamese"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get word pairs for the Matching game.

    The player connects words in the left column to their matching
    definition / synonym / Vietnamese translation in the right column.

    Both columns are shuffled independently so they are never aligned.
    The response includes the ground-truth pairs list for client-side validation.
    """
    await _ensure_seeded(db)

    # Clamp to supported pair counts
    if count not in (4, 6, 8):
        count = 6

    result = await db.execute(
        select(GameWord).where(GameWord.cefr_level == level)
    )
    all_words = result.scalars().all()

    if not all_words:
        result = await db.execute(select(GameWord))
        all_words = result.scalars().all()

    # Filter to words that have a valid value for the chosen variant
    valid: List[GameWord] = []
    for w in all_words:
        if variant == "synonym" and w.synonyms and len(w.synonyms) > 0:
            valid.append(w)
        elif variant == "vietnamese" and w.vietnamese_translation:
            valid.append(w)
        else:
            # For 'definition' variant, or if we need a fallback
            valid.append(w)

    # FIX: Graceful fallback if no words found for specific variant (e.g., no synonyms in DB)
    if not valid:
        valid = all_words  # Fallback to definitions
        variant = "definition"

    selected = random.sample(valid, min(count, len(valid)))

    pairs: List[dict] = []
    for w in selected:
        if variant == "synonym" and w.synonyms and len(w.synonyms) > 0:
            match_text = w.synonyms[0]
        elif variant == "vietnamese" and w.vietnamese_translation:
            match_text = w.vietnamese_translation
        else:
            match_text = w.definition

        pairs.append({
            "word_id": str(w.id),
            "word": w.word,
            "match_text": match_text,
            "variant": variant,
        })

    # Shuffle both columns independently
    words_column = [p["word"] for p in pairs]
    definitions_column = [p["match_text"] for p in pairs]
    random.shuffle(words_column)
    random.shuffle(definitions_column)

    timer = {"A1": 60, "A2": 60, "B1": 45, "B2": 45, "C1": 30, "C2": 30}.get(level, 45)
    session = await create_game_session(
        db,
        user_id=current_user.id,
        game_type="matching",
        cefr_level=level,
        expected_items=[
            {
                "id": pair["word_id"],
                "answer": pair["match_text"],
                "xp_value": next(
                    w.xp_value for w in selected if str(w.id) == pair["word_id"]
                ),
                "reveal": _reveal(pair, "word", "match_text"),
            }
            for pair in pairs
        ],
        session_metadata={"variant": variant, "protocol": protocol},
    )
    left = [{"word_id": p["word_id"], "word": p["word"]} for p in pairs]
    random.shuffle(left)

    return {
        "session_id": _session_id(session),
        "game": "matching",
        "protocol": protocol,
        "cefr_level": level,
        "variant": variant,
        "timer_seconds": timer,
        "time_bonus_threshold": 0.5,
        "base_xp": sum(w.xp_value for w in selected),
        "words": left,
        "words_column": words_column,
        "definitions_column": definitions_column,
        "total_pairs": len(pairs),
    }


# ============================================================================
# Game 3: Spelling Bee
# ============================================================================

@router.get("/spelling-bee")
async def get_spelling_bee(
    protocol: Protocol,
    level: str = Query("A1", description="CEFR level (A1-C2)"),
    count: int = Query(8, ge=3, le=15, description="Number of words"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get words for the Spelling Bee game.

    The player hears the word spoken (TTS is handled client-side or via the
    separate AI service) and must type the correct spelling.

    audio_url is always null — TTS pronunciation is generated at the client
    or via the AI service's /tts endpoint directly.

    Returns word_id, word, ipa_pronunciation, definition, example_sentence,
    xp_value, and audio_url.
    """
    await _ensure_seeded(db)

    result = await db.execute(
        select(GameWord).where(GameWord.cefr_level == level)
    )
    words = result.scalars().all()

    if not words:
        result = await db.execute(select(GameWord))
        words = result.scalars().all()

    selected = random.sample(words, min(count, len(words)))

    items: List[dict] = []
    for w in selected:
        items.append({
            "word_id": str(w.id),
            "word": w.word,
            "ipa_pronunciation": w.ipa_pronunciation,
            "definition": w.definition,
            "example_sentence": w.example_sentence,
            "xp_value": w.xp_value,
            "audio_url": None,
            "vietnamese_translation": w.vietnamese_translation,
        })

    session = await create_game_session(
        db,
        user_id=current_user.id,
        game_type="spelling_bee",
        cefr_level=level,
        expected_items=[
            {
                "id": item["word_id"],
                "answer": item["word"],
                "xp_value": item["xp_value"],
                "reveal": _reveal(item, "word", "ipa_pronunciation", "definition",
                                  "example_sentence", "vietnamese_translation"),
            }
            for item in items
        ],
        session_metadata={"protocol": protocol},
    )
    # The word is what is heard, so its audio is made here.
    for item in items:
        item["audio_url"] = f"/games/sessions/{session.id}/items/{item['word_id']}/audio"

    return {
        "session_id": _session_id(session),
        "game": "spelling_bee",
        "protocol": protocol,
        "cefr_level": level,
        "timer_seconds": TIMER_BY_LEVEL.get(level, 90),
        "words": _for_client(items),
        "total": len(items),
    }


# ============================================================================
# Game 4: Hangman
# ============================================================================

@router.get("/hangman")
async def get_hangman_word(
    protocol: Protocol,
    level: str = Query("A1", description="CEFR level (A1-C2)"),
    category: Optional[str] = Query(None, description="Optional category filter"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get a single random word for the Hangman game.

    Queries game_words filtered by CEFR level (and optionally category).
    Falls back gracefully to any level when no matching words are found,
    and as a final resort uses the hardcoded HANGMAN_FALLBACK_WORDS list
    when the database is empty.

    Returns word_id, word, category, hint, definition, letter_count,
    xp_value, and cefr_level.
    """
    await _ensure_seeded(db)

    query = select(GameWord).where(GameWord.cefr_level == level)
    if category:
        query = query.where(GameWord.category == category)

    result = await db.execute(query)
    words = result.scalars().all()

    # Widen search: drop category filter
    if not words and category:
        result = await db.execute(
            select(GameWord).where(GameWord.cefr_level == level)
        )
        words = result.scalars().all()

    # Widen further: any level
    if not words:
        base_query = select(GameWord)
        if category:
            base_query = base_query.where(GameWord.category == category)
        result = await db.execute(base_query)
        words = result.scalars().all()

    if words:
        word_obj = random.choice(words)
        hint2_cost = max(1, word_obj.xp_value // 4)
        hint3_cost = max(1, word_obj.xp_value // 3)
        session = await create_game_session(
            db,
            user_id=current_user.id,
            game_type="hangman",
            cefr_level=word_obj.cefr_level,
            category=word_obj.category,
            expected_items=[
                {
                    "id": str(word_obj.id),
                    "answer": word_obj.word,
                    "xp_value": word_obj.xp_value,
                    "reveal": {
                        "word": word_obj.word,
                        "definition": word_obj.definition or "",
                        "vietnamese_translation": word_obj.vietnamese_translation,
                    },
                }
            ],
            session_metadata={
                "hint_costs": [hint2_cost, hint3_cost],
                "max_lives": 6,
                "protocol": protocol,
            },
        )
        return _hangman_for_client({
            "session_id": _session_id(session),
            "word_id": str(word_obj.id),
            "word": word_obj.word,
            "category": word_obj.category,
            "hint": _game_hint(word_obj),
            "definition": word_obj.definition,
            "letter_count": word_obj.letter_count,
            "xp_value": word_obj.xp_value,
            "base_xp": word_obj.xp_value,
            "max_lives": 6,
            "vietnamese_translation": word_obj.vietnamese_translation,
            "hints": {
                "hint1_free": _game_hint(word_obj),
                "hint2_xp_cost": hint2_cost,
                "hint2_definition": word_obj.definition or "",
                "hint3_xp_cost": hint3_cost,
            },
            "cefr_level": word_obj.cefr_level,
        }, protocol)

    # Final fallback: hardcoded minimal word set
    matching_fallback = [
        w for w in HANGMAN_FALLBACK_WORDS if w["cefr_level"] == level
    ]
    pool = matching_fallback if matching_fallback else HANGMAN_FALLBACK_WORDS
    word_obj = random.choice(pool)
    hint2_cost = max(1, word_obj["xp_value"] // 4)
    hint3_cost = max(1, word_obj["xp_value"] // 3)
    fallback_word_id = str(uuid.uuid4())
    session = await create_game_session(
        db,
        user_id=current_user.id,
        game_type="hangman",
        cefr_level=word_obj["cefr_level"],
        category=word_obj["category"],
        expected_items=[
            {
                "id": fallback_word_id,
                "answer": word_obj["word"],
                "xp_value": word_obj["xp_value"],
                "reveal": {
                    "word": word_obj["word"],
                    "definition": word_obj["definition"],
                    "vietnamese_translation": word_obj.get("vietnamese_translation"),
                },
            }
        ],
        session_metadata={
            "hint_costs": [hint2_cost, hint3_cost],
            "max_lives": 6,
            "protocol": protocol,
        },
    )

    return _hangman_for_client({
        "session_id": _session_id(session),
        "word_id": fallback_word_id,
        "word": word_obj["word"],
        "category": word_obj["category"],
        "hint": word_obj["hint"],
        "definition": word_obj["definition"],
        "letter_count": word_obj["letter_count"],
        "xp_value": word_obj["xp_value"],
        "base_xp": word_obj["xp_value"],
        "max_lives": 6,
        "vietnamese_translation": word_obj.get("vietnamese_translation"),
        "hints": {
            "hint1_free": word_obj["hint"],
            "hint2_xp_cost": hint2_cost,
            "hint2_definition": word_obj["definition"],
            "hint3_xp_cost": hint3_cost,
        },
        "cefr_level": word_obj["cefr_level"],
    }, protocol)


# ============================================================================
# Game 5: Fill in the Blank
# ============================================================================

@router.get("/fill-blank")
async def get_fill_blank(
    protocol: Protocol,
    level: str = Query("A1", description="CEFR level (A1-C2)"),
    count: int = Query(8, ge=3, le=15, description="Number of questions"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get fill-in-the-blank questions from the hardcoded grammar question bank.

    Questions are organized by CEFR level:
      A1 → present simple, to be, possessives
      A2 → past simple, going to
      B1 → present perfect, modals
      B2 → passive, conditionals

    Each question has a sentence with a '___' placeholder, four shuffled
    answer choices, the correct answer as a string, and a grammar tip.

    No AI or DB queries needed — fully offline capable.
    """
    # Graceful fallback for unsupported or missing level
    pool = FILL_BLANK_BANK.get(level) or FILL_BLANK_BANK.get("B1", [])

    selected = random.sample(pool, min(count, len(pool)))

    questions: List[dict] = []
    for i, q in enumerate(selected, start=1):
        shuffled_options = q["options"].copy()
        random.shuffle(shuffled_options)

        questions.append({
            "id": i,
            "sentence": q["sentence"],
            "options": shuffled_options,
            "correct_answer": q["correct_answer"],
            "grammar_tip": q["grammar_tip"],
            "cefr_level": q["cefr_level"],
        })

    session = await create_game_session(
        db,
        user_id=current_user.id,
        game_type="fill_blank",
        cefr_level=level,
        expected_items=[
            {
                "id": str(question["id"]),
                "answer": question["correct_answer"],
                "prompt": question.get("sentence") or question.get("question"),
                "xp_value": XP_BY_LEVEL.get(level, 15),
                "options": question["options"],
                "reveal": _reveal(question, "correct_answer", "grammar_tip"),
                "prompt": question["sentence"],
            }
            for question in questions
        ],
        session_metadata={"protocol": protocol},
    )

    return {
        "session_id": _session_id(session),
        "game": "fill_blank",
        "protocol": protocol,
        "cefr_level": level,
        "timer_seconds_per_question": 15,
        "total_xp": len(questions) * XP_BY_LEVEL.get(level, 15),
        "questions": _for_client(questions),
        "total": len(questions),
    }


# ============================================================================
# Game 6: Grammar Quiz
# ============================================================================

@router.get("/grammar-quiz")
async def get_grammar_quiz(
    protocol: Protocol,
    level: str = Query("A1", description="CEFR level (A1-C2)"),
    topic: Optional[str] = Query(None, description="Grammar topic filter (optional)"),
    count: int = Query(10, ge=3, le=15, description="Number of questions"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get grammar quiz questions from the hardcoded question bank.

    Questions are organized by CEFR level and grammar topic:
      A1 → present_simple, to_be
      A2 → past_simple, future
      B1 → present_perfect, modals
      B2 → passive, conditional

    When topic is provided, only questions matching that topic are returned.
    Options are shuffled independently on each request.
    correct_answer is returned as a string (not an index).

    No AI or DB queries needed — fully offline capable.
    """
    pool = GRAMMAR_QUIZ_BANK.get(level) or GRAMMAR_QUIZ_BANK.get("B1", [])

    # Filter by topic; fall back to full pool if topic produces no results
    if topic:
        filtered = [q for q in pool if q.get("topic") == topic]
        if filtered:
            pool = filtered

    selected = random.sample(pool, min(count, len(pool)))

    questions: List[dict] = []
    for i, q in enumerate(selected, start=1):
        shuffled_options = q["options"].copy()
        random.shuffle(shuffled_options)

        questions.append({
            "id": i,
            "question": q["question"],
            "options": shuffled_options,
            "correct_answer": q["correct_answer"],
            "explanation": q["explanation"],
            "topic": q["topic"],
            "cefr_level": q["cefr_level"],
        })

    session = await create_game_session(
        db,
        user_id=current_user.id,
        game_type="grammar_quiz",
        cefr_level=level,
        expected_items=[
            {
                "id": str(question["id"]),
                "answer": question["correct_answer"],
                "prompt": question.get("question") or question.get("sentence"),
                "xp_value": XP_BY_LEVEL.get(level, 15),
                "topic": question["topic"],
                "options": question["options"],
                "reveal": _reveal(question, "correct_answer", "explanation"),
                "prompt": question["question"],
            }
            for question in questions
        ],
        session_metadata={"topic": topic or "mixed", "protocol": protocol},
    )

    return {
        "session_id": _session_id(session),
        "game": "grammar_quiz",
        "protocol": protocol,
        "cefr_level": level,
        "topic": topic or "mixed",
        "timer_seconds_per_question": 12,
        "total_xp": len(questions) * XP_BY_LEVEL.get(level, 15),
        "questions": _for_client(questions),
        "total": len(questions),
    }


# ============================================================================
# Protocol 2: one attempt at a time, graded here
# ============================================================================

async def _open_session(db: AsyncSession, session_id: uuid.UUID, user: User) -> GameSession:
    """The learner's own protocol-2 session, locked, still being played."""
    session = await get_game_session_for_update(db, session_id=session_id)
    if session is None or session.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Game session not found.")
    if session.completed_at is not None or session.xp_awarded:
        raise HTTPException(status.HTTP_409_CONFLICT, "Game session is already completed.")
    if (session.session_data or {}).get("protocol") != game_play.PROTOCOL:
        raise HTTPException(status.HTTP_409_CONFLICT, "Start the game with protocol=2.")
    started_at = session.started_at or session.created_at
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    if (datetime.now(timezone.utc) - started_at).total_seconds() > GAME_SESSION_TTL_SECONDS:
        raise HTTPException(status.HTTP_410_GONE, "Game session has expired.")
    return session


async def _play(
    db: AsyncSession,
    session_id: uuid.UUID,
    user: User,
    step: Callable[[str, dict], tuple[dict, dict]],
) -> dict:
    session = await _open_session(db, session_id, user)
    try:
        data, result = step(session.game_type, dict(session.session_data or {}))
    except game_play.PlayError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    session.session_data = data
    await db.commit()
    return result


@router.post("/sessions/{session_id}/attempt")
async def attempt_game_item(
    session_id: uuid.UUID,
    body: GameAttemptRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Grade one answer. The item's answer is returned only once it is resolved."""
    return await _play(db, session_id, current_user, lambda game, data: game_play.attempt(
        game, data, body.item_id, body.answer,
        attempt_id=str(body.attempt_id) if body.attempt_id else None,
    ))


@router.post("/sessions/{session_id}/resolve")
async def resolve_game_item(
    session_id: uuid.UUID,
    body: GameItemRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Time ran out, the learner skipped or gave up: a miss, and its answer."""
    return await _play(db, session_id, current_user,
                       lambda _game, data: game_play.give_up(data, body.item_id))


@router.post("/sessions/{session_id}/hint")
async def hangman_hint(
    session_id: uuid.UUID,
    body: HangmanHintRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Hangman hint 2 (definition) or 3 (a letter); its XP cost is charged at completion."""
    def step(game: str, data: dict) -> tuple[dict, dict]:
        if game != "hangman":
            raise game_play.PlayError("Hints are a hangman feature")
        return game_play.hangman_hint(data, body.item_id, body.level, random.SystemRandom())
    return await _play(db, session_id, current_user, step)


@router.get("/sessions/{session_id}/items/{item_id}/audio")
async def game_item_audio(
    session_id: uuid.UUID,
    item_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Spelling bee: the word is what is heard, so it is spoken here."""
    await enforce_tts_rate_limit(current_user.id)
    session = await _open_session(db, session_id, current_user)
    if session.game_type != "spelling_bee":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No audio for this game.")
    try:
        item = game_play._item(session.session_data or {}, item_id)
    except game_play.PlayError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    await db.commit()  # release the row lock before the slow TTS call
    try:
        audio, media_type = await AIServiceClient().synthesize_speech(
            text=str(item["answer"]), authorization=request.headers.get("authorization")
        )
    except httpx.HTTPError as exc:
        logger.warning("Game audio synthesis failed: %s", exc)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Audio unavailable") from exc
    return Response(content=audio, media_type=media_type,
                    headers={"Cache-Control": "private, max-age=3600"})


# ============================================================================
# Game Session Completion
# ============================================================================

MIN_GAME_SECONDS = 5
SECONDS_PER_ITEM = 1.0
# The same word or question pays xp, xp/2, xp/4 ... within this window.
REWARD_DECAY_WINDOW = timedelta(hours=24)
# ponytail: reads the last 500 paid sessions; a person plays far fewer in a
# day. Move to a (user, key, day) counter table if anything ever plays more.
_DECAY_SESSION_SCAN = 500


async def _overlaps_a_paid_session(
    db: AsyncSession,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    started_at: datetime,
    completed_at: datetime,
) -> bool:
    """Whether another session that earned XP was played during this one."""
    return await db.scalar(
        select(GameSession.id).where(
            GameSession.user_id == user_id,
            GameSession.id != session_id,
            GameSession.xp_earned > 0,
            GameSession.completed_at > started_at,
            GameSession.started_at < completed_at,
        ).limit(1)
    ) is not None


async def _reward_keys_paid_since(
    db: AsyncSession, user_id: uuid.UUID, since: datetime
) -> Counter:
    """How often each word or question was paid in completed sessions since `since`."""
    rows = await db.scalars(
        select(GameSession.session_data)
        .where(
            GameSession.user_id == user_id,
            GameSession.xp_earned > 0,
            GameSession.completed_at >= since,
        )
        .order_by(GameSession.completed_at.desc())
        .limit(_DECAY_SESSION_SCAN)
    )
    return Counter(
        key
        for data in rows
        for key in ((data or {}).get("score_result") or {}).get("paid_keys") or []
    )


@router.post(
    "/sessions/{session_id}/complete",
    response_model=GameSessionCompleteResponse,
)
async def complete_game_session(
    session_id: uuid.UUID,
    body: GameSessionCompleteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    session = await get_game_session_for_update(db, session_id=session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Game session not found.",
        )
    if session.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This game session belongs to another user.",
        )
    if session.completed_at is not None and session.xp_awarded:
        existing_award = await get_existing_xp_award(
            db=db,
            user=current_user,
            source="game",
            source_id=str(session.id),
        )
        practice = (session.session_data or {}).get("practice_only")
        # A session that earned nothing (every answer wrong, or an old practice
        # session) has no XP row to find; only one that earned XP must have one.
        if existing_award is None and (session.xp_earned or 0) > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Completed game session has no XP transaction.",
            )
        score_result = (session.session_data or {}).get("score_result") or {}
        return GameSessionCompleteResponse(
            session_id=str(session.id),
            game_type=session.game_type,
            score=score_result.get("score", session.correct_answers or 0),
            correct_count=session.correct_answers or 0,
            total_count=session.total_questions or 0,
            raw_xp=score_result.get("raw_xp", session.xp_earned or 0),
            penalties=score_result.get("penalties", 0),
            base_xp=score_result.get(
                "base_xp",
                existing_award.base_xp if existing_award else 0,
            ),
            xp_awarded=existing_award.xp_awarded if existing_award else 0,
            bonus_gems_awarded=score_result.get("bonus_gems_awarded", 0),
            award_status="practice" if practice else "already_awarded",
            duration_seconds=session.duration_seconds or 0,
            rescued_count=len(score_result.get("rescued_ids") or []),
            xp_result=existing_award.to_dict() if existing_award else None,
        )
    if session.completed_at is not None or session.xp_awarded:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Game session is in an inconsistent completion state.",
        )

    started_at = session.started_at or session.created_at
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    completed_at = datetime.now(timezone.utc)
    duration_seconds = max(0, int((completed_at - started_at).total_seconds()))
    if duration_seconds > GAME_SESSION_TTL_SECONDS:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Game session has expired.",
        )
    session_data = session.session_data or {}
    if session_data.get("protocol") != game_play.PROTOCOL:
        raise HTTPException(status.HTTP_409_CONFLICT, "Start the game with protocol=2.")
    # First: the learner-error rows below take a key-share lock on the user, and
    # upgrading it later deadlocks two completions at once. It also makes two
    # parallel completions see each other in the overlap check.
    await lock_reward_user(db, current_user)
    expected_items = session_data.get("expected_items") or []
    skip_tokens = session_data.get("skip_tokens", 0)
    skipped = session_data.get("skipped_items", [])
    saved = [*skipped, *session_data.get("clover_rescues", [])]
    # Every answer was graded as it came in; the client's list is ignored.
    submitted_answers = game_play.graded_answers(session_data)
    hint_penalty = game_play.hint_penalty(session_data)

    try:
        score = score_game(
            game_type=session.game_type,
            expected_items=expected_items,
            submitted_answers=submitted_answers,
            hint_penalty=hint_penalty,
        )
    except GameScoringError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    # A second per answered item at least: a person cannot answer faster, a
    # script can. Unanswered items do not count, so leaving early still completes.
    answered_count = len(game_play.answered_ids(session_data))
    if duration_seconds < max(MIN_GAME_SECONDS, math.ceil(SECONDS_PER_ITEM * answered_count)):
        # A purchased skip can legitimately finish a one-word round at once.
        covers_skipped_round = (
            score.correct_count == 0
            and len(score.incorrect_ids.difference(skipped)) <= skip_tokens
            and score.incorrect_ids.difference(skipped).issubset(
                rescued_id.strip() for rescued_id in body.rescued_ids
            )
        )
        if not covers_skipped_round:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Game session completed too quickly.",
            )

    answered = {item_id.strip() for item_id in game_play.answered_ids(session_data)}
    submitted_by_id = {a["id"].strip(): a["answer"] for a in submitted_answers}
    for expected in expected_items:
        item_id = str(expected["id"]).strip()
        if item_id in score.incorrect_ids and item_id in answered:
            submitted_answer = submitted_by_id[item_id]
            expected_answer = expected["answer"]
            await record_learner_error(
                db,
                user_id=current_user.id,
                source="game",
                is_correct=False,
                submitted_answer=submitted_answer,
                correct_answer=str(expected_answer or ""),
                context={
                    "game_type": session.game_type,
                    "session_id": str(session.id),
                },
            )
            mistake = game_mistake_entry(
                session.game_type, expected, submitted_answer, str(session.id)
            )
            if mistake is not None:
                await upsert_mistake(db, current_user.id, mistake, completed_at)
            if session.game_type in {
                "word_scramble",
                "spelling_bee",
                "matching",
                "hangman",
            }:
                await record_game_vocab_lapse(
                    db,
                    user_id=current_user.id,
                    game_word_id=str(expected["id"]),
                )
            elif session.game_type == "grammar_quiz" and expected.get("topic"):
                await record_game_grammar_lapse(
                    db,
                    user_id=current_user.id,
                    topic=expected["topic"],
                )

    # Successful clovers and skip tokens restore XP after incorrect answers
    # have been recorded for learning. Each saved use covers one distinct miss.
    rescue_budget = sum(
        1 for rolled in (session_data.get("lucky_clovers") or []) if rolled is True
    ) + skip_tokens
    xp_by_id = {
        str(item["id"]).strip(): int(item["xp_value"]) for item in expected_items
    }
    # Current games bind each rescue to the outcome as it happens. Only
    # older sessions can have unassigned rolls or tokens to reconcile.
    rescued_ids = [key for key in dict.fromkeys(saved) if key in score.incorrect_ids]
    for raw_id in body.rescued_ids:
        rescued_id = raw_id.strip()
        if rescue_budget <= 0:
            break
        if rescued_id in rescued_ids or rescued_id not in score.incorrect_ids:
            continue
        rescued_ids.append(rescued_id)
        rescue_budget -= 1
    rescued_xp = sum(xp_by_id[rescued_id] for rescued_id in rescued_ids)
    base_xp = score.final_base_xp + rescued_xp

    paid_keys: list[str] = []
    practice = await _overlaps_a_paid_session(
        db, current_user.id, session.id, started_at, completed_at
    )
    if practice:
        # Paid play time cannot overlap: a session run alongside one that was
        # already paid is practice. It is still graded and still teaches.
        base_xp = 0
        session_data = {**session_data, "practice_only": True}
        session.session_data = session_data
    else:
        items_by_id = {str(item["id"]).strip(): item for item in expected_items}
        times_paid = await _reward_keys_paid_since(
            db, current_user.id, completed_at - REWARD_DECAY_WINDOW
        )
        lost_to_decay = 0
        for item_id in [i for i in xp_by_id if i not in score.incorrect_ids] + rescued_ids:
            key = game_play.reward_key(items_by_id[item_id])
            paid = game_play.decayed_xp(xp_by_id[item_id], times_paid[key])
            lost_to_decay += xp_by_id[item_id] - paid
            if paid > 0:
                # Only real payouts count; a zero must not keep a word at zero.
                times_paid[key] += 1
                paid_keys.append(key)
        base_xp = max(0, base_xp - lost_to_decay)

    item_multiplier = combined_item_multiplier(
        await ItemEffectsService(db).get_xp_multiplier(current_user.id),
        session_data,
    )
    xp_result = await award_xp_transaction(
        db=db,
        user=current_user,
        source="game",
        base_xp=base_xp,
        source_id=str(session.id),
        source_detail=session.game_type,
        # Computed above from the server's own start/finish times, not from
        # body.client_duration_seconds.
        duration_seconds=duration_seconds,
        commit=False,
        item_multiplier=item_multiplier,
    )

    session_score = score.correct_count * session_data.get("score_multiplier", 1)
    session.score = session_score
    session.correct_answers = score.correct_count
    session.total_questions = score.total_count
    session.duration_seconds = duration_seconds
    session.xp_earned = xp_result.xp_awarded
    session.xp_awarded = True
    session.completed_at = completed_at
    bonus_gems = await unit_milestones.reward_scramble(db, session)
    session.session_data = {
        **session_data,
        "submitted_answers": [
            answer.model_dump() for answer in body.answers
        ],
        "client_duration_seconds": body.client_duration_seconds,
        "hints_used": body.hints_used,
        "score_result": {
            "score": session_score,
            "bonus_gems_awarded": bonus_gems,
            "raw_xp": score.raw_xp,
            "penalties": score.penalties,
            "base_xp": base_xp,
            "rescued_ids": rescued_ids,
            "rescued_xp": rescued_xp,
            "paid_keys": paid_keys,
        },
    }
    try:
        await update_user_streak(db, current_user.id)
    except Exception as e:
        logger.error("Error updating streak on game completion: %s", e, exc_info=True)
    await db.commit()
    await invalidate_reward_caches(current_user.id)

    # CEFR proficiency tracking: one batch per completed game session,
    # counting each answered item. Best-effort — must not fail a session the user already
    # completed. The `completed_at`/`xp_awarded` guard above is this
    # route's idempotency boundary, so this only runs once per session.
    try:
        level_code = session.cefr_level or current_user.level
        if answered and level_code in {lvl.value for lvl in ProficiencyLevel}:
            total = len(answered)
            correct = len(answered - score.incorrect_ids)
            await record_exercise_results_for_user(
                db,
                current_user,
                [
                    GradedBatch(
                        answered_count=total,
                        correct_count=correct,
                        exercise_type="game",
                        skill=ProficiencyService.skill_for_game(session.game_type),
                        difficulty_level=ProficiencyLevel(level_code),
                        is_correct=correct >= total,
                        score=100.0 * correct / total,
                        time_spent_seconds=duration_seconds,
                    )
                ],
            )
    except Exception as e:
        logger.warning("Proficiency update error: %s", e)
        # A failed statement aborts the transaction; the response and the
        # achievement check below still need the session.
        await db.rollback()
        for instance in (current_user, session):
            await db.refresh(instance)

    try:
        unlocked_achievements = await check_achievements_for_user(
            db,
            current_user.id,
            "game_complete",
        )
        if unlocked_achievements:
            await db.commit()
    except Exception:
        logger.exception(
            "Achievement evaluation failed after game session %s",
            session.id,
        )
        await db.rollback()
        await db.refresh(session)

    return GameSessionCompleteResponse(
        session_id=str(session.id),
        game_type=session.game_type,
        score=session_score,
        correct_count=score.correct_count,
        total_count=score.total_count,
        raw_xp=score.raw_xp,
        penalties=score.penalties,
        base_xp=base_xp,
        xp_awarded=xp_result.xp_awarded,
        bonus_gems_awarded=bonus_gems,
        award_status=(
            "practice" if practice
            else "awarded" if xp_result.xp_awarded > 0
            else "no_reward"
        ),
        duration_seconds=duration_seconds,
        rescued_count=len(rescued_ids),
        xp_result=xp_result.to_dict(),
    )


# ============================================================================
# Game Categories Metadata
# ============================================================================

@router.get("/categories")
async def get_game_categories(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get distinct word categories and their word counts from the game_words table."""
    await _ensure_seeded(db)

    result = await db.execute(
        select(GameWord.category, func.count(GameWord.id).label("count"))
        .group_by(GameWord.category)
    )
    rows = result.all()

    return {
        "categories": [
            {
                "id": row.category,
                "label": row.category.replace("_", " ").title(),
                "count": row.count,
            }
            for row in rows
        ]
    }
