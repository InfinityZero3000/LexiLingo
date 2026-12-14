import 'dart:math';

import '../entities/youtube_entities.dart';

/// Only these shared queries go over the wire. Interests, words and course
/// titles stay on-device, so users can share cached search results.
class VideoDiscovery {
  static const _levels = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2'];
  static const _topics = {
    'conversation':
        'travel airport hotel restaurant shopping daily speaking conversation dialogue',
    'pronunciation': 'pronunciation accent sounds phonetics speak shadowing',
    'grammar': 'grammar tenses tense prepositions verbs conditional passive',
    'business': 'interview business office work job meeting presentation',
    'listening': 'listening podcast story stories news comprehension',
    'vocabulary': 'vocabulary idioms phrases expressions phrasal words',
  };
  static final _tokens = RegExp(r'[a-z]{3,}');
  static const _ignore = {
    'the',
    'you',
    'your',
    'english',
    'learn',
    'how',
    'for',
    'and',
    'with',
    'from',
    'are',
    'this',
    'that',
    'lesson',
    'video',
    'learning',
    'can',
    'what',
    'why',
    'will',
    'all',
    'more',
    'every',
    'have',
    'not',
    'these',
    'use',
  };
  static Set<String> _terms(String value) => _tokens
      .allMatches(value.toLowerCase())
      .map((m) => m[0]!)
      .where((t) => !_ignore.contains(t))
      .toSet();

  final Random random;
  final int _level;
  final _interest = <String, double>{};
  final _channels = <String, double>{};
  final _study = <String>{};
  final _seen = <String>{};

  VideoDiscovery({
    required this.random,
    required String level,
    required Iterable<String> studyTerms,
    required List<YouTubeVideo> history,
    required List<SavedVideo> saved,
    required Map<String, double> completion,
  }) : _level = _levels.indexOf(level.toUpperCase()) {
    for (final text in studyTerms) {
      _study.addAll(_terms(text));
    }
    void record(String title, String channel, double weight) {
      for (final term in _terms(title)) {
        _interest[term] = (_interest[term] ?? 0) + weight;
      }
      if (channel.isNotEmpty) {
        _channels[channel] = (_channels[channel] ?? 0) + weight;
      }
    }

    for (final (i, v) in history.indexed) {
      _seen.add(v.videoId);
      final fraction = completion[v.videoId] ?? .3;
      record(v.title, v.channelTitle, (.3 + 1.7 * fraction) / (1 + i * .15));
    }
    for (final v in saved.take(20)) {
      record(v.title, v.channelTitle, 1.4);
    }
  }

  String get levelQuery => _level < 0
      ? 'Learn English'
      : 'English ${const ['beginner A1 A2', 'intermediate B1 B2', 'advanced C1 C2'][_level ~/ 2]} lessons';

  String topicQuery() {
    // Keep cold-start queries stable through the day. Refresh changes
    // the picks locally without cycling through all the upstream searches.
    final daily = Random(
      DateTime.now().millisecondsSinceEpoch ~/ Duration.millisecondsPerDay,
    );
    final scores = <String, double>{};
    for (final entry in _topics.entries) {
      var score = daily.nextDouble() * .25;
      for (final term in entry.value.split(' ')) {
        score += (_interest[term] ?? 0) + (_study.contains(term) ? .45 : 0);
      }
      scores[entry.key] = score;
    }
    final best = scores.keys.reduce((a, b) => scores[a]! > scores[b]! ? a : b);
    return 'English $best practice';
  }

  static final _grade = RegExp(
    r'\b([abc][12]|beginner|intermediate|advanced)\b',
    caseSensitive: false,
  );
  double _fit(YouTubeVideo v, bool fromLevel) {
    if (_level < 0) return 0;
    final label = v.cefrLevel.isEmpty
        ? _grade.firstMatch(v.title)?.group(0)
        : v.cefrLevel;
    if (label == null) return fromLevel ? .7 : .35;
    final band = [
      'beginner',
      'intermediate',
      'advanced',
    ].indexOf(label.toLowerCase());
    if (band >= 0) return band == _level ~/ 2 ? .9 : .1;
    final grade = _levels.indexOf(label.toUpperCase());
    return grade < 0 ? .35 : max(0.0, 1 - (grade - _level).abs() * .4);
  }

  List<YouTubeVideo> rank({
    required List<YouTubeVideo> general,
    required List<YouTubeVideo> topic,
    required List<YouTubeVideo> popular,
    required List<YouTubeVideo> previous,
  }) {
    final candidates = <String, YouTubeVideo>{};
    for (final v in [...general, ...topic, ...popular]) {
      if (v.videoId.trim().isEmpty ||
          v.title.trim().isEmpty ||
          _seen.contains(v.videoId)) {
        continue;
      }
      candidates[v.videoId] = v;
    }
    final levelIds = general.map((v) => v.videoId).toSet();
    final regular = {...levelIds, for (final v in topic) v.videoId};
    final popularIds = popular.map((v) => v.videoId).toSet();
    final last = previous.map((v) => v.videoId).toSet();
    final lastHero = previous.take(4).map((v) => v.videoId).toSet();
    final now = DateTime.now();
    final scores = <String, double>{};
    final studyIds = <String>{};
    final newChannels = <String>{};
    for (final v in candidates.values) {
      final id = v.videoId;
      final terms = _terms(v.title);
      final interest = terms.fold<double>(
        0,
        (sum, t) => sum + (_interest[t] ?? 0),
      );
      final channel = _channels[v.channelTitle] ?? 0;
      if (channel == 0) newChannels.add(id);
      final matches = {
        ...terms,
        ..._terms(v.description),
      }.intersection(_study).length;
      if (matches > 0) studyIds.add(id);
      final date = DateTime.tryParse(v.publishedAt);
      final age = date == null ? null : now.difference(date).inDays;
      final freshness = age == null ? 0.0 : 5 / (1 + max(0, age) / 365);
      scores[id] =
          25 * min(1.0, interest / 3) +
          10 * min(1.0, channel / 3) +
          25 * _fit(v, levelIds.contains(id)) +
          15 * min(1.0, matches / 2) +
          freshness +
          10 * random.nextDouble() -
          (last.contains(id) ? 12 : 0) -
          (lastHero.contains(id) ? 18 : 0);
    }
    final order = candidates.keys.toList()
      ..sort((a, b) => scores[b]!.compareTo(scores[a]!));
    final result = <YouTubeVideo>[];
    final counts = <String, int>{};
    String channel(YouTubeVideo v) =>
        v.channelId.isNotEmpty ? v.channelId : v.channelTitle;
    // Interleave up to 8 personal, 5 level, 3 study, 3 discovery and 1
    // popular pick. Backfill missing groups from the best eligible videos.
    final slots = <Set<String>?>[
      null,
      levelIds,
      studyIds,
      newChannels,
      null,
      levelIds,
      null,
      popularIds,
      studyIds,
      null,
      levelIds,
      newChannels,
      null,
      levelIds,
      null,
      studyIds,
      null,
      newChannels,
      levelIds,
      null,
    ];
    for (final slot in slots) {
      final eligible = order.where((id) {
        final key = channel(candidates[id]!);
        return key.isEmpty || (counts[key] ?? 0) < 3;
      }).toList();
      if (eligible.isEmpty) break;
      if (result.isEmpty && previous.isNotEmpty && eligible.length > 1) {
        eligible.remove(previous.first.videoId);
      }
      final standard = eligible.where(regular.contains).toList();
      final pool = slot == popularIds || standard.isEmpty ? eligible : standard;
      var choices = pool
          .where((id) => slot == null || slot.contains(id))
          .toList();
      if (choices.isEmpty) choices = standard.isEmpty ? eligible : standard;
      final id =
          choices[random.nextInt(
            min(choices.length, slot == newChannels ? 8 : 3),
          )];
      final video = candidates[id]!;
      result.add(video);
      order.remove(id);
      final key = channel(video);
      counts[key] = (counts[key] ?? 0) + 1;
    }
    return result;
  }
}
