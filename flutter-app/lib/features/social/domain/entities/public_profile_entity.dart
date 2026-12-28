import 'package:lexilingo_app/features/achievements/domain/entities/achievement_entity.dart';
import 'package:lexilingo_app/features/social/domain/entities/social_entities.dart';

/// What other learners may see of an account.
class PublicProfileEntity {
  const PublicProfileEntity({
    required this.userId,
    required this.username,
    required this.displayName,
    this.avatarUrl,
    this.level = 1,
    this.rank = 'bronze',
    this.totalXp = 0,
    this.currentStreak = 0,
    this.followers = 0,
    this.following = 0,
    this.isFollowing = false,
    this.isSelf = false,
    this.badges = const [],
    this.badgeCount = 0,
  });

  factory PublicProfileEntity.fromJson(Map<String, dynamic> json) {
    final username = json['username'] as String? ?? '';
    final name = json['display_name'] as String? ?? '';
    return PublicProfileEntity(
      userId: json['user_id'] as String? ?? '',
      username: username,
      displayName: name.isEmpty ? username : name,
      avatarUrl: json['avatar_url'] as String?,
      level: (json['level'] as num?)?.toInt() ?? 1,
      rank: json['rank'] as String? ?? 'bronze',
      totalXp: (json['total_xp'] as num?)?.toInt() ?? 0,
      currentStreak: (json['current_streak'] as num?)?.toInt() ?? 0,
      followers: (json['followers'] as num?)?.toInt() ?? 0,
      following: (json['following'] as num?)?.toInt() ?? 0,
      isFollowing: json['is_following'] as bool? ?? false,
      isSelf: json['is_self'] as bool? ?? false,
      badges: [
        for (final badge in json['badges'] as List? ?? const [])
          if (badge is Map<String, dynamic>) _badge(badge),
      ],
      badgeCount: (json['badge_count'] as num?)?.toInt() ?? 0,
    );
  }

  final String userId;
  final String username;
  final String displayName;
  final String? avatarUrl;
  final int level;
  final String rank;
  final int totalXp;
  final int currentStreak;
  final int followers;
  final int following;
  final bool isFollowing;
  final bool isSelf;
  final List<AchievementEntity> badges;
  final int badgeCount;

  PublicProfileEntity withFollowing(bool value) => value == isFollowing
      ? this
      : PublicProfileEntity(
          userId: userId,
          username: username,
          displayName: displayName,
          avatarUrl: avatarUrl,
          level: level,
          rank: rank,
          totalXp: totalXp,
          currentStreak: currentStreak,
          followers: value ? followers + 1 : (followers - 1).clamp(0, 1 << 31),
          following: following,
          isFollowing: value,
          isSelf: isSelf,
          badges: badges,
          badgeCount: badgeCount,
        );

  UserSocialProfileEntity get card => UserSocialProfileEntity(
    userId: userId,
    username: username,
    displayName: displayName,
    avatarUrl: avatarUrl,
    isFollowing: isFollowing,
    xp: totalXp,
    currentStreak: currentStreak,
  );

  static AchievementEntity _badge(Map<String, dynamic> json) =>
      AchievementEntity(
        id: json['slug'] as String? ?? json['name'] as String? ?? '',
        slug: json['slug'] as String?,
        name: json['name'] as String? ?? '',
        description: json['description'] as String? ?? '',
        conditionType: '',
        conditionValue: 0,
        badgeIcon: json['badge_icon'] as String?,
        badgeColor: json['badge_color'] as String?,
        category: '',
        xpReward: 0,
        gemsReward: 0,
        rarity: json['rarity'] as String? ?? 'common',
      );
}
