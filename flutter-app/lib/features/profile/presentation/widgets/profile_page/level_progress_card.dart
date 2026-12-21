import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/level/level.dart';
import 'package:provider/provider.dart';

/// This is numeric XP progression, independent of CEFR and leaderboard rank.
class ProfileXpStrip extends StatelessWidget {
  const ProfileXpStrip({super.key});

  @override
  Widget build(BuildContext context) {
    final xp = context.select<LevelProvider, int>((level) => level.totalXp);
    final level = LevelCalculator.calculateNumericLevel(xp);
    final target = LevelCalculator.xpForSingleLevel(level);
    final earned = (xp - LevelCalculator.totalXpForLevel(level)).clamp(
      0,
      target,
    );
    final format = NumberFormat.decimalPattern(
      Localizations.localeOf(context).languageCode,
    );
    return Material(
      color: AppColors.primaryDark,
      child: InkWell(
        key: const ValueKey('profile-xp'),
        onTap: () => LevelRewardsSheet.show(context),
        child: Padding(
          padding: const EdgeInsets.fromLTRB(18, 14, 18, 15),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const Icon(
                    Icons.star_rounded,
                    size: 23,
                    color: AppColors.accentYellow,
                  ),
                  const SizedBox(width: 6),
                  Expanded(
                    child: Wrap(
                      alignment: WrapAlignment.spaceBetween,
                      spacing: 8,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        Text(
                          'profile.level'.tr(namedArgs: {'level': '$level'}),
                          style: const TextStyle(
                            color: Colors.white,
                            fontSize: 17,
                            fontWeight: FontWeight.w800,
                          ),
                        ),
                        Text(
                          'profile.xpProgress'.tr(
                            namedArgs: {
                              'current': format.format(earned),
                              'total': format.format(target),
                            },
                          ),
                          style: const TextStyle(
                            color: Colors.white,
                            fontSize: 13,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ],
                    ),
                  ),
                  const Icon(Icons.chevron_right_rounded, color: Colors.white),
                ],
              ),
              const SizedBox(height: 10),
              LinearProgressIndicator(
                value: earned / target,
                minHeight: 9,
                borderRadius: BorderRadius.circular(8),
                color: AppColors.accentYellow,
                backgroundColor: Colors.white24,
              ),
              const SizedBox(height: 7),
              Text(
                'profile.xpToNextLevel'.tr(
                  namedArgs: {
                    'xp': format.format(target - earned),
                    'level': '${level + 1}',
                  },
                ),
                style: const TextStyle(color: Colors.white, fontSize: 12),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
