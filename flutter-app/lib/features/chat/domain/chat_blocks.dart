/// One piece of an AI message: plain markdown, or a fenced rich block.
class ChatSegment {
  final String? markdown;
  final String? kind;
  final String body;

  const ChatSegment.markdown(this.markdown) : kind = null, body = '';
  const ChatSegment.block(this.kind, this.body) : markdown = null;
}

const _kinds = 'chart|callout|vocab|fix|steps|grammar|compare';
final _closedFence = RegExp(
  '```($_kinds)[ \\t]*\\r?\\n(.*?)```',
  dotAll: true,
  caseSensitive: false,
);
final _openFence = RegExp(
  '```($_kinds)[ \\t]*(\\r?\\n|\$)',
  caseSensitive: false,
);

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
    out.add(ChatSegment.block(m.group(1)!.toLowerCase(), m.group(2)!.trim()));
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

/// Only operators outside brackets connect chips. Keep malformed formulas
/// intact so a partial model response never changes the lesson's meaning.
List<({String text, bool isConnector})> tokenizeFormula(String raw) {
  final source = raw.trim();
  final tokens = <({String text, bool isConnector})>[];
  var depth = 0;
  var start = 0;
  var groups = 0;

  void flush(int end) {
    var text = source.substring(start, end).trim();
    if (groups == 1 && text.startsWith('[') && text.endsWith(']')) {
      text = text.substring(1, text.length - 1);
    }
    text = text.replaceAll('**', '').trim();
    if (text.isNotEmpty) tokens.add((text: text, isConnector: false));
    groups = 0;
  }

  for (var i = 0; i < source.length; i++) {
    final char = source[i];
    if (char == '[') {
      if (depth == 0) groups++;
      depth++;
    } else if (char == ']') {
      depth--;
      if (depth < 0) break;
    } else if (depth == 0) {
      final arrow = source.startsWith('->', i) || source.startsWith('=>', i);
      if (!arrow && char != '+' && char != '→') continue;
      flush(i);
      tokens.add((text: char == '+' ? '+' : '→', isConnector: true));
      if (arrow) i++;
      start = i + 1;
    }
  }
  if (depth != 0) return [(text: source, isConnector: false)];
  flush(source.length);
  return tokens;
}
