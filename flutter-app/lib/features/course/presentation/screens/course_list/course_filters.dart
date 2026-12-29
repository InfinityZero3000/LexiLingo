part of '../course_list_screen.dart';

class _QuickFilterBar extends StatelessWidget {
  final CourseProvider provider;

  const _QuickFilterBar({required this.provider});

  static const List<String> _cefrLevels = ['A1', 'A2', 'B1', 'B2', 'C1'];

  @override
  Widget build(BuildContext context) {
    final selectedLevel = provider.selectedLevel;
    final enrolledOnly = provider.showEnrolledOnly;

    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: SizedBox(
        height: 40,
        child: HorizontalShelf(
          child: ListView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: AppSpacing.lg),
            children: [
              if (provider.hasRecommendations) ...[
                _QuickPill(
                  key: const ValueKey('course-filter-recommended'),
                  label: 'recs.course'.tr(),
                  icon: Icons.auto_awesome_rounded,
                  isSelected: provider.showRecommendedOnly,
                  color: AppColorRoles.primary(
                    Theme.of(context).brightness == Brightness.dark,
                  ),
                  onTap: () => provider.setRecommendedOnly(
                    !provider.showRecommendedOnly,
                  ),
                ),
                const SizedBox(width: 8),
              ],
              _QuickPill(
                key: const ValueKey('course-filter-all'),
                label: 'course.langAll'.tr(),
                isSelected:
                    !provider.hasActiveFilters && !provider.showRecommendedOnly,
                color: AppColorRoles.primary(
                  Theme.of(context).brightness == Brightness.dark,
                ),
                onTap: () {
                  if (provider.hasActiveFilters) {
                    provider.clearFilters();
                  } else {
                    provider.setRecommendedOnly(false);
                  }
                },
              ),
              const SizedBox(width: 8),

              // "My Enrollments" pill
              _QuickPill(
                label: 'course.myEnrollments'.tr(),
                icon: Icons.school_rounded,
                isSelected: enrolledOnly,
                color: AppColors.orange,
                onTap: () {
                  provider.setClientFilters(enrolledOnly: !enrolledOnly);
                },
              ),
              const SizedBox(width: 8),

              // CEFR level pills
              for (final lvl in _cefrLevels) ...[
                _QuickPill(
                  label: courseLevelBadgeLabel(lvl),
                  isSelected: selectedLevel?.toUpperCase() == lvl,
                  level: lvl,
                  onTap: () {
                    final next = selectedLevel?.toUpperCase() == lvl
                        ? null
                        : lvl;
                    provider.filterByLevel(next);
                  },
                ),
                const SizedBox(width: 8),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

class _QuickPill extends StatelessWidget {
  final String label;
  final IconData? icon;
  final bool isSelected;
  final Color? color;
  final String? level;
  final VoidCallback onTap;

  const _QuickPill({
    super.key,
    required this.label,
    this.icon,
    required this.isSelected,
    this.color,
    this.level,
    required this.onTap,
  }) : assert((color == null) != (level == null));

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final code = level;
    final palette = code == null ? null : CefrBadge.colorsForLevel(code, theme);
    final accent = palette?.foreground ?? AppColorRoles.accent(color!, isDark);
    final onSolid =
        palette?.onSolid ??
        (ThemeData.estimateBrightnessForColor(accent) == Brightness.light
            ? AppColors.backgroundDark
            : AppColors.surfaceLight);
    final foreground = isSelected ? onSolid : accent;
    final restingFill = isDark
        ? AppColors.surfaceDarkElevated.withValues(alpha: 0.94)
        : AppColors.surfaceLight.withValues(alpha: 0.96);
    return Material(
      color: Colors.transparent,
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(AppRadius.pill),
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 180),
          curve: Curves.easeOutCubic,
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
          decoration: BoxDecoration(
            color: isSelected ? accent : palette?.background ?? restingFill,
            border: Border.all(
              color: isSelected
                  ? accent
                  : theme.colorScheme.outlineVariant.withValues(
                      alpha: isDark ? 0.45 : 0.65,
                    ),
            ),
            borderRadius: BorderRadius.circular(AppRadius.pill),
            boxShadow: isSelected ? AppShadows.softLow(theme) : const [],
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (icon != null) ...[
                Icon(icon, size: 15, color: foreground),
                const SizedBox(width: 6),
              ],
              Text(
                label,
                style: theme.textTheme.labelMedium?.copyWith(
                  color: foreground,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Filter Sheet Widget
class _FilterSheet extends StatefulWidget {
  const _FilterSheet();

  @override
  State<_FilterSheet> createState() => _FilterSheetState();
}

class _FilterSheetState extends State<_FilterSheet> {
  late String? _language;
  late String? _level;
  late String? _categorySlug;
  late bool _enrolledOnly;
  late String _sortOrder;
  late bool _recommendedOnly;

  static const _levels = <String?>[null, 'A1', 'A2', 'B1', 'B2', 'C1', 'C2'];

  static const _sortOptions = [
    ('course.sort.default', 'default', Icons.sort),
    ('course.sort.lessons', 'lessons', Icons.book_outlined),
    ('course.sort.xp', 'xp', Icons.star_outline),
    ('course.sort.az', 'az', Icons.sort_by_alpha),
  ];

  @override
  void initState() {
    super.initState();
    final p = context.read<CourseProvider>();
    _language = p.selectedLanguage;
    _level = p.selectedLevel;
    _categorySlug = p.selectedCategorySlug;
    _enrolledOnly = p.showEnrolledOnly;
    _sortOrder = p.sortOrder;
    _recommendedOnly = p.showRecommendedOnly;
  }

  bool get _hasAnyFilter =>
      _language != null ||
      _level != null ||
      _categorySlug != null ||
      _enrolledOnly ||
      _sortOrder != 'default' ||
      _recommendedOnly;

  Future<void> _applyFilters() async {
    final provider = context.read<CourseProvider>();
    final serverParamsChanged =
        _language != provider.selectedLanguage ||
        _level != provider.selectedLevel;

    // Apply client-side filters first (instant)
    provider.setClientFilters(
      categorySlug: _categorySlug,
      clearCategory: _categorySlug == null,
      enrolledOnly: _enrolledOnly,
      sortOrder: _sortOrder,
    );
    provider.setRecommendedOnly(_recommendedOnly);

    if (serverParamsChanged) {
      await provider.loadCourses(page: 1, language: _language, level: _level);
    }

    if (mounted) Navigator.pop(context);
  }

  void _clearAll() {
    setState(() {
      _language = null;
      _level = null;
      _categorySlug = null;
      _enrolledOnly = false;
      _sortOrder = 'default';
      _recommendedOnly = false;
    });
  }

  @override
  Widget build(BuildContext context) {
    final provider = context.watch<CourseProvider>();
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final primaryAccent = AppColorRoles.primary(isDark);
    final categories = provider.categories;

    return DraggableScrollableSheet(
      initialChildSize: 0.75,
      minChildSize: 0.4,
      maxChildSize: 0.92,
      expand: false,
      builder: (context, scrollController) {
        return Container(
          decoration: BoxDecoration(
            color: Theme.of(context).colorScheme.surface,
            borderRadius: const BorderRadius.vertical(
              top: Radius.circular(AppRadius.xl),
            ),
          ),
          child: Column(
            children: [
              // Handle + header (fixed)
              Padding(
                padding: const EdgeInsets.fromLTRB(20, AppSpacing.md, 20, 0),
                child: Column(
                  children: [
                    Center(
                      child: Container(
                        width: 40,
                        height: 4,
                        decoration: BoxDecoration(
                          color: AppColors.grey300,
                          borderRadius: BorderRadius.circular(2),
                        ),
                      ),
                    ),
                    const SizedBox(height: 16),
                    Row(
                      children: [
                        Container(
                          padding: const EdgeInsets.all(10),
                          decoration: BoxDecoration(
                            color: primaryAccent,
                            borderRadius: BorderRadius.circular(AppRadius.md),
                          ),
                          child: Icon(
                            Icons.tune_rounded,
                            color: isDark
                                ? AppColors.backgroundDark
                                : AppColors.surfaceLight,
                            size: 20,
                          ),
                        ),
                        const SizedBox(width: 12),
                        Flexible(
                          child: Text(
                            'course.filterCourses'.tr(),
                            style: Theme.of(context).textTheme.titleLarge
                                ?.copyWith(fontWeight: FontWeight.bold),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                        const Spacer(),
                        if (_hasAnyFilter)
                          TextButton(
                            onPressed: _clearAll,
                            style: TextButton.styleFrom(
                              foregroundColor: AppColors.errorBright,
                            ),
                            child: Text('common.clear'.tr()),
                          ),
                      ],
                    ),
                    const SizedBox(height: 4),
                  ],
                ),
              ),
              const Divider(height: 1),

              // Scrollable filter sections
              Expanded(
                child: ListView(
                  controller: scrollController,
                  padding: const EdgeInsets.fromLTRB(20, AppSpacing.lg, 20, 16),
                  children: [
                    if (provider.hasRecommendations) ...[
                      Wrap(
                        spacing: 8,
                        runSpacing: 8,
                        children: [
                          _Chip(
                            key: const ValueKey('sheet-recommended'),
                            label: 'recs.course'.tr(),
                            isSelected: _recommendedOnly,
                            color: primaryAccent,
                            onTap: () =>
                                setState(() => _recommendedOnly = true),
                          ),
                          _Chip(
                            key: const ValueKey('sheet-all-courses'),
                            label: 'course.langAll'.tr(),
                            isSelected: !_recommendedOnly,
                            color: AppColors.grey500,
                            onTap: () =>
                                setState(() => _recommendedOnly = false),
                          ),
                        ],
                      ),
                      const SizedBox(height: 24),
                    ],
                    // ── Language ──────────────────────────────────────
                    _SectionHeader(label: 'common.language'.tr()),
                    const SizedBox(height: 12),
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: [
                        _Chip(
                          label: 'course.langAll'.tr(),
                          isSelected: _language == null,
                          color: AppColors.grey500,
                          onTap: () => setState(() => _language = null),
                        ),
                        _Chip(
                          label: 'course.langEnglish'.tr(),
                          isSelected:
                              _language == 'en' || _language == 'English',
                          color: primaryAccent,
                          prefix: _LangBadge(
                            'EN',
                            primaryAccent,
                            _language == 'en' || _language == 'English',
                          ),
                          onTap: () => setState(() => _language = 'en'),
                        ),
                        _Chip(
                          label: 'course.langSpanish'.tr(),
                          isSelected:
                              _language == 'es' || _language == 'Spanish',
                          color: AppColors.orange,
                          prefix: _LangBadge(
                            'ES',
                            AppColors.orange,
                            _language == 'es' || _language == 'Spanish',
                          ),
                          onTap: () => setState(() => _language = 'es'),
                        ),
                        _Chip(
                          label: 'course.langVietnamese'.tr(),
                          isSelected:
                              _language == 'vi' || _language == 'Vietnamese',
                          color: AppColors.errorBright,
                          prefix: _LangBadge(
                            'VI',
                            AppColors.errorBright,
                            _language == 'vi' || _language == 'Vietnamese',
                          ),
                          onTap: () => setState(() => _language = 'vi'),
                        ),
                      ],
                    ),

                    const SizedBox(height: 24),

                    // ── Level ─────────────────────────────────────────
                    _SectionHeader(label: 'common.level'.tr()),
                    const SizedBox(height: 12),
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: _levels
                          .map(
                            (e) => _Chip(
                              label: e == null
                                  ? 'course.langAll'.tr()
                                  : courseLevelBadgeLabel(e),
                              isSelected: _level?.toUpperCase() == e,
                              color: e == null ? AppColors.grey500 : null,
                              level: e,
                              onTap: () => setState(() => _level = e),
                            ),
                          )
                          .toList(),
                    ),

                    // ── Category ──────────────────────────────────────
                    if (categories.isNotEmpty) ...[
                      const SizedBox(height: 24),
                      _SectionHeader(label: 'topics.category'.tr()),
                      const SizedBox(height: 12),
                      Wrap(
                        spacing: 8,
                        runSpacing: 8,
                        children: [
                          _Chip(
                            label: 'course.langAll'.tr(),
                            isSelected: _categorySlug == null,
                            color: AppColors.grey500,
                            onTap: () => setState(() => _categorySlug = null),
                          ),
                          ...categories.map(
                            (cat) => _Chip(
                              label: courseCategoryTitle(cat),
                              isSelected: _categorySlug == cat.slug,
                              color: courseCategoryColor(
                                colorHex: cat.color,
                                slugOrName: cat.slug,
                                isDark: isDark,
                              ),
                              onTap: () => setState(
                                () => _categorySlug = _categorySlug == cat.slug
                                    ? null
                                    : cat.slug,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ],

                    const SizedBox(height: 24),

                    // ── Enrolled ──────────────────────────────────────
                    _SectionHeader(label: 'course.myEnrollments'.tr()),
                    const SizedBox(height: 12),
                    GestureDetector(
                      onTap: () =>
                          setState(() => _enrolledOnly = !_enrolledOnly),
                      child: AnimatedContainer(
                        duration: const Duration(milliseconds: 200),
                        padding: const EdgeInsets.symmetric(
                          horizontal: AppSpacing.lg,
                          vertical: AppSpacing.md,
                        ),
                        decoration: BoxDecoration(
                          color: _enrolledOnly
                              ? AppColors.warningDark.withValues(alpha: 0.12)
                              : AppColors.grey500.withValues(alpha: 0.07),
                          borderRadius: BorderRadius.circular(AppRadius.lg),
                        ),
                        child: Row(
                          children: [
                            Icon(
                              Icons.school,
                              size: 18,
                              color: _enrolledOnly
                                  ? AppColors.warningDark
                                  : AppColors.grey500,
                            ),
                            const SizedBox(width: 10),
                            Flexible(
                              child: Text(
                                'course.showEnrolledOnly'.tr(),
                                style: Theme.of(context).textTheme.bodyMedium
                                    ?.copyWith(
                                      fontWeight: FontWeight.w600,

                                      color: _enrolledOnly
                                          ? AppColors.warningDark
                                          : (isDark
                                                ? AppColors.textOnDarkSecondary
                                                : AppColors.textDark),
                                    ),
                                maxLines: 2,
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                            const Spacer(),
                            Switch.adaptive(
                              value: _enrolledOnly,
                              onChanged: (v) =>
                                  setState(() => _enrolledOnly = v),
                              activeThumbColor: AppColors.warningDark,
                              activeTrackColor: AppColors.warningDark
                                  .withValues(alpha: 0.4),
                            ),
                          ],
                        ),
                      ),
                    ),

                    const SizedBox(height: 24),

                    // ── Sort By ───────────────────────────────────────
                    _SectionHeader(label: 'course.sortBy'.tr()),
                    const SizedBox(height: 12),
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: _sortOptions
                          .map(
                            (s) => _Chip(
                              label: s.$1.tr(),
                              isSelected: _sortOrder == s.$2,
                              color: AppColors.primary,
                              prefix: Icon(
                                s.$3,
                                size: 14,
                                color: _sortOrder == s.$2
                                    ? AppColors.textInverted
                                    : AppColors.primary,
                              ),
                              onTap: () => setState(() => _sortOrder = s.$2),
                            ),
                          )
                          .toList(),
                    ),

                    const SizedBox(height: 32),
                  ],
                ),
              ),

              // Apply button (fixed at bottom)
              Container(
                padding: EdgeInsets.fromLTRB(
                  20,
                  AppSpacing.md,
                  20,
                  12 + MediaQuery.of(context).padding.bottom,
                ),
                decoration: BoxDecoration(
                  color: Theme.of(context).colorScheme.surface,
                  border: Border(
                    top: BorderSide(
                      color: isDark
                          ? AppColors.borderDarkSoft
                          : AppColors.grey300,
                    ),
                  ),
                ),
                child: SizedBox(
                  width: double.infinity,
                  height: 50,
                  child: FilledButton(
                    onPressed: _applyFilters,
                    style: FilledButton.styleFrom(
                      backgroundColor: primaryAccent,
                      shape: RoundedRectangleBorder(
                        borderRadius: AppRadius.mdAll,
                      ),
                    ),
                    child: Text(
                      'course.applyFilters'.tr(),
                      style: Theme.of(context).textTheme.bodyLarge?.copyWith(
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                  ),
                ),
              ),
            ],
          ),
        );
      },
    );
  }
}

/// Compact section header row used inside _FilterSheet
class _SectionHeader extends StatelessWidget {
  final String label;

  const _SectionHeader({required this.label});

  @override
  Widget build(BuildContext context) {
    return Text(
      label,
      style: Theme.of(
        context,
      ).textTheme.bodyLarge?.copyWith(fontWeight: FontWeight.bold),
    );
  }
}

/// Animated filter chip used inside _FilterSheet
class _Chip extends StatelessWidget {
  final String label;
  final bool isSelected;
  final Color? color;
  final String? level;
  final Widget? prefix;
  final VoidCallback onTap;

  const _Chip({
    super.key,
    required this.label,
    required this.isSelected,
    this.color,
    this.level,
    this.prefix,
    required this.onTap,
  }) : assert((color == null) != (level == null));

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final code = level;
    final palette = code == null ? null : CefrBadge.colorsForLevel(code, theme);
    final accent = palette?.foreground ?? color!;
    final onSolid = palette?.onSolid ?? AppColors.textInverted;
    return TapTarget(
      onTap: onTap,
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 180),
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.lg,
          vertical: 8,
        ),
        decoration: BoxDecoration(
          gradient: isSelected && palette == null
              ? LinearGradient(colors: [accent, accent.withValues(alpha: 0.8)])
              : null,
          color: isSelected
              ? palette?.foreground
              : palette?.background ?? accent.withValues(alpha: 0.1),
          borderRadius: BorderRadius.circular(AppRadius.xl),
          boxShadow: isSelected
              ? [
                  BoxShadow(
                    color: accent.withValues(alpha: 0.3),
                    blurRadius: 8,
                    offset: const Offset(0, 2),
                  ),
                ]
              : null,
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            if (prefix != null) ...[prefix!, const SizedBox(width: 6)],
            Text(
              label,
              style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                color: isSelected ? onSolid : accent,
                fontWeight: FontWeight.w600,
              ),
            ),
            if (isSelected) ...[
              const SizedBox(width: 4),
              Icon(Icons.check, size: 14, color: onSolid),
            ],
          ],
        ),
      ),
    );
  }
}
