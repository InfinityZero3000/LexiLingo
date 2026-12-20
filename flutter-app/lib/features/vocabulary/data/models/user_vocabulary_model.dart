import 'vocabulary_item_model.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/user_vocabulary_entity.dart';

/// User Vocabulary Model (Data Layer)
/// Converts between API JSON and Domain Entity
class UserVocabularyModel extends UserVocabularyEntity {
  const UserVocabularyModel({
    required super.id,
    required super.userId,
    required super.vocabularyId,
    required super.status,
    super.easeFactor,
    super.interval,
    super.repetitions,
    required super.nextReviewDate,
    super.lastReviewedAt,
    super.totalReviews,
    super.correctReviews,
    super.streak,
    super.longestStreak,
    super.totalXpEarned,
    super.notes,
    required super.addedAt,
    super.word,
    super.item,
    super.alreadyInCollection,
  });

  /// Create from JSON (API response)
  factory UserVocabularyModel.fromJson(Map<String, dynamic> json) {
    final nested = json['vocabulary'];
    final vocabularyItem = nested is Map<String, dynamic> ? nested : null;
    return UserVocabularyModel(
      id: json['id'] as String,
      userId: json['user_id'] as String,
      vocabularyId: json['vocabulary_id'] as String,
      status: _parseStatus(json['status'] as String),
      easeFactor: (json['ease_factor'] as num?)?.toDouble() ?? 2.5,
      interval: (json['interval'] as int?) ?? 1,
      repetitions: (json['repetitions'] as int?) ?? 0,
      nextReviewDate: DateTime.parse(json['next_review_date'] as String),
      lastReviewedAt: json['last_reviewed_at'] != null
          ? DateTime.parse(json['last_reviewed_at'] as String)
          : null,
      totalReviews: (json['total_reviews'] as int?) ?? 0,
      correctReviews: (json['correct_reviews'] as int?) ?? 0,
      streak: (json['streak'] as int?) ?? 0,
      longestStreak: (json['longest_streak'] as int?) ?? 0,
      totalXpEarned: (json['total_xp_earned'] as int?) ?? 0,
      notes: json['notes'] as String?,
      addedAt: DateTime.parse(json['added_at'] as String),
      word: vocabularyItem?['word'] is String
          ? vocabularyItem!['word'] as String
          : null,
      item: _readItem(vocabularyItem, json['vocabulary_id']),
      alreadyInCollection: json['already_in_collection'] == true,
    );
  }

  // A stale or partial nested record must never bind the wrong card to a
  // learner's review id. Keep the original detail lookup as the fallback.
  static VocabularyItemModel? _readItem(
    Map<String, dynamic>? data,
    Object? id,
  ) {
    if (data == null || data['id'] != id) return null;
    try {
      final record = VocabularyItemModel.fromJson(data);
      if (record.word.trim().isEmpty || record.definition.trim().isEmpty) {
        return null;
      }
      // fromJson uses a lazy cast for tags. Reject bad values before review.
      if (data['tags'] case final List tags) {
        if (tags.any((tag) => tag is! String)) return null;
      }
      return record;
    } on FormatException {
      return null;
    } on TypeError {
      return null;
    }
  }

  /// Convert to JSON (API request)
  Map<String, dynamic> toJson() {
    return {
      'id': id,
      'user_id': userId,
      'vocabulary_id': vocabularyId,
      'status': _statusToString(status),
      'ease_factor': easeFactor,
      'interval': interval,
      'repetitions': repetitions,
      'next_review_date': nextReviewDate.toIso8601String(),
      'last_reviewed_at': lastReviewedAt?.toIso8601String(),
      'total_reviews': totalReviews,
      'correct_reviews': correctReviews,
      'streak': streak,
      'longest_streak': longestStreak,
      'total_xp_earned': totalXpEarned,
      'notes': notes,
      'added_at': addedAt.toIso8601String(),
    };
  }

  /// Convert to Entity
  UserVocabularyEntity toEntity() {
    return UserVocabularyEntity(
      id: id,
      userId: userId,
      vocabularyId: vocabularyId,
      status: status,
      easeFactor: easeFactor,
      interval: interval,
      repetitions: repetitions,
      nextReviewDate: nextReviewDate,
      lastReviewedAt: lastReviewedAt,
      totalReviews: totalReviews,
      correctReviews: correctReviews,
      streak: streak,
      longestStreak: longestStreak,
      totalXpEarned: totalXpEarned,
      notes: notes,
      addedAt: addedAt,
      word: word,
      item: item,
      alreadyInCollection: alreadyInCollection,
    );
  }

  /// Parse status from string
  static VocabularyStatus _parseStatus(String status) {
    switch (status.toLowerCase()) {
      case 'learning':
        return VocabularyStatus.learning;
      case 'reviewing':
        return VocabularyStatus.reviewing;
      case 'mastered':
        return VocabularyStatus.mastered;
      case 'archived':
        return VocabularyStatus.archived;
      default:
        return VocabularyStatus.learning;
    }
  }

  /// Convert status to string
  static String _statusToString(VocabularyStatus status) {
    return status.toString().split('.').last;
  }
}
