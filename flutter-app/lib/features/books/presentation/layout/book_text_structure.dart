/// Structural lines whose breaks must survive prose reflow and pagination.
final _bookListEntry = RegExp(
  r'^\s*(?:(?:CHAPTER|BOOK|PART)\s+(?:[IVXLCDM]+|\d+)\b|[IVXLCDM]+[.)]|\d+[.)]|[-*•]\s)',
  caseSensitive: false,
);

bool hasBookListStructure(List<String> lines) =>
    lines.length > 1 &&
    (lines.where((line) => _bookListEntry.hasMatch(line)).length > 1 ||
        lines.first.trim().toUpperCase() == 'CONTENTS');
