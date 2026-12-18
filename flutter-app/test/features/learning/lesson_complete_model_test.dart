import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/learning/data/models/lesson_complete_model.dart';

Map<String, dynamic> _json({Object? courseProgress}) => {
  'attempt_id': 'a',
  'passed': true,
  'final_score': 90,
  'accuracy': 90,
  'course_progress': ?courseProgress,
};

void main() {
  test('reads the course progress the server reports after the attempt', () {
    expect(
      LessonCompleteModel.fromJson(_json(courseProgress: 50)).courseProgress,
      50.0,
    );
  });

  test('an older server without the field leaves it unknown', () {
    expect(LessonCompleteModel.fromJson(_json()).courseProgress, isNull);
  });
}
