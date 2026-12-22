"""Weekly cohorts on leaderboard entries; weekly score becomes base XP.

Revision ID: leaderboard_cohorts
Revises: pg_daily_stats
"""

import sqlalchemy as sa
from alembic import op

revision = "leaderboard_cohorts"
down_revision = "pg_daily_stats"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("leaderboard_entries", sa.Column("cohort", sa.Integer(), nullable=True))
    op.create_index(
        "ix_leaderboard_week_league_cohort",
        "leaderboard_entries",
        ["week_start", "league", "cohort"],
    )
    # The weekly score is now the ledger's base XP without achievements (no streak,
    # item or achievement bonus), so recompute every week from the ledger.
    op.execute(
        """
        UPDATE leaderboard_entries AS le
        SET xp_earned = COALESCE((
            SELECT SUM(LEAST(t.base_amount, t.amount))
            FROM xp_transactions AS t
            WHERE t.user_id = le.user_id
              AND t.created_at >= le.week_start
              AND t.created_at < le.week_start + INTERVAL '7 days'
              AND t.source NOT IN ('achievement', 'achievement_batch')
        ), 0)
        """
    )
    # Reads used to create empty rows; a learner now joins with their first XP.
    op.execute("DELETE FROM leaderboard_entries WHERE xp_earned <= 0")
    op.execute(
        """
        UPDATE leaderboard_entries AS le
        SET cohort = ranked.cohort
        FROM (
            SELECT id, (ROW_NUMBER() OVER (
                PARTITION BY week_start, league ORDER BY created_at, id
            ) - 1) / 30 + 1 AS cohort
            FROM leaderboard_entries
        ) AS ranked
        WHERE ranked.id = le.id
        """
    )
    # league_reset is gone; a job left mid-flight could only fail on apply.
    op.execute(
        "UPDATE ranking_agent_jobs SET status = 'cancelled' "
        "WHERE job_type = 'league_reset' "
        "AND status NOT IN ('completed', 'failed', 'cancelled')"
    )


def downgrade() -> None:
    op.drop_index("ix_leaderboard_week_league_cohort", table_name="leaderboard_entries")
    op.drop_column("leaderboard_entries", "cohort")
