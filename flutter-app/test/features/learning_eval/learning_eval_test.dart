import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/response_models.dart';
import 'package:lexilingo_app/features/learning_eval/data/learning_eval_data_source.dart';
import 'package:lexilingo_app/features/learning_eval/presentation/pages/learning_eval_page.dart';
import 'package:lexilingo_app/features/learning_eval/presentation/providers/learning_eval_provider.dart';
import 'package:lexilingo_app/features/learning_eval/presentation/widgets/learning_eval_home_card.dart';
import 'package:provider/provider.dart';

ApiErrorException _refusal(String reason) => ApiErrorException(
  ErrorResponseEnvelope(
    error: ErrorDetail(
      code: 'HTTP_410',
      message: 'refused',
      details: {'reason': reason},
    ),
    meta: RequestMeta.fromJson(const {
      'request_id': 'r',
      'timestamp': '2026-01-01T00:00:00Z',
    }),
  ),
);

/// Plays the server: holds the phase and answers like the backend would.
class _Server extends LearningEvalDataSource {
  _Server(this.phase) : super(apiClient: ApiClient(enableLogging: false));

  String phase;
  bool papersReady = true;
  Map<String, String>? submitted;
  String? consentedWith;
  String? withdrawScope;
  final practiceAnswers = <String>[];
  Object? submitError;

  Map<String, dynamic> _status() => {
    'phase': phase,
    'papers_ready': papersReady,
    'consent_version': '2026-12-v1',
    'post_opens_at': '2026-12-09T09:00:00Z',
    'practice': {'answered': 0, 'due_now': 1},
    'pre': {'score_pct': 50},
    'post': {'score_pct': 80},
  };

  @override
  Future<Map<String, dynamic>> status() async => _status();

  @override
  Future<Map<String, dynamic>> consent(String version) async {
    consentedWith = version;
    phase = 'pre';
    return _status();
  }

  @override
  Future<Map<String, dynamic>> withdraw(String scope) async {
    withdrawScope = scope;
    phase = 'withdrawn';
    return _status();
  }

  @override
  Future<Map<String, dynamic>> start(String form) async => {
    'attempt_id': 'a1',
    'form': form,
    'expires_at': DateTime.now()
        .add(const Duration(minutes: 30))
        .toUtc()
        .toIso8601String(),
    'answers': <String, dynamic>{},
    'questions': [
      {
        'id': 'q1',
        'type': 'multiple_choice',
        'prompt': 'Pick one ___',
        'options': ['a', 'an'],
      },
      {'id': 'q2', 'type': 'typed', 'prompt': 'dead___', 'options': []},
    ],
  };

  @override
  Future<Map<String, dynamic>> submit(
    String attemptId,
    Map<String, String> answers,
  ) async {
    if (submitError != null) throw submitError!;
    submitted = answers;
    phase = 'practice';
    return {
      'attempt_id': attemptId,
      'form': 'pre',
      'score_pct': 50,
      'answers_revealed': false,
      'status_after': _status(),
    };
  }

  @override
  Future<Map<String, dynamic>> nextPractice() async => {
    'item': {
      'id': 'grammar.articles#2',
      'type': 'typed',
      'prompt': 'He is ___ honest teacher.',
      'options': [],
    },
    'next_due_at': null,
  };

  @override
  Future<Map<String, dynamic>> answerPractice(
    String itemId,
    String answer,
  ) async {
    practiceAnswers.add('$itemId=$answer');
    return {
      'correct': answer == 'an',
      'correct_answer': 'an',
      'explanation': 'silent h',
    };
  }
}

Future<void> _pump(WidgetTester tester, _Server server) async {
  tester.view.physicalSize = const Size(600, 1000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    ChangeNotifierProvider(
      create: (_) => LearningEvalProvider(dataSource: server),
      child: const MaterialApp(home: LearningEvalPage()),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('joining needs the box ticked and sends the shown consent version', (
    tester,
  ) async {
    final server = _Server('consent');
    await _pump(tester, server);

    final join = find.widgetWithText(FilledButton, 'learningEval.consentJoin');
    expect(tester.widget<FilledButton>(join).onPressed, isNull);

    await tester.tap(find.byType(Checkbox));
    await tester.pump();
    await tester.tap(join);
    await tester.pumpAndSettle();

    expect(server.consentedWith, '2026-12-v1');
    expect(find.text('learningEval.preTitle'), findsOneWidget);
  });

  testWidgets('a paper mixes choices and typing; submit waits for every answer', (
    tester,
  ) async {
    final server = _Server('pre');
    await _pump(tester, server);
    await tester.tap(find.text('learningEval.startPaper'));
    await tester.pumpAndSettle();

    await tester.tap(find.text('an'));
    await tester.pump();
    await tester.tap(find.text('learningEval.next'));
    await tester.pumpAndSettle();
    expect(find.text('dead___'), findsOneWidget);

    final submit = find.widgetWithText(FilledButton, 'learningEval.submit');
    expect(tester.widget<FilledButton>(submit).onPressed, isNull);

    await tester.enterText(find.byType(TextField), '  line ');
    await tester.pump();
    await tester.tap(submit);
    await tester.pumpAndSettle();

    expect(server.submitted, {'q1': 'an', 'q2': 'line'});
    // the Pre result shows a score but never the answers
    expect(find.text('learningEval.preSubmitted'), findsOneWidget);
    expect(find.byIcon(Icons.cancel_rounded), findsNothing);
  });

  testWidgets('going back keeps a typed answer', (tester) async {
    await _pump(tester, _Server('pre'));
    await tester.tap(find.text('learningEval.startPaper'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('learningEval.next'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'line');
    await tester.tap(find.text('learningEval.previous'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('learningEval.next'));
    await tester.pumpAndSettle();
    expect(find.widgetWithText(TextField, 'line'), findsOneWidget);
  });

  testWidgets('a lapsed sitting ends the paper and reloads the phase', (
    tester,
  ) async {
    final server = _Server('pre')..submitError = _refusal('expired');
    await _pump(tester, server);
    await tester.tap(find.text('learningEval.startPaper'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('a'));
    await tester.tap(find.text('learningEval.next'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'x');
    await tester.pump();
    server.phase = 'void';
    await tester.tap(find.text('learningEval.submit'));
    await tester.pumpAndSettle();
    expect(find.text('learningEval.voidBody'), findsOneWidget);
  });

  testWidgets('practice checks an answer and explains it', (tester) async {
    final server = _Server('practice');
    await _pump(tester, server);
    expect(find.text('He is ___ honest teacher.'), findsOneWidget);

    await tester.enterText(find.byType(TextField), 'a');
    await tester.pump();
    await tester.tap(find.text('learningEval.check'));
    await tester.pumpAndSettle();

    expect(server.practiceAnswers, ['grammar.articles#2=a']);
    expect(find.text('learningEval.wrong'), findsOneWidget);
    expect(find.text('silent h'), findsOneWidget);
  });

  testWidgets('withdrawing asks twice and sends the chosen scope', (tester) async {
    final server = _Server('practice');
    await _pump(tester, server);
    await tester.tap(find.text('learningEval.withdraw'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('learningEval.withdrawConfirm'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('learningEval.deleteKeep'));
    await tester.pumpAndSettle();
    expect(server.withdrawScope, 'stop');
    expect(find.text('learningEval.withdrawnBody'), findsOneWidget);
  });

  group('home card', () {
    Future<void> pumpCard(WidgetTester tester, _Server server) async {
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(body: LearningEvalHomeCard(dataSource: server)),
        ),
      );
      await tester.pumpAndSettle();
    }

    testWidgets('invites a learner who has not joined', (tester) async {
      await pumpCard(tester, _Server('consent'));
      expect(find.text('learningEval.cardInviteTitle'), findsOneWidget);
    });

    testWidgets('stays hidden until the papers are seeded', (tester) async {
      await pumpCard(tester, _Server('consent')..papersReady = false);
      expect(find.byType(InkWell), findsNothing);
    });

    testWidgets('stays hidden when there is nothing to do', (tester) async {
      for (final phase in ['wait', 'done', 'withdrawn', 'void']) {
        await pumpCard(tester, _Server(phase));
        expect(find.byType(InkWell), findsNothing, reason: phase);
      }
    });
  });
}
