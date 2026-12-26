import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:lexilingo_app/core/network/envelope.dart';
import '../../../core/constants/api_endpoints.dart';
import '../../../core/network/api_client.dart';

class ExerciseOption {
  final String id;
  final String text;
  final bool isCorrect;

  const ExerciseOption({
    required this.id,
    required this.text,
    required this.isCorrect,
  });

  /// Most stored lessons keep options as plain strings; the web editor reads
  /// them the same way (`normalizeExerciseOptions` in admin-service).
  static List<ExerciseOption> listFrom(List<dynamic> raw, String answer) {
    final correct = raw.indexWhere((o) => o is! Map && o.toString() == answer);
    return [
      for (final (index, option) in raw.indexed)
        option is Map
            ? ExerciseOption.fromJson(Map<String, dynamic>.from(option))
            : ExerciseOption(
                id: '$index',
                text: option.toString(),
                isCorrect: index == correct,
              ),
    ];
  }

  factory ExerciseOption.fromJson(Map<String, dynamic> json) => ExerciseOption(
    id: json['id']?.toString() ?? '',
    text: json['text']?.toString() ?? '',
    isCorrect: json['is_correct'] == true,
  );

  Map<String, dynamic> toJson() => {
    'id': id,
    'text': text,
    'is_correct': isCorrect,
  };
}

class Exercise {
  final String id;
  final String type;
  final String uiType;
  final String question;
  final List<ExerciseOption>? options;
  final String correctAnswer;
  final String? explanation;
  final String? hint;
  final String? audioUrl;
  final String? imageUrl;
  final int difficulty;
  final int points;

  const Exercise({
    required this.id,
    required this.type,
    required this.uiType,
    required this.question,
    this.options,
    required this.correctAnswer,
    this.explanation,
    this.hint,
    this.audioUrl,
    this.imageUrl,
    required this.difficulty,
    required this.points,
  });

  factory Exercise.fromJson(Map<String, dynamic> json) => Exercise(
    id: json['id']?.toString() ?? '',
    type: json['type']?.toString() ?? 'multiple_choice',
    uiType: json['ui_type']?.toString() ?? 'multiple_choice',
    question: json['question']?.toString() ?? '',
    options: json['options'] is List
        ? ExerciseOption.listFrom(
            json['options'] as List,
            json['correct_answer']?.toString() ?? '',
          )
        : null,
    correctAnswer: json['correct_answer']?.toString() ?? '',
    explanation: json['explanation']?.toString(),
    hint: json['hint']?.toString(),
    audioUrl: json['audio_url']?.toString(),
    imageUrl: json['image_url']?.toString(),
    difficulty: (json['difficulty'] as num?)?.toInt() ?? 1,
    points: (json['points'] as num?)?.toInt() ?? 10,
  );

  Map<String, dynamic> toJson() => {
    'id': id,
    'type': type,
    'ui_type': uiType,
    'question': question,
    'options': options?.map((option) => option.toJson()).toList(),
    'correct_answer': correctAnswer,
    'explanation': explanation,
    'hint': hint,
    'audio_url': audioUrl,
    'image_url': imageUrl,
    'difficulty': difficulty,
    'points': points,
  };
}

/// Someone else saved the lesson after this editor loaded it.
class LessonChangedElsewhere implements Exception {
  const LessonChangedElsewhere();
}

class LessonExercisesRepository {
  LessonExercisesRepository({ApiClient? api})
    : _api = api ?? ApiClient.instance;
  final ApiClient _api;
  String? _lesson;
  Map<String, dynamic> _content = {};
  String? _hash;
  int _generation = 0;

  Future<List<Exercise>> getLessonContent(String lessonId) async {
    _lesson = null;
    final request = ++_generation;
    final response = await _api.get('${ApiEndpoints.adminLessons}/$lessonId');
    final data = unwrapObject(response);
    if (data['id']?.toString() != lessonId || !data.containsKey('content')) {
      throw const FormatException('Invalid lesson');
    }
    final (content, exercises) = _read(data);
    if (request != _generation) throw StateError('Superseded lesson');
    _lesson = lessonId;
    _content = content;
    _hash = data['content_hash'] as String?;
    return exercises;
  }

  (Map<String, dynamic>, List<Exercise>) _read(Map<String, dynamic> data) {
    final content = (data['content'] as Map<String, dynamic>?) ?? {};
    final ids = <String>{};
    final exercises = <Exercise>[];
    for (final raw in (content['exercises'] ?? const []) as List) {
      final exercise = Exercise.fromJson(Map<String, dynamic>.from(raw as Map));
      if (exercise.id.trim().isEmpty || !ids.add(exercise.id)) {
        throw const FormatException('Missing or duplicate exercise ID');
      }
      exercises.add(exercise);
    }
    return (content, exercises);
  }

  // Patch only fields the editor actually changed, in the shape they were
  // stored in, so an unchanged exercise is sent back exactly as it came.
  Map<String, dynamic> _merge(Exercise edit, Map<String, dynamic>? raw) {
    if (raw == null) return edit.toJson();
    final before = Exercise.fromJson(raw).toJson();
    final result = {...raw};
    for (final entry in edit.toJson().entries) {
      if (jsonEncode(before[entry.key]) == jsonEncode(entry.value)) continue;
      result[entry.key] = entry.value;
      if (entry.key == 'options' && edit.options != null) {
        final old = Exercise.fromJson(raw).options ?? [];
        for (final options in [old, edit.options!]) {
          if (options.any((o) => o.id.trim().isEmpty) ||
              options.map((o) => o.id).toSet().length != options.length) {
            throw StateError('Cannot safely match exercise options');
          }
        }
        final stored = raw['options'] is List ? raw['options'] as List : [];
        final existing = {
          for (final (index, option) in stored.indexed) old[index].id: option,
        };
        final plain = stored.every((option) => option is! Map);
        result['options'] = [
          for (final option in edit.options!)
            if (existing[option.id] case final Map known)
              {...known, ...option.toJson()}
            else if (existing.containsKey(option.id) || plain)
              option.text
            else
              option.toJson(),
        ];
      }
    }
    return result;
  }

  /// Saves and returns the exercises as the server now holds them.
  Future<List<Exercise>> saveLessonContent(
    String lessonId,
    List<Exercise> exercises,
  ) async {
    if (_lesson != lessonId ||
        exercises.any((e) => e.id.trim().isEmpty) ||
        exercises.map((e) => e.id).toSet().length != exercises.length) {
      throw StateError('No matching lesson or ambiguous exercise IDs');
    }
    final request = _generation;
    final previous = {
      for (final item in _content['exercises'] ?? [])
        item['id'].toString(): Map<String, dynamic>.from(item as Map),
    };
    final next = {
      ..._content,
      'exercises': [for (final e in exercises) _merge(e, previous[e.id])],
    };
    final Map<String, dynamic> response;
    try {
      response = await _api.put(
        '${ApiEndpoints.adminLessons}/$lessonId/content',
        data: {'content': next, 'expected_content_hash': ?_hash},
      );
    } on DioException catch (error) {
      final body = error.response?.data;
      final details = body is Map && body['error'] is Map
          ? body['error']['details']
          : null;
      if (details is Map && details['reason'] == 'lesson_changed') {
        throw const LessonChangedElsewhere();
      }
      rethrow;
    }
    // The next save must be compared with what the server stored, not with
    // what was sent.
    final data = unwrapObject(response);
    final (content, saved) = _read(data);
    if (request == _generation) {
      _content = content;
      _hash = data['content_hash'] as String?;
    }
    return saved;
  }
}
