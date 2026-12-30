import 'dart:async';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:lexilingo_app/core/widgets/confirm_dialog.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:lexilingo_app/features/level/presentation/level_sync.dart';
import 'package:lexilingo_app/features/level/presentation/providers/level_exam_provider.dart';
import 'package:lexilingo_app/features/level/presentation/widgets/test_answer_option.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

/// The CEFR promotion exam. Pops `true` when the certified level went up.
class LevelExamPage extends StatefulWidget {
  const LevelExamPage({super.key});

  @override
  State<LevelExamPage> createState() => _LevelExamPageState();
}

class _LevelExamPageState extends State<LevelExamPage> {
  Timer? _clock;
  bool _promoted = false;
  bool _autoSubmitted = false;
  static const _resubmitAfter = Duration(seconds: 15);
  DateTime? _submitAgainAt;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) context.read<LevelExamProvider>().loadEligibility();
    });
    // Repaints the time left; the deadline itself is the server's.
    _clock = Timer.periodic(const Duration(seconds: 1), (_) {
      if (!mounted) return;
      final exam = context.read<LevelExamProvider>();
      if (!exam.sitting) return;
      setState(() {});
      _submitWhenDue(exam);
    });
  }

  @override
  void dispose() {
    _clock?.cancel();
    super.dispose();
  }

  /// At time-up what is answered goes in; the server takes it for one more
  /// minute, so a failed send is tried again.
  void _submitWhenDue(LevelExamProvider exam) {
    if (!exam.submitDue || exam.loading) return;
    final now = DateTime.now();
    if (_submitAgainAt?.isAfter(now) ?? false) return;
    _submitAgainAt = now.add(_resubmitAfter);
    final first = !_autoSubmitted;
    _autoSubmitted = true;
    unawaited(_submit(exam, tellFailure: first));
  }

  Future<void> _leave() async {
    final leave = await showConfirm(
      context,
      title: 'levelExam.leaveTitle'.tr(),
      message: 'levelExam.leaveBody'.tr(),
      confirmLabel: 'levelExam.leave'.tr(),
      danger: true,
    );
    if (leave && mounted) Navigator.of(context).pop(_promoted);
  }

  Future<void> _submit(
    LevelExamProvider exam, {
    bool tellFailure = true,
  }) async {
    final promoted = await exam.submit();
    if (tellFailure && mounted && exam.result == null && exam.sitting) {
      AppNotifier.error('levelExam.submitError'.tr());
    }
    if (promoted && mounted) {
      _promoted = true;
      await LevelSync.afterLevelChange(context);
    }
  }

  @override
  Widget build(BuildContext context) {
    final exam = context.watch<LevelExamProvider>();
    final Widget body;
    if (exam.result != null) {
      body = _Result(
        result: exam.result!,
        onDone: () => Navigator.of(context).pop(_promoted),
      );
    } else if (exam.sitting) {
      body = _Sitting(exam: exam, onSubmit: () => _submit(exam));
    } else if (exam.loading && exam.gate.isEmpty) {
      body = const Center(child: AppLoader());
    } else if (exam.blockedReason != null) {
      body = _Gate(reason: exam.blockedReason!, gate: exam.gate);
    } else {
      body = _Intro(exam: exam);
    }
    return PopScope(
      canPop: !exam.sitting,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) unawaited(_leave());
      },
      child: Scaffold(
        appBar: AppBar(title: Text('levelExam.title'.tr())),
        body: SafeArea(
          child: ContentWidth(
            child: Padding(
              padding: const EdgeInsets.all(AppSpacing.lg),
              child: body,
            ),
          ),
        ),
      ),
    );
  }
}

String _localTime(Object? iso) {
  final at = DateTime.tryParse('$iso')?.toLocal();
  return at == null ? '' : DateFormat.yMMMd().add_Hm().format(at);
}

class _Gate extends StatelessWidget {
  const _Gate({required this.reason, required this.gate});

  final String reason;
  final Map<String, dynamic> gate;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final message = switch (reason) {
      'cooldown' => 'levelExam.gateCooldown'.tr(
        namedArgs: {'time': _localTime(gate['retry_at'])},
      ),
      'expired' => 'levelExam.gateExpired'.tr(
        namedArgs: {'time': _localTime(gate['retry_at'])},
      ),
      'no_questions' => 'levelExam.gateNoQuestions'.tr(),
      'pool_exhausted' => 'levelExam.gatePoolExhausted'.tr(
        namedArgs: {'time': _localTime(gate['retry_at'])},
      ),
      'max_level' => 'levelExam.gateMaxLevel'.tr(),
      _ => 'levelExam.gateError'.tr(),
    };
    return ListView(
      children: [
        Icon(
          reason == 'max_level'
              ? Icons.emoji_events_rounded
              : Icons.lock_clock_rounded,
          size: 48,
          color: theme.colorScheme.primary,
        ),
        const SizedBox(height: AppSpacing.lg),
        Text(
          message,
          style: theme.textTheme.titleMedium,
          textAlign: TextAlign.center,
        ),
      ],
    );
  }
}

class _Intro extends StatelessWidget {
  const _Intro({required this.exam});

  final LevelExamProvider exam;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final resuming = exam.gate['reason'] == 'in_progress';
    return ListView(
      children: [
        Text(
          'levelExam.introTitle'.tr(
            namedArgs: {'level': '${exam.gate['target_level'] ?? ''}'},
          ),
          style: theme.textTheme.titleLarge?.copyWith(
            fontWeight: FontWeight.bold,
          ),
        ),
        const SizedBox(height: AppSpacing.md),
        Text('levelExam.introBody'.tr(), style: theme.textTheme.bodyMedium),
        const SizedBox(height: AppSpacing.xl),
        FilledButton(
          style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(52)),
          onPressed: exam.loading ? null : exam.start,
          child: Text((resuming ? 'levelExam.resume' : 'levelExam.start').tr()),
        ),
      ],
    );
  }
}

class _Sitting extends StatelessWidget {
  const _Sitting({required this.exam, required this.onSubmit});

  final LevelExamProvider exam;
  final VoidCallback onSubmit;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final question = exam.current!;
    final last = exam.index == exam.questions.length - 1;
    final left = exam.expiresAt?.difference(DateTime.now());
    final timeLeft = left == null || left.isNegative
        ? '0:00'
        : '${left.inMinutes}:${(left.inSeconds % 60).toString().padLeft(2, '0')}';

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        // A Wrap, not a Row: a long locale or a large text size must wrap
        // the header instead of running it off the screen.
        Wrap(
          spacing: 12,
          runSpacing: 4,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Chip(
              label: Text(
                'levelExam.sectionLevel'.tr(
                  namedArgs: {'level': question.level},
                ),
              ),
            ),
            Text(
              'levelExam.questionOf'.tr(
                namedArgs: {
                  'current': '${exam.index + 1}',
                  'total': '${exam.questions.length}',
                },
              ),
              style: theme.textTheme.labelLarge,
            ),
            Text(
              'levelExam.timeLeft'.tr(namedArgs: {'time': timeLeft}),
              style: theme.textTheme.labelLarge?.copyWith(
                color: theme.colorScheme.primary,
              ),
            ),
          ],
        ),
        const SizedBox(height: AppSpacing.sm),
        LinearProgressIndicator(
          value: (exam.index + 1) / exam.questions.length,
        ),
        const SizedBox(height: AppSpacing.lg),
        Expanded(
          child: ListView(
            children: [
              Text(question.prompt, style: theme.textTheme.titleMedium),
              const SizedBox(height: AppSpacing.lg),
              for (final (i, option) in question.options.indexed)
                Padding(
                  padding: const EdgeInsets.only(bottom: 10),
                  child: TestAnswerOption(
                    index: i,
                    text: option,
                    selected: exam.answers[question.id] == option,
                    onTap: () => exam.answer(option),
                  ),
                ),
            ],
          ),
        ),
        Row(
          children: [
            Expanded(
              child: OutlinedButton(
                style: OutlinedButton.styleFrom(
                  minimumSize: const Size.fromHeight(48),
                ),
                onPressed: exam.index == 0
                    ? null
                    : () => exam.goTo(exam.index - 1),
                child: Text('levelExam.previous'.tr()),
              ),
            ),
            const SizedBox(width: AppSpacing.md),
            Expanded(
              child: FilledButton(
                style: FilledButton.styleFrom(
                  minimumSize: const Size.fromHeight(48),
                ),
                onPressed: exam.loading
                    ? null
                    : last
                    ? (exam.canSubmit ? onSubmit : null)
                    : () => exam.goTo(exam.index + 1),
                child: Text(
                  (last ? 'levelExam.submit' : 'levelExam.next').tr(),
                ),
              ),
            ),
          ],
        ),
      ],
    );
  }
}

class _Result extends StatelessWidget {
  const _Result({required this.result, required this.onDone});

  final Map<String, dynamic> result;
  final VoidCallback onDone;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final passed = result['passed'] == true;
    // Void: the first section could not be graded (questions removed mid-sitting), so
    // the sitting counts for nothing and starts no cooldown.
    final isVoid = result['void'] == true;
    // Excused by support: like void, it does not count toward the wait.
    final excused = result['status'] == 'excused';
    final sections = (result['sections'] as List? ?? const []).cast<Map>();
    return ListView(
      children: [
        Icon(
          passed ? Icons.verified_rounded : Icons.refresh_rounded,
          size: 56,
          color: passed ? theme.colorScheme.primary : theme.colorScheme.outline,
        ),
        const SizedBox(height: AppSpacing.md),
        Text(
          passed
              ? 'levelExam.passedTitle'.tr(
                  namedArgs: {'level': '${result['result_level']}'},
                )
              : (isVoid || excused
                        ? 'levelExam.voidTitle'
                        : 'levelExam.failedTitle')
                    .tr(),
          style: theme.textTheme.titleLarge?.copyWith(
            fontWeight: FontWeight.bold,
          ),
          textAlign: TextAlign.center,
        ),
        const SizedBox(height: AppSpacing.lg),
        for (final section in sections)
          if (section['hidden'] == true && section['graded'] == false)
            ListTile(
              leading: Icon(
                Icons.help_outline_rounded,
                color: theme.colorScheme.outline,
              ),
              title: Text(
                'levelExam.sectionUngraded'.tr(
                  namedArgs: {'level': '${section['level']}'},
                ),
              ),
            )
          else if (section['hidden'] == true && section['passed'] == false)
            ListTile(
              leading: Icon(
                Icons.cancel_rounded,
                color: theme.colorScheme.error,
              ),
              title: Text(
                'levelExam.sectionFailedHidden'.tr(
                  namedArgs: {'level': '${section['level']}'},
                ),
              ),
            )
          else if (section['hidden'] == true)
            ListTile(
              leading: Icon(
                Icons.lock_outline_rounded,
                color: theme.colorScheme.outline,
              ),
              title: Text(
                'levelExam.sectionHidden'.tr(
                  namedArgs: {'level': '${section['level']}'},
                ),
              ),
            )
          else
            ListTile(
              leading: Icon(
                section['passed'] == true
                    ? Icons.check_circle_rounded
                    : Icons.cancel_rounded,
                color: section['passed'] == true
                    ? theme.colorScheme.primary
                    : theme.colorScheme.error,
              ),
              title: Text(
                'levelExam.sectionRow'.tr(
                  namedArgs: {
                    'level': '${section['level']}',
                    'correct': '${section['correct']}',
                    'total': '${section['total']}',
                  },
                ),
              ),
            ),
        const SizedBox(height: AppSpacing.sm),
        Text(
          passed
              ? 'levelExam.certifiedNow'.tr(
                  namedArgs: {'level': '${result['certified_level']}'},
                )
              : excused
              ? 'levelExam.excusedBody'.tr()
              : isVoid
              ? 'levelExam.voidBody'.tr()
              : 'levelExam.retryAt'.tr(
                  namedArgs: {'time': _localTime(result['retry_at'])},
                ),
          style: theme.textTheme.bodyMedium,
          textAlign: TextAlign.center,
        ),
        const SizedBox(height: AppSpacing.xl),
        FilledButton(
          style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(52)),
          onPressed: onDone,
          child: Text('levelExam.done'.tr()),
        ),
      ],
    );
  }
}
