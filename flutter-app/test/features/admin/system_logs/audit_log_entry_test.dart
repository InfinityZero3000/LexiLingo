import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/admin/features/system_logs/data/logs_repository.dart';

import '../users/admin_test_api.dart';

void main() {
  group('LogsRepository.exportCsv', () {
    const endpoint = '/admin/rbac/audit-logs/export';
    const header =
        'created_at,actor,actor_email,action,resource_type,resource_id,ip_address,details\r\n';
    test(
      'exports all matching rows, retaining BOM, quotes and UTF-8 content',
      () async {
        const csv =
            '\uFEFF${header}2026-10-03,An,an@example.org,update,user,1,,"Họ, tên"\r\n';
        final api = FakeAdminApi((m, p, q) async => (200, csv));
        const filters = {
          'action': 'update',
          'resource_type': 'user',
          'resource_id': '1',
          'user_id': 'e01cf9d4-09db-41ba-94a4-960a6c249bd9',
          'date_from': '2026-10-01T00:00:00Z',
          'date_to': '2026-10-31T23:59:59Z',
          'q': 'Họ, tên',
        };
        final result = await LogsRepository(api: api.client).exportCsv({
          ...filters,
          'page': 3,
          'per_page': 20,
          'other': 'ignored',
        });
        expect(result, csv);
        expect(api.where('GET', endpoint).single.query, filters);
      },
    );

    test(
      'accepts header-only CSV without a BOM and skips blank filters',
      () async {
        final api = FakeAdminApi((m, p, q) async => (200, header));
        final csv = await LogsRepository(
          api: api.client,
        ).exportCsv({'q': '', 'resource_id': null});
        expect(csv, header);
        expect(api.where('GET', endpoint).single.query, isEmpty);
      },
    );

    test(
      'rejects an unexpected body before handing it to the export UI',
      () async {
        for (final body in <Object>[
          {'logs': []},
          '<html>Sign in</html>',
          'date,actor,details',
        ]) {
          final api = FakeAdminApi((m, p, q) async => (200, body));
          await expectLater(
            LogsRepository(api: api.client).exportCsv({}),
            throwsFormatException,
          );
        }
      },
    );
  });

  group('AuditLogEntry.fromJson', () {
    test('parses audit log fields and stringifies identifiers', () {
      final entry = AuditLogEntry.fromJson({
        'created_at': '2026-08-06T08:30:00Z',
        'action': 'assign_role',
        'resource_type': 'user',
        'resource_id': 42,
        'details': 'Assigned admin role',
        'user_id': 7,
      });

      expect(entry.createdAt, '2026-08-06T08:30:00Z');
      expect(entry.action, 'assign_role');
      expect(entry.resourceType, 'user');
      expect(entry.resourceId, '42');
      expect(entry.details, 'Assigned admin role');
      expect(entry.userId, '7');
    });

    test('uses empty required fields and preserves nullable fields', () {
      final entry = AuditLogEntry.fromJson({
        'created_at': null,
        'action': null,
        'resource_type': null,
        'resource_id': null,
        'details': null,
        'user_id': null,
      });

      expect(entry.createdAt, isEmpty);
      expect(entry.action, isEmpty);
      expect(entry.resourceType, isEmpty);
      expect(entry.resourceId, isNull);
      expect(entry.details, isNull);
      expect(entry.userId, isNull);
    });
  });
}
