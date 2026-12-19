import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/level/data/datasources/level_rewards_data_source.dart';

void main() {
  test('parses the overview the backend sends', () {
    final overview = LevelRewardsOverview.fromJson({
      'numeric_level': 5,
      'total_xp': 1500,
      'rewards': [
        {'level': 2, 'gems': 10, 'xp_required': 100, 'status': 'claimed'},
        {'level': 5, 'gems': 30, 'xp_required': 1118, 'status': 'claimable'},
        {'level': 10, 'gems': 50, 'xp_required': 3162, 'status': 'locked'},
      ],
    });
    expect(overview.numericLevel, 5);
    expect(overview.rewards.map((r) => r.status), [
      LevelRewardStatus.claimed,
      LevelRewardStatus.claimable,
      LevelRewardStatus.locked,
    ]);
    expect(
      overview.rewards[1].copyWith(status: LevelRewardStatus.claimed).status,
      LevelRewardStatus.claimed,
    );
  });

  test('an unknown status never reads as claimable', () {
    final reward = LevelReward.fromJson({
      'level': 3,
      'gems': 10,
      'xp_required': 300,
      'status': 'something-new',
    });
    expect(reward.status, LevelRewardStatus.locked);
  });
}
