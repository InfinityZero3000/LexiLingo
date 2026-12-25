import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/widgets/lottie_loading_widget.dart';
import 'package:provider/provider.dart';
import '../../domain/entities/daily_challenge_entity.dart';
import '../providers/daily_challenges_provider.dart';
import 'day_reset_countdown.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/widgets/game_icon.dart';
import 'package:lexilingo_app/features/level/presentation/providers/level_provider.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/utils/freshness.dart';

/// Daily Challenges Card for Home Screen
/// Shows today's challenges with progress
class DailyChallengesCard extends StatefulWidget {
  const DailyChallengesCard({super.key});

  @override
  State<DailyChallengesCard> createState() => _DailyChallengesCardState();
}

class _DailyChallengesCardState extends State<DailyChallengesCard> {
  @override
  void initState() {
    super.initState();
    // Load challenges when card is shown
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      context.read<DailyChallengesProvider>().loadChallenges(
        maxAge: kPassiveReloadWindow,
      );
    });
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;

    return Consumer<DailyChallengesProvider>(
      builder: (context, provider, child) {
        if (provider.isLoading && provider.challenges.isEmpty) {
          return Container(
            padding: const EdgeInsets.all(20),
            decoration: BoxDecoration(
              color: Theme.of(context).colorScheme.surface,
              borderRadius: BorderRadius.circular(AppRadius.lg),
              border: Border.all(
                color: isDark
                    ? AppColors.onGradient.withValues(alpha: 0.08)
                    : Theme.of(context).colorScheme.outlineVariant,

                width: 2,
              ),
            ),
            child: Column(
              children: [
                const LottieLoadingWidget.small(),
                const SizedBox(height: AppSpacing.md),
                Text(
                  'home.loadingChallenges'.tr(),
                  style: theme.textTheme.bodyMedium?.copyWith(
                    color: AppColorRoles.textSecondary(isDark),
                  ),
                ),
              ],
            ),
          );
        }

        if (provider.challenges.isEmpty) {
          return const SizedBox.shrink();
        }

        final accent = AppColors.purple;

        return Material(
          color: Colors.transparent,
          child: InkWell(
            onTap: () => _showChallengesSheet(context, provider),
            borderRadius: BorderRadius.circular(AppRadius.lg),
            child: Ink(
              padding: const EdgeInsets.all(AppSpacing.lg),
              decoration: BoxDecoration(
                color: Theme.of(context).colorScheme.surface,
                borderRadius: BorderRadius.circular(AppRadius.lg),
                border: Border.all(
                  color: isDark
                      ? accent.withValues(alpha: 0.35)
                      : accent.withValues(alpha: 0.22),
                  width: 2,
                ),
                boxShadow: [
                  BoxShadow(
                    color: isDark
                        ? AppColors.slate900.withValues(alpha: 0.3)
                        : accent.withValues(alpha: 0.12),
                    blurRadius: 0,
                    offset: const Offset(0, 4),
                  ),
                ],
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  // Header
                  Row(
                    children: [
                      Container(
                        width: 40,
                        height: 40,
                        padding: const EdgeInsets.all(AppSpacing.sm),
                        decoration: BoxDecoration(
                          color: accent.withValues(alpha: isDark ? 0.22 : 0.14),
                          borderRadius: BorderRadius.circular(AppRadius.md),
                        ),
                        child: const AppGameIcon(
                          GameIcon.star,
                          size: 22,
                          fallbackColor: AppColors.purple,
                        ),
                      ),
                      const SizedBox(width: AppSpacing.md),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              'home.dailyChallenges'.tr(),
                              style: theme.textTheme.titleMedium?.copyWith(
                                fontWeight: FontWeight.bold,
                                color: AppColorRoles.textPrimary(isDark),
                              ),
                            ),
                            Text(
                              'home.challengesCompleted'.tr(
                                namedArgs: {
                                  'completed': '${provider.completedCount}',
                                  'total': '${provider.totalChallenges}',
                                },
                              ),
                              style: theme.textTheme.bodySmall?.copyWith(
                                color: AppColorRoles.textSecondary(isDark),
                              ),
                            ),
                          ],
                        ),
                      ),
                      // XP earned
                      Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: AppSpacing.sm,
                          vertical: AppSpacing.xs,
                        ),
                        decoration: BoxDecoration(
                          color: context.status.warning.withValues(
                            alpha: isDark ? 0.22 : 0.16,
                          ),
                          borderRadius: BorderRadius.circular(AppRadius.md),
                          border: Border.all(
                            color: context.status.warning.withValues(
                              alpha: 0.4,
                            ),

                            width: 1.5,
                          ),
                        ),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            const AppGameIcon(
                              GameIcon.star,
                              size: 13,
                              fallbackColor: AppColors.warningDark,
                            ),
                            const SizedBox(width: AppSpacing.xs),
                            FxCount(
                              eventId: 'quests:xp:${provider.xpEarned}',
                              value: provider.xpEarned,
                              semanticLabel: '+${provider.xpEarned} XP',
                              builder: (_, xp) => Text(
                                '+$xp XP',
                                style: Theme.of(context).textTheme.bodySmall
                                    ?.copyWith(
                                      fontWeight: FontWeight.bold,
                                      color: isDark
                                          ? context.status.warning
                                          : AppColors.warningDark,
                                    ),
                              ),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: AppSpacing.lg),

                  // Progress bar
                  ClipRRect(
                    borderRadius: BorderRadius.circular(AppRadius.sm / 2),
                    child: FxProgress(
                      eventId: provider.progress,
                      value: provider.progress,
                      builder: (_, fill) => LinearProgressIndicator(
                        value: fill,
                        backgroundColor: isDark
                            ? AppColors.onGradient.withValues(alpha: 0.1)
                            : Theme.of(context).colorScheme.outlineVariant,

                        valueColor: AlwaysStoppedAnimation<Color>(
                          provider.allCompleted
                              ? context.status.success
                              : AppColors.purple,
                        ),
                        minHeight: AppSpacing.sm,
                      ),
                    ),
                  ),
                  const SizedBox(height: AppSpacing.lg),

                  // Mini challenge list
                  ...provider.challenges.take(3).map((challenge) {
                    return Padding(
                      key: ValueKey(challenge.id),
                      padding: const EdgeInsets.only(bottom: AppSpacing.sm),
                      child: _buildMiniChallenge(context, challenge, provider),
                    );
                  }),

                  // View all button
                  if (provider.challenges.length > 3)
                    Center(
                      child: TextButton(
                        onPressed: () =>
                            _showChallengesSheet(context, provider),
                        style: TextButton.styleFrom(
                          minimumSize: const Size(44, 44),
                        ),
                        child: Text(
                          'home.viewAllChallenges'.tr(
                            namedArgs: {
                              'count': '${provider.challenges.length}',
                            },
                          ),
                          style: TextStyle(
                            color: isDark
                                ? AppColors.purpleLight
                                : AppColors.purple,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ),
                    ),
                ],
              ),
            ),
          ),
        );
      },
    );
  }

  Widget _buildMiniChallenge(
    BuildContext context,
    DailyChallengeEntity challenge,
    DailyChallengesProvider provider,
  ) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final categoryColor = _getCategoryColor(challenge.category, isDark: isDark);
    final textMuted = AppColorRoles.textSecondary(isDark);
    return Row(
      children: [
        AppGameIcon(
          _getCategoryIcon(challenge.category),
          size: 18,
          fallbackColor: categoryColor,
        ),
        const SizedBox(width: AppSpacing.sm),
        Expanded(
          child: Text(
            challenge.title,
            style: Theme.of(context).textTheme.bodyMedium?.copyWith(
              decoration: challenge.isCompleted
                  ? TextDecoration.lineThrough
                  : null,
              color: challenge.isCompleted
                  ? textMuted
                  : AppColorRoles.textPrimary(isDark),
            ),
          ),
        ),
        FxPop(
          eventId: challenge.isCompleted ? 'quest:${challenge.id}:complete' : null,
          child: challenge.isCompleted
              ? AppGameIcon(
                  GameIcon.checkmark,
                  size: AppSpacing.lg + AppSpacing.xs,
                  fallbackColor: context.status.success,
                )
              : Text(
                  '${challenge.current}/${challenge.target}',
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                    color: textMuted,
                  ),
                ),
        ),
      ],
    );
  }

  void _showChallengesSheet(
    BuildContext context,
    DailyChallengesProvider provider,
  ) {
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (context) => DailyChallengesSheet(provider: provider),
    );
  }

  Color _getCategoryColor(String category, {bool isDark = false}) {
    switch (category) {
      case 'lesson':
        return AppColorRoles.primary(isDark);
      case 'vocabulary':
        return AppColors.purple;
      case 'streak':
        return AppColors.deepOrange;
      case 'xp':
        return isDark ? context.status.warning : AppColors.warningDark;
      case 'voice':
        return AppColors.purpleLight;
      case 'social':
        return AppColors.teal;
      default:
        return Theme.of(context).colorScheme.onSurfaceVariant;
    }
  }

  GameIcon _getCategoryIcon(String category) {
    switch (category) {
      case 'lesson':
        return GameIcon.lessonBoard;
      case 'vocabulary':
        return GameIcon.book;
      case 'streak':
        return GameIcon.streakFire;
      case 'xp':
        return GameIcon.bolt;
      case 'voice':
        return GameIcon.microphone;
      case 'social':
        return GameIcon.peoplePair;
      default:
        return GameIcon.star;
    }
  }
}

/// Full Daily Challenges Bottom Sheet
class DailyChallengesSheet extends StatefulWidget {
  final DailyChallengesProvider provider;

  const DailyChallengesSheet({super.key, required this.provider});

  @override
  State<DailyChallengesSheet> createState() => _DailyChallengesSheetState();
}

class _DailyChallengesSheetState extends State<DailyChallengesSheet> {
  static const _trophyPopStrength = .28;
  DailyChallengesProvider get provider => widget.provider;
  final Set<String> _claiming = {};
  final _previous = <String, ({bool completed, double progress})>{};
  final _lastCompleted = <String>{};
  final _completed = <String>{};
  final _claimed = <String>{};
  final _failures = <String, int>{};
  bool _milestone = false;
  int? _bonusAward;
  String? _day;
  String? _feedback;
  bool _feedbackIsError = false;

  @override
  void initState() {
    super.initState();
    _snapshot();
    provider.addListener(_refresh);
  }

  @override
  void didUpdateWidget(DailyChallengesSheet oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.provider == provider) return;
    oldWidget.provider.removeListener(_refresh);
    _snapshot(reset: true);
    provider.addListener(_refresh);
  }

  @override
  void dispose() {
    provider.removeListener(_refresh);
    super.dispose();
  }

  void _refresh() => setState(() => _snapshot());

  void _snapshot({bool reset = false}) {
    final day = provider.challengesResponse?.date;
    if (reset || day != _day) {
      _day = day;
      _previous.clear();
      _completed.clear();
      _lastCompleted.clear();
      _claimed.clear();
      _failures.clear();
      _feedback = null;
      _milestone = false;
      _bonusAward = null;
    }
    final ids = provider.challenges.map((c) => c.id).toSet();
    _previous.removeWhere((id, _) => !ids.contains(id));
    final finished = <String>[];
    for (final challenge in provider.challenges) {
      final id = challenge.id;
      if (_previous[id]?.completed == false &&
          challenge.isCompleted &&
          _completed.add(id)) {
        finished.add(id);
      }
      _previous[id] = (
        completed: challenge.isCompleted,
        progress: challenge.progress,
      );
    }
    if (!provider.allCompleted) {
      _milestone = false;
    } else if (finished.isNotEmpty) {
      _milestone = true;
      _lastCompleted.addAll(finished);
    }
  }


  void _showFeedback(String message, {required bool isError}) {
    if (!mounted) return;
    setState(() {
      _feedback = message;
      _feedbackIsError = isError;
    });
  }

  @override
  Widget build(BuildContext context) {
    return FxMilestoneScope(child: _buildSheet(context));
  }

  Widget _buildSheet(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final accent = AppColors.purple;
    final trophyEvent = _milestone ? 'quest:bonus:complete' : null;
    String bonusLabel(int xp) => 'home.bonusXpEarned'.tr(
      namedArgs: {'xp': '$xp'},
    );
    final bonusEvent = _bonusAward == null ? null : 'quest:bonus:claim';

    return Container(
      constraints: BoxConstraints(
        maxHeight: MediaQuery.sizeOf(context).height * 0.92,
      ),
      decoration: BoxDecoration(
        color: isDark ? AppColors.surfaceDark : theme.scaffoldBackgroundColor,
        borderRadius: const BorderRadius.vertical(
          top: Radius.circular(AppRadius.xl),
        ),
      ),
      padding: const EdgeInsets.all(AppSpacing.xl),
      child: SafeArea(
        top: false,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            // Handle bar
            Center(
              child: Container(
                width: 40,
                height: 4,
                decoration: BoxDecoration(
                  color: isDark
                      ? AppColors.onGradient.withValues(alpha: 0.2)
                      : Theme.of(context).colorScheme.outlineVariant,

                  borderRadius: BorderRadius.circular(2),
                ),
              ),
            ),
            const SizedBox(height: 20),

            // Header
            Row(
              children: [
                AppGameIcon(
                  GameIcon.star,
                  size: 28,
                  fallbackColor: isDark ? AppColors.purpleLight : accent,
                ),
                const SizedBox(width: AppSpacing.md),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        'home.dailyChallenges'.tr(),
                        style: theme.textTheme.headlineSmall?.copyWith(
                          fontWeight: FontWeight.bold,
                          color: AppColorRoles.textPrimary(isDark),
                        ),
                      ),
                      Text(
                        'home.completeBonusXp'.tr(
                          namedArgs: {'xp': '${provider.bonusXp}'},
                        ),
                        style: theme.textTheme.bodySmall?.copyWith(
                          color: isDark ? AppColors.purpleLight : accent,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      DayResetCountdown(
                        endsAt: provider.dayEndsAt,
                        style: theme.textTheme.bodySmall?.copyWith(
                          color: AppColorRoles.textSecondary(isDark),
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
            if (_feedback != null) ...[
              const SizedBox(height: AppSpacing.md),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.symmetric(
                  horizontal: AppSpacing.md,
                  vertical: 10,
                ),
                decoration: BoxDecoration(
                  color:
                      (_feedbackIsError
                              ? Theme.of(context).colorScheme.error
                              : context.status.success)
                          .withValues(alpha: 0.14),
                  borderRadius: BorderRadius.circular(AppRadius.md),
                ),
                child: Text(
                  _feedback!,
                  style: theme.textTheme.bodySmall?.copyWith(
                    fontWeight: FontWeight.w600,
                    color: AppColorRoles.textPrimary(isDark),
                  ),
                ),
              ),
            ],
            const SizedBox(height: 20),

            // Progress
            Row(
              children: [
                Expanded(
                  child: ClipRRect(
                    borderRadius: BorderRadius.circular(AppRadius.sm),
                    child: LinearProgressIndicator(
                      value: provider.progress,
                      backgroundColor: isDark
                          ? AppColors.onGradient.withValues(alpha: 0.1)
                          : Theme.of(context).colorScheme.outlineVariant,

                      valueColor: AlwaysStoppedAnimation<Color>(
                        provider.allCompleted ? context.status.success : accent,
                      ),
                      minHeight: 12,
                    ),
                  ),
                ),
                const SizedBox(width: AppSpacing.md),
                Text(
                  '${provider.completedCount}/${provider.totalChallenges}',
                  style: theme.textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.bold,
                    color: AppColorRoles.textPrimary(isDark),
                  ),
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.xl),

            // Challenges list
            Flexible(
              child: ListView.separated(
                shrinkWrap: true,
                findChildIndexCallback: (key) {
                  final index = provider.challenges.indexWhere(
                    (c) => ValueKey(c.id) == key,
                  );
                  return index < 0 ? null : index * 2;
                },
                itemCount: provider.challenges.length,
                separatorBuilder: (_, _) =>
                    const SizedBox(height: AppSpacing.md),
                itemBuilder: (context, index) {
                  final challenge = provider.challenges[index];
                  return _ChallengeCard(
                    key: ValueKey(challenge.id),
                    progress: _previous[challenge.id]!.progress,
                    completed: _completed.contains(challenge.id),
                    last: _lastCompleted.contains(challenge.id),
                    claimed: _claimed.contains(challenge.id),
                    failure: _failures[challenge.id],
                    challenge: challenge,
                    onClaim: () => _claimReward(context, challenge.id),
                    isClaimed: provider.isRewardClaimed(challenge.id),
                  );
                },
              ),
            ),

            // Bonus section (if all completed)
            if (provider.allCompleted) ...[
              const SizedBox(height: AppSpacing.lg),
              Container(
                padding: const EdgeInsets.all(AppSpacing.lg),
                decoration: BoxDecoration(
                  gradient: LinearGradient(
                    colors: isDark
                        ? [
                            context.status.warning.withValues(alpha: 0.3),

                            AppColors.orange.withValues(alpha: 0.3),
                          ]
                        : AppColors.warmGradient
                              .map((c) => c.withValues(alpha: 0.22))
                              .toList(),
                  ),
                  borderRadius: BorderRadius.circular(AppRadius.lg),
                  border: Border.all(
                    color: AppColors.orange.withValues(alpha: 0.35),
                    width: 2,
                  ),
                ),
                child: Row(
                  children: [
                    FxBurst(
                      eventId: trophyEvent,
                      animateInitial: true,
                      kind: FxKind.milestone,
                      priority: FxMilestonePriority.questBonus,
                      child: FxPop(
                        eventId: trophyEvent,
                        animateInitial: true,
                        strength: _trophyPopStrength,
                        child: AppGameIcon(
                          GameIcon.trophy,
                          size: AppSpacing.xxl + AppSpacing.xs,
                          fallbackColor: isDark
                              ? context.status.warning
                              : AppColors.warningDark,
                        ),
                      ),
                    ),
                    const SizedBox(width: AppSpacing.md),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'home.allChallengesComplete'.tr(),
                            style: theme.textTheme.titleMedium?.copyWith(
                              fontWeight: FontWeight.bold,
                              color: AppColorRoles.textPrimary(isDark),
                            ),
                          ),
                          FxBurst(
                            eventId: bonusEvent,
                            child: FxCount(
                              eventId: bonusEvent,
                              value: _bonusAward ?? 0,
                              semanticLabel: bonusLabel(_bonusAward ?? provider.bonusXp),
                              builder: (_, xp) => Text(
                                bonusLabel(_bonusAward == null ? provider.bonusXp : xp),
                                style: TextStyle(
                                  color: isDark
                                      ? context.status.warning
                                      : AppColors.deepOrange,
                                  fontWeight: FontWeight.w600,
                                ),
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                    if (provider.bonusClaimed)
                      const AppGameIcon(
                        GameIcon.checkmark,
                        size: 32,
                        fallbackColor: AppColors.greenSuccessBright,
                      )
                    else
                      _ClaimButton(
                        failure: _failures['daily_bonus'],
                        onPressed: provider.isLoading
                            ? null
                            : () => _claimBonus(context),
                      ),
                  ],
                ),
              ),
            ],

            const SizedBox(height: AppSpacing.lg),
          ],
        ),
      ),
    );
  }

  Future<void> _claimBonus(BuildContext context) => _claim(
    context,
    'daily_bonus',
    provider.bonusXp,
    provider.claimBonus,
  );

  Future<void> _claimReward(BuildContext context, String id) => _claim(
    context,
    id,
    provider.challenges.firstWhere((c) => c.id == id).xpReward,
    () => provider.claimReward(id),
  );

  Future<void> _claim(
    BuildContext context,
    String id,
    int xp,
    Future<bool> Function() submit,
  ) async {
    if (!_claiming.add(id)) return;
    final level = context.read<LevelProvider>();
    final source = provider;
    final day = _day;
    final bool success;
    try {
      success = await submit();
    } finally {
      _claiming.remove(id);
    }
    if (success) {
      // Closing the sheet must not drop the confirmed header update.
      level.updateLevel(level.totalXp + xp);
      level.fetchLevelFull();
    }
    if (!mounted || source != provider || day != _day) return;
    if (success) {
      if (id == 'daily_bonus') {
        _bonusAward = xp;
      } else {
        _claimed.add(id);
      }
      _showFeedback('home.rewardClaimed'.tr(), isError: false);
    } else {
      _failures.update(id, (n) => n + 1, ifAbsent: () => 1);
      _showFeedback(
        provider.errorMessage ?? 'common.error'.tr(),
        isError: true,
      );
      provider.loadChallenges();
    }
  }
}

/// Individual Challenge Card
class _ChallengeCard extends StatelessWidget {
  final DailyChallengeEntity challenge;
  final VoidCallback onClaim;
  final bool isClaimed;

  final double progress;
  final bool completed, last, claimed;
  final int? failure;

  const _ChallengeCard({
    super.key,
    required this.progress,
    required this.completed,
    required this.last,
    required this.claimed,
    required this.failure,
    required this.challenge,
    required this.onClaim,
    required this.isClaimed,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final categoryColor = _getCategoryColor(challenge.category, isDark: isDark);
    final textMuted = AppColorRoles.textSecondary(isDark);

    final completion = completed ? 'quest:${challenge.id}:complete' : null;
    final claim = claimed ? 'quest:${challenge.id}:claim' : null;
    final completedBg = isDark
        ? context.status.success.withValues(alpha: 0.12)
        : AppColors.greenSuccessBg;
    final defaultBg = Theme.of(context).colorScheme.surface;

    return Container(
      padding: const EdgeInsets.all(AppSpacing.lg),
      decoration: BoxDecoration(
        color: challenge.isCompleted ? completedBg : defaultBg,
        borderRadius: BorderRadius.circular(AppRadius.xl),
        boxShadow: isDark
            ? const []
            : [
                BoxShadow(
                  color: Colors.black.withValues(alpha: 0.06),
                  blurRadius: 16,
                  offset: const Offset(0, 4),
                ),
              ],
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Icon
          FxBurst(
            eventId: last ? null : completion,
            child: FxPop(
              eventId: completion,
              child: Container(
                width: AppSpacing.xl * 2,
                height: AppSpacing.xl * 2,
                decoration: BoxDecoration(
                  color: categoryColor.withValues(alpha: isDark ? 0.25 : 0.16),
                  borderRadius: BorderRadius.circular(AppRadius.lg),
                ),
                child: Center(
                  child: AppGameIcon(
                    _getCategoryIcon(challenge.category),
                    size: AppSpacing.xl + AppBorderWidth.regular,
                    fallbackColor: categoryColor,
                  ),
                ),
              ),
            ),
          ),
          const SizedBox(width: AppSpacing.md),

          // Content
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  _title(),
                  style: theme.textTheme.titleSmall?.copyWith(
                    fontWeight: FontWeight.bold,
                    color: AppColorRoles.textPrimary(isDark),
                    decoration: challenge.isCompleted
                        ? TextDecoration.lineThrough
                        : null,
                  ),
                ),
                const SizedBox(height: AppSpacing.xs),
                Text(
                  _description(),
                  style: theme.textTheme.bodySmall?.copyWith(color: textMuted),
                ),
                const SizedBox(height: AppSpacing.sm),
                // Progress bar
                Row(
                  children: [
                    Expanded(
                      child: ClipRRect(
                        borderRadius: BorderRadius.circular(AppRadius.sm / 2),
                        child: FxProgress(
                          eventId: progress,
                          value: progress,
                          builder: (_, fill) => LinearProgressIndicator(
                            value: fill,
                            backgroundColor: isDark
                                ? AppColors.onGradient.withValues(alpha: 0.1)
                                : Theme.of(context).colorScheme.outlineVariant
                                      .withValues(alpha: 0.6),

                            valueColor: AlwaysStoppedAnimation<Color>(
                              challenge.isCompleted
                                  ? context.status.success
                                  : categoryColor,
                            ),
                            minHeight: AppSpacing.sm * .75,
                          ),
                        ),
                      ),
                    ),
                    const SizedBox(width: AppSpacing.sm),
                    Text(
                      '${challenge.current}/${challenge.target}',
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: textMuted,
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
          const SizedBox(width: AppSpacing.md),

          // Reward/Status
          Column(
            children: [
              Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: AppSpacing.sm,
                  vertical: AppSpacing.xs,
                ),
                decoration: BoxDecoration(
                  color: context.status.warning.withValues(
                    alpha: isDark ? 0.22 : 0.16,
                  ),
                  borderRadius: BorderRadius.circular(AppRadius.sm),
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    AppGameIcon(
                      GameIcon.star,
                      size: 12,
                      fallbackColor: isDark
                          ? context.status.warning
                          : AppColors.warningDark,
                    ),
                    const SizedBox(width: 2),
                    Text(
                      '${challenge.xpReward}',
                      style: Theme.of(context).textTheme.bodySmall?.copyWith(
                        fontWeight: FontWeight.bold,
                        color: isDark
                            ? context.status.warning
                            : AppColors.warningDark,
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: AppSpacing.sm),
              if (challenge.isCompleted)
                FxBurst(
                  eventId: claim,
                  child: Stack(
                    children: [
                      Offstage(
                        offstage: !isClaimed,
                        child: FxPop.checkmark(eventId: claim),
                      ),
                      if (!isClaimed)
                        _ClaimButton(failure: failure, onPressed: onClaim),
                    ],
                  ),
                ),
            ],
          ),
        ],
      ),
    );
  }

  String _title() {
    final key = 'home.challengeTexts.${challenge.id}.title';
    final text = key.tr();
    return text == key ? challenge.title : text;
  }

  String _description() {
    final key = 'home.challengeTexts.${challenge.id}.description';
    final text = key.tr(namedArgs: {'target': '${challenge.target}'});
    return text == key ? challenge.description : text;
  }

  Color _getCategoryColor(String category, {bool isDark = false}) {
    switch (category) {
      case 'time':
        return AppColors.teal;
      case 'content':
        return AppColors.purpleLight;
      case 'lesson':
        return AppColorRoles.primary(isDark);
      case 'vocabulary':
        return AppColors.purple;
      case 'streak':
        return AppColors.deepOrange;
      case 'xp':
        return isDark ? AppColors.warning : AppColors.warningDark;
      case 'voice':
        return AppColors.purpleLight;
      case 'social':
        return AppColors.teal;
      default:
        return AppColors.grey500;
    }
  }

  GameIcon _getCategoryIcon(String category) {
    switch (category) {
      case 'time':
        return GameIcon.clock;
      case 'content':
        return switch (challenge.id) {
          'watch_youtube' => GameIcon.video,
          'listen_podcast' => GameIcon.headphones,
          'read_news' => GameIcon.newspaper,
          _ => GameIcon.book,
        };
      case 'lesson':
        return GameIcon.lessonBoard;
      case 'vocabulary':
        return GameIcon.book;
      case 'streak':
        return GameIcon.streakFire;
      case 'xp':
        return GameIcon.bolt;
      case 'voice':
        return GameIcon.microphone;
      case 'social':
        return GameIcon.peoplePair;
      default:
        return GameIcon.star;
    }
  }
}

class _ClaimButton extends StatelessWidget {
  const _ClaimButton({required this.failure, required this.onPressed});

  final int? failure;
  final VoidCallback? onPressed;

  @override
  Widget build(BuildContext context) {
    const extent = AppSpacing.xxl + AppSpacing.md;
    return FxNudge(
      eventId: failure,
      child: FilledButton(
        onPressed: onPressed,
        style: FilledButton.styleFrom(
          minimumSize: const Size.square(extent),
          backgroundColor: context.status.success,
          foregroundColor: context.status.onSuccess,
          padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md),
          textStyle: Theme.of(context).textTheme.labelSmall?.copyWith(
            fontWeight: FontWeight.w700,
          ),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(AppRadius.md),
          ),
        ),
        child: Text('home.claimReward'.tr()),
      ),
    );
  }
}
