import '../../domain/entities/review_session_entity.dart';
import '../../domain/entities/user_vocabulary_entity.dart';
import '../../domain/entities/vocabulary_item_entity.dart';
import '../../domain/repositories/vocabulary_repository.dart';

/// Resolve each missing item once per batch. Never cache learner rows or
/// carry items across sessions. Two cards can share a word but not a rating.
Future<List<ReviewCardEntity>> loadReviewCards(
  VocabularyRepository repository,
  List<UserVocabularyEntity> rows,
) async {
  final items = <String, VocabularyItemEntity>{
    for (final row in rows)
      if (row.item != null && row.item!.id == row.vocabularyId)
        row.vocabularyId: row.item!,
  };
  final missing = {
    for (final row in rows)
      if (!items.containsKey(row.vocabularyId)) row.vocabularyId,
  };
  if (missing.isNotEmpty) {
    await Future.wait(
      missing.map((id) async {
        final result = await repository.getVocabularyItem(id);
        result.forEach((item) => items[id] = item);
      }),
    );
  }
  return [
    for (final row in rows)
      if (items[row.vocabularyId] case final item?)
        ReviewCardEntity(userVocabulary: row, vocabularyItem: item),
  ];
}
