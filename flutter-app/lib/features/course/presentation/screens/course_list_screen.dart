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

part 'course_list/course_banner.dart';
part 'course_list/course_filters.dart';
part 'course_list/course_cards.dart';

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
