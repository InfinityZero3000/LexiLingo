import 'package:flutter/painting.dart';
import 'package:google_fonts/google_fonts.dart';

/// The book face. Pages are cut by measuring this text, so the font must be
/// settled before the first measurement: a face that arrives later would
/// change every line break under a page that is already on screen.
class ReaderTypography {
  const ReaderTypography({required this.body, required this.heading});

  final TextStyle body;
  final TextStyle heading;

  static const _fallbackFamily = 'serif';

  static Future<bool>? _literata;

  /// Whether the serif face loaded. Tests set it without touching the network.
  static bool? debugLoaded;

  static Future<bool> _loadLiterata() async {
    try {
      GoogleFonts.literata();
      GoogleFonts.literata(fontWeight: FontWeight.w700);
      await GoogleFonts.pendingFonts().timeout(const Duration(seconds: 4));
      return true;
    } catch (_) {
      return false;
    }
  }

  static Future<ReaderTypography> resolve({
    required double fontSize,
    required double lineSpacing,
    required Color color,
  }) async {
    final loaded = debugLoaded ?? await (_literata ??= _loadLiterata());
    final base = loaded
        ? GoogleFonts.literata()
        : const TextStyle(fontFamily: _fallbackFamily);
    final bold = loaded
        ? GoogleFonts.literata(fontWeight: FontWeight.w700)
        : const TextStyle(
            fontFamily: _fallbackFamily,
            fontWeight: FontWeight.w700,
          );
    return ReaderTypography(
      body: base.copyWith(
        fontSize: fontSize,
        height: lineSpacing,
        color: color,
      ),
      heading: bold.copyWith(
        fontSize: fontSize * 1.35,
        height: 1.3,
        color: color,
      ),
    );
  }
}
