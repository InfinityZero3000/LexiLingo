import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/quick_save_word_sheet.dart';
import 'package:lexilingo_app/features/voice/presentation/providers/voice_provider.dart';
import 'package:lexilingo_app/features/voice/presentation/widgets/speak_button.dart';
import 'package:provider/provider.dart';

import 'chat_chart_block.dart';
import 'markdown_message_content.dart';

/// One piece of an AI message: plain markdown, or a fenced rich block.
class ChatSegment {
  final String? markdown;
  final String? kind;
  final String body;

  const ChatSegment.markdown(this.markdown) : kind = null, body = '';
  const ChatSegment.block(this.kind, this.body) : markdown = null;
}

const _kinds = 'chart|callout|vocab|fix|steps|grammar|compare';
final _closedFence = RegExp('```($_kinds)[ \\t]*\\n(.*?)```', dotAll: true);
final _openFence = RegExp('```($_kinds)[ \\t]*(\\n|\$)');

/// Splits [content] so rich fences render as their own widgets instead of
/// sitting inside the markdown code-block box. A fence still being streamed
/// (no closing ```) is dropped until it completes.
List<ChatSegment> splitChatBlocks(String content) {
  final out = <ChatSegment>[];
  var pos = 0;
  for (final m in _closedFence.allMatches(content)) {
    if (m.start > pos) {
      out.add(ChatSegment.markdown(content.substring(pos, m.start)));
    }
    out.add(ChatSegment.block(m.group(1)!, m.group(2)!.trim()));
    pos = m.end;
  }
  var tail = content.substring(pos);
  final open = _openFence.firstMatch(tail);
  if (open != null) tail = tail.substring(0, open.start);
  if (tail.trim().isNotEmpty) out.add(ChatSegment.markdown(tail));
  return out;
}

/// Returns true when [content] already contains at least one rich visual card
/// or markdown comparison table.
bool hasVisualChatBlock(String content) {
  if (_closedFence.hasMatch(content)) return true;
  return RegExp(r'\|[ \t]*:?-{3,}:?[ \t]*\|').hasMatch(content);
}

/// [saveSource] enables the bookmark on vocab cards (`sourceType`, `sourceReference`).
Widget buildChatBlock(
  ChatSegment s, {
  ({String type, String? ref})? saveSource,
}) => switch (s.kind) {
  'chart' => ChatChartCard(rawSpec: s.body),
  'callout' => ChatCalloutCard(body: s.body),
  'vocab' => ChatVocabCard(body: s.body, saveSource: saveSource),
  'fix' => ChatFixCard(body: s.body),
  'steps' => ChatStepsCard(body: s.body),
  'grammar' => ChatGrammarCard(body: s.body),
  'compare' => ChatCompareCard(body: s.body),
  _ => const SizedBox.shrink(),
};

/// `key: value` lines → map (keys lower-cased, first colon splits).
Map<String, String> parseChatFields(String body) {
  final out = <String, String>{};
  for (final line in body.split('\n')) {
    final i = line.indexOf(':');
    if (i <= 0) continue;
    final v = line.substring(i + 1).trim();
    if (v.isNotEmpty) out[line.substring(0, i).trim().toLowerCase()] = v;
  }
  return out;
}

Widget _md(String text, bool isDark, {double size = 14, Color? color}) =>
    MarkdownMessageContent(
      content: text,
      isDark: isDark,
      selectable: false,
      baseTextStyle: TextStyle(
        fontSize: size,
        height: 1.5,
        color: color ?? AppColorRoles.textPrimary(isDark),
      ),
    );

/// Renders a compact TTS listen button only when [VoiceProvider] is mounted
/// in [context] (keeps standalone widget tests lightweight and mock-free).
Widget? _maybeSpeakIcon(BuildContext context, String rawText, Color color) {
  final cleaned = rawText
      .replaceAll('**', '')
      .replaceAll('*', '')
      .replaceAll('`', '')
      .trim();
  if (cleaned.isEmpty) return null;
  try {
    Provider.of<VoiceProvider>(context, listen: false);
    return SizedBox(
      width: 30,
      height: 30,
      child: FittedBox(
        child: SpeakIconButton(text: cleaned, size: 18, color: color),
      ),
    );
  } on ProviderNotFoundException {
    return null;
  }
}

class _Card extends StatelessWidget {
  final Color accent;
  final Widget child;
  const _Card({required this.accent, required this.child});

  @override
  Widget build(BuildContext context) {
    final isDark = _dark(context);
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.symmetric(vertical: AppSpacing.sm),
      padding: const EdgeInsets.all(AppSpacing.md),
      decoration: BoxDecoration(
        color: accent.withValues(alpha: isDark ? 0.12 : 0.08),
        borderRadius: BorderRadius.circular(AppRadius.md),
        border: Border.all(
          color: accent.withValues(alpha: isDark ? 0.4 : 0.3),
        ),
      ),
      child: child,
    );
  }
}

bool _dark(BuildContext c) => Theme.of(c).brightness == Brightness.dark;

/// ```callout — first line is `tip|warning|note|example` (optionally followed
/// by text); the rest is markdown.
class ChatCalloutCard extends StatelessWidget {
  final String body;
  const ChatCalloutCard({super.key, required this.body});

  static final _head = RegExp(
    r'^(tip|warning|note|example)\b[:：]?[ \t]*',
    caseSensitive: false,
  );

  @override
  Widget build(BuildContext context) {
    final isDark = _dark(context);
    final m = _head.firstMatch(body);
    final kind = m?.group(1)?.toLowerCase() ?? 'note';
    final text = (m == null ? body : body.substring(m.end)).trim();
    if (text.isEmpty) return const SizedBox.shrink();

    final (icon, color) = switch (kind) {
      'tip' => (
        Icons.lightbulb_rounded,
        isDark ? AppColors.accentYellow : AppColors.warningDark,
      ),
      'warning' => (
        Icons.warning_amber_rounded,
        Theme.of(context).colorScheme.error,
      ),
      'example' => (Icons.format_quote_rounded, context.status.success),
      _ => (Icons.info_rounded, AppColorRoles.primary(isDark)),
    };
    return _Card(
      accent: color,
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Padding(
            padding: const EdgeInsets.only(top: 2),
            child: Icon(icon, size: 18, color: color),
          ),
          const SizedBox(width: AppSpacing.sm),
          Expanded(child: _md(text, isDark)),
        ],
      ),
    );
  }
}

/// ```vocab — fields: word, pos, ipa, meaning, vi, example.
class ChatVocabCard extends StatelessWidget {
  final String body;
  final ({String type, String? ref})? saveSource;
  const ChatVocabCard({super.key, required this.body, this.saveSource});

  @override
  Widget build(BuildContext context) {
    final isDark = _dark(context);
    final f = parseChatFields(body);
    final word = f['word'];
    if (word == null) return const SizedBox.shrink();
    final primary = AppColorRoles.primary(isDark);
    final muted = AppColorRoles.textSecondary(isDark);
    final speakBtn = _maybeSpeakIcon(context, word, primary);

    return _Card(
      accent: primary,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Wrap(
            crossAxisAlignment: WrapCrossAlignment.center,
            spacing: 8,
            runSpacing: 4,
            children: [
              Text(
                word,
                style: Theme.of(context).textTheme.bodyLarge?.copyWith(
                  fontWeight: FontWeight.w700,
                  color: primary,
                ),
              ),
              if (f['pos'] != null)
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppSpacing.sm,
                    vertical: 2,
                  ),
                  decoration: BoxDecoration(
                    color: primary.withValues(alpha: 0.15),
                    borderRadius: BorderRadius.circular(6),
                  ),
                  child: Text(
                    f['pos']!,
                    style: Theme.of(
                      context,
                    ).textTheme.bodySmall?.copyWith(color: primary),
                  ),
                ),
              if (f['ipa'] != null)
                Text(
                  f['ipa']!,
                  style: Theme.of(
                    context,
                  ).textTheme.bodySmall?.copyWith(color: muted),
                ),
              if (speakBtn != null) speakBtn,
              if (saveSource != null)
                InkWell(
                  onTap: () => showQuickSaveWordSheet(
                    context,
                    word: word,
                    sourceType: saveSource!.type,
                    sourceReference: saveSource!.ref,
                    contextSentence: f['example'],
                    definition: f['meaning'],
                    translation: f['vi'],
                    partOfSpeech: f['pos'],
                  ),
                  borderRadius: BorderRadius.circular(AppRadius.sm),
                  child: Padding(
                    padding: const EdgeInsets.all(AppSpacing.sm),
                    child: Icon(
                      Icons.bookmark_add_outlined,
                      size: 20,
                      color: primary,
                    ),
                  ),
                ),
            ],
          ),
          if (f['meaning'] != null) ...[
            const SizedBox(height: AppSpacing.sm),
            _md(f['meaning']!, isDark),
          ],
          if (f['vi'] != null) ...[
            const SizedBox(height: AppSpacing.xs),
            _md(f['vi']!, isDark, color: primary),
          ],
          if (f['example'] != null) ...[
            const SizedBox(height: AppSpacing.sm),
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(Icons.format_quote_rounded, size: 16, color: muted),
                const SizedBox(width: AppSpacing.xs),
                Expanded(
                  child: _md(f['example']!, isDark, size: 12, color: muted),
                ),
              ],
            ),
          ],
        ],
      ),
    );
  }
}

/// ```fix — fields: wrong, right, why.
class ChatFixCard extends StatelessWidget {
  final String body;
  const ChatFixCard({super.key, required this.body});

  @override
  Widget build(BuildContext context) {
    final isDark = _dark(context);
    final f = parseChatFields(body);
    final wrong = f['wrong'];
    final right = f['right'];
    if (wrong == null || right == null) return const SizedBox.shrink();
    final bad = Theme.of(context).colorScheme.error;
    final good = context.status.success;
    final speakBtn = _maybeSpeakIcon(context, right, good);

    Widget line(IconData icon, Color color, Widget text, {Widget? trailing}) =>
        Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Padding(
              padding: const EdgeInsets.only(top: 2),
              child: Icon(icon, size: 16, color: color),
            ),
            const SizedBox(width: AppSpacing.sm),
            Expanded(child: text),
            if (trailing != null) trailing,
          ],
        );

    return _Card(
      accent: good,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          line(
            Icons.close_rounded,
            bad,
            Text(
              wrong,
              style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                height: 1.5,
                color: bad,
                decoration: TextDecoration.lineThrough,
              ),
            ),
          ),
          const SizedBox(height: AppSpacing.xs),
          line(
            Icons.check_rounded,
            good,
            _md(right, isDark, color: good),
            trailing: speakBtn,
          ),
          if (f['why'] != null) ...[
            const SizedBox(height: AppSpacing.sm),
            _md(
              f['why']!,
              isDark,
              size: 12,
              color: AppColorRoles.textSecondary(isDark),
            ),
          ],
        ],
      ),
    );
  }
}

/// ```steps — one `Title | detail` per line, rendered as a numbered timeline.
class ChatStepsCard extends StatelessWidget {
  final String body;
  const ChatStepsCard({super.key, required this.body});

  @override
  Widget build(BuildContext context) {
    final isDark = _dark(context);
    final steps = <(String, String)>[
      for (final line in body.split('\n'))
        if (line.trim().isNotEmpty)
          (
            line.split('|').first.trim(),
            line.contains('|')
                ? line.substring(line.indexOf('|') + 1).trim()
                : '',
          ),
    ];
    if (steps.isEmpty) return const SizedBox.shrink();
    final primary = AppColorRoles.primary(isDark);

    return _Card(
      accent: primary,
      child: Column(
        children: [
          for (var i = 0; i < steps.length; i++)
            IntrinsicHeight(
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  SizedBox(
                    width: AppSpacing.xl,
                    child: Column(
                      children: [
                        Container(
                          width: 24,
                          height: 24,
                          alignment: Alignment.center,
                          decoration: BoxDecoration(
                            color: primary,
                            shape: BoxShape.circle,
                          ),
                          child: Text(
                            '${i + 1}',
                            style: Theme.of(context).textTheme.bodySmall
                                ?.copyWith(
                                  fontWeight: FontWeight.w700,
                                  color: isDark
                                      ? AppColors.surfaceDarkInk
                                      : AppColors.textInverted,
                                ),
                          ),
                        ),
                        if (i < steps.length - 1)
                          Expanded(
                            child: Container(
                              width: 2,
                              color: primary.withValues(alpha: 0.35),
                            ),
                          ),
                      ],
                    ),
                  ),
                  const SizedBox(width: AppSpacing.md),
                  Expanded(
                    child: Padding(
                      padding: EdgeInsets.only(
                        bottom: i < steps.length - 1 ? 12 : 0,
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          _md('**${steps[i].$1}**', isDark),
                          if (steps[i].$2.isNotEmpty)
                            _md(
                              steps[i].$2,
                              isDark,
                              size: 12,
                              color: AppColorRoles.textSecondary(isDark),
                            ),
                        ],
                      ),
                    ),
                  ),
                ],
              ),
            ),
        ],
      ),
    );
  }
}

/// ```grammar — visual syntax/formula builder card for grammar patterns.
///
/// Fields:
/// - `title:` Rule name (e.g. `Present Simple — like vs likes`)
/// - `use:` When to use it
/// - `formula:` / `formula2:` / `pattern:` / `rule:` Token chain like
///   `[I / You / We / They] + [like] + [noun / V-ing]`
/// - `right:` / `example:` Correct example sentence(s)
/// - `wrong:` Common mistake to avoid
/// - `tip:` Quick memory hook
class ChatGrammarCard extends StatelessWidget {
  final String body;
  const ChatGrammarCard({super.key, required this.body});

  static final _connectorSplit = RegExp(r'\s*(\+|->|=>|→)\s*');

  List<String> _collectLines(List<String> prefixes) {
    final results = <String>[];
    for (final raw in body.split('\n')) {
      final line = raw.trim();
      final colon = line.indexOf(':');
      if (colon <= 0) continue;
      final key = line.substring(0, colon).trim().toLowerCase();
      final val = line.substring(colon + 1).trim();
      if (val.isEmpty) continue;
      if (prefixes.any((p) => key == p || key.startsWith(p))) {
        results.add(val);
      }
    }
    return results;
  }

  /// Splits `[Subject] + [Verb + s] -> [Object]` into alternating tokens and
  /// connectors (`+` or `→`).
  List<({String text, bool isConnector})> _tokenizeFormula(String raw) {
    final cleaned = raw.trim();
    if (cleaned.isEmpty) return const [];
    final out = <({String text, bool isConnector})>[];
    var cursor = 0;
    for (final m in _connectorSplit.allMatches(cleaned)) {
      if (m.start > cursor) {
        final seg = _stripBrackets(cleaned.substring(cursor, m.start));
        if (seg.isNotEmpty) out.add((text: seg, isConnector: false));
      }
      final op = m.group(1) == '+' ? '+' : '→';
      out.add((text: op, isConnector: true));
      cursor = m.end;
    }
    if (cursor < cleaned.length) {
      final seg = _stripBrackets(cleaned.substring(cursor));
      if (seg.isNotEmpty) out.add((text: seg, isConnector: false));
    }
    return out;
  }

  String _stripBrackets(String s) {
    var t = s.trim();
    if (t.startsWith('[') && t.endsWith(']') && t.length > 2) {
      t = t.substring(1, t.length - 1).trim();
    }
    return t.replaceAll('**', '').trim();
  }

  @override
  Widget build(BuildContext context) {
    final isDark = _dark(context);
    final f = parseChatFields(body);
    final formulas = _collectLines(['formula', 'pattern', 'rule']);
    final rights = _collectLines(['right', 'example']);
    final wrongs = _collectLines(['wrong']);
    final title = f['title'];
    final use = f['use'];
    final tip = f['tip'];

    if (formulas.isEmpty && rights.isEmpty && title == null) {
      return const SizedBox.shrink();
    }

    final primary = AppColorRoles.primary(isDark);
    final good = context.status.success;
    final bad = Theme.of(context).colorScheme.error;
    final warn = isDark ? AppColors.accentYellow : AppColors.warningDark;

    final tokenPalette = isDark
        ? const [
            (
              fill: Color(0xFF133E52),
              border: Color(0xFF19FCFC),
              text: Color(0xFFC8FFFF),
            ),
            (
              fill: Color(0xFF564310),
              border: Color(0xFFFFD644),
              text: Color(0xFFFFF5BE),
            ),
            (
              fill: Color(0xFF173D2B),
              border: Color(0xFF3DFF8F),
              text: Color(0xFFC8FFE0),
            ),
            (
              fill: Color(0xFF35244F),
              border: Color(0xFFA855F7),
              text: Color(0xFFEFD9FF),
            ),
          ]
        : const [
            (
              fill: Color(0xFFE0F2FE),
              border: Color(0xFF0284C7),
              text: Color(0xFF0A447A),
            ),
            (
              fill: Color(0xFFFFECB3),
              border: Color(0xFFF59E0B),
              text: Color(0xFF3D2500),
            ),
            (
              fill: Color(0xFFDCFCE7),
              border: Color(0xFF16A34A),
              text: Color(0xFF14532D),
            ),
            (
              fill: Color(0xFFF3E8FF),
              border: Color(0xFF9333EA),
              text: Color(0xFF4C1D95),
            ),
          ];

    return Container(
      width: double.infinity,
      margin: const EdgeInsets.symmetric(vertical: AppSpacing.sm),
      padding: const EdgeInsets.all(AppSpacing.md),
      decoration: BoxDecoration(
        color: isDark ? AppColors.surfaceDarkCard : AppColors.surfaceLight,
        borderRadius: BorderRadius.circular(AppRadius.md),
        border: Border.all(
          color: primary.withValues(alpha: isDark ? 0.45 : 0.3),
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Header
          if (title != null || use != null) ...[
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Container(
                  padding: const EdgeInsets.all(6),
                  decoration: BoxDecoration(
                    color: primary.withValues(alpha: 0.14),
                    borderRadius: BorderRadius.circular(AppRadius.sm),
                  ),
                  child: Icon(
                    Icons.account_tree_rounded,
                    size: 16,
                    color: primary,
                  ),
                ),
                const SizedBox(width: AppSpacing.sm),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      if (title != null)
                        Text(
                          title,
                          style: Theme.of(context).textTheme.bodyMedium
                              ?.copyWith(
                                fontWeight: FontWeight.w700,
                                color: AppColorRoles.textPrimary(isDark),
                              ),
                        ),
                      if (use != null)
                        Text(
                          use,
                          style: Theme.of(context).textTheme.bodySmall
                              ?.copyWith(
                                color: AppColorRoles.textSecondary(isDark),
                              ),
                        ),
                    ],
                  ),
                ),
              ],
            ),
            if (formulas.isNotEmpty || rights.isNotEmpty)
              const SizedBox(height: AppSpacing.md),
          ],

          // Visual formula chip chains
          for (var r = 0; r < formulas.length; r++) ...[
            if (r > 0) const SizedBox(height: AppSpacing.sm),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.symmetric(
                horizontal: AppSpacing.sm,
                vertical: AppSpacing.sm,
              ),
              decoration: BoxDecoration(
                color: isDark
                    ? AppColors.surfaceDarkInk.withValues(alpha: 0.65)
                    : AppColors.skyBackground,
                borderRadius: BorderRadius.circular(AppRadius.sm),
                border: Border.all(
                  color: isDark ? AppColors.borderDarkSoft : AppColors.skyBorder,
                ),
              ),
              child: Builder(
                builder: (_) {
                  final tokens = _tokenizeFormula(formulas[r]);
                  var colorIdx = 0;
                  return Wrap(
                    spacing: 6,
                    runSpacing: 6,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      for (final tok in tokens)
                        if (tok.isConnector)
                          Padding(
                            padding: const EdgeInsets.symmetric(horizontal: 2),
                            child: Text(
                              tok.text,
                              style: Theme.of(context).textTheme.bodySmall
                                  ?.copyWith(
                                    fontWeight: FontWeight.w800,
                                    color: AppColorRoles.textSecondary(isDark),
                                  ),
                            ),
                          )
                        else
                          Builder(
                            builder: (_) {
                              final c =
                                  tokenPalette[colorIdx++ % tokenPalette.length];
                              return Container(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 9,
                                  vertical: 4,
                                ),
                                decoration: BoxDecoration(
                                  color: c.fill,
                                  borderRadius: BorderRadius.circular(6),
                                  border: Border.all(
                                    color: c.border.withValues(alpha: 0.65),
                                  ),
                                ),
                                child: Text(
                                  tok.text,
                                  style: Theme.of(context).textTheme.bodySmall
                                      ?.copyWith(
                                        fontWeight: FontWeight.w700,
                                        color: c.text,
                                      ),
                                ),
                              );
                            },
                          ),
                    ],
                  );
                },
              ),
            ),
          ],

          // Examples (Right & Wrong)
          if (rights.isNotEmpty || wrongs.isNotEmpty) ...[
            const SizedBox(height: AppSpacing.md),
            for (final right in rights)
              Padding(
                padding: const EdgeInsets.only(bottom: 4),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Padding(
                      padding: const EdgeInsets.only(top: 3),
                      child: Icon(
                        Icons.check_circle_rounded,
                        size: 16,
                        color: good,
                      ),
                    ),
                    const SizedBox(width: AppSpacing.sm),
                    Expanded(child: _md(right, isDark)),
                    if (_maybeSpeakIcon(context, right, good)
                        case final speak?)
                      speak,
                  ],
                ),
              ),
            for (final wrong in wrongs)
              Padding(
                padding: const EdgeInsets.only(top: 2),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Padding(
                      padding: const EdgeInsets.only(top: 3),
                      child: Icon(Icons.cancel_rounded, size: 16, color: bad),
                    ),
                    const SizedBox(width: AppSpacing.sm),
                    Expanded(
                      child: Text(
                        wrong.replaceAll('**', ''),
                        style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                          height: 1.45,
                          color: bad,
                          decoration: TextDecoration.lineThrough,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
          ],

          // Tip footer
          if (tip != null) ...[
            const SizedBox(height: AppSpacing.sm),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.symmetric(
                horizontal: AppSpacing.sm,
                vertical: 6,
              ),
              decoration: BoxDecoration(
                color: warn.withValues(alpha: isDark ? 0.14 : 0.12),
                borderRadius: BorderRadius.circular(AppRadius.sm),
              ),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Padding(
                    padding: const EdgeInsets.only(top: 2),
                    child: Icon(
                      Icons.lightbulb_rounded,
                      size: 15,
                      color: warn,
                    ),
                  ),
                  const SizedBox(width: 6),
                  Expanded(child: _md(tip, isDark, size: 12.5)),
                ],
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _CompareItem {
  final String label;
  final String meaning;
  final String example;

  const _CompareItem({
    required this.label,
    required this.meaning,
    required this.example,
  });
}

/// ```compare — side-by-side visual comparison cards (e.g. `like vs likes`,
/// `make vs do`, `Past Simple vs Present Perfect`).
///
/// Format:
/// ```compare
/// title: Make vs Do
/// left: Make | Create or produce something | make coffee, make a plan
/// right: Do | Actions, tasks, and work | do homework, do laundry
/// tip: Use **make** for results you create, **do** for activities.
/// ```
class ChatCompareCard extends StatelessWidget {
  final String body;
  const ChatCompareCard({super.key, required this.body});

  _CompareItem? _parseItem(String raw) {
    final parts = raw
        .split('|')
        .map((e) => e.trim())
        .where((e) => e.isNotEmpty)
        .toList();
    if (parts.isEmpty) return null;
    return _CompareItem(
      label: parts[0],
      meaning: parts.length > 1 ? parts[1] : '',
      example: parts.length > 2 ? parts.sublist(2).join(' · ') : '',
    );
  }

  @override
  Widget build(BuildContext context) {
    final isDark = _dark(context);
    String? title;
    String? tip;
    final items = <_CompareItem>[];

    for (final rawLine in body.split('\n')) {
      final line = rawLine.trim();
      if (line.isEmpty) continue;
      final colon = line.indexOf(':');
      if (colon > 0) {
        final key = line.substring(0, colon).trim().toLowerCase();
        final val = line.substring(colon + 1).trim();
        if (key == 'title') {
          if (val.isNotEmpty) title = val;
          continue;
        }
        if (key == 'tip' || key == 'note') {
          if (val.isNotEmpty) tip = val;
          continue;
        }
        if (key == 'left' ||
            key == 'right' ||
            key.startsWith('item') ||
            key.startsWith('option') ||
            key == 'a' ||
            key == 'b') {
          final parsed = _parseItem(val);
          if (parsed != null) items.add(parsed);
          continue;
        }
      }
      if (line.contains('|')) {
        final parsed = _parseItem(line);
        if (parsed != null) items.add(parsed);
      }
    }

    if (items.length < 2) return const SizedBox.shrink();

    final accents = isDark
        ? const [
            AppColors.primaryDarkMode,
            AppColors.accentYellow,
            AppColors.successNeon,
            AppColors.purpleLight,
          ]
        : const [
            AppColors.primary,
            AppColors.cefrC,
            AppColors.cefrA,
            AppColors.warningDark,
          ];

    Widget buildColumnCard(int index, _CompareItem item) {
      final accent = accents[index % accents.length];
      final speakBtn = _maybeSpeakIcon(
        context,
        item.example.isNotEmpty ? item.example : item.label,
        accent,
      );
      return Container(
        padding: const EdgeInsets.all(AppSpacing.md),
        decoration: BoxDecoration(
          color: accent.withValues(alpha: isDark ? 0.12 : 0.07),
          borderRadius: BorderRadius.circular(AppRadius.md),
          border: Border.all(
            color: accent.withValues(alpha: isDark ? 0.45 : 0.3),
          ),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    item.label.replaceAll('**', ''),
                    style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                      fontWeight: FontWeight.w800,
                      color: accent,
                    ),
                  ),
                ),
                if (speakBtn != null) speakBtn,
              ],
            ),
            if (item.meaning.isNotEmpty) ...[
              const SizedBox(height: 6),
              _md(item.meaning, isDark, size: 13),
            ],
            if (item.example.isNotEmpty) ...[
              const SizedBox(height: AppSpacing.sm),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.symmetric(
                  horizontal: AppSpacing.sm,
                  vertical: 6,
                ),
                decoration: BoxDecoration(
                  color: isDark
                      ? AppColors.surfaceDarkInk.withValues(alpha: 0.6)
                      : AppColors.surfaceLight.withValues(alpha: 0.85),
                  borderRadius: BorderRadius.circular(AppRadius.sm),
                ),
                child: _md(
                  item.example,
                  isDark,
                  size: 12,
                  color: AppColorRoles.textSecondary(isDark),
                ),
              ),
            ],
          ],
        ),
      );
    }

    return Container(
      width: double.infinity,
      margin: const EdgeInsets.symmetric(vertical: AppSpacing.sm),
      padding: const EdgeInsets.all(AppSpacing.md),
      decoration: BoxDecoration(
        color: isDark ? AppColors.surfaceDarkCard : AppColors.surfaceLight,
        borderRadius: BorderRadius.circular(AppRadius.md),
        border: Border.all(
          color: isDark ? AppColors.borderDarkSoft : AppColors.grey200,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (title != null) ...[
            Row(
              children: [
                Icon(
                  Icons.compare_arrows_rounded,
                  size: 18,
                  color: AppColorRoles.primary(isDark),
                ),
                const SizedBox(width: 6),
                Expanded(
                  child: Text(
                    title,
                    style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                      fontWeight: FontWeight.w700,
                      color: AppColorRoles.textPrimary(isDark),
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.md),
          ],
          LayoutBuilder(
            builder: (context, constraints) {
              if (items.length == 2 && constraints.maxWidth >= 260) {
                return IntrinsicHeight(
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Expanded(child: buildColumnCard(0, items[0])),
                      const SizedBox(width: AppSpacing.sm),
                      Expanded(child: buildColumnCard(1, items[1])),
                    ],
                  ),
                );
              }
              return Column(
                children: [
                  for (var i = 0; i < items.length; i++) ...[
                    if (i > 0) const SizedBox(height: AppSpacing.sm),
                    buildColumnCard(i, items[i]),
                  ],
                ],
              );
            },
          ),
          if (tip != null) ...[
            const SizedBox(height: AppSpacing.sm),
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Padding(
                  padding: const EdgeInsets.only(top: 2),
                  child: Icon(
                    Icons.lightbulb_outline_rounded,
                    size: 15,
                    color: isDark
                        ? AppColors.accentYellow
                        : AppColors.warningDark,
                  ),
                ),
                const SizedBox(width: 6),
                Expanded(
                  child: _md(
                    tip,
                    isDark,
                    size: 12.5,
                    color: AppColorRoles.textSecondary(isDark),
                  ),
                ),
              ],
            ),
          ],
        ],
      ),
    );
  }
}
