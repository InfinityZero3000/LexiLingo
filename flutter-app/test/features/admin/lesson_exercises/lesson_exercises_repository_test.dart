import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/admin/features/lesson_exercises/data/lesson_exercises_repository.dart';

import '../users/admin_test_api.dart';

const _path = '/admin/lessons';
const _raw = {
  'id': 'a',
  'question': 'Pick the matching answer',
  'correct_answer': ['x', 'y'],
  'feedback': {'vi': 'Thử lại'},
  'options': [
    {'id': 'x', 'text': 'first', 'is_correct': true, 'audio': 'x.mp3'},
    {'id': 'y', 'text': 'second', 'is_correct': true, 'audio': 'y.mp3'},
  ],
};
const _other = {
  'id': 'b',
  'type': 'arrange',
  'bank': ['a', 'b'],
};
Map<String, dynamic> _body(String id) => {
  'data': {
    'id': id,
    'content': {
      'intro': {'lesson': id, 'image': 'intro.jpg'},
      'exercises': [_raw, _other],
    },
  },
};

void main() {
  for (final incoming in [true, false]) {
    test(
      'duplicate option IDs in ${incoming ? "snapshot" : "edits"} prevent destructive merging',
      () async {
        final duplicate = {
          ..._raw,
          'options': [
            {'id': 'x', 'audio': 'one.mp3'},
            {'id': 'x', 'audio': 'two.mp3'},
          ],
        };
        final body = {
          'data': {
            'id': 'one',
            'content': {
              'exercises': [incoming ? duplicate : _raw],
            },
          },
        };
        final api = FakeAdminApi((m, p, q) async => (200, body));
        final repo = LessonExercisesRepository(api: api.client);
        await repo.getLessonContent('one');
        final edited = Exercise.fromJson(incoming ? _raw : duplicate);
        await expectLater(
          repo.saveLessonContent('one', [edited]),
          throwsStateError,
        );
        expect(api.sent.single.method, 'GET');
      },
    );
  }

  test(
    'reorder, edit and remove preserve lesson, web and option metadata by ID',
    () async {
      final api = FakeAdminApi((m, p, q) async => (200, _body('one')));
      final repo = LessonExercisesRepository(api: api.client);
      final original = await repo.getLessonContent('one');
      final revised = Exercise.fromJson({
        ...original.first.toJson(),
        'question': 'Edited',
        'options': [
          {'id': 'y', 'text': 'second edited', 'is_correct': true},
          {'id': 'x', 'text': 'first', 'is_correct': true},
        ],
      });
      await repo.saveLessonContent('one', [original.last, revised]);
      final saved = api.where('PUT', '$_path/one/content').single;
      final editedRaw = {
        ..._raw,
        'question': 'Edited',
        'options': [
          {
            'id': 'y',
            'text': 'second edited',
            'is_correct': true,
            'audio': 'y.mp3',
          },
          {'id': 'x', 'text': 'first', 'is_correct': true, 'audio': 'x.mp3'},
        ],
      };
      expect(saved.body, {
        'content': {
          'intro': {'lesson': 'one', 'image': 'intro.jpg'},
          'exercises': [_other, editedRaw],
        },
        'total_exercises': 2,
      });
      await repo.saveLessonContent('one', [revised]);
      expect(api.sent.last.body['content']['exercises'], [editedRaw]);
      expect(api.sent.last.body['total_exercises'], 1);
    },
  );

  test(
    'requires a matching snapshot and unique nonempty IDs before writing',
    () async {
      final api = FakeAdminApi((m, p, q) async => (200, _body('one')));
      final repo = LessonExercisesRepository(api: api.client);
      await expectLater(repo.saveLessonContent('one', []), throwsStateError);
      final items = await repo.getLessonContent('one');
      await expectLater(repo.saveLessonContent('two', items), throwsStateError);
      await expectLater(
        repo.saveLessonContent('one', [items.first, items.first]),
        throwsStateError,
      );
      await expectLater(
        repo.saveLessonContent('one', [
          Exercise.fromJson({'id': '  '}),
        ]),
        throwsStateError,
      );
      expect(api.sent.single.method, 'GET');
    },
  );

  for (final invalid in <String, Map<String, dynamic>>{
    'different lesson': {'id': 'two', 'content': {}},
    'no content field': {'id': 'one'},
    'missing ID': {
      'id': 'one',
      'content': {
        'exercises': [
          {'question': 'Missing'},
        ],
      },
    },
    'duplicate ID': {
      'id': 'one',
      'content': {
        'exercises': [_raw, _raw],
      },
    },
  }.entries) {
    test(
      'malformed response (${invalid.key}) invalidates the previous snapshot',
      () async {
        var body = _body('one');
        final api = FakeAdminApi((m, p, q) async => (200, body));
        final repo = LessonExercisesRepository(api: api.client);
        final original = await repo.getLessonContent('one');
        body = {'data': invalid.value};
        await expectLater(repo.getLessonContent('one'), throwsFormatException);
        await expectLater(
          repo.saveLessonContent('one', original),
          throwsStateError,
        );
        expect(api.sent.map((r) => r.method), ['GET', 'GET']);
      },
    );
  }

  test('late GET cannot replace the snapshot of a newer lesson', () async {
    final old = Completer<(int, Object)>();
    final api = FakeAdminApi((m, p, q) async {
      if (p == '$_path/one') return old.future;
      return (200, _body('two'));
    });
    final repo = LessonExercisesRepository(api: api.client);
    final stale = expectLater(repo.getLessonContent('one'), throwsStateError);
    final current = await repo.getLessonContent('two');
    old.complete((200, _body('one')));
    await stale;
    await expectLater(repo.saveLessonContent('one', current), throwsStateError);
    await repo.saveLessonContent('two', current);
    expect(api.sent.last.body['content'], _body('two')['data']['content']);
  });

  test(
    'late PUT for a previous lesson cannot overwrite a newer snapshot',
    () async {
      final old = Completer<(int, Object)>();
      final api = FakeAdminApi((m, p, q) async {
        if (p == '$_path/one/content') return old.future;
        return (200, _body(p.split('/').last));
      });
      final repo = LessonExercisesRepository(api: api.client);
      await repo.getLessonContent('one');
      final save = repo.saveLessonContent('one', []);
      final current = await repo.getLessonContent('two');
      old.complete((200, {}));
      await save;
      await repo.saveLessonContent('two', current);
      expect(api.sent.last.body['content'], _body('two')['data']['content']);
    },
  );
}
