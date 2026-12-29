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

part 'vocab_library/add_word_sheet.dart';
part 'vocab_library/deck_cards.dart';
part 'vocab_library/create_deck_dialog.dart';
part 'vocab_library/word_cards.dart';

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
}

// ─── Add Word Bottom Sheet ────────────────────────────────────────────────────
