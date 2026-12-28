final _inlineScript = RegExp(r'<script>([\s\S]*?)</script>');

/// [html] with its one inline script loaded from the URL [publish] returns for the code.
String externalizeInlineScript(
  String html,
  String Function(String code) publish,
) {
  final scripts = _inlineScript.allMatches(html).toList();
  if (scripts.length != 1) {
    throw StateError(
      'Expected one inline script in the player page, found ${scripts.length}',
    );
  }
  final script = scripts.single;
  return html.replaceRange(
    script.start,
    script.end,
    '<script src="${publish(script[1]!)}"></script>',
  );
}
