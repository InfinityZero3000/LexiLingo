import 'package:lexilingo_app/core/fx/engagement_cue.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/widgets/learning_progress_motion.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/widgets/app_back_button.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/home/presentation/providers/home_provider.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/today_plan_data.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/today_plan_models.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/today_plan_navigation.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/today_plan_section.dart';
import 'package:lexilingo_app/features/level/presentation/providers/proficiency_provider.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/daily_challenges_provider.dart';
import 'package:lexilingo_app/features/recommendations/presentation/providers/recommendations_provider.dart';
import 'package:lexilingo_app/features/recommendations/presentation/widgets/recommended_for_you_section.dart';
import 'package:lexilingo_app/core/utils/freshness.dart';

class TodayPlanPage extends StatefulWidget {
  const TodayPlanPage({super.key});

  @override
  State<TodayPlanPage> createState() => _TodayPlanPageState();
}

class _TodayPlanPageState extends State<TodayPlanPage> {
  int? _dueVocabularyCount;
  int _request = 0;
  bool _ready = false;
  String? _learner;

  Future<void> _open(TodayPlanTask task) async {
    final learner = context.read<HomeProvider>().currentUser?.id;
    EngagementCue.daily.warm(context);
    await openTodayPlanTask(context, task);
    if (!mounted || context.read<HomeProvider>().currentUser?.id != learner) {
      return;
    }
    await Future.wait([
      _loadVocabularyStats(),
      context.read<DailyChallengesProvider>().refresh(),
      if (task.destination == TodayPlanDestination.courseList)
        context.read<HomeProvider>().loadEnrolledCourses(),
      if (task.type == TodayPlanTaskType.skill)
        context.read<ProficiencyProvider>().loadProfile(),
    ]);
  }

  @override
  void initState() {
    super.initState();
    // Both providers notifyListeners() synchronously; calling them while the
    // route is still building throws "setState() called during build".
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      _loadData().whenComplete(() {
        if (mounted) setState(() => _ready = true);
      });
    });
  }

  Future<void> _loadData() async {
    await Future.wait([
      _loadVocabularyStats(),
      context.read<DailyChallengesProvider>().refresh(),
      context.read<ProficiencyProvider>().loadProfile(
        maxAge: kPassiveReloadWindow,
      ),
      context.read<RecommendationsProvider>().load(
        maxAge: kPassiveReloadWindow,
      ),
    ]);
  }

  Future<void> _loadVocabularyStats() async {
    final request = ++_request;
    final learner = context.read<HomeProvider>().currentUser?.id;
    final count = await fetchDueVocabularyCount();
    if (!mounted ||
        request != _request ||
        context.read<HomeProvider>().currentUser?.id != learner) {
      return;
    }
    setState(() {
      if (_learner != learner || count != null) _dueVocabularyCount = count;
      _learner = learner;
    });
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final accent = AppColorRoles.primary(isDark);

    return Scaffold(
      appBar: AppBar(
        title: Text('home.todayPlan.title'.tr()),
        leading: AppBackButton(onPressed: () => Navigator.of(context).pop()),
      ),
      body: ContentWidth(
        maxWidth: ContentWidth.reading,
        child:
            Consumer3<
              HomeProvider,
              DailyChallengesProvider,
              ProficiencyProvider
            >(
              builder: (context, home, challenges, proficiency, _) {
                final snapshot = buildTodayPlanSnapshot(
                  enrolledCourses: home.enrolledCourses,
                  challenges: challenges.challenges,
                  weakestSkills: proficiency.weakestSkills,
                  dueVocabularyCount: _learner != home.currentUser?.id
                      ? null
                      : _dueVocabularyCount,
                );
                final done = snapshot.allDone;
                final nextTask = done ? null : snapshot.nextTask;
                final scope = (
                  home.currentUser?.id,
                  DateUtils.dateOnly(DateTime.now()),
                  _ready ? null : (snapshot.completedCount, nextTask?.type),
                );

                return RefreshIndicator(
                  onRefresh: () async {
                    await Future.wait([home.refreshData(), _loadData()]);
                  },
                  child: ListView(
                    physics: const AlwaysScrollableScrollPhysics(),
                    padding: const EdgeInsets.fromLTRB(
                      AppSpacing.lg,
                      AppSpacing.sm,
                      AppSpacing.lg,
                      28,
                    ),
                    children: [
                      TodayPlanHero(
                        key: ValueKey(scope),
                        snapshot: snapshot,
                        color: accent,
                      ),
                      const SizedBox(height: 16),
                      if (nextTask != null)
                        SizedBox(
                          width: double.infinity,
                          child: ElevatedButton.icon(
                            onPressed: () => _open(nextTask),
                            icon: Icon(nextTask.icon),
                            label: Text('home.todayPlan.startNext'.tr()),
                            style: ElevatedButton.styleFrom(
                              minimumSize: const Size(0, 52),
                              backgroundColor: accent,
                              foregroundColor:
                                  ThemeData.estimateBrightnessForColor(
                                        accent,
                                      ) ==
                                      Brightness.light
                                  ? AppColors.textDark
                                  : AppColors.surfaceLight,
                              shape: RoundedRectangleBorder(
                                borderRadius: BorderRadius.circular(
                                  AppRadius.lg,
                                ),
                              ),
                            ),
                          ),
                        ),
                      const SizedBox(height: 18),
                      Text(
                        'home.todayPlan.sequenceTitle'.tr(),
                        style: Theme.of(context).textTheme.titleLarge?.copyWith(
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                      const SizedBox(height: 10),
                      ...snapshot.tasks.map(
                        (task) => Padding(
                          padding: const EdgeInsets.only(bottom: 12),
                          child: TodayPlanTaskTile(
                            key: ValueKey((
                              scope,
                              task.type,
                              task.subjectId,
                              _ready ? null : task.progress,
                            )),
                            task: task,
                            isNext: task == nextTask,
                            onTap: () => _open(task),
                          ),
                        ),
                      ),
                      const SizedBox(height: AppSpacing.sm),
                      const RecommendedForYouSection(),
                    ],
                  ),
                );
              },
            ),
      ),
    );
  }
}

class TodayPlanHero extends StatefulWidget {
  const TodayPlanHero({super.key, required this.snapshot, required this.color});

  final TodayPlanSnapshot snapshot;
  final Color color;

  @override
  State<TodayPlanHero> createState() => _TodayPlanHero();
}

class _TodayPlanHero extends State<TodayPlanHero> {
  Object? _completion;
  int _generation = 0;
  late bool _seen;

  @override
  void initState() {
    super.initState();
    _seen = widget.snapshot.allDone;
  }

  @override
  void didUpdateWidget(TodayPlanHero oldWidget) {
    super.didUpdateWidget(oldWidget);
    final current = widget.snapshot;
    final previous = oldWidget.snapshot;
    if (!current.sameGoals(previous)) {
      _generation++;
      _completion = null;
    } else if (current.allDone && !previous.allDone && !_seen) {
      _completion = 'daily-goal-complete';
    } else if (!current.allDone) {
      _completion = null;
    }
    _seen = _seen || current.allDone;
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final snapshot = widget.snapshot;
    final color = widget.color;
    final done = snapshot.allDone;
    final onHero =
        ThemeData.estimateBrightnessForColor(color) == Brightness.light
        ? AppColors.textDark
        : AppColors.surfaceLight;

    return Container(
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(
        gradient: LinearGradient(
          colors: [color, color.withValues(alpha: 0.74)],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        borderRadius: BorderRadius.circular(AppRadius.xl),
        boxShadow: [
          BoxShadow(
            color: color.withValues(alpha: isDark ? 0.24 : 0.20),
            blurRadius: 18,
            offset: const Offset(0, 10),
          ),
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                width: 48,
                height: 48,
                decoration: BoxDecoration(
                  color: onHero.withValues(alpha: 0.18),
                  borderRadius: BorderRadius.circular(AppRadius.lg),
                ),
                child: FxBurst(
                  eventId: _completion,
                  duration: EngagementCue.daily.duration,
                  artBuilder: EngagementCue.daily.art,
                  kind: FxPolicy.isLite ? FxKind.micro : FxKind.reward,
                  child: Icon(
                    done ? Icons.task_alt_rounded : Icons.route_rounded,
                    color: onHero,
                    size: 28,
                  ),
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Text(
                  'home.todayPlan.heroTitle'.tr(),
                  style: Theme.of(context).textTheme.headlineSmall?.copyWith(
                    color: onHero,
                    fontWeight: FontWeight.w900,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 18),
          Text(
            'home.todayPlan.heroSubtitle'.tr(),
            style: Theme.of(context).textTheme.bodyMedium?.copyWith(
              color: onHero.withValues(alpha: 0.88),
              fontWeight: FontWeight.w600,
            ),
          ),
          const SizedBox(height: 18),
          LearningProgressMotion(
            scopeId: _generation,
            value: snapshot.progress,
            builder: (context, fraction) => Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                ClipRRect(
                  borderRadius: BorderRadius.circular(AppRadius.pill),
                  child: LinearProgressIndicator(
                    minHeight: 9,
                    value: fraction,
                    backgroundColor: onHero.withValues(alpha: 0.20),
                    valueColor: AlwaysStoppedAnimation<Color>(onHero),
                  ),
                ),
                const SizedBox(height: 10),
                Text(
                  'home.todayPlan.completedSummary'.tr(
                    namedArgs: {
                      'completed':
                          '${(fraction * snapshot.totalCount).round()}',
                      'total': '${snapshot.totalCount}',
                    },
                  ),
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                    color: onHero.withValues(alpha: 0.86),
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
