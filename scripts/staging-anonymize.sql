-- Run against the staging database right after loading a prod dump, before anyone can reach it.
-- psql variable pwhash = bcrypt hash of the shared staging password.
BEGIN;
UPDATE users SET
  email = 'user-' || substr(id::text, 1, 8) || '@stg.invalid',
  username = 'user_' || substr(id::text, 1, 8),
  display_name = 'Learner ' || substr(id::text, 1, 4),
  avatar_url = NULL,
  onboarding_profile = NULL,
  hashed_password = :'pwhash';

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['refresh_tokens', 'notifications', 'notification_campaign_jobs',
                           'email_verification_tokens', 'password_reset_tokens']
  LOOP
    IF to_regclass('public.' || t) IS NOT NULL THEN
      EXECUTE format('DELETE FROM %I', t);
    END IF;
  END LOOP;
  IF to_regclass('public.user_devices') IS NOT NULL THEN
    EXECUTE 'UPDATE user_devices SET fcm_token = NULL';
  END IF;
END $$;
COMMIT;
