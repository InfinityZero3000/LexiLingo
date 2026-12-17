import 'package:flutter/material.dart';
import 'package:flutter_markdown/flutter_markdown.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:markdown/markdown.dart' as md;
import 'package:url_launcher/url_launcher.dart';

import 'chat_rich_blocks.dart';

/// High-contrast highlight palette for `**bold**` and `*italic*` runs in AI
/// tutor bubbles, avoiding muddy yellow-on-navy alpha blending in dark mode.
@immutable
class ChatHighlightPalette {
  final Color strongFill;
  final Color strongBorder;
  final Color strongText;
  final Color emFill;
  final Color emBorder;
  final Color emText;

  const ChatHighlightPalette({
    required this.strongFill,
    required this.strongBorder,
    required this.strongText,
    required this.emFill,
    required this.emBorder,
    required this.emText,
  });

  factory ChatHighlightPalette.forBrightness(bool isDark) {
    if (isDark) {
      return ChatHighlightPalette(
        // Opaque warm honey-gold surface so dark navy bubbles never turn it
        // into muddy olive, paired with bright sunlight cream text (>8:1).
        strongFill: const Color(0xFF564310),
        strongBorder: AppColors.accentYellow.withValues(alpha: 0.72),
        strongText: const Color(0xFFFFF6C2),
        emFill: const Color(0xFF144557),
        emBorder: AppColors.primaryDarkMode.withValues(alpha: 0.55),
        emText: const Color(0xFFC8FFFF),
      );
    }
    return ChatHighlightPalette(
      strongFill: const Color(0xFFFFECB3),
      strongBorder: const Color(0xFFF59E0B).withValues(alpha: 0.6),
      strongText: const Color(0xFF3D2500),
      emFill: const Color(0xFFE0F2FE),
      emBorder: AppColors.primary.withValues(alpha: 0.45),
      emText: const Color(0xFF0A447A),
    );
  }
}

/// Widget for rendering markdown content in AI messages.
///
/// Supports GFM tables plus fenced `chart`, `callout`, `vocab`, `fix`,
/// `steps`, `grammar`, and `compare` blocks rendered as visual cards — see
/// [splitChatBlocks].
class MarkdownMessageContent extends StatelessWidget {
  final String content;
  final bool isDark;
  final bool selectable;

  /// Overrides the base paragraph style (font size/height/color). Other
  /// styles (headings, code, table, ...) still derive from [Theme].
  final TextStyle? baseTextStyle;

  /// Background highlight applied to **bold** / *italic* runs, if desired.
  final Color? highlightColor;

  /// Optional tap callback for highlighted (`**bold**` / `*italic*`) terms.
  /// When provided (with [selectable] false), each highlighted run renders as
  /// an interactive pill that opens contextual explanation/actions on tap.
  final ValueChanged<String>? onHighlightTap;

  /// When set, `vocab` cards get a "save word" button tagged with this source.
  final String? saveSourceType;
  final String? saveSourceReference;

  const MarkdownMessageContent({
    super.key,
    required this.content,
    required this.isDark,
    this.selectable = true,
    this.baseTextStyle,
    this.highlightColor,
    this.onHighlightTap,
    this.saveSourceType,
    this.saveSourceReference,
  });

  @override
  Widget build(BuildContext context) {
    final segments = splitChatBlocks(content);
    if (segments.length == 1 && segments.first.kind == null) {
      return _markdown(context, segments.first.markdown!);
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (final s in segments)
          s.kind == null
              ? _markdown(context, s.markdown!)
              : buildChatBlock(
                  s,
                  saveSource: saveSourceType == null
                      ? null
                      : (type: saveSourceType!, ref: saveSourceReference),
                ),
      ],
    );
  }

  Widget _markdown(BuildContext context, String data) {
    final theme = Theme.of(context);
    final p = baseTextStyle ?? theme.textTheme.bodyMedium;
    final hasHighlights = highlightColor != null || onHighlightTap != null;
    final palette = ChatHighlightPalette.forBrightness(isDark);

    // Inline WidgetSpan pills require Text.rich (selectable: false). When
    // selectable is true, SelectableText.rich cannot host WidgetSpans, so we
    // fall back to bright high-contrast TextStyle highlights.
    final useInlinePillBuilders = hasHighlights && !selectable;

    return MarkdownBody(
      data: data,
      selectable: selectable,
      builders: useInlinePillBuilders
          ? <String, MarkdownElementBuilder>{
              'strong': _HighlightSpanBuilder(
                fill: palette.strongFill,
                border: palette.strongBorder,
                textColor: palette.strongText,
                fontWeight: FontWeight.w700,
                fontStyle: FontStyle.normal,
                baseStyle: p,
                onTap: onHighlightTap,
              ),
              'em': _HighlightSpanBuilder(
                fill: palette.emFill,
                border: palette.emBorder,
                textColor: palette.emText,
                fontWeight: FontWeight.w600,
                fontStyle: FontStyle.italic,
                baseStyle: p,
                onTap: onHighlightTap,
              ),
            }
          : const <String, MarkdownElementBuilder>{},
      // fromTheme() fills in every style (table, checkbox, ...) with sane
      // defaults; the bare MarkdownStyleSheet() constructor leaves them
      // null, which flutter_markdown force-unwraps and crashes on for
      // tables specifically.
      styleSheet: MarkdownStyleSheet.fromTheme(theme).copyWith(
        p: p,
        h1: theme.textTheme.headlineLarge?.copyWith(
          fontWeight: FontWeight.bold,
        ),
        h2: theme.textTheme.headlineMedium?.copyWith(
          fontWeight: FontWeight.bold,
        ),
        h3: theme.textTheme.headlineSmall?.copyWith(
          fontWeight: FontWeight.bold,
        ),

        a: (p ?? const TextStyle()).copyWith(
          color: AppColorRoles.primary(isDark),
          decoration: TextDecoration.underline,
        ),

        code: Theme.of(context).textTheme.bodyMedium?.copyWith(
          backgroundColor: isDark
              ? AppColors.surfaceDarkInk
              : AppColors.grey100,
          color: isDark ? AppColors.primaryDarkModeSoft : AppColors.primaryDark,
          fontFamily: 'monospace',
        ),
        codeblockDecoration: BoxDecoration(
          color: isDark ? AppColors.surfaceDarkInk : AppColors.grey100,
          borderRadius: BorderRadius.circular(AppRadius.sm),
          border: Border.all(
            color: isDark ? AppColors.borderDarkSoft : AppColors.grey200,
          ),
        ),
        codeblockPadding: const EdgeInsets.all(AppSpacing.md),

        listBullet: (p ?? const TextStyle()).copyWith(
          fontWeight: FontWeight.bold,
        ),

        blockquoteDecoration: BoxDecoration(
          color: AppColorRoles.primary(isDark).withValues(alpha: 0.1),
          borderRadius: BorderRadius.circular(6),
          border: Border(
            left: BorderSide(
              color: AppColorRoles.primary(isDark),
              width: 4,
            ),
          ),
        ),
        blockquotePadding: const EdgeInsets.all(AppSpacing.md),

        em: !hasHighlights
            ? const TextStyle(fontStyle: FontStyle.italic)
            : (p ?? const TextStyle()).copyWith(
                fontStyle: FontStyle.italic,
                fontWeight: FontWeight.w600,
                color: palette.emText,
                backgroundColor: palette.emFill,
              ),
        strong: !hasHighlights
            ? const TextStyle(fontWeight: FontWeight.bold)
            : (p ?? const TextStyle()).copyWith(
                fontWeight: FontWeight.w700,
                color: palette.strongText,
                backgroundColor: palette.strongFill,
              ),

        // Tables — for comparisons ("so sánh X vs Y"). IntrinsicColumnWidth
        // is what makes flutter_markdown wrap the table in a horizontal
        // scroll view, which mobile-width bubbles need.
        tableHead: (p ?? const TextStyle()).copyWith(
          fontWeight: FontWeight.w700,
          color: isDark ? AppColors.primaryDarkModeSoft : AppColors.primaryDark,
        ),
        tableBody: p,
        tableCellsDecoration: BoxDecoration(
          color: isDark
              ? AppColors.surfaceDarkCard.withValues(alpha: 0.55)
              : AppColors.surfaceLight,
        ),
        tableBorder: TableBorder.all(
          color: isDark ? AppColors.borderDarkSoft : AppColors.grey300,
          width: 1,
          borderRadius: BorderRadius.circular(AppRadius.sm),
        ),
        tableColumnWidth: const IntrinsicColumnWidth(),
        tableCellsPadding: const EdgeInsets.symmetric(
          horizontal: 12,
          vertical: 8,
        ),
      ),
      onTapLink: (text, href, title) {
        if (href != null) {
          _launchURL(href);
        }
      },
    );
  }

  Future<void> _launchURL(String url) async {
    final uri = Uri.parse(url);
    if (await canLaunchUrl(uri)) {
      await launchUrl(uri, mode: LaunchMode.externalApplication);
    }
  }
}

/// Renders `<strong>` / `<em>` runs as bright rounded inline pills wrapped in
/// `Text.rich(WidgetSpan(...))` so `flutter_markdown` merges them into the
/// surrounding paragraph's `RichText` flow without breaking line-wrapping.
class _HighlightSpanBuilder extends MarkdownElementBuilder {
  final Color fill;
  final Color border;
  final Color textColor;
  final FontWeight fontWeight;
  final FontStyle fontStyle;
  final TextStyle? baseStyle;
  final ValueChanged<String>? onTap;

  _HighlightSpanBuilder({
    required this.fill,
    required this.border,
    required this.textColor,
    required this.fontWeight,
    required this.fontStyle,
    this.baseStyle,
    this.onTap,
  });

  @override
  Widget? visitElementAfterWithContext(
    BuildContext context,
    md.Element element,
    TextStyle? preferredStyle,
    TextStyle? parentStyle,
  ) {
    // Only replace simple text elements so nested tags (`***bold italic***`)
    // fall back cleanly to stylesheet spans without duplicating children.
    final children = element.children;
    if (children == null ||
        children.length != 1 ||
        children.first is! md.Text) {
      return null;
    }

    final text = element.textContent.replaceAll(RegExp(r'\s+'), ' ').trim();
    if (text.isEmpty) return null;

    final effectiveStyle = (parentStyle ?? baseStyle ?? const TextStyle())
        .copyWith(
          color: textColor,
          fontWeight: fontWeight,
          fontStyle: fontStyle,
          height: 1.25,
        );

    return Text.rich(
      TextSpan(
        children: [
          WidgetSpan(
            alignment: PlaceholderAlignment.middle,
            child: MarkdownHighlightPill(
              text: text,
              fill: fill,
              border: border,
              style: effectiveStyle,
              onTap: onTap == null ? null : () => onTap!(text),
            ),
          ),
        ],
      ),
    );
  }
}

/// Luminous rounded highlight pill inside AI chat messages.
class MarkdownHighlightPill extends StatelessWidget {
  final String text;
  final Color fill;
  final Color border;
  final TextStyle style;
  final VoidCallback? onTap;

  const MarkdownHighlightPill({
    super.key,
    required this.text,
    required this.fill,
    required this.border,
    required this.style,
    this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    Widget pill = Container(
      margin: const EdgeInsets.symmetric(horizontal: 1, vertical: 1),
      padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
      decoration: BoxDecoration(
        color: fill,
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: border, width: 1),
      ),
      child: Text(
        text,
        style: onTap == null
            ? style
            : style.copyWith(
                decoration: TextDecoration.underline,
                decorationStyle: TextDecorationStyle.dotted,
                decorationColor: border,
              ),
      ),
    );

    if (onTap == null) return pill;

    return Semantics(
      button: true,
      label: text,
      child: MouseRegion(
        cursor: SystemMouseCursors.click,
        child: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onTap: onTap,
          child: pill,
        ),
      ),
    );
  }
}
