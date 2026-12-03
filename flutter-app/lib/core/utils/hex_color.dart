import 'package:flutter/painting.dart';

/// "#RRGGBB" or "#AARRGGBB" (the "#" or "0x" is optional) as a [Color], or null
/// when the text is anything else.
///
/// Every colour the server sends (category, unit, badge, deck) goes through
/// here. Six hand-written parsers did this before, and they disagreed: one threw
/// on a bad value, another turned "#FFF" into a fully transparent colour.
Color? colorFromHex(String? value) {
  if (value == null) return null;
  var hex = value.trim();
  if (hex.startsWith('#')) {
    hex = hex.substring(1);
  } else if (hex.toLowerCase().startsWith('0x')) {
    hex = hex.substring(2);
  }
  if (hex.length == 6) hex = 'FF$hex';
  if (hex.length != 8) return null;
  final argb = int.tryParse(hex, radix: 16);
  return argb == null ? null : Color(argb);
}
