part of '../course_list_screen.dart';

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
