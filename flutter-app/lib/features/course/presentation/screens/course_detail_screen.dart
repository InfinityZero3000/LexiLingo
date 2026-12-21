import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/widgets/learning_progress_motion.dart';
import 'package:lexilingo_app/core/navigation/reload_on_return.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/network/course_network_image.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/core/l10n/locale_keys.g.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/widgets/lottie_loading_widget.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/features/course/presentation/providers/course_provider.dart';
import 'package:lexilingo_app/features/course/domain/entities/course_detail_entity.dart';
import 'package:lexilingo_app/features/learning/presentation/screens/learning_session_screen.dart';
import 'package:lexilingo_app/features/learning/presentation/screens/learning_roadmap_screen.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/onboarding/presentation/start_learning_launcher.dart';
import 'package:lexilingo_app/core/widgets/app_surface.dart';
import 'package:lexilingo_app/features/course/presentation/utils/course_labels.dart';
import 'package:lexilingo_app/core/utils/hex_color.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

/// Course Detail Screen
/// Shows course roadmap with units and lessons
class CourseDetailScreen extends StatefulWidget {
  final String courseId;
  final String? heroTag;
  final String? initialThumbnailUrl;
  final String? fallbackThumbnailUrl;

  const CourseDetailScreen({
    super.key,
    required this.courseId,
    this.heroTag,
    this.initialThumbnailUrl,
    this.fallbackThumbnailUrl,
  });

  @override
  State<CourseDetailScreen> createState() => _CourseDetailScreenState();
}

class _CourseDetailScreenState extends State<CourseDetailScreen>
    with ReloadOnReturn {
  @override
  void reload() =>
      context.read<CourseProvider>().loadCourseDetail(widget.courseId);

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      context.read<CourseProvider>().loadCourseDetail(widget.courseId);
    });
  }

  @override
  Widget build(BuildContext context) {
    return Consumer<CourseProvider>(
      builder: (context, provider, child) {
        final course = provider.courseDetail;
        final loading = provider.isLoadingDetail && course == null;
        final scheme = Theme.of(context).colorScheme;

        Widget body;
        if (loading) {
          body = const Center(child: LottieLoadingWidget.medium());
        } else if (provider.detailError != null && course == null) {
          body = _DetailError(
            onRetry: () => provider.loadCourseDetail(widget.courseId),
          );
        } else if (course == null) {
          body = Center(child: Text('course.notFound'.tr()));
        } else {
          body = _buildContent(context, course);
        }

        return Scaffold(
          backgroundColor: scheme.surface,
          appBar: course == null ? AppBar() : null,
          body: ContentWidth(maxWidth: ContentWidth.reading, child: body),
          bottomNavigationBar: course == null
              ? null
              : _buildActionBar(context, provider, course),
        );
      },
    );
  }

  Widget _buildContent(BuildContext context, CourseDetailEntity course) {
    final theme = Theme.of(context);
    final nextLessonId = course.nextOpenLesson?.id;

    return LayoutBuilder(
      builder: (context, constraints) {
        final topInset = MediaQuery.paddingOf(context).top;
        // Match a landscape cover to the content width instead of stretching
        // it to nearly half the screen. The rounded sheet overlaps its bottom.
        final coverHeight = (constraints.maxWidth * 9 / 16).clamp(
          kToolbarHeight + AppRadius.xl + topInset,
          360.0,
        );
        final heroHeight = coverHeight - topInset;

        return CustomScrollView(
          key: const ValueKey('course-detail-scroll'),
          slivers: [
            SliverLayoutBuilder(
              builder: (context, constraints) {
                final collapsed = constraints.scrollOffset > heroHeight - 100;
                return SliverAppBar(
                  expandedHeight: heroHeight,
                  pinned: true,
                  backgroundColor: theme.colorScheme.surface,
                  surfaceTintColor: Colors.transparent,
                  scrolledUnderElevation: 0,
                  leadingWidth: 72,
                  leading: Padding(
                    padding: const EdgeInsets.only(left: AppSpacing.lg),
                    child: Center(
                      child: IconButton.filled(
                        tooltip: MaterialLocalizations.of(
                          context,
                        ).backButtonTooltip,
                        style: IconButton.styleFrom(
                          backgroundColor: theme.colorScheme.surface
                              .withValues(alpha: 0.92),
                          foregroundColor: theme.colorScheme.onSurface,
                          minimumSize: const Size.square(kMinTapTarget),
                          side: BorderSide(
                            color: theme.colorScheme.outlineVariant.withValues(
                              alpha: 0.45,
                            ),
                          ),
                        ),
                        onPressed: () => Navigator.maybePop(context),
                        icon: const BackButtonIcon(),
                      ),
                    ),
                  ),
                  title: collapsed
                      ? Text(
                          course.title,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: theme.textTheme.titleMedium?.copyWith(
                            fontWeight: FontWeight.w700,
                          ),
                        )
                      : null,
                  flexibleSpace: FlexibleSpaceBar(
                    collapseMode: CollapseMode.parallax,
                    background: _buildCourseHero(context, course),
                  ),
                  bottom: PreferredSize(
                    preferredSize: const Size.fromHeight(AppRadius.xl),
                    child: Container(
                      height: AppRadius.xl,
                      decoration: BoxDecoration(
                        color: theme.colorScheme.surface,
                        borderRadius: const BorderRadius.vertical(
                          top: Radius.circular(AppRadius.xl),
                        ),
                      ),
                    ),
                  ),
                );
              },
            ),
            SliverToBoxAdapter(
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: AppSpacing.xl),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const SizedBox(height: AppSpacing.sm),
                    Text(
                      course.title,
                      style: theme.textTheme.headlineSmall?.copyWith(
                        fontWeight: FontWeight.w800,
                        height: 1.2,
                      ),
                    ),
                    const SizedBox(height: AppSpacing.xl),
                    LayoutBuilder(
                      builder: (context, constraints) {
                        final columns = constraints.maxWidth >= 600 ? 4 : 2;
                        final width =
                            (constraints.maxWidth -
                                AppSpacing.md * (columns - 1)) /
                            columns;
                        return Wrap(
                          spacing: AppSpacing.md,
                          runSpacing: AppSpacing.lg,
                          children: [
                            for (final stat in [
                              (
                                Icons.bar_chart_rounded,
                                courseLevelLabel(course.level),
                              ),
                              (
                                Icons.menu_book_outlined,
                                'course.totalLessonsCount'.tr(
                                  namedArgs: {
                                    'count': '${course.totalLessons}',
                                  },
                                ),
                              ),
                              (
                                Icons.schedule_rounded,
                                'course.durationMin'.tr(
                                  namedArgs: {
                                    'count': '${course.estimatedDuration}',
                                  },
                                ),
                              ),
                              (
                                Icons.star_outline_rounded,
                                '${course.totalXp} XP',
                              ),
                            ])
                              SizedBox(
                                width: width,
                                child: _CourseStat(
                                  icon: stat.$1,
                                  label: stat.$2,
                                ),
                              ),
                          ],
                        );
                      },
                    ),
                    if (course.description?.trim().isNotEmpty ?? false) ...[
                      const SizedBox(height: AppSpacing.xl),
                      Divider(color: theme.colorScheme.outlineVariant),
                      const SizedBox(height: AppSpacing.lg),
                      Text(
                        'admin.content.description'.tr(),
                        style: theme.textTheme.titleMedium?.copyWith(
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      const SizedBox(height: AppSpacing.sm),
                      _CourseDescription(text: course.description!),
                    ],
                    if (course.isEnrolled == true) ...[
                      const SizedBox(height: AppSpacing.lg),
                      _ProgressPanel(
                        courseId: course.id,
                        percent: course.userProgress ?? 0,
                        onRoadmap: () => Navigator.push(
                          context,
                          MaterialPageRoute(
                            builder: (context) => LearningRoadmapScreen(
                              courseId: course.id,
                              courseTitle: course.title,
                            ),
                          ),
                        ),
                      ),
                    ],
                    const SizedBox(height: AppSpacing.xl),
                    Text(
                      'course.learningRoadmap'.tr(),
                      style: theme.textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    const SizedBox(height: AppSpacing.sm),
                  ],
                ),
              ),
            ),
            if (course.units.isEmpty)
              SliverToBoxAdapter(
                child: Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppSpacing.md,
                    vertical: AppSpacing.sm,
                  ),
                  child: ContentWidth(
                    child: AppSurface(
                      padding: const EdgeInsets.all(AppSpacing.lg),
                      child: Row(
                        children: [
                          Icon(
                            Icons.menu_book_outlined,
                            color: theme.colorScheme.onSurfaceVariant,
                          ),
                          const SizedBox(width: AppSpacing.md),
                          Expanded(
                            child: Text(
                              'learning.noLessons'.tr(),
                              style: theme.textTheme.bodyMedium?.copyWith(
                                color: theme.colorScheme.onSurfaceVariant,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
              )
            else
              SliverList(
                delegate: SliverChildBuilderDelegate((context, index) {
                  return _UnitCard(
                    unit: course.units[index],
                    unitNumber: index + 1,
                    courseId: course.id,
                    nextLessonId: nextLessonId,
                  );
                }, childCount: course.units.length),
              ),
            const SliverToBoxAdapter(child: SizedBox(height: AppSpacing.xl)),
          ],
        );
      },
    );
  }

  Widget? _buildActionBar(
    BuildContext context,
    CourseProvider provider,
    CourseDetailEntity course,
  ) {
    final hasPlayableLessons = course.units.any((u) => u.lessons.isNotEmpty);
    if (!hasPlayableLessons) return null;

    final enrolled = course.isEnrolled == true;
    final next = course.nextOpenLesson;
    if (enrolled && next == null) return null;

    final VoidCallback? onPressed;
    final Widget label;
    final Widget icon;
    if (enrolled) {
      onPressed = () => _openLesson(context, course.id, next!.id);
      label = Text(
        '${'course.continue'.tr()}: ${next!.title}',
        maxLines: 1,
        overflow: TextOverflow.ellipsis,
      );
      icon = const Icon(Icons.play_arrow_rounded);
    } else {
      onPressed = provider.isEnrolling
          ? null
          : () => _enrollInCourse(context, provider);
      label = Text(
        provider.isEnrolling
            ? 'course.enrolling'.tr()
            : 'course.startLearning'.tr(),
      );
      icon = provider.isEnrolling
          ? const SizedBox(
              width: 20,
              height: 20,
              child: LottieLoadingWidget.tiny(),
            )
          : const Icon(Icons.play_arrow_rounded);
    }

    return DecoratedBox(
      decoration: BoxDecoration(
        color: Theme.of(context).colorScheme.surface,
        border: Border(
          top: BorderSide(
            color: Theme.of(
              context,
            ).colorScheme.outlineVariant.withValues(alpha: 0.45),
          ),
        ),
      ),
      child: SafeArea(
        top: false,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(
            AppSpacing.xl,
            AppSpacing.md,
            AppSpacing.xl,
            AppSpacing.md,
          ),
          child: ContentWidth(
            maxWidth: ContentWidth.reading,
            child: SizedBox(
              width: double.infinity,
              child: FilledButton.icon(
                onPressed: onPressed,
                icon: icon,
                label: label,
                style: FilledButton.styleFrom(
                  minimumSize: const Size.fromHeight(kMinTapTarget + 12),
                  shape: const StadiumBorder(),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Future<void> _enrollInCourse(
    BuildContext context,
    CourseProvider provider,
  ) async {
    final before = provider.courseDetail;
    final joining =
        before?.id == widget.courseId && before?.isEnrolled == false;
    await StartLearningLauncher.open(
      context,
      courseId: widget.courseId,
      sessionBuilder: (target) => LearningSessionScreen(
        courseId: target.courseId,
        lessonId: target.firstLessonId,
        newlyEnrolled:
            joining &&
            !target.alreadyEnrolled &&
            target.courseId == widget.courseId,
      ),
    );
    if (!mounted) return;
    provider.loadCourseDetail(widget.courseId);
  }

  Widget _buildCourseHero(BuildContext context, CourseDetailEntity course) {
    final image = _buildCourseBackground(
      context,
      course,
      cacheScopeKey: widget.heroTag ?? widget.courseId,
    );
    return widget.heroTag == null
        ? image
        : Hero(tag: widget.heroTag!, child: image);
  }

  Widget _buildCourseBackground(
    BuildContext context,
    CourseDetailEntity course, {
    required String cacheScopeKey,
  }) {
    final imageUrls = buildCourseThumbnailCandidates(
      detailThumbnailUrl: course.thumbnailUrl,
      initialThumbnailUrl: widget.initialThumbnailUrl,
      fallbackThumbnailUrl: widget.fallbackThumbnailUrl,
    );

    if (imageUrls.isNotEmpty) {
      final isDark = Theme.of(context).brightness == Brightness.dark;
      return Stack(
        fit: StackFit.expand,
        children: [
          _CourseHeroNetworkImage(
            imageUrls: imageUrls,
            loadingPlaceholder: ColoredBox(
              color: isDark ? AppColors.surfaceDarkMuted : AppColors.grey200,
            ),
            fallbackPlaceholder: _buildCourseImagePlaceholder(context),
            cacheScopeKey: cacheScopeKey,
          ),
          Container(
            decoration: BoxDecoration(
              gradient: LinearGradient(
                begin: Alignment.topCenter,
                end: Alignment.bottomCenter,
                colors: [
                  Colors.transparent,
                  AppColors.slate900.withValues(alpha: 0.12),
                ],
              ),
            ),
          ),
        ],
      );
    }
    return _buildCourseImagePlaceholder(context);
  }

  Widget _buildCourseImagePlaceholder(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    // These page backgrounds fade to transparency in their lower half.
    // Crop to the illustrated half so the cover meets the content sheet.
    return ClipRect(
      key: const ValueKey('course-detail-fallback-cover'),
      child: FractionallySizedBox(
        heightFactor: 2,
        alignment: Alignment.topCenter,
        child: Image.asset(
          isDark
              ? 'assets/background-course/background-course-dark.webp'
              : 'assets/background-course/background-course-light.webp',
          fit: BoxFit.cover,
          alignment: Alignment.topCenter,
        ),
      ),
    );
  }
}

List<String> buildCourseThumbnailCandidates({
  String? detailThumbnailUrl,
  String? initialThumbnailUrl,
  String? fallbackThumbnailUrl,
}) {
  final candidates = <String>[];

  for (final value in [
    detailThumbnailUrl,
    initialThumbnailUrl,
    fallbackThumbnailUrl,
  ]) {
    final url = value?.trim();
    if (url != null && url.isNotEmpty && !candidates.contains(url)) {
      candidates.add(url);
    }
  }

  return candidates;
}

class _CourseHeroNetworkImage extends StatelessWidget {
  final List<String> imageUrls;
  final Widget loadingPlaceholder;
  final Widget fallbackPlaceholder;
  final String cacheScopeKey;

  const _CourseHeroNetworkImage({
    required this.imageUrls,
    required this.loadingPlaceholder,
    required this.fallbackPlaceholder,
    required this.cacheScopeKey,
  });

  @override
  Widget build(BuildContext context) {
    return _buildCandidate(0);
  }

  Widget _buildCandidate(int index) {
    if (index >= imageUrls.length) {
      return fallbackPlaceholder;
    }

    return CourseNetworkImage(
      url: imageUrls[index],
      placeholder: loadingPlaceholder,
      onError: () => _buildCandidate(index + 1),
    );
  }
}

Future<void> _openLesson(
  BuildContext context,
  String courseId,
  String lessonId,
) async {
  await Navigator.push(
    context,
    MaterialPageRoute(
      builder: (context) =>
          LearningSessionScreen(lessonId: lessonId, courseId: courseId),
    ),
  );
}

class _DetailError extends StatelessWidget {
  final VoidCallback onRetry;
  const _DetailError({required this.onRetry});

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.xl),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.cloud_off_rounded, size: 56, color: scheme.error),
            const SizedBox(height: AppSpacing.lg),
            Text(
              'common.error'.tr(),
              textAlign: TextAlign.center,
              style: Theme.of(context).textTheme.titleMedium,
            ),
            const SizedBox(height: AppSpacing.lg),
            FilledButton(onPressed: onRetry, child: Text('common.retry'.tr())),
          ],
        ),
      ),
    );
  }
}

class _ProgressPanel extends StatelessWidget {
  final double percent;
  final VoidCallback onRoadmap;
  final String courseId;
  const _ProgressPanel({
    required this.courseId,
    required this.percent,
    required this.onRoadmap,
  });

  @override
  Widget build(BuildContext context) {
    return LearningProgressMotion(
      scopeId: courseId,
      value: percent / 100,
      builder: _buildPanel,
    );
  }

  Widget _buildPanel(BuildContext context, double fraction) {
    final displayedPercent = LearningProgressMotion.percentLabel(
      fraction * 100,
    );
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final accent = AppColorRoles.primary(isDark);

    return DecoratedBox(
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(AppRadius.lg),
        border: Border.all(
          color: theme.colorScheme.outlineVariant.withValues(alpha: 0.45),
        ),
      ),
      child: AppSurface(
        radius: BorderRadius.circular(AppRadius.lg - 1),
        padding: const EdgeInsets.all(AppSpacing.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                SizedBox(
                  width: 44,
                  height: 44,
                  child: Stack(
                    alignment: Alignment.center,
                    children: [
                      CircularProgressIndicator(
                        value: fraction,
                        strokeWidth: 4.5,
                        backgroundColor: accent.withValues(alpha: 0.14),
                        valueColor: AlwaysStoppedAnimation<Color>(accent),
                        strokeCap: StrokeCap.round,
                      ),
                      Text(
                        '$displayedPercent%',
                        style: theme.textTheme.labelSmall?.copyWith(
                          fontWeight: FontWeight.w800,
                          color: accent,
                        ),
                      ),
                    ],
                  ),
                ),
                const SizedBox(width: AppSpacing.md),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        'course.yourProgress'.tr(),
                        style: theme.textTheme.titleSmall?.copyWith(
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        'course.userProgressPercent'.tr(
                          namedArgs: {'percent': displayedPercent},
                        ),
                        style: theme.textTheme.bodySmall?.copyWith(
                          color: theme.colorScheme.onSurfaceVariant,
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.md),
            ClipRRect(
              borderRadius: BorderRadius.circular(AppRadius.pill),
              child: LinearProgressIndicator(
                value: fraction,
                minHeight: 8,
                backgroundColor: accent.withValues(alpha: 0.14),
                valueColor: AlwaysStoppedAnimation<Color>(accent),
              ),
            ),
            const SizedBox(height: AppSpacing.md),
            Align(
              alignment: Alignment.centerLeft,
              child: FilledButton.tonalIcon(
                onPressed: onRoadmap,
                icon: const Icon(Icons.route_rounded, size: 18),
                label: Text('course.viewFullRoadmap'.tr()),
                style: FilledButton.styleFrom(
                  shape: const StadiumBorder(),
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppSpacing.lg,
                    vertical: AppSpacing.sm,
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _CourseDescription extends StatefulWidget {
  final String text;

  const _CourseDescription({required this.text});

  @override
  State<_CourseDescription> createState() => _CourseDescriptionState();
}

class _CourseDescriptionState extends State<_CourseDescription> {
  bool _expanded = false;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final style = theme.textTheme.bodyMedium?.copyWith(
      height: 1.6,
      color: theme.colorScheme.onSurfaceVariant,
    );
    return LayoutBuilder(
      builder: (context, constraints) {
        final painter = TextPainter(
          text: TextSpan(text: widget.text, style: style),
          textDirection: Directionality.of(context),
          textScaler: MediaQuery.textScalerOf(context),
          maxLines: 4,
        )..layout(maxWidth: constraints.maxWidth);
        final overflows = painter.didExceedMaxLines;
        painter.dispose();
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              widget.text,
              maxLines: _expanded ? null : 4,
              overflow: _expanded ? null : TextOverflow.ellipsis,
              style: style,
            ),
            if (overflows)
              TextButton(
                onPressed: () => setState(() => _expanded = !_expanded),
                child: Text(
                  (_expanded ? 'podcast.showLess' : 'podcast.showMore').tr(),
                ),
              ),
          ],
        );
      },
    );
  }
}

class _CourseStat extends StatelessWidget {
  final IconData icon;
  final String label;

  const _CourseStat({required this.icon, required this.label});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.md,
        vertical: AppSpacing.sm + 2,
      ),
      decoration: BoxDecoration(
        color: isDark ? AppColors.surfaceDarkElevated : AppColors.grey50,
        borderRadius: AppRadius.lgAll,
        border: Border.all(
          color: theme.colorScheme.outlineVariant.withValues(
            alpha: isDark ? 0.35 : 0.5,
          ),
        ),
      ),
      child: Row(
        children: [
          Container(
            width: 36,
            height: 36,
            decoration: BoxDecoration(
              color: theme.colorScheme.primaryContainer,
              borderRadius: AppRadius.mdAll,
            ),
            child: Icon(
              icon,
              size: 19,
              color: theme.colorScheme.onPrimaryContainer,
            ),
          ),
          const SizedBox(width: AppSpacing.sm),
          Expanded(
            child: Text(
              label,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: theme.textTheme.labelLarge?.copyWith(
                color: theme.colorScheme.onSurface,
                fontWeight: FontWeight.w700,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _UnitCard extends StatelessWidget {
  final UnitWithLessonsEntity unit;
  final int unitNumber;
  final String courseId;
  final String? nextLessonId;

  const _UnitCard({
    required this.unit,
    required this.unitNumber,
    required this.courseId,
    this.nextLessonId,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final done = unit.lessons.where((l) => l.isCompleted ?? false).length;
    final progress = '$done/${unit.lessons.length}';
    final hasNext = unit.lessons.any((l) => l.id == nextLessonId);
    final unitColor = _parseColor(unit.backgroundColor, isDark);
    final unitAccent = AppColorRoles.accent(unitColor, isDark);

    return Padding(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.lg,
        vertical: AppSpacing.xs + 2,
      ),
      child: DecoratedBox(
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(AppRadius.lg),
          border: Border.all(
            color: hasNext
                ? AppColorRoles.primary(isDark).withValues(alpha: 0.55)
                : theme.colorScheme.outlineVariant.withValues(alpha: 0.45),
            width: hasNext ? 1.5 : 1,
          ),
        ),
        child: AppSurface(
          radius: BorderRadius.circular(AppRadius.lg - 1),
          child: ClipRRect(
            borderRadius: BorderRadius.circular(AppRadius.lg - 1),
            child: ExpansionTile(
              shape: const Border(),
              collapsedShape: const Border(),
              initiallyExpanded: hasNext,
              leading: Container(
                width: 38,
                height: 38,
                alignment: Alignment.center,
                decoration: BoxDecoration(
                  color: unitColor,
                  borderRadius: AppRadius.mdAll,
                ),
                child: Text(
                  '$unitNumber',
                  style: theme.textTheme.titleSmall?.copyWith(
                    color: AppColors.surfaceLight,
                    fontWeight: FontWeight.w800,
                  ),
                ),
              ),
              title: Row(
                children: [
                  Expanded(
                    child: Text(
                      unit.title,
                      style: theme.textTheme.titleSmall?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ),
                  const SizedBox(width: AppSpacing.sm),
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppSpacing.sm,
                      vertical: 2,
                    ),
                    decoration: BoxDecoration(
                      color: unitAccent.withValues(alpha: isDark ? 0.20 : 0.10),
                      borderRadius: AppRadius.pillAll,
                    ),
                    child: Text(
                      progress,
                      style: theme.textTheme.labelSmall?.copyWith(
                        color: unitAccent,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ),
                ],
              ),
              subtitle: unit.description == null
                  ? null
                  : Text(
                      unit.description!,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: theme.colorScheme.onSurfaceVariant,
                      ),
                    ),
              children: [
                Divider(
                  height: 1,
                  color: theme.colorScheme.outlineVariant.withValues(
                    alpha: 0.35,
                  ),
                ),
                for (final lesson in unit.lessons)
                  _LessonTile(
                    lesson: lesson,
                    courseId: courseId,
                    isNext: lesson.id == nextLessonId,
                  ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Color _parseColor(String? colorString, bool isDark) =>
      colorFromHex(colorString) ?? AppColorRoles.primary(isDark);
}

class _LessonTile extends StatelessWidget {
  final LessonInRoadmapEntity lesson;
  final String courseId;
  final bool isNext;

  const _LessonTile({
    required this.lesson,
    required this.courseId,
    this.isNext = false,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final isLocked = lesson.isLocked ?? false;
    final isCompleted = lesson.isCompleted ?? false;
    final isDark = theme.brightness == Brightness.dark;
    final muted = scheme.onSurfaceVariant;
    final primary = AppColorRoles.primary(isDark);

    return Container(
      color: isNext ? primary.withValues(alpha: isDark ? 0.08 : 0.05) : null,
      child: ListTile(
        minTileHeight: kMinTapTarget + 8,
        leading: FxPop(
          key: ValueKey((courseId, lesson.id)),
          eventId: isCompleted
              ? 'done'
              : isLocked
              ? null
              : 'open',
          child: _lessonIcon(context, isLocked, isCompleted, isDark),
        ),
        title: Text(
          lesson.title,
          style: theme.textTheme.bodyLarge?.copyWith(
            color: isLocked || isCompleted ? muted : scheme.onSurface,
            fontWeight: isNext ? FontWeight.w700 : FontWeight.w500,
          ),
        ),
        subtitle: isNext
            ? Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Align(
                  alignment: Alignment.centerLeft,
                  child: Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppSpacing.sm,
                      vertical: 2,
                    ),
                    decoration: BoxDecoration(
                      color: primary.withValues(alpha: isDark ? 0.20 : 0.12),
                      borderRadius: AppRadius.pillAll,
                    ),
                    child: Text(
                      LocaleKeys.course_nextUp.tr(),
                      style: theme.textTheme.labelSmall?.copyWith(
                        color: primary,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ),
                ),
              )
            : null,
        trailing: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Container(
              padding: const EdgeInsets.symmetric(
                horizontal: AppSpacing.sm,
                vertical: 3,
              ),
              decoration: BoxDecoration(
                color: AppColors.accentYellow.withValues(
                  alpha: isDark ? 0.16 : 0.14,
                ),
                borderRadius: AppRadius.pillAll,
              ),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Icon(
                    Icons.star_rounded,
                    size: 14,
                    color: AppColors.warningDark,
                  ),
                  const SizedBox(width: 3),
                  Text(
                    '${lesson.xpReward}',
                    style: theme.textTheme.labelSmall?.copyWith(
                      color: isDark
                          ? AppColors.accentYellow
                          : AppColors.warningDark,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(width: AppSpacing.sm),
            if (isCompleted)
              Icon(Icons.check_circle_rounded, color: context.status.success)
            else if (isLocked)
              Icon(Icons.lock_rounded, color: muted, size: 20)
            else
              Icon(
                Icons.play_circle_filled_rounded,
                color: primary,
                size: 26,
              ),
          ],
        ),
        onTap: isLocked
            ? () => AppNotifier.info(LocaleKeys.course_lockedHint.tr())
            : () => _openLesson(context, courseId, lesson.id),
      ),
    );
  }

  Widget _lessonIcon(
    BuildContext context,
    bool isLocked,
    bool isCompleted,
    bool isDark,
  ) {
    final muted = Theme.of(context).colorScheme.onSurfaceVariant;
    final lessonType = lesson.lessonType.toLowerCase();
    final skillColor = courseCategoryColor(
      slugOrName: lessonType,
      isDark: isDark,
    );
    final (IconData icon, Color color) = isLocked
        ? (Icons.lock_rounded, muted)
        : isCompleted
        ? (Icons.check_circle_rounded, context.status.success)
        : switch (lessonType) {
            'vocabulary' => (Icons.school_rounded, skillColor),
            'grammar' => (Icons.menu_book_rounded, skillColor),
            'listening' => (Icons.headphones_rounded, skillColor),
            'speaking' => (Icons.mic_rounded, skillColor),
            'reading' => (Icons.book_rounded, skillColor),
            'writing' => (Icons.edit_rounded, skillColor),
            'quiz' => (Icons.quiz_rounded, AppColors.warningDark),
            _ => (Icons.article_rounded, muted),
          };
    return Container(
      width: 38,
      height: 38,
      decoration: BoxDecoration(
        color: color.withValues(alpha: isDark ? 0.16 : 0.10),
        borderRadius: AppRadius.mdAll,
      ),
      child: Icon(icon, color: color, size: 20),
    );
  }
}
