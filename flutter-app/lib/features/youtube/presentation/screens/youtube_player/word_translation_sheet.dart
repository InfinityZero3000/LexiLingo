part of '../youtube_player_screen.dart';

class _WordTranslationSheet extends StatefulWidget {
  final String word;
  final String? contextSentence;
  final String videoId;
  final YouTubeProvider provider;

  const _WordTranslationSheet({
    required this.word,
    required this.videoId,
    required this.provider,
    this.contextSentence,
  });

  @override
  State<_WordTranslationSheet> createState() => _WordTranslationSheetState();
}

class _WordTranslationSheetState extends State<_WordTranslationSheet> {
  late Future<WordTranslation> _translationFuture;
  bool _isSavingWord = false;
  bool _isSavedWord = false;
  UiText? _saveError;

  @override
  void initState() {
    super.initState();
    _translationFuture = widget.provider.translateWord(
      widget.word,
      videoId: widget.videoId,
      contextSentence: widget.contextSentence,
    );
    _checkAlreadySaved();
  }

  /// Words saved in a previous session must still read as "already saved"
  /// here — otherwise this sheet always starts from a blank slate even
  /// though the backend already has the word in the user's collection.
  Future<void> _checkAlreadySaved() async {
    final known = await sl<KnownWordsService>().getKnownWords();
    if (!mounted) return;
    if (known.contains(widget.word.trim().toLowerCase())) {
      setState(() => _isSavedWord = true);
    }
  }

  Future<void> _quickSave(WordTranslation t) async {
    if (_isSavingWord || _isSavedWord) return;

    setState(() {
      _isSavingWord = true;
      _saveError = null;
    });

    try {
      final service = sl<QuickSaveVocabularyService>();
      final result = await service.quickSaveWord(
        word: t.word,
        sourceType: 'youtube',
        sourceReference: widget.videoId,
        contextSentence: widget.contextSentence,
        definition: t.hasDefinition ? t.definition : null,
        translation: t.hasTranslation ? t.translation : null,
        partOfSpeech: t.partOfSpeech.isNotEmpty ? t.partOfSpeech : null,
      );

      if (!mounted) return;

      setState(() {
        _isSavingWord = false;
        _isSavedWord = true;
      });

      AppNotifier.success(
        result.alreadyInCollection && result.reviewScheduled
            ? 'vocabulary.resavedForReview'.tr()
            : result.alreadyInCollection
            ? 'youtube.wordAlreadySaved'.tr(
                namedArgs: {'word': result.normalizedWord},
              )
            : 'youtube.wordSaved'.tr(
                namedArgs: {'word': result.normalizedWord},
              ),
      );
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _isSavingWord = false;
        _saveError = UiText.key('vocabulary.saveWordFailed');
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;

    return Container(
      constraints: BoxConstraints(
        maxHeight: MediaQuery.of(context).size.height * 0.85,
      ),
      padding: EdgeInsets.only(
        bottom: MediaQuery.of(context).viewInsets.bottom,
      ),
      decoration: BoxDecoration(
        color: isDark ? AppColors.surfaceDark : AppColors.textInverted,
        borderRadius: const BorderRadius.vertical(
          top: Radius.circular(AppRadius.xl),
        ),
      ),
      child: FutureBuilder<WordTranslation>(
        future: _translationFuture,
        builder: (context, snapshot) {
          if (snapshot.connectionState == ConnectionState.waiting) {
            return _buildLoading(isDark);
          }
          final t = snapshot.data ?? WordTranslation(word: widget.word);
          return _buildResult(context, t, isDark);
        },
      ),
    );
  }

  Widget _buildLoading(bool isDark) {
    return Padding(
      padding: const EdgeInsets.all(AppSpacing.xxl),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          _dragHandle(isDark),
          const SizedBox(height: AppSpacing.xl),
          Text(
            widget.word,
            style: Theme.of(context).textTheme.headlineSmall?.copyWith(
              fontWeight: FontWeight.w800,
              color: Theme.of(context).colorScheme.primary,
            ),
          ),
          const SizedBox(height: AppSpacing.xl),
          const LottieLoadingWidget.medium(),
          const SizedBox(height: AppSpacing.sm),
          Text(
            'youtube.lookingUp'.tr(),
            style: Theme.of(context).textTheme.bodySmall?.copyWith(
              color: isDark
                  ? AppColors.textOnDarkMuted
                  : Theme.of(context).colorScheme.onSurfaceVariant,
            ),
          ),
          const SizedBox(height: AppSpacing.xl),
        ],
      ),
    );
  }

  Widget _buildResult(BuildContext context, WordTranslation t, bool isDark) {
    return SingleChildScrollView(
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.xl,
        AppSpacing.md,
        AppSpacing.xl,
        AppSpacing.xl,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Center(child: _dragHandle(isDark)),
          const SizedBox(height: 20),

          // Word + phonetic
          Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Text(
                t.word,
                style: Theme.of(context).textTheme.headlineSmall?.copyWith(
                  fontWeight: FontWeight.w800,
                  color: Theme.of(context).colorScheme.primary,
                ),
              ),
              if (t.hasPhonetic) ...[
                const SizedBox(width: 10),
                Padding(
                  padding: const EdgeInsets.only(bottom: 3),
                  child: Text(
                    t.phonetic,
                    style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                      color: isDark
                          ? AppColors.textOnDarkMuted
                          : Theme.of(context).colorScheme.onSurfaceVariant,
                    ),
                  ),
                ),
              ],
            ],
          ),

          if (t.partOfSpeech.isNotEmpty) ...[
            const SizedBox(height: AppSpacing.xs),
            Container(
              padding: const EdgeInsets.symmetric(
                horizontal: AppSpacing.sm,
                vertical: 3,
              ),
              decoration: BoxDecoration(
                color: Theme.of(
                  context,
                ).colorScheme.primary.withValues(alpha: 0.1),
                borderRadius: BorderRadius.circular(6),
              ),
              child: Text(
                t.partOfSpeech,
                style: Theme.of(context).textTheme.bodySmall?.copyWith(
                  color: Theme.of(context).colorScheme.primary,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ),
          ],

          const SizedBox(height: 14),

          // Vietnamese translation
          if (t.hasTranslation) ...[
            Container(
              width: double.infinity,
              padding: const EdgeInsets.symmetric(
                horizontal: AppSpacing.lg,
                vertical: AppSpacing.md,
              ),
              decoration: BoxDecoration(
                color: Theme.of(
                  context,
                ).colorScheme.primary.withValues(alpha: 0.07),
                borderRadius: BorderRadius.circular(AppRadius.md),
                border: Border.all(
                  color: Theme.of(
                    context,
                  ).colorScheme.primary.withValues(alpha: 0.15),
                ),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'vocabulary.translationLabel'.tr(),
                    style: Theme.of(context).textTheme.labelSmall?.copyWith(
                      color: isDark
                          ? AppColors.textOnDarkMuted
                          : Theme.of(context).colorScheme.onSurfaceVariant,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                  const SizedBox(height: AppSpacing.xs),
                  Text(
                    t.translation,
                    style: Theme.of(context).textTheme.sectionTitle?.copyWith(
                      fontWeight: FontWeight.w700,
                      color: isDark
                          ? AppColors.textInverted
                          : Theme.of(context).colorScheme.onSurface,
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: AppSpacing.md),
          ],

          // English definition
          if (t.hasDefinition) ...[
            _sectionLabel('vocabulary.definition'.tr(), isDark),
            const SizedBox(height: AppSpacing.xs),
            Text(
              t.definition,
              style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                color: isDark
                    ? AppColors.textInverted.withValues(alpha: 0.87)
                    : Theme.of(context).colorScheme.onSurface,
                height: 1.5,
              ),
            ),
            const SizedBox(height: AppSpacing.md),
          ],

          // Examples
          if (t.examples.isNotEmpty) ...[
            _sectionLabel('vocabulary.examples'.tr(), isDark),
            const SizedBox(height: 6),
            ...t.examples
                .take(2)
                .map(
                  (ex) => Padding(
                    padding: const EdgeInsets.only(bottom: AppSpacing.xs),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          '• ',
                          style: TextStyle(
                            color: Theme.of(context).colorScheme.primary,
                          ),
                        ),
                        Expanded(
                          child: Text(
                            ex,
                            style: Theme.of(context).textTheme.bodySmall
                                ?.copyWith(
                                  fontStyle: FontStyle.italic,
                                  color: isDark
                                      ? AppColors.textOnDarkSecondary
                                      : Theme.of(context).colorScheme.onSurface,
                                  height: 1.45,
                                ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
            const SizedBox(height: AppSpacing.md),
          ],

          // Context sentence
          if (widget.contextSentence != null) ...[
            _sectionLabel('youtube.sentenceInVideo'.tr(), isDark),
            const SizedBox(height: AppSpacing.xs),
            Container(
              padding: const EdgeInsets.all(10),
              decoration: BoxDecoration(
                color: isDark
                    ? AppColors.textInverted.withValues(alpha: 0.05)
                    : AppColors.grey100,
                borderRadius: BorderRadius.circular(AppRadius.sm),
              ),
              child: _HighlightedSentence(
                sentence: widget.contextSentence!,
                word: t.word,
                isDark: isDark,
              ),
            ),
            const SizedBox(height: AppSpacing.lg),
          ],

          if (_saveError != null) ...[
            const SizedBox(height: 10),
            Text(
              _saveError!.resolve(),
              style: Theme.of(context).textTheme.bodySmall?.copyWith(
                color: Theme.of(context).colorScheme.error,
                fontWeight: FontWeight.w500,
              ),
            ),
          ],
          const SizedBox(height: AppSpacing.lg),
          // Action buttons
          Row(
            children: [
              Expanded(
                child: OutlinedButton(
                  onPressed: () => Navigator.pop(context),
                  style: OutlinedButton.styleFrom(
                    side: BorderSide(
                      color: isDark
                          ? AppColors.textInverted.withValues(alpha: 0.24)
                          : AppColors.grey300,
                    ),
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(AppRadius.md),
                    ),
                    padding: const EdgeInsets.symmetric(vertical: 13),
                  ),
                  child: Text('common.close'.tr()),
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: FilledButton.icon(
                  onPressed: (_isSavingWord || _isSavedWord)
                      ? null
                      : () => _quickSave(t),
                  icon: _isSavingWord
                      ? const SizedBox(
                          width: AppSpacing.lg,
                          height: AppSpacing.lg,
                          child: AppLoader(),
                        )
                      : Icon(
                          _isSavedWord
                              ? Icons.check_circle_rounded
                              : Icons.bookmark_add_rounded,
                          size: 16,
                        ),
                  label: Text(
                    _isSavingWord
                        ? 'youtube.saving'.tr()
                        : _isSavedWord
                        ? 'youtube.saved'.tr()
                        : 'youtube.saveWord'.tr(),
                  ),
                  style: FilledButton.styleFrom(
                    backgroundColor: _isSavedWord
                        ? context.status.success
                        : Theme.of(context).colorScheme.primary,
                    disabledBackgroundColor: _isSavedWord
                        ? context.status.success.withValues(alpha: 0.6)
                        : null,
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(AppRadius.md),
                    ),
                    padding: const EdgeInsets.symmetric(vertical: 13),
                  ),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _dragHandle(bool isDark) => Container(
    width: 36,
    height: 4,
    decoration: BoxDecoration(
      color: isDark
          ? AppColors.textInverted.withValues(alpha: 0.24)
          : AppColors.grey300,
      borderRadius: BorderRadius.circular(2),
    ),
  );

  Widget _sectionLabel(String text, bool isDark) => Text(
    text,
    style: Theme.of(context).textTheme.labelSmall?.copyWith(
      fontWeight: FontWeight.w700,
      color: isDark
          ? AppColors.textOnDarkMuted
          : Theme.of(context).colorScheme.onSurfaceVariant,
      letterSpacing: 0.5,
    ),
  );
}

class _HighlightedSentence extends StatelessWidget {
  final String sentence;
  final String word;
  final bool isDark;

  const _HighlightedSentence({
    required this.sentence,
    required this.word,
    required this.isDark,
  });

  @override
  Widget build(BuildContext context) {
    final lowerSentence = sentence.toLowerCase();
    final lowerWord = word.toLowerCase();
    final idx = lowerSentence.indexOf(lowerWord);

    if (idx < 0) {
      return Text(
        sentence,
        style: Theme.of(context).textTheme.bodySmall?.copyWith(
          height: 1.45,
          color: isDark
              ? AppColors.textOnDarkSecondary
              : Theme.of(context).colorScheme.onSurface,
        ),
      );
    }

    return RichText(
      text: TextSpan(
        style: Theme.of(context).textTheme.bodySmall?.copyWith(
          height: 1.45,
          color: isDark
              ? AppColors.textOnDarkSecondary
              : Theme.of(context).colorScheme.onSurface,
        ),
        children: [
          TextSpan(text: sentence.substring(0, idx)),
          TextSpan(
            text: sentence.substring(idx, idx + word.length),
            style: TextStyle(
              color: Theme.of(context).colorScheme.primary,
              fontWeight: FontWeight.w700,
            ),
          ),
          TextSpan(text: sentence.substring(idx + word.length)),
        ],
      ),
    );
  }
}
