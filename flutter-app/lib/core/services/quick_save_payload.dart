import 'package:lexilingo_app/core/network/http_status.dart';

const quickSavePath = '/vocabulary/collection/quick-save';

/// What the server stores of a context sentence.
const quickSaveContextLimit = 240;

/// The quick-save body for a word the learner added and this device kept until
/// it could be sent: the web's pending list and the mobile queue alike.
Map<String, dynamic> quickSaveBody(Map<String, dynamic> word) {
  final example = '${word['context_sentence'] ?? word['example'] ?? ''}'.trim();
  return {
    'word': word['word'],
    'source_type': word['source_type'] ?? 'manual',
    if (word['definition'] != null) 'definition': word['definition'],
    if (word['partOfSpeech'] != null) 'part_of_speech': word['partOfSpeech'],
    if (example.isNotEmpty)
      'context_sentence': String.fromCharCodes(
        example.runes.take(quickSaveContextLimit),
      ),
  };
}

/// What the server will never accept for a word: an empty or too long word or
/// definition, or a word it already has. Keeping it would block every word
/// behind it, so it is dropped.
bool isPermanentQuickSaveRefusal(Object error) =>
    const {400, 409, 422}.contains(httpStatusOf(error));
