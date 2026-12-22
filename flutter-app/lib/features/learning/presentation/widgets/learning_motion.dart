import 'package:lexilingo_app/core/fx/motion_assets.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lottie/lottie.dart';

import '../../domain/entities/course_roadmap.dart';
import '../../domain/entities/lesson_complete.dart';

enum LearningCue {
  enrolled('course-enrolled', 1200),
  lesson('lesson-complete', 1200),
  unlock('lesson-unlocked', 600),
  unit('unit-complete', 1600),
  course('course-complete', 2200),
  perfect('perfect-score', 1400),
  correct('answer-correct', 650),
  lost('heart-lost', 700),
  five('combo-5', 700),
  ten('combo-10', 700);

  const LearningCue(this.name, this.ms);
  final String name;
  final int ms;
  String get path => 'animation/$name.json';
  static void warm(BuildContext context, Iterable<LearningCue> cues) =>
      MotionAssets.warm(context, cues.map((cue) => cue.path));
  Duration get duration => Duration(milliseconds: ms);
}

LearningCue? completionCue(
  LessonComplete? result, {
  required String? attemptId,
  double? previousPercent,
  bool unitCompleted = false,
}) {
  if (result == null || result.attemptId != attemptId || !result.passed) {
    return null;
  }
  if (previousPercent != null &&
      previousPercent >= 0 &&
      previousPercent < 100 &&
      result.courseProgress == 100) {
    return LearningCue.course;
  }
  if (unitCompleted) return LearningCue.unit;
  if (result.totalQuestions > 0 &&
      result.correctAnswers == result.totalQuestions &&
      result.wrongAnswers == 0) {
    return LearningCue.perfect;
  }
  return LearningCue.lesson;
}

/// Only one confirmed adjacent transition can animate on refresh.
({int from, int to})? roadmapChange(CourseRoadmap before, CourseRoadmap after) {
  if (before.courseId != after.courseId) return null;
  final old = before.units.expand((u) => u.lessons).toList();
  final next = after.units.expand((u) => u.lessons).toList();
  if (old.length != next.length ||
      old.map((l) => l.lessonId).toSet().length != old.length) {
    return null;
  }
  int? done, unlocked;
  for (var i = 0; i < next.length; i++) {
    final a = old[i], b = next[i];
    if (a.lessonId != b.lessonId) return null;
    if (a.isCompleted != b.isCompleted) {
      if (done != null || !b.isCompleted || a.isLocked) return null;
      done = i;
    }
    if (a.isLocked != b.isLocked) {
      if (unlocked != null || b.isLocked || b.isCompleted) return null;
      unlocked = i;
    }
  }
  if (done == null || unlocked != done + 1) return null;
  // Never paint through a milestone banner between units.
  final fromId = next[done].lessonId, toId = next[done + 1].lessonId;
  for (final snapshot in [before, after]) {
    if (!snapshot.units.any(
      (unit) =>
          unit.lessons.any((l) => l.lessonId == fromId) &&
          unit.lessons.any((l) => l.lessonId == toId),
    )) {
      return null;
    }
  }
  return (from: done, to: done + 1);
}

bool newlyFinishedUnit(
  CourseRoadmap? before,
  CourseRoadmap? after,
  String courseId,
  String lessonId,
) {
  if (before == null ||
      after == null ||
      before.courseId != courseId ||
      after.courseId != courseId) {
    return false;
  }
  final unit = before.units
      .where(
        (u) => u.lessons.any((l) => l.lessonId == lessonId && !l.isCompleted),
      )
      .firstOrNull;
  if (unit == null ||
      unit.totalLessons <= 0 ||
      unit.completedLessons != unit.totalLessons - 1 ||
      unit.lessons.length != unit.totalLessons ||
      unit.lessons.where((l) => !l.isCompleted).length != 1) {
    return false;
  }
  final ids = unit.lessons.map((l) => l.lessonId).toSet();
  if (ids.length != unit.totalLessons) return false;
  final current = after.units.where((u) => u.unitId == unit.unitId).firstOrNull;
  return current != null &&
      current.totalLessons == unit.totalLessons &&
      current.completedLessons == current.totalLessons &&
      current.lessons.length == current.totalLessons &&
      current.lessons.every((l) => l.isCompleted && ids.remove(l.lessonId)) &&
      current.lessons.any((l) => l.lessonId == lessonId);
}

/// Driven by the owning stage. Decorative art never owns a separate ticker.
class CueArt extends StatelessWidget {
  const CueArt(
    this.cue,
    this.clock, {
    super.key,
    required this.size,
    this.fallback,
    this.lite = false,
  });
  final LearningCue cue;
  final Animation<double> clock;
  final double size;
  final Widget? fallback;
  final bool lite;

  Widget get placeholder =>
      fallback ??
      MotionPulse(
        clock,
        color: cue == LearningCue.lost ? Colors.redAccent : Colors.amber,
        icon: switch (cue) {
          LearningCue.correct => Icons.check_circle_rounded,
          LearningCue.lost => Icons.heart_broken_rounded,
          LearningCue.unlock => Icons.lock_open_rounded,
          LearningCue.enrolled => Icons.menu_book_rounded,
          LearningCue.five ||
          LearningCue.ten => Icons.local_fire_department_rounded,
          _ => Icons.emoji_events_rounded,
        },
      );

  @override
  Widget build(BuildContext context) => IgnorePointer(
    child: ExcludeSemantics(
      child: RepaintBoundary(
        child: SizedBox.square(
          dimension: size,
          child: lite
              ? placeholder
              : Lottie.asset(
                  cue.path,
                  key: ValueKey(cue),
                  controller: clock,
                  repeat: false,
                  frameBuilder: (_, child, loaded) =>
                      loaded == null ? placeholder : child,
                  errorBuilder: (_, _, _) => placeholder,
                ),
        ),
      ),
    ),
  );
}

class InlineCue extends StatefulWidget {
  const InlineCue(this.cue, {super.key, required this.size});
  final LearningCue cue;
  final double size;
  @override
  State<InlineCue> createState() => _InlineCueState();
}

class _InlineCueState extends State<InlineCue>
    with SingleTickerProviderStateMixin {
  late final _clock = AnimationController(
    vsync: this,
    duration: widget.cue.duration,
  );
  // Fixed for the whole cue so the art never swaps halfway through.
  final _lite = FxPolicy.isLite;
  bool _started = false;
  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (FxPolicy.reduced(context) ||
        ModalRoute.isCurrentOf(context) == false) {
      _clock.value = 1;
    } else if (!_started) {
      _clock.forward().then((_) {
        if (mounted) setState(() {});
      });
    }
    _started = true;
  }

  @override
  void dispose() {
    _clock.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => _clock.isCompleted
      ? const SizedBox.shrink()
      : OverflowBox(
          minWidth: widget.size,
          maxWidth: widget.size,
          minHeight: widget.size,
          maxHeight: widget.size,
          child: CueArt(widget.cue, _clock, size: widget.size, lite: _lite),
        );
}
