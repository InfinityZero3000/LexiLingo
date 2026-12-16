import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/chat/domain/chat_blocks.dart';

void main() {
  test('recognizes CRLF and mixed-case fences, hides partial cards', () {
    const partial = '```Grammar\r\nright1: I go\r\n';
    expect(splitChatBlocks(partial), isEmpty);
    expect(splitChatBlocks('${partial}```').single.kind, 'grammar');
  });

  group('tokenizeFormula', () {
    test('only splits connectors outside bracketed components', () {
      expect(tokenizeFormula('[Subject] + [Verb + s] -> [Object]'), [
        (text: 'Subject', isConnector: false),
        (text: '+', isConnector: true),
        (text: 'Verb + s', isConnector: false),
        (text: '→', isConnector: true),
        (text: 'Object', isConnector: false),
      ]);
    });

    test('preserves Unicode and alternatives, normalizes outer arrows', () {
      expect(tokenizeFormula('[have/has]=>[V3] → [đã + V]'), [
        (text: 'have/has', isConnector: false),
        (text: '→', isConnector: true),
        (text: 'V3', isConnector: false),
        (text: '→', isConnector: true),
        (text: 'đã + V', isConnector: false),
      ]);
    });

    test('supports unbracketed formulas and ignores blank input', () {
      expect(tokenizeFormula(' Subject + Verb '), [
        (text: 'Subject', isConnector: false),
        (text: '+', isConnector: true),
        (text: 'Verb', isConnector: false),
      ]);
      expect(tokenizeFormula(' \t\n '), isEmpty);
    });

    test('unbalanced brackets keep the original formula in a single chip', () {
      for (final raw in ['[Subject + [Verb', '[S] + V]', '[S] + [V']) {
        expect(tokenizeFormula(raw), [(text: raw, isConnector: false)]);
      }
    });
  });
}
