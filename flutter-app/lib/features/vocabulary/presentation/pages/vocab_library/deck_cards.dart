part of '../vocab_library_page.dart';

/// The decks tab: topics, the learner's own decks and starting a review.
extension _DeckCards on _VocabLibraryPageState {
  Widget _buildLibraryRail(
    VocabProvider provider,
    List<FilterOption<_WordList>> options,
    Widget daily,
  ) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    return SingleChildScrollView(
      primary: false,
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.lg,
        vertical: AppSpacing.sm,
      ),
      child: Material(
        color: colors.surfaceContainerLow,
        borderRadius: BorderRadius.circular(AppRadius.lg),
        child: Padding(
          padding: const EdgeInsets.all(AppSpacing.md),
          child: Column(
            children: [
              Padding(
                padding: const EdgeInsets.symmetric(vertical: AppSpacing.md),
                child: Row(
                  children: [
                    AppIconTile(
                      icon: Icons.collections_bookmark_rounded,
                      size: 48,
                      color: colors.primary,
                    ),
                    const SizedBox(width: AppSpacing.md),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'vocabulary.library'.tr(),
                            style: theme.textTheme.titleMedium?.copyWith(
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                          if (!provider.isLoading)
                            Text(
                              'vocabulary.wordCount'.tr(
                                namedArgs: {
                                  'count': '${provider.words.length}',
                                },
                              ),
                              style: theme.textTheme.bodyMedium?.copyWith(
                                color: colors.onSurfaceVariant,
                              ),
                            ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
              for (final option in options)
                ListTile(
                  selected: _list == option.value,
                  selectedTileColor: colors.secondaryContainer,
                  selectedColor: colors.onSecondaryContainer,
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(AppRadius.md),
                  ),
                  leading: Icon(switch (option.value) {
                    _WordList.mine => Icons.bookmarks_rounded,
                    _WordList.suggested => Icons.auto_awesome_rounded,
                    _WordList.all => Icons.menu_book_rounded,
                  }),
                  title: Text(
                    option.label,
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                  onTap: () => _showList(option.value),
                ),
              daily,
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildTopicFlashcardsTab(BuildContext context) {
    final vocabProvider = Provider.of<VocabProvider>(context);
    final customDecks = vocabProvider.decks;
    return LayoutBuilder(
      builder: (context, box) {
        final scale = max(1.0, MediaQuery.textScalerOf(context).scale(16) / 16);
        SliverGridDelegate grid(double height) =>
            SliverGridDelegateWithFixedCrossAxisCount(
              crossAxisCount: max(
                1,
                ((box.maxWidth - 16) / (218 * scale)).floor(),
              ),
              crossAxisSpacing: 16,
              mainAxisSpacing: 16,
              mainAxisExtent: height * scale,
            );

        return CustomScrollView(
          semanticChildCount: _topics.length + customDecks.length + 1,
          slivers: [
            SliverToBoxAdapter(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(
                  AppSpacing.lg,
                  AppSpacing.lg,
                  AppSpacing.lg,
                  12,
                ),
                child: Text(
                  'vocabulary.systemTopicsHeader'.tr(),
                  style: Theme.of(context).textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.bold,
                  ),
                ),
              ),
            ),
            SliverPadding(
              padding: const EdgeInsets.symmetric(horizontal: AppSpacing.lg),
              sliver: SliverGrid.builder(
                gridDelegate: grid(184),
                itemCount: _topics.length,
                itemBuilder: (context, index) =>
                    _buildTopicCard(context, _topics[index]),
              ),
            ),
            SliverToBoxAdapter(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(
                  AppSpacing.lg,
                  24,
                  AppSpacing.lg,
                  12,
                ),
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Flexible(
                      child: Text(
                        'vocabulary.customDecksHeader'.tr(),
                        style: Theme.of(context).textTheme.titleMedium
                            ?.copyWith(fontWeight: FontWeight.bold),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                    IconButton(
                      icon: Icon(
                        Icons.add,
                        color: Theme.of(context).colorScheme.primary,
                      ),
                      onPressed: () =>
                          _showCreateDeckDialog(context, vocabProvider),
                    ),
                  ],
                ),
              ),
            ),
            SliverPadding(
              padding: const EdgeInsets.fromLTRB(
                AppSpacing.lg,
                0,
                AppSpacing.lg,
                AppSpacing.lg,
              ),
              sliver: SliverGrid(
                gridDelegate: grid(210),
                delegate: SliverChildBuilderDelegate(
                  (context, index) {
                    if (index == customDecks.length) {
                      return _buildCreateDeckCard(context, vocabProvider);
                    }
                    return _buildCustomDeckCard(
                      context,
                      customDecks[index],
                      vocabProvider,
                    );
                  },
                  childCount: customDecks.length + 1,
                  semanticIndexOffset: _topics.length,
                ),
              ),
            ),
          ],
        );
      },
    );
  }

  Widget _buildCustomDeckCard(
    BuildContext context,
    VocabularyDeck deck,
    VocabProvider vocabProvider,
  ) {
    final deckColor = deckColorFromHex(deck.color);

    return Container(
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(AppRadius.lg),
        gradient: deckGradient(deckColor),
        boxShadow: [
          BoxShadow(
            color: deckColor.withValues(alpha: 0.3),
            blurRadius: 10,
            offset: const Offset(0, 4),
          ),
        ],
      ),
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          borderRadius: BorderRadius.circular(AppRadius.lg),
          onLongPress: () =>
              _showDeleteDeckConfirmation(context, deck, vocabProvider),
          onTap: () => _startDeckStudy(context, deck),
          child: Stack(
            clipBehavior: Clip.antiAlias,
            children: [
              Positioned(
                top: -30,
                right: -30,
                child: Container(
                  width: 90,
                  height: 90,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    color: AppColors.textInverted.withValues(alpha: 0.1),
                  ),
                ),
              ),
              Positioned(
                right: -15,
                bottom: -15,
                child: Transform.rotate(
                  angle: -0.25,
                  child: Icon(
                    Icons.collections_bookmark_rounded,
                    size: 90,
                    color: AppColors.textInverted.withValues(alpha: 0.08),
                  ),
                ),
              ),
              Padding(
                padding: const EdgeInsets.all(AppSpacing.lg),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Container(
                          padding: const EdgeInsets.all(AppSpacing.sm),
                          decoration: BoxDecoration(
                            color: AppColors.textInverted.withValues(
                              alpha: 0.2,
                            ),
                            shape: BoxShape.circle,
                          ),
                          child: const Icon(
                            Icons.collections_bookmark_rounded,
                            color: AppColors.textInverted,
                            size: 24,
                          ),
                        ),
                        IconButton(
                          icon: const Icon(
                            Icons.delete_outline,
                            color: AppColors.textOnDarkSecondary,
                            size: 20,
                          ),
                          onPressed: () => _showDeleteDeckConfirmation(
                            context,
                            deck,
                            vocabProvider,
                          ),
                          constraints: TapTargetBox.applies(context)
                              ? const BoxConstraints(
                                  minWidth: 44,
                                  minHeight: 44,
                                )
                              : const BoxConstraints(),
                          padding: EdgeInsets.zero,
                        ),
                      ],
                    ),
                    const Spacer(),
                    Text(
                      deck.name,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                        color: AppColors.textInverted,
                        fontSize: 18,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      '${deck.itemCount} ${'vocabulary.wordsCount'.tr(args: [deck.itemCount.toString()])}',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: Theme.of(context).textTheme.bodySmall!.copyWith(
                        color: AppColors.textInverted.withValues(alpha: 0.8),
                        fontWeight: FontWeight.w500,
                      ),
                    ),
                    const SizedBox(height: 12),
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: AppSpacing.md,
                        vertical: 6,
                      ),
                      decoration: BoxDecoration(
                        color: AppColors.textInverted,
                        borderRadius: BorderRadius.circular(AppRadius.md),
                      ),
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Flexible(
                            child: Text(
                              'vocabulary.startLearning'.tr(),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: Theme.of(context).textTheme.bodySmall!
                                  .copyWith(
                                    color: deckColor,
                                    fontWeight: FontWeight.bold,
                                  ),
                            ),
                          ),
                          const SizedBox(width: 4),
                          Icon(
                            Icons.play_arrow_rounded,
                            color: deckColor,
                            size: 14,
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildCreateDeckCard(
    BuildContext context,
    VocabProvider vocabProvider,
  ) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return Container(
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(AppRadius.lg),
        border: Border.all(
          color: isDark
              ? Theme.of(context).colorScheme.outlineVariant
              : AppColors.grey300,
          width: 2,
          style: BorderStyle.solid,
        ),
      ),
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          borderRadius: BorderRadius.circular(AppRadius.lg),
          onTap: () => _showCreateDeckDialog(context, vocabProvider),
          child: Padding(
            padding: const EdgeInsets.all(AppSpacing.lg),
            child: Column(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                Icon(
                  Icons.add_rounded,
                  size: 40,
                  color: isDark
                      ? AppColors.textOnDarkMuted
                      : AppColors.textGrey,
                ),
                const SizedBox(height: 8),
                Text(
                  'vocabulary.createCustomDeck'.tr(),
                  textAlign: TextAlign.center,
                  style: TextStyle(
                    fontWeight: FontWeight.bold,
                    color: isDark
                        ? AppColors.textOnDarkSecondary
                        : AppColors.textDark,
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  void _showCreateDeckDialog(
    BuildContext context,
    VocabProvider vocabProvider,
  ) {
    showDialog<void>(
      context: context,
      builder: (_) => CreateDeckDialog(vocabProvider: vocabProvider),
    );
  }

  void _showDeleteDeckConfirmation(
    BuildContext context,
    VocabularyDeck deck,
    VocabProvider vocabProvider,
  ) {
    showDialog(
      context: context,
      builder: (context) {
        return AlertDialog(
          title: Text('vocabulary.deleteDeckTitle'.tr()),
          content: Text('vocabulary.deleteDeckPrompt'.tr(args: [deck.name])),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: Text('common.cancel'.tr()),
            ),
            ElevatedButton(
              style: ElevatedButton.styleFrom(
                backgroundColor: Theme.of(context).colorScheme.error,
                foregroundColor: Theme.of(context).colorScheme.onError,
              ),
              onPressed: () async {
                final success = await vocabProvider.deleteDeck(deck.id);
                if (context.mounted) {
                  Navigator.pop(context);
                  if (!success) {
                    AppNotifier.error(
                      vocabProvider.errorMessage ??
                          'vocabulary.deleteDeckFailed'.tr(),
                    );
                  }
                }
              },
              child: Text('common.delete'.tr()),
            ),
          ],
        );
      },
    );
  }

  /// Ask the user whether to study via quiz or flashcards.
  Future<_ReviewMode?> _chooseReviewMode(BuildContext context) {
    Widget option(
      BuildContext sheetContext,
      _ReviewMode mode,
      IconData icon,
      String title,
      String subtitle,
    ) => SheetTile(
      leading: AppIconTile(icon: icon, color: AppColors.primary, size: 44),
      title: title,
      subtitle: subtitle,
      trailing: const Icon(Icons.chevron_right_rounded),
      onTap: () => Navigator.of(sheetContext).pop(mode),
    );
    return showListSheet<_ReviewMode>(
      context,
      (sheetContext) => ListSheet(
        title: 'vocabQuiz.chooseMode'.tr(),
        children: [
          option(
            sheetContext,
            _ReviewMode.quiz,
            Icons.quiz_rounded,
            'vocabQuiz.modeQuizTitle'.tr(),
            'vocabQuiz.modeQuizSubtitle'.tr(),
          ),
          option(
            sheetContext,
            _ReviewMode.flashcards,
            Icons.style_rounded,
            'vocabQuiz.modeFlashcardTitle'.tr(),
            'vocabQuiz.modeFlashcardSubtitle'.tr(),
          ),
        ],
      ),
    );
  }

  /// Push the quiz screen with a route-owned provider started by [starter].
  void _launchQuiz(
    BuildContext context,
    Future<void> Function(QuizProvider) starter,
  ) {
    Navigator.push(
      context,
      MaterialPageRoute(
        builder: (_) => ChangeNotifierProvider(
          create: (_) => vocab_di.getIt<QuizProvider>(),
          child: QuizReviewScreen(sessionStarter: starter),
        ),
      ),
    );
  }

  Future<void> _startDeckStudy(
    BuildContext context,
    VocabularyDeck deck,
  ) async {
    final mode = await _chooseReviewMode(context);
    if (mode == null || !context.mounted) return;
    if (mode == _ReviewMode.quiz) {
      _launchQuiz(context, (p) => p.startDeckSession(deckId: deck.id));
      return;
    }

    final flashcardProvider = Provider.of<FlashcardProvider>(
      context,
      listen: false,
    );

    showDialog(
      context: context,
      barrierDismissible: false,
      builder: (context) => Center(child: AppLoader()),
    );

    try {
      await flashcardProvider.startDeckSession(deckId: deck.id);
      if (context.mounted) {
        Navigator.pop(context); // Dismiss loading dialog
        if (flashcardProvider.errorMessage != null) {
          AppNotifier.error(flashcardProvider.errorMessage!);
        } else {
          Navigator.push(
            context,
            MaterialPageRoute(
              builder: (_) => DeferredScreens.flashcardReview(),
            ),
          );
        }
      }
    } catch (e) {
      if (context.mounted) {
        Navigator.pop(context); // Dismiss loading dialog
        AppNotifier.error('vocabulary.startStudyFailed'.tr());
      }
    }
  }

  Widget _buildTopicCard(BuildContext context, _TopicConfig topic) {
    return Container(
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(AppRadius.lg),
        gradient: LinearGradient(
          colors: topic.gradient,
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        boxShadow: [
          BoxShadow(
            color: topic.gradient[0].withValues(alpha: 0.3),
            blurRadius: 10,
            offset: const Offset(0, 4),
          ),
        ],
      ),
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          borderRadius: BorderRadius.circular(AppRadius.lg),
          onTap: () => _startTopicStudy(context, topic),
          child: Stack(
            clipBehavior: Clip.antiAlias,
            children: [
              Positioned(
                top: -30,
                right: -30,
                child: Container(
                  width: 90,
                  height: 90,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    color: AppColors.textInverted.withValues(alpha: 0.1),
                  ),
                ),
              ),
              Positioned(
                right: -15,
                bottom: -15,
                child: Transform.rotate(
                  angle: -0.25,
                  child: Icon(
                    topic.icon,
                    size: 90,
                    color: AppColors.textInverted.withValues(alpha: 0.16),
                  ),
                ),
              ),
              Padding(
                padding: const EdgeInsets.all(AppSpacing.lg),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Spacer(),
                    Text(
                      topic.titleKey.tr(),
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                        color: AppColors.textInverted,
                        fontSize: 20,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      topic.subtitleKey.tr(),
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: Theme.of(context).textTheme.bodySmall!.copyWith(
                        color: AppColors.textInverted.withValues(alpha: 0.8),
                        fontWeight: FontWeight.w500,
                      ),
                    ),
                    const SizedBox(height: 12),
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: AppSpacing.md,
                        vertical: 6,
                      ),
                      decoration: BoxDecoration(
                        color: AppColors.textInverted,
                        borderRadius: BorderRadius.circular(AppRadius.md),
                      ),
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Flexible(
                            child: Text(
                              'vocabulary.startLearning'.tr(),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: Theme.of(context).textTheme.bodySmall!
                                  .copyWith(
                                    color: topic.gradient[0],
                                    fontWeight: FontWeight.bold,
                                  ),
                            ),
                          ),
                          const SizedBox(width: 4),
                          Icon(
                            Icons.play_arrow_rounded,
                            color: topic.gradient[0],
                            size: 14,
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Future<void> _startTopicStudy(
    BuildContext context,
    _TopicConfig topic,
  ) async {
    final mode = await _chooseReviewMode(context);
    if (mode == null || !context.mounted) return;
    if (mode == _ReviewMode.quiz) {
      _launchQuiz(context, (p) => p.startTopicSession(tag: topic.tag));
      return;
    }

    final flashcardProvider = Provider.of<FlashcardProvider>(
      context,
      listen: false,
    );

    showDialog(
      context: context,
      barrierDismissible: false,
      builder: (context) => Center(child: AppLoader()),
    );

    try {
      await flashcardProvider.startTopicSession(tag: topic.tag);
      if (context.mounted) {
        Navigator.pop(context); // Dismiss loading dialog
        if (flashcardProvider.errorMessage != null) {
          AppNotifier.error(flashcardProvider.errorMessage!);
        } else {
          Navigator.push(
            context,
            MaterialPageRoute(
              builder: (_) => DeferredScreens.flashcardReview(),
            ),
          );
        }
      }
    } catch (e) {
      if (context.mounted) {
        Navigator.pop(context); // Dismiss loading dialog
        AppNotifier.error('vocabulary.startStudyFailed'.tr());
      }
    }
  }
}

class _TopicConfig {
  final String titleKey;
  final String tag;
  final String subtitleKey;
  final IconData icon;
  final List<Color> gradient;

  const _TopicConfig({
    required this.titleKey,
    required this.tag,
    required this.subtitleKey,
    required this.icon,
    required this.gradient,
  });
}

const List<_TopicConfig> _topics = [
  _TopicConfig(
    titleKey: 'vocabulary.topicGeneral',
    tag: 'general',
    subtitleKey: 'vocabulary.topicGeneralSubtitle',
    icon: Icons.hearing_rounded,
    gradient: [Color(0xFF4F46E5), Color(0xFF7C3AED)],
  ),
  _TopicConfig(
    titleKey: 'vocabulary.topicTravel',
    tag: 'travel',
    subtitleKey: 'vocabulary.topicTravelSubtitle',
    icon: Icons.flight_takeoff_rounded,
    gradient: [Color(0xFFF97316), Color(0xFFFACC15)],
  ),
  _TopicConfig(
    titleKey: 'vocabulary.topicBusiness',
    tag: 'business',
    subtitleKey: 'vocabulary.topicBusinessSubtitle',
    icon: Icons.business_center_rounded,
    gradient: [Color(0xFF0F766E), Color(0xFF14B8A6)],
  ),
  _TopicConfig(
    titleKey: 'vocabulary.topicDailyLife',
    tag: 'daily',
    subtitleKey: 'vocabulary.topicDailyLifeSubtitle',
    icon: Icons.coffee_rounded,
    gradient: [Color(0xFF9333EA), Color(0xFFEC4899)],
  ),
  _TopicConfig(
    titleKey: 'vocabulary.topicScience',
    tag: 'science',
    subtitleKey: 'vocabulary.topicScienceSubtitle',
    icon: Icons.science_rounded,
    gradient: [Color(0xFF06B6D4), Color(0xFF3B82F6)],
  ),
  _TopicConfig(
    titleKey: 'vocabulary.topicTechnology',
    tag: 'technology',
    subtitleKey: 'vocabulary.topicTechnologySubtitle',
    icon: Icons.devices_rounded,
    gradient: [Color(0xFF475569), Color(0xFF1E293B)],
  ),
];
