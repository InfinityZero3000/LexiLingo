import 'package:flutter/painting.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/utils/hex_color.dart';

void main() {
  test('reads the formats the server stores', () {
    expect(colorFromHex('#16A34A'), const Color(0xFF16A34A));
    expect(colorFromHex('16a34a'), const Color(0xFF16A34A));
    expect(colorFromHex('#8016A34A'), const Color(0x8016A34A));
    expect(colorFromHex('0xFF16A34A'), const Color(0xFF16A34A));
    expect(colorFromHex('  #16A34A '), const Color(0xFF16A34A));
  });

  test('returns null instead of throwing or guessing', () {
    for (final bad in [null, '', '#', 'red', '#FFF', '#12345', '#GGGGGG']) {
      expect(colorFromHex(bad), isNull, reason: '$bad');
    }
  });
}
