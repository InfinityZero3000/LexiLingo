import 'dart:io';

import 'package:analyzer/dart/analysis/utilities.dart';
import 'package:analyzer/dart/ast/ast.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:path/path.dart' as p;

const _flutterDomainAllowlist = {
  'lib/features/games/domain/entities/game_entities.dart':
      'GameType exposes Material icons for game tiles.',
  'lib/features/level/domain/entities/proficiency_entity.dart':
      'SkillType exposes Material icons for proficiency displays.',
};

const _flutterUiImports = {
  'package:flutter/material.dart',
  'package:flutter/widgets.dart',
};

const _appPackage = 'package:lexilingo_app/';

void main() {
  test('data and domain imports respect clean architecture layers', () {
    final files = [
      for (final root in ['lib/features', 'lib/core'])
        ...Directory(root)
            .listSync(recursive: true, followLinks: false)
            .whereType<File>()
            .where((file) => file.path.endsWith('.dart')),
    ];
    final violations = <String>[];
    final usedExceptions = <String>{};
    var scanned = 0;
    for (final file in files) {
      final path = p.posix.joinAll(p.split(file.path));
      final directories = p.posix.split(p.posix.dirname(path));
      final isDomain = directories.contains('domain');
      if (!isDomain && !directories.contains('data')) continue;

      final unit = parseString(
        content: file.readAsStringSync(),
        path: path,
      ).unit;
      scanned++;
      for (final directive in unit.directives.whereType<ImportDirective>()) {
        final imports = [
          directive.uri,
          for (final configuration in directive.configurations)
            configuration.uri,
        ];
        for (final uri in imports) {
          final importPath = uri.stringValue;
          if (importPath == null) continue;
          if (isDomain && _flutterUiImports.contains(importPath)) {
            if (_flutterDomainAllowlist.containsKey(path)) {
              usedExceptions.add(path);
            } else {
              violations.add('$path imports $importPath');
            }
          }

          final target = _resolveLocalImport(path, importPath);
          if (target == null) continue;
          final targetDirectories = p.posix.split(p.posix.dirname(target));
          if (targetDirectories.contains('presentation') ||
              (isDomain && targetDirectories.contains('data'))) {
            violations.add('$path imports $target');
          }
        }
      }
    }

    expect(scanned, greaterThan(100));
    expect(
      [
        ...violations..sort(),
        for (final path in _flutterDomainAllowlist.keys)
          if (!usedExceptions.contains(path)) 'Stale Flutter exception for $path',
      ],
      isEmpty,
    );
  });
}

String? _resolveLocalImport(String path, String importPath) {
  if (importPath.startsWith(_appPackage)) {
    return p.posix.normalize('lib/${importPath.substring(_appPackage.length)}');
  }
  final uri = Uri.parse(importPath);
  if (uri.hasScheme || uri.hasAuthority) return null;
  return p.posix.normalize(p.posix.join(p.posix.dirname(path), uri.path));
}
