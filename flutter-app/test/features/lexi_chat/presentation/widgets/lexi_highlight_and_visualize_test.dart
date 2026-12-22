import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/chat/presentation/widgets/markdown_message_content.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_message.dart';
import 'package:lexilingo_app/features/lexi_chat/presentation/widgets/lexi_dialogue_bubble.dart';
import 'package:lexilingo_app/features/lexi_chat/presentation/widgets/lexi_highlight_sheet.dart';

void main() {
  testWidgets(
    'tapping a highlighted term in LexiDialogueBubble opens LexiHighlightSheet and draws the card in it',
    (tester) async {
      String? sentPrompt;
      String? requestedFocus;
      var visualizeTaps = 0;
      final message = LexiMessage(
        id: 'msg-1',
        role: 'assistant',
        content:
            'Great! Go to the **Learn** tab.\n'
            '• I / You / We / They **like**\n'
            '• He / She / It **likes**',
        timestamp: DateTime(2026, 12, 15),
      );

      await tester.pumpWidget(
        MaterialApp(
          theme: AppTheme.darkTheme,
          home: Scaffold(
            body: SingleChildScrollView(
              child: LexiDialogueBubble(
                message: message,
                onAskLexi: (prompt) => sentPrompt = prompt,
                onVisualizeTap: () => visualizeTaps++,
                onVisualizeTerm: (text, {String? focus}) async {
                  requestedFocus = focus;
                  return '```grammar\ntitle: Likes card\n'
                      'formula: [She] + [likes]\nright: She likes tea.\n```';
                },
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();

      // Highlighted words render as bright interactive pills.
      expect(find.byType(MarkdownHighlightPill), findsNWidgets(3));
      // Plain-text rule bubble offers the Visualize chip.
      expect(find.text('lexiChat.visualizeButton'), findsOneWidget);

      await tester.tap(find.text('lexiChat.visualizeButton'));
      expect(visualizeTaps, 1);
      expect(sentPrompt, isNull);

      // Tap the highlighted "likes" pill.
      await tester.tap(find.text('likes'));
      await tester.pumpAndSettle();

      expect(find.byType(LexiHighlightSheet), findsOneWidget);
      expect(find.text('lexiChat.highlightSaveWordAction'), findsNothing);
      expect(
        find.textContaining('He / She / It', findRichText: true),
        findsWidgets,
      );

      // Tap primary "Explain & visualize" CTA in the sheet.
      await tester.tap(find.text('lexiChat.highlightVisualizeAction'));
      await tester.pumpAndSettle();

      expect(requestedFocus, 'likes');
      expect(sentPrompt, isNull);
      expect(find.byType(LexiHighlightSheet), findsOneWidget);
      expect(find.text('Likes card'), findsOneWidget);
    },
  );

  testWidgets(
    'Visualize chip is hidden once message already contains a visual card',
    (tester) async {
      final visualMessage = LexiMessage(
        id: 'msg-2',
        role: 'assistant',
        content:
            'Here is the pattern:\n'
            '```grammar\n'
            'title: Present Simple\n'
            'formula: [He / She / It] + [likes]\n'
            'right: She **likes** music.\n'
            '```',
        timestamp: DateTime(2026, 12, 15),
      );

      await tester.pumpWidget(
        MaterialApp(
          theme: AppTheme.lightTheme,
          home: Scaffold(
            body: SingleChildScrollView(
              child: LexiDialogueBubble(
                message: visualMessage,
                onVisualizeTap: () {},
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('Present Simple'), findsOneWidget);
      expect(find.text('lexiChat.visualizeButton'), findsNothing);
    },
  );

  testWidgets(
    'the fetched card shows under the message and replaces the chip',
    (tester) async {
      Widget host({String? card, bool busy = false}) => MaterialApp(
        theme: AppTheme.lightTheme,
        home: Scaffold(
          body: SingleChildScrollView(
            child: LexiDialogueBubble(
              message: LexiMessage(
                id: 'msg-3',
                role: 'assistant',
                content: 'She **likes** tea.',
                timestamp: DateTime(2026, 12, 22),
              ),
              onVisualizeTap: () {},
              visualCard: card,
              isVisualizing: busy,
            ),
          ),
        ),
      );

      await tester.pumpWidget(host(busy: true));
      expect(find.byType(AppLoader), findsOneWidget);

      await tester.pumpWidget(
        host(
          card:
              '```grammar\ntitle: Third person -s\n'
              'formula: [She] + [likes]\nright: She likes tea.\n```',
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Third person -s'), findsOneWidget);
      expect(find.text('lexiChat.visualizeButton'), findsNothing);
    },
  );
}
