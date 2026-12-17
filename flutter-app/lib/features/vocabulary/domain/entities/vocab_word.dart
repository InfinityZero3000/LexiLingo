import 'word_translation.dart';

class VocabWord {
  final int? id;
  final String? userVocabularyId; // Backend UserVocabulary UUID
  final String word;
  final String definition;
  final bool isLearned;
  final String? pronunciation; // IPA phonetic, e.g. /rɪˈzɪl.jənt/
  final String? audioUrl; // Remote audio URL for TTS playback
  final String? example; // Example sentence
  final String? partOfSpeech; // noun, verb, adjective…
  final List<String>? tags; // Topic tags, e.g. ["business", "travel"]
  final Map<String, dynamic>? translation; // {"vi": "...", "examples": [...]}
  final String? level; // CEFR level
  final DateTime? savedAt;
  final String? source; // where it was saved from, e.g. "youtube"
  final bool isBasic;
  final bool inDeck;
  final bool isDue;

  VocabWord({
    this.id,
    this.userVocabularyId,
    required this.word,
    required this.definition,
    this.isLearned = false,
    this.pronunciation,
    this.audioUrl,
    this.example,
    this.partOfSpeech,
    this.tags,
    this.translation,
    this.level,
    this.savedAt,
    this.source,
    this.isBasic = false,
    this.inDeck = false,
    this.isDue = false,
  });

  /// Preserve personal text and local IDs while filling in server metadata.
  VocabWord withCatalogData(VocabWord? remote) {
    if (remote == null) return this;
    return VocabWord(
      id: id,
      userVocabularyId: remote.userVocabularyId ?? userVocabularyId,
      word: word,
      definition: definition.isEmpty ? remote.definition : definition,
      isLearned: isLearned,
      pronunciation: remote.pronunciation ?? pronunciation,
      audioUrl: remote.audioUrl ?? audioUrl,
      example: example ?? remote.example,
      partOfSpeech: partOfSpeech ?? remote.partOfSpeech,
      tags: tags ?? remote.tags,
      translation: {...?translation, ...?remote.translation},
      level: remote.level ?? level,
      savedAt: remote.savedAt ?? savedAt,
      source: remote.source ?? source,
      isBasic: remote.isBasic,
      inDeck: remote.inDeck,
      isDue: remote.isDue,
    );
  }

  static final _recordingUrl = RegExp(
    r"^https://api\.dictionaryapi\.dev/media/pronunciations/en/[A-Za-z0-9_'%.-]+\.mp3$",
  );

  static final _commonsUrl = RegExp(
    r'^https://upload\.wikimedia\.org/wikipedia/commons/transcoded/[a-f0-9]/[a-f0-9]{2}/([A-Za-z0-9_.-]+\.ogg)/\1\.mp3$',
  );

  String? get recording {
    final url = audioUrl;
    if (url == null ||
        url.length > 500 ||
        (!_recordingUrl.hasMatch(url) && !_commonsUrl.hasMatch(url))) {
      return null;
    }
    return url;
  }

  String? gloss(String localeCode) =>
      localizedGloss(translation, definition, localeCode);

  String? definitionIn(String localeCode) =>
      localizedDefinition(translation, definition, localeCode);
}
