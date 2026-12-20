import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:lexilingo_app/core/widgets/horizontal_shelf.dart';
import 'package:lexilingo_app/core/widgets/learning_progress_motion.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/app_icon_tile.dart';
import 'package:lexilingo_app/core/widgets/app_surface.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/widgets/widgets.dart';
import 'package:lexilingo_app/features/course/presentation/providers/course_provider.dart';
import 'package:lexilingo_app/features/course/presentation/screens/course_detail_screen.dart';
import 'package:lexilingo_app/features/course/presentation/utils/course_labels.dart';
import 'package:lexilingo_app/features/course/presentation/utils/course_thumbnail_resolver.dart';
import 'package:lexilingo_app/features/course/domain/entities/course_entity.dart';
import 'package:lexilingo_app/features/course/domain/entities/course_category_entity.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';

/// Sort options for courses
enum CourseSortOption {
  newest('course.sort.newest', Icons.access_time),
  popular('course.sort.popular', Icons.trending_up),
  alphabetical('course.sort.az', Icons.sort_by_alpha),
  level('course.sort.level', Icons.signal_cellular_alt);

  const CourseSortOption(this.label, this.icon);
  final String label;
  final IconData icon;
}

/// Category Detail Screen
/// Every course of one topic: a hero summary, sort chips and a list or grid.
class CategoryDetailScreen extends StatefulWidget {
  final String categoryId;

  const CategoryDetailScreen({super.key, required this.categoryId});

  @override
  State<CategoryDetailScreen> createState() => _CategoryDetailScreenState();
}

class _CategoryDetailScreenState extends State<CategoryDetailScreen> {
  final ScrollController _scrollController = ScrollController();
  bool _isGridView = false;
  CourseSortOption _sortOption = CourseSortOption.newest;

  @override
  void initState() {
    super.initState();
    _scrollController.addListener(_onScroll);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      context.read<CourseProvider>().loadCoursesByCategory(widget.categoryId);
    });
  }

  @override
  void dispose() {
    _scrollController.dispose();
    super.dispose();
  }

  void _onScroll() {
    if (!_scrollController.hasClients) return;
    final position = _scrollController.position;
    if (position.pixels < position.maxScrollExtent - 320) return;
    _loadNextPage();
  }

  void _loadNextPage() {
    final provider = context.read<CourseProvider>();
    if (!provider.hasMoreCategoryPages ||
        provider.isLoadingCategoryCourses ||
        provider.categoryCoursesError != null) {
      return;
    }
    provider.loadCoursesByCategory(
      widget.categoryId,
      page: provider.categoryPage + 1,
      append: true,
    );
  }

  List<CourseEntity> _sortCourses(List<CourseEntity> courses) {
    final sorted = List<CourseEntity>.from(courses);
    switch (_sortOption) {
      case CourseSortOption.newest:
        sorted.sort((a, b) => b.createdAt.compareTo(a.createdAt));
        break;
      case CourseSortOption.popular:
        sorted.sort((a, b) => b.totalXp.compareTo(a.totalXp));
        break;
      case CourseSortOption.alphabetical:
        sorted.sort(
          (a, b) => a.title.toLowerCase().compareTo(b.title.toLowerCase()),
        );
        break;
      case CourseSortOption.level:
        sorted.sort(
          (a, b) =>
              courseLevelOrder(a.level).compareTo(courseLevelOrder(b.level)),
        );
        break;
    }
    return sorted;
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return Consumer<CourseProvider>(
      builder: (context, provider, child) {
        // A first page that does not fill the screen cannot be scrolled, so
        // nothing would ever ask for the next one.
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (mounted) _onScroll();
        });
        CourseCategoryEntity? matchedCategory;
        for (final cat in provider.categories) {
          if (cat.id == widget.categoryId || cat.slug == widget.categoryId) {
            matchedCategory = cat;
            break;
          }
        }
        final category =
            matchedCategory ??
            (provider.categories.isNotEmpty
                ? provider.categories.first
                : CourseCategoryEntity(
                    id: widget.categoryId,
                    name: courseCategoryLabelFromSlug(widget.categoryId),
                    slug: widget.categoryId,
                    courseCount: 0,
                  ));
        final categoryColor = courseCategoryColor(
          colorHex: category.color,
          slugOrName: category.slug,
          isDark: isDark,
        );
        final categoryIcon = courseCategoryIcon(
          iconName: category.icon,
          slugOrName: category.slug,
        );
        final courses = provider.categoryCourses;
        final loadingFirst =
            provider.isLoadingCategoryCourses && courses.isEmpty;
        final failedFirst =
            provider.categoryCoursesError != null && courses.isEmpty;
        final sorted = _sortCourses(courses);

        return Scaffold(
          appBar: AppBar(title: Text(courseCategoryTitle(category))),
          body: ContentWidth(
            child: RefreshIndicator(
              onRefresh: () =>
                  provider.loadCoursesByCategory(widget.categoryId),
              child: CustomScrollView(
                controller: _scrollController,
                physics: const AlwaysScrollableScrollPhysics(),
                slivers: [
                  SliverPadding(
                    padding: const EdgeInsets.fromLTRB(
                      AppSpacing.lg,
                      AppSpacing.sm,
                      AppSpacing.lg,
                      AppSpacing.lg,
                    ),
                    sliver: SliverToBoxAdapter(
                      child: _CategoryHero(
                        title: courseCategoryTitle(category),
                        icon: categoryIcon,
                        color: categoryColor,
                        courses: courses,
                        showStats: !loadingFirst && !failedFirst,
                      ),
                    ),
                  ),
                  if (!loadingFirst && !failedFirst && courses.isNotEmpty)
                    SliverToBoxAdapter(
                      child: _Toolbar(
                        sortOption: _sortOption,
                        isGridView: _isGridView,
                        color: categoryColor,
                        onSort: (option) =>
                            setState(() => _sortOption = option),
                        onToggleView: () =>
                            setState(() => _isGridView = !_isGridView),
                      ),
                    ),
                  if (loadingFirst)
                    const SliverFillRemaining(
                      hasScrollBody: false,
                      child: SkeletonList(
                        itemCount: 4,
                        padding: EdgeInsets.all(AppSpacing.lg),
                      ),
                    )
                  else if (failedFirst)
                    SliverFillRemaining(
                      hasScrollBody: false,
                      child: ErrorDisplayWidget.fromMessage(
                        message: provider.categoryCoursesError!,
                        onRetry: () =>
                            provider.loadCoursesByCategory(widget.categoryId),
                      ),
                    )
                  else if (courses.isEmpty)
                    SliverFillRemaining(
                      hasScrollBody: false,
                      child: Center(
                        child: Column(
                          mainAxisAlignment: MainAxisAlignment.center,
                          children: [
                            Icon(
                              Icons.folder_open,
                              size: 64,
                              color: AppColorRoles.textMuted(isDark),
                            ),
                            const SizedBox(height: AppSpacing.lg),
                            Text(
                              'course.noCourses'.tr(),
                              style: Theme.of(context).textTheme.titleMedium
                                  ?.copyWith(
                                    color: AppColorRoles.textSecondary(isDark),
                                  ),
                            ),
                          ],
                        ),
                      ),
                    )
                  else
                    _isGridView
                        ? _buildCourseGrid(sorted, categoryColor)
                        : _buildCourseList(sorted, categoryColor),
                  SliverToBoxAdapter(
                    child:
                        provider.isLoadingCategoryCourses && courses.isNotEmpty
                        ? const Padding(
                            padding: EdgeInsets.all(AppSpacing.lg),
                            child: Center(child: LottieLoadingWidget.small()),
                          )
                        : const SizedBox(height: AppSpacing.xxl),
                  ),
                ],
              ),
            ),
          ),
        );
      },
    );
  }

  Widget _buildCourseList(List<CourseEntity> courses, Color accent) {
    return SliverPadding(
      padding: const EdgeInsets.symmetric(horizontal: AppSpacing.lg),
      sliver: SliverList(
        delegate: SliverChildBuilderDelegate((context, index) {
          final course = courses[index];
          return AnimatedListItem(
            index: index,
            duration: const Duration(milliseconds: 300),
            delayPerItem: const Duration(milliseconds: 40),
            child: Padding(
              padding: const EdgeInsets.only(bottom: AppSpacing.md),
              child: _CourseRow(
                course: course,
                accent: accent,
                onTap: () => _navigateToCourseDetail(context, course),
              ),
            ),
          );
        }, childCount: courses.length),
      ),
    );
  }

  Widget _buildCourseGrid(List<CourseEntity> courses, Color accent) {
    return SliverLayoutBuilder(
      builder: (context, constraints) {
        final crossAxisCount = adaptiveColumns(constraints.crossAxisExtent);
        final tileWidth =
            (constraints.crossAxisExtent -
                2 * AppSpacing.lg -
                (crossAxisCount - 1) * AppSpacing.md) /
            crossAxisCount;
        return SliverPadding(
          padding: const EdgeInsets.symmetric(horizontal: AppSpacing.lg),
          sliver: SliverGrid(
            gridDelegate: SliverGridDelegateWithFixedCrossAxisCount(
              crossAxisCount: crossAxisCount,
              // Image plus a text block that grows with the text scale, so a
              // narrow tile at large text never overflows.
              mainAxisExtent:
                  tileWidth * 0.5 +
                  32 +
                  118 * MediaQuery.textScalerOf(context).scale(1),
              crossAxisSpacing: AppSpacing.md,
              mainAxisSpacing: AppSpacing.md,
            ),
            delegate: SliverChildBuilderDelegate((context, index) {
              final course = courses[index];
              return AnimatedListItem(
                index: index,
                duration: const Duration(milliseconds: 300),
                delayPerItem: const Duration(milliseconds: 40),
                child: _CourseTile(
                  course: course,
                  accent: accent,
                  onTap: () => _navigateToCourseDetail(context, course),
                ),
              );
            }, childCount: courses.length),
          ),
        );
      },
    );
  }

  void _navigateToCourseDetail(BuildContext context, CourseEntity course) {
    Navigator.push(
      context,
      MaterialPageRoute(
        builder: (context) => CourseDetailScreen(
          courseId: course.id,
          initialThumbnailUrl: course.thumbnailUrl,
          fallbackThumbnailUrl: _courseImageUrl(course),
        ),
      ),
    );
  }
}

/// Both stops stay dark enough for white text (>= 4.5:1) whatever the hue.
List<Color> _heroGradient(Color base) {
  final hsl = HSLColor.fromColor(base);
  final deep = hsl.withLightness(hsl.lightness.clamp(0.20, 0.30)).toColor();
  final light = hsl
      .withLightness((hsl.lightness.clamp(0.20, 0.30) + 0.06))
      .toColor();
  return [deep, light];
}

class _CategoryHero extends StatelessWidget {
  const _CategoryHero({
    required this.title,
    required this.icon,
    required this.color,
    required this.courses,
    required this.showStats,
  });

  final String title;
  final IconData icon;
  final Color color;
  final List<CourseEntity> courses;
  final bool showStats;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    const onCard = AppColors.surfaceLight;
    final lessons = courses.fold<int>(0, (sum, c) => sum + c.totalLessons);
    final xp = courses.fold<int>(0, (sum, c) => sum + c.totalXp);
    return DecoratedBox(
      decoration: BoxDecoration(
        gradient: LinearGradient(
          colors: _heroGradient(color),
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        borderRadius: AppRadius.xlAll,
        border: Border.all(color: onCard.withValues(alpha: 0.16)),
        boxShadow: AppShadows.card(theme),
      ),
      child: ClipRRect(
        borderRadius: AppRadius.xlAll,
        child: Stack(
          children: [
            Positioned(
              right: -18,
              top: -18,
              child: Icon(
                icon,
                size: 128,
                color: onCard.withValues(alpha: 0.14),
              ),
            ),
            Padding(
              padding: const EdgeInsets.all(AppSpacing.xl),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      AppIconTile(icon: icon, color: onCard, size: 48),
                      const SizedBox(width: AppSpacing.md),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              title,
                              maxLines: 2,
                              overflow: TextOverflow.ellipsis,
                              style: theme.textTheme.titleLarge?.copyWith(
                                color: onCard,
                                fontWeight: FontWeight.w800,
                              ),
                            ),
                            if (showStats)
                              Text(
                                'course.coursesAvailablePlural'.plural(
                                  courses.length,
                                ),
                                style: theme.textTheme.bodyMedium?.copyWith(
                                  color: onCard.withValues(alpha: 0.85),
                                  fontWeight: FontWeight.w600,
                                ),
                              ),
                          ],
                        ),
                      ),
                    ],
                  ),
                  if (showStats && courses.isNotEmpty) ...[
                    const SizedBox(height: AppSpacing.lg),
                    Row(
                      children: [
                        Expanded(
                          child: _HeroStat(
                            icon: Icons.menu_book_rounded,
                            label: 'course.totalLessonsCount'.tr(
                              namedArgs: {'count': '$lessons'},
                            ),
                          ),
                        ),
                        const SizedBox(width: AppSpacing.md),
                        Expanded(
                          child: _HeroStat(
                            icon: Icons.bolt_rounded,
                            label: 'profile.xp'.tr(namedArgs: {'xp': '$xp'}),
                          ),
                        ),
                      ],
                    ),
                  ],
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _HeroStat extends StatelessWidget {
  const _HeroStat({required this.icon, required this.label});

  final IconData icon;
  final String label;

  @override
  Widget build(BuildContext context) {
    const onCard = AppColors.surfaceLight;
    return DecoratedBox(
      decoration: BoxDecoration(
        color: AppColors.slate900.withValues(alpha: 0.28),
        borderRadius: AppRadius.mdAll,
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.md,
          vertical: AppSpacing.sm,
        ),
        child: Row(
          children: [
            Icon(icon, size: 18, color: onCard),
            const SizedBox(width: AppSpacing.sm),
            Expanded(
              child: Text(
                label,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: Theme.of(context).textTheme.labelLarge?.copyWith(
                  color: onCard,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _Toolbar extends StatelessWidget {
  const _Toolbar({
    required this.sortOption,
    required this.isGridView,
    required this.color,
    required this.onSort,
    required this.onToggleView,
  });

  final CourseSortOption sortOption;
  final bool isGridView;
  final Color color;
  final ValueChanged<CourseSortOption> onSort;
  final VoidCallback onToggleView;

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final accent = AppColorRoles.accent(color, isDark);
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.lg,
        0,
        AppSpacing.sm,
        AppSpacing.sm,
      ),
      child: Row(
        children: [
          Expanded(
            child: SizedBox(
              height: 40,
              child: HorizontalShelf(
                child: ListView.separated(
                  scrollDirection: Axis.horizontal,
                  itemCount: CourseSortOption.values.length,
                  separatorBuilder: (_, __) =>
                      const SizedBox(width: AppSpacing.sm),
                  itemBuilder: (context, index) {
                    final option = CourseSortOption.values[index];
                    return ChoiceChip(
                      selected: option == sortOption,
                      onSelected: (_) => onSort(option),
                      avatar: Icon(option.icon, size: 16),
                      label: Text(option.label.tr()),
                      selectedColor: accent.withValues(alpha: 0.16),
                      showCheckmark: false,
                    );
                  },
                ),
              ),
            ),
          ),
          IconButton(
            tooltip: isGridView
                ? 'course.listView'.tr()
                : 'course.gridView'.tr(),
            onPressed: onToggleView,
            icon: Icon(isGridView ? Icons.view_list : Icons.grid_view),
            color: AppColorRoles.textSecondary(isDark),
            constraints: const BoxConstraints(
              minWidth: kMinTapTarget,
              minHeight: kMinTapTarget,
            ),
          ),
        ],
      ),
    );
  }
}

class _Thumb extends StatelessWidget {
  const _Thumb({required this.course});

  final CourseEntity course;

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return Image.network(
      _courseImageUrl(course),
      fit: BoxFit.cover,
      cacheWidth: 400,
      errorBuilder: (_, __, ___) => ColoredBox(
        color: isDark ? AppColors.surfaceDarkMuted : AppColors.grey200,
        child: Center(
          child: Icon(
            Icons.book,
            size: 36,
            color: AppColorRoles.textMuted(isDark),
          ),
        ),
      ),
    );
  }
}

class _MetaChips extends StatelessWidget {
  const _MetaChips({required this.course});

  final CourseEntity course;

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final (bg, fg) = _levelBadgeColors(context, course.level);
    final muted = Theme.of(context).textTheme.labelSmall?.copyWith(
      color: AppColorRoles.textSecondary(isDark),
      fontWeight: FontWeight.w600,
    );
    return Wrap(
      spacing: AppSpacing.sm,
      runSpacing: 6,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        DecoratedBox(
          decoration: BoxDecoration(
            color: bg,
            borderRadius: BorderRadius.circular(AppRadius.sm),
          ),
          child: Padding(
            padding: const EdgeInsets.symmetric(
              horizontal: AppSpacing.sm,
              vertical: 3,
            ),
            child: Text(
              courseLevelBadgeLabel(course.level),
              style: Theme.of(context).textTheme.labelSmall?.copyWith(
                color: fg,
                fontWeight: FontWeight.w700,
              ),
            ),
          ),
        ),
        Text(
          'course.totalLessonsCount'.tr(
            namedArgs: {'count': '${course.totalLessons}'},
          ),
          style: muted,
        ),
        if (course.totalXp > 0)
          Text(
            'profile.xp'.tr(namedArgs: {'xp': '${course.totalXp}'}),
            style: muted,
          ),
      ],
    );
  }
}

class _EnrolledBar extends StatelessWidget {
  const _EnrolledBar({required this.course, required this.accent});

  final CourseEntity course;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    if (course.isEnrolled != true) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(top: AppSpacing.sm),
      child: ClipRRect(
        borderRadius: AppRadius.pillAll,
        child: LearningProgressMotion(
          scopeId: course.id,
          value: (course.userProgress ?? 0) / 100,
          builder: (context, fraction) => LinearProgressIndicator(
            value: fraction,
            minHeight: 5,
            color: accent,
            backgroundColor: accent.withValues(alpha: 0.16),
          ),
        ),
      ),
    );
  }
}

/// List row: thumbnail, title, summary and the same meta chips as the shelf.
class _CourseRow extends StatelessWidget {
  const _CourseRow({
    required this.course,
    required this.accent,
    required this.onTap,
  });

  final CourseEntity course;
  final Color accent;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final theme = Theme.of(context);
    final description = course.description?.trim();
    return DecoratedBox(
      decoration: BoxDecoration(
        borderRadius: AppRadius.lgAll,
        border: Border.all(
          color: theme.colorScheme.outlineVariant.withValues(
            alpha: isDark ? 0.32 : 0.45,
          ),
        ),
      ),
      child: AppSurface(
        radius: BorderRadius.circular(AppRadius.lg - 1),
        onTap: onTap,
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          ClipRRect(
            borderRadius: AppRadius.mdAll,
            child: SizedBox(
              width: 96,
              height: 96,
              child: _Thumb(course: course),
            ),
          ),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  course.title,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.titleSmall?.copyWith(
                    fontWeight: FontWeight.w700,
                    height: 1.25,
                  ),
                ),
                if (description != null && description.isNotEmpty) ...[
                  const SizedBox(height: 2),
                  Text(
                    description,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: AppColorRoles.textSecondary(isDark),
                      height: 1.3,
                    ),
                  ),
                ],
                const SizedBox(height: AppSpacing.sm),
                _MetaChips(course: course),
                _EnrolledBar(course: course, accent: accent),
              ],
            ),
          ),
          Padding(
            padding: const EdgeInsets.only(left: AppSpacing.xs, top: 2),
            child: Icon(
              Icons.chevron_right_rounded,
              color: AppColorRoles.textMuted(isDark),
            ),
          ),
        ],
      ),
      ),
    );
  }
}

/// Grid tile: image on top, text below.
class _CourseTile extends StatelessWidget {
  const _CourseTile({
    required this.course,
    required this.accent,
    required this.onTap,
  });

  final CourseEntity course;
  final Color accent;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    return DecoratedBox(
      decoration: BoxDecoration(
        borderRadius: AppRadius.lgAll,
        border: Border.all(
          color: theme.colorScheme.outlineVariant.withValues(
            alpha: isDark ? 0.32 : 0.45,
          ),
        ),
      ),
      child: AppSurface(
        radius: BorderRadius.circular(AppRadius.lg - 1),
        onTap: onTap,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Expanded(
              child: SizedBox(
                width: double.infinity,
                child: _Thumb(course: course),
              ),
            ),
            Padding(
              padding: const EdgeInsets.all(AppSpacing.md),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    course.title,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: theme.textTheme.titleSmall?.copyWith(
                      fontWeight: FontWeight.w700,
                      height: 1.25,
                    ),
                  ),
                  const SizedBox(height: AppSpacing.sm),
                  _MetaChips(course: course),
                  _EnrolledBar(course: course, accent: accent),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

String _courseImageUrl(CourseEntity course) {
  final thumbnailUrl = course.thumbnailUrl?.trim();
  if (thumbnailUrl != null && thumbnailUrl.isNotEmpty) return thumbnailUrl;
  return courseFallbackThumbnailUrl(course);
}

(Color, Color) _levelBadgeColors(BuildContext context, String level) {
  final status = context.status;
  final scheme = Theme.of(context).colorScheme;
  return switch (level.toLowerCase()) {
    'beginner' ||
    'a1' ||
    'a2' => (status.successContainer, status.onSuccessContainer),
    'intermediate' ||
    'b1' ||
    'b2' => (status.warningContainer, status.onWarningContainer),
    'advanced' ||
    'c1' ||
    'c2' => (scheme.errorContainer, scheme.onErrorContainer),
    _ => (scheme.primaryContainer, scheme.onPrimaryContainer),
  };
}
