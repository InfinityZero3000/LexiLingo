import 'package:flutter/foundation.dart';
import 'package:lexilingo_app/core/network/response_models.dart';
import 'package:lexilingo_app/features/learning_eval/data/learning_eval_data_source.dart';

/// One item of a Pre/Post paper or of practice. Typed items have no options.
class StudyItem {
  final String id;
  final bool typed;
  final String prompt;
  final List<String> options;

  const StudyItem({
    required this.id,
    required this.typed,
    required this.prompt,
    required this.options,
  });

  factory StudyItem.fromJson(Map json) => StudyItem(
    id: '${json['id']}',
    typed: json['type'] == 'typed',
    prompt: '${json['prompt']}',
    options: [for (final o in (json['options'] as List? ?? const [])) '$o'],
  );
}

/// Drives the study screen. The server decides the phase (consent, pre,
/// practice, wait, post, done, withdrawn, void); this holds only what the
/// learner is typing and what to show next.
class LearningEvalProvider with ChangeNotifier {
  LearningEvalProvider({required LearningEvalDataSource dataSource})
    : _ds = dataSource;

  final LearningEvalDataSource _ds;

  bool _loading = false;
  bool get loading => _loading;

  /// Reason of the last refusal (`error` when the request itself failed).
  String? _error;
  String? get error => _error;

  Map<String, dynamic> _status = const {};
  Map<String, dynamic> get status => _status;
  String get phase => '${_status['phase'] ?? ''}';
  String get consentVersion => '${_status['consent_version'] ?? ''}';

  // ── paper ─────────────────────────────────────────────────────────────
  String? _attemptId;
  String? _form;
  String? get form => _form;
  DateTime? _expiresAt;
  DateTime? get expiresAt => _expiresAt;
  List<StudyItem> _questions = const [];
  List<StudyItem> get questions => _questions;
  final Map<String, String> _answers = {};
  Map<String, String> get answers => Map.unmodifiable(_answers);
  int _index = 0;
  int get index => _index;
  Map<String, dynamic>? _paperResult;
  Map<String, dynamic>? get paperResult => _paperResult;

  bool get sitting => _attemptId != null && _paperResult == null;
  StudyItem? get current => _questions.isEmpty ? null : _questions[_index];
  bool get allAnswered => _questions.every(
    (q) => (_answers[q.id] ?? '').trim().isNotEmpty,
  );

  // ── practice ──────────────────────────────────────────────────────────
  StudyItem? _practiceItem;
  StudyItem? get practiceItem => _practiceItem;
  DateTime? _nextDueAt;
  DateTime? get nextDueAt => _nextDueAt;
  Map<String, dynamic>? _feedback;
  Map<String, dynamic>? get feedback => _feedback;
  bool _practiceLoaded = false;
  bool get practiceLoaded => _practiceLoaded;

  Future<void> load() => _run(() async {
    _status = await _ds.status();
  });

  Future<void> consent() => _run(() async {
    _status = await _ds.consent(consentVersion);
  });

  Future<void> withdraw({required bool deleteData}) => _run(() async {
    _status = await _ds.withdraw(deleteData ? 'delete' : 'stop');
    _clearPaper();
    _practiceItem = null;
    _feedback = null;
  });

  Future<void> startPaper(String form) => _run(() async {
    final paper = await _ds.start(form);
    _attemptId = '${paper['attempt_id']}';
    _form = '${paper['form'] ?? form}';
    _expiresAt = DateTime.tryParse('${paper['expires_at']}')?.toLocal();
    _questions = [
      for (final q in (paper['questions'] as List? ?? const []))
        StudyItem.fromJson(q as Map),
    ];
    _answers
      ..clear()
      ..addAll({
        for (final e in ((paper['answers'] as Map?) ?? const {}).entries)
          if (e.value != null) '${e.key}': '${e.value}',
      });
    _index = 0;
    _paperResult = null;
    if (_questions.isEmpty) _clearPaper();
  });

  void answer(String value) {
    final q = current;
    if (q == null) return;
    _answers[q.id] = value;
    notifyListeners();
  }

  void goTo(int i) {
    if (i < 0 || i >= _questions.length) return;
    _index = i;
    notifyListeners();
  }

  Future<void> submitPaper() async {
    final id = _attemptId;
    if (id == null || _loading) return;
    await _run(() async {
      final result = await _ds.submit(id, {
        for (final e in _answers.entries) e.key: e.value.trim(),
      });
      _paperResult = result;
      final after = result['status_after'];
      if (after is Map<String, dynamic>) _status = after;
    });
    // A refusal (lapsed, already closed) ends the sitting on the server.
    if (_paperResult == null && _error != null && _error != 'error') {
      _clearPaper();
      await load();
    }
  }

  /// Leaves the result screen for whatever the server says comes next.
  Future<void> closeResult() async {
    _clearPaper();
    await load();
  }

  Future<void> loadPractice() => _run(() async {
    final next = await _ds.nextPractice();
    final item = next['item'];
    _practiceItem = item is Map ? StudyItem.fromJson(item) : null;
    _nextDueAt = DateTime.tryParse('${next['next_due_at']}')?.toLocal();
    _feedback = null;
    _practiceLoaded = true;
  });

  Future<void> answerPractice(String value) async {
    final item = _practiceItem;
    if (item == null || _loading || value.trim().isEmpty) return;
    await _run(() async {
      _feedback = await _ds.answerPractice(item.id, value.trim());
    });
    if (_feedback == null && _error != null && _error != 'error') {
      await loadPractice();
    }
  }

  void _clearPaper() {
    _attemptId = null;
    _form = null;
    _expiresAt = null;
    _questions = const [];
    _answers.clear();
    _index = 0;
    _paperResult = null;
  }

  Future<void> _run(Future<void> Function() body) async {
    _loading = true;
    _error = null;
    notifyListeners();
    try {
      await body();
    } on ApiErrorException catch (e) {
      _error = e.details?['reason'] as String? ?? 'error';
    } catch (e) {
      debugPrint('Learning study request failed: $e');
      _error = 'error';
    } finally {
      _loading = false;
      notifyListeners();
    }
  }
}
