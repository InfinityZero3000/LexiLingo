import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocab_word.dart';

const _sourceKeys = {
  'topic_chat': 'vocabulary.sourceChat',
  'topic_chat_preview': 'vocabulary.sourceChat',
  'news': 'vocabulary.sourceNews',
  'news_quiz': 'vocabulary.sourceNews',
  'book': 'vocabulary.sourceBook',
  'book_quiz': 'vocabulary.sourceBook',
  'course_lesson': 'vocabulary.sourceLesson',
  'game': 'vocabulary.sourceGame',
  'topic_study': 'vocabulary.sourceTopic',
  'library': 'vocabulary.sourceLibrary',
  'word_of_day': 'vocabulary.wordOfTheDay',
  'recommendation': 'vocabulary.sourceSuggestion',
  'manual': 'vocabulary.sourceManual',
};

// Product names stay as they are in every language.
const _sourceNames = {
  'youtube': 'YouTube',
  'podcast': 'Podcast',
  'lexi_chat': 'Lexi',
};

/// "Basic · Saved yesterday · YouTube", or null when nothing is known.
String? savedWordLine(VocabWord word, String locale, {DateTime? now}) {
  final parts = <String>[];
  if (word.isBasic) parts.add('vocabulary.basicWord'.tr());

  final saved = word.savedAt;
  if (saved != null) {
    final days =
        (DateUtils.dateOnly(
                  now ?? DateTime.now(),
                ).difference(DateUtils.dateOnly(saved)).inHours /
                24)
            .round();
    parts.add(switch (days) {
      <= 0 => 'vocabulary.savedToday'.tr(),
      1 => 'vocabulary.savedYesterday'.tr(),
      < 7 => 'vocabulary.savedDaysAgo'.tr(namedArgs: {'count': '$days'}),
      _ => 'vocabulary.savedOn'.tr(
        namedArgs: {'date': DateFormat.yMd(locale).format(saved)},
      ),
    });
  }

  final key = _sourceKeys[word.source];
  final source = key?.tr() ?? _sourceNames[word.source];
  if (source != null) parts.add(source);

  return parts.isEmpty ? null : parts.join(' · ');
}
