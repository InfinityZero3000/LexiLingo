import 'dart:async';

import 'package:lexilingo_app/core/network/api_client.dart';

/// Result payload from quick-save vocabulary endpoint.
class QuickSaveVocabularyResult {
  final String normalizedWord;
  final bool createdNewItem;
  final bool alreadyInCollection;
  final String? vocabularyId;
  final String? userVocabularyId;
  final bool reviewScheduled;
  final bool inReviewQueue;

  const QuickSaveVocabularyResult({
    required this.normalizedWord,
    required this.createdNewItem,
    required this.alreadyInCollection,
    required this.vocabularyId,
    this.userVocabularyId,
    this.reviewScheduled = false,
    this.inReviewQueue = false,
  });

  factory QuickSaveVocabularyResult.fromJson(Map<String, dynamic> json) {
    final vocabulary = json['vocabulary'] as Map<String, dynamic>?;
    final userVocabulary = json['user_vocabulary'] as Map<String, dynamic>?;
    return QuickSaveVocabularyResult(
      normalizedWord: json['normalized_word'] as String? ?? '',
      createdNewItem: json['created_new_item'] as bool? ?? false,
      alreadyInCollection: json['already_in_collection'] as bool? ?? false,
      vocabularyId: vocabulary?['id'] as String?,
      userVocabularyId: userVocabulary?['id'] as String?,
      reviewScheduled: json['review_scheduled'] as bool? ?? false,
      inReviewQueue: json['in_review_queue'] == true,
    );
  }
}

/// Service used by multiple screens to quick-save selected words.
class QuickSaveVocabularyService {
  final ApiClient apiClient;
  final StreamController<QuickSaveVocabularyResult> _savedWordsController =
      StreamController<QuickSaveVocabularyResult>.broadcast();

  QuickSaveVocabularyService({required this.apiClient});

  Stream<QuickSaveVocabularyResult> get savedWords =>
      _savedWordsController.stream;

  Future<QuickSaveVocabularyResult> quickSaveWord({
    required String word,
    required String sourceType,
    String? sourceReference,
    String? contextSentence,
    String? definition,
    String? translation,
    String? partOfSpeech,
    String? difficultyLevel,
    bool reviewNow = false,
  }) async {
    // Match QuickSaveVocabularyRequest limits without splitting surrogate pairs.
    final sentence = contextSentence?.trim() ?? '';
    final reference = sourceReference?.trim() ?? '';
    final response = await apiClient.post(
      '/vocabulary/collection/quick-save',
      body: {
        'word': word,
        'source_type': sourceType,
        if (reviewNow) 'review_now': true,
        if (reference.isNotEmpty)
          'source_reference': String.fromCharCodes(reference.runes.take(255)),
        if (sentence.isNotEmpty)
          'context_sentence': _contextSnippet(sentence, word),
        if (definition != null && definition.isNotEmpty)
          'definition': definition,
        if (translation != null && translation.isNotEmpty)
          'translation': translation,
        if (partOfSpeech != null && partOfSpeech.isNotEmpty)
          'part_of_speech': partOfSpeech,
        if (difficultyLevel != null && difficultyLevel.isNotEmpty)
          'difficulty_level': difficultyLevel,
      },
    );

    final result = QuickSaveVocabularyResult.fromJson(response);
    _savedWordsController.add(result);
    return result;
  }

  // The server stores at most 240 characters. Keep the selected word in view
  // even when it occurs near the end of a long message or article.
  static String _contextSnippet(String sentence, String word) {
    const limit = 240;
    if (sentence.length <= limit) return sentence;
    final index = sentence
        .replaceAll('’', "'")
        .replaceAll(RegExp('[‐‑]'), '-')
        .indexOf(RegExp(RegExp.escape(word), caseSensitive: false));
    if (index < 0) return String.fromCharCodes(sentence.runes.take(limit));
    final before = sentence.substring(0, index).runes.toList();
    final after = sentence.substring(index).runes.take(limit).toList();
    final lead = ((limit - word.length) ~/ 2).clamp(0, limit);
    final start =
        (before.length -
                (after.length < limit - lead ? limit - after.length : lead))
            .clamp(0, before.length);
    return String.fromCharCodes([...before.skip(start), ...after].take(limit));
  }

  void dispose() {
    _savedWordsController.close();
  }
}
