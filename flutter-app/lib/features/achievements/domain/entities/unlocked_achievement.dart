import 'achievement_entity.dart';

/// A reward event can arrive before the catalog or without its badge slug.
class UnlockedAchievement extends AchievementEntity {
  const UnlockedAchievement({
    required super.id,
    super.slug,
    required super.name,
    required super.description,
    super.badgeIcon,
    super.badgeColor,
    required super.category,
    required super.rarity,
    required super.xpReward,
    required super.gemsReward,
    super.conditionType = '',
    super.conditionValue = 0,
  });

  /// The unlock response owns the rewards. Match artwork by ID, never title.
  UnlockedAchievement withArtwork(AchievementEntity entry) =>
      UnlockedAchievement(
        id: id,
        slug: slug ?? entry.slug,
        name: name,
        description: description,
        badgeIcon: badgeIcon ?? entry.badgeIcon,
        badgeColor: badgeColor ?? entry.badgeColor,
        category: category,
        rarity: rarity,
        xpReward: xpReward,
        gemsReward: gemsReward,
        conditionType: entry.conditionType,
        conditionValue: entry.conditionValue,
      );
}
