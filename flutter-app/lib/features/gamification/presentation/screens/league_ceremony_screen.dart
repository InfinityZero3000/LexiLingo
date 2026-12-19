import '../widgets/reward_celebration.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/rank_up_dialog.dart';

enum LeagueCeremonyType { promotion, demotion }

class LeagueCeremonyScreen extends StatelessWidget {
  final String newLeague;
  final String? previousLeague;
  final LeagueCeremonyType type;
  final VoidCallback onContinue;

  const LeagueCeremonyScreen({
    super.key,
    required this.newLeague,
    this.previousLeague,
    required this.type,
    required this.onContinue,
  });

  static Future<void> show(
    BuildContext context, {
    required String newLeague,
    String? previousLeague,
    required LeagueCeremonyType type,
    required VoidCallback onContinue,
  }) {
    if (type == LeagueCeremonyType.promotion) {
      RewardCelebration.warm(context, RewardMoment.rank);
    }
    return Navigator.of(context, rootNavigator: true).push<void>(
      PageRouteBuilder<void>(
        transitionDuration: Duration.zero,
        reverseTransitionDuration: Duration.zero,
        pageBuilder: (_, _, _) => LeagueCeremonyScreen(
          newLeague: newLeague,
          previousLeague: previousLeague,
          type: type,
          onContinue: onContinue,
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final demoted = type == LeagueCeremonyType.demotion;
    return RankCelebration(
      rank: newLeague,
      previous: previousLeague,
      weekly: true,
      demoted: demoted,
      action: demoted
          ? 'gamification.league.fightBack'.tr()
          : 'gamification.league.claimSpot'.tr(),
      onContinue: () {
        if (ModalRoute.isCurrentOf(context) == false) return;
        Navigator.of(context).pop();
        onContinue();
      },
    );
  }
}
