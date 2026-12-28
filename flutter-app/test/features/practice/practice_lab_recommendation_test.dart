import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/level/domain/entities/proficiency_entity.dart';
import 'package:lexilingo_app/features/practice/presentation/widgets/practice_lab_models.dart';

/// Regressions for the four recommendation defects found in the skill-loop
/// audit. Each one made "practise this next" mean something other than what it
/// claimed.
SkillScore _score(
  SkillType skill, {
  double score = 0,
  int exercises = 0,
  double confidence = 0,
}) => SkillScore(
  skill: skill,
  score: score,
  confidence: confidence,
  estimatedLevel: 'A1',
  accuracy: 0,
  trend: 'stable',
  exercisesCompleted: exercises,
);

ProficiencyProfile _profile(List<SkillScore> scores) => ProficiencyProfile(
  userId: 'u1',
  assessedLevel: 'A1',
  overallScore: 0,
  totalXp: 0,
  skills: {for (final s in scores) s.skill: s},
  exercisesCompleted: 0,
  correctExercises: 0,
  accuracy: 0,
  lessonsCompleted: 0,
);

void main() {
  group('weakest skills need evidence', () {
    test('a learner who has practised nothing has no weakest skill', () {
      // The backend returns all six skills zero-filled, so sorting by score
      // used to hand back whichever two came first — insertion order dressed
      // up as a diagnosis.
      final profile = _profile([
        for (final skill in SkillType.values) _score(skill),
      ]);

      expect(profile.weakestSkills, isEmpty);
      // Speaking and writing are never measured, so only four can be unmeasured.
      expect(profile.unmeasuredSkills, hasLength(4));
    });

    test('an unmeasured zero never outranks a measured low score', () {
      final profile = _profile([
        _score(SkillType.reading, score: 35, exercises: 12, confidence: 0.24),
        _score(SkillType.listening), // never practised
        _score(SkillType.grammar, score: 20, exercises: 5, confidence: 0.10),
      ]);

      expect(
        profile.weakestSkills.map((s) => s.skill),
        [SkillType.grammar, SkillType.reading],
        reason: 'listening has no evidence, so it cannot be called a weakness',
      );
    });

    test('on a tie the better-measured score wins', () {
      final profile = _profile([
        _score(SkillType.reading, score: 40, exercises: 2, confidence: 0.04),
        _score(SkillType.grammar, score: 40, exercises: 45, confidence: 0.90),
      ]);

      expect(profile.weakestSkills.first.skill, SkillType.grammar);
    });

    test('speaking and writing scores are never ranked', () {
      final profile = _profile([
        _score(SkillType.speaking, score: 5, exercises: 30, confidence: 0.6),
        _score(SkillType.writing, score: 99, exercises: 30, confidence: 0.6),
        _score(SkillType.reading, score: 50, exercises: 12, confidence: 0.24),
      ]);

      expect(profile.weakestSkills.map((s) => s.skill), [SkillType.reading]);
      expect(profile.strongestSkills.map((s) => s.skill), [SkillType.reading]);
    });

    test('strongest skills apply the same rule', () {
      final profile = _profile([
        _score(SkillType.reading, score: 70, exercises: 20, confidence: 0.40),
        _score(SkillType.listening), // unmeasured
      ]);

      expect(profile.strongestSkills.map((s) => s.skill), [SkillType.reading]);
    });
  });

  group('recommendations', () {
    test('a free learner is never handed a locked card', () {
      // No catalog skill is premiumOnly today (writing's lock was removed —
      // it just navigated to Lexi chat, which is free from its own tab
      // anyway), but the filter itself must still hold for whenever a
      // premium-only item exists, so this builds one synthetically rather
      // than relying on the catalog to carry one.
      const lockedItem = PracticeLabItem(
        skill: SkillType.writing,
        titleKey: 'x',
        subtitleKey: 'x',
        actionKey: 'x',
        estimateKey: 'x',
        icon: Icons.lock_rounded,
        color: Colors.black,
        destination: PracticeLabDestination.lexi,
        recommended: true,
        premiumOnly: true,
      );
      final items = [
        lockedItem,
        ...buildPracticeLabItems(
          weakestSkills: [_score(SkillType.reading, score: 30, exercises: 9)],
        ),
      ];

      final free = recommendedPracticeItems(items: items, hasPremium: false);
      expect(free.any((item) => item.premiumOnly), isFalse);
      expect(free, isNotEmpty);

      final paid = recommendedPracticeItems(items: items, hasPremium: true);
      expect(paid.any((item) => item.premiumOnly), isTrue);
    });

    test('a learner with nothing due is not sent to an empty review', () {
      final items = buildPracticeLabItems(weakestSkills: const []);
      bool isReview(PracticeLabItem item) =>
          item.destination == PracticeLabDestination.vocabularyReview;

      expect(
        recommendedPracticeItems(items: items).any(isReview),
        isTrue,
        reason: 'unknown count keeps the starter card',
      );
      expect(
        recommendedPracticeItems(
          items: items,
          dueVocabularyCount: 4,
        ).any(isReview),
        isTrue,
      );
      final none = recommendedPracticeItems(
        items: items,
        dueVocabularyCount: 0,
      );
      expect(none.any(isReview), isFalse);
      expect(
        none,
        hasLength(2),
        reason: 'the freed slot goes to another skill',
      );
    });

    test('two cards of the same skill never fill both slots', () {
      // The mistake notebook is also tagged `reading`, so a reading weakness
      // could return two routes to the same practice and hide the second
      // weakness entirely.
      final items = buildPracticeLabItems(
        weakestSkills: [
          _score(SkillType.reading, score: 30, exercises: 9),
          _score(SkillType.grammar, score: 35, exercises: 11),
        ],
      );

      final picked = recommendedPracticeItems(items: items);
      expect(picked, hasLength(2));
      expect(
        picked.map((item) => item.skill).toSet(),
        hasLength(2),
        reason: 'each recommendation should offer a different skill',
      );
    });

    test('falls back to distinct starter cards when nothing is measured', () {
      final picked = recommendedPracticeItems(
        items: buildPracticeLabItems(),
        hasPremium: false,
      );

      expect(picked, hasLength(2));
      expect(picked.map((item) => item.skill).toSet(), hasLength(2));
      expect(picked.any((item) => item.premiumOnly), isFalse);
    });
  });

  group('one skill-to-destination table', () {
    test('every skill resolves, and writing goes to Lexi', () {
      // Today's Plan kept a second copy of this and had already drifted:
      // writing pointed at games there and at Lexi here.
      for (final skill in SkillType.values) {
        expect(practiceDestinationForSkill(skill), isNotNull);
      }
      expect(
        practiceDestinationForSkill(SkillType.writing),
        PracticeLabDestination.lexi,
      );
      expect(
        practiceDestinationForSkill(SkillType.listening),
        PracticeLabDestination.podcast,
      );
    });

    test('each card sits on the destination the shared table names', () {
      for (final item in buildPracticeLabItems()) {
        // Extra cards beside a skill's own one.
        if (const {
          PracticeLabDestination.mistakeNotebook,
          PracticeLabDestination.grammarLibrary,
        }.contains(item.destination)) {
          continue;
        }
        expect(
          item.destination,
          practiceDestinationForSkill(item.skill),
          reason: '${item.skill} card should match the shared mapping',
        );
      }
    });
  });
}
