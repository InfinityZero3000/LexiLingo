import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocab_word.dart';

void main() {
  test('merges trusted pronunciation and gloss without losing notes', () {
    const path = '/media/pronunciations/en/apple-uk.mp3';
    final local = VocabWord(id: 7, word: 'Apple', definition: 'my note');
    final word = local.withCatalogData(
      VocabWord(
        word: 'apple',
        definition: 'a fruit',
        audioUrl: 'https://api.dictionaryapi.dev$path',
        translation: {'vi': 'táo'},
      ),
    );
    expect(word.id, 7);
    expect(word.definition, 'my note');
    expect(word.recording, 'https://api.dictionaryapi.dev$path');
    expect(word.gloss('vi'), 'táo');
    final untrusted = VocabWord(
      word: 'apple',
      definition: 'a fruit',
      audioUrl: 'https://api.dictionaryapi.dev.invalid$path',
    );
    expect(untrusted.recording, isNull);
    const commons =
        'https://upload.wikimedia.org/wikipedia/commons/'
        'transcoded/b/bd/En-us-water.ogg/En-us-water.ogg.mp3';
    final water = VocabWord(word: 'water', definition: '', audioUrl: commons);
    expect(water.recording, commons);
  });

  final translation = {
    'vi': 'đại diện',
    'en': 'a person who represents a group',
    'definitions': {'vi': 'một người đại diện cho một nhóm'},
    'examples': ['She is our representative.'],
  };

  test('keeps the learner-language gloss and definition', () {
    final word = VocabWord(
      word: 'representative',
      definition: 'a person who represents a group',
      translation: translation,
    );

    expect(word.gloss('vi'), 'đại diện');
    expect(word.definitionIn('vi'), 'một người đại diện cho một nhóm');
  });

  test('does not show the English definition again as a translation', () {
    final word = VocabWord(
      word: 'representative',
      definition: 'a person who represents a group',
      translation: translation,
    );

    expect(word.gloss('de'), isNull);
  });

  test('a word saved without a translation has none to show', () {
    final word = VocabWord(word: 'x', definition: 'y');

    expect(word.gloss('vi'), isNull);
    expect(word.definitionIn('vi'), isNull);
  });
}
