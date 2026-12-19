import 'package:lexilingo_app/core/widgets/learning_progress_motion.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/theme/app_tactile_theme.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/home/presentation/providers/home_provider.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/daily_goal_sheet.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/streak_provider.dart';
import 'package:lexilingo_app/features/progress/presentation/widgets/points_calendar_dialog.dart';
import 'package:lexilingo_app/features/user/presentation/providers/settings_provider.dart';

/// Streak on the left, the daily-goal ring on the right. The ring is the one
/// "today" measure on Home; the week dots are history, not another meter.
class StreakGoalStrip extends StatelessWidget {
  const StreakGoalStrip({super.key});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final tactile =
        theme.extension<AppTactileTheme>() ?? AppTactileTheme.from(theme);
    final goalXP = context.select<SettingsProvider, int>((s) => s.dailyGoalXP);

    return Consumer2<HomeProvider, StreakProvider>(
      builder: (context, home, streakProvider, _) {
        final streak = streakProvider.streak;
        final streakDays = streak?.currentStreak ?? home.streakDays;
        final isActiveToday = streak?.isActiveToday ?? false;
        final weekly = _sevenDays(streak?.weeklyActivity ?? home.weekProgress);
        final activeDays = weekly.where((d) => d).length;
        final earnedXP = home.dailyXP;
        final percentage = goalXP > 0
            ? (earnedXP / goalXP).clamp(0.0, 1.0)
            : 0.0;

        return Padding(
          padding: const EdgeInsets.fromLTRB(
            AppSpacing.lg,
            AppSpacing.md,
            AppSpacing.lg,
            0,
          ),
          child: DecoratedBox(
            decoration: tactile.decoration(
              variant: TactileSurfaceVariant.clean,
              fill: isDark
                  ? theme.colorScheme.surfaceContainerHighest
                  : theme.colorScheme.surface,
              accent: streakDays > 0
                  ? AppColors.deepOrange
                  : AppColorRoles.primary(isDark),
              borderRadius: BorderRadius.circular(AppRadius.xl),
              diagnosticId: 'home-streak-goal',
            ),
            child: Material(
              color: Colors.transparent,
              child: IntrinsicHeight(
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Expanded(
                      child: Semantics(
                        liveRegion: streak != null,
                        button: streak != null,
                        label: 'home.streakSemantics'.tr(
                          namedArgs: {
                            'count': '$streakDays',
                            'active': '$activeDays',
                          },
                        ),
                        child: InkWell(
                          borderRadius: const BorderRadius.horizontal(
                            left: Radius.circular(AppRadius.lg),
                          ),
                          onTap: streak == null
                              ? null
                              : () => showPointsCalendarDialog(context, streak),
                          child: Padding(
                            padding: const EdgeInsets.fromLTRB(
                              AppSpacing.lg,
                              AppSpacing.md,
                              AppSpacing.sm,
                              12,
                            ),
                            child: ExcludeSemantics(
                              child: Row(
                                children: [
                                  _Flame(
                                    streakDays: streakDays,
                                    isDark: isDark,
                                  ),
                                  const SizedBox(width: 12),
                                  Expanded(
                                    child: Column(
                                      crossAxisAlignment:
                                          CrossAxisAlignment.start,
                                      mainAxisAlignment:
                                          MainAxisAlignment.center,
                                      children: [
                                        Row(
                                          children: [
                                            Flexible(
                                              child: FxCount(
                                                value: streak?.currentStreak,
                                                eventId: streak?.currentStreak,
                                                builder: (_, value) => Text(
                                                  'home.dayStreakCount'.tr(
                                                    namedArgs: {
                                                      'count': streak == null
                                                          ? '$streakDays'
                                                          : '$value',
                                                    },
                                                  ),
                                                  maxLines: 1,
                                                  overflow:
                                                      TextOverflow.ellipsis,
                                                  style: theme
                                                      .textTheme
                                                      .titleMedium
                                                      ?.copyWith(
                                                        fontWeight:
                                                            FontWeight.w800,
                                                      ),
                                                ),
                                              ),
                                            ),
                                            if (streakProvider.freezeCount >
                                                0) ...[
                                              const SizedBox(
                                                width: AppSpacing.sm,
                                              ),
                                              _FreezeCount(
                                                count:
                                                    streakProvider.freezeCount,
                                                isDark: isDark,
                                              ),
                                            ],
                                          ],
                                        ),
                                        const SizedBox(height: 2),
                                        Text(
                                          streakProvider.freezeUsedToday
                                              ? 'home.streakFreezeUsed'.tr()
                                              : isActiveToday
                                              ? 'home.fireToday'.tr()
                                              : 'home.streakKeepAlive'.tr(),
                                          maxLines: 2,
                                          overflow: TextOverflow.ellipsis,
                                          style: theme.textTheme.bodySmall
                                              ?.copyWith(
                                                color: AppColorRoles.textMuted(
                                                  isDark,
                                                ),
                                              ),
                                        ),
                                        const SizedBox(height: 8),
                                        FittedBox(
                                          fit: BoxFit.scaleDown,
                                          child: _WeekDots(
                                            activity: weekly,
                                            isDark: isDark,
                                          ),
                                        ),
                                      ],
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          ),
                        ),
                      ),
                    ),
                    VerticalDivider(
                      width: 1,
                      thickness: 1,
                      indent: 12,
                      endIndent: 12,
                      color: theme.colorScheme.outlineVariant,
                    ),
                    ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 128),
                      child: Semantics(
                        button: true,
                        liveRegion: home.hasDailyXP,
                        label: 'home.dailyGoalSemantics'.tr(
                          namedArgs: {
                            'earned': '$earnedXP',
                            'goal': '$goalXP',
                            'percent': '${(percentage * 100).round()}',
                          },
                        ),
                        child: InkWell(
                          borderRadius: const BorderRadius.horizontal(
                            right: Radius.circular(AppRadius.lg),
                          ),
                          onTap: () => showDailyGoalSheet(context, home),
                          child: Padding(
                            padding: const EdgeInsets.symmetric(
                              horizontal: AppSpacing.lg,
                              vertical: AppSpacing.md,
                            ),
                            child: ExcludeSemantics(
                              child: Column(
                                mainAxisAlignment: MainAxisAlignment.center,
                                children: [
                                  _GoalRing(
                                    key: ValueKey((
                                      DateUtils.dateOnly(DateTime.now()),
                                      goalXP,
                                      home.hasDailyXP,
                                    )),
                                    percentage: percentage,
                                    isDark: isDark,
                                  ),
                                  const SizedBox(height: 6),
                                  FxCount(
                                    value: home.hasDailyXP ? earnedXP : null,
                                    eventId: earnedXP,
                                    builder: (_, value) => FittedBox(
                                      fit: BoxFit.scaleDown,
                                      child: Text(
                                        '$value/$goalXP XP',
                                        style: theme.textTheme.labelLarge
                                            ?.copyWith(
                                              fontWeight: FontWeight.w700,
                                              color: percentage >= 1
                                                  ? _success(isDark)
                                                  : AppColorRoles.primaryDeep(
                                                      isDark,
                                                    ),
                                            ),
                                      ),
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          ),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        );
      },
    );
  }

  static List<bool> _sevenDays(List<bool> source) =>
      List<bool>.generate(7, (i) => i < source.length && source[i]);

  static Color _success(bool isDark) =>
      isDark ? AppColors.successNeon : AppColors.greenSuccess;
}

class _FreezeCount extends StatelessWidget {
  const _FreezeCount({required this.count, required this.isDark});

  final int count;
  final bool isDark;

  @override
  Widget build(BuildContext context) {
    final color = AppColorRoles.primary(isDark);
    return Semantics(
      label: 'home.streakFreezesAvailable'.tr(namedArgs: {'count': '$count'}),
      child: ExcludeSemantics(
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.ac_unit_rounded, size: 16, color: color),
            const SizedBox(width: 2),
            Text(
              '$count',
              style: Theme.of(context).textTheme.labelLarge?.copyWith(
                fontWeight: FontWeight.w800,
                color: color,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _Flame extends StatelessWidget {
  const _Flame({required this.streakDays, required this.isDark});

  final int streakDays;
  final bool isDark;

  @override
  Widget build(BuildContext context) {
    final hasStreak = streakDays > 0;
    final ring = hasStreak
        ? AppColors.deepOrange
        : AppColors.grey500.withValues(alpha: 0.5);
    return Container(
      width: 48,
      height: 48,
      decoration: BoxDecoration(
        shape: BoxShape.circle,
        color: hasStreak
            ? AppColors.deepOrange.withValues(alpha: isDark ? 0.22 : 0.12)
            : AppColors.grey500.withValues(alpha: 0.12),
        border: Border.all(color: ring, width: 2),
      ),
      child: Center(child: _glyph(hasStreak)),
    );
  }

  Widget _glyph(bool hasStreak) {
    if (!hasStreak) {
      return const Icon(
        Icons.local_fire_department_rounded,
        size: 28,
        color: AppColors.grey500,
      );
    }
    return const Icon(
      Icons.local_fire_department_rounded,
      size: AppSpacing.xxl,
      color: AppColors.deepOrange,
    );
  }
}

class _WeekDots extends StatelessWidget {
  const _WeekDots({required this.activity, required this.isDark});

  final List<bool> activity;
  final bool isDark;

  @override
  Widget build(BuildContext context) {
    final today = DateTime.now().weekday; // 1 = Mon … 7 = Sun
    final idle = Theme.of(context).colorScheme.outlineVariant;
    return Row(
      children: [
        for (var i = 0; i < 7; i++) ...[
          if (i > 0) const SizedBox(width: 5),
          Container(
            width: 10,
            height: 10,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: activity[i] ? AppColors.deepOrange : idle,
              border: i + 1 == today
                  ? Border.all(color: AppColors.deepOrange, width: 2)
                  : null,
            ),
          ),
        ],
      ],
    );
  }
}

class _GoalRing extends StatelessWidget {
  const _GoalRing({super.key, required this.percentage, required this.isDark});

  final double percentage;
  final bool isDark;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final done = percentage >= 1;
    final accent = AppColorRoles.primary(isDark);
    final success = StreakGoalStrip._success(isDark);
    final color = done ? success : accent;
    return FxBurst(
      eventId: done ? 'daily-goal-complete' : null,
      kind: FxKind.micro,
      tone: FxTone.success,
      child: LearningProgressMotion(
        scopeId: 'goal',
        value: percentage,
        builder: (context, fraction) => SizedBox.square(
          dimension: 56,
          child: Stack(
            alignment: Alignment.center,
            children: [
              Positioned.fill(
                child: CircularProgressIndicator(
                  value: fraction,
                  strokeWidth: 6,
                  strokeCap: StrokeCap.round,
                  color: color,
                  backgroundColor: color.withValues(alpha: .15),
                ),
              ),
              if (done)
                Icon(Icons.check_rounded, color: success, size: 24)
              else
                Padding(
                  padding: const EdgeInsets.all(6),
                  child: FittedBox(
                    fit: BoxFit.scaleDown,
                    child: Text(
                      '${(fraction * 100).round()}%',
                      style: theme.textTheme.labelMedium?.copyWith(
                        fontWeight: FontWeight.w800,
                        color: AppColorRoles.primaryDeep(isDark),
                      ),
                    ),
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}
