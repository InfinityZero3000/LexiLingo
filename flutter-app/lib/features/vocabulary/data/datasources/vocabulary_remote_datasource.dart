import 'dart:typed_data';

import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/error/exceptions.dart';
import 'package:lexilingo_app/core/services/local_cache_service.dart';
import 'package:lexilingo_app/features/vocabulary/data/models/pronunciation_evaluation_model.dart';
import 'package:lexilingo_app/features/vocabulary/data/models/vocabulary_item_model.dart';
import 'package:lexilingo_app/features/vocabulary/data/models/user_vocabulary_model.dart';
import 'package:lexilingo_app/features/vocabulary/data/models/review_result_model.dart';

/// Vocabulary Remote Data Source (Data Layer)
/// Handles all vocabulary API calls
/// Clean Architecture: Data layer communicates with external APIs
abstract class VocabularyRemoteDataSource {
  /// Get vocabulary items (master list)
  Future<List<VocabularyItemModel>> getVocabularyItems({
    String? courseId,
    String? lessonId,
    String? revision,
    String? difficultyLevel,
    String? tag,
    String? search,
    bool excludeBasic = false,
    int limit = 50,
    int offset = 0,
  });

  /// Unsaved words at the learner's level, shuffled per learner and day.
  Future<List<VocabularyItemModel>> getStudyWords({
    String? tag,
    int limit = 20,
  });

  /// How many words [getVocabularyItems] can page through with these filters.
  Future<int> countVocabularyItems({
    String? difficultyLevel,
    String? search,
    bool excludeBasic = false,
  });

  /// Get vocabulary item by ID
  Future<VocabularyItemModel> getVocabularyItem(String vocabularyId);

  /// Get user's vocabulary collection
  Future<List<UserVocabularyModel>> getUserCollection({
    String? status,
    int limit = 50,
    int offset = 0,
  });

  /// Add vocabulary to user's collection
  Future<UserVocabularyModel> addToCollection(
    String vocabularyId, {
    String? source,
  });

  /// Get due vocabulary for review
  Future<List<UserVocabularyModel>> getDueVocabulary({int limit = 20});

  /// Submit vocabulary review
  Future<ReviewResultModel> submitReview(
    String userVocabularyId,
    int quality, {
    int? timeSpentMs,
    String? reviewId,
  });

  /// Evaluate a pronunciation recording for one vocabulary item
  Future<PronunciationEvaluationModel> evaluatePronunciation({
    required String vocabularyId,
    required Uint8List audioData,
    required String filename,
  });

  /// Get vocabulary statistics
  Future<Map<String, dynamic>> getVocabularyStats();

  /// Get vocabulary items in a deck
  Future<List<UserVocabularyModel>> getDeckItems(String deckId);

  /// Get today's Word of the Day
  Future<VocabularyItemModel> getWordOfDay();
}

/// Implementation of VocabularyRemoteDataSource
class VocabularyRemoteDataSourceImpl implements VocabularyRemoteDataSource {
  final ApiClient apiClient;

  VocabularyRemoteDataSourceImpl({required this.apiClient});

  static List<dynamic> _readList(
    Map<String, dynamic> response, {
    String field = 'data',
  }) {
    final payload = response[field];
    if (payload is List<dynamic>) return payload;
    throw ServerException('Invalid list response');
  }

  @override
  Future<List<VocabularyItemModel>> getVocabularyItems({
    String? courseId,
    String? lessonId,
    String? revision,
    String? difficultyLevel,
    String? tag,
    String? search,
    bool excludeBasic = false,
    int limit = 50,
    int offset = 0,
  }) async {
    try {
      final uri = Uri(
        path: '/vocabulary/items',
        queryParameters: {
          'limit': limit.toString(),
          'offset': offset.toString(),
          if (courseId != null) 'course_id': courseId,
          if (lessonId != null) 'lesson_id': lessonId,
          if (revision != null) 'revision': revision,
          if (difficultyLevel != null) 'difficulty_level': difficultyLevel,
          if (tag != null) 'tag': tag,
          if (search != null) 'search': search,
          if (excludeBasic) 'exclude_basic': 'true',
        },
      );
      final response = await apiClient.get(uri.toString());
      final data = _readList(response);

      return data.map((json) {
        if (json is! Map<String, dynamic>) {
          throw ServerException('Invalid vocabulary item response');
        }
        return VocabularyItemModel.fromJson(json);
      }).toList();
    } on ServerException {
      rethrow;
    } catch (e) {
      throw ServerException('Failed to fetch vocabulary items: $e');
    }
  }

  @override
  Future<List<VocabularyItemModel>> getStudyWords({
    String? tag,
    int limit = 20,
  }) async {
    try {
      final uri = Uri(
        path: '/vocabulary/study',
        queryParameters: {
          'limit': limit.toString(),
          if (tag != null) 'tag': tag,
        },
      );
      final response = await apiClient.get(uri.toString());
      return _readList(response)
          .map(
            (json) =>
                VocabularyItemModel.fromJson(json as Map<String, dynamic>),
          )
          .toList();
    } on ServerException {
      rethrow;
    } catch (e) {
      throw ServerException('Failed to fetch study words: $e');
    }
  }

  @override
  Future<int> countVocabularyItems({
    String? difficultyLevel,
    String? search,
    bool excludeBasic = false,
  }) async {
    try {
      final uri = Uri(
        path: '/vocabulary/items/count',
        queryParameters: {
          if (difficultyLevel != null) 'difficulty_level': difficultyLevel,
          if (search != null) 'search': search,
          if (excludeBasic) 'exclude_basic': 'true',
        },
      );
      final response = await apiClient.get(uri.toString());
      final total = response['total'];
      if (total is! num) {
        throw ServerException('Invalid vocabulary count response');
      }
      return total.toInt();
    } on ServerException {
      rethrow;
    } catch (e) {
      throw ServerException('Failed to count vocabulary items: $e');
    }
  }

  @override
  Future<VocabularyItemModel> getVocabularyItem(String vocabularyId) async {
    try {
      final response = await apiClient.get('/vocabulary/items/$vocabularyId');
      return VocabularyItemModel.fromJson(response);
    } on ServerException {
      rethrow;
    } catch (e) {
      throw ServerException('Failed to fetch vocabulary item: $e');
    }
  }

  @override
  Future<List<UserVocabularyModel>> getUserCollection({
    String? status,
    int limit = 50,
    int offset = 0,
  }) async {
    try {
      final pathParams = <String>[];
      pathParams.add('limit=$limit');
      pathParams.add('offset=$offset');
      if (status != null) pathParams.add('status=$status');

      final queryString = pathParams.isEmpty ? '' : '?${pathParams.join('&')}';
      final response = await apiClient.get(
        '/vocabulary/collection$queryString',
      );

      // Response format: {"items": [...], "total": 100, "has_more": true}
      final List<dynamic> items = response['items'] as List<dynamic>;

      return items.map((json) {
        return UserVocabularyModel.fromJson(json);
      }).toList();
    } on ServerException {
      rethrow;
    } catch (e) {
      throw ServerException('Failed to fetch user collection: $e');
    }
  }

  @override
  Future<UserVocabularyModel> addToCollection(
    String vocabularyId, {
    String? source,
  }) async {
    try {
      final owner = apiClient.progressCoordinator?.sessionUserId;
      final path =
          '/vocabulary/collection?vocabulary_id=${Uri.encodeQueryComponent(vocabularyId)}'
          '${source == null ? '' : '&source_type=$source'}';
      final response = owner == null
          ? await apiClient.post(path)
          : await apiClient.postForUser(path, userId: owner);

      return UserVocabularyModel.fromJson(response);
    } on ServerException {
      rethrow;
    } catch (e) {
      throw ServerException('Failed to add to collection: $e');
    }
  }

  @override
  Future<List<UserVocabularyModel>> getDueVocabulary({int limit = 20}) async {
    try {
      final cacheKey = 'due_vocab_v2_$limit';
      Future<List<dynamic>> fetch() async {
        final response = await apiClient.get('/vocabulary/due?limit=$limit');
        return response['items'] as List<dynamic>;
      }

      // A just-graded card can leave the due list before the coalesced
      // progress reload has invalidated its six-hour cache.
      final cached = apiClient.progressCoordinator?.hasPendingReview == true
          ? await fetch()
          : await LocalCacheService.instance.getOrFetchList(
              key: cacheKey,
              type: 'flashcard',
              fetchFn: fetch,
            );
      return (cached ?? [])
          .map(
            (json) =>
                UserVocabularyModel.fromJson(json as Map<String, dynamic>),
          )
          .toList();
    } on ServerException {
      rethrow;
    } catch (e) {
      throw ServerException('Failed to fetch due vocabulary: $e');
    }
  }

  @override
  Future<ReviewResultModel> submitReview(
    String userVocabularyId,
    int quality, {
    int? timeSpentMs,
    String? reviewId,
  }) async {
    try {
      final body = ReviewSubmissionModel(
        quality: quality,
        timeSpentMs: timeSpentMs,
        reviewId: reviewId,
      ).toJson();

      final response = await apiClient.post(
        '/vocabulary/review/$userVocabularyId',
        body: body,
      );

      return ReviewResultModel.fromJson({...response, 'quality': quality});
    } on ServerException {
      rethrow;
    } catch (e) {
      throw ServerException('Failed to submit review: $e');
    }
  }

  @override
  Future<PronunciationEvaluationModel> evaluatePronunciation({
    required String vocabularyId,
    required Uint8List audioData,
    required String filename,
  }) async {
    try {
      final response = await apiClient.postMultipart(
        '/vocabulary/pronunciation/evaluate',
        fields: {'vocabulary_id': vocabularyId},
        fileField: 'audio',
        fileBytes: audioData,
        filename: filename,
      );

      return PronunciationEvaluationModel.fromJson(response);
    } on ServerException {
      rethrow;
    } catch (e) {
      throw ServerException('Failed to evaluate pronunciation: $e');
    }
  }

  @override
  Future<Map<String, dynamic>> getVocabularyStats() async {
    try {
      final response = await apiClient.get('/vocabulary/stats');
      return response;
    } on ServerException {
      rethrow;
    } catch (e) {
      throw ServerException('Failed to fetch vocabulary stats: $e');
    }
  }

  @override
  Future<List<UserVocabularyModel>> getDeckItems(String deckId) async {
    try {
      final response = await apiClient.get('/vocabulary/decks/$deckId/items');
      final data = _readList(response);
      return data
          .map(
            (json) =>
                UserVocabularyModel.fromJson(json as Map<String, dynamic>),
          )
          .toList();
    } on ServerException {
      rethrow;
    } catch (e) {
      throw ServerException('Failed to fetch deck items: $e');
    }
  }

  @override
  Future<VocabularyItemModel> getWordOfDay() async {
    try {
      const path = '/vocabulary/word-of-day';
      // /me applies the rollout itself. An empty selection must not be
      // replaced with a public word this learner may already have dismissed.
      final signedIn = apiClient.progressCoordinator?.hasSession == true;
      final response = await apiClient.get(signedIn ? '$path/me' : path);
      final data = response['data'] ?? response;
      return VocabularyItemModel.fromJson(data as Map<String, dynamic>);
    } on ServerException {
      rethrow;
    } catch (e) {
      throw ServerException('Failed to fetch word of the day: $e');
    }
  }
}
