import 'dart:io';

import 'package:flutter/cupertino.dart';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:intl/date_time_patterns.dart';
import 'package:intl/intl.dart';
import 'package:lexilingo_app/core/l10n/app_date_symbols.dart';
import 'package:lexilingo_app/core/l10n/app_localization_delegates.dart';
import 'package:lexilingo_app/core/l10n/app_localizations.dart';

T _load<T>(Iterable<LocalizationsDelegate<dynamic>> delegates, Locale locale) {
  late T value;
  delegates
      .whereType<LocalizationsDelegate<T>>()
      .single
      .load(locale)
      .then((loaded) => value = loaded);
  return value;
}

List<String> _material(MaterialLocalizations l) {
  final day = DateTime(2026, 12, 30);
  return [
    '${l.runtimeType}',
    l.formatYear(day),
    l.formatCompactDate(day),
    l.formatShortDate(day),
    l.formatMediumDate(day),
    l.formatFullDate(day),
    l.formatMonthYear(day),
    l.formatShortMonthDay(day),
    l.formatDecimal(1234567),
    l.formatHour(const TimeOfDay(hour: 9, minute: 5)),
    l.formatTimeOfDay(const TimeOfDay(hour: 21, minute: 5)),
  ];
}

List<String> _cupertino(CupertinoLocalizations l) => [
  '${l.runtimeType}',
  l.datePickerYear(2026),
  l.datePickerMonth(12),
  l.datePickerDayOfMonth(30, 3),
  l.datePickerMediumDate(DateTime(2026, 12, 30)),
  l.datePickerHour(9),
  l.datePickerMinute(5),
  l.timerPickerSecond(5),
];

void main() {
  const flutter = <LocalizationsDelegate<dynamic>>[
    GlobalMaterialLocalizations.delegate,
    GlobalWidgetsLocalizations.delegate,
    GlobalCupertinoLocalizations.delegate,
  ];

  // Ours first: Flutter's delegates load the dates of every language.
  final ours = {
    for (final locale in AppLocales.supportedLocales)
      locale: [
        ..._material(_load(appLocalizationDelegates, locale)),
        ..._cupertino(_load(appLocalizationDelegates, locale)),
        '${_load<WidgetsLocalizations>(appLocalizationDelegates, locale).runtimeType}',
      ],
  };
  final regional = [
    for (final locale in ['en_US', 'vi_VN'])
      DateFormat.yMMMEd(locale).format(DateTime(2026, 12, 30)),
  ];

  test('every app language reads exactly as Flutter has it', () {
    expect(ours.length, 7);
    for (final MapEntry(key: locale, value: texts) in ours.entries) {
      expect(texts, [
        ..._material(_load(flutter, locale)),
        ..._cupertino(_load(flutter, locale)),
        '${_load<WidgetsLocalizations>(flutter, locale).runtimeType}',
      ], reason: '$locale');
    }
  });

  test('the date data still matches intl', () {
    final symbols = dateTimeSymbolMap();
    final patterns = dateTimePatternMap();
    final languages = {
      for (final locale in AppLocales.supportedLocales) locale.languageCode,
    };
    expect(appDateSymbols.keys.toSet(), languages);
    expect(appDatePatterns.keys.toSet(), languages);
    for (final language in languages) {
      expect(
        appDateSymbols[language]!.serializeToMap(),
        symbols[language]!.serializeToMap(),
        reason: 'Run python3 tool/generate_date_symbols.py',
      );
      expect(appDatePatterns[language], patterns[language]);
    }
  });

  test('a regional locale falls back to its language', () {
    expect(regional, ['Wed, Dec 30, 2026', 'Th 4, 30 thg 12, 2026']);
  });

  test('nothing in lib brings every language back', () {
    final offenders = Directory('lib')
        .listSync(recursive: true)
        .whereType<File>()
        .where((file) => file.path.endsWith('.dart'))
        .where((file) => !file.path.endsWith('app_localization_delegates.dart'))
        .where(
          (file) => RegExp(
            r'\.localizationDelegates|Global\w+Localizations|date_symbol_data_local',
          ).hasMatch(file.readAsStringSync()),
        )
        .map((file) => file.path);
    expect(offenders, isEmpty, reason: 'Use appDelegates(context)');
  });
}
