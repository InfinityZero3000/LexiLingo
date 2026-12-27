import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/mastery_mark.dart';
import 'package:lexilingo_app/core/widgets/list_sheet.dart';
import 'package:lexilingo_app/features/recommendations/recommendation_section.dart';
import 'package:lexilingo_app/core/widgets/app_icon_tile.dart';
import 'package:lexilingo_app/core/widgets/tap_target.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'dart:async';
import 'dart:math';
import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/daily_review_card.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/saved_word_line.dart';
import 'package:lexilingo_app/features/voice/presentation/widgets/speak_button.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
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

/// The three word lists of the Words tab, in tab order.
enum _WordList { mine, suggested, all }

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
  final _dailyReviewKey = GlobalKey();

  @override
  void initState() {
    super.initState();
    // The filter outlives the page: show it rather than filter silently.
    _searchController.text = context.read<VocabProvider>().searchQuery;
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

  _WordList _list = _WordList.mine;
  // Built on first visit so they do not load before they are asked for.
  final _opened = <_WordList>{};

  void _showList(_WordList value) => setState(() {
    _list = value;
    _opened.add(value);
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
    VocabProvider.dueFilter: 'vocabulary.filterDue',
    VocabProvider.noDeckFilter: 'vocabulary.filterNoDeck',
  };

  // Pipeline bookkeeping tags, not topics a learner would filter by.
  static const Set<String> _internalTags = {'auto', 'crawl', 'seed'};

  @override
  Widget build(BuildContext context) {
    final vocabProvider = Provider.of<VocabProvider>(context);

    return DefaultTabController(
      length: 2,
      child: Scaffold(
        appBar: AppBar(
          title: Text(
            'vocabulary.library'.tr(),
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
          ),
          centerTitle: true,
          leading: AppBackButton(
            onPressed: () => Navigator.pop(context),
            icon: Icons.arrow_back_ios,
            color: AppColorRoles.primary(
              Theme.of(context).brightness == Brightness.dark,
            ),
          ),
          actions: [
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
          bottom: PreferredSize(
            preferredSize: const Size.fromHeight(48),
            child: ContentWidth(
              maxWidth: ContentWidth.reading,
              child: TabBar(
                labelPadding: const EdgeInsets.symmetric(horizontal: 8),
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
                            (MediaQuery.sizeOf(context).width < 530
                                    ? 'chat.topics'
                                    : 'vocabulary.tabTopics')
                                .tr(),
                            maxLines: 2,
                            textAlign: TextAlign.center,
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
        body: SafeArea(
          top: false,
          child: ContentWidth(
            child: TabBarView(
              children: [
                _buildWords(vocabProvider),
                // Tab 2: Topics
                _buildTopicFlashcardsTab(context),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildWords(VocabProvider vocabProvider) {
    final words = vocabProvider.filteredWords;
    final options = [
      FilterOption(value: _WordList.mine, label: 'vocabulary.myWords'.tr()),
      FilterOption(
        value: _WordList.suggested,
        label: 'vocabulary.suggestions'.tr(),
      ),
      FilterOption(value: _WordList.all, label: 'vocabulary.allWords'.tr()),
    ];
    final lists = IndexedStack(
      index: _list.index,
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
                // Grows with the learner's text size.
                constraints: const BoxConstraints(minHeight: 48),
                decoration: BoxDecoration(
                  color: Theme.of(context).colorScheme.surfaceContainerHighest,
                  borderRadius: BorderRadius.circular(AppRadius.md),
                  boxShadow: [
                    BoxShadow(
                      color: AppColors.slate900.withValues(alpha: 0.05),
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
                        color: Theme.of(context).colorScheme.onSurfaceVariant,
                      ),
                    ),
                    Expanded(
                      child: TextField(
                        controller: _searchController,
                        onChanged: vocabProvider.setSearch,
                        decoration: InputDecoration(
                          hintMaxLines: 1,
                          suffixIcon: vocabProvider.searchQuery.isEmpty
                              ? null
                              : IconButton(
                                  tooltip: MaterialLocalizations.of(
                                    context,
                                  ).clearButtonTooltip,
                                  icon: const Icon(Icons.clear_rounded),
                                  onPressed: () {
                                    _searchController.clear();
                                    vocabProvider.setSearch('');
                                  },
                                ),
                          hintText: 'vocabulary.searchPlaceholder'.tr(),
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
            _buildTopicFilterBar(vocabProvider),

            // Words Header
            Padding(
              padding: const EdgeInsets.symmetric(
                horizontal: AppSpacing.lg,
                vertical: AppSpacing.sm,
              ),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Flexible(
                    child: Text(
                      vocabProvider.selectedTag == null
                          ? 'vocabulary.recentWordsHeader'.tr()
                          : _tagLabel(vocabProvider.selectedTag!).toUpperCase(),
                      style: Theme.of(context).textTheme.bodySmall?.copyWith(
                        fontWeight: FontWeight.bold,
                        letterSpacing: 1.2,
                        color: Theme.of(context).colorScheme.onSurfaceVariant,
                      ),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  if (!vocabProvider.isLoading)
                    Flexible(
                      child: Text(
                        'vocabulary.wordCount'.tr(
                          namedArgs: {'count': '${words.length}'},
                        ),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: Theme.of(context).textTheme.bodySmall?.copyWith(
                          color: Theme.of(context).colorScheme.onSurfaceVariant,
                        ),
                      ),
                    ),
                ],
              ),
            ),

            // List
            Expanded(
              child: vocabProvider.isLoading && words.isEmpty
                  ? _buildSkeletonList()
                  : words.isEmpty
                  ? Center(
                      child: SingleChildScrollView(
                        primary: false,
                        child:
                            vocabProvider.searchQuery.isNotEmpty ||
                                vocabProvider.selectedTag != null
                            ? EmptyStateWidget(
                                icon: Icons.search_off_rounded,
                                title: 'emptyState.noResults'.tr(),
                                actionLabel: 'storySelection.clearFilters'.tr(),
                                onAction: () {
                                  _searchController.clear();
                                  vocabProvider.setSearch('');
                                  vocabProvider.setTagFilter(null);
                                },
                              )
                            : EmptyStateWidget(
                                icon: Icons.library_books_outlined,
                                title: 'emptyState.noVocabulary'.tr(),
                                description: 'emptyState.noVocabularyDesc'.tr(),
                                actionLabel: 'vocabulary.browseAllWords'.tr(),
                                onAction: () => _showList(_WordList.all),
                                iconColor: AppColors.greenSuccessBright,
                              ),
                      ),
                    )
                  : RefreshIndicator(
                      onRefresh: () => vocabProvider.loadWords(),
                      child: ListView.builder(
                        padding: const EdgeInsets.all(AppSpacing.lg),
                        itemCount: words.length,
                        itemBuilder: (context, index) {
                          final word = words[index];
                          return KeyedSubtree(
                            key: ValueKey((
                              vocabProvider.resetEpoch,
                              word.userVocabularyId ?? word.id ?? word.word,
                            )),
                            child: _buildWordCard(context, word),
                          );
                        },
                      ),
                    ),
            ),
          ],
        ),
        _opened.contains(_WordList.suggested)
            ? _buildSuggestions(context)
            : const SizedBox.shrink(),
        _opened.contains(_WordList.all)
            ? AllWordsView(
                initialLevel: context
                    .read<AuthProvider?>()
                    ?.currentUser
                    ?.cefrLevel,
                revision: _list == _WordList.all
                    ? vocabProvider.revision
                    : null,
                dataSource: vocab_di.getIt<VocabularyRemoteDataSource>(),
              )
            : const SizedBox.shrink(),
      ],
    );
    final daily = DailyReviewCard(
      key: _dailyReviewKey,
      revision: vocabProvider.revision,
    );
    return LayoutBuilder(
      builder: (context, box) {
        final scale = MediaQuery.textScalerOf(context).scale(16) / 16;
        final wide =
            box.maxWidth >= 960 && box.maxHeight >= 420 && scale <= 1.375;
        // Keep the three list subtrees mounted when the keyboard opens or the
        // window changes size. Only short viewports need the outer scroll.
        final minHeight = 380.0 * scale.clamp(1.0, 2.0);
        return ContentWidth(
          maxWidth: wide ? ContentWidth.wide : ContentWidth.reading,
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              SizedBox(
                width: wide ? 328 : 0,
                child: wide
                    ? _buildLibraryRail(vocabProvider, options, daily)
                    : null,
              ),
              Expanded(
                child: SingleChildScrollView(
                  primary: false,
                  child: SizedBox(
                    height: max(box.maxHeight, minHeight),
                    child: Column(
                      children: [
                        if (!wide)
                          Padding(
                            padding: const EdgeInsets.symmetric(
                              horizontal: AppSpacing.lg,
                            ),
                            child: daily,
                          ),
                        if (!wide)
                          Padding(
                            padding: const EdgeInsets.fromLTRB(
                              AppSpacing.lg,
                              AppSpacing.sm,
                              AppSpacing.lg,
                              0,
                            ),
                            child: scale > 1.3 || box.maxWidth < 360
                                ? FilterChipBar<_WordList>(
                                    options: options,
                                    selected: _list,
                                    onSelected: (value) =>
                                        _showList(value ?? _list),
                                  )
                                : SegmentedTabs<_WordList>(
                                    options: options,
                                    selected: _list,
                                    onChanged: _showList,
                                  ),
                          ),
                        Expanded(child: lists),
                      ],
                    ),
                  ),
                ),
              ),
            ],
          ),
        );
      },
    );
  }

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

  Widget _buildSuggestions(BuildContext context) {
    final level = context.read<AuthProvider?>()?.currentUser?.cefrLevel;
    return SingleChildScrollView(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (level != null)
            Padding(
              padding: const EdgeInsets.fromLTRB(
                AppSpacing.lg,
                AppSpacing.md,
                AppSpacing.lg,
                0,
              ),
              child: Text(
                'vocabulary.suggestionsForLevel'.tr(
                  namedArgs: {'level': level},
                ),
                style: Theme.of(context).textTheme.bodySmall,
              ),
            ),
          const RecommendationSection(RecSurface.vocab),
        ],
      ),
    );
  }

  Widget _buildTopicFilterBar(VocabProvider vocabProvider) {
    return FilterChipBar<String?>(
      selected: vocabProvider.selectedTag,
      allowClear: true,
      onSelected: vocabProvider.setTagFilter,
      options: [
        FilterOption<String?>(value: null, label: 'vocabulary.filterAll'.tr()),
        for (final filter in const [
          VocabProvider.dueFilter,
          VocabProvider.noDeckFilter,
        ])
          FilterOption<String?>(value: filter, label: _tagLabel(filter)),
        for (final tag in vocabProvider.availableTags)
          if (!_internalTags.contains(tag))
            FilterOption<String?>(value: tag, label: _tagLabel(tag)),
      ],
    );
  }

  String _tagLabel(String tag) {
    final key = _tagLabelKeys[tag];
    return key == null ? _capitalizeTag(tag) : key.tr();
  }

  String _capitalizeTag(String tag) =>
      tag.isEmpty ? tag : tag[0].toUpperCase() + tag.substring(1);

  Widget _buildWordCard(BuildContext context, VocabWord vocabWord) {
    final colorScheme = Theme.of(context).colorScheme;
    final text = Theme.of(context).textTheme;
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
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Wrap(
                        spacing: AppSpacing.sm,
                        runSpacing: AppSpacing.xs,
                        crossAxisAlignment: WrapCrossAlignment.center,
                        children: [
                          Text(
                            word,
                            style: text.titleMedium?.copyWith(
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                          if (vocabWord.userVocabularyId case final id?)
                            MasteryMark(wordId: id),
                          if (ipa.isNotEmpty)
                            Text(
                              ipa,
                              style: text.bodySmall?.copyWith(
                                color: colorScheme.primary,
                              ),
                            ),
                          if (vocabWord.level case final level?)
                            StatusPill(label: level),
                        ],
                      ),
                      const SizedBox(height: AppSpacing.xs),
                      Text(
                        def.isEmpty ? 'vocabulary.noDefinitionYet'.tr() : def,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: text.bodyMedium?.copyWith(
                          color: colorScheme.onSurfaceVariant,
                          fontStyle: def.isEmpty ? FontStyle.italic : null,
                        ),
                      ),
                      if (savedWordLine(
                            vocabWord,
                            Localizations.localeOf(context).toString(),
                          )
                          case final line?) ...[
                        const SizedBox(height: AppSpacing.xs),
                        Text(
                          line,
                          style: text.bodySmall?.copyWith(
                            color: colorScheme.onSurfaceVariant,
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
                SpeakIconButton(
                  // Filtering reorders cards; playback state must not follow.
                  key: ValueKey(vocabWord.id),
                  text: word,
                  audioUrl: vocabWord.recording,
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

  final _wordFocus = FocusNode();

  // Long enough that a pause in the middle of a word is not looked up.
  static const _lookupDelay = Duration(milliseconds: 1200);

  Timer? _debounce;
  String _word = '';
  String _filledDef = '';
  String _filledExample = '';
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
    _wordFocus.addListener(_onWordFocusChanged);
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _wordFocus.dispose();
    _wordController.dispose();
    _defController.dispose();
    _exampleController.dispose();
    super.dispose();
  }

  void _onWordChanged() {
    final text = _wordController.text.trim();
    // The controller also fires when only the cursor moves.
    if (text == _word) return;
    _word = text;
    _debounce?.cancel();
    setState(() {
      _wordFound = null;
      _ipa = null;
      _audioUrl = null;
      _partOfSpeech = null;
      _isLooking = false;
    });
    if (text.isEmpty) return;
    _debounce = Timer(_lookupDelay, _lookUp);
  }

  /// Leaving the field means the word is finished: do not wait out the delay.
  void _onWordFocusChanged() {
    if (_wordFocus.hasFocus || !(_debounce?.isActive ?? false)) return;
    _debounce?.cancel();
    // Closing the sheet also drops focus; nothing is left to look up.
    if (!mounted || !(ModalRoute.of(context)?.isCurrent ?? true)) return;
    _lookUp();
  }

  Future<void> _lookUp() async {
    final text = _word;
    setState(() => _isLooking = true);
    final result = await widget.provider.lookupWord(text);
    if (!mounted || _word != text) return;
    setState(() {
      _isLooking = false;
      _wordFound = result.found;
      _ipa = result.pronunciation;
      _audioUrl = result.audioUrl;
      _partOfSpeech = result.partOfSpeech;
      _filledDef = _autoFill(_defController, _filledDef, result.definition);
      _filledExample = _autoFill(
        _exampleController,
        _filledExample,
        result.example,
      );
    });
  }

  /// Replaces only an empty field or our own earlier fill, never the learner's text.
  String _autoFill(
    TextEditingController controller,
    String filled,
    String? value,
  ) {
    if (controller.text.isNotEmpty && controller.text != filled) return filled;
    return controller.text = value ?? '';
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
            focusNode: _wordFocus,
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
            Wrap(
              spacing: AppSpacing.sm,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                if (_ipa case final ipa?)
                  SpeakIconButton(
                    key: ValueKey(_word),
                    text: _word,
                    audioUrl: _audioUrl,
                    builder:
                        (
                          context,
                          onTap, {
                          required isLoading,
                          required isPlaying,
                        }) => _InfoChip(
                          icon: isPlaying
                              ? Icons.graphic_eq_rounded
                              : isLoading
                              ? Icons.hourglass_empty_rounded
                              : Icons.volume_up_rounded,
                          label: ipa,
                          color: cs.primary,
                          onTap: onTap,
                        ),
                  ),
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
                          child: AppLoader(),
                        )
                      : Text(
                          'vocabulary.saveWord'.tr(),
                          style: Theme.of(context).textTheme.bodyLarge!
                              .copyWith(
                                fontWeight: FontWeight.bold,
                                color: isDark ? cs.onPrimary : null,
                              ),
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
        child: SizedBox(width: 20, height: 20, child: AppLoader()),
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
  final VoidCallback? onTap;
  const _InfoChip({
    required this.icon,
    required this.label,
    required this.color,
    this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final chip = Container(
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
    if (onTap == null) return chip;
    return Tooltip(
      message: 'voice.listen'.tr(),
      child: Semantics(
        button: true,
        child: InkWell(
          onTap: onTap,
          borderRadius: BorderRadius.circular(AppRadius.lg),
          child: ConstrainedBox(
            constraints: const BoxConstraints(minHeight: kMinTapTarget),
            child: Center(widthFactor: 1, heightFactor: 1, child: chip),
          ),
        ),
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
