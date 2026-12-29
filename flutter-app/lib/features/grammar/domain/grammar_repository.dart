import 'package:lexilingo_app/core/state/paginated_list_controller.dart';
import 'package:lexilingo_app/features/grammar/domain/grammar_lesson.dart';

abstract interface class GrammarRepository {
  /// One page, with the levels that have at least one lesson.
  Future<({PageResult<GrammarLessonSummary> page, List<String> levels})> list(
    PageRequest request, {
    String? level,
    String query = '',
  });

  Future<GrammarLesson> read(String id);
}
