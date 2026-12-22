import 'dart:async';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:lexilingo_app/core/widgets/skeleton_loading.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/features/achievements/presentation/widgets/achievement_widgets.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/gem_counter.dart';
import 'package:lexilingo_app/features/level/data/datasources/level_rewards_data_source.dart';

/// Numeric-level journey opened from the Home XP pill.
class LevelRewardsSheet extends StatefulWidget {
  const LevelRewardsSheet({super.key, this.dataSource});
  final LevelRewardsDataSource? dataSource;

  static Future<void> show(
    BuildContext context, {
    LevelRewardsDataSource? dataSource,
  }) {
    return showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      showDragHandle: true,
      backgroundColor: Theme.of(context).colorScheme.surfaceContainer,
      constraints: const BoxConstraints(maxWidth: 560),
      builder: (_) => LevelRewardsSheet(dataSource: dataSource),
    );
  }

  @override
  State<LevelRewardsSheet> createState() => _LevelRewardsSheetState();
}

class _LevelRewardsSheetState extends State<LevelRewardsSheet> {
  late final _source =
      widget.dataSource ?? LevelRewardsDataSource(sl<ApiClient>());
  final _scrollController = ScrollController();
  late final GamificationProvider _gamification;
  late final int _sessionEpoch;
  bool get _sameSession => _gamification.sessionEpoch == _sessionEpoch;
  LevelRewardsOverview? _overview;
  bool _failed = false;
  bool _loadingBadges = false;
  bool _badgeOnly = false;
  int? _claiming;
  int? _claimError;
  String? _feedback;

  @override
  void initState() {
    super.initState();
    _gamification = context.read<GamificationProvider>();
    _sessionEpoch = _gamification.sessionEpoch;
    unawaited(_load());
  }

  @override
  void dispose() {
    _scrollController.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    if (!_sameSession) return;
    setState(() => _failed = false);
    try {
      final overview = await _source.fetch();
      if (!mounted || !_sameSession) return;
      setState(() => _overview = overview);
      if (overview.badges == null) unawaited(_loadLegacyBadges());
    } catch (_) {
      if (mounted && _sameSession) setState(() => _failed = true);
    }
  }

  Future<void> _loadLegacyBadges() async {
    if (_loadingBadges || !_sameSession) return;
    setState(() => _loadingBadges = true);
    try {
      final badges = await _source.fetchLegacyBadges();
      if (mounted && _sameSession) {
        // Merge into the latest snapshot, not the pre-claim snapshot.
        setState(() => _overview = _overview!.withBadges(badges));
      }
    } catch (_) {
      // Badge loading must never block gem claims on an older server.
    } finally {
      if (mounted && _sameSession) setState(() => _loadingBadges = false);
    }
  }

  Future<void> _claim(LevelReward reward) async {
    if (!_sameSession ||
        _claiming != null ||
        reward.status != LevelRewardStatus.claimable) {
      return;
    }
    setState(() {
      _claiming = reward.level;
      _claimError = null;
      _feedback = null;
    });
    try {
      final paid = await _source.claim(reward.level);
      if (!_sameSession) return;
      // Confirm the reward immediately; wallet reload may be slow or fail.
      if (mounted) {
        setState(() {
          _overview = _overview!.withClaimed(reward.level);
          _feedback = paid > 0
              ? 'levelRewards.claimed'.tr(
                  namedArgs: {'gems': _number(context, paid)},
                )
              : 'levelRewards.alreadyClaimed'.tr();
        });
      } else if (paid > 0) {
        AppNotifier.success(
          'levelRewards.claimed'.tr(namedArgs: {'gems': '$paid'}),
        );
      }
      unawaited(_gamification.loadWallet());
    } catch (_) {
      if (mounted && _sameSession) {
        setState(() => _claimError = reward.level);
      }
    } finally {
      if (mounted && _sameSession) setState(() => _claiming = null);
    }
  }

  @override
  Widget build(BuildContext context) {
    // Listen only to account changes, not ordinary wallet refreshes. A modal
    // can outlive the Home route during sign-out/account switching.
    final epoch = context.select<GamificationProvider, int>(
      (provider) => provider.sessionEpoch,
    );
    if (epoch != _sessionEpoch || !_sameSession) {
      final route = ModalRoute.of(context);
      WidgetsBinding.instance.addPostFrameCallback((_) {
        // Never pop a newer route opened on top of the stale modal.
        if (mounted && route?.isCurrent == true) Navigator.of(context).pop();
      });
      return const SizedBox.shrink();
    }
    final overview = _overview;
    final theme = Theme.of(context);
    return SizedBox(
      height:
          MediaQuery.sizeOf(context).height *
          (_compactSheet(context) ? 0.90 : 0.84),
      child: SafeArea(
        top: false,
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(
                AppSpacing.lg,
                0,
                AppSpacing.sm,
                AppSpacing.sm,
              ),
              child: Row(
                children: [
                  Expanded(
                    child: Text(
                      'levelRewards.title'.tr(),
                      style: theme.textTheme.headlineSmall?.copyWith(
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                  ),
                  IconButton(
                    tooltip: MaterialLocalizations.of(
                      context,
                    ).closeButtonTooltip,
                    icon: const Icon(Icons.close_rounded),
                    onPressed: () => Navigator.of(context).pop(),
                  ),
                ],
              ),
            ),
            if (overview?.badges?.isNotEmpty ?? false)
              Padding(
                padding: const EdgeInsets.fromLTRB(
                  AppSpacing.lg,
                  0,
                  AppSpacing.lg,
                  AppSpacing.md,
                ),
                child: SizedBox(
                  width: double.infinity,
                  child: SegmentedButton<bool>(
                    segments: [
                      ButtonSegment(
                        value: false,
                        label: Text(
                          'levelRewards.allMilestones'.tr(),
                          textAlign: TextAlign.center,
                        ),
                      ),
                      ButtonSegment(
                        value: true,
                        icon:
                            _compactSheet(context) ||
                                MediaQuery.textScalerOf(context).scale(14) > 18
                            ? null
                            : const Icon(
                                Icons.workspace_premium_rounded,
                                size: 18,
                              ),
                        label: Text(
                          'levelRewards.badgesOnly'.tr(),
                          textAlign: TextAlign.center,
                        ),
                      ),
                    ],
                    style: SegmentedButton.styleFrom(
                      selectedBackgroundColor: theme.colorScheme.primary
                          .withValues(alpha: 0.14),
                      selectedForegroundColor: theme.colorScheme.onSurface,
                      padding: const EdgeInsets.symmetric(
                        horizontal: AppSpacing.sm,
                        vertical: AppSpacing.sm,
                      ),
                    ),
                    selected: {_badgeOnly},
                    showSelectedIcon: false,
                    onSelectionChanged: (selection) {
                      if (_scrollController.hasClients) {
                        _scrollController.jumpTo(0);
                      }
                      setState(() => _badgeOnly = selection.single);
                    },
                  ),
                ),
              ),
            if (_feedback != null)
              Padding(
                padding: const EdgeInsets.fromLTRB(
                  AppSpacing.lg,
                  0,
                  AppSpacing.lg,
                  AppSpacing.sm,
                ),
                child: Semantics(
                  liveRegion: true,
                  child: Container(
                    padding: const EdgeInsets.all(AppSpacing.md),
                    decoration: BoxDecoration(
                      color: context.status.successContainer,
                      borderRadius: AppRadius.mdAll,
                    ),
                    child: Row(
                      children: [
                        Icon(
                          Icons.check_circle_rounded,
                          color: context.status.onSuccessContainer,
                          size: 20,
                        ),
                        const SizedBox(width: AppSpacing.sm),
                        Expanded(
                          child: Text(
                            _feedback!,
                            style: TextStyle(
                              color: context.status.onSuccessContainer,
                              fontWeight: FontWeight.w600,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            Expanded(
              child: overview != null
                  ? _content(context, overview)
                  : _failed
                  ? _error(context)
                  : const Center(child: AppLoader()),
            ),
          ],
        ),
      ),
    );
  }

  Widget _error(BuildContext context) => Center(
    child: Padding(
      padding: const EdgeInsets.all(AppSpacing.xl),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(
            Icons.cloud_off_rounded,
            size: 44,
            color: Theme.of(context).colorScheme.onSurfaceVariant,
          ),
          const SizedBox(height: AppSpacing.md),
          Text('levelRewards.loadError'.tr(), textAlign: TextAlign.center),
          const SizedBox(height: AppSpacing.md),
          FilledButton(
            onPressed: _load,
            child: Text('levelRewards.retry'.tr()),
          ),
        ],
      ),
    ),
  );

  Widget _content(BuildContext context, LevelRewardsOverview overview) {
    final milestones = overview.milestones
        .where((m) => !_badgeOnly || m.badges.isNotEmpty)
        .toList();
    final ready = milestones.where((m) => m.isClaimable).toList();
    final upcoming = milestones
        .where((m) => !m.isClaimable && !m.isComplete)
        .toList();
    final completed = milestones.where((m) => m.isComplete).toList();
    final gems = ready.fold(0, (total, m) => total + m.reward!.gems);
    final nextBadge = overview.nextBadge;
    final sectionGap = _compactSheet(context) ? AppSpacing.lg : AppSpacing.xl;

    return ListView(
      key: const PageStorageKey('level-reward-journey'),
      controller: _scrollController,
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.lg,
        0,
        AppSpacing.lg,
        AppSpacing.xl,
      ),
      children: [
        _LevelHero(overview: overview),
        if (nextBadge != null) ...[
          SizedBox(
            height: _compactSheet(context) ? AppSpacing.sm : AppSpacing.md,
          ),
          _NextBadge(badge: nextBadge, totalXp: overview.totalXp),
        ] else if (overview.badges == null) ...[
          const SizedBox(height: AppSpacing.sm),
          if (_loadingBadges)
            SkeletonPanel(
              padding: EdgeInsets.all(
                _compactSheet(context) ? AppSpacing.sm : AppSpacing.md,
              ),
              child: SkeletonRow(
                leading: _compactSheet(context) ? 56 : 72,
                lines: 3,
              ),
            )
          else
            Row(
              children: [
                Expanded(child: Text('levelRewards.badgesUnavailable'.tr())),
                TextButton(
                  onPressed: _loadLegacyBadges,
                  child: Text('levelRewards.retry'.tr()),
                ),
              ],
            ),
        ],
        if (ready.isNotEmpty) ...[
          SizedBox(height: sectionGap),
          _SectionTitle(
            title: 'levelRewards.ready'.tr(),
            trailing: _GemAmount(gems: gems),
          ),
          const SizedBox(height: AppSpacing.sm),
          _group(ready, overview),
        ],
        if (upcoming.isNotEmpty) ...[
          SizedBox(height: sectionGap),
          _SectionTitle(title: 'levelRewards.upcoming'.tr()),
          const SizedBox(height: AppSpacing.sm),
          _group(upcoming, overview),
        ],
        if (completed.isNotEmpty) ...[
          SizedBox(height: sectionGap),
          _SectionTitle(
            title: 'levelRewards.completed'.tr(),
            trailing: Text(
              '${completed.length}/${milestones.length}',
              style: Theme.of(context).textTheme.labelLarge,
            ),
          ),
          const SizedBox(height: AppSpacing.sm),
          _group(completed.reversed.toList(), overview),
        ],
        if (milestones.isEmpty) ...[
          SizedBox(height: sectionGap),
          Text('levelRewards.empty'.tr(), textAlign: TextAlign.center),
        ],
      ],
    );
  }

  Widget _group(
    List<LevelMilestone> milestones,
    LevelRewardsOverview overview,
  ) {
    final colors = Theme.of(context).colorScheme;
    return DecoratedBox(
      decoration: BoxDecoration(
        color: colors.surface,
        border: Border.all(color: colors.outlineVariant),
        borderRadius: AppRadius.lgAll,
      ),
      child: Column(
        children: [
          for (var i = 0; i < milestones.length; i++) ...[
            if (i > 0)
              Divider(
                height: 1,
                indent: AppSpacing.md,
                endIndent: AppSpacing.md,
                color: colors.outlineVariant,
              ),
            _MilestoneRow(
              key: ValueKey('milestone-${milestones[i].level}'),
              milestone: milestones[i],
              totalXp: overview.totalXp,
              currentLevel: overview.numericLevel,
              busy: _claiming == milestones[i].level,
              claimEnabled: _claiming == null,
              claimError: _claimError == milestones[i].level,
              onClaim: _claim,
            ),
          ],
        ],
      ),
    );
  }
}

bool _compactSheet(BuildContext context) {
  final size = MediaQuery.sizeOf(context);
  return size.width <= 340 || size.height <= 640;
}

String _number(BuildContext context, int value) =>
    NumberFormat.decimalPattern(context.locale.toString()).format(value);
String _level(int level) => 'profile.level'.tr(namedArgs: {'level': '$level'});
String _badgeName(LevelRewardBadge badge) =>
    badge.achievement.name == 'Level ${badge.level}'
    ? 'levelRewards.badgeAtLevel'.tr(namedArgs: {'level': '${badge.level}'})
    : badge.achievement.name;

class _LevelHero extends StatelessWidget {
  const _LevelHero({required this.overview});
  final LevelRewardsOverview overview;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final compact = _compactSheet(context);
    return Container(
      padding: EdgeInsets.all(compact ? AppSpacing.md : AppSpacing.lg),
      decoration: BoxDecoration(
        color: AppColors.primaryDark,
        borderRadius: AppRadius.xlAll,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                width: compact ? 48 : 62,
                height: compact ? 48 : 62,
                decoration: BoxDecoration(
                  color: Colors.white.withValues(alpha: 0.12),
                  borderRadius: AppRadius.lgAll,
                  border: Border.all(
                    color: Colors.white.withValues(alpha: 0.35),
                  ),
                ),
                child: Center(
                  child: FittedBox(
                    fit: BoxFit.scaleDown,
                    child: Padding(
                      padding: const EdgeInsets.all(AppSpacing.sm),
                      child: Text(
                        '${overview.numericLevel}',
                        style: text.headlineMedium?.copyWith(
                          color: Colors.white,
                          fontWeight: FontWeight.w900,
                        ),
                      ),
                    ),
                  ),
                ),
              ),
              SizedBox(width: compact ? AppSpacing.sm : AppSpacing.md),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'levelRewards.currentLevel'.tr(),
                      style: text.labelMedium?.copyWith(color: Colors.white),
                    ),
                    Text(
                      'levelRewards.totalXp'.tr(
                        namedArgs: {'xp': _number(context, overview.totalXp)},
                      ),
                      style: (compact ? text.titleMedium : text.titleLarge)
                          ?.copyWith(
                            color: Colors.white,
                            fontWeight: FontWeight.w800,
                          ),
                    ),
                  ],
                ),
              ),
            ],
          ),
          SizedBox(height: compact ? AppSpacing.md : AppSpacing.lg),
          SizedBox(
            width: double.infinity,
            child: Wrap(
              alignment: WrapAlignment.spaceBetween,
              spacing: AppSpacing.md,
              runSpacing: AppSpacing.xs,
              children: [
                Text(
                  'levelRewards.nextLevel'.tr(
                    namedArgs: {'level': '${overview.numericLevel + 1}'},
                  ),
                  style: text.labelLarge?.copyWith(
                    color: Colors.white,
                    fontWeight: FontWeight.w700,
                  ),
                ),
                Text(
                  '${_number(context, overview.xpInLevel)} / ${_number(context, overview.xpForNextLevel)} XP',
                  style: text.labelMedium?.copyWith(color: Colors.white),
                ),
              ],
            ),
          ),
          const SizedBox(height: AppSpacing.sm),
          ClipRRect(
            borderRadius: AppRadius.pillAll,
            child: LinearProgressIndicator(
              value: overview.progress,
              minHeight: 10,
              color: AppColors.accentYellow,
              backgroundColor: Colors.white.withValues(alpha: 0.23),
              semanticsLabel: 'levelRewards.currentLevel'.tr(),
            ),
          ),
          const SizedBox(height: AppSpacing.sm),
          Text(
            'levelRewards.xpToNext'.tr(
              namedArgs: {'xp': _number(context, overview.remainingXp)},
            ),
            style: text.bodySmall?.copyWith(color: Colors.white),
          ),
        ],
      ),
    );
  }
}

class _NextBadge extends StatelessWidget {
  const _NextBadge({required this.badge, required this.totalXp});
  final LevelRewardBadge badge;
  final int totalXp;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final compact = _compactSheet(context);
    final remaining = (badge.xpRequired - totalXp).clamp(0, badge.xpRequired);
    return Container(
      padding: EdgeInsets.all(compact ? AppSpacing.sm : AppSpacing.md),
      decoration: BoxDecoration(
        color: colors.surface,
        borderRadius: AppRadius.lgAll,
        border: Border.all(color: colors.outlineVariant),
      ),
      child: Row(
        children: [
          _BadgePreview(badge: badge, size: compact ? 56 : 72),
          SizedBox(width: compact ? AppSpacing.sm : AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'levelRewards.nextBadge'.tr(),
                  style: theme.textTheme.labelMedium?.copyWith(
                    color: colors.primary,
                    fontWeight: FontWeight.w700,
                  ),
                ),
                const SizedBox(height: AppSpacing.xs),
                Text(
                  _badgeName(badge),
                  style: theme.textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w800,
                  ),
                ),
                Text(
                  'levelRewards.badgeRemaining'.tr(
                    namedArgs: {
                      'level': '${badge.level}',
                      'xp': _number(context, remaining),
                    },
                  ),
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: colors.onSurfaceVariant,
                  ),
                ),
              ],
            ),
          ),
          Icon(
            Icons.lock_outline_rounded,
            color: colors.onSurfaceVariant,
            size: 20,
          ),
        ],
      ),
    );
  }
}

class _BadgePreview extends StatelessWidget {
  const _BadgePreview({required this.badge, required this.size});
  final LevelRewardBadge badge;
  final double size;

  @override
  Widget build(BuildContext context) {
    // Artwork preview remains full-color; ownership is shown separately.
    return ExcludeSemantics(
      child: AchievementBadge(
        achievement: badge.achievement,
        isUnlocked: true,
        size: size,
      ),
    );
  }
}

class _SectionTitle extends StatelessWidget {
  const _SectionTitle({required this.title, this.trailing});
  final String title;
  final Widget? trailing;

  @override
  Widget build(BuildContext context) => Row(
    children: [
      Expanded(
        child: Semantics(
          header: true,
          child: Text(
            title,
            style: Theme.of(
              context,
            ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w800),
          ),
        ),
      ),
      if (trailing != null) ...[
        const SizedBox(width: AppSpacing.sm),
        Flexible(
          child: Align(alignment: Alignment.centerRight, child: trailing!),
        ),
      ],
    ],
  );
}

class _GemAmount extends StatelessWidget {
  const _GemAmount({required this.gems});
  final int gems;

  @override
  Widget build(BuildContext context) {
    final label = 'levelRewards.gems'.tr(
      namedArgs: {'gems': _number(context, gems)},
    );
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        const GemIcon(size: 20, withShadow: false),
        const SizedBox(width: AppSpacing.xs),
        Flexible(
          child: Text(
            '+$label',
            style: Theme.of(
              context,
            ).textTheme.labelLarge?.copyWith(fontWeight: FontWeight.w700),
          ),
        ),
      ],
    );
  }
}

class _MilestoneRow extends StatelessWidget {
  const _MilestoneRow({
    super.key,
    required this.milestone,
    required this.totalXp,
    required this.currentLevel,
    required this.busy,
    required this.claimEnabled,
    required this.claimError,
    required this.onClaim,
  });
  final LevelMilestone milestone;
  final int totalXp;
  final int currentLevel;
  final bool busy;
  final bool claimEnabled;
  final bool claimError;
  final ValueChanged<LevelReward> onClaim;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final color = theme.colorScheme;
    final reward = milestone.reward;
    final remaining = (milestone.xpRequired - totalXp).clamp(
      0,
      milestone.xpRequired,
    );
    final accent = milestone.isClaimable
        ? color.primary
        : milestone.isComplete
        ? context.status.success
        : color.onSurfaceVariant;

    final claimable = reward?.status == LevelRewardStatus.claimable;
    final label = 'levelRewards.claim'.tr();
    return Padding(
      padding: const EdgeInsets.all(AppSpacing.md),
      child: LayoutBuilder(
        builder: (context, constraints) {
          // Long translations and large accessibility text must not starve the
          // milestone details of horizontal space.
          double buttonWidth = 64;
          if (claimable) {
            final painter = TextPainter(
              text: TextSpan(text: label, style: theme.textTheme.labelLarge),
              textDirection: Directionality.of(context),
              textScaler: MediaQuery.textScalerOf(context),
              maxLines: 1,
            )..layout();
            buttonWidth = (painter.width + AppSpacing.lg * 2)
                .clamp(
                  64.0,
                  constraints.maxWidth < 64 ? 64.0 : constraints.maxWidth,
                )
                .toDouble();
            painter.dispose();
          }
          final stackedAction =
              claimable &&
              constraints.maxWidth -
                      46 -
                      AppSpacing.md -
                      AppSpacing.xs -
                      buttonWidth <
                  MediaQuery.textScalerOf(context).scale(106);
          final claimButton = claimable
              ? FilledButton(
                  key: ValueKey('claim-${reward!.level}'),
                  style: FilledButton.styleFrom(
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppSpacing.lg,
                    ),
                    minimumSize: Size(buttonWidth, 48),
                  ),
                  onPressed: claimEnabled && !busy
                      ? () => onClaim(reward)
                      : null,
                  child: busy
                      ? const SizedBox.square(dimension: 18, child: AppLoader())
                      : Text(label),
                )
              : null;
          return Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Container(
                    width: 46,
                    height: 46,
                    decoration: BoxDecoration(
                      color: accent.withValues(alpha: 0.1),
                      borderRadius: AppRadius.mdAll,
                    ),
                    child: Center(
                      child: milestone.isComplete
                          ? Icon(Icons.check_rounded, color: accent)
                          : FittedBox(
                              fit: BoxFit.scaleDown,
                              child: Text(
                                '${milestone.level}',
                                style: theme.textTheme.titleMedium?.copyWith(
                                  color: accent,
                                  fontWeight: FontWeight.w800,
                                ),
                              ),
                            ),
                    ),
                  ),
                  const SizedBox(width: AppSpacing.md),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          _level(milestone.level),
                          style: theme.textTheme.titleSmall?.copyWith(
                            fontWeight: FontWeight.w800,
                          ),
                        ),
                        Text(
                          'levelRewards.xpRequired'.tr(
                            namedArgs: {
                              'xp': _number(context, milestone.xpRequired),
                            },
                          ),
                          style: theme.textTheme.bodySmall?.copyWith(
                            color: color.onSurfaceVariant,
                          ),
                        ),
                        if (reward != null) ...[
                          const SizedBox(height: AppSpacing.xs),
                          _GemAmount(gems: reward.gems),
                        ],
                      ],
                    ),
                  ),
                  if (claimable && !stackedAction) ...[
                    const SizedBox(width: AppSpacing.xs),
                    claimButton!,
                  ] else if (!claimable)
                    Icon(
                      milestone.isComplete
                          ? Icons.check_circle_rounded
                          : milestone.level > currentLevel
                          ? Icons.lock_outline_rounded
                          : Icons.schedule_rounded,
                      color: accent,
                      size: 20,
                    ),
                ],
              ),
              if (stackedAction) ...[
                const SizedBox(height: AppSpacing.sm),
                Align(
                  alignment: AlignmentDirectional.centerEnd,
                  child: claimButton!,
                ),
              ],
              if (reward != null &&
                  reward.status != LevelRewardStatus.claimable) ...[
                const SizedBox(height: AppSpacing.xs),
                _StateLabel(
                  icon: reward.status == LevelRewardStatus.claimed
                      ? Icons.check_circle_rounded
                      : Icons.lock_outline_rounded,
                  text: reward.status == LevelRewardStatus.claimed
                      ? 'levelRewards.received'.tr()
                      : remaining > 0
                      ? 'levelRewards.xpRemaining'.tr(
                          namedArgs: {'xp': _number(context, remaining)},
                        )
                      : 'levelRewards.locked'.tr(),
                  color: reward.status == LevelRewardStatus.claimed
                      ? context.status.success
                      : color.onSurfaceVariant,
                ),
              ],
              if (reward == null && remaining > 0) ...[
                const SizedBox(height: AppSpacing.xs),
                Text(
                  'levelRewards.xpRemaining'.tr(
                    namedArgs: {'xp': _number(context, remaining)},
                  ),
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: color.onSurfaceVariant,
                  ),
                ),
              ],
              if (claimError) ...[
                const SizedBox(height: AppSpacing.xs),
                Semantics(
                  liveRegion: true,
                  child: Text(
                    'levelRewards.claimFailed'.tr(),
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: color.error,
                    ),
                  ),
                ),
              ],
              for (final badge in milestone.badges) ...[
                const SizedBox(height: AppSpacing.sm),
                _BadgeRow(badge: badge, currentLevel: currentLevel),
              ],
            ],
          );
        },
      ),
    );
  }
}

class _BadgeRow extends StatelessWidget {
  const _BadgeRow({required this.badge, required this.currentLevel});
  final LevelRewardBadge badge;
  final int currentLevel;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final color = theme.colorScheme;
    final pending = !badge.isUnlocked && badge.level <= currentLevel;
    return Container(
      padding: const EdgeInsets.all(AppSpacing.sm),
      decoration: BoxDecoration(
        color: color.surfaceContainerHighest.withValues(alpha: 0.45),
        borderRadius: AppRadius.mdAll,
      ),
      child: Row(
        children: [
          _BadgePreview(badge: badge, size: 48),
          const SizedBox(width: AppSpacing.sm),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  _badgeName(badge),
                  style: theme.textTheme.labelLarge?.copyWith(
                    fontWeight: FontWeight.w800,
                  ),
                ),
                Text(
                  badge.achievement.rarityDisplayName,
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: color.onSurfaceVariant,
                  ),
                ),
                if (badge.achievement.xpReward > 0 ||
                    badge.achievement.gemsReward > 0)
                  Text(
                    'levelRewards.badgeBonus'.tr(
                      namedArgs: {
                        'xp': _number(context, badge.achievement.xpReward),
                        'gems': _number(context, badge.achievement.gemsReward),
                      },
                    ),
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: color.onSurfaceVariant,
                    ),
                  ),
                const SizedBox(height: AppSpacing.xs),
                _StateLabel(
                  icon: badge.isUnlocked
                      ? Icons.check_circle_rounded
                      : pending
                      ? Icons.schedule_rounded
                      : Icons.lock_outline_rounded,
                  text:
                      (badge.isUnlocked
                              ? 'levelRewards.badgeUnlocked'
                              : pending
                              ? 'levelRewards.badgePending'
                              : 'levelRewards.badgeAutomatic')
                          .tr(),
                  color: badge.isUnlocked
                      ? context.status.success
                      : color.onSurfaceVariant,
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _StateLabel extends StatelessWidget {
  const _StateLabel({
    required this.icon,
    required this.text,
    required this.color,
  });
  final IconData icon;
  final String text;
  final Color color;

  @override
  Widget build(BuildContext context) => Row(
    mainAxisSize: MainAxisSize.min,
    children: [
      Icon(icon, size: 16, color: color),
      const SizedBox(width: AppSpacing.xs),
      Flexible(
        child: Text(
          text,
          style: Theme.of(context).textTheme.labelMedium?.copyWith(
            color: color,
            fontWeight: FontWeight.w600,
          ),
        ),
      ),
    ],
  );
}
