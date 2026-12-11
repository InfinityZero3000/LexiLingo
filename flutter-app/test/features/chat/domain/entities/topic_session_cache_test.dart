import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/chat/domain/entities/story.dart';
import 'package:lexilingo_app/features/chat/domain/entities/topic_session.dart';

void main() {
  final session = TopicSession(
    sessionId: 'session-1',
    story: const StoryListItem(
      storyId: 'story-1',
      title: LocalizedTitle(vi: 'Quán cà phê', en: 'Café'),
      difficultyLevel: DifficultyLevel.A1,
      category: 'daily',
    ),
    rolePersona: const RolePersona(
      name: 'Lexi',
      role: 'Barista',
      personality: 'Friendly',
      speakingStyle: 'Simple',
      background: 'Local café',
    ),
    openingMessage: 'What would you like?',
    createdAt: DateTime.utc(2026, 12, 11),
    vocabularyPreview: const [
      VocabularyItem(
        term: 'café',
        definition: 'A small coffee shop',
        exampleInStory: 'Meet me at the café.',
        partOfSpeech: 'noun',
        phonetic: '/ˈkæfeɪ/',
      ),
      VocabularyItem(term: 'order', definition: 'Ask for food or drink'),
    ],
  );

  test('vocabulary preview survives a JSON cache round trip', () {
    final cache =
        jsonDecode(jsonEncode(session.toCacheJson())) as Map<String, dynamic>;
    expect((cache['vocabulary_preview'] as List).first, {
      'term': 'café',
      'definition': 'A small coffee shop',
      'example_in_story': 'Meet me at the café.',
      'part_of_speech': 'noun',
      'phonetic': '/ˈkæfeɪ/',
    });
    final restored = TopicSession.fromCacheJson(cache);
    expect(restored.sessionId, session.sessionId);
    expect(restored.createdAt, session.createdAt);
    expect(restored.vocabularyPreview, hasLength(2));
    final item = restored.vocabularyPreview.first;
    expect(item.term, 'café');
    expect(item.definition, 'A small coffee shop');
    expect(item.exampleInStory, 'Meet me at the café.');
    expect(item.partOfSpeech, 'noun');
    expect(item.phonetic, '/ˈkæfeɪ/');
    expect(restored.vocabularyPreview.last.phonetic, isNull);
    expect(restored.vocabularyPreview.last.exampleInStory, isEmpty);
    expect(restored.vocabularyPreview.last.partOfSpeech, isEmpty);
  });

  test('old cache without vocabulary preview loads an empty list', () {
    final cache = session.toCacheJson()..remove('vocabulary_preview');
    expect(TopicSession.fromCacheJson(cache).vocabularyPreview, isEmpty);
  });

  test('empty vocabulary preview survives a cache round trip', () {
    final cache = session.toCacheJson()..['vocabulary_preview'] = [];
    final restored = TopicSession.fromCacheJson(cache);
    expect(restored.vocabularyPreview, isEmpty);
    expect(restored.toCacheJson()['vocabulary_preview'], isEmpty);
  });
}
