import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/l10n/locale_keys.g.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/games/presentation/theme/game_palette.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/games/domain/entities/game_entities.dart';
import 'package:lexilingo_app/features/games/presentation/providers/games_provider.dart';
import 'package:lexilingo_app/features/games/presentation/screens/game_screen_factory.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/answer_feedback.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/level_up_dialog.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/streak_provider.dart';
import 'package:lexilingo_app/features/progress/presentation/widgets/streak_milestone_overlay.dart';
import 'package:provider/provider.dart';

/// Shows the result after completing any game session.
///
/// Displays star rating, animated XP count-up, streak multiplier,
/// and triggers level-up dialog if the player levelled up.
class GameResultScreen extends StatefulWidget {
  final GameResult result;
  final String? unitId;
  final XPAwardResult? xpResult;
  final VoidCallback? onPlayAgain;
  final WidgetBuilder? reviewBuilder;

  const GameResultScreen({
    super.key,
    required this.result,
    this.unitId,
    this.xpResult,
    this.onPlayAgain,
    this.reviewBuilder,
  });

  @override
  State<GameResultScreen> createState() => _GameResultScreenState();
}

class _GameResultScreenState extends State<GameResultScreen> {
  final _milestones = GlobalKey<FxMilestoneScopeState>();
  Future<void>? _dialog;
  late final String _eventId;
  XPAwardResult? _xpResult;
  bool _isRetrying = false;

  @override
  void initState() {
    super.initState();
    final type = widget.result.gameType;
    final sessionId = context.read<GamesProvider?>()?.sessionIdFor(type);
    final attempt = sessionId?.isNotEmpty == true ? sessionId : type.name;
    _eventId = '$attempt:complete';
    _xpResult = widget.xpResult;
    if (_xpResult != null) _syncStreak();
  }

  void _syncStreak() {
    // Sync streak state — backend already updated it via the game scoring route,
    // but Flutter's StreakProvider needs a refresh to reflect the new value in the UI.
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      if (!mounted) return;
      final streakProvider = context.read<StreakProvider>();
      await streakProvider.updateStreak();
      if (!mounted) return;
      if (streakProvider.milestoneJustReached) {
        if (_dialog != null) await _dialog;
        if (!mounted || ModalRoute.isCurrentOf(context) == false) return;
        _dialog = StreakMilestoneOverlay.show(
          context,
          scope: _milestones.currentState,
          streakDays: streakProvider.currentStreak,
          onDismiss: streakProvider.clearMilestone,
        );
      }
    });
  }

  Future<void> _showLevelUp() async {
    final award = _xpResult;
    if (award != null && award.leveledUp) {
      if (_dialog != null) await _dialog;
      if (!mounted || ModalRoute.isCurrentOf(context) == false) return;
      _dialog = LevelUpDialog.show(
        context,
        newLevel: award.newLevel,
        xpAwarded: award.xpAwarded,
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final result = widget.result;
    final xpResult = _xpResult;
    final reviewBuilder = widget.reviewBuilder;
    final stars = _buildStarRow(result.stars);
    final summary = Column(
      children: [
        const SizedBox(height: AppSpacing.xl),
        _buildScoreCard(result),
        const SizedBox(height: AppSpacing.lg + AppSpacing.xs),
        _buildXpCard(xpResult),
      ],
    );

    return Scaffold(
      appBar: AppBar(
        automaticallyImplyLeading: false,
        title: Text(
          'games.resultTitle'.tr(
            namedArgs: {'game': result.gameType.displayName},
          ),
          style: TextStyle(color: Theme.of(context).colorScheme.onSurface),
        ),
        backgroundColor: Theme.of(context).colorScheme.surface,
        elevation: 0,
      ),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(AppSpacing.xl),
        child: ContentWidth(
          maxWidth: ContentWidth.reading,
          child: Column(
            children: [
              const SizedBox(height: AppSpacing.sm),
              if (xpResult == null) ...[
                stars,
                summary,
              ] else
                FxMilestoneScope(
                  key: _milestones,
                  child: FxCelebrationStage(
                    eventId: _eventId,
                    priority: FxMilestonePriority.session,
                    animateInitial: true,
                    hero: stars,
                    body: summary,
                    onComplete: _showLevelUp,
                  ),
                ),
              if (widget.unitId != null && xpResult != null) ...[
                const SizedBox(height: AppSpacing.md),
                Semantics(
                  liveRegion: true,
                  child: Text(
                    xpResult.bonusGemsAwarded > 0
                        ? 'unitRewards.bonusEarned'.tr(
                            namedArgs: {
                              'count': '${xpResult.bonusGemsAwarded}',
                            },
                          )
                        : 'unitRewards.noBonus'.tr(),
                    textAlign: TextAlign.center,
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                ),
              ],
              if (xpResult != null && xpResult.streakMultiplier > 1.0) ...[
                const SizedBox(height: AppSpacing.md),
                _buildMultiplierBadge(
                  xpResult.streakMultiplier,
                  icon: Icons.local_fire_department_rounded,
                  labelKey: 'gameResult.streakBonusLabel',
                ),
              ],
              if (xpResult != null && xpResult.itemMultiplier > 1.0) ...[
                const SizedBox(height: AppSpacing.sm),
                _buildMultiplierBadge(
                  xpResult.itemMultiplier,
                  icon: Icons.bolt_rounded,
                  labelKey: 'gameResult.boostBonusLabel',
                ),
              ],
              const SizedBox(height: AppSpacing.xxl),
              _buildButtons(context),
            ],
          ),
        ),
      ),
      bottomNavigationBar: reviewBuilder == null
          ? null
          : ContentWidth(
              maxWidth: ContentWidth.reading,
              child: GameNextBar(
                label: 'wordScramble.reviewButton'.tr(),
                onPressed: () => Navigator.push<void>(
                  context,
                  MaterialPageRoute(builder: reviewBuilder),
                ),
              ),
            ),
    );
  }

  Widget _buildStarRow(int stars) {
    return Row(
      mainAxisAlignment: MainAxisAlignment.center,
      children: List.generate(3, (i) {
        final filled = i < stars;
        return Padding(
          padding: const EdgeInsets.symmetric(horizontal: AppSpacing.sm),
          child: Icon(
            filled ? Icons.star_rounded : Icons.star_outline_rounded,
            color: filled
                ? AppColors.accentYellow
                : Theme.of(context).colorScheme.outline,
            size: filled ? 52 : 44,
          ),
        );
      }),
    );
  }

  Widget _buildScoreCard(GameResult result) {
    return Container(
      width: double.infinity,
      padding: EdgeInsets.all(20),
      decoration: BoxDecoration(
        color: Theme.of(context).colorScheme.surface,
        borderRadius: BorderRadius.circular(AppRadius.lg),
        boxShadow: [
          BoxShadow(
            color: Theme.of(context).colorScheme.shadow.withValues(alpha: 0.06),
            blurRadius: 8,
            offset: const Offset(0, 2),
          ),
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(result.gameType.icon, size: 32, color: AppColors.primary),
          const SizedBox(height: AppSpacing.sm),
          _statRow(
            'gameResult.accuracyLabel'.tr(),
            '${result.accuracy.toStringAsFixed(0)}%',
            color: result.accuracy >= 90
                ? AppColors.greenSuccess
                : result.accuracy >= 60
                ? AppColors.primary
                : AppColors.errorBright,
          ),
          _statRow(
            'gameResult.correctLabel'.tr(),
            '${result.correctAnswers}/${result.totalQuestions}',
          ),
          _statRow(
            'gameResult.scoreLabel'.tr(),
            '${_xpResult?.gameScore ?? result.score}',
          ),
          _statRow(
            'gameResult.durationLabel'.tr(),
            '${result.durationSeconds}s',
          ),
          _statRow('gameResult.levelLabel'.tr(), result.cefrLevel),
        ],
      ),
    );
  }

  Widget _statRow(String label, String value, {Color? color}) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: AppSpacing.xs),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Text(
            label,
            style: Theme.of(context).textTheme.bodyMedium?.copyWith(
              color: Theme.of(context).colorScheme.onSurfaceVariant,
            ),
          ),
          Text(
            value,
            style: Theme.of(context).textTheme.bodyMedium?.copyWith(
              fontWeight: FontWeight.bold,
              color: color ?? Theme.of(context).colorScheme.onSurface,
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildXpCard(XPAwardResult? xpResult) {
    if (xpResult == null) {
      return Container(
        width: double.infinity,
        padding: const EdgeInsets.all(20),
        decoration: BoxDecoration(
          color: Theme.of(context).colorScheme.errorContainer,
          borderRadius: BorderRadius.circular(AppRadius.lg),
        ),
        child: Column(
          children: [
            Icon(
              Icons.cloud_off_rounded,
              color: Theme.of(context).colorScheme.onErrorContainer,
              size: 32,
            ),
            const SizedBox(height: AppSpacing.sm),
            Text(
              'gameResult.xpNotAwarded'.tr(),
              textAlign: TextAlign.center,
              style: TextStyle(
                color: Theme.of(context).colorScheme.onErrorContainer,
                fontWeight: FontWeight.bold,
              ),
            ),
            const SizedBox(height: AppSpacing.md),
            FilledButton.tonalIcon(
              onPressed: _isRetrying ? null : _retryAward,
              icon: _isRetrying
                  ? const SizedBox.square(
                      dimension: 16,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Icon(Icons.refresh_rounded),
              label: Text('gameResult.retryXp'.tr()),
            ),
          ],
        ),
      );
    }

    final String? xpNote;
    if (xpResult.isPracticeRound) {
      xpNote = LocaleKeys.gameResult_practiceRoundNote.tr();
    } else if (xpResult.xpReducedByRepeats > 0) {
      xpNote = LocaleKeys.gameResult_repeatXpNote.tr(
        namedArgs: {'xp': xpResult.xpReducedByRepeats.toString()},
      );
    } else {
      xpNote = null;
    }
    final mutedStyle = Theme.of(context).textTheme.bodySmall?.copyWith(
      color: AppColors.textInverted.withValues(alpha: 0.7),
    );

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(20),
      decoration: BoxDecoration(
        gradient: const LinearGradient(
          colors: GamePalette.skyGradient,
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        borderRadius: BorderRadius.circular(AppRadius.lg),
      ),
      child: Column(
        children: [
          Text('gameResult.xpEarnedLabel'.tr(), style: mutedStyle),
          const SizedBox(height: AppSpacing.sm),
          FxCount(
            value: xpResult.xpAwarded,
            eventId: _eventId,
            session: true,
            animateInitial: true,
            semanticLabel: '+${xpResult.xpAwarded} XP',
            builder: (_, value) => Text(
              '+$value',
              style: Theme.of(context).textTheme.displaySmall?.copyWith(
                color: AppColors.surfaceLight,
                fontWeight: FontWeight.bold,
              ),
            ),
          ),
          if (xpNote != null) ...[
            const SizedBox(height: AppSpacing.xs),
            Text(xpNote, textAlign: TextAlign.center, style: mutedStyle),
          ],
          const SizedBox(height: AppSpacing.sm),
          _xpStatRow('gameResult.totalXpLabel'.tr(), '${xpResult.newTotalXp}'),
          _xpStatRow(
            'gameResult.dailyXpLabel'.tr(),
            '${xpResult.dailyXpToday}',
          ),
          _xpStatRow(
            'gameResult.streakLabel'.tr(),
            'profile.daysCount'.tr(
              namedArgs: {'count': '${xpResult.streakDays}'},
            ),
          ),
        ],
      ),
    );
  }

  Future<void> _retryAward() async {
    setState(() => _isRetrying = true);
    final result = await context.read<GamesProvider>().retryLastCompletion();
    if (!mounted) return;
    setState(() {
      _isRetrying = false;
      _xpResult = result;
    });
    if (result != null) _syncStreak();
  }

  Widget _xpStatRow(String label, String value) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Text(
            label,
            style: Theme.of(context).textTheme.bodySmall?.copyWith(
              color: AppColors.textInverted.withValues(alpha: 0.7),
            ),
          ),
          Text(
            value,
            style: Theme.of(context).textTheme.bodySmall?.copyWith(
              color: AppColors.surfaceLight,
              fontWeight: FontWeight.bold,
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildMultiplierBadge(
    double multiplier, {
    required IconData icon,
    required String labelKey,
  }) {
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.lg,
        vertical: AppSpacing.sm,
      ),
      decoration: BoxDecoration(
        color: context.status.warningContainer,
        borderRadius: BorderRadius.circular(AppRadius.md),
        border: Border.all(
          color: context.status.warning.withValues(alpha: 0.5),
        ),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, color: context.status.warning, size: 16),
          const SizedBox(width: AppSpacing.sm),
          Flexible(
            child: Text(
              labelKey.tr(
                namedArgs: {'multiplier': multiplier.toStringAsFixed(1)},
              ),
              style: Theme.of(context).textTheme.bodySmall?.copyWith(
                color: context.status.warning,
                fontWeight: FontWeight.bold,
              ),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildButtons(BuildContext context) {
    return Column(
      children: [
        SizedBox(
          width: double.infinity,
          child: FilledButton(
            onPressed: () {
              final onPlayAgain = widget.onPlayAgain;
              if (onPlayAgain != null) {
                Navigator.pop(context);
                onPlayAgain();
                return;
              }
              Navigator.pushReplacement(
                context,
                MaterialPageRoute(
                  builder: (_) => gameScreenFor(
                    widget.result.gameType,
                    initialLevel: widget.result.cefrLevel,
                    unitId: widget.unitId,
                  ),
                ),
              );
            },
            style: FilledButton.styleFrom(
              minimumSize: const Size(kMinTapTarget, kMinTapTarget),
              backgroundColor: AppColors.primary,
              foregroundColor: AppColors.textInverted,
              padding: const EdgeInsets.symmetric(vertical: 15),
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(AppRadius.md),
              ),
            ),
            child: Text(
              'gameResult.playAgainButton'.tr(),
              style: Theme.of(
                context,
              ).textTheme.bodyLarge?.copyWith(fontWeight: FontWeight.bold),
            ),
          ),
        ),
        const SizedBox(height: AppSpacing.md),
        SizedBox(
          width: double.infinity,
          child: OutlinedButton(
            onPressed: () {
              if (widget.unitId != null) {
                Navigator.pop(context);
                return;
              }
              // Pop back to hub
              Navigator.popUntil(
                context,
                (route) => route.isFirst || route.settings.name == '/games',
              );
            },
            style: OutlinedButton.styleFrom(
              minimumSize: const Size(kMinTapTarget, kMinTapTarget),
              padding: const EdgeInsets.symmetric(vertical: 15),
              side: const BorderSide(color: AppColors.primary),
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(AppRadius.md),
              ),
            ),
            child: Text(
              (widget.unitId != null
                      ? 'unitRewards.back'
                      : 'gameResult.backToGamesButton')
                  .tr(),
              style: Theme.of(context).textTheme.bodyLarge?.copyWith(
                fontWeight: FontWeight.bold,
                color: AppColors.primary,
              ),
            ),
          ),
        ),
      ],
    );
  }
}
