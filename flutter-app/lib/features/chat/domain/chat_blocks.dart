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
