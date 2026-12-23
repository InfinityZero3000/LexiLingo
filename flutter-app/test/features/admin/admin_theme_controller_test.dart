import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/admin/core/theme/admin_palette.dart';
import 'package:lexilingo_app/features/admin/core/theme/admin_theme_controller.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('AdminThemeController', () {
    setUp(() {
      SharedPreferences.setMockInitialValues({});
    });

    test('defaults to light mode and persists updates', () async {
      final controller = AdminThemeController();
      await controller.load();
      expect(controller.mode, ThemeMode.light);

      await controller.setMode(ThemeMode.dark);
      expect(controller.mode, ThemeMode.dark);

      final reloaded = AdminThemeController();
      await reloaded.load();
      expect(reloaded.mode, ThemeMode.dark);
    });

    test('toggle switches between light and dark', () async {
      final controller = AdminThemeController();
      await controller.toggle(Brightness.light);
      expect(controller.mode, ThemeMode.dark);

      await controller.toggle(Brightness.dark);
      expect(controller.mode, ThemeMode.light);
    });
  });

  for (final (name, theme) in [
    ('light', AdminTheme.light),
    ('dark', AdminTheme.dark),
  ]) {
    testWidgets('$name: sheets use the page surface and an off switch shows', (
      tester,
    ) async {
      final data = theme();
      final scheme = data.colorScheme;
      expect(scheme.surfaceContainerLow, scheme.surface);
      expect(scheme.surfaceContainerLowest, scheme.surface);
      final thumb = data.switchTheme.thumbColor!.resolve({})!;
      expect(
        (thumb.computeLuminance() -
                scheme.surfaceContainerHighest.computeLuminance())
            .abs(),
        greaterThan(0.1),
      );
    });
  }
}
