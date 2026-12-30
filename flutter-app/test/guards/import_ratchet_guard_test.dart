import 'dart:convert';
import 'dart:io';

import 'package:analyzer/dart/analysis/utilities.dart';
import 'package:analyzer/dart/ast/ast.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:path/path.dart' as p;

const _appPackage = 'package:lexilingo_app/';
const _baselinePath = 'test/guards/import_ratchet_baseline.json';

/// Wiring, session reset (`UserSessionSync`) and navigation have to know every feature.
const _compositionRoots = ['lib/core/di/', 'lib/core/navigation/'];

/// Imports that cross a layer the wrong way, frozen as they were. The list may
/// only shrink: remove a line when its import goes. A new one means the class
/// belongs in `domain/` or `core/`, or the call belongs behind a repository.
void main() {
  final graph = _importGraph();

  test('imports across layers only shrink', () {
    expect(graph.length, greaterThan(500));
    final found = <String, Set<String>>{
      'presentation_to_data': {},
      'core_to_features': {},
      'feature_to_feature': {},
    };
    graph.forEach((path, targets) {
      final from = _feature(path);
      for (final target in targets) {
        final to = _feature(target);
        if (to == null) continue;
        if (path.contains('/presentation/') && target.contains('/data/')) {
          found['presentation_to_data']!.add('$path -> $target');
        }
        if (path.startsWith('lib/core/') &&
            !_compositionRoots.any(path.startsWith)) {
          found['core_to_features']!.add('$path -> $target');
        }
        if (from != null && from != to) {
          found['feature_to_feature']!.add('$from -> $to');
        }
      }
    });

    final baseline =
        jsonDecode(File(_baselinePath).readAsStringSync())
            as Map<String, dynamic>;
    for (final MapEntry(key: rule, value: now) in found.entries) {
      final frozen = (baseline[rule] as List).cast<String>().toSet();
      expect(
        now.difference(frozen).toList()..sort(),
        isEmpty,
        reason: 'New $rule imports. Move the shared class instead.',
      );
      expect(
        frozen.difference(now).toList()..sort(),
        isEmpty,
        reason: 'These $rule imports are gone: delete them from $_baselinePath',
      );
    }
  });

  test('every file under lib/ is reached from main.dart', () {
    final reached = <String>{};
    final queue = ['lib/main.dart'];
    while (queue.isNotEmpty) {
      final path = queue.removeLast();
      if (!reached.add(path)) continue;
      queue.addAll(graph[path] ?? const {});
    }
    expect(
      graph.keys.toSet().difference(reached).toList()..sort(),
      isEmpty,
      reason: 'Nothing imports these files: delete them, or wire them up.',
    );
  });
}

String? _feature(String path) =>
    RegExp(r'^lib/features/([^/]+)/').firstMatch(path)?[1];

Map<String, Set<String>> _importGraph() {
  final graph = <String, Set<String>>{};
  for (final file
      in Directory('lib')
          .listSync(recursive: true, followLinks: false)
          .whereType<File>()
          .where((file) => file.path.endsWith('.dart'))) {
    final path = p.posix.joinAll(p.split(file.path));
    final unit = parseString(
      content: file.readAsStringSync(),
      path: path,
      throwIfDiagnostics: false,
    ).unit;
    final targets = graph[path] = {};
    for (final directive in unit.directives) {
      final uris = switch (directive) {
        NamespaceDirective() => [
          directive.uri,
          for (final configuration in directive.configurations)
            configuration.uri,
        ],
        PartDirective() => [directive.uri],
        _ => const <StringLiteral>[],
      };
      for (final uri in uris) {
        final target = _resolve(path, uri.stringValue);
        if (target != null) targets.add(target);
      }
    }
  }
  return graph;
}

String? _resolve(String path, String? uri) {
  if (uri == null) return null;
  if (uri.startsWith(_appPackage)) {
    return p.posix.normalize('lib/${uri.substring(_appPackage.length)}');
  }
  if (Uri.parse(uri).hasScheme) return null;
  return p.posix.normalize(p.posix.join(p.posix.dirname(path), uri));
}
