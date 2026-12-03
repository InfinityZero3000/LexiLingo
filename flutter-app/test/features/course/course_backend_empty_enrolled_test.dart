import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/features/course/data/datasources/course_backend_datasource.dart';

class _Online implements NetworkInfo {
  @override
  Future<bool> get isConnected async => true;
}

CourseBackendDataSourceImpl _source(String body) => CourseBackendDataSourceImpl(
  apiClient: ApiClient(
    baseUrl: 'https://api.example.test',
    networkInfo: _Online(),
    client: MockClient(
      (_) async => http.Response(
        body,
        200,
        headers: {'content-type': 'application/json'},
      ),
    ),
  ),
);

const _empty = '''
{"success": true, "data": [],
 "pagination": {"page": 1, "page_size": 20, "total": 0, "total_pages": 0},
 "meta": {"request_id": "r", "timestamp": "2026-12-02T00:00:00Z"}}
''';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  // On 2026-12-02 an iPhone showed seeded demo course "1" as enrolled for a
  // learner with none; opening it asked the backend for /courses/1 (a 422).
  test('an empty enrolled list from the backend stays empty', () async {
    final page = await _source(_empty).getEnrolledCourses();

    expect(page.data, isEmpty);
    expect(page.meta.requestId, isNot(startsWith('local-sqlite')));
  });

  test('an empty course list from the backend stays empty', () async {
    final page = await _source(_empty).getCourses();

    expect(page.data, isEmpty);
    expect(page.meta.requestId, isNot(startsWith('local-sqlite')));
  });
}
