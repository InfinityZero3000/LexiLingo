import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/level/domain/entities/level_history_entry.dart';
import 'package:lexilingo_app/features/level/presentation/providers/proficiency_provider.dart';

/// The learner's CEFR path as one row of chips, the latest change in one line.
///
/// A level changes only when the learner passes a level test, so the path is
/// short. The server records a row only on a change, so the first chip is
/// derived: the level held before the earliest change, or the current level
/// when nothing has changed yet.
class LevelHistoryTimeline extends StatefulWidget {
  const LevelHistoryTimeline({super.key});

  @override
  State<LevelHistoryTimeline> createState() => _LevelHistoryTimelineState();
}

class _LevelHistoryTimelineState extends State<LevelHistoryTimeline> {
  static const _maxSteps = 6;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) context.read<ProficiencyProvider>().loadHistory();
    });
  }

  Future<void> _takeTest() async {
    final promoted = await Navigator.pushNamed(context, '/level-exam');
    if (!mounted) return;
    // A pass already ran LevelSync; a fail still changed the cooldown.
    if (promoted != true) {
      await context.read<ProficiencyProvider>().refreshAfterLevelChange();
    }
  }

  @override
  Widget build(BuildContext context) {
    final provider = context.watch<ProficiencyProvider>();
    final theme = Theme.of(context);

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(AppSpacing.lg),
      decoration: BoxDecoration(
        color: theme.colorScheme.surface,
        borderRadius: BorderRadius.circular(AppRadius.xl),
        boxShadow: AppShadows.card(theme),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'profile.levelJourney'.tr(),
            style: theme.textTheme.titleMedium?.copyWith(
              fontWeight: FontWeight.bold,
            ),
          ),
          const SizedBox(height: 12),
          _body(context, provider),
        ],
      ),
    );
  }

  Widget _body(BuildContext context, ProficiencyProvider provider) {
    final theme = Theme.of(context);

    if (provider.historyFailed && !provider.historyLoaded) {
      return Row(
        children: [
          Expanded(
            child: Text(
              'profile.levelJourneyFailed'.tr(),
              style: TextStyle(color: theme.colorScheme.error),
            ),
          ),
          TextButton(
            onPressed: () => provider.loadHistory(force: true),
            child: Text('common.retry'.tr()),
          ),
        ],
      );
    }
    if (!provider.historyLoaded) {
      return const Center(
        child: SizedBox.square(
          dimension: 24,
          child: CircularProgressIndicator(strokeWidth: 2),
        ),
      );
    }

    final history = provider.history;
    final steps = _steps(history, provider.assessedLevel);
    final shown = steps.length > _maxSteps
        ? steps.sublist(steps.length - _maxSteps)
        : steps;
    final next = provider.nextLevel;
    // The exam starts above the certified level, not the working one.
    final certified = _cefrOrder.indexOf(provider.certifiedLevel.toUpperCase());
    final target =
        next != null && certified >= 0 && certified < _cefrOrder.length - 1
        ? _cefrOrder[certified + 1]
        : null;

    final journey = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Semantics(
          label: steps.map((s) => s.level).join(' → '),
          excludeSemantics: true,
          child: Wrap(
            spacing: 6,
            runSpacing: 8,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              if (steps.length > shown.length)
                Text('…', style: theme.textTheme.titleMedium),
              for (var i = 0; i < shown.length; i++) ...[
                if (i > 0 || steps.length > shown.length)
                  Icon(
                    Icons.chevron_right_rounded,
                    size: 18,
                    color: theme.colorScheme.outline,
                  ),
                _StepChip(step: shown[i], current: i == shown.length - 1),
              ],
            ],
          ),
        ),
        const SizedBox(height: 10),
        _LastChange(
          text: _lastChange(history, steps, provider.assessedLevel),
          icon: _lastIcon(history, steps),
          color: _lastColor(theme.colorScheme, history, steps),
        ),
        const SizedBox(height: 10),
        if (!provider.levelVerified) ...[
          Text(
            'profile.levelUnverifiedValue'.tr(
              namedArgs: {
                'level': provider.assessedLevel,
                'certified': provider.certifiedLevel,
              },
            ),
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
          const SizedBox(height: 10),
        ],
      ],
    );
    final action = target != null
        ? FilledButton.icon(
            key: ValueKey('level-exam-$target'),
            onPressed: _takeTest,
            icon: const Icon(Icons.assignment_turned_in_outlined, size: 18),
            label: Text(
              'profile.levelTestReady'.tr(namedArgs: {'level': target}),
            ),
          )
        : Text(
            'profile.levelTestRule'.tr(),
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          );
    return LayoutBuilder(
      builder: (context, bounds) {
        if (bounds.maxWidth >=
            680 * MediaQuery.textScalerOf(context).scale(1)) {
          return Row(
            spacing: 20,
            children: [
              Expanded(flex: 2, child: journey),
              Flexible(
                child: Align(alignment: Alignment.centerRight, child: action),
              ),
            ],
          );
        }
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [journey, action],
        );
      },
    );
  }

  static List<_Step> _steps(List<LevelHistoryEntry> history, String assessed) {
    final steps = <_Step>[
      _Step(history.isEmpty ? assessed : history.first.previousLevel, false),
    ];
    for (final entry in history) {
      if (entry.newLevel == steps.last.level) continue;
      steps.add(
        _Step(
          entry.newLevel,
          !_isUp(steps.last.level, entry.newLevel, entry.isPromotion),
          chosen: entry.isSelfSet,
        ),
      );
    }
    return steps;
  }

  /// Direction between two chips; the entry's own flag only breaks a tie when
  /// a level is not a CEFR code.
  static bool _isUp(String from, String to, bool fallback) {
    final a = _cefrOrder.indexOf(from.toUpperCase());
    final b = _cefrOrder.indexOf(to.toUpperCase());
    return a < 0 || b < 0 ? fallback : b > a;
  }

  static const _cefrOrder = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2'];

  static bool _lastIsUp(List<LevelHistoryEntry> history, List<_Step> steps) {
    final last = history.last;
    final from = steps.length >= 2 ? steps[steps.length - 2].level : null;
    return from == null
        ? last.isPromotion
        : _isUp(from, steps.last.level, last.isPromotion);
  }

  static IconData _lastIcon(
    List<LevelHistoryEntry> history,
    List<_Step> steps,
  ) {
    if (history.isEmpty) return Icons.flag_rounded;
    final last = history.last;
    if (last.isSelfSet) return Icons.person_rounded;
    if (last.isInitial) return Icons.flag_rounded;
    return _lastIsUp(history, steps)
        ? Icons.trending_up_rounded
        : Icons.trending_down_rounded;
  }

  static Color _lastColor(
    ColorScheme scheme,
    List<LevelHistoryEntry> history,
    List<_Step> steps,
  ) {
    if (history.isEmpty) return scheme.onSurfaceVariant;
    final last = history.last;
    if (last.isSelfSet || last.isInitial) return scheme.onSurfaceVariant;
    return _lastIsUp(history, steps) ? scheme.primary : scheme.error;
  }

  static String _lastChange(
    List<LevelHistoryEntry> history,
    List<_Step> steps,
    String assessed,
  ) {
    if (history.isEmpty) {
      return 'profile.levelStart'.tr(namedArgs: {'level': assessed});
    }
    final entry = history.last;
    // "Moved from X" names the chip before the current one, not the server's
    // previous_level, which is the certified level and can differ from it.
    final from = steps.length >= 2
        ? steps[steps.length - 2].level
        : entry.previousLevel;
    final text = entry.isSelfSet
        ? 'profile.levelSelfSet'.tr(namedArgs: {'level': entry.newLevel})
        : entry.isInitial
        ? 'profile.levelPlaced'.tr(namedArgs: {'level': entry.newLevel})
        : (_lastIsUp(history, steps)
                  ? 'profile.levelPromoted'
                  : 'profile.levelDemoted')
              .tr(namedArgs: {'from': from});
    return '$text · ${DateFormat.yMMMd().format(entry.triggeredAt)}';
  }
}

class _Step {
  const _Step(this.level, this.down, {this.chosen = false});

  final String level;
  final bool down;

  /// Picked by the learner rather than reached through a test.
  final bool chosen;
}

class _StepChip extends StatelessWidget {
  const _StepChip({required this.step, required this.current});

  final _Step step;
  final bool current;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final tone = step.chosen
        ? scheme.outline
        : step.down
        ? scheme.error
        : scheme.primary;
    final onTone = step.chosen
        ? scheme.surface
        : step.down
        ? scheme.onError
        : scheme.onPrimary;

    return Container(
      constraints: const BoxConstraints(minWidth: 44),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
      decoration: BoxDecoration(
        color: current ? tone : tone.withValues(alpha: 0.1),
        borderRadius: BorderRadius.circular(AppRadius.pill),
        border: Border.all(color: current ? tone : tone.withValues(alpha: 0.5)),
      ),
      child: Text(
        step.level,
        textAlign: TextAlign.center,
        style: Theme.of(context).textTheme.labelLarge?.copyWith(
          color: current ? onTone : tone,
          fontWeight: current ? FontWeight.w800 : FontWeight.w600,
        ),
      ),
    );
  }
}

class _LastChange extends StatelessWidget {
  const _LastChange({
    required this.text,
    required this.icon,
    required this.color,
  });

  final String text;
  final IconData icon;
  final Color color;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(icon, size: 18, color: color),
        const SizedBox(width: 8),
        Expanded(
          child: Text(
            text,
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
        ),
      ],
    );
  }
}
