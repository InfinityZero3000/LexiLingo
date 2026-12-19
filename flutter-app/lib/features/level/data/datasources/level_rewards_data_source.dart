import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/envelope.dart';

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

class LevelRewardsOverview {
  const LevelRewardsOverview({
    required this.numericLevel,
    required this.totalXp,
    required this.rewards,
  });

  final int numericLevel;
  final int totalXp;
  final List<LevelReward> rewards;

  factory LevelRewardsOverview.fromJson(Map<String, dynamic> json) =>
      LevelRewardsOverview(
        numericLevel: json['numeric_level'] as int? ?? 1,
        totalXp: json['total_xp'] as int? ?? 0,
        rewards: [
          for (final row in (json['rewards'] as List? ?? const []))
            LevelReward.fromJson(Map<String, dynamic>.from(row as Map)),
        ],
      );
}

class LevelRewardsDataSource {
  LevelRewardsDataSource(this._apiClient);

  final ApiClient _apiClient;

  Future<LevelRewardsOverview> fetch() async {
    final body = await _apiClient.get('/gamification/level-rewards');
    return LevelRewardsOverview.fromJson(unwrapObject(body));
  }

  /// Gems paid by this call: 0 when the reward had already been claimed.
  Future<int> claim(int level) async {
    final body = await _apiClient.post('/gamification/level-rewards/$level/claim');
    return unwrapObject(body)['gems_awarded'] as int? ?? 0;
  }
}
