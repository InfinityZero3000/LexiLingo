"""How every table grows. A new table must declare it here or tests/test_table_growth_registry.py fails.

Classes:
  catalog            content/config rows that grow with admin work, not with usage
  bounded_per_user   a fixed number of rows per user or per (user, catalog item), enforced by a key
  rollup             a bounded aggregate (one row per user/day, per week, per fingerprint ...)
  pruned:<name>      has a retention task; <name> is its Celery beat entry (or task path)
  open:DATA_RETENTION#<anchor>   grows with usage and has no retention yet; the anchor is a heading
                     of docs/operations/DATA_RETENTION.md, which says what must move before pruning
"""

TABLE_GROWTH: dict[str, str] = {
    "achievements": "catalog",
    "activity_feeds": "open:DATA_RETENTION#8-activity_feeds",
    "admin_gem_grants": "catalog",  # one row per admin gem grant
    "admin_request_receipts": "catalog",  # one small row per keyed admin write
    "api_cache_entries": "open:DATA_RETENTION#18-api_cache_entries",
    "app_settings": "catalog",
    "audit_logs": "open:DATA_RETENTION#7-audit_logs",
    "banners": "catalog",
    "challenge_reward_claims": "rollup",  # UNIQUE (user, challenge, claim_date)
    "content_agent_jobs": "catalog",
    "content_agent_uploads": "pruned:cleanup-expired-content-agent-uploads",
    "content_provenance": "catalog",
    "content_quiz_attempts": "open:DATA_RETENTION#10-content_quiz_attempts",
    "course_categories": "catalog",
    "course_publish_records": "catalog",
    "courses": "catalog",
    "daily_activities": "rollup",  # UNIQUE (user, activity_date)
    "daily_review_sessions": "bounded_per_user",  # no writer left in app/; only account deletion touches it
    "exercise_attempts": "pruned:prune-exercise-attempts",
    "game_sessions": "open:DATA_RETENTION#6-game_sessions",
    "game_words": "catalog",
    "grammar_items": "catalog",
    "ielts_attempts": "open:DATA_RETENTION#13-ielts_attempts",
    "ielts_gradings": "open:DATA_RETENTION#14-ielts_gradings",
    "ielts_tests": "catalog",
    "kg_prerequisite_edges": "catalog",
    "leaderboard_entries": "rollup",  # UNIQUE (user, week_start)
    "learner_concept_states": "bounded_per_user",  # UNIQUE (user, concept)
    "learner_errors": "open:DATA_RETENTION#3-learner_errors",
    "learner_observation_events": "pruned:cleanup-learner-observations",
    "learner_state_profiles": "bounded_per_user",
    "learning_eval_attempts": "bounded_per_user",  # UNIQUE (user, form)
    "learning_eval_enrollments": "bounded_per_user",
    "lesson_attempts": "open:DATA_RETENTION#2-lesson_attempts",
    "lesson_completions": "bounded_per_user",  # UNIQUE (user, lesson)
    "lesson_generation_drafts": "catalog",  # admin AI drafts, short expires_at
    "lesson_vocabulary_items": "catalog",
    "lessons": "catalog",
    "level_assessment_tests": "open:DATA_RETENTION#16-level_assessment_tests",
    "level_exam_attempts": "open:DATA_RETENTION#15-level_exam_attempts",
    "media_resources": "catalog",
    "mistake_notebook_entries": "open:DATA_RETENTION#12-mistake_notebook_entries",
    "notification_campaign_jobs": "catalog",
    "notification_campaign_recipients": "pruned:prune-campaign-recipients",
    "notifications": "open:DATA_RETENTION#9-notifications",
    "ops_error_counts": "pruned:prune-error-counts",
    "ops_error_groups": "rollup",  # one row per error fingerprint
    "partner_api_keys": "catalog",
    "permissions": "catalog",
    "product_events": "pruned:prune-product-events",
    "productive_grade_daily_stats": "rollup",  # day x skill x CEFR x outcome
    "productive_label_items": "catalog",  # one per answer a human rated: grows with admin labelling, answer_text cleared at 180 days
    "productive_labels": "catalog",  # at most one per (item, rater); admin work, not usage
    "question_attempts": "open:DATA_RETENTION#1-question_attempts",
    "question_bank": "catalog",
    "ranking_agent_jobs": "catalog",  # one weekly_settlement job per week plus admin runs
    "refresh_tokens": "pruned:prune-refresh-tokens",
    "revenuecat_webhook_events": "pruned:prune-revenuecat-webhook-events",  # dedup ids, 90 days
    "reminder_deliveries": "open:DATA_RETENTION#11-reminder_deliveries",
    "role_permissions": "catalog",
    "roles": "catalog",
    "shop_items": "catalog",
    "skill_daily_stats": "rollup",  # PK (user, day, skill)
    "streaks": "bounded_per_user",
    "test_exams": "catalog",
    "units": "catalog",
    "user_achievements": "bounded_per_user",  # UNIQUE (user, achievement)
    "user_auth_identities": "bounded_per_user",  # UNIQUE (provider, subject); one per linked provider
    "user_course_progress": "bounded_per_user",  # UNIQUE (user, course)
    "user_devices": "bounded_per_user",  # UNIQUE device_id, upserted
    "user_entitlements": "bounded_per_user",
    "user_following": "bounded_per_user",  # UNIQUE (follower, following)
    "user_grammar_items": "bounded_per_user",
    "user_inventory": "bounded_per_user",  # one row per (user, shop item), quantity column
    "user_level_history": "open:DATA_RETENTION#17-user_level_history",
    "user_proficiency_profiles": "bounded_per_user",
    "user_progress": "bounded_per_user",  # one row per (user, lesson), updated in place
    "user_reminder_preferences": "bounded_per_user",
    "user_reward_grants": "rollup",  # UNIQUE (user, reward_key); league_week:<monday> adds one a week
    "user_skill_scores": "bounded_per_user",  # one row per (profile, skill)
    "user_vocab_knowledge": "bounded_per_user",  # no writer left in app/; only account deletion touches it
    "user_vocabulary": "bounded_per_user",  # UNIQUE (user, vocabulary item)
    "user_wallets": "bounded_per_user",
    "users": "bounded_per_user",  # the account itself; account deletion removes it
    "vocabulary_daily_words": "rollup",  # PK (user, utc_date)
    "vocabulary_deck_items": "bounded_per_user",  # UNIQUE (deck, user_vocabulary)
    "vocabulary_decks": "bounded_per_user",  # user-authored, a handful per learner
    "vocabulary_feedback": "bounded_per_user",  # PK (user, vocabulary item)
    "vocabulary_items": "catalog",  # UNIQUE (word, part_of_speech), so bounded by the language
    "vocabulary_reviews": "open:DATA_RETENTION#4-vocabulary_reviews",
    "wallet_transactions": "pruned:prune-wallet-transactions",
    "xp_transactions": "open:DATA_RETENTION#5-xp_transactions",
}
