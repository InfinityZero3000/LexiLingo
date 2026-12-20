import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/envelope.dart';
import 'package:lexilingo_app/features/achievements/data/datasources/achievement_remote_datasource.dart';
import 'package:lexilingo_app/features/achievements/data/models/achievement_model.dart';
import 'package:lexilingo_app/features/achievements/domain/entities/achievement_entity.dart';
import 'package:lexilingo_app/features/level/domain/services/level_calculator.dart';

enum LevelRewardStatus { locked, claimable, claimed }

class LevelReward {
  const LevelReward({
    required this.level,
    required this.gems,
    required this.xpRequired,
    required this.status,
  });

  final int level;
  final int gems;
  final int xpRequired;
  final LevelRewardStatus status;

  factory LevelReward.fromJson(Map<String, dynamic> json) => LevelReward(
    level: json['level'] as int,
    gems: json['gems'] as int,
    xpRequired: json['xp_required'] as int,
    status: switch (json['status']) {
      'claimed' => LevelRewardStatus.claimed,
      'claimable' => LevelRewardStatus.claimable,
      _ => LevelRewardStatus.locked,
    },
  );

  LevelReward copyWith({LevelRewardStatus? status}) => LevelReward(
    level: level,
    gems: gems,
    xpRequired: xpRequired,
    status: status ?? this.status,
  );
}

/// Badge ownership is independent of the manually claimed gems.
class LevelRewardBadge {
  const LevelRewardBadge({
    required this.achievement,
    required this.xpRequired,
    required this.isUnlocked,
  });

  final AchievementEntity achievement;
  final int xpRequired;
  final bool isUnlocked;

  int get level => achievement.conditionValue;

  factory LevelRewardBadge.fromJson(Map<String, dynamic> json) =>
      LevelRewardBadge(
        achievement: AchievementModel.fromJson(
          Map<String, dynamic>.from(json['achievement'] as Map),
        ),
        xpRequired: json['xp_required'] as int,
        isUnlocked: json['is_unlocked'] == true,
      );
}

class LevelMilestone {
  const LevelMilestone({
    required this.level,
    required this.xpRequired,
    required this.reward,
    required this.badges,
  });

  final int level;
  final int xpRequired;
  final LevelReward? reward;
  final List<LevelRewardBadge> badges;

  bool get isComplete =>
      (reward == null || reward!.status == LevelRewardStatus.claimed) &&
      badges.every((badge) => badge.isUnlocked);

  bool get isClaimable => reward?.status == LevelRewardStatus.claimable;
}

class LevelRewardsOverview {
  const LevelRewardsOverview({
    required this.numericLevel,
    required this.totalXp,
    required this.rewards,
    this.badges,
  });

  final int numericLevel;
  final int totalXp;
  final List<LevelReward> rewards;

  /// Null means the old API or an unavailable lookup, not "no badges".
  final List<LevelRewardBadge>? badges;

  int get xpForNextLevel => LevelCalculator.xpForSingleLevel(numericLevel);
  int get xpInLevel =>
      (totalXp - LevelCalculator.totalXpForLevel(numericLevel))
          .clamp(0, xpForNextLevel);
  int get remainingXp => xpForNextLevel - xpInLevel;
  double get progress =>
      xpForNextLevel > 0 ? xpInLevel / xpForNextLevel : 0;

  List<LevelMilestone> get milestones {
    final gemsByLevel = {for (final reward in rewards) reward.level: reward};
    final badgesByLevel = <int, List<LevelRewardBadge>>{};
    for (final badge in badges ?? const <LevelRewardBadge>[]) {
      badgesByLevel.putIfAbsent(badge.level, () => []).add(badge);
    }
    final levels = {...gemsByLevel.keys, ...badgesByLevel.keys}.toList()..sort();
    return [
      for (final level in levels)
        LevelMilestone(
          level: level,
          xpRequired: gemsByLevel[level]?.xpRequired ??
              badgesByLevel[level]!.first.xpRequired,
          reward: gemsByLevel[level],
          badges: badgesByLevel[level] ?? const [],
        ),
    ];
  }

  LevelRewardBadge? get nextBadge {
    final upcoming = (badges ?? const <LevelRewardBadge>[])
        .where((badge) => !badge.isUnlocked && badge.level > numericLevel)
        .toList()
      ..sort((a, b) => a.level.compareTo(b.level));
    return upcoming.firstOrNull;
  }

  LevelRewardsOverview withClaimed(int level) => LevelRewardsOverview(
    numericLevel: numericLevel,
    totalXp: totalXp,
    badges: badges,
    rewards: [
      for (final reward in rewards)
        if (reward.level == level)
          reward.copyWith(status: LevelRewardStatus.claimed)
        else
          reward,
    ],
  );

  LevelRewardsOverview withBadges(List<LevelRewardBadge> value) =>
      LevelRewardsOverview(
        numericLevel: numericLevel,
        totalXp: totalXp,
        rewards: rewards,
        badges: value,
      );

  factory LevelRewardsOverview.fromJson(Map<String, dynamic> json) {
    final totalXp = json['total_xp'] as int;
    return LevelRewardsOverview(
      numericLevel: json['numeric_level'] as int? ??
          LevelCalculator.calculateNumericLevel(totalXp),
      totalXp: totalXp,
      rewards: [
        for (final row in json['rewards'] as List)
          LevelReward.fromJson(Map<String, dynamic>.from(row as Map)),
      ],
      badges: json['level_badges'] is List
          ? [
              for (final row in json['level_badges'] as List)
                LevelRewardBadge.fromJson(Map<String, dynamic>.from(row as Map)),
            ]
          : null,
    );
  }
}

class LevelRewardsDataSource {
  LevelRewardsDataSource(this._apiClient);

  final ApiClient _apiClient;

  Future<LevelRewardsOverview> fetch() async {
    final body = await _apiClient.get('/gamification/level-rewards');
    if (body['success'] == false) {
      throw const FormatException('Level rewards request failed');
    }
    return LevelRewardsOverview.fromJson(unwrapObject(body));
  }

  /// Rolling deployment: old servers lack the additive level_badges field.
  /// The sheet loads this separately so gems remain available on a slow network.
  Future<List<LevelRewardBadge>> fetchLegacyBadges() async {
    final source = AchievementRemoteDataSourceImpl(apiClient: _apiClient);
    final (all, mine) = await (
      source.getAllAchievements(),
      source.getMyAchievements(),
    ).wait;
    final earned = {for (final item in mine) item.achievement.id};
    final entries = {
      for (final badge in all) badge.id: badge,
      for (final badge in mine) badge.achievement.id: badge.achievement,
    };
    return [
      for (final badge in entries.values)
        if (badge.conditionType == 'numeric_level' &&
            badge.conditionValue >= 1 &&
            (!badge.isHidden || earned.contains(badge.id)))
          LevelRewardBadge(
            achievement: badge,
            xpRequired: LevelCalculator.totalXpForLevel(badge.conditionValue),
            isUnlocked: earned.contains(badge.id),
          ),
    ];
  }

  /// Gems paid by this call: 0 only for a confirmed idempotent replay.
  Future<int> claim(int level) async {
    final body = await _apiClient.post('/gamification/level-rewards/$level/claim');
    final result = unwrapObject(body);
    final paid = result['gems_awarded'];
    if (body['success'] == false ||
        result['level'] != level ||
        paid is! int ||
        paid < 0 ||
        (paid == 0 && result['already_claimed'] != true)) {
      throw const FormatException('Unconfirmed level reward claim');
    }
    return paid;
  }
}
