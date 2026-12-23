import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/admin/features/lesson_exercises/data/lesson_exercises_repository.dart';

import '../users/admin_test_api.dart';

/// Every lesson content in the exported courses, the shapes production holds.
List<Map<String, dynamic>> _storedLessons() {
  final found = <Map<String, dynamic>>[];
  void walk(Object? node) {
    if (node is Map) {
      if (node['exercises'] is List) found.add(Map.from(node));
      node.values.forEach(walk);
    } else if (node is List) {
      node.forEach(walk);
    }
  }

  for (final file in Directory(
    '../backend-service/content/courses',
  ).listSync().whereType<File>().where((f) => f.path.endsWith('.json'))) {
    walk(jsonDecode(file.readAsStringSync()));
  }
  return found;
}

Map<String, dynamic> _reply(Object? content, [String hash = 'h1']) => {
  'data': {'id': 'one', 'content': content, 'content_hash': hash},
};

void main() {
  test(
    'every stored lesson opens, and an untouched save is identical',
    () async {
      final lessons = _storedLessons();
      expect(lessons.length, greaterThan(200));
      for (final content in lessons) {
        final api = FakeAdminApi((m, p, q) async => (200, _reply(content)));
        final repo = LessonExercisesRepository(api: api.client);
        final exercises = await repo.getLessonContent('one');
        await repo.saveLessonContent('one', exercises);
        expect(jsonEncode(api.sent.last.body['content']), jsonEncode(content));
      }
    },
  );

  const plain = {
    'id': 'a',
    'type': 'multiple_choice',
    'ui_type': 'multiple_choice',
    'question': 'Pick',
    'options': ['go', 'went', 'went'],
    'correct_answer': 'went',
    'concept_id': 'grammar:past',
  };

  test('plain options are read by position, one of them correct', () {
    final options = Exercise.fromJson(plain).options!;
    expect(options.map((o) => o.id), ['0', '1', '2']);
    expect(options.map((o) => o.isCorrect), [false, true, false]);
  });

  test('edited plain options stay plain and other keys survive', () async {
    final api = FakeAdminApi(
      (m, p, q) async => (
        200,
        _reply({
          'exercises': [plain],
        }),
      ),
    );
    final repo = LessonExercisesRepository(api: api.client);
    final exercise = (await repo.getLessonContent('one')).single;
    await repo.saveLessonContent('one', [
      Exercise.fromJson({
        ...exercise.toJson(),
        'correct_answer': 'gone',
        'options': [
          {'id': '0', 'text': 'go', 'is_correct': false},
          {'id': '3', 'text': 'gone', 'is_correct': true},
        ],
      }),
    ]);
    expect(api.sent.last.body['content']['exercises'], [
      {
        ...plain,
        'options': ['go', 'gone'],
        'correct_answer': 'gone',
      },
    ]);
  });

  test('a save carries the hash of the version it was made from', () async {
    var hash = 'h1';
    final api = FakeAdminApi(
      (m, p, q) async => (
        200,
        _reply({
          'exercises': [plain],
          if (hash == 'h2') 'source': 'kept by the server',
        }, hash),
      ),
    );
    final repo = LessonExercisesRepository(api: api.client);
    final exercises = await repo.getLessonContent('one');
    hash = 'h2';
    final saved = await repo.saveLessonContent('one', exercises);
    await repo.saveLessonContent('one', saved);
    final puts = api.where('PUT', '/admin/lessons/one/content').toList();
    expect(puts.map((r) => r.body['expected_content_hash']), ['h1', 'h2']);
    expect(puts.last.body['content']['source'], 'kept by the server');
    expect(puts.first.body.containsKey('total_exercises'), isFalse);
  });

  test(
    'a lesson saved by someone else is told apart from other errors',
    () async {
      var refuse = false;
      final api = FakeAdminApi(
        (m, p, q) async => refuse
            ? (
                409,
                {
                  'error': {
                    'message': 'changed',
                    'details': {'reason': 'lesson_changed'},
                  },
                },
              )
            : (
                200,
                _reply({
                  'exercises': [plain],
                }),
              ),
      );
      final repo = LessonExercisesRepository(api: api.client);
      final exercises = await repo.getLessonContent('one');
      refuse = true;
      await expectLater(
        repo.saveLessonContent('one', exercises),
        throwsA(isA<LessonChangedElsewhere>()),
      );
    },
  );
}
