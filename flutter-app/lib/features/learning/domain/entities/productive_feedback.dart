enum FeedbackKind { writing, readAloud }

enum FeedbackStatus { ready, pending, ownWords, unavailable }

enum FeedbackBand { strong, partly, focus }

/// One rubric criterion of a written answer: how it went, and the learner's
/// own words that the grader pointed at.
class FeedbackCriterion {
  const FeedbackCriterion({
    required this.criterion,
    required this.band,
    required this.quote,
  });

  /// `task_fulfilment`, `coherence`, `grammar` or `vocabulary`.
  final String criterion;
  final FeedbackBand band;
  final String quote;
}

/// Formative notes on one writing or read-aloud answer. The server sends no
/// score and no pass flag on purpose; do not add one here.
class ProductiveFeedbackItem {
  const ProductiveFeedbackItem({
    required this.questionId,
    required this.kind,
    required this.status,
    this.criteria = const [],
    this.heard,
    this.band,
  });

  final String questionId;
  final FeedbackKind kind;
  final FeedbackStatus status;
  final List<FeedbackCriterion> criteria;
  final String? heard;
  final FeedbackBand? band;

  bool get isPending => status == FeedbackStatus.pending;

  ProductiveFeedbackItem asUnavailable() => ProductiveFeedbackItem(
    questionId: questionId,
    kind: kind,
    status: FeedbackStatus.unavailable,
  );

  static FeedbackBand? _band(Object? value) => switch (value) {
    'strong' => FeedbackBand.strong,
    'partly' => FeedbackBand.partly,
    'focus' => FeedbackBand.focus,
    _ => null,
  };

  /// An entry this app version cannot read yields null, so it is left out.
  static ProductiveFeedbackItem? tryParse(Object? json) {
    if (json is! Map) return null;
    final kind = switch (json['kind']) {
      'writing' => FeedbackKind.writing,
      'read_aloud' => FeedbackKind.readAloud,
      _ => null,
    };
    final status = switch (json['status']) {
      'ready' => FeedbackStatus.ready,
      'pending' => FeedbackStatus.pending,
      'own_words' => FeedbackStatus.ownWords,
      'unavailable' => FeedbackStatus.unavailable,
      _ => null,
    };
    final id = json['question_id'];
    if (kind == null || status == null || id is! String) return null;
    final criteria = <FeedbackCriterion>[];
    for (final raw in json['criteria'] as List? ?? const []) {
      if (raw is! Map) continue;
      final band = _band(raw['band']);
      final name = raw['criterion'];
      final quote = raw['quote'];
      if (band != null && name is String && quote is String) {
        criteria.add(
          FeedbackCriterion(criterion: name, band: band, quote: quote),
        );
      }
    }
    return ProductiveFeedbackItem(
      questionId: id,
      kind: kind,
      status: status,
      criteria: criteria,
      heard: json['heard'] as String?,
      band: _band(json['band']),
    );
  }
}
