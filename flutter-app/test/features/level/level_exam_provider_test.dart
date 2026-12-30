import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/response_models.dart';
import 'package:lexilingo_app/features/level/data/datasources/proficiency_data_source.dart';
import 'package:lexilingo_app/features/level/presentation/providers/level_exam_provider.dart';

ApiErrorException _refusal(Map<String, dynamic> details) => ApiErrorException(
  ErrorResponseEnvelope.fromJson({
    'error': {
      'code': 'AUTH_FORBIDDEN',
      'message': 'Level exam unavailable',
      'details': details,
    },
    'meta': {'request_id': 'r', 'timestamp': '2026-11-15T00:00:00Z'},
  }),
);

class _Source extends ProficiencyDataSource {
  _Source() : super(apiClient: ApiClient(enableLogging: false));

  Map<String, dynamic> eligibility = {
    'available': true,
    'reason': 'ready',
    'target_level': 'A2',
  };
  Object? startError;
  Object? submitError;
  bool emptyPaper = false;
  Map<String, String>? submitted;
  Map<String, dynamic>? paper;
  Map<String, dynamic> closed = const {};

  @override
  Future<Map<String, dynamic>> getLevelExamEligibility() async => eligibility;

  @override
  Future<Map<String, dynamic>> startLevelExam() async {
    if (startError != null) throw startError!;
    if (paper != null) return paper!;
    if (emptyPaper) {
      return {
        'attempt_id': 'att-1',
        'expires_at': '2026-11-15T10:00:00Z',
        'sections': [],
      };
    }
    return {
      'attempt_id': 'att-1',
      'expires_at': '2026-11-15T10:00:00Z',
      'answers': {'q1': 'right'},
      'sections': [
        {
          'level': 'A2',
          'questions': [
            {
              'id': 'q1',
              'prompt': 'p1',
              'options': ['right', 'wrong'],
            },
            {
              'id': 'q2',
              'prompt': 'p2',
              'options': ['right', 'wrong'],
            },
          ],
        },
        {
          'level': 'B1',
          'questions': [
            {
              'id': 'q3',
              'prompt': 'p3',
              'options': ['right', 'wrong'],
            },
          ],
        },
      ],
    };
  }

  @override
  Future<Map<String, dynamic>> getLevelExamResult(String attemptId) async =>
      closed;

  @override
  Future<Map<String, dynamic>> submitLevelExam(
    String attemptId,
    Map<String, String> answers,
  ) async {
    if (submitError != null) throw submitError!;
    submitted = answers;
    return {
      'passed': true,
      'result_level': 'B1',
      'certified_level': 'B1',
      'sections': [],
    };
  }
}

final _alreadyClosed = ApiErrorException(
  ErrorResponseEnvelope.fromJson({
    'error': {'code': 'CONFLICT', 'message': 'Exam already closed'},
    'meta': {'request_id': 'r', 'timestamp': '2026-11-15T00:00:00Z'},
  }),
);

Map<String, dynamic> _paper(String started, String expires) => {
  'attempt_id': 'att-1',
  'started_at': started,
  'expires_at': expires,
  'sections': [
    {
      'level': 'A2',
      'questions': [
        {
          'id': 'q1',
          'prompt': 'p1',
          'options': ['right', 'wrong'],
        },
      ],
    },
  ],
};

void main() {
  test('a paper the server already closed shows its result', () async {
    final source = _Source();
    final exam = LevelExamProvider(dataSource: source);
    await exam.start();
    source
      ..submitError = _alreadyClosed
      ..closed = {
        'attempt_id': 'att-1',
        'status': 'submitted',
        'result_level': 'B1',
        'sections': [
          {'level': 'A2', 'passed': true, 'hidden': false},
        ],
      };

    expect(await exam.submit(), isTrue);

    expect(exam.sitting, isFalse);
    expect(exam.result?['passed'], isTrue);
    expect(exam.result?['certified_level'], 'B1');
    expect(exam.result?['void'], isFalse);
  });

  test('a paper closed by the clock says so', () async {
    final source = _Source();
    final exam = LevelExamProvider(dataSource: source);
    await exam.start();
    source
      ..submitError = _alreadyClosed
      ..closed = {
        'status': 'expired',
        'result_level': null,
        'retry_at': '2026-11-16T10:00:00Z',
      };

    expect(await exam.submit(), isFalse);

    expect(exam.sitting, isFalse);
    expect(exam.result, isNull);
    expect(exam.blockedReason, 'expired');
    expect(exam.gate['retry_at'], '2026-11-16T10:00:00Z');
  });

  group('the deadline', () {
    test('of a new paper does not depend on this device\'s clock', () async {
      var now = DateTime.utc(2026, 11, 15, 12); // two hours ahead
      final source = _Source()
        ..paper = _paper('2026-11-15T10:00:00Z', '2026-11-15T10:10:00Z');
      final exam = LevelExamProvider(dataSource: source, now: () => now);
      await exam.loadEligibility();
      await exam.start();

      expect(exam.submitDue, isFalse);
      now = now.add(const Duration(minutes: 9));
      expect(exam.submitDue, isFalse);
      now = now.add(const Duration(minutes: 1));
      expect(exam.submitDue, isTrue);
      expect(exam.canSubmit, isTrue, reason: 'blank answers may go in');
    });

    test('of a resumed paper is not trusted to a clock already past it', () async {
      final source = _Source()
        ..eligibility = {'available': true, 'reason': 'in_progress'}
        ..paper = _paper('2026-11-15T10:00:00Z', '2026-11-15T10:10:00Z');
      final exam = LevelExamProvider(
        dataSource: source,
        now: () => DateTime.utc(2026, 11, 15, 12),
      );
      await exam.loadEligibility();
      await exam.start();

      expect(exam.submitDue, isFalse);
      expect(exam.canSubmit, isTrue);
    });
  });

  test('a refused gate is read from error.details, not the message', () async {
    final source = _Source()
      ..startError = _refusal({
        'reason': 'cooldown',
        'retry_at': '2026-11-16T10:00:00Z',
      });
    final exam = LevelExamProvider(dataSource: source);

    await exam.start();

    expect(exam.blockedReason, 'cooldown');
    expect(exam.gate['retry_at'], '2026-11-16T10:00:00Z');
    expect(exam.sitting, isFalse);
  });

  test('eligibility that is not available names its reason', () async {
    final source = _Source()
      ..eligibility = {
        'available': false,
        'reason': 'no_questions',
      };
    final exam = LevelExamProvider(dataSource: source);

    await exam.loadEligibility();

    expect(exam.ready, isFalse);
    expect(exam.blockedReason, 'no_questions');
  });

  test(
    'a sitting flattens the sections, resumes saved answers and submits them',
    () async {
      final source = _Source();
      final exam = LevelExamProvider(dataSource: source);

      await exam.loadEligibility();
      expect(exam.ready, isTrue);
      await exam.start();

      expect(exam.questions.map((q) => '${q.level}:${q.id}'), [
        'A2:q1',
        'A2:q2',
        'B1:q3',
      ]);
      expect(exam.answers, {'q1': 'right'});
      expect(exam.allAnswered, isFalse);

      exam.goTo(1);
      exam.answer('wrong');
      exam.goTo(2);
      exam.answer('right');
      expect(exam.allAnswered, isTrue);

      final promoted = await exam.submit();
      expect(promoted, isTrue);
      expect(source.submitted, {'q1': 'right', 'q2': 'wrong', 'q3': 'right'});
      expect(exam.sitting, isFalse);
      expect(exam.result?['certified_level'], 'B1');
    },
  );

  test('a paper with no questions is not a sitting', () async {
    final source = _Source()..emptyPaper = true;
    final exam = LevelExamProvider(dataSource: source);

    await exam.start();

    expect(exam.sitting, isFalse);
    expect(exam.blockedReason, 'no_questions');
  });

  test(
    'a submit the server refuses ends the sitting instead of trapping it',
    () async {
      final source = _Source();
      final exam = LevelExamProvider(dataSource: source);
      await exam.start();
      source.submitError = _refusal({'reason': 'expired'});

      final promoted = await exam.submit();

      expect(promoted, isFalse);
      expect(exam.sitting, isFalse);
      expect(exam.blockedReason, 'expired');
    },
  );

  test(
    'a submit that fails on the network keeps the sitting for a retry',
    () async {
      final source = _Source();
      final exam = LevelExamProvider(dataSource: source);
      await exam.start();
      source.submitError = StateError('offline');

      await exam.submit();

      expect(exam.sitting, isTrue);
      expect(exam.answers, isNotEmpty);
    },
  );
}
