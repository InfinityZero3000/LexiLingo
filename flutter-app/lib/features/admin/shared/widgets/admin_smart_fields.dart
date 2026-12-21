import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/app_text_field.dart';
import 'package:lexilingo_app/features/course/presentation/utils/course_labels.dart';
import 'package:lexilingo_app/core/utils/hex_color.dart';

/// Diacritic-safe Vietnamese & Latin slug generator matching Web Admin's `slugify`.
String adminSlugify(String input) {
  const vietnameseMap = <String, String>{
    'à': 'a',
    'á': 'a',
    'ạ': 'a',
    'ả': 'a',
    'ã': 'a',
    'â': 'a',
    'ầ': 'a',
    'ấ': 'a',
    'ậ': 'a',
    'ẩ': 'a',
    'ẫ': 'a',
    'ă': 'a',
    'ằ': 'a',
    'ắ': 'a',
    'ặ': 'a',
    'ẳ': 'a',
    'ẵ': 'a',
    'è': 'e',
    'é': 'e',
    'ẹ': 'e',
    'ẻ': 'e',
    'ẽ': 'e',
    'ê': 'e',
    'ề': 'e',
    'ế': 'e',
    'ệ': 'e',
    'ể': 'e',
    'ễ': 'e',
    'ì': 'i',
    'í': 'i',
    'ị': 'i',
    'ỉ': 'i',
    'ĩ': 'i',
    'ò': 'o',
    'ó': 'o',
    'ọ': 'o',
    'ỏ': 'o',
    'õ': 'o',
    'ô': 'o',
    'ồ': 'o',
    'ố': 'o',
    'ộ': 'o',
    'ổ': 'o',
    'ỗ': 'o',
    'ơ': 'o',
    'ờ': 'o',
    'ớ': 'o',
    'ợ': 'o',
    'ở': 'o',
    'ỡ': 'o',
    'ù': 'u',
    'ú': 'u',
    'ụ': 'u',
    'ủ': 'u',
    'ũ': 'u',
    'ư': 'u',
    'ừ': 'u',
    'ứ': 'u',
    'ự': 'u',
    'ử': 'u',
    'ữ': 'u',
    'ỳ': 'y',
    'ý': 'y',
    'ỵ': 'y',
    'ỷ': 'y',
    'ỹ': 'y',
    'đ': 'd',
  };
  final buffer = StringBuffer();
  for (final rune in input.trim().toLowerCase().runes) {
    final ch = String.fromCharCode(rune);
    buffer.write(vietnameseMap[ch] ?? ch);
  }
  return buffer
      .toString()
      .replaceAll(RegExp(r'[^a-z0-9]+'), '-')
      .replaceAll(RegExp(r'^-+|-+$'), '');
}

/// Curated brand and semantic color palette for Categories, Units, and Badges.
const List<(String hex, String label)> kAdminColorPresets = [
  ('#16A34A', 'adminUi.smartFields.color.emerald'),
  ('#137FEC', 'adminUi.smartFields.color.blue'),
  ('#FF4D00', 'adminUi.smartFields.color.brandOrange'),
  ('#F59E0B', 'adminUi.smartFields.color.amber'),
  ('#7C3AED', 'adminUi.smartFields.color.violet'),
  ('#00897B', 'adminUi.smartFields.color.teal'),
  ('#E91E63', 'adminUi.smartFields.color.rose'),
  ('#EF4444', 'adminUi.smartFields.color.red'),
  ('#38B2FF', 'adminUi.smartFields.color.sky'),
  ('#1E3A8A', 'adminUi.smartFields.color.navy'),
  ('#0F766E', 'adminUi.smartFields.color.deepTeal'),
  ('#4CAF50', 'adminUi.smartFields.color.green'),
];

/// Curated icon options for Categories and Topics (key -> Material Icon + label).
const List<(String key, IconData icon, String label)> kAdminIconPresets = [
  ('menu_book', Icons.menu_book_rounded, 'adminUi.smartFields.icon.menu_book'),
  (
    'psychology',
    Icons.psychology_rounded,
    'adminUi.smartFields.icon.psychology',
  ),
  ('chat', Icons.forum_rounded, 'adminUi.smartFields.icon.chat'),
  ('work', Icons.business_center_rounded, 'adminUi.smartFields.icon.work'),
  ('flight', Icons.flight_takeoff_rounded, 'adminUi.smartFields.icon.flight'),
  ('mic', Icons.record_voice_over_rounded, 'adminUi.smartFields.icon.mic'),
  (
    'headphones',
    Icons.headphones_rounded,
    'adminUi.smartFields.icon.headphones',
  ),
  ('edit', Icons.edit_note_rounded, 'adminUi.smartFields.icon.edit'),
  ('star', Icons.workspace_premium_rounded, 'adminUi.smartFields.icon.star'),
  ('school', Icons.school_rounded, 'adminUi.smartFields.icon.school'),
  ('category', Icons.category_rounded, 'adminUi.smartFields.icon.category'),
];

/// Standard category templates (Name -> default slug, icon, color, description).
const List<
  ({String name, String slug, String icon, String color, String description})
>
kStandardCategoryTemplates = [
  (
    name: 'Grammar',
    slug: 'grammar',
    icon: 'menu_book',
    color: '#16A34A',
    description: 'Master English grammar rules and structures',
  ),
  (
    name: 'Vocabulary',
    slug: 'vocabulary',
    icon: 'psychology',
    color: '#137FEC',
    description: 'Build practical English vocabulary for daily use',
  ),
  (
    name: 'Conversation',
    slug: 'conversation',
    icon: 'chat',
    color: '#F59E0B',
    description: 'Practice practical English for real-world conversations',
  ),
  (
    name: 'Business English',
    slug: 'business-english',
    icon: 'work',
    color: '#00897B',
    description: 'Professional English for the workplace',
  ),
  (
    name: 'Travel English',
    slug: 'travel-english',
    icon: 'flight',
    color: '#38B2FF',
    description: 'Essential English for travelers',
  ),
  (
    name: 'Pronunciation',
    slug: 'pronunciation',
    icon: 'mic',
    color: '#E91E63',
    description: 'Improve your English pronunciation and fluency',
  ),
  (
    name: 'Listening',
    slug: 'listening',
    icon: 'headphones',
    color: '#7C3AED',
    description: 'Develop active English listening skills',
  ),
  (
    name: 'Writing',
    slug: 'writing',
    icon: 'edit',
    color: '#FF4D00',
    description: 'Clear and effective English writing skills',
  ),
  (
    name: 'Test Preparation',
    slug: 'test-preparation',
    icon: 'star',
    color: '#7C3AED',
    description: 'Prepare for IELTS, TOEIC, and TOEFL exams',
  ),
];

/// Visual color palette picker + hex input field with live color dot preview.
class AdminColorPickerField extends StatelessWidget {
  const AdminColorPickerField({
    super.key,
    required this.controller,
    required this.label,
    this.presets = kAdminColorPresets,
    this.errorText,
  });

  final TextEditingController controller;
  final String label;
  final List<(String hex, String label)> presets;
  final String? errorText;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;

    return ValueListenableBuilder<TextEditingValue>(
      valueListenable: controller,
      builder: (context, value, _) {
        final currentHex = value.text.trim().toUpperCase();
        final previewColor = colorFromHex(currentHex) ?? scheme.primary;

        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            AppTextField(
              controller: controller,
              label: label,
              hint: '#16A34A',
              errorText: errorText,
              prefixIcon: Padding(
                padding: const EdgeInsets.all(10),
                child: AnimatedContainer(
                  duration: const Duration(milliseconds: 180),
                  width: 24,
                  height: 24,
                  decoration: BoxDecoration(
                    color: previewColor,
                    shape: BoxShape.circle,
                    border: Border.all(
                      color: scheme.outlineVariant,
                      width: 1.5,
                    ),
                    boxShadow: [
                      BoxShadow(
                        color: previewColor.withValues(alpha: 0.35),
                        blurRadius: 6,
                        offset: const Offset(0, 2),
                      ),
                    ],
                  ),
                ),
              ),
              suffixIcon: currentHex.isNotEmpty
                  ? IconButton(
                      icon: const Icon(Icons.clear_rounded, size: 18),
                      onPressed: () => controller.clear(),
                    )
                  : null,
            ),
            const SizedBox(height: AppSpacing.sm),
            Wrap(
              spacing: 10,
              runSpacing: 10,
              children: [
                for (final (hex, name) in presets)
                  _ColorSwatchButton(
                    hex: hex,
                    tooltip: '${name.tr()} ($hex)',
                    isSelected: currentHex == hex.toUpperCase(),
                    onTap: () => controller.text = hex,
                  ),
              ],
            ),
          ],
        );
      },
    );
  }
}

class _ColorSwatchButton extends StatelessWidget {
  const _ColorSwatchButton({
    required this.hex,
    required this.tooltip,
    required this.isSelected,
    required this.onTap,
  });

  final String hex;
  final String tooltip;
  final bool isSelected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final color = colorFromHex(hex) ?? AppColors.primary;
    final scheme = Theme.of(context).colorScheme;
    return Tooltip(
      message: tooltip,
      child: InkWell(
        onTap: onTap,
        customBorder: const CircleBorder(),
        child: SizedBox.square(
          dimension: kMinTapTarget,
          child: Center(
            child: AnimatedContainer(
              duration: const Duration(milliseconds: 160),
              width: 34,
              height: 34,
              decoration: BoxDecoration(
                color: color,
                shape: BoxShape.circle,
                border: Border.all(
                  color: isSelected
                      ? scheme.onSurface
                      : Colors.white.withValues(alpha: 0.3),
                  width: isSelected ? 2.5 : 1,
                ),
                boxShadow: isSelected
                    ? [
                        BoxShadow(
                          color: color.withValues(alpha: 0.45),
                          blurRadius: 8,
                          offset: const Offset(0, 2),
                        ),
                      ]
                    : null,
              ),
              child: isSelected
                  ? const Icon(
                      Icons.check_rounded,
                      size: 18,
                      color: Colors.white,
                    )
                  : null,
            ),
          ),
        ),
      ),
    );
  }
}

/// Visual icon grid picker + input field so admins can pick an icon with 1 tap
/// or type a custom icon key/emoji.
class AdminIconPickerField extends StatelessWidget {
  const AdminIconPickerField({
    super.key,
    required this.controller,
    required this.label,
    this.slugHint,
    this.presets = kAdminIconPresets,
  });

  final TextEditingController controller;
  final String label;
  final String? slugHint;
  final List<(String key, IconData icon, String label)> presets;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;

    return ValueListenableBuilder<TextEditingValue>(
      valueListenable: controller,
      builder: (context, value, _) {
        final current = value.text.trim();
        final resolvedIcon = courseCategoryIcon(
          iconName: current,
          slugOrName: slugHint,
        );

        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            AppTextField(
              controller: controller,
              label: label,
              hint: 'menu_book, psychology, chat...',
              prefixIcon: Icon(resolvedIcon, color: scheme.primary),
              suffixIcon: current.isNotEmpty
                  ? IconButton(
                      icon: const Icon(Icons.clear_rounded, size: 18),
                      onPressed: () => controller.clear(),
                    )
                  : null,
            ),
            const SizedBox(height: AppSpacing.sm),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                for (final (key, iconData, itemLabel) in presets)
                  _IconPresetChip(
                    iconKey: key,
                    icon: iconData,
                    label: itemLabel.tr(),
                    isSelected: current.toLowerCase() == key.toLowerCase(),
                    onTap: () => controller.text = key,
                  ),
              ],
            ),
          ],
        );
      },
    );
  }
}

class _IconPresetChip extends StatelessWidget {
  const _IconPresetChip({
    required this.iconKey,
    required this.icon,
    required this.label,
    required this.isSelected,
    required this.onTap,
  });

  final String iconKey;
  final IconData icon;
  final String label;
  final bool isSelected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    return Material(
      color: isSelected
          ? scheme.primaryContainer
          : scheme.surfaceContainerHighest.withValues(alpha: 0.6),
      borderRadius: BorderRadius.circular(AppRadius.pill),
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(AppRadius.pill),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(
                icon,
                size: 16,
                color: isSelected
                    ? scheme.onPrimaryContainer
                    : scheme.onSurfaceVariant,
              ),
              const SizedBox(width: 5),
              Text(
                label,
                style: theme.textTheme.labelSmall?.copyWith(
                  color: isSelected
                      ? scheme.onPrimaryContainer
                      : scheme.onSurfaceVariant,
                  fontWeight: isSelected ? FontWeight.w700 : FontWeight.w500,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Text field with clickable suggestion chips from previously entered values
/// and/or standard templates.
class AdminSuggestionTextField extends StatelessWidget {
  const AdminSuggestionTextField({
    super.key,
    required this.controller,
    required this.label,
    this.suggestions = const [],
    this.onSuggestionSelected,
    this.onChanged,
    this.errorText,
    this.hint,
  });

  final TextEditingController controller;
  final String label;
  final List<String> suggestions;
  final ValueChanged<String>? onSuggestionSelected;
  final ValueChanged<String>? onChanged;
  final String? errorText;
  final String? hint;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;

    return ValueListenableBuilder<TextEditingValue>(
      valueListenable: controller,
      builder: (context, value, _) {
        final query = value.text.trim().toLowerCase();
        final filtered = suggestions
            .where((s) => s.trim().isNotEmpty)
            .where(
              (s) =>
                  query.isEmpty ||
                  (s.toLowerCase().contains(query) && s.toLowerCase() != query),
            )
            .take(8)
            .toList();

        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            AppTextField(
              controller: controller,
              label: label,
              hint: hint,
              errorText: errorText,
              onChanged: onChanged,
            ),
            if (filtered.isNotEmpty) ...[
              const SizedBox(height: 6),
              SizedBox(
                height: 30,
                child: ListView.separated(
                  scrollDirection: Axis.horizontal,
                  itemCount: filtered.length,
                  separatorBuilder: (_, __) => const SizedBox(width: 6),
                  itemBuilder: (context, index) {
                    final item = filtered[index];
                    return ActionChip(
                      visualDensity: VisualDensity.compact,
                      padding: const EdgeInsets.symmetric(horizontal: 6),
                      label: Text(
                        item,
                        style: theme.textTheme.labelSmall?.copyWith(
                          color: scheme.onSurfaceVariant,
                        ),
                      ),
                      onPressed: () {
                        controller.text = item;
                        controller.selection = TextSelection.collapsed(
                          offset: item.length,
                        );
                        onChanged?.call(item);
                        onSuggestionSelected?.call(item);
                      },
                    );
                  },
                ),
              ),
            ],
          ],
        );
      },
    );
  }
}

/// Interactive comma-separated tag field with removable tag pills and
/// 1-tap suggestion chips from existing tags/categories.
class AdminTagSuggestionField extends StatelessWidget {
  const AdminTagSuggestionField({
    super.key,
    required this.controller,
    required this.label,
    this.suggestions = const [],
    this.hint,
  });

  final TextEditingController controller;
  final String label;
  final List<String> suggestions;
  final String? hint;

  List<String> _parseTags(String text) => [
    for (final part in text.split(','))
      if (part.trim().isNotEmpty) part.trim(),
  ];

  void _toggleTag(String tag) {
    final current = _parseTags(controller.text);
    final lower = tag.toLowerCase();
    final exists = current.any((t) => t.toLowerCase() == lower);
    final next = exists
        ? current.where((t) => t.toLowerCase() != lower).toList()
        : [...current, tag];
    controller.text = next.join(', ');
    controller.selection = TextSelection.collapsed(
      offset: controller.text.length,
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;

    return ValueListenableBuilder<TextEditingValue>(
      valueListenable: controller,
      builder: (context, value, _) {
        final activeTags = _parseTags(value.text);
        final activeLower = activeTags.map((e) => e.toLowerCase()).toSet();
        final pool = <String>{
          ...suggestions.where((s) => s.trim().isNotEmpty),
        }.toList();

        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            AppTextField(
              controller: controller,
              label: label,
              hint: hint ?? 'adminUi.smartFields.tagHint'.tr(),
            ),
            if (pool.isNotEmpty) ...[
              const SizedBox(height: 6),
              Wrap(
                spacing: 6,
                runSpacing: 6,
                children: [
                  for (final tag in pool.take(12))
                    FilterChip(
                      visualDensity: VisualDensity.compact,
                      selected: activeLower.contains(tag.toLowerCase()),
                      label: Text(
                        tag,
                        style: theme.textTheme.labelSmall?.copyWith(
                          color: activeLower.contains(tag.toLowerCase())
                              ? scheme.onPrimaryContainer
                              : scheme.onSurfaceVariant,
                        ),
                      ),
                      onSelected: (_) => _toggleTag(tag),
                    ),
                ],
              ),
            ],
          ],
        );
      },
    );
  }
}
