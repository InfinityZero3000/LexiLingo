import 'package:lexilingo_app/core/navigation/learner_route.dart';
import 'package:lexilingo_app/features/course/presentation/screens/course_detail_screen.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/widgets/widgets.dart';
import 'package:lexilingo_app/features/home/presentation/providers/home_provider.dart';
import 'package:lexilingo_app/features/level/presentation/providers/proficiency_provider.dart';
import 'package:lexilingo_app/features/level/presentation/widgets/level_history_timeline.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/progress_provider.dart';
import 'package:lexilingo_app/features/progress/domain/entities/user_progress_entity.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/content_activity_provider.dart';
import 'package:lexilingo_app/features/progress/presentation/widgets/course_progress_card.dart';
import 'package:lexilingo_app/features/progress/presentation/widgets/content_activity_tab.dart';
import 'package:lexilingo_app/features/progress/presentation/widgets/xp_line_chart.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/utils/freshness.dart';

/// My Progress Screen
/// Displays user's overall progress statistics
class MyProgressScreen extends StatefulWidget {
  const MyProgressScreen({super.key});

  @override
  State<MyProgressScreen> createState() => _MyProgressScreenState();
}

class _MyProgressScreenState extends State<MyProgressScreen>
    with WidgetsBindingObserver, SingleTickerProviderStateMixin {
  late final TabController _tabs = TabController(length: 4, vsync: this);

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    WidgetsBinding.instance.addPostFrameCallback((_) => _refresh());
  }

  @override
  void dispose() {
    _tabs.dispose();
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && mounted) _refresh();
  }

  /// Stale numbers stay on screen while this runs; each provider only swaps
  /// them when the new response arrives.
  Future<void> _refresh() {
    if (!mounted) return Future.value();
    final proficiency = context.read<ProficiencyProvider>();
    return Future.wait([
      context.read<ProgressProvider>().fetchMyProgress(),
      context.read<HomeProvider>().loadWeeklyProgress(),
      proficiency.loadProfile(maxAge: kPassiveReloadWindow),
      proficiency.loadHistory(force: true),
      if (_tabs.index == 3)
        context.read<ContentActivityProvider>().load(force: true),
    ]);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Text(
          'progress.title'.tr(),
          style: Theme.of(
            context,
          ).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.bold),
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
        ),
        centerTitle: true,
      ),
      body: ContentWidth(
        child: Consumer<ProgressProvider>(
          builder: (context, progressProvider, child) {
            if (progressProvider.isLoading &&
                progressProvider.summary == null) {
              return LoadingScreen(message: 'progress.loadingProgress'.tr());
            }

            if (progressProvider.errorMessage != null &&
                progressProvider.summary == null) {
              return Center(
                child: SingleChildScrollView(
                  padding: const EdgeInsets.all(AppSpacing.xl),
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      Icon(
                        Icons.error_outline,
                        size: 64,
                        color: Theme.of(context).colorScheme.error,
                      ),
                      const SizedBox(height: AppSpacing.lg),
                      Text(
                        progressProvider.errorMessage!,
                        textAlign: TextAlign.center,
                        style: Theme.of(context).textTheme.bodyLarge,
                      ),
                      const SizedBox(height: AppSpacing.xl),
                      FilledButton(
                        onPressed: _refresh,
                        child: Text('common.retry'.tr()),
                      ),
                    ],
                  ),
                ),
              );
            }

            final summary = progressProvider.summary;
            final courseProgressList = progressProvider.courseProgressList;

            if (summary == null) {
              return Center(
                child: Text('progress.noProgressDataAvailable'.tr()),
              );
            }

            return RefreshIndicator(
              onRefresh: () async {
                await _refresh();
                final error = progressProvider.errorMessage;
                if (mounted && error != null) {
                  AppNotifier.error(error);
                }
              },
              child: SingleChildScrollView(
                physics: const AlwaysScrollableScrollPhysics(),
                padding: const EdgeInsets.all(AppSpacing.lg),
                child: LayoutBuilder(
                  builder: (context, bounds) {
                    final wide =
                        bounds.maxWidth >= 840 &&
                        MediaQuery.textScalerOf(context).scale(1) <= 1.35;
                    final charts = _WeeklyOverviewSection(controller: _tabs);
                    final totals = _Totals(summary, wide: wide);
                    final theme = Theme.of(context);
                    return Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      spacing: 16,
                      children: [
                        if (wide)
                          Row(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            spacing: 18,
                            children: [
                              Expanded(flex: 3, child: charts),
                              Expanded(flex: 2, child: totals),
                            ],
                          )
                        else ...[
                          charts,
                          totals,
                        ],
                        const LevelHistoryTimeline(),
                        Text(
                          'progress.courseProgressTitle'.tr(),
                          style: theme.textTheme.titleLarge?.copyWith(
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                        if (courseProgressList.isEmpty)
                          Padding(
                            padding: const EdgeInsets.symmetric(vertical: 24),
                            child: Column(
                              spacing: 10,
                              children: [
                                Icon(
                                  Icons.auto_stories_outlined,
                                  size: 36,
                                  color: theme.colorScheme.onSurfaceVariant,
                                ),
                                Text(
                                  'profile.noEnrolledCoursesYet'.tr(),
                                  textAlign: TextAlign.center,
                                ),
                              ],
                            ),
                          )
                        else
                          Wrap(
                            spacing: 18,
                            runSpacing: 12,
                            children: [
                              for (final course in courseProgressList)
                                SizedBox(
                                  width: wide
                                      ? (bounds.maxWidth - 18) / 2
                                      : bounds.maxWidth,
                                  child: CourseProgressCard(
                                    courseProgress: course,
                                    onTap: () => LearnerRoute.push(
                                      context,
                                      (_) => CourseDetailScreen(
                                        courseId: course.courseId,
                                      ),
                                    ),
                                  ),
                                ),
                            ],
                          ),
                      ],
                    );
                  },
                ),
              ),
            );
          },
        ),
      ),
    );
  }
}

/// Lifetime statistics use the progress summary, never the seven-day totals.
class _Totals extends StatelessWidget {
  const _Totals(this.summary, {required this.wide});
  final bool wide;
  final UserProgressSummary summary;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final numbers = NumberFormat.decimalPattern(
      Localizations.localeOf(context).languageCode,
    );
    String days(int count) =>
        'profile.daysCount'.tr(namedArgs: {'count': numbers.format(count)});
    final rows = [
      (
        Icons.school_outlined,
        'progress.coursesEnrolledStat'.tr(),
        numbers.format(summary.coursesEnrolled),
      ),
      (
        Icons.workspace_premium_outlined,
        'progress.coursesCompletedStat'.tr(),
        numbers.format(summary.coursesCompleted),
      ),
      (
        Icons.menu_book_rounded,
        'progress.lessonsCompletedStat'.tr(),
        numbers.format(summary.lessonsCompleted),
      ),
      (
        Icons.local_fire_department_rounded,
        'profile.currentStreak'.tr(),
        days(summary.currentStreak),
      ),
      (
        Icons.emoji_events_outlined,
        'profile.longestStreak'.tr(),
        days(summary.longestStreak),
      ),
    ];
    return Material(
      color: colors.surface,
      shape: RoundedRectangleBorder(
        side: BorderSide(color: colors.outlineVariant),
        borderRadius: BorderRadius.circular(20),
      ),
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: wide ? 22 : 12,
          children: [
            Text(
              'progress.overallStatistics'.tr(),
              style: theme.textTheme.titleMedium?.copyWith(
                color: colors.onSurface,
                fontWeight: FontWeight.w700,
              ),
            ),
            Semantics(
              label:
                  "${'profile.totalXp'.tr()} ${numbers.format(summary.totalXp)}",
              excludeSemantics: true,
              child: Row(
                children: [
                  Icon(
                    Icons.star_rounded,
                    color: context.status.warning,
                    size: 32,
                  ),
                  const SizedBox(width: 6),
                  Flexible(
                    child: FittedBox(
                      fit: BoxFit.scaleDown,
                      child: Text(
                        '${numbers.format(summary.totalXp)} XP',
                        style: theme.textTheme.headlineMedium?.copyWith(
                          color: colors.onSurface,
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),
            Divider(height: 1, color: colors.outlineVariant),
            for (final (icon, label, value) in rows)
              Row(
                children: [
                  Icon(icon, size: 19, color: colors.primary),
                  const SizedBox(width: 10),
                  Expanded(
                    flex: 5,
                    child: Text(
                      label,
                      style: theme.textTheme.bodyMedium?.copyWith(
                        color: colors.onSurfaceVariant,
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Flexible(
                    flex: 2,
                    fit: FlexFit.tight,
                    child: Text(
                      value,
                      textAlign: TextAlign.end,
                      style: theme.textTheme.titleMedium?.copyWith(
                        color: colors.onSurface,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                  ),
                ],
              ),
          ],
        ),
      ),
    );
  }
}

class _WeeklyOverviewSection extends StatelessWidget {
  const _WeeklyOverviewSection({required this.controller});
  final TabController controller;
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final home = context.watch<HomeProvider>();
    final weekly = home.weeklyProgress;
    final error = home.weeklyError;
    final pending = home.isLoadingWeekly;
    final hasResults =
        weekly.totalXP > 0 ||
        weekly.totalLessons > 0 ||
        weekly.totalStudyTime > 0 ||
        weekly.daysActive > 0;
    final hideNumbers = !hasResults && (pending || error != null);
    final format = NumberFormat.decimalPattern(
      Localizations.localeOf(context).languageCode,
    );
    return Material(
      color: theme.colorScheme.surface,
      borderRadius: BorderRadius.circular(22),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 12,
          children: [
            Wrap(
              alignment: WrapAlignment.spaceBetween,
              crossAxisAlignment: WrapCrossAlignment.center,
              spacing: 10,
              runSpacing: 6,
              children: [
                Text(
                  'progress.weeklyOverview'.tr(),
                  style: theme.textTheme.titleLarge?.copyWith(
                    fontWeight: FontWeight.bold,
                  ),
                ),
                if (!hideNumbers)
                  Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(
                        Icons.schedule_rounded,
                        color: theme.colorScheme.primary,
                        size: 18,
                      ),
                      const SizedBox(width: 5),
                      Flexible(
                        child: Text(
                          'contentActivity.minutes'.tr(
                            namedArgs: {
                              'value': format.format(weekly.totalStudyTime),
                            },
                          ),
                          style: theme.textTheme.labelLarge?.copyWith(
                            color: theme.colorScheme.primary,
                          ),
                        ),
                      ),
                    ],
                  ),
              ],
            ),
            if (!hideNumbers)
              Text(
                'progress.weeklySummary'.tr(
                  namedArgs: {
                    'xp': format.format(weekly.totalXP),
                    'lessons': format.format(weekly.totalLessons),
                    'days': '${weekly.daysActive}',
                  },
                ),
                style: theme.textTheme.bodyMedium?.copyWith(
                  color: theme.colorScheme.onSurfaceVariant,
                ),
              ),
            if (error != null)
              Wrap(
                crossAxisAlignment: WrapCrossAlignment.center,
                spacing: 8,
                children: [
                  Text(
                    hasResults ? 'progress.syncRetry'.tr() : error,
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: theme.colorScheme.error,
                    ),
                  ),
                  TextButton(
                    onPressed: () => home.loadWeeklyProgress(),
                    child: Text('common.retry'.tr()),
                  ),
                ],
              ),
            LayoutBuilder(
              builder: (context, bounds) {
                final scroll =
                    bounds.maxWidth <
                    380 * MediaQuery.textScalerOf(context).scale(1);
                return Material(
                  color: theme.colorScheme.surfaceContainerLow,
                  borderRadius: BorderRadius.circular(14),
                  clipBehavior: Clip.antiAlias,
                  child: Padding(
                    padding: const EdgeInsets.all(4),
                    child: TabBar(
                      controller: controller,
                      indicatorSize: TabBarIndicatorSize.tab,
                      dividerColor: Colors.transparent,
                      indicator: ShapeDecoration(
                        color: theme.colorScheme.primary,
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(11),
                        ),
                      ),
                      labelColor: theme.colorScheme.onPrimary,
                      unselectedLabelColor: theme.colorScheme.onSurfaceVariant,
                      labelStyle: theme.textTheme.labelLarge?.copyWith(
                        fontWeight: FontWeight.w600,
                      ),
                      isScrollable: scroll,
                      tabAlignment: scroll
                          ? TabAlignment.start
                          : TabAlignment.fill,
                      labelPadding: EdgeInsets.symmetric(
                        horizontal: scroll ? 12 : 3,
                      ),
                      tabs: [
                        const Tab(text: 'XP'),
                        Tab(text: 'progress.tabLessons'.tr()),
                        Tab(text: 'progress.tabActivity'.tr()),
                        Tab(text: 'progress.tabContent'.tr()),
                      ],
                    ),
                  ),
                );
              },
            ),
            SizedBox(
              height: 206,
              child: TabBarView(
                controller: controller,
                children: [
                  if (hideNumbers)
                    for (int i = 0; i < 3; i++)
                      pending
                          ? const Padding(
                              padding: EdgeInsets.symmetric(vertical: 8),
                              child: ShimmerContainer(
                                child: SkeletonBox(
                                  height: double.infinity,
                                  borderRadius: 12,
                                ),
                              ),
                            )
                          : Center(
                              child: Icon(
                                Icons.cloud_off_outlined,
                                color: theme.colorScheme.outline,
                              ),
                            )
                  else ...[
                    XpLineChart(weeklyProgress: weekly),
                    LessonsBarChart(weeklyProgress: weekly),
                    Center(child: WeekActivityHeatmap(weeklyProgress: weekly)),
                  ],
                  const ContentActivityTab(),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
