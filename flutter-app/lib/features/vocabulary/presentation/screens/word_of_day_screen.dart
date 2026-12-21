import 'package:lexilingo_app/core/navigation/word_link.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/widgets/cefr_badge.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocabulary_item_entity.dart';
import 'package:lexilingo_app/features/vocabulary/domain/repositories/vocabulary_repository.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

import 'package:lexilingo_app/features/voice/presentation/widgets/speak_button.dart';

/// Full-screen Word of the Day view.
/// Receives [VocabularyItemEntity] via Navigator arguments.
class WordOfDayScreen extends StatefulWidget {
  const WordOfDayScreen({super.key});

  @override
  State<WordOfDayScreen> createState() => _WordOfDayScreenState();
}

class _WordOfDayScreenState extends State<WordOfDayScreen> {
  bool _addedToCollection = false;
  bool _saving = false;
  Future<VocabularyItemEntity?>? _lookup;

  Future<VocabularyItemEntity?> _load(Object? args) async {
    final id = vocabularyLinkId(args is Map ? args['vocabulary_id'] : args);
    final repo = sl<VocabularyRepository>();
    final result = await (id == null
        ? repo.getWordOfDay()
        : repo.getVocabularyItem(id));
    return result.fold((_) => null, (item) => item);
  }

  @override
  Widget build(BuildContext context) {
    final args = ModalRoute.of(context)?.settings.arguments;
    if (args is VocabularyItemEntity) return _content(context, args);
    return FutureBuilder<VocabularyItemEntity?>(
      future: _lookup ??= _load(args),
      builder: (context, snapshot) {
        final word = snapshot.data;
        if (word != null) return _content(context, word);
        return Scaffold(
          appBar: AppBar(),
          body: Center(
            child: snapshot.connectionState != ConnectionState.done
                ? const CircularProgressIndicator()
                : TextButton.icon(
                    icon: const Icon(Icons.refresh),
                    label: Text('common.retry'.tr()),
                    onPressed: () => setState(() => _lookup = _load(args)),
                  ),
          ),
        );
      },
    );
  }

  Widget _content(BuildContext context, VocabularyItemEntity word) {
    final localizedTranslation = word.getTranslation(
      context.locale.languageCode,
    );
    final definitionTr = word.getDefinitionTranslation(
      context.locale.languageCode,
    );

    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final examples = word.examples
        .map((line) => line.trim())
        .where((line) => line.isNotEmpty)
        .toSet();
    final translations = [localizedTranslation, definitionTr]
        .whereType<String>()
        .map((line) => line.trim())
        .where((line) => line.isNotEmpty)
        .toSet();
    final tags = (word.tags ?? const <String>[])
        .map((tag) => tag.trim())
        .where((tag) => tag.isNotEmpty)
        .toSet();

    return Scaffold(
      appBar: AppBar(
        title: Text(
          'vocabulary.wordOfTheDay'.tr(),
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
        ),
        actions: [
          IconButton(
            tooltip: MaterialLocalizations.of(context).copyButtonLabel,
            icon: const Icon(Icons.copy_rounded),
            onPressed: () => _share(word),
          ),
        ],
      ),
      body: SafeArea(
        child: LayoutBuilder(
          builder: (context, box) {
            final wide =
                box.maxWidth >= 940 &&
                box.maxHeight >= 480 &&
                MediaQuery.textScalerOf(context).scale(16) <= 22 &&
                (examples.isNotEmpty || translations.isNotEmpty);
            final hero = Material(
              color: colors.surface,
              shape: RoundedRectangleBorder(
                side: BorderSide(color: colors.outlineVariant),
                borderRadius: BorderRadius.circular(20),
              ),
              child: Padding(
                padding: EdgeInsets.all(wide ? 28 : 20),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Row(
                      children: [
                        Expanded(
                          child: Wrap(
                            spacing: 10,
                            runSpacing: 6,
                            crossAxisAlignment: WrapCrossAlignment.center,
                            children: [
                              if (word.difficultyLevel.isNotEmpty)
                                CefrBadge(
                                  level: word.difficultyLevel,
                                  onColored: true,
                                ),
                              if (word.partOfSpeech.isNotEmpty)
                                Text(
                                  word.partOfSpeech,
                                  style: theme.textTheme.bodyMedium?.copyWith(
                                    color: colors.onSurfaceVariant,
                                  ),
                                ),
                            ],
                          ),
                        ),
                        const SizedBox(width: 10),
                        SpeakButton(
                          text: word.word,
                          color: colors.primaryContainer,
                          iconColor: colors.onPrimaryContainer,
                        ),
                      ],
                    ),
                    const SizedBox(height: 8),
                    Text(
                      word.word,
                      style: theme.textTheme.headlineLarge?.copyWith(
                        fontSize: word.word.length > 14
                            ? 26
                            : !wide && word.word.length > 12
                            ? 28
                            : 36,
                        height: 1.2,
                        color: colors.onSurface,
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                    if (word.pronunciation?.trim().isNotEmpty == true)
                      Padding(
                        padding: const EdgeInsets.only(top: 8),
                        child: Text(
                          word.pronunciation!,
                          style: theme.textTheme.titleMedium?.copyWith(
                            color: colors.onSurfaceVariant,
                          ),
                        ),
                      ),
                    if (tags.isNotEmpty) ...[
                      const SizedBox(height: 20),
                      Wrap(
                        spacing: 8,
                        runSpacing: 8,
                        children: [
                          for (final tag in tags)
                            Material(
                              color: colors.primaryContainer.withValues(
                                alpha: .55,
                              ),
                              borderRadius: BorderRadius.circular(14),
                              child: Padding(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 10,
                                  vertical: 5,
                                ),
                                child: Text(
                                  '#$tag',
                                  style: theme.textTheme.labelMedium?.copyWith(
                                    color: colors.onPrimaryContainer,
                                  ),
                                ),
                              ),
                            ),
                        ],
                      ),
                    ],
                  ],
                ),
              ),
            );
            final save = SizedBox(
              width: double.infinity,
              child: FilledButton.icon(
                onPressed: _addedToCollection || _saving
                    ? null
                    : () => _addToCollection(context, word),
                style: FilledButton.styleFrom(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 16,
                    vertical: 16,
                  ),
                ),
                icon: _saving
                    ? SizedBox.square(
                        dimension: 20,
                        child: CircularProgressIndicator(
                          strokeWidth: 2,
                          color: colors.primary,
                        ),
                      )
                    : Icon(
                        _addedToCollection
                            ? Icons.check_circle_rounded
                            : Icons.bookmark_add_rounded,
                      ),
                label: Text(
                  (_addedToCollection
                          ? 'vocabulary.addedToFlashcardsShort'
                          : 'vocabulary.addToFlashcards')
                      .tr(),
                  textAlign: TextAlign.center,
                ),
              ),
            );
            final details = Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                _Section(
                  icon: Icons.auto_stories_outlined,
                  title: 'vocabulary.definition'.tr(),
                  child: Text(
                    word.definition,
                    style: theme.textTheme.bodyLarge?.copyWith(
                      height: 1.5,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ),
                if (translations.isNotEmpty)
                  _Section(
                    icon: Icons.translate_rounded,
                    title: 'vocabulary.translationLabel'.tr(),
                    child: Text(
                      translations.join('\n'),
                      style: theme.textTheme.bodyLarge?.copyWith(height: 1.55),
                    ),
                  ),
                if (examples.isNotEmpty)
                  _Section(
                    icon: Icons.format_quote_rounded,
                    title: 'vocabulary.examples'.tr(),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        for (final (index, example) in examples.indexed) ...[
                          if (index > 0)
                            Divider(height: 24, color: colors.outlineVariant),
                          Text(
                            example,
                            style: theme.textTheme.bodyMedium?.copyWith(
                              height: 1.6,
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
              ],
            );
            return ContentWidth(
              maxWidth: wide ? 1080 : ContentWidth.reading,
              child: Align(
                alignment: wide
                    ? const Alignment(0, -.28)
                    : Alignment.topCenter,
                child: SingleChildScrollView(
                  padding: EdgeInsets.fromLTRB(
                    wide ? 24 : 16,
                    16,
                    wide ? 24 : 16,
                    28,
                  ),
                  child: wide
                      ? Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Expanded(
                              flex: 5,
                              child: Column(
                                children: [
                                  hero,
                                  const SizedBox(height: 16),
                                  save,
                                ],
                              ),
                            ),
                            const SizedBox(width: 22),
                            Expanded(flex: 7, child: details),
                          ],
                        )
                      : Column(
                          children: [
                            hero,
                            const SizedBox(height: 16),
                            save,
                            const SizedBox(height: 16),
                            details,
                          ],
                        ),
                ),
              ),
            );
          },
        ),
      ),
    );
  }

  Future<void> _addToCollection(
    BuildContext context,
    VocabularyItemEntity word,
  ) async {
    if (_saving || _addedToCollection) return;
    HapticFeedback.lightImpact();
    setState(() => _saving = true);
    try {
      final repo = sl<VocabularyRepository>();
      final result = await repo.addToCollection(word.id, source: 'word_of_day');
      if (!mounted) return;

      result.fold(
        (_) => AppNotifier.error('vocabulary.failedToSaveWord'.tr()),
        (saved) {
          setState(() => _addedToCollection = true);
          if (saved.alreadyInCollection) {
            AppNotifier.info(
              'vocabulary.alreadyInVocabulary'.tr(args: [word.word]),
              duration: const Duration(seconds: 2),
            );
            return;
          }
          AppNotifier.success(
            'vocabulary.addedToFlashcards'.tr(namedArgs: {'word': word.word}),
            duration: const Duration(seconds: 2),
          );
        },
      );
    } catch (_) {
      if (mounted) AppNotifier.error('vocabulary.failedToSaveWord'.tr());
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<void> _share(VocabularyItemEntity word) async {
    final details = [
      if (word.pronunciation != null) word.pronunciation!,
      word.definition,
    ].join('\n');
    final text = 'vocabulary.wordOfDayShare'.tr(
      namedArgs: {'word': word.word, 'details': details},
    );
    try {
      await Clipboard.setData(ClipboardData(text: text));
    } on PlatformException {
      if (mounted) AppNotifier.error('errors.genericRetry'.tr());
      return;
    }
    if (!mounted) return;
    AppNotifier.success(
      'common.copiedToClipboard'.tr(),
      duration: const Duration(seconds: 2),
    );
  }
}

class _Section extends StatelessWidget {
  final String title;
  final IconData icon;
  final Widget child;
  const _Section({
    required this.icon,
    required this.title,
    required this.child,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    return Padding(
      padding: const EdgeInsets.only(bottom: 14),
      child: Material(
        color: colors.surface,
        shape: RoundedRectangleBorder(
          side: BorderSide(color: colors.outlineVariant),
          borderRadius: BorderRadius.circular(20),
        ),
        child: Padding(
          padding: const EdgeInsets.all(20),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Row(
                children: [
                  Icon(icon, color: colors.primary, size: 21),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(
                      title,
                      style: theme.textTheme.titleSmall?.copyWith(
                        fontWeight: FontWeight.w700,
                        color: colors.primary,
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 12),
              child,
            ],
          ),
        ),
      ),
    );
  }
}
