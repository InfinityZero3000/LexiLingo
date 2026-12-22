import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/leaderboard_entry.dart';
import 'rank_asset_icon.dart';
import 'reward_celebration.dart';

class RankUpDialog extends StatelessWidget {
  final String newRank;
  final String oldRank;

  const RankUpDialog({super.key, required this.newRank, required this.oldRank});

  static Future<void> show(
    BuildContext context, {
    required String newRank,
    required String oldRank,
  }) {
    if (!isPromotion(oldRank, newRank)) return Future.value();
    RewardCelebration.warm(context, RewardMoment.rank);
    return showGeneralDialog<void>(
      context: context,
      barrierLabel: 'gamification.rankUp'.tr(),
      transitionDuration: Duration.zero,
      pageBuilder: (_, _, _) =>
          RankUpDialog(newRank: newRank, oldRank: oldRank),
    );
  }

  static bool isPromotion(String from, String to) {
    int index(String value) {
      final rank = value.toLowerCase().trim();
      return LeagueStatusEntity.leagueOrder.indexOf(
        rank == 'diamond' ? 'sapphire' : rank,
      );
    }

    final oldIndex = index(from);
    return oldIndex >= 0 && index(to) > oldIndex;
  }

  @override
  Widget build(BuildContext context) => RankCelebration(
    previous: oldRank,
    rank: newRank,
    action: 'lesson.continueButton'.tr(),
    onContinue: () {
      if (ModalRoute.isCurrentOf(context) != false) Navigator.of(context).pop();
    },
  );
}

/// Personal rank and the weekly league use the same insignia, but retain
/// different copy and completion actions.
class RankCelebration extends StatelessWidget {
  const RankCelebration({
    super.key,
    required this.rank,
    required this.previous,
    required this.action,
    required this.onContinue,
    this.weekly = false,
    this.demoted = false,
  });

  final String rank, action;
  final String? previous;
  final VoidCallback onContinue;
  final bool weekly, demoted;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context).textTheme;
    final visual = rankVisualDataFor(rank);
    // Match the leaderboard's blue and gold for Master promotions.
    final master = !demoted && visual.key == 'master';
    final accent = demoted
        ? const Color(0xff94b0db)
        : master
        ? AppColors.masterGradient.first
        : visual.color;
    final highlightAccent = master ? AppColors.masterGradient.last : null;
    final name = rankDisplayNameFor(rank);
    final old = previous;
    final message = demoted
        ? 'gamification.league.demoted'.tr(namedArgs: {'league': name})
        : weekly
        ? 'gamification.league.promoted'.tr(namedArgs: {'to': name})
        : 'leaderboard.${visual.key}Desc'.tr();
    // The five shorter assets share a 256px canvas, with the artwork
    // centered 15px below its midpoint. Keep the taller crowns at full fit.
    final compactArt =
        !demoted &&
        switch (visual.key) {
          'bronze' || 'silver' || 'gold' || 'platinum' || 'sapphire' => true,
          _ => false,
        };
    final scale = compactArt ? 1.14 : 1.0;
    // Stack at large text sizes so neither name is constrained to half
    // the available width or scaled back down against the user's preference.
    final stacked = MediaQuery.textScalerOf(context).scale(16) > 16;
    final rankNames = Flex(
      direction: stacked ? Axis.vertical : Axis.horizontal,
      mainAxisSize: MainAxisSize.min,
      mainAxisAlignment: MainAxisAlignment.center,
      children: [
        if (old != null && old.isNotEmpty && !demoted) ...[
          Flexible(
            child: Text(
              rankDisplayNameFor(old),
              textAlign: TextAlign.center,
              style: theme.titleMedium?.copyWith(
                color: const Color(0xffbdcde5),
                fontWeight: FontWeight.w700,
              ),
            ),
          ),
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 10),
            child: Icon(
              stacked
                  ? Icons.keyboard_double_arrow_down_rounded
                  : Icons.keyboard_double_arrow_right_rounded,
              size: 28,
              color: Color.lerp(accent, Colors.white, .3),
            ),
          ),
        ],
        Flexible(
          child: Text(
            name,
            textAlign: TextAlign.center,
            style: theme.headlineMedium?.copyWith(
              height: 1.2,
              color: Color.lerp(highlightAccent ?? accent, Colors.white, .44),
              fontWeight: FontWeight.w900,
            ),
          ),
        ),
      ],
    );
    return RewardCelebration(
      moment: demoted ? RewardMoment.demotion : RewardMoment.rank,
      eventId: 'rank:$rank',
      accent: accent,
      highlightAccent: highlightAccent,
      heading: demoted ? 'leaderboard.title'.tr() : 'gamification.rankUp'.tr(),
      emblem: (side) => RankAssetIcon(
        rank: rank,
        size: side,
        decorated: false,
        iconScale: scale,
        iconOffset: compactArt
            ? Offset(0, -side * scale * 15 / 256)
            : Offset.zero,
      ),
      details: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (stacked)
            rankNames
          else
            FittedBox(fit: BoxFit.scaleDown, child: rankNames),
          const SizedBox(height: 12),
          Text(
            message,
            textAlign: TextAlign.center,
            style: theme.bodyLarge?.copyWith(
              color: const Color(0xffd8e3fa),
              height: 1.45,
            ),
          ),
        ],
      ),
      action: action,
      onContinue: onContinue,
    );
  }
}
