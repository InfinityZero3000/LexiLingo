import 'dart:async';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/confirm_dialog.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:lexilingo_app/features/learning_eval/presentation/providers/learning_eval_provider.dart';
import 'package:lexilingo_app/features/level/presentation/widgets/test_answer_option.dart';
import 'package:provider/provider.dart';

/// The learning-effectiveness study: consent, Pre-test, practice, Post-test.
class LearningEvalPage extends StatefulWidget {
  const LearningEvalPage({super.key});

  @override
  State<LearningEvalPage> createState() => _LearningEvalPageState();
}

class _LearningEvalPageState extends State<LearningEvalPage> {
  Timer? _clock;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      if (!mounted) return;
      final study = context.read<LearningEvalProvider>();
      await study.load();
      if (mounted && study.phase == 'practice') await study.loadPractice();
    });
    // Repaints the time left; the deadline itself is the server's.
    _clock = Timer.periodic(const Duration(seconds: 1), (_) {
      if (mounted && context.read<LearningEvalProvider>().sitting) {
        setState(() {});
      }
    });
  }

  @override
  void dispose() {
    _clock?.cancel();
    super.dispose();
  }

  Future<void> _withdraw(LearningEvalProvider study) async {
    final leave = await showConfirm(
      context,
      title: 'learningEval.withdrawTitle'.tr(),
      message: 'learningEval.withdrawBody'.tr(),
      confirmLabel: 'learningEval.withdrawConfirm'.tr(),
      danger: true,
    );
    if (!leave || !mounted) return;
    final delete = await showConfirm(
      context,
      title: 'learningEval.deleteTitle'.tr(),
      message: 'learningEval.deleteBody'.tr(),
      confirmLabel: 'learningEval.deleteConfirm'.tr(),
      cancelLabel: 'learningEval.deleteKeep'.tr(),
    );
    if (!mounted) return;
    await study.withdraw(deleteData: delete);
  }

  @override
  Widget build(BuildContext context) {
    final study = context.watch<LearningEvalProvider>();
    final canWithdraw =
        !study.sitting &&
        const {'pre', 'practice', 'wait', 'post'}.contains(study.phase);
    return PopScope(
      canPop: !study.sitting,
      child: Scaffold(
        appBar: AppBar(
          title: Text('learningEval.title'.tr()),
          actions: [
            if (canWithdraw)
              TextButton(
                onPressed: study.loading ? null : () => _withdraw(study),
                child: Text('learningEval.withdraw'.tr()),
              ),
          ],
        ),
        body: SafeArea(
          child: ContentWidth(
            child: Padding(
              padding: const EdgeInsets.all(AppSpacing.lg),
              child: _body(study),
            ),
          ),
        ),
      ),
    );
  }

  Widget _body(LearningEvalProvider study) {
    if (study.paperResult != null) return _PaperResult(study: study);
    if (study.sitting) return _Paper(study: study);
    if (study.status.isEmpty) {
      return study.loading
          ? const Center(child: CircularProgressIndicator())
          : _Message(
              icon: Icons.cloud_off_rounded,
              text: 'learningEval.loadError'.tr(),
              action: ('learningEval.retry'.tr(), study.load),
            );
    }
    return switch (study.phase) {
      'consent' => _Consent(study: study),
      'pre' => _Ready(study: study, form: 'pre'),
      'post' => _Ready(study: study, form: 'post'),
      'practice' => _Practice(study: study),
      'wait' => _Message(
        icon: Icons.hourglass_bottom_rounded,
        text: 'learningEval.waitBody'.tr(
          namedArgs: {'time': _localTime(study.status['post_opens_at'])},
        ),
      ),
      'done' => _Done(status: study.status),
      'void' => _Message(
        icon: Icons.timer_off_rounded,
        text: 'learningEval.voidBody'.tr(),
      ),
      'withdrawn' => _Message(
        icon: Icons.check_circle_outline_rounded,
        text: 'learningEval.withdrawnBody'.tr(),
      ),
      _ => _Message(
        icon: Icons.error_outline_rounded,
        text: 'learningEval.loadError'.tr(),
      ),
    };
  }
}

String _localTime(Object? iso) {
  final at = DateTime.tryParse('$iso')?.toLocal();
  return at == null ? '' : DateFormat.yMMMd().add_Hm().format(at);
}

String _errorText(String? reason) => switch (reason) {
  null => '',
  'expired' => 'learningEval.errorExpired'.tr(),
  'not_due' || 'stale_item' => 'learningEval.errorStale'.tr(),
  'no_paper' || 'paper_incomplete' => 'learningEval.errorNoPaper'.tr(),
  _ => 'learningEval.errorGeneric'.tr(),
};

class _ErrorLine extends StatelessWidget {
  const _ErrorLine({required this.reason});

  final String? reason;

  @override
  Widget build(BuildContext context) {
    if (reason == null) return const SizedBox.shrink();
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.md),
      child: Text(
        _errorText(reason),
        style: theme.textTheme.bodyMedium?.copyWith(
          color: theme.colorScheme.error,
        ),
      ),
    );
  }
}

class _Message extends StatelessWidget {
  const _Message({required this.icon, required this.text, this.action});

  final IconData icon;
  final String text;
  final (String, Future<void> Function())? action;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return ListView(
      children: [
        const SizedBox(height: AppSpacing.xl),
        Icon(icon, size: 48, color: theme.colorScheme.primary),
        const SizedBox(height: AppSpacing.lg),
        Text(
          text,
          style: theme.textTheme.titleMedium,
          textAlign: TextAlign.center,
        ),
        if (action != null) ...[
          const SizedBox(height: AppSpacing.lg),
          Center(
            child: FilledButton(
              onPressed: action!.$2,
              child: Text(action!.$1),
            ),
          ),
        ],
      ],
    );
  }
}

class _Consent extends StatefulWidget {
  const _Consent({required this.study});

  final LearningEvalProvider study;

  @override
  State<_Consent> createState() => _ConsentState();
}

class _ConsentState extends State<_Consent> {
  bool _agreed = false;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final study = widget.study;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Expanded(
          child: ListView(
            children: [
              Text(
                'learningEval.consentTitle'.tr(),
                style: theme.textTheme.titleLarge,
              ),
              const SizedBox(height: AppSpacing.md),
              for (final key in const [
                'consentWhat',
                'consentHow',
                'consentData',
                'consentLeave',
              ])
                Padding(
                  padding: const EdgeInsets.only(bottom: AppSpacing.md),
                  child: Text(
                    'learningEval.$key'.tr(),
                    style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
                  ),
                ),
              CheckboxListTile(
                value: _agreed,
                contentPadding: EdgeInsets.zero,
                controlAffinity: ListTileControlAffinity.leading,
                onChanged: (v) => setState(() => _agreed = v ?? false),
                title: Text('learningEval.consentAgree'.tr()),
              ),
            ],
          ),
        ),
        _ErrorLine(reason: study.error),
        FilledButton(
          style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(48)),
          onPressed: _agreed && !study.loading ? study.consent : null,
          child: Text('learningEval.consentJoin'.tr()),
        ),
      ],
    );
  }
}

class _Ready extends StatelessWidget {
  const _Ready({required this.study, required this.form});

  final LearningEvalProvider study;
  final String form;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final pre = form == 'pre';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Expanded(
          child: ListView(
            children: [
              Icon(
                pre ? Icons.flag_rounded : Icons.emoji_events_rounded,
                size: 48,
                color: theme.colorScheme.primary,
              ),
              const SizedBox(height: AppSpacing.lg),
              Text(
                (pre ? 'learningEval.preTitle' : 'learningEval.postTitle').tr(),
                style: theme.textTheme.titleLarge,
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: AppSpacing.md),
              Text(
                (pre ? 'learningEval.preBody' : 'learningEval.postBody').tr(),
                style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
                textAlign: TextAlign.center,
              ),
            ],
          ),
        ),
        _ErrorLine(reason: study.error),
        FilledButton(
          style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(48)),
          onPressed: study.loading ? null : () => study.startPaper(form),
          child: Text('learningEval.startPaper'.tr()),
        ),
      ],
    );
  }
}

class _Paper extends StatelessWidget {
  const _Paper({required this.study});

  final LearningEvalProvider study;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final q = study.current!;
    final last = study.index == study.questions.length - 1;
    final left = study.expiresAt?.difference(DateTime.now());
    final timeLeft = left == null || left.isNegative
        ? '0:00'
        : '${left.inMinutes}:${(left.inSeconds % 60).toString().padLeft(2, '0')}';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Wrap(
          spacing: AppSpacing.md,
          runSpacing: AppSpacing.xs,
          children: [
            Text(
              'learningEval.questionOf'.tr(
                namedArgs: {
                  'current': '${study.index + 1}',
                  'total': '${study.questions.length}',
                },
              ),
              style: theme.textTheme.labelLarge,
            ),
            Text(
              'learningEval.timeLeft'.tr(namedArgs: {'time': timeLeft}),
              style: theme.textTheme.labelLarge?.copyWith(
                color: theme.colorScheme.primary,
              ),
            ),
          ],
        ),
        const SizedBox(height: AppSpacing.sm),
        LinearProgressIndicator(
          value: (study.index + 1) / study.questions.length,
        ),
        const SizedBox(height: AppSpacing.lg),
        Expanded(
          child: ListView(
            children: [
              Text(q.prompt, style: theme.textTheme.titleMedium),
              const SizedBox(height: AppSpacing.lg),
              if (q.typed)
                _TypedAnswer(
                  key: ValueKey(q.id),
                  initial: study.answers[q.id] ?? '',
                  onChanged: study.answer,
                )
              else
                for (final (i, option) in q.options.indexed)
                  Padding(
                    padding: const EdgeInsets.only(bottom: AppSpacing.sm),
                    child: TestAnswerOption(
                      index: i,
                      text: option,
                      selected: study.answers[q.id] == option,
                      onTap: () => study.answer(option),
                    ),
                  ),
            ],
          ),
        ),
        _ErrorLine(reason: study.error),
        Row(
          children: [
            Expanded(
              child: OutlinedButton(
                style: OutlinedButton.styleFrom(
                  minimumSize: const Size.fromHeight(48),
                ),
                onPressed: study.index == 0
                    ? null
                    : () => study.goTo(study.index - 1),
                child: Text('learningEval.previous'.tr()),
              ),
            ),
            const SizedBox(width: AppSpacing.md),
            Expanded(
              child: FilledButton(
                style: FilledButton.styleFrom(
                  minimumSize: const Size.fromHeight(48),
                ),
                onPressed: study.loading
                    ? null
                    : last
                    ? (study.allAnswered ? study.submitPaper : null)
                    : () => study.goTo(study.index + 1),
                child: Text(
                  (last ? 'learningEval.submit' : 'learningEval.next').tr(),
                ),
              ),
            ),
          ],
        ),
      ],
    );
  }
}

/// Owns its controller so typing never fights a rebuild; keyed by question.
class _TypedAnswer extends StatefulWidget {
  const _TypedAnswer({
    super.key,
    required this.initial,
    required this.onChanged,
    this.onSubmitted,
    this.enabled = true,
  });

  final String initial;
  final ValueChanged<String> onChanged;
  final ValueChanged<String>? onSubmitted;
  final bool enabled;

  @override
  State<_TypedAnswer> createState() => _TypedAnswerState();
}

class _TypedAnswerState extends State<_TypedAnswer> {
  late final TextEditingController _controller = TextEditingController(
    text: widget.initial,
  );

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return TextField(
      controller: _controller,
      enabled: widget.enabled,
      autocorrect: false,
      enableSuggestions: false,
      textInputAction: TextInputAction.done,
      onChanged: widget.onChanged,
      onSubmitted: widget.onSubmitted,
      decoration: InputDecoration(
        border: const OutlineInputBorder(),
        hintText: 'learningEval.typeHint'.tr(),
      ),
    );
  }
}

class _PaperResult extends StatelessWidget {
  const _PaperResult({required this.study});

  final LearningEvalProvider study;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final result = study.paperResult!;
    final revealed = result['answers_revealed'] == true;
    final items = (result['items'] as List? ?? const []).cast<Map>();
    final score = (result['score_pct'] as num?)?.round() ?? 0;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Expanded(
          child: ListView(
            children: [
              Text(
                'learningEval.scoreLine'.tr(namedArgs: {'score': '$score'}),
                style: theme.textTheme.headlineSmall,
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: AppSpacing.md),
              Text(
                (revealed
                        ? 'learningEval.postSubmitted'
                        : 'learningEval.preSubmitted')
                    .tr(),
                style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
                textAlign: TextAlign.center,
              ),
              if (revealed) ...[
                const SizedBox(height: AppSpacing.lg),
                for (final item in items) _ReviewRow(item: item),
              ],
            ],
          ),
        ),
        FilledButton(
          style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(48)),
          onPressed: study.loading ? null : study.closeResult,
          child: Text('learningEval.continue'.tr()),
        ),
      ],
    );
  }
}

class _ReviewRow extends StatelessWidget {
  const _ReviewRow({required this.item});

  final Map item;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final correct = item['correct'] == true;
    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.md),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(
            correct ? Icons.check_circle_rounded : Icons.cancel_rounded,
            color: correct ? theme.colorScheme.primary : theme.colorScheme.error,
          ),
          const SizedBox(width: AppSpacing.sm),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('${item['prompt']}', style: theme.textTheme.bodyMedium),
                if (!correct)
                  Text(
                    'learningEval.correctAnswer'.tr(
                      namedArgs: {'answer': '${item['correct_answer'] ?? ''}'},
                    ),
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: theme.colorScheme.primary,
                    ),
                  ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _Practice extends StatefulWidget {
  const _Practice({required this.study});

  final LearningEvalProvider study;

  @override
  State<_Practice> createState() => _PracticeState();
}

class _PracticeState extends State<_Practice> {
  String _draft = '';

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final study = widget.study;
    final progress = study.status['practice'] as Map?;
    final item = study.practiceItem;
    final feedback = study.feedback;

    if (!study.practiceLoaded) {
      return const Center(child: CircularProgressIndicator());
    }
    if (item == null) {
      return _Message(
        icon: Icons.event_available_rounded,
        text: study.nextDueAt == null
            ? 'learningEval.practiceAllDone'.tr(
                namedArgs: {
                  'time': _localTime(study.status['post_opens_at']),
                },
              )
            : 'learningEval.practiceNothingDue'.tr(
                namedArgs: {
                  'time': DateFormat.yMMMd().add_Hm().format(study.nextDueAt!),
                },
              ),
        action: ('learningEval.refresh'.tr(), study.loadPractice),
      );
    }

    final answered = feedback != null;
    final correct = feedback?['correct'] == true;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (progress != null)
          Text(
            'learningEval.practiceProgress'.tr(
              namedArgs: {
                'done': '${progress['answered'] ?? 0}',
                'due': '${progress['due_now'] ?? 0}',
              },
            ),
            style: theme.textTheme.labelLarge,
          ),
        const SizedBox(height: AppSpacing.lg),
        Expanded(
          child: ListView(
            children: [
              Text(item.prompt, style: theme.textTheme.titleMedium),
              const SizedBox(height: AppSpacing.lg),
              if (item.typed)
                _TypedAnswer(
                  key: ValueKey(item.id),
                  initial: '',
                  enabled: !answered,
                  onChanged: (v) => setState(() => _draft = v),
                  onSubmitted: (v) => study.answerPractice(v),
                )
              else
                for (final (i, option) in item.options.indexed)
                  Padding(
                    padding: const EdgeInsets.only(bottom: AppSpacing.sm),
                    child: TestAnswerOption(
                      index: i,
                      text: option,
                      selected: _draft == option,
                      onTap: answered
                          ? () {}
                          : () => setState(() => _draft = option),
                    ),
                  ),
              if (answered) ...[
                const SizedBox(height: AppSpacing.lg),
                Text(
                  (correct ? 'learningEval.right' : 'learningEval.wrong').tr(
                    namedArgs: {'answer': '${feedback['correct_answer']}'},
                  ),
                  style: theme.textTheme.titleMedium?.copyWith(
                    color: correct
                        ? theme.colorScheme.primary
                        : theme.colorScheme.error,
                  ),
                ),
                if ('${feedback['explanation'] ?? ''}'.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: AppSpacing.sm),
                    child: Text(
                      '${feedback['explanation']}',
                      style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
                    ),
                  ),
              ],
            ],
          ),
        ),
        _ErrorLine(reason: study.error),
        FilledButton(
          style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(48)),
          onPressed: study.loading
              ? null
              : answered
              ? () async {
                  setState(() => _draft = '');
                  await study.load();
                  await study.loadPractice();
                }
              : (_draft.trim().isEmpty
                    ? null
                    : () => study.answerPractice(_draft)),
          child: Text(
            (answered ? 'learningEval.next' : 'learningEval.check').tr(),
          ),
        ),
      ],
    );
  }
}

class _Done extends StatelessWidget {
  const _Done({required this.status});

  final Map<String, dynamic> status;

  @override
  Widget build(BuildContext context) {
    final pre = (status['pre'] as Map?)?['score_pct'] as num?;
    final post = (status['post'] as Map?)?['score_pct'] as num?;
    return _Message(
      icon: Icons.celebration_rounded,
      text: 'learningEval.doneBody'.tr(
        namedArgs: {
          'pre': '${pre?.round() ?? '—'}',
          'post': '${post?.round() ?? '—'}',
        },
      ),
    );
  }
}
