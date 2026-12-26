import 'package:provider/provider.dart';
import '../../../core/permissions/admin_permissions.dart';
import 'package:easy_localization/easy_localization.dart';
import 'dart:math';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:lexilingo_app/core/widgets/app_back_button.dart';
import 'package:lexilingo_app/core/widgets/confirm_dialog.dart';

import 'package:lexilingo_app/features/admin/core/theme/admin_palette.dart';
import 'package:lexilingo_app/core/widgets/skeleton_loading.dart';
import '../data/lesson_exercises_repository.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

const _uiTypeLabels = <String, String>{
  'multiple_choice': 'adminUi.exercises.type.multiple_choice',
  'true_or_false': 'adminUi.exercises.type.true_or_false',
  'fill_in_the_blank': 'adminUi.exercises.type.fill_in_the_blank',
  'arrange_the_sentence': 'adminUi.exercises.type.arrange_the_sentence',
  'translation_choice': 'adminUi.exercises.type.translation_choice',
  'dialogue_completion': 'adminUi.exercises.type.dialogue_completion',
  'collocation_choice': 'adminUi.exercises.type.collocation_choice',
  'dictation': 'adminUi.exercises.type.dictation',
  'grammar_correction': 'adminUi.exercises.type.grammar_correction',
  'image_based_choice': 'adminUi.exercises.type.image_based_choice',
  'listen_and_choose': 'adminUi.exercises.type.listen_and_choose',
  'match_word_to_meaning': 'adminUi.exercises.type.match_word_to_meaning',
  'vocabulary_flashcard': 'adminUi.exercises.type.vocabulary_flashcard',
  'pronunciation_practice': 'adminUi.exercises.type.pronunciation_practice',
  'reading_comprehension': 'adminUi.exercises.type.reading_comprehension',
  'short_writing_answer': 'adminUi.exercises.type.short_writing_answer',
  'speaking_repeat': 'adminUi.exercises.type.speaking_repeat',
  'categorization': 'adminUi.exercises.type.categorization',
  'cognitive_fluidity': 'adminUi.exercises.type.cognitive_fluidity',
};

const _uiTypeToType = <String, String>{
  'multiple_choice': 'multiple_choice',
  'true_or_false': 'true_false',
  'fill_in_the_blank': 'fill_blank',
  'arrange_the_sentence': 'reorder',
  'translation_choice': 'translate',
  'dialogue_completion': 'fill_blank',
  'collocation_choice': 'multiple_choice',
  'dictation': 'fill_blank',
  'grammar_correction': 'fill_blank',
  'image_based_choice': 'multiple_choice',
  'listen_and_choose': 'multiple_choice',
  'match_word_to_meaning': 'matching',
  'vocabulary_flashcard': 'multiple_choice',
  'pronunciation_practice': 'translate',
  'reading_comprehension': 'multiple_choice',
  'short_writing_answer': 'fill_blank',
  'speaking_repeat': 'translate',
  'categorization': 'matching',
  'cognitive_fluidity': 'matching',
};

const _choiceTypes = <String>{
  'multiple_choice',
  'true_or_false',
  'translation_choice',
  'dialogue_completion',
  'collocation_choice',
  'image_based_choice',
  'listen_and_choose',
  'vocabulary_flashcard',
  'reading_comprehension',
};

// Built from fields rather than edited option by option: an arrange bank is
// the answer's own words, and pair options are every key then every value.
const _pairTypes = <String>{
  'match_word_to_meaning',
  'categorization',
  'cognitive_fluidity',
};

/// Word-bank tiles for [sentence], shuffled so the bank never reads as the
/// answer. Mirrors `arrange_tiles` in backend-service/app/models/course.py.
List<String> arrangeBankFor(String sentence, int seed) {
  final tiles = sentence
      .split(RegExp(r'\s+'))
      .map((w) => w.replaceAll(RegExp(r'^[.,?!;:]+|[.,?!;:]+$'), ''))
      .where((w) => w.isNotEmpty)
      .toList();
  if (tiles.toSet().length < 2) return tiles;
  final shuffled = List.of(tiles);
  final random = Random(seed);
  do {
    shuffled.shuffle(random);
  } while (shuffled.join(' ') == tiles.join(' '));
  return shuffled;
}

class LessonExercisesScreen extends StatefulWidget {
  final String lessonId;
  final String lessonTitle;

  /// Replaces the real repository in tests.
  final LessonExercisesRepository? repository;

  const LessonExercisesScreen({
    super.key,
    required this.lessonId,
    required this.lessonTitle,
    this.repository,
  });

  @override
  State<LessonExercisesScreen> createState() => _LessonExercisesScreenState();
}

class _LessonExercisesScreenState extends State<LessonExercisesScreen> {
  late final _repository = widget.repository ?? LessonExercisesRepository();
  List<Exercise> _exercises = [];
  bool _loaded = false;
  bool _loading = true;
  bool _saving = false;
  bool _dirty = false;
  bool _conflict = false;
  int _revision = 0;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    if (_saving || _dirty) return;
    setState(() {
      _loaded = false;
      _loading = true;
      _conflict = false;
      _error = null;
    });
    try {
      final exercises = await _repository.getLessonContent(widget.lessonId);
      if (!mounted) return;
      setState(() {
        _exercises = exercises;
        _loaded = true;
        _loading = false;
        _dirty = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _error = 'adminUi.exercises.loadFailed'.tr();
      });
    }
  }

  Future<void> _save() async {
    if (!_loaded ||
        _saving ||
        !context.read<AdminPermissions>().can('courses:update')) {
      return;
    }
    final revision = _revision;
    final exercises = List<Exercise>.of(_exercises);
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      final saved = await _repository.saveLessonContent(
        widget.lessonId,
        exercises,
      );
      if (!mounted) return;
      setState(() {
        _saving = false;
        if (_revision == revision) {
          _dirty = false;
          _exercises = saved;
        }
      });
      AppNotifier.local(
        context,
        AppNoticeKind.success,
        'adminUi.exercises.exercisesSavedSuccessfully'.tr(),
      );
    } on LessonChangedElsewhere {
      if (!mounted) return;
      setState(() {
        _saving = false;
        _conflict = true;
        _error = 'adminDesk.lessonChanged'.tr();
      });
    } catch (error) {
      if (!mounted) return;
      // The server names the exercise it refused; a generic message would
      // leave the admin guessing which one to fix.
      final body = error is DioException ? error.response?.data : null;
      final detail = body is Map ? body['error'] : null;
      final reason = detail is Map ? detail['message'] : null;
      setState(() {
        _saving = false;
        _error = reason is String
            ? 'adminUi.exercises.saveFailedReason'.tr(
                namedArgs: {'reason': reason},
              )
            : 'adminUi.exercises.saveFailed'.tr();
      });
    }
  }

  /// Gives up the draft for the version someone else saved.
  Future<void> _reloadLesson() async {
    final ok = await showConfirm(
      context,
      title: 'adminDesk.discardDraft'.tr(),
      message: 'adminDesk.discardDraftBody'.tr(),
      confirmLabel: 'adminDesk.discardDraft'.tr(),
      danger: true,
    );
    if (!ok || !mounted) return;
    _dirty = false;
    await _load();
  }

  Future<void> _editExercise([int? index]) async {
    final exercise = index == null ? null : _exercises[index];
    final updated = await Navigator.of(context).push<Exercise>(
      MaterialPageRoute(
        fullscreenDialog: true,
        builder: (_) => _ExerciseEditor(exercise: exercise),
      ),
    );
    if (updated == null || !mounted) return;
    setState(() {
      if (index == null) {
        _exercises.add(updated);
      } else {
        _exercises[index] = updated;
      }
      _revision++;
      _dirty = true;
    });
  }

  Future<void> _deleteExercise(int index) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(
          'adminUi.exercises.deleteExercise'.tr(),
          style: context.adminStyle(),
        ),
        content: Text(
          'adminUi.exercises.thisRemovesExerciseNFrom'.tr(
            args: [(index + 1).toString()],
          ),
          style: context.adminStyle(),
        ),
        actions: [
          TextButton(
            style: TextButton.styleFrom(
              minimumSize: const Size(kMinTapTarget, kMinTapTarget),
            ),
            onPressed: () => Navigator.pop(context, false),
            child: Text('adminUi.exercises.cancel'.tr()),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: Text('adminUi.exercises.delete'.tr()),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    setState(() {
      _exercises.removeAt(index);
      _revision++;
      _dirty = true;
    });
  }

  void _move(int index, int offset) {
    final target = index + offset;
    if (target < 0 || target >= _exercises.length) return;
    setState(() {
      final exercise = _exercises.removeAt(index);
      _exercises.insert(target, exercise);
      _revision++;
      _dirty = true;
    });
  }

  @override
  Widget build(BuildContext context) {
    final canEdit =
        _loaded && context.watch<AdminPermissions>().can('courses:update');
    return Scaffold(
      backgroundColor: context.ac.background,
      appBar: AppBar(
        backgroundColor: context.ac.background,
        elevation: 0,
        leading: AppBackButton(
          icon: Icons.arrow_back,
          color: context.ac.onSurface,
          onPressed: () => context.pop(),
        ),
        title: Text(
          widget.lessonTitle,
          overflow: TextOverflow.ellipsis,
          style: context.adminStyle(
            color: context.ac.onSurface,
            fontWeight: FontWeight.w700,
          ),
        ),
        actions: [
          if (canEdit)
            Padding(
              padding: const EdgeInsets.only(right: 12),
              child: FilledButton.icon(
                onPressed: _dirty && !_saving ? _save : null,
                icon: _saving
                    ? const SizedBox.square(dimension: 18, child: AppLoader())
                    : const Icon(Icons.save_outlined),
                label: Text(
                  _saving
                      ? 'adminUi.exercises.saving'.tr()
                      : 'adminUi.exercises.save'.tr(),
                ),
              ),
            ),
        ],
      ),
      floatingActionButton: !canEdit
          ? null
          : FloatingActionButton.extended(
              onPressed: _loading ? null : () => _editExercise(),
              backgroundColor: context.ac.primaryBright,
              foregroundColor: context.ac.surface,
              icon: const Icon(Icons.add),
              label: Text(
                'adminUi.exercises.addExercise'.tr(),
                style: context.adminStyle(fontWeight: FontWeight.w700),
              ),
            ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(20, 12, 20, 100),
          children: [
            Text(
              'adminUi.exercises.lessonContent'.tr(),
              style: Theme.of(context).textTheme.labelSmall?.copyWith(
                color: context.ac.primary,
                fontWeight: FontWeight.w700,
                letterSpacing: 1.2,
              ),
            ),
            const SizedBox(height: AppSpacing.xs),
            Text(
              'adminUi.exercises.nExercises'.tr(
                args: [(_exercises.length).toString()],
              ),
              style: Theme.of(context).textTheme.headlineMedium?.copyWith(
                color: context.ac.onSurface,
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 20),
            if (_error != null) ...[
              _ErrorBanner(
                message: _error!,
                onRetry: _loading || _saving
                    ? null
                    : _conflict
                    ? _reloadLesson
                    : _dirty
                    ? _save
                    : _load,
                action: _conflict ? 'adminDesk.discardDraft'.tr() : null,
              ),
              const SizedBox(height: AppSpacing.md),
            ],
            if (_loading)
              const Column(
                children: [
                  SkeletonBox(height: 112),
                  SizedBox(height: AppSpacing.md),
                  SkeletonBox(height: 112),
                ],
              )
            else if (!_loaded)
              const SizedBox.shrink()
            else if (_exercises.isEmpty)
              canEdit
                  ? _EmptyState(onAdd: () => _editExercise())
                  : Text('common.noData'.tr())
            else
              ...List.generate(
                _exercises.length,
                (index) => Padding(
                  padding: const EdgeInsets.only(bottom: 12),
                  child: _ExerciseCard(
                    exercise: _exercises[index],
                    index: index,
                    total: _exercises.length,
                    onMoveUp: () => _move(index, -1),
                    onMoveDown: () => _move(index, 1),
                    onEdit: () => _editExercise(index),
                    onDelete: () => _deleteExercise(index),
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _ExerciseCard extends StatelessWidget {
  final Exercise exercise;
  final int index;
  final int total;
  final VoidCallback onMoveUp;
  final VoidCallback onMoveDown;
  final VoidCallback onEdit;
  final VoidCallback onDelete;

  const _ExerciseCard({
    required this.exercise,
    required this.index,
    required this.total,
    required this.onMoveUp,
    required this.onMoveDown,
    required this.onEdit,
    required this.onDelete,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: context.ac.surface,
        borderRadius: BorderRadius.circular(AppRadius.lg),
        border: Border.all(color: context.ac.outline),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              CircleAvatar(
                radius: 16,
                backgroundColor: context.ac.surfaceDim,
                foregroundColor: context.ac.onSurface,
                child: Text(
                  'adminUi.exercises.n'.tr(args: [(index + 1).toString()]),
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 10,
                    vertical: 5,
                  ),
                  decoration: BoxDecoration(
                    color: context.ac.primaryContainer,
                    borderRadius: BorderRadius.circular(AppRadius.lg),
                  ),
                  child: Text(
                    _uiTypeLabels[exercise.uiType]?.tr() ?? exercise.uiType,
                    overflow: TextOverflow.ellipsis,
                    style: Theme.of(context).textTheme.bodySmall?.copyWith(
                      color: context.ac.primary,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              Text(
                'adminUi.exercises.nPts'.tr(
                  args: [(exercise.points).toString()],
                ),
                style: context.adminStyle(
                  color: context.ac.onSurfaceMuted,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ],
          ),
          const SizedBox(height: AppSpacing.md),
          Text(
            exercise.question.trim().isEmpty
                ? 'adminUi.exercises.noQuestion'.tr()
                : exercise.question,
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            style: Theme.of(context).textTheme.bodyLarge?.copyWith(
              color: context.ac.onSurfaceVariant,
              fontWeight: FontWeight.w600,
            ),
          ),
          const SizedBox(height: AppSpacing.sm),
          if (context.watch<AdminPermissions>().can('courses:update'))
            Wrap(
              alignment: WrapAlignment.end,
              children: [
                _ActionButton(
                  tooltip: 'adminUi.exercises.moveUp'.tr(),
                  icon: Icons.keyboard_arrow_up,
                  onPressed: index == 0 ? null : onMoveUp,
                ),
                _ActionButton(
                  tooltip: 'adminUi.exercises.moveDown'.tr(),
                  icon: Icons.keyboard_arrow_down,
                  onPressed: index == total - 1 ? null : onMoveDown,
                ),
                _ActionButton(
                  tooltip: 'adminUi.exercises.edit'.tr(),
                  icon: Icons.edit_outlined,
                  onPressed: onEdit,
                ),
                _ActionButton(
                  tooltip: 'adminUi.exercises.delete'.tr(),
                  icon: Icons.delete_outline,
                  color: context.ac.error,
                  onPressed: onDelete,
                ),
              ],
            ),
        ],
      ),
    );
  }
}

class _ActionButton extends StatelessWidget {
  final String tooltip;
  final IconData icon;
  final VoidCallback? onPressed;
  final Color? color;

  const _ActionButton({
    required this.tooltip,
    required this.icon,
    required this.onPressed,
    this.color,
  });

  @override
  Widget build(BuildContext context) => IconButton(
    constraints: const BoxConstraints(minWidth: 48, minHeight: 48),
    tooltip: tooltip,
    onPressed: onPressed,
    color: color ?? context.ac.onSurfaceMuted,
    icon: Icon(icon),
  );
}

class _ExerciseEditor extends StatefulWidget {
  final Exercise? exercise;

  const _ExerciseEditor({this.exercise});

  @override
  State<_ExerciseEditor> createState() => _ExerciseEditorState();
}

class _ExerciseEditorState extends State<_ExerciseEditor> {
  final _formKey = GlobalKey<FormState>();
  late String _uiType;
  late final TextEditingController _question;
  late final TextEditingController _correctAnswer;
  late final TextEditingController _explanation;
  late final TextEditingController _hint;
  late final TextEditingController _audioUrl;
  late final TextEditingController _imageUrl;
  late final TextEditingController _difficulty;
  late final TextEditingController _points;
  late List<_EditableOption> _options;
  late final String _initialPairs;
  late final TextEditingController _pairs;

  @override
  void initState() {
    super.initState();
    final exercise = widget.exercise;
    _uiType = exercise?.uiType ?? 'multiple_choice';
    _question = TextEditingController(text: exercise?.question);
    _correctAnswer = TextEditingController(text: exercise?.correctAnswer);
    _explanation = TextEditingController(text: exercise?.explanation);
    _hint = TextEditingController(text: exercise?.hint);
    _audioUrl = TextEditingController(text: exercise?.audioUrl);
    _imageUrl = TextEditingController(text: exercise?.imageUrl);
    _difficulty = TextEditingController(text: '${exercise?.difficulty ?? 1}');
    _points = TextEditingController(text: '${exercise?.points ?? 10}');
    _options = (exercise?.options ?? const <ExerciseOption>[])
        .map(_EditableOption.fromModel)
        .toList();
    if (exercise == null) _options = [_EditableOption(), _EditableOption()];
    _pairs = TextEditingController(
      text: _pairTypes.contains(_uiType)
          ? (exercise?.correctAnswer ?? '')
                .split(',')
                .map((p) => p.trim())
                .where((p) => p.isNotEmpty)
                .join('\n')
          : '',
    );
    _initialPairs = _pairs.text.trim();
  }

  @override
  void dispose() {
    for (final controller in [
      _question,
      _correctAnswer,
      _explanation,
      _hint,
      _audioUrl,
      _imageUrl,
      _difficulty,
      _points,
      _pairs,
    ]) {
      controller.dispose();
    }
    for (final option in _options) {
      option.dispose();
    }
    super.dispose();
  }

  String? _required(String? value) =>
      value == null || value.trim().isEmpty ? 'Required' : null;

  String? _positiveInteger(String? value) {
    final parsed = int.tryParse(value ?? '');
    return parsed == null || parsed < 0
        ? 'adminUi.exercises.nonnegative'.tr()
        : null;
  }

  String? _difficultyValidator(String? value) {
    final parsed = int.tryParse(value ?? '');
    return parsed == null || parsed < 1 || parsed > 5
        ? 'adminUi.exercises.difficultyRange'.tr()
        : null;
  }

  void _changeType(String value) {
    setState(() {
      _uiType = value;
      if (_choiceTypes.contains(value) && _options.isEmpty) {
        _options = [_EditableOption(), _EditableOption()];
      }
    });
  }

  void _addOption() => setState(() => _options.add(_EditableOption()));

  void _removeOption(int index) {
    setState(() => _options.removeAt(index).dispose());
  }

  void _toggleCorrect(int index, bool selected) {
    setState(() => _options[index].isCorrect = selected);
  }

  String? _pairsValidator(String? value) {
    if (_unchangedPairs) return null;
    final lines = (value ?? '').split('\n').where((l) => l.trim().isNotEmpty);
    if (lines.length < 2) return 'adminUi.exercises.pairMinimum'.tr();
    for (final line in lines) {
      final parts = line.split(':');
      if (parts.length != 2 || parts.any((p) => p.trim().isEmpty)) {
        return 'adminUi.exercises.pairFormat'.tr();
      }
      if (line.contains(',')) return 'adminUi.exercises.pairComma'.tr();
    }
    return null;
  }

  /// A stored question of a choice type may have no choices: it is then a typed
  /// answer, and stays one unless choices are added.
  bool get _hasChoices =>
      _choiceTypes.contains(_uiType) && (_options.isNotEmpty || !_sameType);

  bool get _sameType => _uiType == widget.exercise?.uiType;

  bool get _unchangedPairs =>
      _sameType &&
      _initialPairs.isNotEmpty &&
      _pairs.text.trim() == _initialPairs;

  /// What the field holds: the stored value itself when it was not touched, so
  /// opening an exercise and pressing Done changes nothing.
  static String? _edited(String text, String? stored) =>
      text == (stored ?? '') ? stored : text.trim();

  void _submit() {
    if (!_formKey.currentState!.validate()) return;
    if (_hasChoices) {
      final correct = _options.where((option) => option.isCorrect).toList();
      if (_options.isEmpty || correct.length != 1) {
        AppNotifier.local(
          context,
          AppNoticeKind.info,
          'adminUi.exercises.selectExactlyOneCorrectOption'.tr(),
        );
        return;
      }
      if (correct.single.text.text.trim() != _correctAnswer.text.trim()) {
        _correctAnswer.text = correct.single.text.text.trim();
      }
    }
    final stored = widget.exercise?.options ?? const <ExerciseOption>[];
    final used = {for (final option in stored) option.id};
    var nextId = 0;
    String allocate() {
      while (used.contains('$nextId')) {
        nextId++;
      }
      return '${nextId++}';
    }

    // Rebuilt tiles keep the id, and with it the stored extras such as audio,
    // of the tile with the same text only.
    final reusable = [...stored];
    ExerciseOption tile(String text, bool isCorrect) {
      final index = reusable.indexWhere((option) => option.text == text);
      return ExerciseOption(
        id: index < 0 ? allocate() : reusable.removeAt(index).id,
        text: text,
        isCorrect: isCorrect,
      );
    }

    List<ExerciseOption>? options;
    if (_hasChoices) {
      options = List.generate(
        _options.length,
        (index) => ExerciseOption(
          id: _options[index].id ?? allocate(),
          text: _edited(_options[index].text.text, _options[index].stored)!,
          isCorrect: _options[index].isCorrect,
        ),
      );
    } else if (_unchangedPairs ||
        (_uiType == 'arrange_the_sentence' &&
            _sameType &&
            (widget.exercise?.options?.isNotEmpty ?? false) &&
            _correctAnswer.text.trim() ==
                widget.exercise?.correctAnswer.trim())) {
      options = widget.exercise?.options;
    } else if (_uiType == 'arrange_the_sentence') {
      final bank = arrangeBankFor(
        _correctAnswer.text.trim(),
        _question.text.hashCode,
      );
      options = [for (var i = 0; i < bank.length; i++) tile(bank[i], false)];
    } else if (_pairTypes.contains(_uiType)) {
      final pairs = _pairs.text
          .split('\n')
          .where((l) => l.trim().isNotEmpty)
          .map((l) => l.split(':').map((p) => p.trim()).toList())
          .toList();
      final texts = [...pairs.map((p) => p[0]), ...pairs.map((p) => p[1])];
      options = [
        for (var i = 0; i < texts.length; i++)
          tile(texts[i], i >= pairs.length),
      ];
      // ", " is the separator the grader splits on.
      _correctAnswer.text = pairs.map((p) => '${p[0]}:${p[1]}').join(', ');
    } else if (_sameType) {
      // Types this form has no option editor for (fill-in with choices,
      // grammar correction in choice mode) keep what they had — dropping
      // them on save is how one typo fix used to wipe a lesson.
      options = widget.exercise?.options;
    }
    Navigator.pop(
      context,
      Exercise(
        id:
            widget.exercise?.id ??
            'ex_${DateTime.now().microsecondsSinceEpoch}',
        type: _sameType
            ? widget.exercise!.type
            : _uiTypeToType[_uiType] ?? _uiType,
        uiType: _uiType,
        question: _edited(_question.text, widget.exercise?.question)!,
        options: options,
        correctAnswer:
            _edited(_correctAnswer.text, widget.exercise?.correctAnswer) ?? '',
        explanation: _nullable(_explanation.text, widget.exercise?.explanation),
        hint: _nullable(_hint.text, widget.exercise?.hint),
        audioUrl: _nullable(_audioUrl.text, widget.exercise?.audioUrl),
        imageUrl: _nullable(_imageUrl.text, widget.exercise?.imageUrl),
        difficulty: int.parse(_difficulty.text),
        points: int.parse(_points.text),
      ),
    );
  }

  static String? _nullable(String value, String? stored) {
    final text = _edited(value, stored);
    return text == stored || text!.isNotEmpty ? text : null;
  }

  @override
  Widget build(BuildContext context) {
    final showOptions = _choiceTypes.contains(_uiType);
    return Scaffold(
      backgroundColor: context.ac.background,
      appBar: AppBar(
        backgroundColor: context.ac.background,
        leading: IconButton(
          constraints: const BoxConstraints(minWidth: 48, minHeight: 48),
          onPressed: () => Navigator.pop(context),
          icon: const Icon(Icons.close),
        ),
        title: Text(
          widget.exercise == null
              ? 'adminUi.exercises.addExercise'.tr()
              : 'adminUi.exercises.editExercise'.tr(),
          style: context.adminStyle(fontWeight: FontWeight.w700),
        ),
        actions: [
          Padding(
            padding: const EdgeInsets.only(right: 12),
            child: FilledButton(
              onPressed: _submit,
              child: Text('adminUi.exercises.done'.tr()),
            ),
          ),
        ],
      ),
      body: Form(
        key: _formKey,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(20, 12, 20, 40),
          children: [
            DropdownButtonFormField<String>(
              initialValue: _uiType,
              isExpanded: true,
              decoration: InputDecoration(
                labelText: 'adminUi.exercises.exerciseType'.tr(),
              ),
              // A type this form does not know yet must still open.
              items: {_uiType: _uiType, ..._uiTypeLabels}.entries
                  .map(
                    (entry) => DropdownMenuItem(
                      value: entry.key,
                      child: Text(entry.value.tr()),
                    ),
                  )
                  .toList(),
              onChanged: (value) {
                if (value != null) _changeType(value);
              },
            ),
            const SizedBox(height: AppSpacing.lg),
            _Field(
              controller: _question,
              label: 'adminUi.exercises.questionPrompt'.tr(),
              maxLines: 3,
              validator: _required,
            ),
            if (showOptions) ...[
              const SizedBox(height: 20),
              Text(
                'adminUi.exercises.options'.tr(),
                style: Theme.of(context).textTheme.sectionTitle?.copyWith(
                  color: context.ac.onSurface,
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: AppSpacing.sm),
              ...List.generate(_options.length, (index) {
                final option = _options[index];
                return Padding(
                  padding: const EdgeInsets.only(bottom: 8),
                  child: Row(
                    children: [
                      Checkbox(
                        value: option.isCorrect,
                        onChanged: (value) =>
                            _toggleCorrect(index, value ?? false),
                      ),
                      Expanded(
                        child: TextFormField(
                          controller: option.text,
                          decoration: InputDecoration(
                            labelText: 'adminUi.exercises.optionN'.tr(
                              args: [(index + 1).toString()],
                            ),
                          ),
                          validator: _required,
                        ),
                      ),
                      IconButton(
                        constraints: const BoxConstraints(
                          minWidth: 48,
                          minHeight: 48,
                        ),
                        tooltip: 'adminUi.exercises.removeOption'.tr(),
                        color: context.ac.error,
                        onPressed: () => _removeOption(index),
                        icon: const Icon(Icons.remove_circle_outline),
                      ),
                    ],
                  ),
                );
              }),
              Align(
                alignment: Alignment.centerLeft,
                child: TextButton.icon(
                  onPressed: _addOption,
                  icon: const Icon(Icons.add),
                  label: Text('adminUi.exercises.addOption'.tr()),
                ),
              ),
            ],
            if (_pairTypes.contains(_uiType)) ...[
              const SizedBox(height: AppSpacing.lg),
              _Field(
                controller: _pairs,
                label: _uiType == 'categorization'
                    ? 'adminUi.exercises.categoryPairs'.tr()
                    : 'adminUi.exercises.meaningPairs'.tr(),
                maxLines: 6,
                validator: _pairsValidator,
              ),
            ] else ...[
              const SizedBox(height: AppSpacing.lg),
              _Field(
                controller: _correctAnswer,
                label: _uiType == 'arrange_the_sentence'
                    ? 'adminUi.exercises.correctSentence'.tr()
                    : 'adminUi.exercises.correctAnswer'.tr(),
                validator: _uiType == 'short_writing_answer' ? null : _required,
              ),
            ],
            const SizedBox(height: AppSpacing.lg),
            _Field(
              controller: _explanation,
              label: 'adminUi.exercises.explanation'.tr(),
              maxLines: 2,
            ),
            const SizedBox(height: AppSpacing.lg),
            _Field(controller: _hint, label: 'adminUi.exercises.hint'.tr()),
            const SizedBox(height: AppSpacing.lg),
            _Field(
              controller: _audioUrl,
              label: 'adminUi.exercises.audioUrl'.tr(),
              keyboardType: TextInputType.url,
            ),
            const SizedBox(height: AppSpacing.lg),
            _Field(
              controller: _imageUrl,
              label: 'adminUi.exercises.imageUrl'.tr(),
              keyboardType: TextInputType.url,
            ),
            const SizedBox(height: AppSpacing.lg),
            Row(
              children: [
                Expanded(
                  child: _Field(
                    controller: _difficulty,
                    label: 'adminUi.exercises.difficulty'.tr(),
                    keyboardType: TextInputType.number,
                    validator: _difficultyValidator,
                  ),
                ),
                const SizedBox(width: AppSpacing.md),
                Expanded(
                  child: _Field(
                    controller: _points,
                    label: 'adminUi.exercises.points'.tr(),
                    keyboardType: TextInputType.number,
                    validator: _positiveInteger,
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _EditableOption {
  final TextEditingController text;
  bool isCorrect;

  final String? id, stored;
  _EditableOption({this.id, this.stored, this.isCorrect = false})
    : text = TextEditingController(text: stored);

  factory _EditableOption.fromModel(ExerciseOption option) => _EditableOption(
    id: option.id,
    stored: option.text,
    isCorrect: option.isCorrect,
  );

  void dispose() => text.dispose();
}

class _Field extends StatelessWidget {
  final TextEditingController controller;
  final String label;
  final int maxLines;
  final TextInputType? keyboardType;
  final String? Function(String?)? validator;

  const _Field({
    required this.controller,
    required this.label,
    this.maxLines = 1,
    this.keyboardType,
    this.validator,
  });

  @override
  Widget build(BuildContext context) => TextFormField(
    controller: controller,
    maxLines: maxLines,
    keyboardType: keyboardType,
    validator: validator,
    decoration: InputDecoration(labelText: label),
  );
}

class _ErrorBanner extends StatelessWidget {
  final String message;
  final VoidCallback? onRetry;

  /// What the button does when it is not a plain retry.
  final String? action;

  const _ErrorBanner({required this.message, this.onRetry, this.action});

  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.all(12),
    decoration: BoxDecoration(
      color: context.ac.errorContainer,
      borderRadius: BorderRadius.circular(AppRadius.md),
    ),
    child: Row(
      children: [
        Icon(Icons.error_outline, color: context.ac.error),
        const SizedBox(width: AppSpacing.sm),
        Expanded(
          child: Text(
            message,
            style: context.adminStyle(color: context.ac.error),
          ),
        ),
        if (onRetry != null)
          TextButton(
            onPressed: onRetry,
            child: Text(action ?? 'adminUi.exercises.retry'.tr()),
          ),
      ],
    ),
  );
}

class _EmptyState extends StatelessWidget {
  final VoidCallback onAdd;

  const _EmptyState({required this.onAdd});

  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(
      horizontal: AppSpacing.xl,
      vertical: 56,
    ),
    decoration: BoxDecoration(
      color: context.ac.surface,
      borderRadius: BorderRadius.circular(AppRadius.lg),
      border: Border.all(color: context.ac.outline),
    ),
    child: Column(
      children: [
        Icon(Icons.quiz_outlined, size: 48, color: context.ac.onSurfaceMuted),
        const SizedBox(height: AppSpacing.md),
        Text(
          'adminUi.exercises.noExercisesYet'.tr(),
          style: Theme.of(context).textTheme.sectionTitle?.copyWith(
            color: context.ac.onSurface,
            fontWeight: FontWeight.w700,
          ),
        ),
        const SizedBox(height: AppSpacing.sm),
        FilledButton.icon(
          onPressed: onAdd,
          icon: const Icon(Icons.add),
          label: Text('adminUi.exercises.addExercise'.tr()),
        ),
      ],
    ),
  );
}
