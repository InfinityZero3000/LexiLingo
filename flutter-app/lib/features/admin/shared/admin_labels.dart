import 'dart:convert';

import 'package:easy_localization/easy_localization.dart';

String humanizeKey(String key) {
  final spaced = key.replaceAll('_', ' ');
  return spaced.isEmpty ? key : spaced[0].toUpperCase() + spaced.substring(1);
}

/// What the reader sees for a word the server uses: a field name, a status, a
/// category. Unknown ones are shown spaced out, so a new field still appears.
String adminLabel(String key) {
  final path = 'admin.fields.$key';
  // A dotted or odd key would walk into the wrong translation.
  return _word.hasMatch(key) && trExists(path) ? path.tr() : humanizeKey(key);
}

/// Wrappers that only group fields say nothing to the reader.
const _wrappers = {'summary', 'data'};

/// [adminLabel] for a dotted path such as `memory.total_mb`.
String adminPathLabel(String path) {
  final parts = path.split('.');
  return [
    for (final (i, part) in parts.indexed)
      if (i == parts.length - 1 || !_wrappers.contains(part)) adminLabel(part),
  ].join(' · ');
}

final _isoDate = RegExp(r'^\d{4}-\d{2}-\d{2}$');
final _isoDateTime = RegExp(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}');
final _word = RegExp(r'^[a-z][a-z0-9_]*$');

/// A server value for display: dates in the local zone, known words
/// translated, numbers shortened, everything else as it came.
String adminValue(Object? value) {
  switch (value) {
    case null:
      return '—';
    case bool():
      return value ? '✓' : '✗';
    case num():
      return formatNumber(value);
    case String():
      if (_isoDate.hasMatch(value)) return formatAdminDate(value);
      if (_isoDateTime.hasMatch(value)) return formatAdminDateTime(value);
      return _word.hasMatch(value) && trExists('admin.fields.$value')
          ? adminLabel(value)
          : value;
    default:
      return '$value';
  }
}

/// The audit log's free-form details: a JSON object reads as `label: value`.
String adminDetails(String details) {
  try {
    final decoded = jsonDecode(details);
    if (decoded is Map) {
      return [
        for (final e in decoded.entries)
          '${adminLabel('${e.key}')}: ${adminValue(e.value)}',
      ].join(' · ');
    }
  } on FormatException {
    // Plain text is shown as written.
  }
  return details;
}

const _titleKeys = [
  'name',
  'title',
  'course_title',
  'lesson_title',
  'word',
  'event_name',
  'stage',
  'slug',
  'date',
  'channel',
  'task',
  'event',
  'error',
  'id',
];

const _literalKeys = {'name', 'title', 'course_title', 'lesson_title', 'word'};

bool _filled(Object? value) => value != null && '$value'.isNotEmpty;

String? _titleKey(Map<String, dynamic> row) {
  for (final key in _titleKeys) {
    if (_filled(row[key])) return key;
  }
  return row.isEmpty ? null : row.keys.first;
}

String adminRowTitle(Map<String, dynamic> row) {
  final key = _titleKey(row);
  if (key == null) return '';
  // Content is shown as written: the vocabulary word "reading" is not a skill.
  return _literalKeys.contains(key) ? '${row[key]}' : adminValue(row[key]);
}

/// Up to four other fields of [row]; ids help nobody read a list.
String adminRowCaption(Map<String, dynamic> row) {
  final title = _titleKey(row);
  return row.entries
      .where(
        (e) =>
            e.key != title &&
            e.key != 'id' &&
            !e.key.endsWith('_id') &&
            (e.value is num ||
                e.value is bool ||
                (e.value is String &&
                    _filled(e.value) &&
                    (e.value as String).length <= 40)),
      )
      .take(4)
      .map((e) => '${adminLabel(e.key)}: ${adminValue(e.value)}')
      .join(' · ');
}

/// [options] plus [current] when the list does not know it. A form must keep a
/// stored value it has no entry for; falling back to another entry would
/// change the record on the next save.
List<String> optionsWith(List<String> options, String? current) => [
  ...options,
  if (current != null && !options.contains(current)) current,
];

String formatNumber(num value) {
  if (value >= 1000000) return '${(value / 1000000).toStringAsFixed(1)}M';
  if (value >= 1000) return '${(value / 1000).toStringAsFixed(1)}K';
  return value == value.truncate()
      ? value.toInt().toString()
      : value.toStringAsFixed(1);
}

/// `dd/MM/yyyy`, or [fallback] when [value] is empty or not a date.
String formatAdminDate(String? value, {String fallback = '—'}) {
  final date = DateTime.tryParse(value ?? '')?.toLocal();
  if (date == null) return fallback;
  String two(int n) => n.toString().padLeft(2, '0');
  return '${two(date.day)}/${two(date.month)}/${date.year}';
}

/// `dd/MM/yyyy HH:mm`, or [fallback].
String formatAdminDateTime(String? value, {String fallback = '—'}) {
  final date = DateTime.tryParse(value ?? '')?.toLocal();
  if (date == null) return fallback;
  String two(int n) => n.toString().padLeft(2, '0');
  return '${formatAdminDate(value)} ${two(date.hour)}:${two(date.minute)}';
}
