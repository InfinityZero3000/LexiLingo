import '../../../../core/network/api_client.dart';
import '../../../../core/services/local_cache_service.dart';
import '../../domain/entities/proficiency_entity.dart';

List<Map<String, int>> buildPlacementAnswerPayload(Map<String, int> answers) {
  final payload = <Map<String, int>>[];

  for (final entry in answers.entries) {
    final questionId = int.tryParse(entry.key);
    if (questionId == null) continue;

    payload.add({'question_id': questionId, 'selected_option': entry.value});
  }

  payload.sort((a, b) => a['question_id']!.compareTo(b['question_id']!));
  return payload;
}

/// Data source for proficiency assessment API calls
class ProficiencyDataSource {
  final ApiClient _apiClient;
  final LocalCacheService _cache;
  static const String _profileCacheKey = 'proficiency:profile:v1';

  ProficiencyDataSource({required ApiClient apiClient})
    : _apiClient = apiClient,
      _cache = LocalCacheService.instance;

  /// Get user's proficiency profile
  Future<ProficiencyProfile> getProfile() async {
    // Skill events and lessons can change this while the page stays mounted.
    // Keep offline fallback in the provider instead of serving stale API data
    // as a successful refresh from the generic content cache.
    final response = await _apiClient.get('/proficiency/profile');
    return ProficiencyProfile.fromJson(response);
  }

  /// Record exercise results for proficiency tracking
  Future<ExerciseRecordResult> recordExercises(
    List<Map<String, dynamic>> results,
  ) async {
    final response = await _apiClient.post(
      '/proficiency/record-exercises',
      body: results,
    );
    await _cache.invalidate(_profileCacheKey);
    return ExerciseRecordResult.fromJson(response);
  }

  /// Set the working level the learner studies at (either direction).
  /// Never certifies: only the level exam does.
  Future<Map<String, dynamic>> setWorkingLevel(String level) async {
    final response = await _apiClient.put(
      '/proficiency/level',
      body: {'level': level},
    );
    await _cache.invalidate(_profileCacheKey);
    return response;
  }

  /// Drop the cached profile after anything that changed the level.
  Future<void> invalidateProfile() => _cache.invalidate(_profileCacheKey);

  Future<Map<String, dynamic>> getLevelExamEligibility() =>
      _apiClient.get('/proficiency/level-exam/eligibility');

  /// Opens a sitting, or resumes the open one.
  Future<Map<String, dynamic>> startLevelExam() =>
      _apiClient.post('/proficiency/level-exam/start', body: const {});

  Future<Map<String, dynamic>> submitLevelExam(
    String attemptId,
    Map<String, String> answers,
  ) async {
    final response = await _apiClient.post(
      '/proficiency/level-exam/$attemptId/submit',
      body: {'answers': answers},
    );
    await _cache.invalidate(_profileCacheKey);
    return response;
  }

  /// A closed sitting. Read when a submit's reply was lost, so the level it
  /// may have moved is stale here too.
  Future<Map<String, dynamic>> getLevelExamResult(String attemptId) async {
    final result = await _apiClient.get(
      '/proficiency/level-exam/$attemptId/result',
    );
    await _cache.invalidate(_profileCacheKey);
    return result;
  }

  /// Get level change history
  Future<Map<String, dynamic>> getLevelHistory({int limit = 10}) async {
    return await _apiClient.get('/proficiency/history?limit=$limit');
  }

  /// Get placement test questions
  Future<Map<String, dynamic>> getPlacementTest() async {
    return await _apiClient.get('/proficiency/placement-test');
  }

  /// Submit placement test answers
  Future<Map<String, dynamic>> submitPlacementTest({
    required Map<String, int> answers,
    required int timeTakenSeconds,
  }) async {
    return await _apiClient
        .post(
          '/proficiency/placement-test/submit',
          body: {'answers': buildPlacementAnswerPayload(answers)},
        )
        .then((response) async {
          await _cache.invalidate(_profileCacheKey);
          return response;
        });
  }
}
