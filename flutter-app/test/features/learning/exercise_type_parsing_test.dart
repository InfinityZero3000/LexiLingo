import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/learning/data/models/lesson_content_model.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_entity.dart';

/// Every `type` the backend writes, and how it is drawn.
const _known = {
  'multiple_choice': ExerciseType.multipleChoice,
  'true_false': ExerciseType.trueFalse,
  'fill_blank': ExerciseType.fillInBlank,
  'reorder': ExerciseType.reorder,
  'translate': ExerciseType.translate,
  'matching': ExerciseType.matching,
};

ExerciseType _fromServer(String type, {List<String>? options}) =>
    ExerciseModel.fromJson({
      'id': '1',
      'type': type,
      'question': 'q',
      'options': options?.map((text) => {'id': text, 'text': text}).toList(),
    }).toEntity().type;

ExerciseType _fromStored(String type, {List<String>? options}) =>
    Exercise.fromJson({
      'id': '1',
      'type': type,
      'question': 'q',
      'options': options,
    }).type;

Iterable<String> _typesIn(Object? node) sync* {
  if (node is Map) {
    for (final exercise in node['exercises'] is List ? node['exercises'] : []) {
      if (exercise is Map && exercise['type'] is String) {
        yield exercise['type'] as String;
      }
    }
    for (final value in node.values) {
      yield* _typesIn(value);
    }
  } else if (node is List) {
    for (final value in node) {
      yield* _typesIn(value);
    }
  }
}

void main() {
  test('every type the backend declares is known', () {
    final source = File(
      '../backend-service/app/models/course.py',
    ).readAsStringSync();
    final table = RegExp(
      r'UI_TYPE_TO_BASE_TYPE: dict\[str, str\] = \{(.*?)\}',
      dotAll: true,
    ).firstMatch(source)!.group(1)!;
    final declared = RegExp(
      r':\s*"(\w+)"',
    ).allMatches(table).map((m) => m.group(1)!).toSet();

    expect(declared, isNotEmpty);
    expect(_known.keys, containsAll(declared));
  });

  test('every type in the course files is known', () {
    final types = Directory('../backend-service/content/courses')
        .listSync()
        .whereType<File>()
        .where((f) => f.path.endsWith('.json'))
        .expand((f) => _typesIn(jsonDecode(f.readAsStringSync())))
        .toSet();

    expect(types, isNotEmpty);
    expect(_known.keys, containsAll(types));
  });

  test('a known type is drawn as before, with or without options', () {
    for (final MapEntry(key: type, value: expected) in _known.entries) {
      expect(_fromServer(type), expected, reason: type);
      expect(_fromStored(type), expected, reason: type);
    }
  });

  test('a new type is unknown unless options make it answerable', () {
    for (final parse in [_fromServer, _fromStored]) {
      expect(parse('hologram'), ExerciseType.unknown);
      expect(parse('hologram', options: const []), ExerciseType.unknown);
      expect(
        parse('hologram', options: ['a', 'b']),
        ExerciseType.multipleChoice,
      );
    }
  });
}
