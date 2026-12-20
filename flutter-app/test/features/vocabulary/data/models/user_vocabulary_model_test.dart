import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/vocabulary/data/models/user_vocabulary_model.dart';

void main() {
  group('UserVocabularyModel.fromJson', () {
    Map<String, dynamic> baseJson({Map<String, dynamic>? vocabulary}) => {
      'id': 'uv-1',
      'user_id': 'user-1',
      'vocabulary_id': 'vocab-1',
      'status': 'learning',
      'ease_factor': 2.5,
      'interval': 1,
      'repetitions': 0,
      'next_review_date': '2026-01-01T00:00:00Z',
      'added_at': '2026-01-01T00:00:00Z',
      if (vocabulary != null) 'vocabulary': vocabulary,
    };

    test('reads word from the nested vocabulary item', () {
      final model = UserVocabularyModel.fromJson(
        baseJson(vocabulary: {'word': 'Serendipity'}),
      );

      expect(model.word, 'Serendipity');
    });

    test('leaves word null when the backend omits the nested item', () {
      final model = UserVocabularyModel.fromJson(baseJson());

      expect(model.word, isNull);
    });

    test('keeps embedded review data and the duplicate flag together', () {
      final row = UserVocabularyModel.fromJson({
        ...baseJson(
          vocabulary: {
            'id': 'vocab-1',
            'word': 'Serendipity',
            'definition': 'A fortunate discovery',
            'part_of_speech': 'noun',
            'difficulty_level': 'C1',
            'created_at': '2026-01-01T00:00:00Z',
          },
        ),
        'already_in_collection': true,
      }).toEntity();

      expect(row.alreadyInCollection, isTrue);
      expect(row.item?.id, row.vocabularyId);
      expect(row.item?.word, row.word);
    });

    test('knows when the add found the word already collected', () {
      final added = UserVocabularyModel.fromJson(baseJson());
      final again = UserVocabularyModel.fromJson({
        ...baseJson(),
        'already_in_collection': true,
      });

      expect(added.alreadyInCollection, isFalse);
      expect(again.alreadyInCollection, isTrue);
      expect(again.toEntity().alreadyInCollection, isTrue);
    });
  });
}
