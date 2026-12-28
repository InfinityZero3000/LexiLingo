import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/envelope.dart';
import 'package:lexilingo_app/core/state/paginated_list_controller.dart';
import 'package:lexilingo_app/features/grammar/domain/grammar_lesson.dart';
import 'package:lexilingo_app/features/grammar/domain/grammar_repository.dart';

class GrammarRemoteDataSource implements GrammarRepository {
  const GrammarRemoteDataSource(this._api);

  final ApiClient _api;

  @override
  Future<({PageResult<GrammarLessonSummary> page, List<String> levels})> list(
    PageRequest request, {
    String? level,
    String query = '',
  }) async {
    final body = await _api.get(
      Uri(
        path: '/grammar',
        queryParameters: {
          ...PaginationStyle.limitOffset.query(request),
          if (level != null) 'level': level,
          if (query.trim().isNotEmpty) 'q': query.trim(),
        },
      ).toString(),
    );
    final data = unwrapEnvelope(body);
    return (
      page: PageResult.fromBody(
        data,
        (json) => GrammarLessonSummary.fromJson(json as Map<String, dynamic>),
      ),
      levels: [
        for (final l in (data as Map)['levels'] as List? ?? const []) '$l',
      ],
    );
  }

  @override
  Future<GrammarLesson> read(String id) async => GrammarLesson.fromJson(
    unwrapEnvelope(await _api.get('/grammar/$id')) as Map<String, dynamic>,
  );
}
