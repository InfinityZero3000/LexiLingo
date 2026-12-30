import 'dart:async';

import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:lexilingo_app/core/widgets/horizontal_shelf.dart';
import 'package:lexilingo_app/core/l10n/ui_text.dart';
import 'package:flutter/material.dart';
import 'package:just_audio/just_audio.dart';
import 'package:provider/provider.dart';

import '../../../../core/network/api_config.dart';
import '../../../../core/di/service_locator.dart';
import '../../../voice/data/datasources/voice_remote_datasource.dart';
import '../../data/services/ielts_speaking_recorder.dart';
import '../../domain/entities/ielts_entities.dart';
import '../providers/ielts_provider.dart';
import '../widgets/ielts_passage_attribution.dart';
import 'ielts_result_page.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/services/podcast_audio_handler.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

String _skillLabel(IeltsSkill skill) => switch (skill) {
  IeltsSkill.listening => 'ielts.skillListening'.tr(),
  IeltsSkill.reading => 'ielts.skillReading'.tr(),
  IeltsSkill.writing => 'ielts.skillWriting'.tr(),
  IeltsSkill.speaking => 'ielts.skillSpeaking'.tr(),
};

String _partLabel(String key) {
  final match = RegExp(r'^(writing_task|speaking_part)_(\d+)$').firstMatch(key);
  if (match == null) return key.replaceAll('_', ' ');
  final n = {'n': match.group(2)!};
  return match.group(1) == 'writing_task'
      ? 'ielts.writingTask'.tr(namedArgs: n)
      : 'ielts.speakingPart'.tr(namedArgs: n);
}

/// One sitting, one skill at a time.
///
/// The four skills are genuinely different surfaces — Listening is an audio
/// player the recording plays once, Reading is a passage beside its questions,
/// Writing is a word-counted composition, Speaking is a recording. A single
/// generic question list would have made all four worse.
class IeltsSittingPage extends StatelessWidget {
  final IeltsTestSummary test;
  const IeltsSittingPage({super.key, required this.test});

  @override
  Widget build(BuildContext context) {
    return ChangeNotifierProvider<IeltsProvider>(
      create: (_) => sl<IeltsProvider>()..startTest(test.id),
      child: _SittingView(test: test),
    );
  }
}

class _SittingView extends StatefulWidget {
  final IeltsTestSummary test;
  const _SittingView({required this.test});

  @override
  State<_SittingView> createState() => _SittingViewState();
}

class _SittingViewState extends State<_SittingView> {
  int _sectionIndex = 0;

  @override
  Widget build(BuildContext context) {
    // Answers change on every keystroke, so nothing here may watch the whole
    // provider — a full paper is 80 questions and would rebuild all of them.
    final provider = context.read<IeltsProvider>();
    final sections = context.select<IeltsProvider, List<IeltsSection>>(
      (p) => p.paper.sections,
    );
    final isLoading = context.select<IeltsProvider, bool>((p) => p.isLoading);

    if (isLoading && sections.isEmpty) {
      return const Scaffold(body: Center(child: AppLoader()));
    }
    if (sections.isEmpty) {
      return Scaffold(
        appBar: AppBar(title: Text(widget.test.title)),
        body: Center(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Text(
              provider.error ?? 'ielts.noSections'.tr(),
              textAlign: TextAlign.center,
            ),
          ),
        ),
      );
    }

    final index = _sectionIndex.clamp(0, sections.length - 1);
    final section = sections[index];

    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, _) async {
        if (didPop) return;
        final leave = await _confirmLeave(context);
        if (leave == true && context.mounted) Navigator.of(context).pop();
      },
      child: Scaffold(
        appBar: AppBar(
          title: Text(_skillLabel(section.skill)),
          bottom: PreferredSize(
            preferredSize: const Size.fromHeight(48),
            child: HorizontalShelf(
              child: SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                padding: const EdgeInsets.symmetric(horizontal: 12),
                child: Row(
                  children: [
                    for (var i = 0; i < sections.length; i++)
                      Padding(
                        padding: const EdgeInsets.only(
                          right: AppSpacing.sm,
                          bottom: 8,
                        ),
                        child: ChoiceChip(
                          label: Text(_skillLabel(sections[i].skill)),
                          selected: i == index,
                          onSelected: (_) => setState(() => _sectionIndex = i),
                        ),
                      ),
                  ],
                ),
              ),
            ),
          ),
        ),
        body: ContentWidth(
          maxWidth: section.skill == IeltsSkill.reading
              ? ContentWidth.wide
              : ContentWidth.reading,
          child: _SectionBody(section: section),
        ),
        bottomNavigationBar: ContentWidth(
          maxWidth: ContentWidth.reading,
          child: SafeArea(
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Row(
                children: [
                  const Expanded(child: _AnsweredCount()),
                  if (index < sections.length - 1)
                    FilledButton.tonal(
                      onPressed: () =>
                          setState(() => _sectionIndex = index + 1),
                      child: Text(
                        'ielts.nextSkill'.tr(
                          namedArgs: {
                            'skill': _skillLabel(sections[index + 1].skill),
                          },
                        ),
                      ),
                    )
                  else
                    _SubmitButton(onSubmit: () => _submit(context, provider)),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Future<bool?> _confirmLeave(BuildContext context) {
    return showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text('ielts.leaveTitle'.tr()),
        content: Text('ielts.leaveBody'.tr()),
        actions: [
          TextButton(
            style: TextButton.styleFrom(
              minimumSize: const Size(kMinTapTarget, kMinTapTarget),
            ),
            onPressed: () => Navigator.of(dialogContext).pop(false),
            child: Text('ielts.stay'.tr()),
          ),
          FilledButton(
            onPressed: () => Navigator.of(dialogContext).pop(true),
            child: Text('ielts.leave'.tr()),
          ),
        ],
      ),
    );
  }

  Future<void> _submit(BuildContext context, IeltsProvider provider) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text('ielts.submitTitle'.tr()),
        content: Text(
          'ielts.submitBody'.tr(
            namedArgs: {'count': '${provider.answeredCount}'},
          ),
        ),
        actions: [
          TextButton(
            style: TextButton.styleFrom(
              minimumSize: const Size(kMinTapTarget, kMinTapTarget),
            ),
            onPressed: () => Navigator.of(dialogContext).pop(false),
            child: Text('ielts.keepWorking'.tr()),
          ),
          FilledButton(
            onPressed: () => Navigator.of(dialogContext).pop(true),
            child: Text('ielts.submit'.tr()),
          ),
        ],
      ),
    );
    if (confirmed != true) return;

    final result = await provider.submit();
    if (!context.mounted) return;
    if (result == null) {
      AppNotifier.error(provider.error ?? 'ielts.submitFailed'.tr());
      return;
    }
    Navigator.of(context).pushReplacement(
      MaterialPageRoute(
        builder: (_) => IeltsResultPage(attemptId: result.attemptId),
      ),
    );
  }
}

class _AnsweredCount extends StatelessWidget {
  const _AnsweredCount();

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final count = context.select<IeltsProvider, int>((p) => p.answeredCount);
    return Text(
      'ielts.answeredCount'.tr(namedArgs: {'count': '$count'}),
      style: theme.textTheme.bodySmall?.copyWith(
        color: theme.colorScheme.onSurfaceVariant,
      ),
    );
  }
}

class _SubmitButton extends StatelessWidget {
  final VoidCallback onSubmit;
  const _SubmitButton({required this.onSubmit});

  @override
  Widget build(BuildContext context) {
    final submitting = context.select<IeltsProvider, bool>(
      (p) => p.isSubmitting,
    );
    return FilledButton(
      onPressed: submitting ? null : onSubmit,
      child: submitting
          ? const SizedBox(width: 18, height: 18, child: AppLoader())
          : Text('ielts.submitTest'.tr()),
    );
  }
}

class _SectionBody extends StatelessWidget {
  final IeltsSection section;
  const _SectionBody({required this.section});

  @override
  Widget build(BuildContext context) {
    switch (section.skill) {
      case IeltsSkill.listening:
        return _ListeningSection(section: section);
      case IeltsSkill.reading:
        return _ReadingSection(section: section);
      case IeltsSkill.writing:
        return _WritingSection(section: section);
      case IeltsSkill.speaking:
        return _SpeakingSection(section: section);
    }
  }
}

// ---------------------------------------------------------------------------
// Listening
// ---------------------------------------------------------------------------

class _ListeningSection extends StatelessWidget {
  final IeltsSection section;
  const _ListeningSection({required this.section});

  @override
  Widget build(BuildContext context) {
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        for (final part in section.parts) ...[
          Text(
            part.title ??
                'ielts.partNumber'.tr(namedArgs: {'order': '${part.order}'}),
            style: Theme.of(context).textTheme.titleMedium,
          ),
          const SizedBox(height: AppSpacing.sm),
          if (part.audioUrl != null && part.audioUrl!.isNotEmpty)
            _AudioPlayerBar(
              key: ValueKey('${part.order}:${part.audioUrl}'),
              url: part.audioUrl!,
            ),
          if (part.instructions != null) ...[
            const SizedBox(height: AppSpacing.sm),
            Text(
              part.instructions!,
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ],
          const SizedBox(height: AppSpacing.md),
          ...part.groups.map((group) => _QuestionGroup(group: group)),
          const Divider(height: 32),
        ],
      ],
    );
  }
}

class _AudioPlayerBar extends StatefulWidget {
  final String url;
  const _AudioPlayerBar({super.key, required this.url});

  @override
  State<_AudioPlayerBar> createState() => _AudioPlayerBarState();
}

class _AudioPlayerBarState extends State<_AudioPlayerBar> {
  final AudioPlayer _player = AudioPlayer();
  bool _ready = false;
  UiText? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _ready = false;
      _error = null;
    });
    try {
      final url = Uri.parse(
        '${ApiConfig.mediaBaseUrl}/',
      ).resolve(widget.url.trim()).toString();
      await _player.setUrl(url);
      if (mounted) setState(() => _ready = true);
    } catch (e) {
      if (mounted) {
        setState(() => _error = const UiText.key('ielts.audioUnavailable'));
      }
    }
  }

  Future<void> _togglePlayback(bool playing) async {
    try {
      if (playing) return await _player.pause();
      if (_player.processingState == ProcessingState.completed) {
        await _player.seek(Duration.zero);
      }
      PodcastAudioHandler.pauseBackgroundPlayback();
      await _player.play();
    } catch (_) {
      if (mounted) {
        setState(() => _error = const UiText.key('ielts.audioUnavailable'));
      }
    }
  }

  @override
  void dispose() {
    _player.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    if (_error != null) {
      return Card(
        color: theme.colorScheme.errorContainer,
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Row(
            children: [
              Expanded(child: Text(_error!.resolve())),
              IconButton(
                tooltip: 'common.retry'.tr(),
                onPressed: _load,
                icon: const Icon(Icons.refresh),
              ),
            ],
          ),
        ),
      );
    }

    return Card(
      child: Padding(
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.sm,
          vertical: 4,
        ),
        child: StreamBuilder<PlayerState>(
          stream: _player.playerStateStream,
          builder: (context, snapshot) {
            final completed =
                snapshot.data?.processingState == ProcessingState.completed;
            final playing = (snapshot.data?.playing ?? false) && !completed;
            return Row(
              children: [
                IconButton(
                  icon: Icon(playing ? Icons.pause : Icons.play_arrow),
                  onPressed: !_ready ? null : () => _togglePlayback(playing),
                ),
                Expanded(
                  child: StreamBuilder<Duration>(
                    stream: _player.positionStream,
                    builder: (context, positionSnapshot) {
                      final total = _player.duration ?? Duration.zero;
                      final position = positionSnapshot.data ?? Duration.zero;
                      final value = total.inMilliseconds == 0
                          ? 0.0
                          : position.inMilliseconds / total.inMilliseconds;
                      return Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          LinearProgressIndicator(value: value.clamp(0.0, 1.0)),
                          const SizedBox(height: AppSpacing.xs),
                          Text(
                            '${_fmt(position)} / ${_fmt(total)}',
                            style: theme.textTheme.labelSmall,
                          ),
                        ],
                      );
                    },
                  ),
                ),
                const SizedBox(width: AppSpacing.sm),
              ],
            );
          },
        ),
      ),
    );
  }

  static String _fmt(Duration d) {
    final m = d.inMinutes.toString().padLeft(2, '0');
    final s = (d.inSeconds % 60).toString().padLeft(2, '0');
    return '$m:$s';
  }
}

// ---------------------------------------------------------------------------
// Reading
// ---------------------------------------------------------------------------

class _ReadingSection extends StatefulWidget {
  final IeltsSection section;
  const _ReadingSection({required this.section});

  @override
  State<_ReadingSection> createState() => _ReadingSectionState();
}

class _ReadingSectionState extends State<_ReadingSection> {
  static const double _sideBySideFrom = 768;

  final ScrollController _scroll = ScrollController();
  final GlobalKey _viewportKey = GlobalKey();
  late List<GlobalKey> _passageKeys;
  late List<GlobalKey> _questionKeys;
  bool _onQuestions = false;
  int _widePart = 0;

  List<IeltsPart> get _parts => widget.section.parts;

  @override
  void initState() {
    super.initState();
    _passageKeys = [for (final _ in _parts) GlobalKey()];
    _questionKeys = [for (final _ in _parts) GlobalKey()];
    _scroll.addListener(_syncSegment);
  }

  @override
  void didUpdateWidget(covariant _ReadingSection old) {
    super.didUpdateWidget(old);
    if (old.section != widget.section ||
        old.section.parts.length != _parts.length) {
      _passageKeys = [for (final _ in _parts) GlobalKey()];
      _questionKeys = [for (final _ in _parts) GlobalKey()];
      _onQuestions = false;
      _widePart = 0;
      if (_scroll.hasClients) _scroll.jumpTo(0);
    }
  }

  @override
  void dispose() {
    _scroll.dispose();
    super.dispose();
  }

  double? _topOf(GlobalKey key) {
    final box = key.currentContext?.findRenderObject() as RenderBox?;
    final viewport = _viewportKey.currentContext?.findRenderObject();
    if (box == null || viewport is! RenderBox || !box.attached) return null;
    return box.localToGlobal(Offset.zero, ancestor: viewport).dy;
  }

  int _currentPart() {
    var current = 0;
    for (var i = 0; i < _parts.length; i++) {
      final top = _topOf(_passageKeys[i]);
      if (top != null && top <= 80) current = i;
    }
    return current;
  }

  void _syncSegment() {
    final top = _topOf(_questionKeys[_currentPart()]);
    if (top == null) return;
    final onQuestions = top <= 80;
    if (onQuestions != _onQuestions) setState(() => _onQuestions = onQuestions);
  }

  void _jumpTo(bool questions) {
    final keys = questions ? _questionKeys : _passageKeys;
    final context = keys[_currentPart()].currentContext;
    if (context == null) return;
    setState(() => _onQuestions = questions);
    Scrollable.ensureVisible(
      context,
      duration: const Duration(milliseconds: 250),
      curve: Curves.easeOut,
    );
  }

  Widget _passage(BuildContext context, IeltsPart part, {Key? key}) {
    final theme = Theme.of(context);
    return Column(
      key: key,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (part.passageTitle != null)
          Text(part.passageTitle!, style: theme.textTheme.titleMedium),
        const SizedBox(height: AppSpacing.sm),
        if (part.passageText != null)
          Card(
            child: Padding(
              padding: const EdgeInsets.all(AppSpacing.lg),
              child: Text(
                part.passageText!,
                style: theme.textTheme.bodyMedium?.copyWith(height: 1.6),
              ),
            ),
          ),
        if (part.hasAttribution) IeltsPassageAttribution(part: part),
      ],
    );
  }

  Widget _questions(IeltsPart part, {Key? key}) {
    return Column(
      key: key,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: part.groups.map((g) => _QuestionGroup(group: g)).toList(),
    );
  }

  @override
  Widget build(BuildContext context) {
    if (_parts.isEmpty) return const SizedBox.shrink();
    return LayoutBuilder(
      builder: (context, constraints) {
        if (constraints.maxWidth >= _sideBySideFrom) {
          return _buildWide(context);
        }
        return _buildNarrow(context);
      },
    );
  }

  Widget _buildNarrow(BuildContext context) {
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(
            AppSpacing.lg,
            AppSpacing.sm,
            AppSpacing.lg,
            0,
          ),
          child: SegmentedButton<bool>(
            showSelectedIcon: false,
            segments: [
              ButtonSegment(
                value: false,
                label: Text('ielts.passageTab'.tr()),
                icon: const Icon(Icons.article_outlined),
              ),
              ButtonSegment(
                value: true,
                label: Text('ielts.questionsTab'.tr()),
                icon: const Icon(Icons.checklist),
              ),
            ],
            selected: {_onQuestions},
            onSelectionChanged: (value) => _jumpTo(value.first),
          ),
        ),
        Expanded(
          child: SingleChildScrollView(
            key: _viewportKey,
            controller: _scroll,
            padding: const EdgeInsets.all(AppSpacing.lg),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                for (var i = 0; i < _parts.length; i++) ...[
                  _passage(context, _parts[i], key: _passageKeys[i]),
                  const SizedBox(height: AppSpacing.lg),
                  _questions(_parts[i], key: _questionKeys[i]),
                  const Divider(height: 32),
                ],
              ],
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildWide(BuildContext context) {
    final part = _parts[_widePart.clamp(0, _parts.length - 1)];
    return Column(
      children: [
        if (_parts.length > 1)
          Align(
            alignment: Alignment.centerLeft,
            child: Padding(
              padding: const EdgeInsets.fromLTRB(
                AppSpacing.lg,
                AppSpacing.sm,
                AppSpacing.lg,
                0,
              ),
              child: Wrap(
                spacing: AppSpacing.sm,
                children: [
                  for (var i = 0; i < _parts.length; i++)
                    ChoiceChip(
                      label: Text(
                        'ielts.partNumber'.tr(
                          namedArgs: {'order': '${_parts[i].order}'},
                        ),
                      ),
                      selected: i == _widePart,
                      onSelected: (_) => setState(() => _widePart = i),
                    ),
                ],
              ),
            ),
          ),
        Expanded(
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: ListView(
                  key: PageStorageKey('ielts-passage-${part.order}'),
                  padding: const EdgeInsets.all(AppSpacing.lg),
                  children: [_passage(context, part)],
                ),
              ),
              Expanded(
                child: ListView(
                  key: PageStorageKey('ielts-questions-${part.order}'),
                  padding: const EdgeInsets.all(AppSpacing.lg),
                  children: [_questions(part)],
                ),
              ),
            ],
          ),
        ),
      ],
    );
  }
}

// ---------------------------------------------------------------------------
// Shared question rendering
// ---------------------------------------------------------------------------

class _QuestionGroup extends StatelessWidget {
  final IeltsQuestionGroup group;
  const _QuestionGroup({required this.group});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (group.instructions != null && group.instructions!.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: Text(
              group.instructions!,
              style: theme.textTheme.labelMedium?.copyWith(
                fontStyle: FontStyle.italic,
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
          ),
        ...group.questions.map(
          (question) =>
              _QuestionTile(question: question, type: group.questionType),
        ),
      ],
    );
  }
}

class _QuestionTile extends StatelessWidget {
  final IeltsQuestion question;
  final String type;
  const _QuestionTile({required this.question, required this.type});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final provider = context.read<IeltsProvider>();
    final current = context.select<IeltsProvider, String?>(
      (p) => p.answerFor(question.key),
    );

    final options = question.options.isNotEmpty
        ? question.options
        : _impliedOptions(type);

    return Padding(
      padding: const EdgeInsets.only(bottom: 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            '${question.number ?? ''}. ${question.prompt}',
            style: theme.textTheme.bodyMedium,
          ),
          const SizedBox(height: AppSpacing.sm),
          if (options.isNotEmpty)
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: options
                  .map(
                    (option) => ChoiceChip(
                      label: Text(option),
                      selected: current == option,
                      onSelected: (_) =>
                          provider.setAnswer(question.key, option),
                    ),
                  )
                  .toList(),
            )
          else
            TextFormField(
              initialValue: current,
              decoration: InputDecoration(
                border: const OutlineInputBorder(),
                isDense: true,
                hintText: 'ielts.answerHint'.tr(),
              ),
              onChanged: (value) => provider.setAnswer(question.key, value),
            ),
        ],
      ),
    );
  }

  /// True/False/Not Given and Yes/No/Not Given carry their options in the
  /// question type rather than in an `options` list, the way IELTS prints them.
  static List<String> _impliedOptions(String type) {
    switch (type) {
      case 'true_false_notgiven':
        return const ['TRUE', 'FALSE', 'NOT GIVEN'];
      case 'yes_no_notgiven':
        return const ['YES', 'NO', 'NOT GIVEN'];
      default:
        return const [];
    }
  }
}

// ---------------------------------------------------------------------------
// Writing
// ---------------------------------------------------------------------------

class _WritingSection extends StatelessWidget {
  final IeltsSection section;
  const _WritingSection({required this.section});

  @override
  Widget build(BuildContext context) {
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [for (final part in section.parts) _WritingTask(part: part)],
    );
  }
}

class _WritingTask extends StatelessWidget {
  final IeltsPart part;
  const _WritingTask({required this.part});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final provider = context.read<IeltsProvider>();
    final key = part.partKey ?? 'writing_task_${part.order}';
    final text =
        context.select<IeltsProvider, String?>((p) => p.answerFor(key)) ?? '';
    final words = text.trim().isEmpty
        ? 0
        : text.trim().split(RegExp(r'\s+')).length;
    final minimum = part.minWords ?? 150;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(_partLabel(key).toUpperCase(), style: theme.textTheme.labelLarge),
        const SizedBox(height: AppSpacing.sm),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Text(part.prompt ?? '', style: theme.textTheme.bodyMedium),
          ),
        ),
        if (part.imageUrl != null && part.imageUrl!.isNotEmpty) ...[
          const SizedBox(height: AppSpacing.sm),
          ClipRRect(
            borderRadius: BorderRadius.circular(AppRadius.sm),
            child: Image.network(
              part.imageUrl!.startsWith('http')
                  ? part.imageUrl!
                  : '${ApiConfig.mediaBaseUrl}${part.imageUrl}',
              errorBuilder: (_, __, ___) => const SizedBox.shrink(),
            ),
          ),
        ],
        const SizedBox(height: AppSpacing.md),
        TextFormField(
          initialValue: text,
          maxLines: 12,
          decoration: InputDecoration(
            border: const OutlineInputBorder(),
            hintText: 'ielts.writeHint'.tr(),
            helperText: 'ielts.wordsMinimum'.tr(
              namedArgs: {'words': '$words', 'minimum': '$minimum'},
            ),
            helperStyle: TextStyle(
              color: words >= minimum
                  ? theme.colorScheme.primary
                  : theme.colorScheme.onSurfaceVariant,
            ),
          ),
          onChanged: (value) => provider.setAnswer(key, value),
        ),
        const SizedBox(height: AppSpacing.sm),
        if (part.suggestedMinutes != null)
          Text(
            'ielts.aimMinutes'.tr(
              namedArgs: {'minutes': '${part.suggestedMinutes}'},
            ),
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
        const Divider(height: 32),
      ],
    );
  }
}

// ---------------------------------------------------------------------------
// Speaking
// ---------------------------------------------------------------------------

class _SpeakingSection extends StatelessWidget {
  final IeltsSection section;
  const _SpeakingSection({required this.section});

  @override
  Widget build(BuildContext context) {
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [for (final part in section.parts) _SpeakingPart(part: part)],
    );
  }
}

class _SpeakingPart extends StatefulWidget {
  final IeltsPart part;
  const _SpeakingPart({required this.part});

  @override
  State<_SpeakingPart> createState() => _SpeakingPartState();
}

class _SpeakingPartState extends State<_SpeakingPart> {
  final IeltsSpeakingRecorder _recorder = IeltsSpeakingRecorder();
  late final IeltsProvider _answers;
  late final TextEditingController _transcriptController;
  bool _recording = false;
  bool _transcribing = false;
  bool _busy = false;
  UiText? _error;

  String get _key =>
      widget.part.partKey ?? 'speaking_part_${widget.part.order}';

  @override
  void initState() {
    super.initState();
    _answers = context.read<IeltsProvider>()..addListener(_showSavedAnswer);
    _transcriptController = TextEditingController(
      text: _answers.answerFor(_key) ?? '',
    );
  }

  /// A recording made before a section change may arrive after coming back.
  void _showSavedAnswer() {
    final saved = _answers.answerFor(_key) ?? '';
    if (saved != _transcriptController.text) _transcriptController.text = saved;
  }

  @override
  void dispose() {
    _answers.removeListener(_showSavedAnswer);
    _transcriptController.dispose();
    unawaited(_releaseRecorder());
    super.dispose();
  }

  Future<void> _releaseRecorder() async {
    try {
      await _recorder.dispose();
    } catch (_) {}
  }

  Future<void> _toggle() async {
    if (_busy) return;
    final wasRecording = _recording;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await _toggleRecording();
    } catch (_) {
      if (mounted) {
        setState(() {
          if (wasRecording) _recording = false;
          _error = UiText.key(
            wasRecording
                ? 'voice.recordingStopFailed'
                : 'voice.recordingStartFailed',
          );
        });
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _toggleRecording() async {
    if (_recording) {
      final before = _answers.answerFor(_key);
      final bytes = await _recorder.stop();
      if (mounted) {
        setState(() {
          _recording = false;
          _transcribing = bytes != null;
          if (bytes == null) {
            _error = const UiText.key('voice.recordingMissing');
          }
        });
      }
      if (bytes == null) return;
      try {
        final response = await sl<VoiceRemoteDataSource>().transcribeAudio(
          audioData: bytes,
          filename: IeltsSpeakingRecorder.filename,
        );
        final transcript = (response['text'] ?? response['transcript'])
            ?.toString();
        if (transcript != null && transcript.trim().isNotEmpty) {
          // The transcript is what gets graded, so it stays editable — Whisper
          // mishearing a word must not cost the learner a band.
          // The section may be off screen by now; the answer still counts,
          // unless the learner came back and typed one meanwhile.
          if (mounted || _answers.answerFor(_key) == before) {
            _answers.setAnswer(_key, transcript.trim());
          }
        } else if (mounted) {
          setState(() => _error = const UiText.key('ielts.nothingTranscribed'));
        }
      } catch (e) {
        if (mounted) {
          setState(() => _error = const UiText.key('ielts.transcribeFailed'));
        }
      } finally {
        if (mounted) setState(() => _transcribing = false);
      }
      return;
    }

    PodcastAudioHandler.pauseBackgroundPlayback();
    final granted = await _recorder.start(_key);
    if (!mounted) return;
    if (!granted) {
      if (mounted) {
        setState(
          () => _error = const UiText.key('voice.micPermissionSettings'),
        );
      }
      return;
    }
    setState(() {
      _recording = true;
      _error = null;
    });
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final provider = context.read<IeltsProvider>();

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(_partLabel(_key).toUpperCase(), style: theme.textTheme.labelLarge),
        const SizedBox(height: AppSpacing.sm),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  widget.part.cueCard ?? widget.part.prompt ?? '',
                  style: theme.textTheme.bodyMedium,
                ),
                if (widget.part.prepSeconds != null) ...[
                  const SizedBox(height: AppSpacing.sm),
                  Text(
                    'ielts.prepAndSpeak'.tr(
                      namedArgs: {
                        'prep': '${widget.part.prepSeconds}',
                        'speak': '${widget.part.speakSeconds ?? 120}',
                      },
                    ),
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: theme.colorScheme.onSurfaceVariant,
                    ),
                  ),
                ],
              ],
            ),
          ),
        ),
        const SizedBox(height: AppSpacing.md),
        Row(
          children: [
            FilledButton.icon(
              onPressed: _busy || _transcribing ? null : _toggle,
              icon: Icon(_recording ? Icons.stop : Icons.mic),
              label: Text(
                _recording ? 'ielts.stop'.tr() : 'ielts.recordAnswer'.tr(),
              ),
            ),
            const SizedBox(width: AppSpacing.md),
            if (_transcribing)
              const SizedBox(width: 18, height: 18, child: AppLoader()),
          ],
        ),
        if (_error != null) ...[
          const SizedBox(height: AppSpacing.sm),
          Text(
            _error!.resolve(),
            style: TextStyle(color: theme.colorScheme.error),
          ),
        ],
        const SizedBox(height: AppSpacing.md),
        TextFormField(
          controller: _transcriptController,
          maxLines: 6,
          decoration: InputDecoration(
            border: const OutlineInputBorder(),
            labelText: 'ielts.transcriptLabel'.tr(),
          ),
          onChanged: (value) => provider.setAnswer(_key, value),
        ),
        const Divider(height: 32),
      ],
    );
  }
}
