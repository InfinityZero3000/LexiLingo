import 'package:lexilingo_app/core/widgets/horizontal_shelf.dart';
import 'package:lexilingo_app/core/widgets/learning_progress_motion.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/features/recommendations/recommendation_section.dart';
import 'package:lexilingo_app/features/recommendations/recommendation_store.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/tap_target.dart';
// ignore: depend_on_referenced_packages
import 'package:lexilingo_app/core/network/course_network_image.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/widgets/app_back_button.dart';
import 'package:lexilingo_app/core/widgets/widgets.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/home/presentation/pages/main_screen.dart';
import 'package:lexilingo_app/features/course/presentation/providers/course_provider.dart';
import 'package:lexilingo_app/features/course/presentation/screens/course_detail_screen.dart';
import 'package:lexilingo_app/features/course/presentation/screens/category_detail_screen.dart';
import 'package:lexilingo_app/features/course/presentation/utils/course_labels.dart';
import 'package:lexilingo_app/features/course/presentation/utils/course_thumbnail_resolver.dart';
import 'package:lexilingo_app/features/course/domain/entities/course_entity.dart';
import 'package:lexilingo_app/features/course/domain/entities/course_category_entity.dart';
import 'package:lexilingo_app/core/widgets/app_surface.dart';

/// Course List Screen
/// Displays courses in horizontal scrolling sections grouped by category
/// Decorative cover gradients; picked by course-id hash, fixed in both themes.
const _courseCardGradients = <List<Color>>[
  [AppColors.primary, AppColors.purple],
  [AppColors.purple, AppColors.pink],
  [AppColors.primary, AppColors.teal],
  [AppColors.greenSuccessBright, AppColors.teal],
  [AppColors.pink, AppColors.orange],
  [AppColors.teal, AppColors.purple],
  [AppColors.orange, AppColors.accentYellow],
  [AppColors.purpleLight, AppColors.pink],
];

class CourseListScreen extends StatefulWidget {
  const CourseListScreen({super.key});

  @override
  State<CourseListScreen> createState() => _CourseListScreenState();
}

class _CourseListScreenState extends State<CourseListScreen> {
  final ScrollController _scrollController = ScrollController();
  final TextEditingController _searchController = TextEditingController();
  String _searchQuery = '';
  CourseProvider? _courseProvider;
  Object? _searchPageRequest;
  bool _searchPageQueued = false;

  @override
  void initState() {
    super.initState();
    _scrollController.addListener(_onScroll);

    // Load categories and courses
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final provider = context.read<CourseProvider>();
      _courseProvider = provider;
      provider.addListener(_onCoursesChanged);
      provider.loadCategories(maxAge: const Duration(minutes: 5));
      provider.loadCourses();
      if (sl.isRegistered<RecommendationStore>()) {
        final store = sl<RecommendationStore>();
        _recStore = store;
        store.addListener(_syncRecommendations);
        _syncRecommendations();
        store.load(RecSurface.course);
      }
    });
  }

  @override
  void dispose() {
    _scrollController.dispose();
    _searchController.dispose();
    _courseProvider?.removeListener(_onCoursesChanged);
    _recStore?.removeListener(_syncRecommendations);
    super.dispose();
  }

  RecommendationStore? _recStore;

  void _syncRecommendations() {
    final feed = _recStore?.feed(RecSurface.course);
    _courseProvider?.setRecommendedCourseIds([
      if (feed != null && feed.enabled)
        for (final item in feed.items)
          if (item.type == 'course') item.id,
    ]);
  }

  List<CourseEntity>? _sectionsCourses;
  List<CourseCategoryEntity>? _sectionsCategories;
  List<MapEntry<CourseCategoryEntity, List<CourseEntity>>> _sections = const [];

  // Grouping is O(categories x courses x tags); redo it only when the inputs
  // change, not on every provider notification.
  // Each course is assigned to at most ONE primary category shelf on the
  // discovery screen (preferring explicit categoryId, then first matching tag)
  // so the same course card never repeats across adjacent shelves.
  List<MapEntry<CourseCategoryEntity, List<CourseEntity>>> _sectionsFor(
    List<CourseEntity> courses,
    List<CourseCategoryEntity> categories,
  ) {
    if (identical(courses, _sectionsCourses) &&
        identical(categories, _sectionsCategories)) {
      return _sections;
    }
    final buckets = <String, List<CourseEntity>>{
      for (final category in categories) category.id: <CourseEntity>[],
    };
    final byId = <String, CourseCategoryEntity>{
      for (final category in categories) category.id: category,
    };
    final bySlug = <String, CourseCategoryEntity>{
      for (final category in categories)
        category.slug.trim().toLowerCase(): category,
      for (final category in categories)
        category.name.trim().toLowerCase(): category,
    };
    final generalCategory = bySlug['general'] ?? bySlug['general-english'];

    for (final course in courses) {
      CourseCategoryEntity? primary;

      // 1. Explicit category_id link
      final catId = course.categoryId;
      if (catId != null && catId.isNotEmpty) {
        primary = byId[catId] ?? bySlug[catId.toLowerCase()];
      }

      // 2. First tag in course.tags order that maps to a known category
      if (primary == null) {
        for (final rawTag in course.tags) {
          final tag = rawTag.trim().toLowerCase();
          final matchedCat = bySlug[tag];
          if (matchedCat != null) {
            primary = matchedCat;
            break;
          }
        }
      }

      // 3. A course no shelf claims goes to General rather than vanishing.
      primary ??= generalCategory;

      if (primary != null) {
        buckets[primary.id]!.add(course);
      }
    }

    final result = <MapEntry<CourseCategoryEntity, List<CourseEntity>>>[];
    for (final category in categories) {
      final matched = buckets[category.id]!;
      if (matched.isNotEmpty) {
        result.add(MapEntry(category, matched));
      }
    }
    _sectionsCourses = courses;
    _sectionsCategories = categories;
    return _sections = result;
  }

  void _onScroll() {
    if (!_scrollController.hasClients) return;
    if (_scrollController.position.pixels >=
        _scrollController.position.maxScrollExtent * 0.8) {
      context.read<CourseProvider>().loadMoreCourses();
    }
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final scaler = MediaQuery.textScalerOf(context);
    final searchHeight = (scaler.scale(14) * 1.4 + 24).clamp(
      48.0,
      double.infinity,
    );
    final titleStyle = Theme.of(context).textTheme.headlineSmall;
    final headerHeight =
        scaler.scale(titleStyle?.fontSize ?? 24) *
            (titleStyle?.height ?? 1.34) +
        searchHeight +
        36;

    return Scaffold(
      body: Stack(
        children: [
          Positioned.fill(
            child: Image.asset(
              isDark
                  ? 'assets/background-course/background-course-dark.webp'
                  : 'assets/background-course/background-course-light.webp',
              fit: BoxFit.cover,
              alignment: Alignment.topCenter,
            ),
          ),
          SafeArea(
            bottom: false,
            child: Consumer<CourseProvider>(
              builder: (context, provider, child) {
                return Align(
                  alignment: Alignment.topCenter,
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 1180),
                    child: RefreshIndicator(
                      onRefresh: () async {
                        await Future.wait([
                          RecommendationSection.refresh(RecSurface.course),
                          provider.refreshCourses(),
                          provider.loadCategories(),
                        ]);
                      },
                      child: CustomScrollView(
                        controller: _scrollController,
                        keyboardDismissBehavior:
                            ScrollViewKeyboardDismissBehavior.onDrag,
                        physics: const AlwaysScrollableScrollPhysics(),
                        slivers: [
                          // Keep the complete course header visible while scrolling.
                          SliverLayoutBuilder(
                            builder: (context, constraints) {
                              final opacity =
                                  (constraints.scrollOffset / 92).clamp(
                                    0.0,
                                    1.0,
                                  ) *
                                  0.92;
                              return SliverAppBar(
                                toolbarHeight: headerHeight,
                                pinned: true,
                                backgroundColor:
                                    (isDark
                                            ? AppColors.backgroundDark
                                            : AppColors.surfaceLight)
                                        .withValues(alpha: opacity),
                                surfaceTintColor: Colors.transparent,
                                scrolledUnderElevation: 0,
                                automaticallyImplyLeading: false,
                                titleSpacing: 0,
                                title: _buildHeader(
                                  context,
                                  provider,
                                  searchHeight,
                                ),
                              );
                            },
                          ),

                          // Hero banner below heading
                          if (_searchQuery.isEmpty)
                            const SliverToBoxAdapter(child: _CourseBanner()),

                          // Quick filter rail (levels, enrolled, clear)
                          SliverToBoxAdapter(
                            child: _QuickFilterBar(provider: provider),
                          ),

                          if (_searchQuery.isEmpty &&
                              !provider.hasActiveFilters &&
                              !provider.showRecommendedOnly)
                            const SliverToBoxAdapter(
                              child: RecommendationSection(RecSurface.course),
                            ),

                          // Content
                          if ((provider.isLoadingCourses ||
                                  provider.isLoadingCategories) &&
                              provider.courses.isEmpty &&
                              provider.categories.isEmpty)
                            const SliverFillRemaining(
                              child: Center(
                                child: LottieLoadingWidget.medium(),
                              ),
                            )
                          else if (provider.coursesError != null &&
                              provider.courses.isEmpty)
                            SliverFillRemaining(
                              child: ErrorDisplayWidget.fromMessage(
                                message: provider.coursesError!,
                                onRetry: () {
                                  provider.refreshCourses();
                                  provider.loadCategories();
                                },
                              ),
                            )
                          else if (provider.courses.isEmpty &&
                              !provider.hasActiveFilters &&
                              _searchQuery.isEmpty)
                            SliverFillRemaining(
                              hasScrollBody: false,
                              child: EmptyStateWidget.courses(),
                            )
                          else
                            SliverPadding(
                              padding: EdgeInsets.only(
                                bottom: MainScreen.bottomBarClearance(context),
                              ),
                              sliver: _buildCourseContent(context, provider),
                            ),
                        ],
                      ),
                    ),
                  ),
                );
              },
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildHeader(
    BuildContext context,
    CourseProvider provider,
    double searchHeight,
  ) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.xl,
        AppSpacing.sm,
        AppSpacing.xl,
        AppSpacing.md,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              if (ModalRoute.of(context)?.canPop ?? false)
                AppBackButton(onPressed: () => Navigator.of(context).pop()),
              Expanded(
                // Same size as the Practice Lab page title.
                child: Text(
                  'course.exploreCourses'.tr(),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: Theme.of(context).textTheme.headlineSmall?.copyWith(
                    fontWeight: FontWeight.bold,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: AppSpacing.lg),
          SizedBox(
            height: searchHeight,
            child: LayoutBuilder(
              builder: (context, constraints) => Row(
                children: [
                  Expanded(
                    child: TextField(
                      key: const ValueKey('course-search'),
                      controller: _searchController,
                      textInputAction: TextInputAction.search,
                      style: Theme.of(
                        context,
                      ).textTheme.bodyMedium?.copyWith(fontSize: 14),
                      onChanged: _onSearchChanged,
                      onSubmitted: (_) => FocusScope.of(context).unfocus(),
                      decoration: InputDecoration(
                        hintText: 'course.searchPlaceholder'.tr(),
                        hintMaxLines: 1,
                        prefixIcon: const Icon(Icons.search_rounded, size: 22),
                        suffixIcon: _searchController.text.isEmpty
                            ? null
                            : IconButton(
                                tooltip: 'common.clear'.tr(),
                                onPressed: _clearSearch,
                                icon: const Icon(Icons.close_rounded, size: 18),
                              ),
                        filled: true,
                        fillColor:
                            (isDark
                                    ? AppColors.surfaceDark
                                    : AppColors.surfaceLight)
                                .withValues(alpha: 0.96),
                        contentPadding: const EdgeInsets.symmetric(
                          horizontal: AppSpacing.lg,
                          vertical: AppSpacing.md,
                        ),
                        border: OutlineInputBorder(
                          borderRadius: const BorderRadius.all(
                            Radius.circular(AppRadius.pill),
                          ),
                          borderSide: BorderSide(
                            color: Theme.of(context).colorScheme.outlineVariant
                                .withValues(alpha: isDark ? 0.35 : 0.45),
                          ),
                        ),
                        enabledBorder: OutlineInputBorder(
                          borderRadius: const BorderRadius.all(
                            Radius.circular(AppRadius.pill),
                          ),
                          borderSide: BorderSide(
                            color: Theme.of(context).colorScheme.outlineVariant
                                .withValues(alpha: isDark ? 0.35 : 0.45),
                          ),
                        ),
                        focusedBorder: OutlineInputBorder(
                          borderRadius: AppRadius.pillAll,
                          borderSide: BorderSide(
                            color: AppColorRoles.primary(isDark),
                            width: 2,
                          ),
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(width: AppSpacing.md),
                  ConstrainedBox(
                    constraints: BoxConstraints(
                      maxWidth: constraints.maxWidth * 0.4,
                    ),
                    child: Tooltip(
                      message: 'common.filter'.tr(),
                      child: FilledButton.icon(
                        key: const ValueKey('course-filter'),
                        onPressed: () => _showFilterSheet(context),
                        icon: Icon(
                          provider.hasActiveFilters
                              ? Icons.filter_alt_rounded
                              : Icons.tune_rounded,
                          size: 20,
                        ),
                        label: Text(
                          'common.filter'.tr(),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                        style: FilledButton.styleFrom(
                          minimumSize: Size(0, searchHeight),
                          padding: const EdgeInsets.symmetric(
                            horizontal: AppSpacing.lg,
                          ),
                          shape: StadiumBorder(
                            side: provider.hasActiveFilters
                                ? BorderSide.none
                                : BorderSide(
                                    color: Theme.of(context)
                                        .colorScheme
                                        .outlineVariant
                                        .withValues(
                                          alpha: isDark ? 0.35 : 0.45,
                                        ),
                                  ),
                          ),
                          elevation: 0,
                          backgroundColor: provider.hasActiveFilters
                              ? AppColorRoles.primary(isDark)
                              : (isDark
                                        ? AppColors.surfaceDark
                                        : AppColors.surfaceLight)
                                    .withValues(alpha: 0.96),
                          foregroundColor: provider.hasActiveFilters
                              ? (isDark
                                    ? AppColors.backgroundDark
                                    : AppColors.textInverted)
                              : AppColorRoles.primary(isDark),
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }

  void _onSearchChanged(String value) {
    // A search looks through every course, not only the suggested ones.
    if (value.trim().isNotEmpty) _courseProvider?.setRecommendedOnly(false);
    setState(() {
      _searchQuery = value.trim().toLowerCase();
      _searchPageRequest = null;
    });
    _onCoursesChanged();
  }

  void _onCoursesChanged() {
    final provider = _courseProvider;
    if (!mounted ||
        provider == null ||
        _searchQuery.isEmpty ||
        provider.isLoadingCourses ||
        !provider.hasMorePages) {
      return;
    }
    final request = (
      provider.selectedLanguage,
      provider.selectedLevel,
      provider.currentPage,
      _searchQuery,
    );
    // A failed page is retried only after a new user query/filter change.
    if (_searchPageRequest == request) return;
    _searchPageRequest = request;
    _searchPageQueued = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _searchPageQueued = false;
      if (!mounted ||
          _searchQuery.isEmpty ||
          provider.isLoadingCourses ||
          !provider.hasMorePages) {
        return;
      }
      provider.loadMoreCourses();
    });
  }

  void _clearSearch() {
    _searchController.clear();
    setState(() {
      _searchQuery = '';
      _searchPageRequest = null;
      _searchPageQueued = false;
    });
  }

  Widget _buildCourseContent(BuildContext context, CourseProvider provider) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final displayCourses = _searchQuery.isEmpty
        ? provider.filteredCourses
        : provider.filteredCourses
              .where(
                (course) =>
                    course.title.toLowerCase().contains(_searchQuery) ||
                    (course.description?.toLowerCase().contains(_searchQuery) ??
                        false),
              )
              .toList();

    // Show empty-filtered state when server or client-side filters result in nothing
    if (displayCourses.isEmpty) {
      if (_searchQuery.isNotEmpty &&
          (provider.isLoadingCourses || _searchPageQueued)) {
        return const SliverFillRemaining(child: SkeletonRowList(leading: 72));
      }
      if (_searchQuery.isNotEmpty && provider.coursesError != null) {
        return SliverFillRemaining(
          child: ErrorDisplayWidget.fromMessage(
            message: provider.coursesError!,
            onRetry: () {
              setState(() => _searchPageRequest = null);
              _onCoursesChanged();
            },
          ),
        );
      }
      return SliverFillRemaining(
        hasScrollBody: false,
        child: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            EmptyStateWidget.searchResults(query: _searchQuery),
            if (provider.hasActiveFilters || _searchQuery.isNotEmpty) ...[
              const SizedBox(height: 12),
              FilledButton.tonalIcon(
                onPressed: () {
                  _clearSearch();
                  if (provider.hasActiveFilters) provider.clearFilters();
                },
                icon: const Icon(Icons.filter_alt_off_rounded, size: 18),
                label: Text('common.clear'.tr()),
              ),
            ],
          ],
        ),
      );
    }

    if (provider.showRecommendedOnly) {
      return SliverToBoxAdapter(
        child: _CategorySection(
          categoryId: 'recommended',
          categorySlug: null,
          title: 'recs.course'.tr(),
          description: 'course.courseCount'.plural(displayCourses.length),
          icon: Icons.auto_awesome_rounded,
          color: AppColorRoles.primary(isDark),
          courses: displayCourses,
          onCourseTap: (course, heroTag, fallbackThumbnailUrl) =>
              _navigateToCourseDetail(
                context,
                course,
                heroTag,
                fallbackThumbnailUrl,
              ),
          onSeeAll: () => provider.setRecommendedOnly(false),
        ),
      );
    }

    final categories = provider.categories;
    final nonEmptyCategorySections = _sectionsFor(displayCourses, categories);
    final mappedCourseIds = <String>{
      for (final e in nonEmptyCategorySections) ...e.value.map((c) => c.id),
    };

    final totalCourses = displayCourses.length;
    final mappingCoverage = totalCourses == 0
        ? 0.0
        : mappedCourseIds.length / totalCourses;

    // Shelves only when every course lands on one; otherwise the level view,
    // which never drops a course.
    final shouldUseCategories =
        categories.isNotEmpty &&
        nonEmptyCategorySections.isNotEmpty &&
        mappingCoverage == 1.0;

    // When client-side sort is active, skip category grouping and show flat list
    final forceFlat = provider.sortOrder != 'default';

    if (forceFlat || !shouldUseCategories) {
      // Flat grouped-by-level list, ordered from A1 -> C2
      final grouped = <String, List<CourseEntity>>{};
      for (final course in displayCourses) {
        grouped.putIfAbsent(course.level, () => []).add(course);
      }
      final levelKeys = grouped.keys.toList()
        ..sort((a, b) => courseLevelOrder(a).compareTo(courseLevelOrder(b)));

      return SliverList(
        delegate: SliverChildBuilderDelegate((context, index) {
          if (index == levelKeys.length) {
            return const Center(
              child: Padding(
                padding: EdgeInsets.all(16.0),
                child: LottieLoadingWidget.small(),
              ),
            );
          }
          final levelKey = levelKeys[index];
          final courses = grouped[levelKey]!;
          return _CategorySection(
            categoryId: levelKey,
            categorySlug: null,
            title: courseLevelBadgeLabel(levelKey),
            description: 'course.courseCount'.plural(courses.length),
            icon: _getLevelIcon(levelKey),
            color: courseLevelColor(levelKey, isDark: isDark),
            courses: courses,
            onCourseTap: (course, heroTag, fallbackThumbnailUrl) =>
                _navigateToCourseDetail(
                  context,
                  course,
                  heroTag,
                  fallbackThumbnailUrl,
                ),
            onSeeAll: null,
          );
        }, childCount: levelKeys.length + (provider.isLoadingCourses ? 1 : 0)),
      );
    }

    return SliverList(
      delegate: SliverChildBuilderDelegate(
        (context, index) {
          if (index == nonEmptyCategorySections.length) {
            return const Center(
              child: Padding(
                padding: EdgeInsets.all(16.0),
                child: LottieLoadingWidget.small(),
              ),
            );
          }

          final section = nonEmptyCategorySections[index];
          final category = section.key;
          final categoryCourses = section.value;

          return _CategorySection(
            categoryId: category.id,
            categorySlug: category.slug,
            title: courseCategoryTitle(category),
            description: 'course.courseCount'.plural(categoryCourses.length),
            icon: courseCategoryIcon(
              iconName: category.icon,
              slugOrName: category.slug,
            ),
            color: courseCategoryColor(
              colorHex: category.color,
              slugOrName: category.slug,
              isDark: isDark,
            ),
            courses: categoryCourses,
            onCourseTap: (course, heroTag, fallbackThumbnailUrl) =>
                _navigateToCourseDetail(
                  context,
                  course,
                  heroTag,
                  fallbackThumbnailUrl,
                ),
            onSeeAll: () => _navigateToCategoryDetail(context, category.id),
          );
        },
        childCount:
            nonEmptyCategorySections.length +
            (provider.isLoadingCourses ? 1 : 0),
      ),
    );
  }

  void _navigateToCourseDetail(
    BuildContext context,
    CourseEntity course,
    String heroTag,
    String fallbackThumbnailUrl,
  ) {
    Navigator.push(
      context,
      MaterialPageRoute(
        builder: (context) => CourseDetailScreen(
          courseId: course.id,
          heroTag: heroTag,
          initialThumbnailUrl: course.thumbnailUrl,
          fallbackThumbnailUrl: fallbackThumbnailUrl,
        ),
      ),
    );
  }

  void _navigateToCategoryDetail(BuildContext context, String categoryId) {
    Navigator.push(
      context,
      MaterialPageRoute(
        builder: (context) => CategoryDetailScreen(categoryId: categoryId),
      ),
    );
  }

  IconData _getLevelIcon(String level) {
    final code = courseCefrCode(level);
    switch (code) {
      case 'A1':
      case 'A2':
        return Icons.school_outlined;
      case 'B1':
      case 'B2':
        return Icons.trending_up;
      case 'C1':
      case 'C2':
        return Icons.emoji_events_outlined;
      default:
        return Icons.book_outlined;
    }
  }

  void _showFilterSheet(BuildContext context) {
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(AppRadius.xl)),
      ),
      builder: (context) => const _FilterSheet(),
    );
  }
}

/// Hero banner displayed at the top of the course discovery screen
class _CourseBanner extends StatelessWidget {
  const _CourseBanner();

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.lg,
        AppSpacing.xs,
        AppSpacing.lg,
        AppSpacing.md,
      ),
      child: DecoratedBox(
        decoration: BoxDecoration(
          borderRadius: AppRadius.xlAll,
          boxShadow: AppShadows.card(Theme.of(context)),
        ),
        child: ClipRRect(
          borderRadius: AppRadius.xlAll,
          child: ConstrainedBox(
            constraints: const BoxConstraints(minHeight: 112),
            child: Stack(
              alignment: Alignment.centerRight,
              children: [
                Positioned.fill(
                  child: Image.asset(
                    'assets/course/banner_course.webp',
                    fit: BoxFit.cover,
                  ),
                ),
                Positioned.fill(
                  child: Container(
                    decoration: BoxDecoration(
                      gradient: LinearGradient(
                        begin: Alignment.centerRight,
                        end: Alignment.centerLeft,
                        colors: [
                          (isDark
                                  ? AppColors.backgroundDark
                                  : AppColors.primaryDark)
                              .withValues(alpha: isDark ? 0.68 : 0.50),
                          (isDark
                                  ? AppColors.backgroundDark
                                  : AppColors.primary)
                              .withValues(alpha: isDark ? 0.26 : 0.16),
                          Colors.transparent,
                        ],
                        stops: const [0.0, 0.52, 1.0],
                      ),
                    ),
                  ),
                ),
                Positioned.fill(
                  child: IgnorePointer(
                    child: DecoratedBox(
                      decoration: BoxDecoration(
                        borderRadius: AppRadius.xlAll,
                        border: Border.all(
                          color: AppColors.surfaceLight.withValues(alpha: 0.18),
                        ),
                      ),
                    ),
                  ),
                ),
                Padding(
                  padding: const EdgeInsets.fromLTRB(
                    AppSpacing.xl,
                    AppSpacing.lg,
                    20,
                    AppSpacing.lg,
                  ),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      Text(
                        'course.startLearning'.tr(),
                        textAlign: TextAlign.right,
                        style: Theme.of(context).textTheme.titleLarge?.copyWith(
                          color: AppColors.textInverted,
                          fontWeight: FontWeight.w800,
                          letterSpacing: -0.3,
                          shadows: [
                            Shadow(
                              color: AppColors.slate900.withValues(alpha: 0.45),
                              blurRadius: 8,
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(height: AppSpacing.xs),
                      ConstrainedBox(
                        constraints: const BoxConstraints(maxWidth: 260),
                        child: Text(
                          'course.pickCoursePrompt'.tr(),
                          textAlign: TextAlign.right,
                          style: Theme.of(context).textTheme.bodySmall
                              ?.copyWith(
                                color: AppColors.textInverted.withValues(
                                  alpha: 0.92,
                                ),
                                height: 1.4,
                                fontWeight: FontWeight.w500,
                                shadows: [
                                  Shadow(
                                    color: AppColors.slate900.withValues(
                                      alpha: 0.35,
                                    ),
                                    blurRadius: 4,
                                  ),
                                ],
                              ),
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
    );
  }
}

class _QuickFilterBar extends StatelessWidget {
  final CourseProvider provider;

  const _QuickFilterBar({required this.provider});

  static const List<String> _cefrLevels = ['A1', 'A2', 'B1', 'B2', 'C1'];

  @override
  Widget build(BuildContext context) {
    final selectedLevel = provider.selectedLevel;
    final enrolledOnly = provider.showEnrolledOnly;

    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: SizedBox(
        height: 40,
        child: HorizontalShelf(
          child: ListView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: AppSpacing.lg),
            children: [
              if (provider.hasRecommendations) ...[
                _QuickPill(
                  key: const ValueKey('course-filter-recommended'),
                  label: 'recs.course'.tr(),
                  icon: Icons.auto_awesome_rounded,
                  isSelected: provider.showRecommendedOnly,
                  color: AppColorRoles.primary(
                    Theme.of(context).brightness == Brightness.dark,
                  ),
                  onTap: () => provider.setRecommendedOnly(
                    !provider.showRecommendedOnly,
                  ),
                ),
                const SizedBox(width: 8),
              ],
              _QuickPill(
                key: const ValueKey('course-filter-all'),
                label: 'course.langAll'.tr(),
                isSelected:
                    !provider.hasActiveFilters && !provider.showRecommendedOnly,
                color: AppColorRoles.primary(
                  Theme.of(context).brightness == Brightness.dark,
                ),
                onTap: () {
                  if (provider.hasActiveFilters) {
                    provider.clearFilters();
                  } else {
                    provider.setRecommendedOnly(false);
                  }
                },
              ),
              const SizedBox(width: 8),

              // "My Enrollments" pill
              _QuickPill(
                label: 'course.myEnrollments'.tr(),
                icon: Icons.school_rounded,
                isSelected: enrolledOnly,
                color: AppColors.orange,
                onTap: () {
                  provider.setClientFilters(enrolledOnly: !enrolledOnly);
                },
              ),
              const SizedBox(width: 8),

              // CEFR level pills
              for (final lvl in _cefrLevels) ...[
                _QuickPill(
                  label: courseLevelBadgeLabel(lvl),
                  isSelected: selectedLevel?.toUpperCase() == lvl,
                  level: lvl,
                  onTap: () {
                    final next = selectedLevel?.toUpperCase() == lvl
                        ? null
                        : lvl;
                    provider.filterByLevel(next);
                  },
                ),
                const SizedBox(width: 8),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

class _QuickPill extends StatelessWidget {
  final String label;
  final IconData? icon;
  final bool isSelected;
  final Color? color;
  final String? level;
  final VoidCallback onTap;

  const _QuickPill({
    super.key,
    required this.label,
    this.icon,
    required this.isSelected,
    this.color,
    this.level,
    required this.onTap,
  }) : assert((color == null) != (level == null));

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final code = level;
    final palette = code == null ? null : CefrBadge.colorsForLevel(code, theme);
    final accent = palette?.foreground ?? AppColorRoles.accent(color!, isDark);
    final onSolid =
        palette?.onSolid ??
        (ThemeData.estimateBrightnessForColor(accent) == Brightness.light
            ? AppColors.backgroundDark
            : AppColors.surfaceLight);
    final foreground = isSelected ? onSolid : accent;
    final restingFill = isDark
        ? AppColors.surfaceDarkElevated.withValues(alpha: 0.94)
        : AppColors.surfaceLight.withValues(alpha: 0.96);
    return Material(
      color: Colors.transparent,
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(AppRadius.pill),
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 180),
          curve: Curves.easeOutCubic,
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
          decoration: BoxDecoration(
            color: isSelected ? accent : palette?.background ?? restingFill,
            border: Border.all(
              color: isSelected
                  ? accent
                  : theme.colorScheme.outlineVariant.withValues(
                      alpha: isDark ? 0.45 : 0.65,
                    ),
            ),
            borderRadius: BorderRadius.circular(AppRadius.pill),
            boxShadow: isSelected ? AppShadows.softLow(theme) : const [],
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (icon != null) ...[
                Icon(icon, size: 15, color: foreground),
                const SizedBox(width: 6),
              ],
              Text(
                label,
                style: theme.textTheme.labelMedium?.copyWith(
                  color: foreground,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Category Section Widget
/// Displays a category title with horizontally scrolling course cards
class _CategorySection extends StatelessWidget {
  final String categoryId;
  final String? categorySlug;
  final String title;
  final String description;
  final IconData icon;
  final Color color;
  final List<CourseEntity> courses;
  final void Function(
    CourseEntity course,
    String heroTag,
    String fallbackThumbnailUrl,
  )
  onCourseTap;
  final VoidCallback? onSeeAll;

  // The card shadow (blur 20, dy 6) is wider than the card margin, and a
  // horizontal list clips at its viewport, so the strip reserves the room.
  static const double _shadowTop = 8;
  static const double _shadowBottom = 26;

  const _CategorySection({
    required this.categoryId,
    this.categorySlug,
    required this.title,
    required this.description,
    required this.icon,
    required this.color,
    required this.courses,
    required this.onCourseTap,
    this.onSeeAll,
  });

  @override
  Widget build(BuildContext context) {
    final screenWidth = MediaQuery.sizeOf(context).width;
    final isCompactMobile = screenWidth < 390;
    final isWide = screenWidth >= 600;
    final cardWidth = isCompactMobile ? 164.0 : (isWide ? 208.0 : 186.0);
    final listHeight = _HorizontalCourseCard.heightFor(
      context,
      cardWidth: cardWidth,
      compact: isCompactMobile,
    );

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        // Category Header
        Padding(
          padding: EdgeInsets.fromLTRB(
            isCompactMobile ? 14 : AppSpacing.lg,
            isCompactMobile ? 8 : 10,
            isCompactMobile ? 10 : AppSpacing.md,
            isCompactMobile ? 6 : AppSpacing.sm,
          ),
          child: Row(
            children: [
              Container(
                padding: EdgeInsets.all(isCompactMobile ? 8 : 9),
                decoration: BoxDecoration(
                  color: color.withValues(alpha: 0.14),
                  borderRadius: BorderRadius.circular(AppRadius.md),
                  border: Border.all(color: color.withValues(alpha: 0.24)),
                ),
                child: Icon(
                  icon,
                  color: color,
                  size: isCompactMobile ? 18 : 20,
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      title,
                      style: Theme.of(context).textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.w800,
                        letterSpacing: -0.2,
                      ),
                    ),
                    Text(
                      description,
                      style: Theme.of(context).textTheme.bodySmall?.copyWith(
                        color: Theme.of(context).colorScheme.onSurfaceVariant,
                      ),
                    ),
                  ],
                ),
              ),
              if (onSeeAll != null)
                TextButton(
                  onPressed: onSeeAll,
                  style: TextButton.styleFrom(
                    foregroundColor: color,
                    backgroundColor: color.withValues(alpha: 0.10),
                    shape: const StadiumBorder(),
                    padding: const EdgeInsets.symmetric(
                      horizontal: 12,
                      vertical: 6,
                    ),
                    minimumSize: const Size(0, 34),
                  ),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Text(
                        'common.seeAll'.tr(),
                        style: const TextStyle(
                          fontWeight: FontWeight.w700,
                          fontSize: 12,
                        ),
                      ),
                      const SizedBox(width: 2),
                      Icon(Icons.chevron_right_rounded, size: 16, color: color),
                    ],
                  ),
                ),
            ],
          ),
        ),

        // Horizontal Course List
        SizedBox(
          height: listHeight + _shadowTop + _shadowBottom,
          child: HorizontalShelf(
            child: ListView.builder(
              scrollDirection: Axis.horizontal,
              padding: EdgeInsets.fromLTRB(
                isCompactMobile ? 10 : AppSpacing.md,
                _shadowTop,
                isCompactMobile ? 10 : AppSpacing.md,
                _shadowBottom,
              ),
              itemCount: courses.length,
              itemExtent: cardWidth + 8,
              cacheExtent: 400,
              itemBuilder: (context, index) {
                final course = courses[index];
                // Scope Hero tag to this section to keep Hero tags unique.
                final heroTag =
                    'discovery-course-image-$categoryId-${course.id}';
                return RepaintBoundary(
                  child: _HorizontalCourseCard(
                    key: ValueKey(heroTag),
                    course: course,
                    categorySlug: categorySlug,
                    heroTag: heroTag,
                    compact: isCompactMobile,
                    cardWidth: cardWidth,
                    onTap: (fallbackThumbnailUrl) =>
                        onCourseTap(course, heroTag, fallbackThumbnailUrl),
                  ),
                );
              },
            ),
          ),
        ),
      ],
    );
  }
}

/// Horizontal Course Card Widget
/// Compact card design for horizontal scrolling with enhanced hero images
class _HorizontalCourseCard extends StatelessWidget {
  final CourseEntity course;
  final String? categorySlug;
  final String heroTag;
  final bool compact;
  final double cardWidth;
  final ValueChanged<String> onTap;

  const _HorizontalCourseCard({
    super.key,
    required this.course,
    this.categorySlug,
    required this.heroTag,
    this.compact = false,
    this.cardWidth = 186.0,
    required this.onTap,
  });

  String get _fallbackUrl =>
      courseFallbackThumbnailUrl(course, preferredCategorySlug: categorySlug);

  bool get _isCompleted =>
      course.isEnrolled == true && (course.userProgress ?? 0) >= 100;

  static const double _barSlot = 5 + 5;

  static TextStyle? _titleStyle(BuildContext context) => Theme.of(
    context,
  ).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w700, height: 1.2);

  static TextStyle? _descStyle(BuildContext context, bool compact) =>
      Theme.of(context).textTheme.bodySmall?.copyWith(
        color: Theme.of(context).colorScheme.onSurfaceVariant,
        fontSize: compact ? 11 : 11.5,
        height: 1.25,
      );

  static TextStyle? _chipStyle(BuildContext context, bool compact) =>
      Theme.of(context).textTheme.labelSmall?.copyWith(
        fontWeight: FontWeight.w600,
        fontSize: compact ? 10 : 10.5,
      );

  /// Rendered height of [lines] lines of [style] at the current text scale.
  static double _linesHeight(
    BuildContext context,
    TextStyle? style,
    int lines,
  ) {
    final painter = TextPainter(
      text: TextSpan(text: List.filled(lines, 'Ag').join('\n'), style: style),
      textScaler: MediaQuery.textScalerOf(context),
      textDirection: Directionality.of(context),
    )..layout();
    final height = painter.height;
    painter.dispose();
    return height;
  }

  /// Card height measured from the same styles the card draws with, so a
  /// long title, a large text scale or a narrow phone never overflows it.
  /// Every card reserves two title lines and the progress-bar slot, which
  /// keeps the stats rows of neighbouring cards on one line.
  static double heightFor(
    BuildContext context, {
    required double cardWidth,
    required bool compact,
  }) {
    final chipText = _linesHeight(context, _chipStyle(context, compact), 1);
    return 8 + // card margin
        cardWidth / (compact ? 16 / 9 : 16 / 10) +
        2 * (compact ? 9.0 : 10.0) +
        _linesHeight(context, _titleStyle(context), 2) +
        3 +
        _linesHeight(context, _descStyle(context, compact), 1) +
        8 + // minimum gap above the stats
        (chipText > 12 ? chipText : 12) +
        6 + // chip vertical padding
        _barSlot +
        2; // surface border
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    const cardRadius = AppRadius.lg;
    final contentPadding = compact ? 10.0 : 11.0;
    final imageAspectRatio = compact ? 16 / 9 : 16 / 10;
    final description = course.description?.trim();
    final hasDescription = description != null && description.isNotEmpty;

    return Container(
      width: cardWidth,
      margin: const EdgeInsets.symmetric(
        horizontal: AppSpacing.xs,
        vertical: 4,
      ),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(cardRadius),
        border: Border.all(
          color: Theme.of(
            context,
          ).colorScheme.outlineVariant.withValues(alpha: isDark ? 0.32 : 0.45),
        ),
      ),
      child: AppSurface(
        radius: BorderRadius.circular(cardRadius - 1),
        onTap: () => onTap(_fallbackUrl),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            // Enhanced Hero Thumbnail with top & bottom scrims
            Hero(
              tag: heroTag,
              child: ClipRRect(
                borderRadius: BorderRadius.vertical(
                  top: Radius.circular(cardRadius),
                ),
                child: AspectRatio(
                  aspectRatio: imageAspectRatio,
                  child: Stack(
                    fit: StackFit.expand,
                    children: [
                      // Background image or placeholder
                      _buildCourseThumbnail(context),

                      // Subtle top & bottom scrims for badge contrast and depth
                      Container(
                        decoration: BoxDecoration(
                          gradient: LinearGradient(
                            begin: Alignment.topCenter,
                            end: Alignment.bottomCenter,
                            colors: [
                              AppColors.slate900.withValues(alpha: 0.35),
                              Colors.transparent,
                              AppColors.slate900.withValues(alpha: 0.22),
                            ],
                            stops: const [0.0, 0.55, 1.0],
                          ),
                        ),
                      ),

                      Positioned(
                        top: 8,
                        left: 8,
                        right: _isCompleted ? 36 : 8,
                        child: Align(
                          alignment: Alignment.topLeft,
                          child: CefrBadge(
                            level: courseCefrCode(course.level),
                            label: courseLevelBadgeLabel(course.level),
                            size: CefrBadgeSize.small,
                            onColored: true,
                          ),
                        ),
                      ),

                      if (_isCompleted)
                        Positioned(
                          top: 8,
                          right: 8,
                          child: Container(
                            padding: const EdgeInsets.all(4),
                            decoration: BoxDecoration(
                              color: AppColors.greenSuccessBright,
                              shape: BoxShape.circle,
                              border: Border.all(
                                color: Theme.of(context).colorScheme.surface,
                                width: 1.5,
                              ),
                              boxShadow: [
                                BoxShadow(
                                  color: AppColors.slate900.withValues(
                                    alpha: 0.25,
                                  ),
                                  blurRadius: 4,
                                  offset: const Offset(0, 2),
                                ),
                              ],
                            ),
                            child: const Icon(
                              Icons.check_rounded,
                              size: 12,
                              color: AppColors.surfaceLight,
                            ),
                          ),
                        ),
                    ],
                  ),
                ),
              ),
            ),

            // Content
            Expanded(
              child: Padding(
                padding: EdgeInsets.symmetric(
                  horizontal: contentPadding,
                  vertical: compact ? 9.0 : 10.0,
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    // Title always takes two lines so descriptions line up.
                    SizedBox(
                      height: _linesHeight(context, _titleStyle(context), 2),
                      child: Text(
                        course.title,
                        style: _titleStyle(context),
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),

                    if (hasDescription) ...[
                      const SizedBox(height: 3),
                      Text(
                        description,
                        style: _descStyle(context, compact),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ],

                    const Spacer(),

                    // Stats row with explicit unit ("20 bài học" + XP or progress)
                    Row(
                      children: [
                        Flexible(
                          child: _buildStatChip(
                            context,
                            icon: Icons.menu_book_rounded,
                            value: 'course.totalLessonsCount'.tr(
                              namedArgs: {'count': '${course.totalLessons}'},
                            ),
                            color: AppColorRoles.primary(isDark),
                          ),
                        ),
                        const SizedBox(width: 6),
                        if (course.isEnrolled == true)
                          _buildProgressChip(context, course.userProgress ?? 0)
                        else if (course.totalXp > 0)
                          _buildStatChip(
                            context,
                            icon: Icons.bolt_rounded,
                            value: '${course.totalXp} XP',
                            color: AppColors.warningDark,
                          ),
                      ],
                    ),

                    // Progress indicator when enrolled; the slot is kept
                    // either way so every card's stats sit on one line.
                    if (course.isEnrolled != true)
                      const SizedBox(height: _barSlot)
                    else ...[
                      const SizedBox(height: 5),
                      ClipRRect(
                        borderRadius: BorderRadius.circular(AppRadius.pill),
                        child: LearningProgressMotion(
                          scopeId: course.id,
                          value: (course.userProgress ?? 0) / 100,
                          builder: (context, fraction) =>
                              LinearProgressIndicator(
                                value: fraction,
                                backgroundColor: isDark
                                    ? AppColors.grey700
                                    : AppColors.grey200,
                                minHeight: 5,
                                valueColor: AlwaysStoppedAnimation<Color>(
                                  _getProgressColor(
                                    course.userProgress ?? 0,
                                    isDark: isDark,
                                  ),
                                ),
                              ),
                        ),
                      ),
                    ],
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildCourseThumbnail(BuildContext context) {
    final primaryUrl = course.thumbnailUrl?.trim();
    final fallbackUrl = _fallbackUrl;
    final hash = course.id.hashCode;
    final gradientColors = _getGradientFromHash(hash);
    Widget gradientLoading() => Container(
      decoration: BoxDecoration(
        gradient: LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: gradientColors,
        ),
      ),
    );

    Widget finalFallback(BuildContext ctx) => Container(
      decoration: BoxDecoration(
        gradient: LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: gradientColors,
        ),
      ),
      child: Center(
        child: Container(
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(
            color: AppColors.surfaceLight.withValues(alpha: 0.2),
            shape: BoxShape.circle,
          ),
          child: const Icon(
            Icons.school,
            size: 32,
            color: AppColors.surfaceLight,
          ),
        ),
      ),
    );

    Widget networkThumbnail(String url, {required Widget Function() onError}) =>
        CourseNetworkImage(
          url: url,
          placeholder: gradientLoading(),
          onError: onError,
        );

    // DB thumbnail exists: try it first, fall back to computed URL on error
    if (primaryUrl != null && primaryUrl.isNotEmpty) {
      return networkThumbnail(
        primaryUrl,
        onError: () => networkThumbnail(
          fallbackUrl,
          onError: () => finalFallback(context),
        ),
      );
    }

    return networkThumbnail(fallbackUrl, onError: () => finalFallback(context));
  }

  List<Color> _getGradientFromHash(int hash) {
    final gradients = _courseCardGradients;
    return gradients[hash.abs() % gradients.length];
  }

  Color _getProgressColor(double progress, {bool isDark = false}) {
    if (progress >= 80) return AppColors.greenSuccessBright;
    if (progress >= 50) return AppColors.orange;
    return AppColorRoles.primary(isDark);
  }

  Widget _buildStatChip(
    BuildContext context, {
    required IconData icon,
    required String value,
    required Color color,
  }) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 3),
      decoration: BoxDecoration(
        color: color.withValues(alpha: isDark ? 0.16 : 0.09),
        borderRadius: BorderRadius.circular(AppRadius.sm),
        border: Border.all(
          color: color.withValues(alpha: isDark ? 0.28 : 0.18),
          width: 0.5,
        ),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 12, color: color),
          const SizedBox(width: 4),
          Flexible(
            child: Text(
              value,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: _chipStyle(context, compact)?.copyWith(color: color),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildProgressChip(BuildContext context, double progress) {
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.sm,
        vertical: 3,
      ),
      decoration: BoxDecoration(
        color: _getProgressColor(
          progress,
          isDark: Theme.of(context).brightness == Brightness.dark,
        ).withValues(alpha: 0.1),
        borderRadius: BorderRadius.circular(AppRadius.sm),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(
            progress >= 100 ? Icons.check_circle_rounded : Icons.trending_up,
            size: 12,
            color: _getProgressColor(
              progress,
              isDark: Theme.of(context).brightness == Brightness.dark,
            ),
          ),
          const SizedBox(width: 4),
          Text(
            progress >= 100
                ? 'course.completed'.tr()
                : '${LearningProgressMotion.percentLabel(progress)}%',
            style: _chipStyle(context, compact)?.copyWith(
              color: _getProgressColor(
                progress,
                isDark: Theme.of(context).brightness == Brightness.dark,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/// Filter Sheet Widget
class _FilterSheet extends StatefulWidget {
  const _FilterSheet();

  @override
  State<_FilterSheet> createState() => _FilterSheetState();
}

class _FilterSheetState extends State<_FilterSheet> {
  late String? _language;
  late String? _level;
  late String? _categorySlug;
  late bool _enrolledOnly;
  late String _sortOrder;
  late bool _recommendedOnly;

  static const _levels = <String?>[null, 'A1', 'A2', 'B1', 'B2', 'C1', 'C2'];

  static const _sortOptions = [
    ('course.sort.default', 'default', Icons.sort),
    ('course.sort.lessons', 'lessons', Icons.book_outlined),
    ('course.sort.xp', 'xp', Icons.star_outline),
    ('course.sort.az', 'az', Icons.sort_by_alpha),
  ];

  @override
  void initState() {
    super.initState();
    final p = context.read<CourseProvider>();
    _language = p.selectedLanguage;
    _level = p.selectedLevel;
    _categorySlug = p.selectedCategorySlug;
    _enrolledOnly = p.showEnrolledOnly;
    _sortOrder = p.sortOrder;
    _recommendedOnly = p.showRecommendedOnly;
  }

  bool get _hasAnyFilter =>
      _language != null ||
      _level != null ||
      _categorySlug != null ||
      _enrolledOnly ||
      _sortOrder != 'default' ||
      _recommendedOnly;

  Future<void> _applyFilters() async {
    final provider = context.read<CourseProvider>();
    final serverParamsChanged =
        _language != provider.selectedLanguage ||
        _level != provider.selectedLevel;

    // Apply client-side filters first (instant)
    provider.setClientFilters(
      categorySlug: _categorySlug,
      clearCategory: _categorySlug == null,
      enrolledOnly: _enrolledOnly,
      sortOrder: _sortOrder,
    );
    provider.setRecommendedOnly(_recommendedOnly);

    if (serverParamsChanged) {
      await provider.loadCourses(page: 1, language: _language, level: _level);
    }

    if (mounted) Navigator.pop(context);
  }

  void _clearAll() {
    setState(() {
      _language = null;
      _level = null;
      _categorySlug = null;
      _enrolledOnly = false;
      _sortOrder = 'default';
      _recommendedOnly = false;
    });
  }

  @override
  Widget build(BuildContext context) {
    final provider = context.watch<CourseProvider>();
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final primaryAccent = AppColorRoles.primary(isDark);
    final categories = provider.categories;

    return DraggableScrollableSheet(
      initialChildSize: 0.75,
      minChildSize: 0.4,
      maxChildSize: 0.92,
      expand: false,
      builder: (context, scrollController) {
        return Container(
          decoration: BoxDecoration(
            color: Theme.of(context).colorScheme.surface,
            borderRadius: const BorderRadius.vertical(
              top: Radius.circular(AppRadius.xl),
            ),
          ),
          child: Column(
            children: [
              // Handle + header (fixed)
              Padding(
                padding: const EdgeInsets.fromLTRB(20, AppSpacing.md, 20, 0),
                child: Column(
                  children: [
                    Center(
                      child: Container(
                        width: 40,
                        height: 4,
                        decoration: BoxDecoration(
                          color: AppColors.grey300,
                          borderRadius: BorderRadius.circular(2),
                        ),
                      ),
                    ),
                    const SizedBox(height: 16),
                    Row(
                      children: [
                        Container(
                          padding: const EdgeInsets.all(10),
                          decoration: BoxDecoration(
                            color: primaryAccent,
                            borderRadius: BorderRadius.circular(AppRadius.md),
                          ),
                          child: Icon(
                            Icons.tune_rounded,
                            color: isDark
                                ? AppColors.backgroundDark
                                : AppColors.surfaceLight,
                            size: 20,
                          ),
                        ),
                        const SizedBox(width: 12),
                        Flexible(
                          child: Text(
                            'course.filterCourses'.tr(),
                            style: Theme.of(context).textTheme.titleLarge
                                ?.copyWith(fontWeight: FontWeight.bold),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                        const Spacer(),
                        if (_hasAnyFilter)
                          TextButton(
                            onPressed: _clearAll,
                            style: TextButton.styleFrom(
                              foregroundColor: AppColors.errorBright,
                            ),
                            child: Text('common.clear'.tr()),
                          ),
                      ],
                    ),
                    const SizedBox(height: 4),
                  ],
                ),
              ),
              const Divider(height: 1),

              // Scrollable filter sections
              Expanded(
                child: ListView(
                  controller: scrollController,
                  padding: const EdgeInsets.fromLTRB(20, AppSpacing.lg, 20, 16),
                  children: [
                    if (provider.hasRecommendations) ...[
                      Wrap(
                        spacing: 8,
                        runSpacing: 8,
                        children: [
                          _Chip(
                            key: const ValueKey('sheet-recommended'),
                            label: 'recs.course'.tr(),
                            isSelected: _recommendedOnly,
                            color: primaryAccent,
                            onTap: () =>
                                setState(() => _recommendedOnly = true),
                          ),
                          _Chip(
                            key: const ValueKey('sheet-all-courses'),
                            label: 'course.langAll'.tr(),
                            isSelected: !_recommendedOnly,
                            color: AppColors.grey500,
                            onTap: () =>
                                setState(() => _recommendedOnly = false),
                          ),
                        ],
                      ),
                      const SizedBox(height: 24),
                    ],
                    // ── Language ──────────────────────────────────────
                    _SectionHeader(label: 'common.language'.tr()),
                    const SizedBox(height: 12),
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: [
                        _Chip(
                          label: 'course.langAll'.tr(),
                          isSelected: _language == null,
                          color: AppColors.grey500,
                          onTap: () => setState(() => _language = null),
                        ),
                        _Chip(
                          label: 'course.langEnglish'.tr(),
                          isSelected:
                              _language == 'en' || _language == 'English',
                          color: primaryAccent,
                          prefix: _LangBadge(
                            'EN',
                            primaryAccent,
                            _language == 'en' || _language == 'English',
                          ),
                          onTap: () => setState(() => _language = 'en'),
                        ),
                        _Chip(
                          label: 'course.langSpanish'.tr(),
                          isSelected:
                              _language == 'es' || _language == 'Spanish',
                          color: AppColors.orange,
                          prefix: _LangBadge(
                            'ES',
                            AppColors.orange,
                            _language == 'es' || _language == 'Spanish',
                          ),
                          onTap: () => setState(() => _language = 'es'),
                        ),
                        _Chip(
                          label: 'course.langVietnamese'.tr(),
                          isSelected:
                              _language == 'vi' || _language == 'Vietnamese',
                          color: AppColors.errorBright,
                          prefix: _LangBadge(
                            'VI',
                            AppColors.errorBright,
                            _language == 'vi' || _language == 'Vietnamese',
                          ),
                          onTap: () => setState(() => _language = 'vi'),
                        ),
                      ],
                    ),

                    const SizedBox(height: 24),

                    // ── Level ─────────────────────────────────────────
                    _SectionHeader(label: 'common.level'.tr()),
                    const SizedBox(height: 12),
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: _levels
                          .map(
                            (e) => _Chip(
                              label: e == null
                                  ? 'course.langAll'.tr()
                                  : courseLevelBadgeLabel(e),
                              isSelected: _level?.toUpperCase() == e,
                              color: e == null ? AppColors.grey500 : null,
                              level: e,
                              onTap: () => setState(() => _level = e),
                            ),
                          )
                          .toList(),
                    ),

                    // ── Category ──────────────────────────────────────
                    if (categories.isNotEmpty) ...[
                      const SizedBox(height: 24),
                      _SectionHeader(label: 'topics.category'.tr()),
                      const SizedBox(height: 12),
                      Wrap(
                        spacing: 8,
                        runSpacing: 8,
                        children: [
                          _Chip(
                            label: 'course.langAll'.tr(),
                            isSelected: _categorySlug == null,
                            color: AppColors.grey500,
                            onTap: () => setState(() => _categorySlug = null),
                          ),
                          ...categories.map(
                            (cat) => _Chip(
                              label: courseCategoryTitle(cat),
                              isSelected: _categorySlug == cat.slug,
                              color: courseCategoryColor(
                                colorHex: cat.color,
                                slugOrName: cat.slug,
                                isDark: isDark,
                              ),
                              onTap: () => setState(
                                () => _categorySlug = _categorySlug == cat.slug
                                    ? null
                                    : cat.slug,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ],

                    const SizedBox(height: 24),

                    // ── Enrolled ──────────────────────────────────────
                    _SectionHeader(label: 'course.myEnrollments'.tr()),
                    const SizedBox(height: 12),
                    GestureDetector(
                      onTap: () =>
                          setState(() => _enrolledOnly = !_enrolledOnly),
                      child: AnimatedContainer(
                        duration: const Duration(milliseconds: 200),
                        padding: const EdgeInsets.symmetric(
                          horizontal: AppSpacing.lg,
                          vertical: AppSpacing.md,
                        ),
                        decoration: BoxDecoration(
                          color: _enrolledOnly
                              ? AppColors.warningDark.withValues(alpha: 0.12)
                              : AppColors.grey500.withValues(alpha: 0.07),
                          borderRadius: BorderRadius.circular(AppRadius.lg),
                        ),
                        child: Row(
                          children: [
                            Icon(
                              Icons.school,
                              size: 18,
                              color: _enrolledOnly
                                  ? AppColors.warningDark
                                  : AppColors.grey500,
                            ),
                            const SizedBox(width: 10),
                            Flexible(
                              child: Text(
                                'course.showEnrolledOnly'.tr(),
                                style: Theme.of(context).textTheme.bodyMedium
                                    ?.copyWith(
                                      fontWeight: FontWeight.w600,

                                      color: _enrolledOnly
                                          ? AppColors.warningDark
                                          : (isDark
                                                ? AppColors.textOnDarkSecondary
                                                : AppColors.textDark),
                                    ),
                                maxLines: 2,
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                            const Spacer(),
                            Switch.adaptive(
                              value: _enrolledOnly,
                              onChanged: (v) =>
                                  setState(() => _enrolledOnly = v),
                              activeThumbColor: AppColors.warningDark,
                              activeTrackColor: AppColors.warningDark
                                  .withValues(alpha: 0.4),
                            ),
                          ],
                        ),
                      ),
                    ),

                    const SizedBox(height: 24),

                    // ── Sort By ───────────────────────────────────────
                    _SectionHeader(label: 'course.sortBy'.tr()),
                    const SizedBox(height: 12),
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: _sortOptions
                          .map(
                            (s) => _Chip(
                              label: s.$1.tr(),
                              isSelected: _sortOrder == s.$2,
                              color: AppColors.primary,
                              prefix: Icon(
                                s.$3,
                                size: 14,
                                color: _sortOrder == s.$2
                                    ? AppColors.textInverted
                                    : AppColors.primary,
                              ),
                              onTap: () => setState(() => _sortOrder = s.$2),
                            ),
                          )
                          .toList(),
                    ),

                    const SizedBox(height: 32),
                  ],
                ),
              ),

              // Apply button (fixed at bottom)
              Container(
                padding: EdgeInsets.fromLTRB(
                  20,
                  AppSpacing.md,
                  20,
                  12 + MediaQuery.of(context).padding.bottom,
                ),
                decoration: BoxDecoration(
                  color: Theme.of(context).colorScheme.surface,
                  border: Border(
                    top: BorderSide(
                      color: isDark
                          ? AppColors.borderDarkSoft
                          : AppColors.grey300,
                    ),
                  ),
                ),
                child: SizedBox(
                  width: double.infinity,
                  height: 50,
                  child: FilledButton(
                    onPressed: _applyFilters,
                    style: FilledButton.styleFrom(
                      backgroundColor: primaryAccent,
                      shape: RoundedRectangleBorder(
                        borderRadius: AppRadius.mdAll,
                      ),
                    ),
                    child: Text(
                      'course.applyFilters'.tr(),
                      style: Theme.of(context).textTheme.bodyLarge?.copyWith(
                        fontWeight: FontWeight.bold,
                      ),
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

/// Compact section header row used inside _FilterSheet
class _SectionHeader extends StatelessWidget {
  final String label;

  const _SectionHeader({required this.label});

  @override
  Widget build(BuildContext context) {
    return Text(
      label,
      style: Theme.of(
        context,
      ).textTheme.bodyLarge?.copyWith(fontWeight: FontWeight.bold),
    );
  }
}

/// Animated filter chip used inside _FilterSheet
class _Chip extends StatelessWidget {
  final String label;
  final bool isSelected;
  final Color? color;
  final String? level;
  final Widget? prefix;
  final VoidCallback onTap;

  const _Chip({
    super.key,
    required this.label,
    required this.isSelected,
    this.color,
    this.level,
    this.prefix,
    required this.onTap,
  }) : assert((color == null) != (level == null));

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final code = level;
    final palette = code == null ? null : CefrBadge.colorsForLevel(code, theme);
    final accent = palette?.foreground ?? color!;
    final onSolid = palette?.onSolid ?? AppColors.textInverted;
    return TapTarget(
      onTap: onTap,
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 180),
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.lg,
          vertical: 8,
        ),
        decoration: BoxDecoration(
          gradient: isSelected && palette == null
              ? LinearGradient(colors: [accent, accent.withValues(alpha: 0.8)])
              : null,
          color: isSelected
              ? palette?.foreground
              : palette?.background ?? accent.withValues(alpha: 0.1),
          borderRadius: BorderRadius.circular(AppRadius.xl),
          boxShadow: isSelected
              ? [
                  BoxShadow(
                    color: accent.withValues(alpha: 0.3),
                    blurRadius: 8,
                    offset: const Offset(0, 2),
                  ),
                ]
              : null,
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            if (prefix != null) ...[prefix!, const SizedBox(width: 6)],
            Text(
              label,
              style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                color: isSelected ? onSolid : accent,
                fontWeight: FontWeight.w600,
              ),
            ),
            if (isSelected) ...[
              const SizedBox(width: 4),
              Icon(Icons.check, size: 14, color: onSolid),
            ],
          ],
        ),
      ),
    );
  }
}

/// Language badge prefix (e.g. "EN", "ES") inside a chip
class _LangBadge extends StatelessWidget {
  final String code;
  final Color color;
  final bool isSelected;

  const _LangBadge(this.code, this.color, this.isSelected);

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.xs,
        vertical: 1,
      ),
      decoration: BoxDecoration(
        color: isSelected
            ? AppColors.textInverted.withValues(alpha: 0.2)
            : color.withValues(alpha: 0.2),
        borderRadius: BorderRadius.circular(4),
      ),
      child: Text(
        code,
        style: Theme.of(context).textTheme.labelSmall?.copyWith(
          fontWeight: FontWeight.bold,
          color: isSelected ? AppColors.textInverted : color,
        ),
      ),
    );
  }
}
