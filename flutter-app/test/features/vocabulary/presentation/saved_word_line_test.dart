import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocab_word.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/saved_word_line.dart';

void main() {
  final now = DateTime(2026, 6, 20, 1);
  String? line(DateTime? saved, [String? source]) => savedWordLine(
    VocabWord(word: 'w', definition: 'd', savedAt: saved, source: source),
    'en_US',
    now: now,
  );

  test('dates are by calendar day and old words show the date', () {
    expect(line(DateTime(2026, 6, 20)), 'vocabulary.savedToday');
    expect(line(DateTime(2026, 6, 19, 23)), 'vocabulary.savedYesterday');
    expect(line(DateTime(2026, 6, 15)), 'vocabulary.savedDaysAgo');
    expect(line(DateTime(2026, 6, 1)), 'vocabulary.savedOn');
  });

  test('an unknown source is left out and nothing known shows nothing', () {
    expect(line(null, 'youtube'), 'YouTube');
    expect(line(now, 'somewhere'), 'vocabulary.savedToday');
    expect(line(null), isNull);
  });
}
