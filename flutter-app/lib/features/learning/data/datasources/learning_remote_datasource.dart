import 'package:lexilingo_app/core/error/exceptions.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/response_models.dart';
import 'package:lexilingo_app/features/learning/data/models/lesson_attempt_model.dart';
import 'package:lexilingo_app/features/learning/data/models/lesson_content_model.dart';
import 'package:lexilingo_app/features/learning/data/models/roadmap_model.dart';
import 'package:lexilingo_app/features/learning/data/models/answer_response_model.dart';
import 'package:lexilingo_app/features/learning/data/models/lesson_complete_model.dart';

/// Learning Remote Data Source
/// Handles API communication for learning session endpoints
abstract class LearningRemoteDataSource {
  /// POST /learning/attempts/{id}/hint — the raw `data` of the envelope.
  Future<Map<String, dynamic>> requestHint({
    required String attemptId,
    required String questionId,
  });

  /// GET /learning/attempts/{id}/feedback — the raw `data` of the envelope.
  /// A 404 means feedback is switched off on the server.
  Future<Map<String, dynamic>> getProductiveFeedback(String attemptId);

  /// POST /learning/lessons/{lesson_id}/start - Start or resume a lesson
  Future<ApiResponseEnvelope<LessonAttemptModel>> startLesson(String lessonId);

  /// GET /learning/lessons/{lesson_id}/content - Get lesson content with exercises
  Future<ApiResponseEnvelope<LessonContentModel>> getLessonContent(
    String lessonId,
  );

  /// POST /learning/attempts/{attempt_id}/answer - Submit an answer
  Future<ApiResponseEnvelope<AnswerResponseModel>> submitAnswer({
    required String attemptId,
    required String questionId,
    required String questionType,
    required dynamic userAnswer,
    required int timeSpentMs,
    bool hintUsed = false,
    double? confidenceScore,
  });

  /// POST /learning/attempts/{attempt_id}/complete - Complete a lesson
  Future<ApiResponseEnvelope<LessonCompleteModel>> completeLesson(
    String attemptId,
  );

  /// GET /learning/courses/{course_id}/roadmap - Get course roadmap
  Future<ApiResponseEnvelope<CourseRoadmapModel>> getCourseRoadmap(
    String courseId,
  );
}

/// Implementation of LearningRemoteDataSource
class LearningRemoteDataSourceImpl implements LearningRemoteDataSource {
  final ApiClient _apiClient;

  LearningRemoteDataSourceImpl({required ApiClient apiClient})
    : _apiClient = apiClient;

  @override
  Future<ApiResponseEnvelope<LessonAttemptModel>> startLesson(
    String lessonId,
  ) async {
    final response = await _apiClient.post('/learning/lessons/$lessonId/start');

    return ApiResponseEnvelope<LessonAttemptModel>.fromJson(
      response,
      (data) => LessonAttemptModel.fromJson(data as Map<String, dynamic>),
    );
  }

  @override
  Future<ApiResponseEnvelope<LessonContentModel>> getLessonContent(
    String lessonId,
  ) async {
    final response = await _apiClient.get(
      '/learning/lessons/$lessonId/content',
    );

    return ApiResponseEnvelope<LessonContentModel>.fromJson(
      response,
      (data) => LessonContentModel.fromJson(data as Map<String, dynamic>),
    );
  }

  @override
  Future<ApiResponseEnvelope<AnswerResponseModel>> submitAnswer({
    required String attemptId,
    required String questionId,
    required String questionType,
    required dynamic userAnswer,
    required int timeSpentMs,
    bool hintUsed = false,
    double? confidenceScore,
  }) async {
    final body = {
      'question_id': questionId,
      'question_type': questionType,
      'user_answer': userAnswer,
      'time_spent_ms': timeSpentMs,
      'hint_used': hintUsed,
      if (confidenceScore != null) 'confidence_score': confidenceScore,
    };

    final response = await _apiClient.post(
      '/learning/attempts/$attemptId/answer',
      body: body,
    );

    return ApiResponseEnvelope<AnswerResponseModel>.fromJson(
      response,
      (data) => AnswerResponseModel.fromJson(data as Map<String, dynamic>),
    );
  }

  @override
  Future<Map<String, dynamic>> requestHint({
    required String attemptId,
    required String questionId,
  }) async {
    final response = await _apiClient.post(
      '/learning/attempts/$attemptId/hint',
      body: {'question_id': questionId},
    );
    // ApiClient.post already unwraps `response['data']` when it is a Map,
    // while test mocks may return the full envelope. Support both.
    final nested = response['data'];
    final payload = nested is Map<String, dynamic> ? nested : response;
    if (!payload.containsKey('kind') &&
        !payload.containsKey('hints_remaining')) {
      throw ServerException('Invalid hint response');
    }
    return payload;
  }

  @override
  Future<Map<String, dynamic>> getProductiveFeedback(String attemptId) async {
    final response = await _apiClient.get(
      '/learning/attempts/$attemptId/feedback',
    );
    final nested = response['data'];
    return nested is Map<String, dynamic> ? nested : response;
  }

  @override
  Future<ApiResponseEnvelope<LessonCompleteModel>> completeLesson(
    String attemptId,
  ) async {
    final response = await _apiClient.post(
      '/learning/attempts/$attemptId/complete',
    );

    return ApiResponseEnvelope<LessonCompleteModel>.fromJson(
      response,
      (data) => LessonCompleteModel.fromJson(data as Map<String, dynamic>),
    );
  }

  @override
  Future<ApiResponseEnvelope<CourseRoadmapModel>> getCourseRoadmap(
    String courseId,
  ) async {
    final response = await _apiClient.get(
      '/learning/courses/$courseId/roadmap',
    );

    return ApiResponseEnvelope<CourseRoadmapModel>.fromJson(
      response,
      (data) => CourseRoadmapModel.fromJson(data as Map<String, dynamic>),
    );
  }
}
