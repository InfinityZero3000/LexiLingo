import 'package:lexilingo_app/core/network/api_client.dart';

/// HTTP for the learning-effectiveness study. The server owns the papers, the
/// grading, the concept assignment and every deadline; nothing here is cached,
/// so a reload or a second tab always resumes the server's state.
class LearningEvalDataSource {
  LearningEvalDataSource({required ApiClient apiClient}) : _api = apiClient;

  final ApiClient _api;
  static const _base = '/learning-eval';

  Future<Map<String, dynamic>> status() => _api.get('$_base/status');

  Future<Map<String, dynamic>> consent(String version) =>
      _api.post('$_base/consent', body: {'consent_version': version});

  /// [scope] is `stop` (keep what was collected) or `delete` (erase it).
  Future<Map<String, dynamic>> withdraw(String scope) =>
      _api.post('$_base/withdraw', body: {'scope': scope});

  /// Opens the `pre` or `post` paper, or resumes the open sitting.
  Future<Map<String, dynamic>> start(String form) =>
      _api.post('$_base/$form/start', body: const {});

  Future<Map<String, dynamic>> submit(
    String attemptId,
    Map<String, String> answers,
  ) => _api.post(
    '$_base/attempts/$attemptId/submit',
    body: {'answers': answers},
  );

  Future<Map<String, dynamic>> nextPractice() =>
      _api.get('$_base/practice/next');

  Future<Map<String, dynamic>> answerPractice(String itemId, String answer) =>
      _api.post(
        '$_base/practice/answer',
        body: {'item_id': itemId, 'answer': answer},
      );
}
