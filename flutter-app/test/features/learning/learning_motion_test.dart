import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_entity.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/quiz_widget.dart';
import 'package:lexilingo_app/core/widgets/learning_progress_motion.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/learning/domain/entities/course_roadmap.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_complete.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/learning_motion.dart';

LessonComplete result({
  bool passed = true,
  int total = 5,
  int correct = 5,
  double percent = 100,
}) => LessonComplete(
  attemptId: 'a',
  passed: passed,
  finalScore: 100,
  totalXpEarned: 50,
  unitGemsAwarded: 10,
  courseProgress: percent,
  timeSpentSeconds: 30,
  accuracy: 1,
  starsEarned: 3,
  achievementsUnlocked: const [],
  totalQuestions: total,
  correctAnswers: correct,
  wrongAnswers: total - correct,
  hintsUsed: 0,
);

CourseRoadmap road(
  int done, {
  String course = 'c',
  String ids = 'abc',
  int? reported,
}) {
  final count = ids.length;
  final percent = done * 100 / count;
  return CourseRoadmap(
    courseId: course,
    courseTitle: 'Course',
    level: 'A1',
    totalUnits: 1,
    completedUnits: done == count ? 1 : 0,
    totalLessons: count,
    completedLessons: done,
    completionPercentage: percent,
    totalXpEarned: 0,
    currentStreak: 0,
    units: [
      UnitRoadmap(
        unitId: 'unit',
        unitNumber: 1,
        title: 'Unit',
        totalLessons: count,
        completedLessons: reported ?? done,
        completionPercentage: percent,
        isCurrent: done < count,
        backgroundColor: '#ffffff',
        lessons: List.generate(
          count,
          (i) => LessonProgress(
            lessonId: ids[i],
            lessonNumber: i + 1,
            title: ids[i],
            isLocked: i > done,
            isCurrent: i == done,
            isCompleted: i < done,
            starsEarned: 0,
            attemptsCount: 0,
            completionPercentage: i < done ? 100 : 0,
            backgroundColor: '#ffffff',
          ),
        ),
      ),
    ],
  );
}

void main() {
  testWidgets(
    'grading a new instance of the same question preserves the wrong selection and reveals the explanation',
    (tester) async {
      final question = Exercise(
        id: 'q1',
        type: ExerciseType.multipleChoice,
        question: 'Pick a word',
        options: const ['one', 'two'],
        correctAnswer: '',
      );
      final revealed = question.revealed(
        correctAnswer: 'two',
        explanation: 'Two is correct.',
      );
      Widget buildQuiz(Exercise item, bool? correct) => MaterialApp(
        home: Scaffold(
          body: QuizWidget(
            exercise: item,
            onAnswer: (_) {},
            isAnswered: item != question,
            userAnswer: 'one',
            isCorrect: correct,
          ),
        ),
      );
      await tester.pumpWidget(buildQuiz(question, null));
      await tester.pumpWidget(buildQuiz(revealed, null));
      expect(find.text('Two is correct.'), findsNothing);
      await tester.pumpWidget(buildQuiz(revealed, false));
      await tester.pump(const Duration(milliseconds: 350));
      expect(find.byIcon(Icons.cancel), findsWidgets);
      final explanation = find.text('Two is correct.');
      expect(explanation, findsOneWidget);
      final opacity = find.ancestor(
        of: explanation,
        matching: find.byType(Opacity),
      );
      expect(tester.widget<Opacity>(opacity.first).opacity, 1);
      expect(tester.takeException(), isNull);
    },
  );

  test('rounding cannot announce premature completion', () {
    for (final n in [-2.0, 0.0, 20.0, 99.6, 99.999, double.nan]) {
      expect(LearningProgressMotion.percentLabel(n), isNot('100'));
    }
    expect(LearningProgressMotion.percentLabel(100), '100');
  });
  test('missing, stale or failed completion never celebrates', () {
    expect(completionCue(null, attemptId: 'a'), isNull);
    expect(completionCue(result(), attemptId: 'b'), isNull);
    expect(
      completionCue(
        result(passed: false),
        attemptId: 'a',
        previousPercent: 20,
        unitCompleted: true,
      ),
      isNull,
    );
  });
  test(
    'prefer course, unit, perfect then lesson based on confirmed changes',
    () {
      expect(
        completionCue(
          result(),
          attemptId: 'a',
          previousPercent: 99.6,
          unitCompleted: true,
        ),
        LearningCue.course,
      );
      expect(
        completionCue(
          result(),
          attemptId: 'a',
          previousPercent: 100,
          unitCompleted: true,
        ),
        LearningCue.unit,
      );
      expect(
        completionCue(
          result(percent: 99.6),
          attemptId: 'a',
          previousPercent: 99,
        ),
        LearningCue.perfect,
      );
      expect(
        completionCue(result(correct: 4), attemptId: 'a'),
        LearningCue.lesson,
      );
      expect(
        completionCue(result(total: 0, correct: 0), attemptId: 'a'),
        LearningCue.lesson,
      );
    },
  );
  test('only animate one adjacent completion and unlock in a stable list', () {
    expect(roadmapChange(road(0), road(1)), (from: 0, to: 1));
    expect(roadmapChange(road(1), road(2)), (from: 1, to: 2));
    for (final after in [
      road(0),
      road(2),
      road(1, course: 'other'),
      road(1, ids: 'bac'),
      road(1, ids: 'ab'),
    ]) {
      expect(roadmapChange(road(0), after), isNull);
    }
    expect(roadmapChange(road(0, ids: 'aac'), road(1, ids: 'aac')), isNull);
    expect(roadmapChange(road(2), road(3)), isNull);
  });
  test(
    'unit requires matching course, newly finished lesson and consistent counts',
    () {
      expect(newlyFinishedUnit(road(2), road(3), 'c', 'c'), isTrue);
      expect(
        newlyFinishedUnit(road(2), road(3, ids: 'axc'), 'c', 'c'),
        isFalse,
      );
      expect(
        newlyFinishedUnit(road(2), road(3, ids: 'aac'), 'c', 'c'),
        isFalse,
      );
      expect(newlyFinishedUnit(null, road(3), 'c', 'c'), isFalse);
      expect(
        newlyFinishedUnit(road(2), road(3, course: 'x'), 'c', 'c'),
        isFalse,
      );
      expect(newlyFinishedUnit(road(2), road(3), 'c', 'a'), isFalse);
      expect(
        newlyFinishedUnit(road(2), road(2, reported: 3), 'c', 'c'),
        isFalse,
      );
      expect(
        newlyFinishedUnit(road(2), road(3, reported: 2), 'c', 'c'),
        isFalse,
      );
    },
  );
  test(
    'the 16 vector cues have the expected duration and no external assets',
    () {
      final cues = {
        for (final cue in LearningCue.values)
          cue.name: cue.duration.inMilliseconds,
        'word-saved': 600,
        'word-mastered': 700,
        'deck-complete': 1600,
        'daily-goal-complete': 1600,
        'mistakes-cleared': 1200,
        'level-up-learning': 1600,
      };
      expect(cues, hasLength(16));
      for (final entry in cues.entries) {
        final dir = entry.key == 'level-up-learning'
            ? '../docs/animation/reserved'
            : 'animation';
        final json =
            jsonDecode(File('$dir/${entry.key}.json').readAsStringSync())
                as Map<String, dynamic>;
        final frames = (json['op'] as num) - (json['ip'] as num);
        expect(
          1000 * frames / (json['fr'] as num),
          entry.value,
          reason: entry.key,
        );
        expect(json['assets'], isEmpty, reason: entry.key);
        expect(json['layers'], isNotEmpty, reason: entry.key);
      }
    },
  );
  Widget host(bool reduced) => MaterialApp(
    home: MediaQuery(
      data: MediaQueryData(disableAnimations: reduced),
      child: const Center(child: InlineCue(LearningCue.lesson, size: 60)),
    ),
  );
  testWidgets('reduced motion suppresses decorative playback', (tester) async {
    await tester.pumpWidget(host(true));
    expect(find.byType(CueArt), findsNothing);
    await tester.pumpWidget(const SizedBox.shrink());
    expect(tester.takeException(), isNull);
  });
  testWidgets('changing motion preferences stops the cue without replay', (
    tester,
  ) async {
    await tester.pumpWidget(host(false));
    expect(find.byType(CueArt), findsOneWidget);
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pumpWidget(host(true));
    expect(find.byType(CueArt), findsNothing);
    await tester.pumpWidget(host(false));
    expect(find.byType(CueArt), findsNothing);
    await tester.pumpWidget(const SizedBox.shrink());
    expect(tester.takeException(), isNull);
  });
  testWidgets('a cue retires once and can be removed during playback', (
    tester,
  ) async {
    await tester.pumpWidget(host(false));
    // The first frame only starts the ticker; the next one plays it out.
    await tester.pump();
    await tester.pump(
      LearningCue.lesson.duration + const Duration(milliseconds: 50),
    );
    await tester.pump();
    expect(find.byType(CueArt), findsNothing);
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pumpWidget(host(false));
    await tester.pump(const Duration(milliseconds: 30));
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump(const Duration(seconds: 2));
    expect(tester.hasRunningAnimations, isFalse);
    expect(tester.takeException(), isNull);
  });
}
