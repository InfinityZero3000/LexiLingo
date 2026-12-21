import 'dart:io';

import 'package:analyzer/dart/analysis/utilities.dart';
import 'package:analyzer/dart/ast/ast.dart';
import 'package:analyzer/dart/ast/visitor.dart';
import 'package:flutter_test/flutter_test.dart';

const _white = {
  'Colors.white',
  'AppColors.onGradient',
  'AppColors.surfaceLight',
  'AppColors.textInverted',
};

// Scoped to the exact fill and foreground expressions.
const _allowlist = {
  (
    'lib/features/course/presentation/screens/course_list_screen.dart',
    'provider.hasActiveFilters ? AppColorRoles.primary(isDark) : (isDark ? AppColors.surfaceDark : AppColors.surfaceLight).withValues(alpha: 0.96)',
    'provider.hasActiveFilters ? (isDark ? AppColors.backgroundDark : AppColors.textInverted) : AppColorRoles.primary(isDark)',
  ): 'The active filter uses dark ink on cyan and white only on light-mode blue.',
  (
    'lib/features/chat/presentation/widgets/chat_rich_blocks.dart',
    'primary',
    'isDark ? AppColors.surfaceDarkInk : AppColors.textInverted',
  ): 'Timeline badges already use dark ink on cyan.',
  (
    'lib/features/lexi_chat/presentation/widgets/lexi_highlight_sheet.dart',
    'primary',
    'isDark ? AppColors.surfaceDarkInk : AppColors.textInverted',
  ): 'The visualizer action already uses dark ink on cyan.',
  (
    'lib/features/games/presentation/widgets/answer_feedback.dart',
    'AppColors.primary',
    'AppColors.textInverted',
  ): 'The game button keeps its fixed blue in dark mode.',
  (
    'lib/features/games/presentation/screens/game_result_screen.dart',
    'AppColors.primary',
    'AppColors.textInverted',
  ): 'The game button keeps its fixed blue in dark mode.',
  (
    'lib/features/games/presentation/screens/spelling_bee_screen.dart',
    'AppColors.primary',
    'AppColors.textInverted',
  ): 'The game buttons keep their fixed blue in dark mode.',
  (
    'lib/features/games/presentation/widgets/level_up_dialog.dart',
    'palette.primary',
    'AppColors.textInverted',
  ): 'The celebration dialog uses its own palette.',
  (
    'lib/features/learning/presentation/widgets/exercises/arrange_sentence_widget.dart',
    'gradedColor ?? colors.primary',
    'gradedColor == null ? onPrimary : Colors.white',
  ): 'White only accompanies the fixed grading colors.',
  (
    'lib/features/learning/presentation/widgets/exercises/vocabulary_flashcard_widget.dart',
    'widget.isAnswered ? kCorrect : colors.primary',
    'widget.isAnswered ? Colors.white : Theme.of(context).colorScheme.onPrimary',
  ): 'White only accompanies the fixed graded green.',
};

bool _containsColor(Expression expression, bool Function(String) matches) {
  return switch (expression) {
    ConditionalExpression(:final thenExpression, :final elseExpression) =>
      _containsColor(thenExpression, matches) ||
          _containsColor(elseExpression, matches),
    BinaryExpression(:final leftOperand, :final rightOperand)
        when expression.operator.lexeme == '??' =>
      _containsColor(leftOperand, matches) ||
          _containsColor(rightOperand, matches),
    ParenthesizedExpression(:final expression) =>
      _containsColor(expression, matches),
    _ => matches(expression.toSource()),
  };
}

bool _isPrimary(String expression) =>
    expression.endsWith('.primary') ||
    expression == 'primary' ||
    expression == 'primaryColor' ||
    expression == 'AppColors.primaryDarkMode' ||
    (expression.startsWith('AppColorRoles.primary(') &&
        !expression.contains('.withValues('));

Expression? _argument(ArgumentList args, String name) {
  for (final arg in args.arguments.whereType<NamedExpression>()) {
    if (arg.name.label.name == name) return arg.expression;
  }
  return null;
}

String? _callName(ArgumentList args) => switch (args.parent) {
  InstanceCreationExpression(:final constructorName) =>
    constructorName.type.toSource(),
  MethodInvocation(:final methodName) => methodName.name,
  _ => null,
};

Expression? _decorationFill(ArgumentList args) =>
    _argument(args, 'image') ??
    _argument(args, 'gradient') ??
    _argument(args, 'color');

Expression? _fill(ArgumentList args) {
  final name = _callName(args);
  final fill =
      _argument(args, 'backgroundColor') ?? _argument(args, 'fillColor');
  if (fill != null) return fill;
  if (const {
    'Container',
    'AnimatedContainer',
    'ColoredBox',
    'Material',
    'Chip',
    'ActionChip',
    'BoxDecoration',
    'ShapeDecoration',
  }.contains(name)) {
    final decoration = _argument(args, 'decoration');
    final decorationFill = switch (decoration) {
      InstanceCreationExpression(:final argumentList) =>
        _decorationFill(argumentList),
      MethodInvocation(:final argumentList) => _decorationFill(argumentList),
      _ => null,
    };
    return decorationFill ?? _decorationFill(args);
  }
  return null;
}

class _ContrastVisitor extends RecursiveAstVisitor<void> {
  final void Function(Expression fill, Expression foreground) onPair;
  _ContrastVisitor(this.onPair);

  void _checkPair(Expression fill, Expression foreground) {
    if (_containsColor(fill, _isPrimary) &&
        _containsColor(foreground, _white.contains)) {
      onPair(fill, foreground);
    }
  }

  @override
  void visitArgumentList(ArgumentList node) {
    final name = _callName(node);
    final foreground = _argument(node, 'foregroundColor') ??
        (const {
          'Icon',
          'TextStyle',
          'SpeakIconButton',
          'copyWith',
          'CircularProgressIndicator',
        }.contains(name)
            ? _argument(node, 'color')
            : null);
    if (foreground != null && _containsColor(foreground, _white.contains)) {
      for (
        AstNode? ancestor = node;
        ancestor != null;
        ancestor = ancestor.parent
      ) {
        if (ancestor is! ArgumentList) continue;
        final fill = _fill(ancestor);
        if (fill == null) continue;
        _checkPair(fill, foreground);
        break;
      }
    }
    super.visitArgumentList(node);
  }

  @override
  void visitBlock(Block node) {
    final assignments = {
      for (final statement in node.statements.whereType<ExpressionStatement>())
        if (statement.expression case AssignmentExpression assignment)
          assignment.leftHandSide.toSource(): assignment.rightHandSide,
    };
    final fill = assignments['bg'] ?? assignments['background'];
    final foreground = assignments['fg'] ?? assignments['foreground'];
    if (fill != null && foreground != null) _checkPair(fill, foreground);
    super.visitBlock(node);
  }
}

List<String> _violations(String source, String path) {
  final parsed = parseString(
    content: source,
    path: path,
    throwIfDiagnostics: false,
  );
  final violations = <String>[];
  parsed.unit.accept(_ContrastVisitor((fill, foreground) {
    final pair = (path, fill.toSource(), foreground.toSource());
    if (_allowlist.containsKey(pair)) return;
    final line = parsed.lineInfo.getLocation(foreground.offset).lineNumber;
    violations.add('$path:$line uses ${pair.$3} on ${pair.$2}');
  }));
  return violations;
}

void main() {
  test('learner primary fills use a matching foreground', () {
    final violations = <String>[];
    final files = Directory('lib').listSync(recursive: true).whereType<File>();
    for (final file in files) {
      final path = file.path.replaceAll(r'\', '/');
      if (path.contains('/admin/') || !path.endsWith('.dart')) continue;
      violations.addAll(_violations(file.readAsStringSync(), path));
    }
    expect(violations, isEmpty, reason: violations.join('\n'));
  });

  test('recognizes filled buttons, decorated children and paired assignments', () {
    expect(
      _violations('''
void build() {
  FilledButton.styleFrom(backgroundColor: scheme.primary, foregroundColor: Colors.white);
  Container(
    decoration: BoxDecoration(color: colors.primary),
    child: Text('word', style: const TextStyle(color: Colors.white)),
  );
  if (selected) {
    bg = colors.primary;
    fg = Colors.white;
  }
}
''', 'sample.dart'),
      hasLength(3),
    );
  });

  test('allows white on intervening surfaces and independently colored fills', () {
    expect(
      _violations('''
void build() {
  Container(
    color: scheme.primary,
    child: Container(
      color: scheme.scrim,
      child: const Icon(Icons.person, color: Colors.white),
    ),
  );
  Container(
    decoration: BoxDecoration(gradient: gradient),
    child: const Text('headline', style: TextStyle(color: Colors.white)),
  );
  Container(color: leagueColor, child: const Icon(Icons.star, color: Colors.white));
}
''', 'sample.dart'),
      isEmpty,
    );
  });
}
