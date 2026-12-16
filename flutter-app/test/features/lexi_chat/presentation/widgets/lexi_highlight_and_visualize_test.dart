import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/chat/presentation/widgets/markdown_message_content.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_message.dart';
import 'package:lexilingo_app/features/lexi_chat/presentation/widgets/lexi_dialogue_bubble.dart';
import 'package:lexilingo_app/features/lexi_chat/presentation/widgets/lexi_highlight_sheet.dart';

void main() {
  testWidgets(
    'tapping a highlighted term in LexiDialogueBubble opens LexiHighlightSheet and sends visualize prompt',
    (tester) async {
      String? sentPrompt;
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

      expect(sentPrompt, isNotNull);
      expect(sentPrompt, contains('"likes"'));
      expect(sentPrompt, contains('grammar formula or comparison card'));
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
                onAskLexi: (_) {},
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
}
