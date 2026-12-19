import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/level/data/datasources/level_rewards_data_source.dart';
import 'package:lexilingo_app/features/level/domain/services/level_calculator.dart';
import 'package:lexilingo_app/features/level/presentation/providers/level_provider.dart';

/// Opened from the XP pill on Home: where the learner is on the level track
/// and the gems waiting at each milestone.
class LevelRewardsSheet extends StatefulWidget {
  const LevelRewardsSheet({super.key, this.dataSource});

  final LevelRewardsDataSource? dataSource;

  static Future<void> show(BuildContext context) {
    return showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      showDragHandle: true,
      builder: (_) => const LevelRewardsSheet(),
    );
  }

  @override
  State<LevelRewardsSheet> createState() => _LevelRewardsSheetState();
}

class _LevelRewardsSheetState extends State<LevelRewardsSheet> {
  late final LevelRewardsDataSource _source =
      widget.dataSource ?? LevelRewardsDataSource(sl<ApiClient>());
  LevelRewardsOverview? _overview;
  bool _failed = false;
  int? _claiming;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() => _failed = false);
    try {
      final overview = await _source.fetch();
      if (mounted) setState(() => _overview = overview);
    } catch (_) {
      if (mounted) setState(() => _failed = true);
    }
  }

  Future<void> _claim(LevelReward reward) async {
    if (_claiming != null) return;
    final messenger = ScaffoldMessenger.of(context);
    final gamification = context.read<GamificationProvider>();
    setState(() => _claiming = reward.level);
    try {
      final paid = await _source.claim(reward.level);
      await gamification.loadWallet();
      if (!mounted) return;
      setState(() {
        _overview = LevelRewardsOverview(
          numericLevel: _overview!.numericLevel,
          totalXp: _overview!.totalXp,
          rewards: [
            for (final r in _overview!.rewards)
              r.level == reward.level
                  ? r.copyWith(status: LevelRewardStatus.claimed)
                  : r,
          ],
        );
      });
      if (paid > 0) {
        messenger.showSnackBar(
          SnackBar(
            content: Text(
              'levelRewards.claimed'.tr(namedArgs: {'gems': '$paid'}),
            ),
          ),
        );
      }
    } catch (_) {
      messenger.showSnackBar(
        SnackBar(content: Text('levelRewards.claimFailed'.tr())),
      );
    } finally {
      if (mounted) setState(() => _claiming = null);
    }
  }

  @override
  Widget build(BuildContext context) {
    final overview = _overview;
    return ConstrainedBox(
      constraints: BoxConstraints(
        maxHeight: MediaQuery.sizeOf(context).height * 0.85,
      ),
      child: overview != null
          ? _content(context, overview)
          : _failed
          ? _error(context)
          : const SizedBox(
              height: 240,
              child: Center(child: CircularProgressIndicator()),
            ),
    );
  }

  Widget _error(BuildContext context) {
    return SizedBox(
      height: 240,
      child: Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text('levelRewards.loadError'.tr()),
            const SizedBox(height: AppSpacing.md),
            FilledButton(
              onPressed: _load,
              child: Text('levelRewards.retry'.tr()),
            ),
          ],
        ),
      ),
    );
  }

  Widget _content(BuildContext context, LevelRewardsOverview overview) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final accent = AppColorRoles.primary(isDark);
    final level = context.select<LevelProvider, int>((p) => p.displayLevel);
    final xpIn = context.select<LevelProvider, int>((p) => p.displayXpInLevel);
    final xpFor = context.select<LevelProvider, int>(
      (p) => p.displayXpForNextLevel,
    );
    final progress = xpFor <= 0 ? 0.0 : (xpIn / xpFor).clamp(0.0, 1.0);
    return ListView(
      shrinkWrap: true,
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.lg,
        0,
        AppSpacing.lg,
        AppSpacing.xl,
      ),
      children: [
        Text(
          'levelRewards.title'.tr(),
          style: theme.textTheme.titleLarge?.copyWith(
            fontWeight: FontWeight.w800,
          ),
        ),
        const SizedBox(height: AppSpacing.xs),
        Text(
          'levelRewards.subtitle'.tr(
            namedArgs: {
              'level': '$level',
              'nextLevel': '${level + 1}',
              'xp': LevelCalculator.formatXP(overview.totalXp),
            },
          ),
          style: theme.textTheme.bodyMedium?.copyWith(
            color: theme.colorScheme.onSurfaceVariant,
          ),
        ),
        const SizedBox(height: AppSpacing.md),
        ClipRRect(
          borderRadius: BorderRadius.circular(AppRadius.sm),
          child: LinearProgressIndicator(
            value: progress,
            minHeight: 10,
            color: accent,
            backgroundColor: accent.withValues(alpha: 0.18),
          ),
        ),
        const SizedBox(height: AppSpacing.xs),
        Text(
          'levelRewards.xpToNext'.tr(
            namedArgs: {'xp': '${(xpFor - xpIn).clamp(0, xpFor)}'},
          ),
          style: theme.textTheme.bodySmall?.copyWith(
            color: theme.colorScheme.onSurfaceVariant,
          ),
        ),
        const SizedBox(height: AppSpacing.lg),
        for (final reward in overview.rewards) _row(context, reward, accent),
      ],
    );
  }

  Widget _row(BuildContext context, LevelReward reward, Color accent) {
    final theme = Theme.of(context);
    final locked = reward.status == LevelRewardStatus.locked;
    final claimed = reward.status == LevelRewardStatus.claimed;
    final muted = theme.colorScheme.onSurfaceVariant;
    return ListTile(
      contentPadding: EdgeInsets.zero,
      minTileHeight: kMinTapTarget + AppSpacing.sm,
      leading: CircleAvatar(
        backgroundColor: (locked ? muted : accent).withValues(alpha: 0.15),
        foregroundColor: locked ? muted : accent,
        child: Text('${reward.level}'),
      ),
      title: Text(
        'profile.level'.tr(namedArgs: {'level': '${reward.level}'}),
        style: theme.textTheme.titleSmall?.copyWith(
          fontWeight: FontWeight.w700,
        ),
      ),
      subtitle: Text(
        '${'levelRewards.gems'.tr(namedArgs: {'gems': '${reward.gems}'})} · '
        '${'levelRewards.xpRequired'.tr(namedArgs: {'xp': LevelCalculator.formatXP(reward.xpRequired)})}',
      ),
      trailing: claimed
          ? Icon(Icons.check_circle_rounded, color: accent)
          : locked
          ? Icon(Icons.lock_outline_rounded, color: muted)
          : FilledButton(
              onPressed: _claiming == null ? () => _claim(reward) : null,
              child: _claiming == reward.level
                  ? const SizedBox.square(
                      dimension: 16,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : Text('levelRewards.claim'.tr()),
            ),
    );
  }
}
