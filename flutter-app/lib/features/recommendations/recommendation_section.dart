import 'dart:async';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:lexilingo_app/core/widgets/skeleton_loading.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/navigation/learner_route.dart';
import 'package:lexilingo_app/core/services/known_words_service.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/widgets/app_surface.dart';
import 'package:lexilingo_app/core/widgets/cefr_badge.dart';
import 'package:lexilingo_app/features/course/presentation/screens/course_detail_screen.dart';
import 'package:lexilingo_app/features/learning/presentation/screens/learning_session_screen.dart';
import 'package:lexilingo_app/features/vocabulary/domain/repositories/vocabulary_repository.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/vocab_provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/vocab_word_detail_sheet.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocab_word.dart';
import 'package:lexilingo_app/features/voice/presentation/widgets/speak_button.dart';
import 'package:provider/provider.dart';

import 'recommendation_store.dart';

export 'recommendation_store.dart' show RecSurface;

class RecommendationSection extends StatelessWidget {
  const RecommendationSection(this.surface, {super.key, this.courseId});

  final RecSurface surface;
  final String? courseId;

  static Future<void> refresh(RecSurface surface) async {
    if (sl.isRegistered<RecommendationStore>()) {
      await sl<RecommendationStore>().load(surface, force: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (!sl.isRegistered<RecommendationStore>()) return const SizedBox.shrink();
    final store = sl<RecommendationStore>();
    return ListenableBuilder(
      listenable: store.session,
      builder: (context, _) => store.session.hasSession
          ? _FeedView(
              key: ValueKey((surface, store.session.sessionEpoch)),
              config: this,
              store: store,
            )
          : const SizedBox.shrink(),
    );
  }
}

class _FeedView extends StatefulWidget {
  const _FeedView({
    required super.key,
    required this.config,
    required this.store,
  });
  final RecommendationSection config;
  final RecommendationStore store;

  @override
  State<_FeedView> createState() => _FeedViewState();
}

class _FeedViewState extends State<_FeedView> {
  int _page = 0;
  bool _visible = false;
  RecSurface get surface => widget.config.surface;
  RecommendationStore get store => widget.store;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final visible =
        TickerMode.of(context) && ModalRoute.isCurrentOf(context) != false;
    if (visible && !_visible) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted && _visible) store.load(surface);
      });
    }
    _visible = visible;
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: store,
    builder: (context, _) {
      final feed = store.feed(surface);
      if (feed?.enabled == false) return const SizedBox.shrink();
      // A word saved elsewhere on this screen is no longer a suggestion.
      final saved = surface == RecSurface.vocab
          ? {
              for (final w
                  in context.watch<VocabProvider?>()?.words ??
                      const <VocabWord>[])
                w.word.toLowerCase(),
            }
          : const <String>{};
      final items = (feed?.items ?? const <Recommendation>[])
          .where((item) => !saved.contains(item.title.toLowerCase()))
          .where(
            (item) =>
                widget.config.courseId == null ||
                (item.type == 'lesson'
                    ? item.courseId == widget.config.courseId
                    : item.id != widget.config.courseId),
          )
          .toList();
      final focus =
          feed?.weakSkills
              .where(
                const {
                  'reading',
                  'listening',
                  'speaking',
                  'writing',
                  'grammar',
                  'vocabulary',
                }.contains,
              )
              .take(2)
              .map((key) => 'lesson.$key'.tr())
              .join(', ') ??
          '';
      final expanded =
          surface == RecSurface.vocab || surface == RecSurface.path;
      final page = _page.clamp(0, items.isEmpty ? 0 : items.length - 1);
      final failed = store.failed(surface);
      final loading = store.loading(surface);
      if (surface == RecSurface.path &&
          feed != null &&
          items.isEmpty &&
          !failed) {
        return const SizedBox.shrink();
      }
      return Padding(
        padding: const EdgeInsets.all(AppSpacing.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (surface != RecSurface.vocab)
              Row(
                children: [
                  Expanded(
                    child: Text(
                      'recs.${surface.name}'.tr(),
                      style: Theme.of(context).textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                  ),
                  if (!expanded && items.length > 1) ...[
                    IconButton(
                      tooltip: 'common.back'.tr(),
                      onPressed: page == 0
                          ? null
                          : () => setState(() => _page = page - 1),
                      icon: const Icon(Icons.chevron_left),
                    ),
                    Text('${page + 1}/${items.length}'),
                    IconButton(
                      tooltip: 'common.next'.tr(),
                      onPressed: page == items.length - 1
                          ? null
                          : () => setState(() => _page = page + 1),
                      icon: const Icon(Icons.chevron_right),
                    ),
                  ],
                ],
              ),
            if (surface == RecSurface.path && focus.isNotEmpty)
              Text('recs.focus'.tr(namedArgs: {'skills': focus})),
            if (surface != RecSurface.course &&
                items.isEmpty &&
                (loading || feed == null && !failed))
              for (var i = 0; i < (expanded ? 2 : 1); i++)
                const Padding(
                  padding: EdgeInsets.only(top: AppSpacing.sm),
                  child: _SuggestionSkeleton(),
                ),
            if (failed || (items.isEmpty && feed != null && !loading))
              TextButton.icon(
                onPressed: () => store.load(surface, force: true),
                icon: const Icon(Icons.refresh),
                label: Text((failed ? 'recs.offline' : 'recs.empty').tr()),
              ),
            for (final item in expanded ? items : items.skip(page).take(1))
              Padding(
                padding: const EdgeInsets.only(top: AppSpacing.sm),
                child: _Suggestion(
                  key: ObjectKey(item),
                  item: item,
                  store: store,
                ),
              ),
          ],
        ),
      );
    },
  );
}

class _SuggestionSkeleton extends StatelessWidget {
  const _SuggestionSkeleton();

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return SkeletonPanel(
      padding: const EdgeInsets.all(AppSpacing.md),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          SkeletonLine(width: 80, style: text.labelMedium),
          SkeletonLine(width: 180, style: text.titleLarge),
          SkeletonLine(style: text.bodyMedium),
          const SizedBox(height: AppSpacing.sm),
          SkeletonLine(width: 140, style: text.bodySmall),
        ],
      ),
    );
  }
}

class _Suggestion extends StatefulWidget {
  const _Suggestion({
    required super.key,
    required this.item,
    required this.store,
  });
  final Recommendation item;
  final RecommendationStore store;

  @override
  State<_Suggestion> createState() => _SuggestionState();
}

class _SuggestionState extends State<_Suggestion> {
  Recommendation get item => widget.item;
  bool _busy = false;
  bool _visible = false;
  bool _seen = false;
  ScrollPosition? _scroll;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _visible =
        TickerMode.of(context) && ModalRoute.isCurrentOf(context) != false;
    _scroll?.removeListener(_checkVisibility);
    _scroll = Scrollable.maybeOf(context)?.position;
    if (!_seen && _visible) {
      _scroll?.addListener(_checkVisibility);
      WidgetsBinding.instance.addPostFrameCallback((_) => _checkVisibility());
    }
  }

  void _checkVisibility() {
    if (!mounted || _seen || !_visible) return;
    final box = context.findRenderObject() as RenderBox?;
    if (box == null || !box.hasSize || box.size.isEmpty) return;
    final rect = box.localToGlobal(Offset.zero) & box.size;
    final viewport =
        Scrollable.maybeOf(context)?.context.findRenderObject() as RenderBox?;
    final bounds = viewport == null
        ? Offset.zero & MediaQuery.sizeOf(context)
        : viewport.localToGlobal(Offset.zero) & viewport.size;
    if (!rect.overlaps(bounds) ||
        rect.intersect(bounds).height < rect.height * .5) {
      return;
    }
    _seen = true;
    _scroll?.removeListener(_checkVisibility);
    widget.store.impression(item);
  }

  @override
  void dispose() {
    _scroll?.removeListener(_checkVisibility);
    super.dispose();
  }

  Future<void> _open() async {
    final item = widget.item;
    if (_busy || !widget.store.contains(item)) return;
    item.track('open');
    switch (item.type) {
      case 'course':
        LearnerRoute.push(
          context,
          (_) => CourseDetailScreen(courseId: item.id),
        );
      case 'lesson':
        await LearnerRoute.push(
          context,
          (_) => LearningSessionScreen(
            lessonId: item.id,
            courseId: item.courseId!,
          ),
        );
        if (mounted) await widget.store.load(item.surface);
      case 'video':
        Navigator.pushNamed(
          context,
          '/youtube',
          arguments: {'channelId': item.channelId, 'channelName': item.title},
        );
      case 'vocab':
        if (item.isDue) {
          Navigator.pushNamed(context, '/vocabulary/review');
          return;
        }
        setState(() => _busy = true);
        final result = await sl<VocabularyRepository>().getVocabularyItem(
          item.id,
        );
        if (!mounted) return;
        setState(() => _busy = false);
        if (!widget.store.contains(item)) return;
        result.fold(
          (_) => AppNotifier.error('common.error'.tr()),
          (word) => showVocabWordDetail(
            context,
            VocabWord(
              word: word.word,
              definition: word.definition,
              pronunciation: word.pronunciation,
              partOfSpeech: word.partOfSpeech,
              translation: word.translation,
              audioUrl: word.audioUrl,
              tags: word.tags,
            ),
          ),
        );
    }
  }

  Future<void> _respond([WordFeedback? feedback]) async {
    if (_busy || !widget.store.contains(item)) return;
    setState(() => _busy = true);
    final store = widget.store;
    final word = item;
    final epoch = store.session.sessionEpoch;
    try {
      if (feedback != null) {
        await store.feedback(word, feedback);
      } else {
        final result = await sl<VocabularyRepository>().addToCollection(
          word.id,
          source: 'recommendation',
        );
        if (store.session.sessionEpoch != epoch) return;
        if (result.isLeft()) {
          if (mounted) AppNotifier.error('vocabulary.failedToSaveWord'.tr());
          return;
        }
        word.track('save');
        store.removeWord(word.id);
        if (sl.isRegistered<KnownWordsService>()) {
          sl<KnownWordsService>().addKnownWord(word.title);
        }
        if (mounted) {
          unawaited(context.read<VocabProvider?>()?.loadWords());
          AppNotifier.success(
            'vocabulary.wordSaved'.tr(namedArgs: {'word': word.title}),
          );
        }
      }
    } catch (_) {
      if (mounted && epoch == store.session.sessionEpoch) {
        AppNotifier.error('recs.failed'.tr());
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final reason =
        const {
          'due',
          'goal',
          'skill',
          'progress',
          'topic',
          'gap',
          'level',
          'similar',
        }.contains(item.reason)
        ? item.reason
        : 'default';
    return AppSurface(
      padding: const EdgeInsets.all(AppSpacing.md),
      onTap: _busy ? null : _open,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              if (item.level?.isNotEmpty == true) ...[
                CefrBadge(level: item.level!, size: CefrBadgeSize.small),
                const SizedBox(width: AppSpacing.sm),
              ],
              Expanded(
                child: Text(
                  'recs.type.${item.type}'.tr(),
                  style: theme.textTheme.labelMedium?.copyWith(
                    color: theme.colorScheme.primary,
                  ),
                ),
              ),
              Stack(
                alignment: Alignment.center,
                children: [
                  Visibility.maintain(
                    visible: !_busy,
                    child: item.type == 'vocab'
                        ? SpeakIconButton(text: item.title)
                        : const Icon(Icons.arrow_forward_rounded),
                  ),
                  if (_busy) const AppLoader(size: 24),
                ],
              ),
            ],
          ),
          Text(
            item.title,
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            style: theme.textTheme.titleLarge?.copyWith(
              fontWeight: FontWeight.bold,
            ),
          ),
          if (item.description.isNotEmpty)
            Text(
              item.description,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
            ),
          const SizedBox(height: AppSpacing.sm),
          Text(
            [
              if (const {
                'foundation',
                'current',
                'challenge',
                'stretch',
                'review',
              }.contains(item.band))
                'recs.band.${item.band}'.tr(),
              'recs.reason.$reason'.tr(),
            ].join(' · '),
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
          if (item.type == 'vocab' && !item.isDue)
            Padding(
              padding: const EdgeInsets.only(top: AppSpacing.sm),
              child: Wrap(
                children: [
                  FilledButton(
                    onPressed: _busy ? null : () => _respond(),
                    child: Text('common.save'.tr()),
                  ),
                  TextButton(
                    onPressed: _busy
                        ? null
                        : () => _respond(WordFeedback.known),
                    child: Text('recs.known'.tr()),
                  ),
                  TextButton(
                    onPressed: _busy ? null : () => _respond(WordFeedback.skip),
                    child: Text('common.skip'.tr()),
                  ),
                ],
              ),
            ),
        ],
      ),
    );
  }
}
