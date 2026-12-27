/// Lesson Entity
/// Represents a lesson with its exercises
class LessonEntity {
  final String id;
  final String title;
  final String? description;
  final String? outcome;
  final int orderIndex;
  final List<Exercise> exercises;
  final int estimatedMinutes;
  final int xpReward;

  LessonEntity({
    required this.id,
    required this.title,
    this.description,
    this.outcome,
    required this.orderIndex,
    required this.exercises,
    required this.estimatedMinutes,
    required this.xpReward,
  });

  factory LessonEntity.fromJson(Map<String, dynamic> json) {
    return LessonEntity(
      id: json['id'] as String,
      title: json['title'] as String,
      description: json['description'] as String?,
      outcome: json['outcome'] as String?,
      orderIndex: json['order_index'] as int,
      exercises:
          (json['exercises'] as List?)
              ?.map((e) => Exercise.fromJson(e as Map<String, dynamic>))
              .toList() ??
          [],
      estimatedMinutes: json['estimated_minutes'] as int? ?? 10,
      xpReward: json['xp_reward'] as int? ?? 50,
    );
  }

  Map<String, dynamic> toJson() {
    return {
      'id': id,
      'title': title,
      'description': description,
      'outcome': outcome,
      'order_index': orderIndex,
      'exercises': exercises.map((e) => e.toJson()).toList(),
      'estimated_minutes': estimatedMinutes,
      'xp_reward': xpReward,
    };
  }
}

/// Exercise Types
enum ExerciseType {
  multipleChoice,
  trueFalse,
  fillInBlank,
  translate,
  matching,
  reorder,
  listening,
  speaking,

  /// A type a newer server sends that this build cannot draw.
  unknown,
}

/// Exercise Entity
/// Represents an individual exercise within a lesson
class Exercise {
  final String id;
  final ExerciseType type;
  final String? uiType;
  final String? phase;
  final String question;
  final List<String>? options; // For multiple choice
  final String correctAnswer;
  final String? explanation;
  final String? hint;

  /// `eliminate` / `text` when a lesson hint can be bought here, else null.
  final String? hintKind;
  final String? audioUrl; // For listening exercises
  final Map<String, dynamic>? metadata;

  Exercise({
    required this.id,
    required this.type,
    this.uiType,
    this.phase,
    required this.question,
    this.options,
    required this.correctAnswer,
    this.explanation,
    this.hint,
    this.hintKind,
    this.audioUrl,
    this.metadata,
  });

  /// This exercise once answered: lesson content carries no answer, so it
  /// comes from the answer response.
  Exercise revealed({String? correctAnswer, String? explanation}) => Exercise(
    id: id,
    type: type,
    uiType: uiType,
    phase: phase,
    question: question,
    options: options,
    correctAnswer: correctAnswer ?? this.correctAnswer,
    explanation: explanation ?? this.explanation,
    hint: hint,
    hintKind: hintKind,
    audioUrl: audioUrl,
    metadata: metadata,
  );

  factory Exercise.fromJson(Map<String, dynamic> json) {
    return Exercise(
      id: json['id'] as String,
      type: _parseExerciseType(
        json['type'] as String,
        hasOptions: (json['options'] as List?)?.isNotEmpty ?? false,
      ),
      uiType: json['ui_type'] as String?,
      phase: json['phase'] as String?,
      question: json['question'] as String,
      options: (json['options'] as List?)?.map((e) => e as String).toList(),
      correctAnswer: json['correct_answer'] as String? ?? '',
      explanation: json['explanation'] as String?,
      hint: json['hint'] as String?,
      hintKind: json['hint_kind'] as String?,
      audioUrl: json['audio_url'] as String?,
      metadata: json['metadata'] as Map<String, dynamic>?,
    );
  }

  Map<String, dynamic> toJson() {
    return {
      'id': id,
      'type': type.name,
      'ui_type': uiType,
      'phase': phase,
      'question': question,
      'options': options,
      'correct_answer': correctAnswer,
      'explanation': explanation,
      'hint': hint,
      'audio_url': audioUrl,
      'metadata': metadata,
    };
  }

  static ExerciseType _parseExerciseType(
    String type, {
    required bool hasOptions,
  }) {
    switch (type.toLowerCase()) {
      case 'multiple_choice':
      case 'multiplechoice':
        return ExerciseType.multipleChoice;
      case 'true_false':
      case 'truefalse':
        return ExerciseType.trueFalse;
      case 'fill_blank':
      case 'fill_in_blank':
      case 'fillinblank':
        return ExerciseType.fillInBlank;
      case 'translate':
      case 'translation':
        return ExerciseType.translate;
      case 'matching':
        return ExerciseType.matching;
      case 'reorder':
        return ExerciseType.reorder;
      case 'listening':
        return ExerciseType.listening;
      case 'speaking':
        return ExerciseType.speaking;
      default:
        // Options still make an answerable question, as before.
        return hasOptions ? ExerciseType.multipleChoice : ExerciseType.unknown;
    }
  }
}
