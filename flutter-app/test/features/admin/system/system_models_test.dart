import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/admin/features/system/data/system_models.dart';
import 'package:lexilingo_app/features/admin/features/system/data/system_repository.dart';
import 'package:lexilingo_app/features/admin/features/system_logs/data/logs_repository.dart';
import 'package:lexilingo_app/features/admin/shared/admin_labels.dart';

void main() {
  group('JsonSnapshot', () {
    test('flattens scalars two levels deep and skips long strings', () {
      final s = JsonSnapshot.from({
        'status': 'ok',
        'uptime_seconds': 12500,
        'cpu': {'percent': 41.5, 'cores': 4},
        'deep': {
          'a': {'b': 1},
        },
        'flag': true,
        'blob': 'x' * 200,
        'tags': ['a', 'b'],
      });
      final map = {for (final e in s.scalars) e.key: e.value};
      expect(map['status'], 'ok');
      expect(map['uptime_seconds'], '12.5K');
      expect(map['cpu.percent'], '41.5');
      expect(map['flag'], '✓');
      expect(map['tags'], 'a, b');
      expect(map.containsKey('blob'), isFalse);
      expect(map.keys.any((k) => k.contains('deep')), isFalse);
    });

    test('lists of maps become tables; a raw list becomes `items`', () {
      final s = JsonSnapshot.from([
        {'name': 'redis', 'status': 'up'},
      ]);
      expect(s.tables['items'], hasLength(1));
      expect(adminRowTitle(s.tables['items']!.first), 'redis');
      expect(adminRowCaption(s.tables['items']!.first), contains('Status: up'));
      expect(JsonSnapshot.from(null).isEmpty, isTrue);
    });
  });

  test('a row reads as its name, without ids or raw timestamps', () {
    final row = {
      'lesson_id': 'b7a1',
      'lesson_title': 'Greetings',
      'attempts': 12,
      'last_at': '2026-12-22T00:00:00',
    };
    expect(adminRowTitle(row), 'Greetings');
    final caption = adminRowCaption(row);
    expect(caption, contains('Attempts: 12'));
    expect(caption, contains('22/12/2026 00:00'));
    expect(caption, isNot(contains('b7a1')));
    expect(caption, isNot(contains('Greetings')));
  });

  test('a word that is also a label is shown as written', () {
    expect(adminRowTitle({'word': 'reading', 'mastery_rate': 0.2}), 'reading');
  });

  test('labels drop grouping words and never walk into another key', () {
    expect(adminPathLabel('summary.total_events'), 'Total events');
    expect(adminPathLabel('memory.total_mb'), 'Memory · Total mb');
    expect(adminLabel('users.update'), 'Users.update');
    expect(adminLabel(''), '');
  });

  test('audit details read as label and value, text stays text', () {
    expect(adminDetails('{"is_active": false}'), 'Is active: ✗');
    expect(adminDetails('changed by hand'), 'changed by hand');
  });

  test('a stored value the form does not know stays selectable', () {
    expect(optionsWith(const ['a'], 'z'), ['a', 'z']);
    expect(optionsWith(const ['a'], 'a'), ['a']);
    expect(optionsWith(const ['a'], null), ['a']);
  });

  test('activation funnel steps parse counts and percentages', () {
    final steps = parseFunnelSteps({
      'steps': [
        {
          'key': 'signed_up',
          'label': 'Signed up',
          'count': 100,
          'pct_of_first': 100.0,
        },
        {
          'key': 'verified',
          'count': 60,
          'pct_of_first': 60.0,
          'pct_of_previous': 60,
        },
      ],
    });
    expect(steps.map((s) => s.count), [100, 60]);
    expect(steps[1].label, 'verified');
    expect(steps[1].pctOfPrevious, 60);
    expect(parseFunnelSteps('nope'), isEmpty);
  });

  test('role permissions group actions by resource', () {
    final p = RolePermissions.fromJson({
      'permissions': [
        {'resource': 'users', 'action': 'read'},
        {'resource': 'users', 'action': 'update'},
        {'resource': 'courses', 'action': 'read'},
      ],
    });
    expect(p.byResource['users'], ['read', 'update']);
    expect(p.byResource.keys, containsAll(['users', 'courses']));
  });

  test('extractList reads every list shape the admin API uses', () {
    expect(
      extractList([
        {'a': 1},
      ]),
      hasLength(1),
    );
    expect(
      extractList({
        'data': [
          {'a': 1},
        ],
      }),
      hasLength(1),
    );
    expect(
      extractList({
        'data': {
          'users': [
            {'a': 1},
            {'b': 2},
          ],
        },
      }),
      hasLength(2),
    );
    expect(
      extractList({
        'items': [
          {'a': 1},
        ],
      }),
      hasLength(1),
    );
    expect(extractList('x'), isEmpty);
  });

  test('audit facets tolerate missing keys', () {
    final f = AuditFacets.fromJson({
      'actions': ['login', 'delete'],
    });
    expect(f.actions, ['login', 'delete']);
    expect(f.resourceTypes, isEmpty);
    expect(AuditFacets.fromJson(null).actions, isEmpty);
  });

  test('CoursePopularity reads title and counts', () {
    final c = CoursePopularity.fromJson({
      'course_title': 'IELTS',
      'enrollments': 12,
      'completions': 3,
    });
    expect((c.title, c.enrollments, c.completions), ('IELTS', 12, 3));
  });
}
