import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/admin/shared/widgets/admin_smart_fields.dart';

void main() {
  group('adminSlugify', () {
    test('normalizes Vietnamese diacritics and special characters', () {
      expect(
        adminSlugify('Ngữ pháp & Từ vựng cơ bản!'),
        'ngu-phap-tu-vung-co-ban',
      );
      expect(
        adminSlugify('Luyện nghe Đọc hiểu (B1/B2)'),
        'luyen-nghe-doc-hieu-b1-b2',
      );
      expect(adminSlugify('  Grammar   Rules  '), 'grammar-rules');
    });
  });

  group('AdminSmartFields widgets', () {
    testWidgets(
      'AdminColorPickerField updates controller when swatch is tapped',
      (tester) async {
        final controller = TextEditingController();
        await tester.pumpWidget(
          MaterialApp(
            home: Scaffold(
              body: AdminColorPickerField(controller: controller, label: 'Màu'),
            ),
          ),
        );

        expect(controller.text, isEmpty);
        await tester.tap(
          find.byTooltip('adminUi.smartFields.color.blue (#137FEC)'),
        );
        await tester.pump();
        expect(controller.text, '#137FEC');
      },
    );

    testWidgets(
      'AdminIconPickerField updates controller when preset chip is tapped',
      (tester) async {
        final controller = TextEditingController();
        await tester.pumpWidget(
          MaterialApp(
            home: Scaffold(
              body: AdminIconPickerField(
                controller: controller,
                label: 'Biểu tượng',
              ),
            ),
          ),
        );

        await tester.tap(find.text('adminUi.smartFields.icon.menu_book'));
        await tester.pump();
        expect(controller.text, 'menu_book');
      },
    );

    testWidgets(
      'AdminSuggestionTextField fills value and calls onSuggestionSelected',
      (tester) async {
        final controller = TextEditingController();
        String? picked;
        await tester.pumpWidget(
          MaterialApp(
            home: Scaffold(
              body: AdminSuggestionTextField(
                controller: controller,
                label: 'Tên',
                suggestions: const ['Grammar', 'Vocabulary'],
                onSuggestionSelected: (val) => picked = val,
              ),
            ),
          ),
        );

        await tester.tap(find.text('Grammar'));
        await tester.pump();
        expect(controller.text, 'Grammar');
        expect(picked, 'Grammar');
      },
    );

    testWidgets('AdminTagSuggestionField toggles comma-separated tags', (
      tester,
    ) async {
      final controller = TextEditingController(text: 'grammar');
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: AdminTagSuggestionField(
              controller: controller,
              label: 'Tags',
              suggestions: const ['grammar', 'b1', 'ielts'],
            ),
          ),
        ),
      );

      await tester.tap(find.text('b1'));
      await tester.pump();
      expect(controller.text, 'grammar, b1');

      await tester.tap(find.text('grammar'));
      await tester.pump();
      expect(controller.text, 'b1');
    });
  });
}
