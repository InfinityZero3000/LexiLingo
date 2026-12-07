import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/youtube/domain/entities/youtube_entities.dart';

void main() {
  test('multiline captions expose words without embedded line breaks', () {
    final segment = CaptionSegment.fromJson({
      'start_ms': 5000,
      'end_ms': 11000,
      'text':
          '  that continues between the US and\nIran.\r\n'
          '\tWelcome   back to JForrest English.  ',
    });

    expect(segment.words, [
      'that',
      'continues',
      'between',
      'the',
      'US',
      'and',
      'Iran.',
      'Welcome',
      'back',
      'to',
      'JForrest',
      'English.',
    ]);
    expect(segment.startMs, 5000);
    expect(segment.endMs, 11000);
  });

  test(
    'caption words preserve contractions and separate nonbreaking spaces',
    () {
      const segment = CaptionSegment(
        startMs: 0,
        endMs: 1000,
        text: "Today\u00a0you’ll learn English. We'll begin!",
      );

      expect(segment.words, [
        'Today',
        'you’ll',
        'learn',
        'English.',
        "We'll",
        'begin!',
      ]);
    },
  );

  test('empty and whitespace-only captions have no tappable words', () {
    for (final text in ['', ' \n\r\t\u00a0 ']) {
      final segment = CaptionSegment(startMs: 0, endMs: 1000, text: text);
      expect(segment.words, isEmpty);
    }
  });
}
