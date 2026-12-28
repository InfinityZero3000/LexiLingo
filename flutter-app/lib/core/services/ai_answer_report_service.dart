import 'package:lexilingo_app/core/network/api_client.dart';

/// Why a learner reports an AI answer; the names are the server's.
enum AiReportReason { wrong, confusing, inappropriate, other }

/// Sends a learner's report about one AI message to the backend.
class AiAnswerReportService {
  final ApiClient apiClient;

  const AiAnswerReportService({required this.apiClient});

  Future<void> report({
    required String source,
    required String messageId,
    required String question,
    required String answer,
    required AiReportReason reason,
    String note = '',
  }) => apiClient.post(
    '/ai-reports',
    body: {
      'source': source,
      'message_id': messageId,
      'question': question,
      'answer': answer,
      'reason': reason.name,
      'note': note.trim(),
    },
  );
}
