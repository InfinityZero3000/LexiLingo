import 'package:lexilingo_app/features/recommendations/recommendation_section.dart';
import 'package:phosphor_flutter/phosphor_flutter.dart';
import 'package:lexilingo_app/core/widgets/app_icon_tile.dart';
import 'package:lexilingo_app/core/widgets/tap_target.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'dart:async';
import 'dart:math';
import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/widgets/widgets.dart';
import 'package:lexilingo_app/core/widgets/app_back_button.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/vocab_provider.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocab_word.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/vocab_word_detail_sheet.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/all_words_view.dart';
import 'package:lexilingo_app/features/vocabulary/data/datasources/vocabulary_remote_datasource.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/flashcard_provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/screens/flashcard_review_screen.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/quiz_provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/screens/quiz_review_screen.dart';
import 'package:lexilingo_app/features/vocabulary/vocabulary_di.dart'
    as vocab_di;
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

/// Review modes offered before launching a deck/topic study session.
enum _ReviewMode { quiz, flashcards }

class VocabLibraryPage extends StatefulWidget {
  const VocabLibraryPage({super.key});

  @override
  State<VocabLibraryPage> createState() => _VocabLibraryPageState();
}

class _VocabLibraryPageState extends State<VocabLibraryPage> {
  final TextEditingController _searchController = TextEditingController();
  late final Timer _pollTimer;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _checkRevision());
    _pollTimer = Timer.periodic(
      const Duration(seconds: 15),
      (_) => _checkRevision(),
    );
  }

  void _checkRevision() {
    if (!mounted ||
        WidgetsBinding.instance.lifecycleState != AppLifecycleState.resumed ||
        ModalRoute.of(context)?.isCurrent != true) {
      return;
    }
    unawaited(context.read<VocabProvider>().checkRevision());
  }

  @override
  void dispose() {
    _pollTimer.cancel();
    _searchController.dispose();
    super.dispose();
  }

  bool _showAllWords = false;
  bool _allWordsOpened = false;

  void _setShowAllWords(bool value) => setState(() {
    _showAllWords = value;
    _allWordsOpened |= value;
  });

  static const Map<String, String> _tagLabelKeys = {
    'general': 'vocabulary.topicGeneral',
    'travel': 'vocabulary.topicTravel',
    'business': 'vocabulary.topicBusiness',
    'daily': 'vocabulary.topicDailyLife',
    'science': 'vocabulary.topicScience',
    'technology': 'vocabulary.topicTechnology',
    'ielts': 'vocabulary.tagIelts',
    'academic': 'vocabulary.tagAcademic',
    'health': 'vocabulary.tagHealth',
    'food': 'vocabulary.tagFood',
    'sports': 'vocabulary.tagSports',
    'daily_life': 'vocabulary.topicDailyLife',
    'government': 'vocabulary.tagGovernment',
    'economics': 'vocabulary.tagEconomics',
    'education': 'vocabulary.tagEducation',
    'lesson': 'vocabulary.tagLesson',
    'philosophy': 'vocabulary.tagPhilosophy',
    'basic_200': 'vocabulary.tagBasic200',
    'nature': 'vocabulary.tagNature',
    'core-vocab': 'vocabulary.tagCore',
    'society': 'vocabulary.tagSociety',
    'history': 'vocabulary.tagHistory',
  };

  // Pipeline bookkeeping tags, not topics a learner would filter by.
  static const Set<String> _internalTags = {'auto', 'crawl', 'seed'};

  @override
  Widget build(BuildContext context) {
    final vocabProvider = Provider.of<VocabProvider>(context);
    final List<VocabWord> words = vocabProvider.filteredWords;

    return DefaultTabController(
      length: 2,
      child: Scaffold(
        appBar: AppBar(
          title: Text('vocabulary.library'.tr()),
          centerTitle: true,
          leading: AppBackButton(
            onPressed: () => Navigator.pop(context),
            icon: Icons.arrow_back_ios,
            color: AppColorRoles.primary(
              Theme.of(context).brightness == Brightness.dark,
            ),
          ),
          actions: [
            const RecommendationSection(RecSurface.vocab, launcher: true),
            TapTarget(
              onTap: () => _showAddWordDialog(context, vocabProvider),
              child: Container(
                margin: const EdgeInsets.only(right: AppSpacing.lg),
                child: Icon(
                  Icons.add_circle,
                  color: Theme.of(context).colorScheme.primary,
                  size: 28,
                ),
              ),
            ),
          ],
          bottom: TabBar(
            indicatorColor: Theme.of(context).colorScheme.primary,
            labelColor: Theme.of(context).colorScheme.primary,
            unselectedLabelColor: AppColors.grey500,
            labelStyle: const TextStyle(fontWeight: FontWeight.bold),
            tabs: [
              Tab(
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    const Icon(Icons.list_alt_rounded, size: 20),
                    const SizedBox(width: 8),
                    Flexible(
                      child: Text(
                        'vocabulary.tabWords'.tr(),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                  ],
                ),
              ),
              Tab(
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    const Icon(Icons.style_outlined, size: 20),
                    const SizedBox(width: 8),
                    Flexible(
                      child: Text(
                        'vocabulary.tabTopics'.tr(),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
        body: ContentWidth(
          child: TabBarView(
            children: [
              // Tab 1: Words — the learner's own, or every word in the library
              Column(
                children: [
                  Padding(
                    padding: const EdgeInsets.fromLTRB(
                      AppSpacing.lg,
                      AppSpacing.sm,
                      AppSpacing.lg,
                      0,
                    ),
                    child: SegmentedTabs<bool>(
                      options: [
                        FilterOption(
                          value: false,
                          label: 'vocabulary.myWords'.tr(),
                        ),
                        FilterOption(
                          value: true,
                          label: 'vocabulary.allWords'.tr(),
                        ),
                      ],
                      selected: _showAllWords,
                      onChanged: _setShowAllWords,
                    ),
                  ),
                  Expanded(
                    child: IndexedStack(
                      index: _showAllWords ? 1 : 0,
                      children: [
                        Column(
                          children: [
                            // Search Bar
                            Padding(
                              padding: const EdgeInsets.symmetric(
                                horizontal: AppSpacing.lg,
                                vertical: AppSpacing.sm,
                              ),
                              child: Container(
                                height: 48,
                                decoration: BoxDecoration(
                                  color: Theme.of(
                                    context,
                                  ).colorScheme.surfaceContainerHighest,
                                  borderRadius: BorderRadius.circular(
                                    AppRadius.md,
                                  ),
                                  boxShadow: [
                                    BoxShadow(
                                      color: AppColors.slate900.withValues(
                                        alpha: 0.05,
                                      ),
                                      blurRadius: 2,
                                    ),
                                  ],
                                ),
                                child: Row(
                                  children: [
                                    Padding(
                                      padding: const EdgeInsets.only(
                                        left: AppSpacing.md,
                                        right: AppSpacing.sm,
                                      ),
                                      child: Icon(
                                        Icons.search,
                                        color: Theme.of(
                                          context,
                                        ).colorScheme.onSurfaceVariant,
                                      ),
                                    ),
                                    Expanded(
                                      child: TextField(
                                        controller: _searchController,
                                        decoration: InputDecoration(
                                          hintText:
                                              'vocabulary.searchPlaceholder'
                                                  .tr(),
                                          border: InputBorder.none,
                                          hintStyle: TextStyle(
                                            color: Theme.of(
                                              context,
                                            ).colorScheme.onSurfaceVariant,
                                          ),
                                        ),
                                      ),
                                    ),
                                  ],
                                ),
                              ),
                            ),

                            // Filters
                            _buildTopicFilterBar(context, vocabProvider),

                            // Words Header
                            Padding(
                              padding: const EdgeInsets.symmetric(
                                horizontal: AppSpacing.lg,
                                vertical: AppSpacing.sm,
                              ),
                              child: Row(
                                mainAxisAlignment:
                                    MainAxisAlignment.spaceBetween,
                                children: [
                                  Flexible(
                                    child: Text(
                                      vocabProvider.selectedTag == null
                                          ? 'vocabulary.recentWordsHeader'.tr()
                                          : _tagLabel(
                                              vocabProvider.selectedTag!,
                                            ).toUpperCase(),
                                      style: Theme.of(context)
                                          .textTheme
                                          .bodySmall
                                          ?.copyWith(
                                            fontWeight: FontWeight.bold,
                                            letterSpacing: 1.2,
                                            color: Theme.of(
                                              context,
                                            ).colorScheme.onSurfaceVariant,
                                          ),
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                    ),
                                  ),
                                  if (!vocabProvider.isLoading)
                                    Text(
                                      'vocabulary.wordCount'.tr(
                                        namedArgs: {'count': '${words.length}'},
                                      ),
                                      style: Theme.of(context)
                                          .textTheme
                                          .bodySmall
                                          ?.copyWith(
                                            color: Theme.of(
                                              context,
                                            ).colorScheme.onSurfaceVariant,
                                          ),
                                    ),
                                ],
                              ),
                            ),

                            // List
                            Expanded(
                              child: vocabProvider.isLoading
                                  ? _buildSkeletonList()
                                  : words.isEmpty
                                  ? EmptyStateWidget(
                                      icon: Icons.library_books_outlined,
                                      title: 'emptyState.noVocabulary'.tr(),
                                      description: 'emptyState.noVocabularyDesc'
                                          .tr(),
                                      actionLabel: 'vocabulary.browseAllWords'
                                          .tr(),
                                      onAction: () => _setShowAllWords(true),
                                      iconColor: AppColors.greenSuccessBright,
                                    )
                                  : RefreshIndicator(
                                      onRefresh: () =>
                                          vocabProvider.loadWords(),
                                      child: ListView.builder(
                                        padding: const EdgeInsets.all(
                                          AppSpacing.lg,
                                        ),
                                        itemCount: words.length,
                                        itemBuilder: (context, index) {
                                          final word = words[index];
                                          return _buildWordCard(context, word);
                                        },
                                      ),
                                    ),
                            ),
                          ],
                        ),
                        _allWordsOpened
                            ? AllWordsView(
                                revision: _showAllWords
                                    ? vocabProvider.revision
                                    : null,
                                dataSource: vocab_di
                                    .getIt<VocabularyRemoteDataSource>(),
                              )
                            : const SizedBox.shrink(),
                      ],
                    ),
                  ),
                ],
              ),
              // Tab 2: Topics
              _buildTopicFlashcardsTab(context),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildTopicFlashcardsTab(BuildContext context) {
    final vocabProvider = Provider.of<VocabProvider>(context);
    final customDecks = vocabProvider.decks;

    return SingleChildScrollView(
      padding: const EdgeInsets.all(AppSpacing.lg),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Section 1: System Topics Header
          Text(
            'vocabulary.systemTopicsHeader'.tr(),
            style: Theme.of(
              context,
            ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 12),

          // Grid for system topics
          GridView.builder(
            shrinkWrap: true,
            physics: const NeverScrollableScrollPhysics(),
            gridDelegate: const SliverGridDelegateWithMaxCrossAxisExtent(
              maxCrossAxisExtent: 300,
              crossAxisSpacing: 16,
              mainAxisSpacing: 16,
              mainAxisExtent: 210,
            ),
            itemCount: _topics.length,
            itemBuilder: (context, index) {
              final topic = _topics[index];
              return _buildTopicCard(context, topic);
            },
          ),

          const SizedBox(height: 24),

          // Section 2: Custom Decks Header
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Flexible(
                child: Text(
                  'vocabulary.customDecksHeader'.tr(),
                  style: Theme.of(context).textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.bold,
                  ),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              IconButton(
                icon: Icon(
                  Icons.add,
                  color: Theme.of(context).colorScheme.primary,
                ),
                onPressed: () => _showCreateDeckDialog(context, vocabProvider),
              ),
            ],
          ),
          const SizedBox(height: 12),

          // Grid for custom decks
          GridView.builder(
            shrinkWrap: true,
            physics: const NeverScrollableScrollPhysics(),
            gridDelegate: const SliverGridDelegateWithMaxCrossAxisExtent(
              maxCrossAxisExtent: 300,
              crossAxisSpacing: 16,
              mainAxisSpacing: 16,
              mainAxisExtent: 210,
            ),
            itemCount: customDecks.length + 1, // +1 for the "Create Deck" card
            itemBuilder: (context, index) {
              if (index == customDecks.length) {
                return _buildCreateDeckCard(context, vocabProvider);
              }
              final deck = customDecks[index];
              return _buildCustomDeckCard(context, deck, vocabProvider);
            },
          ),
        ],
      ),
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
                          Text(
                            'vocabulary.startLearning'.tr(),
                            style: Theme.of(context).textTheme.bodySmall!
                                .copyWith(
                                  color: deckColor,
                                  fontWeight: FontWeight.bold,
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
    return showModalBottomSheet<_ReviewMode>(
      context: context,
      backgroundColor: Theme.of(context).scaffoldBackgroundColor,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(AppRadius.xl)),
      ),
      builder: (sheetContext) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const SizedBox(height: 8),
            Padding(
              padding: const EdgeInsets.fromLTRB(
                20,
                AppSpacing.md,
                20,
                AppSpacing.xs,
              ),
              child: Align(
                alignment: Alignment.centerLeft,
                child: Text(
                  'vocabQuiz.chooseMode'.tr(),
                  style: const TextStyle(
                    fontSize: 18,
                    fontWeight: FontWeight.bold,
                  ),
                ),
              ),
            ),
            ListTile(
              leading: Icon(
                Icons.quiz_rounded,
                color: Theme.of(context).colorScheme.primary,
              ),
              title: Text('vocabQuiz.modeQuizTitle'.tr()),
              subtitle: Text('vocabQuiz.modeQuizSubtitle'.tr()),
              onTap: () => Navigator.of(sheetContext).pop(_ReviewMode.quiz),
            ),
            ListTile(
              leading: Icon(
                Icons.style_rounded,
                color: Theme.of(context).colorScheme.primary,
              ),
              title: Text('vocabQuiz.modeFlashcardTitle'.tr()),
              subtitle: Text('vocabQuiz.modeFlashcardSubtitle'.tr()),
              onTap: () =>
                  Navigator.of(sheetContext).pop(_ReviewMode.flashcards),
            ),
            const SizedBox(height: 12),
          ],
        ),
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
      builder: (context) => Center(
        child: CircularProgressIndicator(
          valueColor: AlwaysStoppedAnimation<Color>(
            Theme.of(context).colorScheme.primary,
          ),
        ),
      ),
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
            MaterialPageRoute(builder: (_) => const FlashcardReviewScreen()),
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
                      style: const TextStyle(
                        color: AppColors.textInverted,
                        fontSize: 20,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      topic.subtitleKey.tr(),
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
                          Text(
                            'vocabulary.startLearning'.tr(),
                            style: Theme.of(context).textTheme.bodySmall!
                                .copyWith(
                                  color: topic.gradient[0],
                                  fontWeight: FontWeight.bold,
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
      builder: (context) => Center(
        child: CircularProgressIndicator(
          valueColor: AlwaysStoppedAnimation<Color>(
            Theme.of(context).colorScheme.primary,
          ),
        ),
      ),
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
            MaterialPageRoute(builder: (_) => const FlashcardReviewScreen()),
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

  Widget _buildTopicFilterBar(
    BuildContext context,
    VocabProvider vocabProvider,
  ) {
    final availableTags = vocabProvider.availableTags;
    final selectedTag = vocabProvider.selectedTag;

    return SizedBox(
      height: 44,
      child: ListView(
        scrollDirection: Axis.horizontal,
        padding: const EdgeInsets.symmetric(horizontal: AppSpacing.lg),
        children: [
          _buildFilterChip(
            'vocabulary.filterAll'.tr(),
            selectedTag == null,
            onTap: () => vocabProvider.setTagFilter(null),
          ),
          ...availableTags.where((tag) => !_internalTags.contains(tag)).map((
            tag,
          ) {
            return Padding(
              padding: const EdgeInsets.only(left: AppSpacing.sm),
              child: _buildFilterChip(
                _tagLabel(tag),
                selectedTag == tag,
                onTap: () =>
                    vocabProvider.setTagFilter(selectedTag == tag ? null : tag),
              ),
            );
          }),
        ],
      ),
    );
  }

  String _tagLabel(String tag) {
    final key = _tagLabelKeys[tag];
    return key == null ? _capitalizeTag(tag) : key.tr();
  }

  String _capitalizeTag(String tag) =>
      tag.isEmpty ? tag : tag[0].toUpperCase() + tag.substring(1);

  Widget _buildFilterChip(
    String label,
    bool isSelected, {
    VoidCallback? onTap,
  }) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return GestureDetector(
      onTap: onTap,
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 180),
        padding: const EdgeInsets.symmetric(
          horizontal: 14,
          vertical: AppSpacing.sm,
        ),
        decoration: BoxDecoration(
          color: isSelected
              ? Theme.of(context).colorScheme.primary
              : (isDark
                    ? AppColors.textInverted.withValues(alpha: 0.06)
                    : AppColors.grey100),
          borderRadius: BorderRadius.circular(AppRadius.lg),
        ),
        child: Text(
          label,
          style: Theme.of(context).textTheme.bodySmall!.copyWith(
            color: isSelected
                ? AppColors.textInverted
                : (isDark ? AppColors.textOnDarkSecondary : AppColors.textDark),
            fontWeight: isSelected ? FontWeight.w600 : FontWeight.normal,
          ),
        ),
      ),
    );
  }

  Widget _buildWordCard(BuildContext context, VocabWord vocabWord) {
    final colorScheme = Theme.of(context).colorScheme;
    final word = vocabWord.word;
    final ipa = vocabWord.pronunciation ?? '';
    final locale = Localizations.localeOf(context).languageCode;
    final def =
        vocabWord.definitionIn(locale) ??
        vocabWord.gloss(locale) ??
        vocabWord.definition;
    return Container(
      margin: const EdgeInsets.only(bottom: AppSpacing.md),
      decoration: BoxDecoration(
        color: colorScheme.surface,
        borderRadius: BorderRadius.circular(AppRadius.md),
        boxShadow: [
          BoxShadow(
            color: AppColors.slate900.withValues(alpha: 0.05),
            blurRadius: 4,
            offset: const Offset(0, 2),
          ),
        ],
        border: Border.all(color: Colors.transparent),
      ),
      child: Material(
        color: Colors.transparent,
        borderRadius: BorderRadius.circular(AppRadius.md),
        child: InkWell(
          borderRadius: BorderRadius.circular(AppRadius.md),
          onTap: () => showVocabWordDetail(context, vocabWord),
          child: Padding(
            padding: const EdgeInsets.all(AppSpacing.md),
            child: Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Expanded(
                  child: Row(
                    children: [
                      AppIconTile(
                        icon: PhosphorIconsFill.bookOpenText,
                        color: colorScheme.primary,
                        size: 48,
                      ),
                      const SizedBox(width: 16),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Row(
                              crossAxisAlignment: CrossAxisAlignment.baseline,
                              textBaseline: TextBaseline.alphabetic,
                              children: [
                                Text(
                                  word,
                                  style: const TextStyle(
                                    fontWeight: FontWeight.bold,
                                    fontSize: 18,
                                  ),
                                ),
                                if (ipa.isNotEmpty) ...[
                                  const SizedBox(width: 8),
                                  Text(
                                    ipa,
                                    style: Theme.of(context)
                                        .textTheme
                                        .bodySmall!
                                        .copyWith(
                                          color: Theme.of(context)
                                              .colorScheme
                                              .primary
                                              .withValues(alpha: 0.7),
                                        ),
                                  ),
                                ],
                              ],
                            ),
                            const SizedBox(height: 4),
                            Builder(
                              builder: (context) {
                                final displayDef = def.isEmpty
                                    ? 'vocabulary.noDefinitionYet'.tr()
                                    : def;
                                return Text(
                                  displayDef,
                                  maxLines: 2,
                                  overflow: TextOverflow.ellipsis,
                                  style: Theme.of(context).textTheme.bodyMedium!
                                      .copyWith(
                                        color: def.isEmpty
                                            ? Theme.of(context)
                                                  .colorScheme
                                                  .onSurfaceVariant
                                                  .withValues(alpha: 0.45)
                                            : Theme.of(
                                                context,
                                              ).colorScheme.onSurfaceVariant,
                                        fontStyle: def.isEmpty
                                            ? FontStyle.italic
                                            : FontStyle.normal,
                                      ),
                                );
                              },
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                ),
                Icon(
                  Icons.chevron_right,
                  color: colorScheme.onSurfaceVariant.withValues(alpha: 0.5),
                  size: 20,
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  void _showAddWordDialog(BuildContext context, VocabProvider provider) {
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (_) => _AddWordSheet(provider: provider),
    );
  }

  Widget _buildSkeletonList() {
    return ListView.builder(
      padding: const EdgeInsets.all(AppSpacing.lg),
      itemCount: 6,
      itemBuilder: (context, index) => const SkeletonVocabCard(),
    );
  }
}

// ─── Add Word Bottom Sheet ────────────────────────────────────────────────────

class _AddWordSheet extends StatefulWidget {
  final VocabProvider provider;
  const _AddWordSheet({required this.provider});

  @override
  State<_AddWordSheet> createState() => _AddWordSheetState();
}

class _AddWordSheetState extends State<_AddWordSheet> {
  final _wordController = TextEditingController();
  final _defController = TextEditingController();
  final _exampleController = TextEditingController();

  Timer? _debounce;
  bool _isLooking = false;
  bool? _wordFound; // null = not checked, true = found, false = not found
  String? _ipa;
  String? _audioUrl;
  String? _partOfSpeech;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    _wordController.addListener(_onWordChanged);
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _wordController.dispose();
    _defController.dispose();
    _exampleController.dispose();
    super.dispose();
  }

  void _onWordChanged() {
    final text = _wordController.text.trim();
    if (text.isEmpty) {
      setState(() {
        _wordFound = null;
        _ipa = null;
        _audioUrl = null;
        _partOfSpeech = null;
        _isLooking = false;
      });
      _debounce?.cancel();
      return;
    }

    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 700), () async {
      setState(() => _isLooking = true);
      final result = await widget.provider.lookupWord(text);
      if (!mounted || _wordController.text.trim() != text) return;
      setState(() {
        _isLooking = false;
        _wordFound = result.found;
        _ipa = result.pronunciation;
        _audioUrl = result.audioUrl;
        _partOfSpeech = result.partOfSpeech;
        // Auto-fill if fields are empty
        if (result.found) {
          if (_defController.text.isEmpty && result.definition != null) {
            _defController.text = result.definition!;
          }
          if (_exampleController.text.isEmpty && result.example != null) {
            _exampleController.text = result.example!;
          }
        }
      });
    });
  }

  Future<void> _save() async {
    final word = _wordController.text.trim();
    final def = _defController.text.trim();
    if (word.isEmpty || def.isEmpty) return;

    setState(() => _saving = true);
    final ok = await widget.provider.addWord(
      word,
      def,
      pronunciation: _ipa,
      audioUrl: _audioUrl,
      example: _exampleController.text.trim().isEmpty
          ? null
          : _exampleController.text.trim(),
      partOfSpeech: _partOfSpeech,
    );
    if (!mounted) return;
    setState(() => _saving = false);

    if (ok) {
      Navigator.pop(context);
    } else {
      AppNotifier.error(
        widget.provider.errorMessage ?? 'vocabulary.failedToSaveWord'.tr(),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final bottomPadding = MediaQuery.of(context).viewInsets.bottom;

    return Container(
      decoration: BoxDecoration(
        color: cs.surface,
        borderRadius: const BorderRadius.vertical(
          top: Radius.circular(AppRadius.xl),
        ),
      ),
      padding: EdgeInsets.fromLTRB(
        AppSpacing.xl,
        AppSpacing.lg,
        AppSpacing.xl,
        AppSpacing.xl + bottomPadding,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Drag handle
          Center(
            child: Container(
              width: 40,
              height: 4,
              margin: const EdgeInsets.only(bottom: 20),
              decoration: BoxDecoration(
                color: cs.onSurfaceVariant.withValues(alpha: 0.3),
                borderRadius: BorderRadius.circular(2),
              ),
            ),
          ),

          // Title
          Text(
            'vocabulary.addNewWord'.tr(),
            style: Theme.of(context).textTheme.titleLarge!.copyWith(
              fontWeight: FontWeight.bold,
              color: cs.onSurface,
            ),
          ),
          const SizedBox(height: 20),

          // Word field + spell-check indicator
          TextField(
            controller: _wordController,
            autofocus: true,
            textCapitalization: TextCapitalization.none,
            style: Theme.of(
              context,
            ).textTheme.bodyLarge!.copyWith(color: cs.onSurface),
            decoration: InputDecoration(
              labelText: 'vocabulary.wordLabel'.tr(),
              hintText: 'vocabulary.wordInputHint'.tr(),
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(AppRadius.md),
              ),
              prefixIcon: const Icon(Icons.abc_rounded),
              suffixIcon: _buildWordStatus(),
            ),
          ),

          // IPA + part-of-speech row
          if (_ipa != null || _partOfSpeech != null) ...[
            const SizedBox(height: 10),
            Row(
              children: [
                if (_ipa != null)
                  _InfoChip(
                    icon: Icons.record_voice_over_outlined,
                    label: _ipa!,
                    color: Theme.of(context).colorScheme.primary,
                  ),
                if (_ipa != null && _partOfSpeech != null)
                  const SizedBox(width: 8),
                if (_partOfSpeech != null)
                  _InfoChip(
                    icon: Icons.label_outline,
                    label: _partOfSpeech!,
                    color: isDark ? AppColors.teal : AppColors.teal,
                  ),
              ],
            ),
          ],

          const SizedBox(height: 16),

          // Definition field
          TextField(
            controller: _defController,
            maxLines: 3,
            style: Theme.of(
              context,
            ).textTheme.bodyLarge!.copyWith(color: cs.onSurface),
            decoration: InputDecoration(
              labelText: 'vocabulary.definition'.tr(),
              hintText: 'vocabulary.definitionHint'.tr(),
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(AppRadius.md),
              ),
              prefixIcon: const Padding(
                padding: EdgeInsets.only(bottom: 40),
                child: Icon(Icons.menu_book_outlined),
              ),
            ),
          ),

          const SizedBox(height: 16),

          // Example field
          TextField(
            controller: _exampleController,
            maxLines: 2,
            style: Theme.of(
              context,
            ).textTheme.bodyLarge!.copyWith(color: cs.onSurface),
            decoration: InputDecoration(
              labelText: 'vocabulary.exampleSentenceLabel'.tr(),
              hintText: 'vocabulary.exampleSentenceHint'.tr(),
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(AppRadius.md),
              ),
              prefixIcon: const Padding(
                padding: EdgeInsets.only(bottom: AppSpacing.xl),
                child: Icon(Icons.format_quote_outlined),
              ),
            ),
          ),

          const SizedBox(height: 24),

          // Action buttons
          Row(
            children: [
              Expanded(
                child: TextButton(
                  onPressed: () => Navigator.pop(context),
                  child: Text('common.cancel'.tr()),
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                flex: 2,
                child: ElevatedButton(
                  onPressed: _saving ? null : _save,
                  style: ElevatedButton.styleFrom(
                    backgroundColor: Theme.of(context).colorScheme.primary,
                    foregroundColor: Theme.of(context).colorScheme.onPrimary,
                    padding: const EdgeInsets.symmetric(
                      vertical: AppSpacing.lg,
                    ),
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(AppRadius.md),
                    ),
                  ),
                  child: _saving
                      ? const SizedBox(
                          width: 20,
                          height: 20,
                          child: CircularProgressIndicator(
                            strokeWidth: 2,
                            color: AppColors.textInverted,
                          ),
                        )
                      : Text(
                          'vocabulary.saveWord'.tr(),
                          style: Theme.of(context).textTheme.bodyLarge!
                              .copyWith(fontWeight: FontWeight.bold),
                        ),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget? _buildWordStatus() {
    if (_isLooking) {
      return const Padding(
        padding: EdgeInsets.all(AppSpacing.md),
        child: SizedBox(
          width: 20,
          height: 20,
          child: CircularProgressIndicator(strokeWidth: 2),
        ),
      );
    }
    if (_wordFound == true) {
      return Icon(Icons.check_circle_rounded, color: context.status.success);
    }
    if (_wordFound == false) {
      return Tooltip(
        message: 'vocabulary.wordNotFound'.tr(),
        child: Icon(Icons.warning_amber_rounded, color: AppColors.goldDark),
      );
    }
    return null;
  }
}

class _InfoChip extends StatelessWidget {
  final IconData icon;
  final String label;
  final Color color;
  const _InfoChip({
    required this.icon,
    required this.label,
    required this.color,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.1),
        borderRadius: BorderRadius.circular(AppRadius.lg),
        border: Border.all(color: color.withValues(alpha: 0.25)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 14, color: color),
          const SizedBox(width: 5),
          Text(
            label,
            style: Theme.of(context).textTheme.bodyMedium!.copyWith(
              color: color,
              fontWeight: FontWeight.w600,
            ),
          ),
        ],
      ),
    );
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

@visibleForTesting
class CreateDeckDialog extends StatefulWidget {
  const CreateDeckDialog({super.key, required this.vocabProvider});

  final VocabProvider vocabProvider;

  @override
  State<CreateDeckDialog> createState() => _CreateDeckDialogState();
}

class _CreateDeckDialogState extends State<CreateDeckDialog> {
  static const List<String> _colors = [
    '#2196F3', // Blue
    '#4CAF50', // Green
    '#FF9800', // Orange
    '#E91E63', // Pink
    '#9C27B0', // Purple
    '#9E9E9E', // Grey
  ];

  final _nameController = TextEditingController();
  final _descController = TextEditingController();
  late String _selectedColor = _colors[Random().nextInt(_colors.length)];
  var _creating = false;

  @override
  void dispose() {
    _nameController.dispose();
    _descController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text('vocabulary.createNewDeck'.tr()),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(
              controller: _nameController,
              decoration: InputDecoration(
                labelText: 'vocabulary.deckName'.tr(),
              ),
            ),
            const SizedBox(height: 8),
            TextField(
              controller: _descController,
              decoration: InputDecoration(
                labelText: 'vocabulary.deckDescription'.tr(),
              ),
            ),
            const SizedBox(height: 16),
            Align(
              alignment: Alignment.centerLeft,
              child: Text(
                'vocabulary.selectColor'.tr(),
                style: const TextStyle(fontWeight: FontWeight.bold),
              ),
            ),
            const SizedBox(height: 8),
            // Wrap, not ListView: AlertDialog measures intrinsic width and a viewport cannot answer that.
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                for (final colorHex in _colors)
                  GestureDetector(
                    onTap: () => setState(() => _selectedColor = colorHex),
                    child: Container(
                      width: 36,
                      height: 36,
                      decoration: BoxDecoration(
                        color: Color(
                          int.parse(
                            'FF${colorHex.replaceAll('#', '')}',
                            radix: 16,
                          ),
                        ),
                        shape: BoxShape.circle,
                        border: _selectedColor == colorHex
                            ? Border.all(
                                color: Theme.of(context).colorScheme.onSurface,
                                width: 3,
                              )
                            : null,
                      ),
                      child: _selectedColor == colorHex
                          ? const Icon(
                              Icons.check,
                              color: AppColors.textInverted,
                              size: 18,
                            )
                          : null,
                    ),
                  ),
              ],
            ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: Text('common.cancel'.tr()),
        ),
        ElevatedButton(
          onPressed: _creating
              ? null
              : () async {
                  if (_nameController.text.trim().isEmpty) return;
                  setState(() => _creating = true);
                  final success = await widget.vocabProvider.createDeck(
                    _nameController.text.trim(),
                    _descController.text.trim().isEmpty
                        ? null
                        : _descController.text.trim(),
                    _selectedColor,
                  );
                  if (context.mounted) {
                    Navigator.pop(context);
                    if (!success) {
                      AppNotifier.error(
                        widget.vocabProvider.errorMessage ??
                            'vocabulary.createDeckFailed'.tr(),
                      );
                    }
                  }
                },
          child: Text('common.create'.tr()),
        ),
      ],
    );
  }
}
