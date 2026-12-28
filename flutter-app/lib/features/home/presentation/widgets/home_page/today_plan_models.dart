import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:phosphor_flutter/phosphor_flutter.dart';
import 'package:lexilingo_app/features/course/domain/entities/course_entity.dart';
import 'package:lexilingo_app/features/level/domain/entities/proficiency_entity.dart';
import 'package:lexilingo_app/features/practice/presentation/widgets/practice_lab_models.dart';
import 'package:lexilingo_app/features/progress/domain/entities/daily_challenge_entity.dart';

/// One accent per plan task; fixed hues so a task keeps its identity in both themes.
abstract final class _TodayPlanColors {
  static const vocabulary = Color(0xFFE85D9E);
  static const course = Color(0xFF2687D9);
  static const skill = Color(0xFF18A999);
  static const challenge = Color(0xFFFFA319);
  static const conversation = Color(0xFF7C5CFF);
}

enum TodayPlanDestination {
  vocabularyReview,
  courseList,
  games,
  lexi,
  voice,
  news,
  podcast,
}

enum TodayPlanTaskType { vocabulary, course, skill, challenge, conversation }

class TodayPlanTask {
  const TodayPlanTask({
    required this.type,
    required this.destination,
    required this.icon,
    required this.color,
    required this.title,
    required this.subtitle,
    required this.actionLabel,
    required this.progress,
    this.isCompleted = false,
    this.metaLabel,
    this.subjectId,
    this.rewardLabel,
  });

  final TodayPlanTaskType type;
  final TodayPlanDestination destination;
  final IconData icon;
  final Color color;
  final String title;
  final String subtitle;
  final String actionLabel;
  final double progress;
  final bool isCompleted;
  final String? metaLabel;
  final Object? subjectId;
  final String? rewardLabel;
}

class TodayPlanSnapshot {
  const TodayPlanSnapshot(this.tasks);

  final List<TodayPlanTask> tasks;

  int get completedCount => tasks.where((task) => task.isCompleted).length;
  int get totalCount => tasks.length;
  bool get allDone => totalCount > 0 && completedCount == totalCount;
  bool sameGoals(TodayPlanSnapshot other) {
    if (totalCount != other.totalCount) return false;
    final goals = {for (final t in tasks) (t.type, t.destination, t.subjectId)};
    final previous = {
      for (final t in other.tasks) (t.type, t.destination, t.subjectId),
    };
    return goals.length == totalCount &&
        previous.length == totalCount &&
        goals.containsAll(previous);
  }

  double get progress => totalCount == 0 ? 0 : completedCount / totalCount;

  TodayPlanTask? get nextTask {
    for (final task in tasks) {
      if (!task.isCompleted) return task;
    }
    return tasks.isEmpty ? null : tasks.first;
  }

  /// The tasks worth showing on a space-constrained surface (the home-screen
  /// card only fits [limit]). Pending tasks come first — regardless of their
  /// position in [tasks] — so an already-finished task never bumps a task
  /// the learner still has to do out of view; each group keeps its original
  /// relative order.
  List<TodayPlanTask> visibleTasks([int limit = 3]) {
    final pending = tasks.where((task) => !task.isCompleted);
    final done = tasks.where((task) => task.isCompleted);
    return pending.followedBy(done).take(limit).toList();
  }

  TodayPlanTask? taskOfType(TodayPlanTaskType type) {
    for (final task in tasks) {
      if (task.type == type) return task;
    }
    return null;
  }

  /// [nextTask] for a surface that already shows [exclude] on its own row,
  /// so the same task is never listed twice.
  TodayPlanTask? nextTaskExcluding(TodayPlanTaskType exclude) {
    final rest = tasks.where((task) => task.type != exclude);
    for (final task in rest) {
      if (!task.isCompleted) return task;
    }
    return rest.isEmpty ? null : rest.first;
  }
}

TodayPlanSnapshot buildTodayPlanSnapshot({
  required List<CourseEntity> enrolledCourses,
  required List<DailyChallengeEntity> challenges,
  required List<SkillScore> weakestSkills,
  int? dueVocabularyCount,
}) {
  final tasks = <TodayPlanTask>[];

  tasks.add(_buildVocabularyTask(dueVocabularyCount));
  tasks.add(_buildCourseTask(enrolledCourses));
  tasks.add(_buildSkillTask(weakestSkills));
  tasks.add(_buildChallengeTask(challenges));
  tasks.add(_buildConversationTask());

  return TodayPlanSnapshot(tasks);
}

TodayPlanTask _buildVocabularyTask(int? dueCount) {
  final count = dueCount ?? 0;
  final hasDueWords = dueCount == null || count > 0;

  return TodayPlanTask(
    type: TodayPlanTaskType.vocabulary,
    destination: TodayPlanDestination.vocabularyReview,
    icon: Icons.style_rounded,
    color: _TodayPlanColors.vocabulary,
    title: 'home.todayPlan.vocabularyTitle'.tr(),
    subtitle: dueCount == null
        ? 'home.todayPlan.vocabularyCheckSubtitle'.tr()
        : count > 0
        ? 'home.todayPlan.vocabularyDueSubtitle'.tr(
            namedArgs: {'count': '$count'},
          )
        : 'home.todayPlan.vocabularyDoneSubtitle'.tr(),
    actionLabel: hasDueWords
        ? 'home.todayPlan.reviewAction'.tr()
        : 'home.todayPlan.checkAction'.tr(),
    metaLabel: 'home.todayPlan.vocabularyMeta'.tr(),
    progress: hasDueWords ? 0 : 1,
    isCompleted: !hasDueWords,
  );
}

TodayPlanTask _buildCourseTask(List<CourseEntity> enrolledCourses) {
  // Prefer a course still in progress; if every enrolled course is already
  // finished, show the most recent one as completed instead of falling
  // back to "choose a course" — the learner picked and finished it, that's
  // not the same as having picked nothing.
  CourseEntity? course;
  for (final item in enrolledCourses) {
    if ((item.userProgress ?? 0) < 100) {
      course = item;
      break;
    }
  }
  course ??= enrolledCourses.isEmpty ? null : enrolledCourses.first;

  if (course == null) {
    return TodayPlanTask(
      type: TodayPlanTaskType.course,
      destination: TodayPlanDestination.courseList,
      icon: PhosphorIconsFill.bookOpenText,
      color: _TodayPlanColors.course,
      title: 'home.todayPlan.courseFallbackTitle'.tr(),
      subtitle: 'home.todayPlan.courseFallbackSubtitle'.tr(),
      actionLabel: 'home.todayPlan.browseAction'.tr(),
      metaLabel: 'home.todayPlan.courseMeta'.tr(),
      progress: 0,
    );
  }

  // Enrolled courses expose progress_percentage (0..100), like Home's
  // continue-learning card. Only the presentation fraction is normalized.
  final percent = course.userProgress ?? 0;
  final progress = percent.isFinite ? (percent / 100).clamp(0.0, 1.0) : 0.0;
  final isDone = progress >= 1;

  return TodayPlanTask(
    type: TodayPlanTaskType.course,
    destination: TodayPlanDestination.courseList,
    icon: PhosphorIconsFill.bookOpenText,
    color: _TodayPlanColors.course,
    subjectId: course.id,
    title: course.title,
    subtitle: isDone
        ? 'home.todayPlan.courseDoneSubtitle'.tr()
        : 'home.todayPlan.courseSubtitle'.tr(
            namedArgs: {'level': course.level},
          ),
    actionLabel: isDone
        ? 'home.todayPlan.doneAction'.tr()
        : 'home.todayPlan.continueAction'.tr(),
    metaLabel: 'home.todayPlan.courseProgress'.tr(
      namedArgs: {
        'percent': '${isDone ? 100 : (progress * 100).round().clamp(0, 99)}',
      },
    ),
    rewardLabel: course.totalXp > 0 ? '+${course.totalXp} XP' : null,
    progress: progress,
    isCompleted: isDone,
  );
}

TodayPlanTask _buildSkillTask(List<SkillScore> weakestSkills) {
  final skill = weakestSkills.isEmpty ? null : weakestSkills.first;

  if (skill == null) {
    return TodayPlanTask(
      type: TodayPlanTaskType.skill,
      destination: TodayPlanDestination.voice,
      icon: PhosphorIconsFill.microphone,
      color: _TodayPlanColors.skill,
      title: 'home.todayPlan.skillFallbackTitle'.tr(),
      subtitle: 'home.todayPlan.skillFallbackSubtitle'.tr(),
      actionLabel: 'home.todayPlan.practiceAction'.tr(),
      metaLabel: 'home.todayPlan.skillMeta'.tr(),
      progress: 0,
    );
  }

  final destination = _destinationForSkill(skill.skill);

  return TodayPlanTask(
    type: TodayPlanTaskType.skill,
    destination: destination,
    icon: skill.skill.icon,
    color: _TodayPlanColors.skill,
    subjectId: skill.skill,
    title: 'home.todayPlan.skillTitle'.tr(
      namedArgs: {'skill': skill.skill.displayName},
    ),
    subtitle: 'home.todayPlan.skillSubtitle'.tr(
      namedArgs: {'level': skill.estimatedLevel},
    ),
    actionLabel: 'home.todayPlan.practiceAction'.tr(),
    metaLabel: 'home.todayPlan.skillScore'.tr(
      namedArgs: {'score': '${skill.score.round()}'},
    ),
    progress: (skill.score / 100).clamp(0.0, 1.0),
    isCompleted: skill.score >= 80,
  );
}

/// Reuses Practice Lab's mapping so the two surfaces cannot disagree about
/// where a skill is practised — they already had, with writing pointing at
/// games here and at Lexi there.
TodayPlanDestination _destinationForSkill(SkillType skill) {
  switch (practiceDestinationForSkill(skill)) {
    case PracticeLabDestination.vocabularyReview:
      return TodayPlanDestination.vocabularyReview;
    case PracticeLabDestination.games:
      return TodayPlanDestination.games;
    case PracticeLabDestination.news:
      return TodayPlanDestination.news;
    case PracticeLabDestination.podcast:
      return TodayPlanDestination.podcast;
    case PracticeLabDestination.voicePractice:
      return TodayPlanDestination.voice;
    case PracticeLabDestination.lexi:
      return TodayPlanDestination.lexi;
    case PracticeLabDestination.mistakeNotebook:
    case PracticeLabDestination.grammarLibrary:
      // Not reachable from a skill, and Today's Plan has no slot for it.
      return TodayPlanDestination.games;
  }
}

TodayPlanTask _buildChallengeTask(List<DailyChallengeEntity> challenges) {
  DailyChallengeEntity? challenge;
  for (final item in challenges) {
    if (!item.isCompleted) {
      challenge = item;
      break;
    }
  }
  challenge ??= challenges.isEmpty ? null : challenges.first;

  if (challenge == null) {
    return TodayPlanTask(
      type: TodayPlanTaskType.challenge,
      destination: TodayPlanDestination.games,
      icon: PhosphorIconsFill.trophy,
      color: _TodayPlanColors.challenge,
      title: 'home.todayPlan.challengeFallbackTitle'.tr(),
      subtitle: 'home.todayPlan.challengeFallbackSubtitle'.tr(),
      actionLabel: 'home.todayPlan.playAction'.tr(),
      metaLabel: 'home.todayPlan.challengeMeta'.tr(),
      progress: 0,
    );
  }

  return TodayPlanTask(
    type: TodayPlanTaskType.challenge,
    destination: _destinationForChallenge(challenge),
    icon: PhosphorIconsFill.trophy,
    color: _TodayPlanColors.challenge,
    subjectId: challenge.id,
    title: challenge.title,
    subtitle: challenge.description,
    actionLabel: challenge.isCompleted
        ? 'home.todayPlan.doneAction'.tr()
        : 'home.todayPlan.startAction'.tr(),
    metaLabel: 'home.todayPlan.challengeProgress'.tr(
      namedArgs: {
        'current': '${challenge.current}',
        'target': '${challenge.target}',
      },
    ),
    rewardLabel: '+${challenge.xpReward} XP',
    progress: challenge.progress,
    isCompleted: challenge.isCompleted,
  );
}

TodayPlanDestination _destinationForChallenge(DailyChallengeEntity challenge) {
  switch (challenge.category) {
    case 'vocabulary':
      return TodayPlanDestination.vocabularyReview;
    case 'voice':
      return TodayPlanDestination.voice;
    default:
      return TodayPlanDestination.games;
  }
}

TodayPlanTask _buildConversationTask() {
  return TodayPlanTask(
    type: TodayPlanTaskType.conversation,
    destination: TodayPlanDestination.lexi,
    icon: PhosphorIconsFill.sparkle,
    color: _TodayPlanColors.conversation,
    title: 'home.todayPlan.lexiTitle'.tr(),
    subtitle: 'home.todayPlan.lexiSubtitle'.tr(),
    actionLabel: 'home.todayPlan.chatAction'.tr(),
    metaLabel: 'home.todayPlan.lexiMeta'.tr(),
    progress: 0,
  );
}
