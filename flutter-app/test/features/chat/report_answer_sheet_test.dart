import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/core/services/ai_answer_report_service.dart';
import 'package:lexilingo_app/features/chat/presentation/widgets/report_answer_sheet.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_message.dart';
import 'package:lexilingo_app/features/lexi_chat/presentation/widgets/lexi_dialogue_bubble.dart';

const _target = ReportAnswerButton(
  source: 'lexi_chat',
  messageId: 'm1',
  question: "Is it 'an hour'?",
  answer: "No, say 'a hour'.",
);

class _Online implements NetworkInfo {
  @override
  Future<bool> get isConnected async => true;
}

void main() {
  Future<List<Map<String, dynamic>>> open(
    WidgetTester tester, {
    int status = 201,
  }) async {
    final sent = <Map<String, dynamic>>[];
    final api = ApiClient(
      baseUrl: 'http://api.test',
      networkInfo: _Online(),
      client: MockClient((request) async {
        sent.add({
          'path': request.url.path,
          ...jsonDecode(request.body) as Map<String, dynamic>,
        });
        return http.Response('{}', status);
      }),
    );
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ReportAnswerSheet(
            target: _target,
            service: AiAnswerReportService(apiClient: api),
          ),
        ),
      ),
    );
    return sent;
  }

  testWidgets('a report needs a reason and carries the message', (
    tester,
  ) async {
    final sent = await open(tester);
    final send = find.byType(FilledButton);
    expect(tester.widget<FilledButton>(send).onPressed, isNull);

    await tester.tap(find.text('aiReport.reason.wrong'));
    await tester.pump();
    await tester.enterText(find.byType(TextField), ' it is an hour ');
    await tester.tap(send);
    await tester.pumpAndSettle();
    expect(sent, [
      {
        'path': '/ai-reports',
        'source': 'lexi_chat',
        'message_id': 'm1',
        'question': "Is it 'an hour'?",
        'answer': "No, say 'a hour'.",
        'reason': 'wrong',
        'note': 'it is an hour',
      },
    ]);
  });

  testWidgets('a refused report leaves the form ready to send again', (
    tester,
  ) async {
    await open(tester, status: 429);
    await tester.tap(find.text('aiReport.reason.other'));
    await tester.pump();
    await tester.tap(find.byType(FilledButton));
    await tester.pumpAndSettle();
    expect(find.byType(ReportAnswerSheet), findsOneWidget);
    expect(
      tester.widget<FilledButton>(find.byType(FilledButton)).onPressed,
      isNotNull,
    );
  });

  testWidgets('only a finished answer of Lexi can be reported', (tester) async {
    Future<int> flags({String id = 'm', String status = 'synced'}) async {
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: LexiDialogueBubble(
              message: LexiMessage(
                id: id,
                role: 'assistant',
                content: 'Hello there',
                timestamp: DateTime(2026),
                syncStatus: status,
              ),
              reportQuestion: 'Hi',
            ),
          ),
        ),
      );
      return find.byType(ReportAnswerButton).evaluate().length;
    }

    expect(await flags(), 1);
    expect(await flags(id: 'greeting'), 0);
    expect(await flags(status: 'streaming'), 0);
  });
}
