import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/level/domain/entities/proficiency_entity.dart';

Map<String, dynamic> _skill(double score, int done) => {
  'score': score,
  'confidence': 0.5,
  'estimated_level': 'A2',
  'accuracy': 0.8,
  'trend': 'stable',
  'exercises_completed': done,
};

void main() {
  final profile = ProficiencyProfile.fromJson({
    'skills': {
      'vocabulary': _skill(60, 10),
      'grammar': _skill(40, 10),
      'reading': _skill(0, 0),
      'listening': _skill(0, 0),
      'speaking': _skill(5, 20),
      'writing': _skill(95, 20),
    },
  });

  test('a stale speaking or writing score is never weakest or strongest', () {
    expect(profile.weakestSkills.map((s) => s.skill), [
      SkillType.grammar,
      SkillType.vocabulary,
    ]);
    expect(profile.strongestSkills.map((s) => s.skill), [
      SkillType.vocabulary,
      SkillType.grammar,
    ]);
  });

  test('speaking and writing are not reported as unmeasured gaps', () {
    expect(profile.unmeasuredSkills.map((s) => s.skill).toSet(), {
      SkillType.reading,
      SkillType.listening,
    });
  });
}
