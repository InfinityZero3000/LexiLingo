part of '../vocab_library_page.dart';

class _AddWordSheet extends StatefulWidget {
  final VocabProvider provider;
  const _AddWordSheet({required this.provider});

  @override
  State<_AddWordSheet> createState() => _AddWordSheetState();
}

class _AddWordSheetState extends State<_AddWordSheet> {
  final _wordController = TextEditingController();
  final _defController = TextEditingController();
  final _exampleController = TextEditingController();

  final _wordFocus = FocusNode();

  // Long enough that a pause in the middle of a word is not looked up.
  static const _lookupDelay = Duration(milliseconds: 1200);

  Timer? _debounce;
  String _word = '';
  String _filledDef = '';
  String _filledExample = '';
  bool _isLooking = false;
  bool? _wordFound; // null = not checked, true = found, false = not found
  String? _ipa;
  String? _audioUrl;
  String? _partOfSpeech;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    _wordController.addListener(_onWordChanged);
    _wordFocus.addListener(_onWordFocusChanged);
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _wordFocus.dispose();
    _wordController.dispose();
    _defController.dispose();
    _exampleController.dispose();
    super.dispose();
  }

  void _onWordChanged() {
    final text = _wordController.text.trim();
    // The controller also fires when only the cursor moves.
    if (text == _word) return;
    _word = text;
    _debounce?.cancel();
    setState(() {
      _wordFound = null;
      _ipa = null;
      _audioUrl = null;
      _partOfSpeech = null;
      _isLooking = false;
    });
    if (text.isEmpty) return;
    _debounce = Timer(_lookupDelay, _lookUp);
  }

  /// Leaving the field means the word is finished: do not wait out the delay.
  void _onWordFocusChanged() {
    if (_wordFocus.hasFocus || !(_debounce?.isActive ?? false)) return;
    _debounce?.cancel();
    // Closing the sheet also drops focus; nothing is left to look up.
    if (!mounted || !(ModalRoute.of(context)?.isCurrent ?? true)) return;
    _lookUp();
  }

  Future<void> _lookUp() async {
    final text = _word;
    setState(() => _isLooking = true);
    final result = await widget.provider.lookupWord(text);
    if (!mounted || _word != text) return;
    setState(() {
      _isLooking = false;
      _wordFound = result.found;
      _ipa = result.pronunciation;
      _audioUrl = result.audioUrl;
      _partOfSpeech = result.partOfSpeech;
      _filledDef = _autoFill(_defController, _filledDef, result.definition);
      _filledExample = _autoFill(
        _exampleController,
        _filledExample,
        result.example,
      );
    });
  }

  /// Replaces only an empty field or our own earlier fill, never the learner's text.
  String _autoFill(
    TextEditingController controller,
    String filled,
    String? value,
  ) {
    if (controller.text.isNotEmpty && controller.text != filled) return filled;
    return controller.text = value ?? '';
  }

  Future<void> _save() async {
    final word = _wordController.text.trim();
    final def = _defController.text.trim();
    if (word.isEmpty || def.isEmpty) return;

    setState(() => _saving = true);
    final ok = await widget.provider.addWord(
      word,
      def,
      pronunciation: _ipa,
      audioUrl: _audioUrl,
      example: _exampleController.text.trim().isEmpty
          ? null
          : _exampleController.text.trim(),
      partOfSpeech: _partOfSpeech,
    );
    if (!mounted) return;
    setState(() => _saving = false);

    if (ok) {
      Navigator.pop(context);
    } else {
      AppNotifier.error(
        widget.provider.errorMessage ?? 'vocabulary.failedToSaveWord'.tr(),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final bottomPadding = MediaQuery.of(context).viewInsets.bottom;

    return Container(
      decoration: BoxDecoration(
        color: cs.surface,
        borderRadius: const BorderRadius.vertical(
          top: Radius.circular(AppRadius.xl),
        ),
      ),
      padding: EdgeInsets.fromLTRB(
        AppSpacing.xl,
        AppSpacing.lg,
        AppSpacing.xl,
        AppSpacing.xl + bottomPadding,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Drag handle
          Center(
            child: Container(
              width: 40,
              height: 4,
              margin: const EdgeInsets.only(bottom: 20),
              decoration: BoxDecoration(
                color: cs.onSurfaceVariant.withValues(alpha: 0.3),
                borderRadius: BorderRadius.circular(2),
              ),
            ),
          ),

          // Title
          Text(
            'vocabulary.addNewWord'.tr(),
            style: Theme.of(context).textTheme.titleLarge!.copyWith(
              fontWeight: FontWeight.bold,
              color: cs.onSurface,
            ),
          ),
          const SizedBox(height: 20),

          // Word field + spell-check indicator
          TextField(
            controller: _wordController,
            focusNode: _wordFocus,
            autofocus: true,
            textCapitalization: TextCapitalization.none,
            style: Theme.of(
              context,
            ).textTheme.bodyLarge!.copyWith(color: cs.onSurface),
            decoration: InputDecoration(
              labelText: 'vocabulary.wordLabel'.tr(),
              hintText: 'vocabulary.wordInputHint'.tr(),
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(AppRadius.md),
              ),
              prefixIcon: const Icon(Icons.abc_rounded),
              suffixIcon: _buildWordStatus(),
            ),
          ),

          // IPA + part-of-speech row
          if (_ipa != null || _partOfSpeech != null) ...[
            Wrap(
              spacing: AppSpacing.sm,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                if (_ipa case final ipa?)
                  SpeakIconButton(
                    key: ValueKey(_word),
                    text: _word,
                    audioUrl: _audioUrl,
                    builder:
                        (
                          context,
                          onTap, {
                          required isLoading,
                          required isPlaying,
                        }) => _InfoChip(
                          icon: isPlaying
                              ? Icons.graphic_eq_rounded
                              : isLoading
                              ? Icons.hourglass_empty_rounded
                              : Icons.volume_up_rounded,
                          label: ipa,
                          color: cs.primary,
                          onTap: onTap,
                        ),
                  ),
                if (_partOfSpeech != null)
                  _InfoChip(
                    icon: Icons.label_outline,
                    label: _partOfSpeech!,
                    color: isDark ? AppColors.teal : AppColors.teal,
                  ),
              ],
            ),
          ],

          const SizedBox(height: 16),

          // Definition field
          TextField(
            controller: _defController,
            maxLines: 3,
            style: Theme.of(
              context,
            ).textTheme.bodyLarge!.copyWith(color: cs.onSurface),
            decoration: InputDecoration(
              labelText: 'vocabulary.definition'.tr(),
              hintText: 'vocabulary.definitionHint'.tr(),
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(AppRadius.md),
              ),
              prefixIcon: const Padding(
                padding: EdgeInsets.only(bottom: 40),
                child: Icon(Icons.menu_book_outlined),
              ),
            ),
          ),

          const SizedBox(height: 16),

          // Example field
          TextField(
            controller: _exampleController,
            maxLines: 2,
            style: Theme.of(
              context,
            ).textTheme.bodyLarge!.copyWith(color: cs.onSurface),
            decoration: InputDecoration(
              labelText: 'vocabulary.exampleSentenceLabel'.tr(),
              hintText: 'vocabulary.exampleSentenceHint'.tr(),
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(AppRadius.md),
              ),
              prefixIcon: const Padding(
                padding: EdgeInsets.only(bottom: AppSpacing.xl),
                child: Icon(Icons.format_quote_outlined),
              ),
            ),
          ),

          const SizedBox(height: 24),

          // Action buttons
          Row(
            children: [
              Expanded(
                child: TextButton(
                  onPressed: () => Navigator.pop(context),
                  child: Text('common.cancel'.tr()),
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                flex: 2,
                child: ElevatedButton(
                  onPressed: _saving ? null : _save,
                  style: ElevatedButton.styleFrom(
                    backgroundColor: Theme.of(context).colorScheme.primary,
                    foregroundColor: Theme.of(context).colorScheme.onPrimary,
                    padding: const EdgeInsets.symmetric(
                      vertical: AppSpacing.lg,
                    ),
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(AppRadius.md),
                    ),
                  ),
                  child: _saving
                      ? const SizedBox(
                          width: 20,
                          height: 20,
                          child: AppLoader(),
                        )
                      : Text(
                          'vocabulary.saveWord'.tr(),
                          style: Theme.of(context).textTheme.bodyLarge!
                              .copyWith(
                                fontWeight: FontWeight.bold,
                                color: cs.onPrimary,
                              ),
                        ),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget? _buildWordStatus() {
    if (_isLooking) {
      return const Padding(
        padding: EdgeInsets.all(AppSpacing.md),
        child: SizedBox(width: 20, height: 20, child: AppLoader()),
      );
    }
    if (_wordFound == true) {
      return Icon(Icons.check_circle_rounded, color: context.status.success);
    }
    if (_wordFound == false) {
      return Tooltip(
        message: 'vocabulary.wordNotFound'.tr(),
        child: Icon(Icons.warning_amber_rounded, color: AppColors.goldDark),
      );
    }
    return null;
  }
}
