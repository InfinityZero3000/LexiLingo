import 'package:easy_localization/easy_localization.dart' show EasyLocalization;
import 'package:flutter/cupertino.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:intl/date_symbol_data_custom.dart';
import 'package:intl/intl.dart' show DateFormat, NumberFormat;
import 'package:lexilingo_app/core/l10n/app_date_symbols.dart';
import 'package:lexilingo_app/core/l10n/app_localizations.dart' show AppLocales;

/// Flutter's own texts and date formats in the app's languages only. The
/// `Global*Localizations.delegate`s name about 80 languages, which cannot be
/// tree-shaken: the web ran half a megabyte of them before its first page.
const appLocalizationDelegates = <LocalizationsDelegate<dynamic>>[
  _AppDelegate<MaterialLocalizations>(_material),
  _AppDelegate<WidgetsLocalizations>(_widgets),
  _AppDelegate<CupertinoLocalizations>(_cupertino),
];

/// Use this, never easy_localization's `context.localizationDelegates`: one
/// mention of that getter brings every language back.
List<LocalizationsDelegate<dynamic>> appDelegates(BuildContext context) => [
  EasyLocalization.of(context)!.delegate,
  ...appLocalizationDelegates,
];

bool _datesLoaded = false;

void loadAppDateSymbols() {
  if (_datesLoaded) return;
  _datesLoaded = true;
  for (final MapEntry(key: locale, value: symbols) in appDateSymbols.entries) {
    initializeDateFormattingCustom(
      locale: locale,
      symbols: symbols,
      patterns: appDatePatterns[locale],
    );
  }
}

class _AppDelegate<T> extends LocalizationsDelegate<T> {
  const _AppDelegate(this._build);

  final T Function(String language) _build;

  @override
  bool isSupported(Locale locale) => AppLocales.supportedLocales.any(
    (supported) => supported.languageCode == locale.languageCode,
  );

  @override
  Future<T> load(Locale locale) {
    loadAppDateSymbols();
    return SynchronousFuture(_build(locale.languageCode));
  }

  @override
  bool shouldReload(_AppDelegate<T> old) => false;
}

MaterialLocalizations _material(String language) {
  final build = switch (language) {
    'vi' => MaterialLocalizationVi.new,
    'ja' => MaterialLocalizationJa.new,
    'ko' => MaterialLocalizationKo.new,
    'zh' => MaterialLocalizationZh.new,
    'fr' => MaterialLocalizationFr.new,
    'es' => MaterialLocalizationEs.new,
    _ => MaterialLocalizationEn.new,
  };
  return build(
    fullYearFormat: DateFormat.y(language),
    compactDateFormat: DateFormat.yMd(language),
    shortDateFormat: DateFormat.yMMMd(language),
    mediumDateFormat: DateFormat.MMMEd(language),
    longDateFormat: DateFormat.yMMMMEEEEd(language),
    yearMonthFormat: DateFormat.yMMMM(language),
    shortMonthDayFormat: DateFormat.MMMd(language),
    decimalFormat: NumberFormat.decimalPattern(language),
    twoDigitZeroPaddedFormat: NumberFormat('00', language),
  );
}

CupertinoLocalizations _cupertino(String language) {
  final build = switch (language) {
    'vi' => CupertinoLocalizationVi.new,
    'ja' => CupertinoLocalizationJa.new,
    'ko' => CupertinoLocalizationKo.new,
    'zh' => CupertinoLocalizationZh.new,
    'fr' => CupertinoLocalizationFr.new,
    'es' => CupertinoLocalizationEs.new,
    _ => CupertinoLocalizationEn.new,
  };
  return build(
    fullYearFormat: DateFormat.y(language),
    dayFormat: DateFormat.d(language),
    weekdayFormat: DateFormat.E(language),
    mediumDateFormat: DateFormat.MMMEd(language),
    singleDigitHourFormat: DateFormat('HH', language),
    singleDigitMinuteFormat: DateFormat.m(language),
    doubleDigitMinuteFormat: DateFormat('mm', language),
    singleDigitSecondFormat: DateFormat.s(language),
    decimalFormat: NumberFormat.decimalPattern(language),
  );
}

WidgetsLocalizations _widgets(String language) => switch (language) {
  'vi' => const WidgetsLocalizationVi(),
  'ja' => const WidgetsLocalizationJa(),
  'ko' => const WidgetsLocalizationKo(),
  'zh' => const WidgetsLocalizationZh(),
  'fr' => const WidgetsLocalizationFr(),
  'es' => const WidgetsLocalizationEs(),
  _ => const WidgetsLocalizationEn(),
};
