import 'dart:io';

/// A library's source together with its `part` files.
String sourceWithParts(File file) {
  final source = file.readAsStringSync();
  final parts = RegExp(r"^part '(.+)';$", multiLine: true)
      .allMatches(source)
      .map((m) => File('${file.parent.path}/${m[1]}').readAsStringSync());
  return [source, ...parts].join('\n');
}
