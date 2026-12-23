import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/admin/features/lesson_exercises/data/lesson_exercises_repository.dart';
import 'package:lexilingo_app/features/admin/features/lesson_exercises/presentation/lesson_exercises_screen.dart';

import '../users/admin_screen_host.dart';
import '../users/admin_test_api.dart';

// Untidy on purpose: opening and closing the form must not tidy any of it.
const _exercises = [
  {
    'id': 'choice',
    'type': 'choice',
    'ui_type': 'multiple_choice',
    'question': 'Pick one ',
    'options': ['go ', 'went'],
    'correct_answer': 'went',
    'hint': '',
    'difficulty': 1,
    'points': 10,
  },
  {
    'id': 'pairs',
    'type': 'matching',
    'ui_type': 'match_word_to_meaning',
    'question': 'Match',
    'options': ['a', 'b', 'x', 'y'],
    'correct_answer': 'a:x, b:y',
    'difficulty': 1,
    'points': 10,
  },
  {
    'id': 'arrange',
    'type': 'reorder',
    'ui_type': 'arrange_the_sentence',
    'question': 'Arrange',
    'options': ['home', 'go', 'I'],
    'correct_answer': 'I go home.',
    'difficulty': 1,
    'points': 10,
  },
  {
    'id': 'typed',
    'type': 'fill_blank',
    'ui_type': 'dialogue_completion',
    'question': 'A: How are you? B: ___',
    'correct_answer': 'Fine',
  },
];

Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

Future<FakeAdminApi> _open(
  WidgetTester tester, {
  (int, Object) Function()? onSave,
  List<Map<String, Object>> exercises = _exercises,
}) async {
  final api = FakeAdminApi((method, path, query) async {
    if (method == 'PUT' && onSave != null) return onSave();
    return (
      200,
      {
        'data': {
          'id': 'one',
          'content': {'exercises': exercises},
          'content_hash': 'h1',
        },
      },
    );
  });
  await pumpAdminScreen(
    tester,
    LessonExercisesScreen(
      lessonId: 'one',
      lessonTitle: 'Lesson',
      repository: LessonExercisesRepository(api: api.client),
    ),
    slugs: ['courses:read', 'courses:update'],
    size: const Size(800, 1600),
  );
  await tester.pumpAndSettle();
  return api;
}

void main() {
  testWidgets('opening each exercise and pressing Done changes nothing', (
    tester,
  ) async {
    final api = await _open(tester);
    for (var i = 0; i < _exercises.length; i++) {
      await _tap(tester, find.byIcon(Icons.edit_outlined).at(i));
      await _tap(tester, find.text('adminUi.exercises.done'));
    }
    await _tap(tester, find.text('adminUi.exercises.save'));
    expect(
      api.where('PUT', '/admin/lessons/one/content').single.body['content'],
      {'exercises': _exercises},
    );
  });

  testWidgets('a new exercise may leave the answer of free writing empty', (
    tester,
  ) async {
    await _open(tester);
    await _tap(tester, find.byIcon(Icons.add));
    await _tap(tester, find.byType(DropdownButtonFormField<String>));
    await _tap(
      tester,
      find.text('adminUi.exercises.type.short_writing_answer').last,
    );
    await tester.enterText(find.byType(TextFormField).first, 'Write a line');
    await _tap(tester, find.text('adminUi.exercises.done'));
    expect(tester.takeException(), isNull);
    expect(find.text('Write a line'), findsOneWidget);
  });

  testWidgets('a conflict keeps the draft until the admin discards it', (
    tester,
  ) async {
    final api = await _open(
      tester,
      onSave: () => (
        409,
        {
          'error': {
            'message': 'changed',
            'details': {'reason': 'lesson_changed'},
          },
        },
      ),
    );
    await _tap(tester, find.byIcon(Icons.edit_outlined).first);
    await tester.enterText(find.byType(TextFormField).first, 'My draft');
    await _tap(tester, find.text('adminUi.exercises.done'));
    await _tap(tester, find.text('adminUi.exercises.save'));
    expect(find.text('adminDesk.lessonChanged'), findsOneWidget);
    expect(find.text('My draft'), findsOneWidget);
    expect(api.where('GET', '/admin/lessons/one'), hasLength(1));

    await _tap(tester, find.text('adminDesk.discardDraft'));
    await _tap(tester, find.text('adminDesk.discardDraft').last);
    expect(find.text('My draft'), findsNothing);
    expect(find.text('adminDesk.lessonChanged'), findsNothing);
    expect(api.where('GET', '/admin/lessons/one'), hasLength(2));
  });

  testWidgets('retry after a failed save sends the draft again', (
    tester,
  ) async {
    final api = await _open(tester, onSave: () => (500, {}));
    await _tap(tester, find.byIcon(Icons.keyboard_arrow_down).first);
    await _tap(tester, find.text('adminUi.exercises.save'));
    await _tap(tester, find.text('adminUi.exercises.retry'));
    expect(api.where('PUT', '/admin/lessons/one/content'), hasLength(2));
  });

  testWidgets('new arrange tiles never take over the audio of another word', (
    tester,
  ) async {
    const exercise = {
      'id': 'a',
      'type': 'reorder',
      'ui_type': 'arrange_the_sentence',
      'question': 'Arrange',
      'options': [
        {'id': '0', 'text': 'go', 'is_correct': false, 'audio': 'go.mp3'},
        {'id': '1', 'text': 'I', 'is_correct': false, 'audio': 'I.mp3'},
      ],
      'correct_answer': 'I go',
    };
    final api = await _open(tester, exercises: const [exercise]);
    await _tap(tester, find.byIcon(Icons.edit_outlined));
    await tester.enterText(find.byType(TextFormField).at(1), 'We go');
    await _tap(tester, find.text('adminUi.exercises.done'));
    await _tap(tester, find.text('adminUi.exercises.save'));
    final body = api.where('PUT', '/admin/lessons/one/content').single.body;
    final options = body['content']['exercises'][0]['options'] as List;
    expect(options, hasLength(2));
    for (final option in options) {
      expect(option['audio'], option['text'] == 'go' ? 'go.mp3' : isNull);
    }
  });
}
