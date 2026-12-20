import '../../domain/entities/review_session_entity.dart';
import '../../domain/entities/user_vocabulary_entity.dart';
import '../../domain/repositories/vocabulary_repository.dart';

/// Preserve the server's ordering, including when only a few rows need IO.
Future<List<ReviewCardEntity>> loadReviewCards(
  VocabularyRepository repository,
  List<UserVocabularyEntity> rows,
) async {
  final cards = await Future.wait(
    rows.map((row) async {
      final embedded = row.item;
      final item = embedded != null && embedded.id == row.vocabularyId
          ? embedded
          : (await repository.getVocabularyItem(
              row.vocabularyId,
            )).fold((_) => null, (value) => value);
      return item == null
          ? null
          : ReviewCardEntity(userVocabulary: row, vocabularyItem: item);
    }),
  );
  return cards.whereType<ReviewCardEntity>().toList();
}
