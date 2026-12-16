/// Badge Asset Mapper
/// Maps achievement IDs to custom badge images in assets/badges/
///
/// All badge PNG files are mapped to achievement IDs.
/// The AchievementBadge widget uses this to show image assets
/// and falls back to SmartAchievementBadge if no mapping exists.
library;

import 'package:lexilingo_app/core/network/api_config.dart';

class BadgeAssetMapper {
  BadgeAssetMapper._();

  static const String _basePath = 'assets/badges';

  /// Map achievement IDs to their badge image files
  static const Map<String, String> _badgeAssets = {
    // ===================== LESSON ACHIEVEMENTS =====================
    'first_steps': 'common-lesson.png',
    'dedicated_learner': 'common-lesson.png',
    'knowledge_seeker': 'rare-lesson.png',
    'scholar': 'epic-lesson.png',
    'professor': 'legendary-lesson.png',

    // ===================== STREAK ACHIEVEMENTS =====================
    'getting_started': 'streak3.png',
    'week_warrior': 'streak7.png',
    'two_weeks_strong': 'streak14.png',
    'month_master': 'streak30.png',
    'quarterly_champion': 'streak90.png',
    'year_legend': 'streak365.png',

    // ===================== VOCABULARY ACHIEVEMENTS =================
    'word_collector': 'common-vocabulary.png',
    'vocab_builder': 'rare-vocabulary.png',
    'vocab_master': 'epic-vocabulary.png',
    'walking_dictionary': 'legendary-vocabulary.png',

    // ===================== QUIZ / PERFECT SCORE ====================
    'perfectionist': '100%.png',
    'first_perfect_score': 'first-perfect.png',
    'accuracy_master': 'perfect-10.png',
    'flawless': 'perfect-50.png',
    'quiz_champion': 'quiz-champion.png',

    // ===================== COURSE ACHIEVEMENTS =====================
    'course_explorer': 'course-graduate.png',
    'course_champion': 'course-master.png',

    // ===================== VOICE ACHIEVEMENTS ======================
    'voice_beginner': 'voice-starter.png',
    'voice_talent': 'voice-pro.png',
    'pronunciation_master': 'pronunciation-pro.png',

    // ===================== LEVEL MILESTONES ========================
    'level_25': 'lv25.png',
    'level_50': 'lv50.png',
    'level_100': 'lv100.png',
    'level_150': 'lv150.png',
    'level_200': 'lv200.png',
    'level_300': 'lv300.png',
    'level_500': 'lv500.png',

    // ===================== SPECIAL — TIME-BASED ====================
    'night_owl': 'moon.png',
    'early_bird': 'early-bird.png',
    'speed_demon': 'speed-demon.png',

    // ===================== SPECIAL — SKILL MASTERY =================
    'grammar_guardian': 'grammar-guardian.png',
    'culture_explorer': 'culture-explorer.png',
    'writing_wizard': 'writing-wizard.png',
    'listening_legend': 'listening-legend.png',

    // ===================== SPECIAL — SOCIAL ========================
    'social_butterfly': 'social-butterfly.png',
    'conversation_champion': 'conversation-champion.png',
    'feedback_friend': 'feedback-friend.png',

    // ===================== SPECIAL — MILESTONES ====================
    'challenge_crusher': 'challenge-crusher.png',
    'milestone_maker': 'milestone-maker.png',
    'comeback_king': 'comeback-king.png',

    // ===================== XP ======================================
    'xp_hunter': 'xp-hunter.png',
    'xp_warrior': 'xp-warrior.png',
    'xp_champion': 'xp-champion.png',
    'xp_legend': 'xp-legend.png',

    // ===================== ACTIVITY, CEFR, EVENTS ===================
    'game_starter': 'game-starter.png',
    'game_adept': 'game-adept.png',
    'game_champion': 'game-champion.png',
    'review_starter': 'review-starter.png',
    'review_keeper': 'review-keeper.png',
    'news_starter': 'news-starter.png',
    'news_explorer': 'news-explorer.png',
    'news_scholar': 'news-scholar.png',
    'reading_starter': 'reading-starter.png',
    'reading_explorer': 'reading-explorer.png',
    'reading_scholar': 'reading-scholar.png',
    'mistake_reviewer': 'mistake-reviewer.png',
    'mistake_keeper': 'mistake-keeper.png',
    'podcast_explorer': 'podcast-explorer.png',
    'podcast_regular': 'podcast-regular.png',
    'video_explorer': 'video-explorer.png',
    'video_regular': 'video-regular.png',
    'ielts_practice_starter': 'ielts-practice-starter.png',
    'ielts_practice_regular': 'ielts-practice-regular.png',
    'ielts_practice_scholar': 'ielts-practice-scholar.png',
    'cefr_a1': 'cefr-a1.png',
    'cefr_a2': 'cefr-a2.png',
    'cefr_b1': 'cefr-b1.png',
    'cefr_b2': 'cefr-b2.png',
    'cefr_c1': 'cefr-c1.png',
    'cefr_c2': 'cefr-c2.png',
    'event_tet': 'event-tet.png',
    'event_summer': 'event-summer.png',
    'event_halloween': 'event-halloween.png',
  };

  /// Get badge asset path for an achievement
  /// Returns null if no custom asset exists
  static String? getBadgeAsset(String achievementId) {
    final filename = _badgeAssets[achievementId.toLowerCase()];
    if (filename == null) return null;
    return '$_basePath/$filename';
  }

  /// Check if achievement has a custom badge image
  static bool hasCustomBadge(String achievementId) {
    return _badgeAssets.containsKey(achievementId.toLowerCase());
  }

  /// Check if achievement has a mapped badge and the file is available.
  static bool hasRenderableBadge(String achievementId) {
    return _badgeAssets.containsKey(achievementId.toLowerCase());
  }

  /// Get all badge assets that need to be created
  static List<String> getAllRequiredAssets() {
    return _badgeAssets.values.map((f) => '$_basePath/$f').toList();
  }
}

enum BadgeImageKind { asset, network, none }

class BadgeImage {
  const BadgeImage._(this.kind, this.value);

  const BadgeImage.asset(String path) : this._(BadgeImageKind.asset, path);
  const BadgeImage.network(String url) : this._(BadgeImageKind.network, url);
  static const BadgeImage none = BadgeImage._(BadgeImageKind.none, null);

  final BadgeImageKind kind;
  final String? value;
}

/// Decides what to draw for a badge: bundled asset by slug, then a
/// `/media/...` upload, then an absolute URL, else nothing (placeholder).
/// A `badge_icon` is never joined onto `assets/badges/`.
BadgeImage resolveBadgeImage({
  required String slug,
  String? badgeIcon,
  String? mediaBaseUrl,
}) {
  final asset = BadgeAssetMapper.getBadgeAsset(slug.trim());
  if (asset != null) return BadgeImage.asset(asset);

  final icon = badgeIcon?.trim() ?? '';
  if (icon.isEmpty) return BadgeImage.none;

  if (icon.startsWith('/media/')) {
    final base = (mediaBaseUrl ?? ApiConfig.mediaBaseUrl).replaceAll(
      RegExp(r'/+$'),
      '',
    );
    return BadgeImage.network('$base$icon');
  }

  final uri = Uri.tryParse(icon);
  if (uri != null &&
      (uri.scheme == 'http' || uri.scheme == 'https') &&
      uri.host.isNotEmpty) {
    // Rows written before 2026-11 pin a branch that no longer exists.
    return BadgeImage.network(icon.replaceFirst('@feature/', '@main/'));
  }
  return BadgeImage.none;
}
