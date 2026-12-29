import 'dart:convert';
import 'dart:async';
import 'package:flutter/foundation.dart' show mergeSort;
import 'package:lexilingo_app/core/l10n/ui_text.dart';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/http_status.dart';
import 'package:lexilingo_app/core/services/quick_save_vocabulary_service.dart';
import 'package:lexilingo_app/core/state/reset_epoch.dart';
import 'package:lexilingo_app/core/usecase/usecase.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocab_word.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/word_translation.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/add_word_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/get_words_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/remove_word_usecase.dart';
import 'package:lexilingo_app/core/utils/hex_color.dart';

/// Result from the free Dictionary API lookup.
class DictionaryLookupResult {
  final String word;
  final String? pronunciation; // IPA
  final String? audioUrl;
  final String? definition;
  final String? example;
  final String? partOfSpeech;
  final bool found;

  const DictionaryLookupResult({
    required this.word,
    this.pronunciation,
    this.audioUrl,
    this.definition,
    this.example,
    this.partOfSpeech,
    required this.found,
  });
}

/// `alreadyInDeck`: the server found the word in that deck and added nothing.
enum DeckAddResult { added, alreadyInDeck, failed }

class VocabProvider extends ChangeNotifier with ResetEpoch {
  static const int _backendCollectionPageSize = 100;

  final GetWordsUseCase getWordsUseCase;
  final AddWordUseCase addWordUseCase;
  final RemoveWordUseCase? removeWordUseCase;
  final ApiClient? _apiClient;
  final QuickSaveVocabularyService? _quickSaveService;
  StreamSubscription<QuickSaveVocabularyResult>? _savedWordsSubscription;
  List<VocabWord> _words = const [];
  List<String>? _tags;
  List<VocabWord>? _filtered;

  // Retain only the current result, never a history of searches.
  void _replaceWords(List<VocabWord> words) {
    _words = List.unmodifiable(words);
    _tags = null;
    _filtered = null;
  }

  List<VocabWord> _localWords = [];
  String? _revision;
  String? _collectionRevision;
  DateTime? _collectionCheckedAt;
  String? get revision => _revision;
  bool _checkingRevision = false;
  int _loadId = 0;
  // Collection status is authoritative even for a word merged with a local
  // note. A self-rating or a missing status cannot establish mastery.
  Map<String, bool> _mastery = {};
  bool? confirmedMastery(String id) => _mastery[id];
  UiText? _errorMessage;
  bool _isLoading = false;
  String? _selectedTag;

  // Dictionary lookup state
  DictionaryLookupResult? _lookupResult;
  bool _isLookingUp = false;

  VocabProvider({
    required this.getWordsUseCase,
    required this.addWordUseCase,
    this.removeWordUseCase,
    ApiClient? apiClient,
    QuickSaveVocabularyService? quickSaveService,
  }) : _apiClient = apiClient,
       _quickSaveService = quickSaveService {
    _savedWordsSubscription = _quickSaveService?.savedWords.listen((_) {
      if (_deckBatches > 0) {
        _wordsDirty = true;
      } else {
        unawaited(loadWords());
      }
    });
  }

  List<VocabWord> get words => _words;
  String? get errorMessage => _errorMessage?.resolve();
  bool get isLoading => _isLoading;
  String? get selectedTag => _selectedTag;

  List<String> get availableTags => _tags ??= _collectTags();

  List<String> _collectTags() {
    final tags = <String>{};
    for (final w in _words) {
      if (w.tags != null) tags.addAll(w.tags!);
    }
    final sorted = tags.toList()..sort();
    return List.unmodifiable(sorted);
  }

  static const dueFilter = '_due';
  static const noDeckFilter = '_nodeck';

  List<VocabWord> get filteredWords {
    final query = _query.toLowerCase();
    if (_selectedTag == null && query.isEmpty) return _words;
    return _filtered ??= List<VocabWord>.unmodifiable(
      _words.where((w) {
        final matchesFilter = switch (_selectedTag) {
          null => true,
          dueFilter => w.isDue,
          noDeckFilter => w.userVocabularyId != null && !w.inDeck,
          final tag => w.tags?.contains(tag) == true,
        };
        return matchesFilter &&
            (query.isEmpty ||
                [
                  w.word,
                  w.definition,
                  ...?w.translation?.values.whereType<String>(),
                  // Localized definitions sit one level down.
                  if (w.translation?['definitions'] case final Map definitions)
                    ...definitions.values.whereType<String>(),
                ].any((text) => text.toLowerCase().contains(query)));
      }),
    );
  }

  String _query = '';

  String get searchQuery => _query;

  void setSearch(String query) {
    final next = query.trim();
    if (_query == next) return;
    _query = next;
    _filtered = null;
    notifyListeners();
  }

  void setTagFilter(String? tag) {
    if (_selectedTag == tag) return;
    _selectedTag = tag;
    _filtered = null;
    notifyListeners();
  }

  DictionaryLookupResult? get lookupResult => _lookupResult;
  bool get isLookingUp => _isLookingUp;

  /// Check only while the library is visible. Keep the previous snapshot on
  /// network failure and retry that revision on the next foreground tick.
  Future<void> checkRevision() async {
    if (_checkingRevision || _isLoading || _apiClient == null) return;
    final epoch = resetEpoch;
    final loadId = _loadId;
    _checkingRevision = true;
    try {
      final response = await _apiClient.get('/vocabulary/items/revision');
      final next = response['revision'];
      if (next is! String || next.isEmpty) return;
      // Syncing a saved word can change membership without changing the catalog.
      final last = _collectionCheckedAt;
      if (next == _collectionRevision &&
          last != null &&
          DateTime.now().difference(last) < const Duration(minutes: 2)) {
        return;
      }
      if (isStale(epoch) || loadId != _loadId) return;
      if (_revision != next) {
        _revision = next;
        notifyListeners();
      }
      final backendWords = await _fetchBackendCollection(
        () => !isStale(epoch) && loadId == _loadId,
      );
      if (isStale(epoch) || loadId != _loadId) return;
      _replaceWords(_mergeCollection(backendWords));
      _collectionRevision = next;
      _collectionCheckedAt = DateTime.now();
      notifyListeners();
    } catch (_) {
      // Offline, signed out, or an older server without revision support.
    } finally {
      _checkingRevision = false;
    }
  }

  List<VocabWord> _mergeCollection(List<VocabWord> backend) {
    // Build only the indices this load needs. Use positions so a match
    // consumed via one index disappears from the other without shifting rows.
    final remaining = List<VocabWord?>.of(backend, growable: false);
    Map<String, List<int>> indexBy(String? Function(VocabWord) keyOf) {
      final index = <String, List<int>>{};
      for (var i = 0; i < backend.length; i++) {
        final key = keyOf(backend[i]);
        if (key != null) (index[key] ??= []).add(i);
      }
      return index;
    }

    late final byId = indexBy((w) => w.userVocabularyId);
    late final byWord = indexBy((w) => w.word.toLowerCase());

    VocabWord? takeUnique(VocabWord local) {
      final id = local.userVocabularyId;
      final candidates = id != null
          ? byId[id]
          : byWord[local.word.toLowerCase()];
      if (candidates == null) return null;
      final part = local.partOfSpeech?.toLowerCase();
      int? match;
      for (final i in candidates) {
        final remote = remaining[i];
        if (remote == null) continue;
        if (id == null &&
            part != null &&
            part.isNotEmpty &&
            remote.partOfSpeech != null &&
            part != remote.partOfSpeech!.toLowerCase()) {
          continue;
        }
        // Ambiguity leaves every candidate available to later notes.
        if (match != null) return null;
        match = i;
      }
      if (match == null) return null;
      final word = remaining[match];
      remaining[match] = null;
      return word;
    }

    final merged = [
      for (final local in _localWords) local.withCatalogData(takeUnique(local)),
    ];
    // Words the server does not have yet stay on top; the rest newest first.
    // mergeSort is stable: words with no date keep the server's order.
    final saved = [
      ...merged.where((w) => w.savedAt != null),
      ...remaining.whereType<VocabWord>(),
    ];
    final undated = DateTime(0);
    mergeSort(
      saved,
      compare: (VocabWord a, VocabWord b) =>
          (b.savedAt ?? undated).compareTo(a.savedAt ?? undated),
    );
    return [...merged.where((w) => w.savedAt == null), ...saved];
  }

  Future<void> loadWords() async {
    final loadId = ++_loadId;
    final epoch = resetEpoch;
    _isLoading = true;
    notifyListeners();

    final result = await getWordsUseCase(NoParams());
    if (isStale(epoch) || loadId != _loadId) return;
    result.fold(
      (failure) {
        _errorMessage = (_getFailureMessage(failure));
        _replaceWords(const []);
      },
      (words) {
        _replaceWords(words);
        _errorMessage = null;
      },
    );

    _localWords = _words;

    // Merge with backend collection (words saved from book reader, YouTube, news).
    if (_apiClient != null) {
      try {
        final backendWords = await _fetchBackendCollection(
          () => !isStale(epoch) && loadId == _loadId,
        );
        if (isStale(epoch) || loadId != _loadId) return;
        _replaceWords(_mergeCollection(backendWords));
      } catch (_) {
        if (isStale(epoch) || loadId != _loadId) return;
        _collectionRevision = null;
        // Backend unavailable — local words still shown.
      }
    }

    if (isStale(epoch) || loadId != _loadId) return;
    _isLoading = false;
    notifyListeners();
  }

  void reset() {
    bumpResetEpoch();
    _deckBatches = 0;
    _wordsDirty = _decksDirty = false;
    _mastery.clear();
    _localWords = [];
    _revision = null;
    _collectionRevision = null;
    _replaceWords(const []);
    _decks = [];
    _errorMessage = null;
    _isLoading = false;
    _selectedTag = null;
    _query = '';
    _lookupResult = null;
    _isLookingUp = false;
    notifyListeners();
  }

  @override
  void dispose() {
    bumpResetEpoch();
    _savedWordsSubscription?.cancel();
    super.dispose();
  }

  Future<List<VocabWord>> _fetchBackendCollection(
    bool Function() current,
  ) async {
    final items = <dynamic>[];
    while (current()) {
      final offset = items.length;
      final Map<String, dynamic> response;
      try {
        response = await _apiClient!.get(
          '/vocabulary/collection?limit=$_backendCollectionPageSize'
          '${offset == 0 ? "" : "&offset=$offset"}',
        );
      } catch (_) {
        if (items.isEmpty) rethrow;
        break; // Keep the newest words if a later page is unavailable.
      }
      final page = response['items'] as List<dynamic>? ?? [];
      if (page.isEmpty || (response['offset'] ?? offset) != offset) break;
      items.addAll(page);
      final total = response['total'] as int?;
      if (total == null ||
          items.length >= total ||
          response['has_more'] == false) {
        break;
      }
    }
    final mastery = <String, bool>{};
    final words = items
        .map((item) {
          final vocab = item['vocabulary'] as Map<String, dynamic>?;
          if (vocab == null) return null;
          final word = vocab['word'] as String? ?? '';
          if (word.isEmpty) return null;
          final translation = vocab['translation'] as Map<String, dynamic>?;
          final rawTags = vocab['tags'];
          final id = item['id'];
          final status = item['status'];
          if (id is String &&
              id.isNotEmpty &&
              (status == 'learning' ||
                  status == 'reviewing' ||
                  status == 'mastered')) {
            mastery[id] = status == 'mastered';
          }
          final tags = rawTags is List
              ? rawTags.whereType<String>().toList()
              : null;
          return VocabWord(
            userVocabularyId: item['id'] as String?,
            word: word,
            definition: _cleanDefinition(vocab['definition'] as String? ?? ''),
            pronunciation: vocab['pronunciation'] as String?,
            audioUrl: vocab['audio_url'] as String?,
            partOfSpeech: vocab['part_of_speech'] as String?,
            isLearned: (item['status'] as String?) == 'mastered',
            example: translationExamples(translation).firstOrNull,
            tags: tags,
            translation: translation,
            level: vocab['difficulty_level'] as String?,
            savedAt: DateTime.tryParse(
              item['added_at'] as String? ?? '',
            )?.toLocal(),
            source: item['source_type'] as String?,
            isBasic: vocab['is_basic'] == true,
            inDeck: item['in_deck'] == true,
            // A function word is never scheduled, whatever its date says.
            isDue: item['is_due'] == true && vocab['is_basic'] != true,
          );
        })
        .whereType<VocabWord>()
        .toList();
    if (current()) _mastery = mastery;
    return words;
  }

  /// Strips auto-generated seeded/placeholder definitions that were inserted
  /// by data-import scripts and should not be surfaced to the user.
  static String _cleanDefinition(String raw) {
    const seededPrefixes = ['Seeded from crawled', '#N/A'];
    for (final prefix in seededPrefixes) {
      if (raw.startsWith(prefix)) return '';
    }
    return raw;
  }

  /// Look up a word in the free Dictionary API.
  /// Fills [lookupResult] with pronunciation, definition, example, partOfSpeech.
  Future<DictionaryLookupResult> lookupWord(String word) async {
    _isLookingUp = true;
    _lookupResult = null;
    notifyListeners();

    final trimmed = word.trim().toLowerCase();
    DictionaryLookupResult result;
    try {
      final uri = Uri.parse(
        'https://api.dictionaryapi.dev/api/v2/entries/en/${Uri.encodeComponent(trimmed)}',
      );
      final response = await http.get(uri).timeout(const Duration(seconds: 8));
      if (response.statusCode == 200) {
        final List<dynamic> data = jsonDecode(response.body) as List<dynamic>;
        final entry = data[0] as Map<String, dynamic>;

        // Phonetics
        String? ipa;
        String? audio;
        final phonetics = entry['phonetics'] as List<dynamic>? ?? [];
        for (final p in phonetics) {
          final pm = p as Map<String, dynamic>;
          final text = pm['text'] as String?;
          ipa ??= text;
          final a = pm['audio'] as String?;
          if (a == null || a.isEmpty) continue;
          audio ??= a;
          // The IPA shown must be the accent heard (UK and US are separate rows).
          if (text != null && text.isNotEmpty) {
            ipa = text;
            audio = a;
            break;
          }
        }

        // Meanings
        String? definition;
        String? example;
        String? pos;
        final meanings = entry['meanings'] as List<dynamic>? ?? [];
        if (meanings.isNotEmpty) {
          final meaning = meanings[0] as Map<String, dynamic>;
          pos = meaning['partOfSpeech'] as String?;
          final defs = meaning['definitions'] as List<dynamic>? ?? [];
          if (defs.isNotEmpty) {
            final def = defs[0] as Map<String, dynamic>;
            definition = def['definition'] as String?;
            example = def['example'] as String?;
          }
        }

        result = DictionaryLookupResult(
          word: word,
          pronunciation: ipa,
          audioUrl: audio,
          definition: definition,
          example: example,
          partOfSpeech: pos,
          found: true,
        );
      } else {
        result = DictionaryLookupResult(word: word, found: false);
      }
    } catch (_) {
      result = DictionaryLookupResult(word: word, found: false);
    }

    _lookupResult = result;
    _isLookingUp = false;
    notifyListeners();
    return result;
  }

  void clearLookup() {
    _lookupResult = null;
    notifyListeners();
  }

  Future<bool> addWord(
    String word,
    String definition, {
    String? pronunciation,
    String? audioUrl,
    String? example,
    String? partOfSpeech,
  }) async {
    final result = await addWordUseCase(
      AddWordParams(
        word: word,
        definition: definition,
        pronunciation: pronunciation,
        audioUrl: audioUrl,
        example: example,
        partOfSpeech: partOfSpeech,
      ),
    );
    bool success = false;
    result.fold(
      (failure) {
        _errorMessage = (_getFailureMessage(failure));
      },
      (_) {
        _errorMessage = null;
        success = true;
      },
    );
    await loadWords();
    return success;
  }

  UiText _getFailureMessage(Failure failure) {
    if (failure is ServerFailure) {
      return UiText.failure(failure);
    } else if (failure is NetworkFailure) {
      return UiText.key('errors.networkRetry');
    } else if (failure is CacheFailure) {
      return UiText.key('errors.localStorage');
    } else {
      return UiText.key('errors.genericRetry');
    }
  }

  // ===== Vocabulary Decks =====
  List<VocabularyDeck> _decks = [];
  List<VocabularyDeck> get decks => _decks;

  Future<void> loadDecks() async {
    if (_apiClient == null) return;
    final epoch = resetEpoch;
    _isLoading = true;
    notifyListeners();

    try {
      final response = await _apiClient.get('/vocabulary/decks');
      if (isStale(epoch)) return;
      final items = response['data'] ?? response;
      if (items is List) {
        _decks = items
            .map((d) => VocabularyDeck.fromJson(d as Map<String, dynamic>))
            .toList();
      } else {
        _decks = [];
      }
      _errorMessage = null;
    } catch (e) {
      if (isStale(epoch)) return;
      _errorMessage = UiText.key('errors.loadFailed');
      debugPrint('Failed to load decks: $e');
    } finally {
      if (!isStale(epoch)) {
        _isLoading = false;
        notifyListeners();
      }
    }
  }

  Future<bool> createDeck(
    String name,
    String? description,
    String color,
  ) async => (await createDeckRecord(name, description, color)) != null;

  Future<VocabularyDeck?> createDeckRecord(
    String name,
    String? description,
    String color,
  ) async {
    if (_apiClient == null) return null;
    _isLoading = true;
    notifyListeners();

    try {
      final descParam = description != null
          ? '&description=${Uri.encodeComponent(description)}'
          : '';
      final colorParam = '&color=${Uri.encodeComponent(color)}';
      final response = await _apiClient.post(
        '/vocabulary/decks?name=${Uri.encodeComponent(name)}'
        '$descParam$colorParam',
      );
      final data = response['data'] ?? response;
      _errorMessage = null;
      await loadDecks();
      return VocabularyDeck.fromJson(data as Map<String, dynamic>);
    } catch (e) {
      _errorMessage = UiText.key('vocabulary.createDeckFailed');
      debugPrint('Failed to create deck: $e');
      return null;
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }

  int _deckBatches = 0;
  bool _wordsDirty = false;
  bool _decksDirty = false;

  /// A quick save also emits a savedWords event before the deck writes.
  /// Refresh once after the last write, even if some destinations failed.
  Future<T> batchDeckUpdates<T>(Future<T> Function() write) async {
    final epoch = resetEpoch;
    _deckBatches++;
    try {
      return await write();
    } finally {
      if (!isStale(epoch) && --_deckBatches == 0) {
        final decks = _decksDirty;
        final words = _wordsDirty;
        _decksDirty = _wordsDirty = false;
        if (decks) await loadDecks();
        if (words && !isStale(epoch)) unawaited(loadWords());
      }
    }
  }

  Future<DeckAddResult> addWordToDeck(
    String deckId,
    String userVocabularyId,
  ) async {
    if (_apiClient == null) return DeckAddResult.failed;
    final epoch = resetEpoch;
    try {
      final response = await _apiClient.post(
        '/vocabulary/decks/$deckId/items',
        body: {'user_vocabulary_id': userVocabularyId},
      );
      if (isStale(epoch)) return DeckAddResult.failed;
      if (response['already_in_deck'] == true) {
        return DeckAddResult.alreadyInDeck;
      }
      if (_deckBatches > 0) {
        _decksDirty = _wordsDirty = true;
      } else {
        await loadDecks();
        if (!isStale(epoch)) unawaited(loadWords());
      }
      return DeckAddResult.added;
    } catch (e) {
      if (isStale(epoch)) return DeckAddResult.failed;
      _errorMessage = UiText.key('vocabulary.addToDeckFailed');
      debugPrint('Failed to add word to deck: $e');
      return DeckAddResult.failed;
    }
  }

  /// Deletes a saved word everywhere: the server's card with its review
  /// schedule, then this device's copy. Earned XP stays.
  Future<bool> removeWord(VocabWord word) async {
    final id = word.userVocabularyId;
    if (_apiClient == null || id == null) return false;
    final epoch = resetEpoch;
    try {
      await _apiClient.delete('/vocabulary/collection/$id');
    } catch (e) {
      // Already deleted on another device: finish here too.
      if (httpStatusOf(e) != 404) {
        debugPrint('Failed to delete saved word: $e');
        return false;
      }
    }
    if (isStale(epoch)) return false;
    await removeWordUseCase?.call(word);
    if (isStale(epoch)) return true;
    _replaceWords([
      for (final w in _words)
        if (w.userVocabularyId != id) w,
    ]);
    notifyListeners();
    unawaited(loadDecks().then((_) => isStale(epoch) ? null : loadWords()));
    return true;
  }

  Future<bool> removeWordFromDeck(
    String deckId,
    String userVocabularyId,
  ) async {
    if (_apiClient == null) return false;
    try {
      await _apiClient.delete(
        '/vocabulary/decks/$deckId/items/$userVocabularyId',
      );
      await loadDecks();
      unawaited(loadWords());
      return true;
    } catch (e) {
      _errorMessage = UiText.key('vocabulary.removeFromDeckFailed');
      debugPrint('Failed to remove word from deck: $e');
      return false;
    }
  }

  Future<bool> deleteDeck(String deckId) async {
    if (_apiClient == null) return false;
    _isLoading = true;
    notifyListeners();
    try {
      await _apiClient.delete('/vocabulary/decks/$deckId');
      await loadDecks();
      unawaited(loadWords());
      return true;
    } catch (e) {
      _errorMessage = UiText.key('vocabulary.deleteDeckFailed');
      debugPrint('Failed to delete deck: $e');
      return false;
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }
}

Color deckColorFromHex(String hex) =>
    colorFromHex(hex) ?? const Color(0xFF2196F3);

// Hue-shifted second stop so every collection gets its own gradient background.
LinearGradient deckGradient(Color c) {
  final hsl = HSLColor.fromColor(c);
  return LinearGradient(
    begin: Alignment.topLeft,
    end: Alignment.bottomRight,
    colors: [c, hsl.withHue((hsl.hue + 35) % 360).toColor()],
  );
}

class VocabularyDeck {
  final String id;
  final String name;
  final String? description;
  final String color;
  final bool isPublic;
  final int itemCount;

  const VocabularyDeck({
    required this.id,
    required this.name,
    this.description,
    required this.color,
    this.isPublic = false,
    this.itemCount = 0,
  });

  factory VocabularyDeck.fromJson(Map<String, dynamic> json) {
    return VocabularyDeck(
      id: json['id'] as String,
      name: json['name'] as String,
      description: json['description'] as String?,
      color: json['color'] as String? ?? "#2196F3",
      isPublic: json['is_public'] as bool? ?? false,
      itemCount: json['item_count'] as int? ?? 0,
    );
  }
}
