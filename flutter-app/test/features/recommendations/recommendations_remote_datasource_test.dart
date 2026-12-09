import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/features/recommendations/data/datasources/recommendations_remote_datasource.dart';
import 'package:lexilingo_app/features/recommendations/domain/entities/recommendation_item.dart';

class _Online implements NetworkInfo {
  @override
  Future<bool> get isConnected async => true;
}

Map<String, dynamic> _item(
  String type,
  String id, {
  String title = 'A title',
  Map<String, dynamic>? payload,
  String? reasonCode,
  Map<String, String> reasonArgs = const {},
}) => {
  'item_id': id,
  'item_type': type,
  'title': title,
  'topic': 'grammar',
  'level': 'B1',
  'reason_code': reasonCode,
  'reason_args': reasonArgs,
  'payload': payload ?? <String, dynamic>{},
};

RecommendationsRemoteDataSource _source(
  Map<String, dynamic> data, {
  void Function(http.Request)? onRequest,
}) {
  final client = ApiClient(
    baseUrl: 'https://api.example.test/api/v1',
    networkInfo: _Online(),
    client: MockClient((request) async {
      onRequest?.call(request);
      return http.Response(jsonEncode({'data': data}), 200);
    }),
  );
  addTearDown(client.close);
  return RecommendationsRemoteDataSource(apiClient: client);
}

void main() {
  test('asks for the home surface with the given limit', () async {
    late http.Request seen;
    final source = _source({'items': <Object>[]}, onRequest: (r) => seen = r);

    await source.getHome(limit: 5);

    expect(seen.url.path, '/api/v1/recommendations');
    expect(seen.url.queryParameters, {'surface': 'home', 'limit': '5'});
  });

  test('parses lesson and course items with their reason', () async {
    final result = await _source({
      'degraded': false,
      'items': [
        _item(
          'lesson',
          'l1',
          payload: {'course_id': 'c9'},
          reasonCode: 'topic',
          reasonArgs: {'topic': 'grammar'},
        ),
        _item('course', 'c1', reasonCode: 'due'),
      ],
    }).getHome(limit: 5);

    expect(result.degraded, isFalse);
    expect(result.items.map((i) => i.kind), [
      RecommendationKind.lesson,
      RecommendationKind.course,
    ]);
    final lesson = result.items.first;
    expect(lesson.id, 'l1');
    expect(lesson.courseId, 'c9');
    expect(lesson.reasonCode, 'topic');
    expect(lesson.reasonArgs, {'topic': 'grammar'});
    expect(result.items[1].reasonCode, 'due');
  });

  test(
    'drops vocab, video, unknown types, untitled items and lessons with no course',
    () async {
      final result = await _source({
        'items': [
          _item('vocab', 'w1'),
          _item('video', 'v1'),
          _item('podcast', 'p1'),
          _item('course', 'c1', title: '  '),
          _item('lesson', 'l1'),
          _item('lesson', 'l2', payload: {'course_id': ''}),
          _item('course', 'c2'),
        ],
      }).getHome(limit: 5);

      expect(result.items.map((i) => i.id), ['c2']);
    },
  );

  test('keeps the degraded flag', () async {
    final result = await _source({
      'degraded': true,
      'items': [_item('course', 'c1')],
    }).getHome(limit: 5);

    expect(result.degraded, isTrue);
    expect(result.items, hasLength(1));
  });

  test('a body with no item list is an empty result', () async {
    final result = await _source({}).getHome(limit: 5);

    expect(result.items, isEmpty);
    expect(result.degraded, isFalse);
  });
}
