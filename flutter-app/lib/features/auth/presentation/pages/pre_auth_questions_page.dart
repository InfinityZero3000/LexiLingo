import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/core/l10n/ui_text.dart';
import 'package:lexilingo_app/core/l10n/app_localizations.dart';
import 'package:lexilingo_app/core/widgets/language_flag.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/widgets/language_switcher_button.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/auth/presentation/pages/onboarding_page.dart'
    show kOnboardingSurveySteps;

/// Answers collected during the pre-authentication onboarding flow.
class PreAuthAnswers {
  final String name;
  final String nativeLanguage;

  const PreAuthAnswers({required this.name, required this.nativeLanguage});

  Map<String, dynamic> toJson() => {
    'name': name,
    'native_language': nativeLanguage,
  };

  factory PreAuthAnswers.fromJson(Map<String, dynamic> json) => PreAuthAnswers(
    name: json['name'] as String? ?? '',
    nativeLanguage: json['native_language'] as String? ?? 'vi',
  );
}

class PreAuthQuestionsPage extends StatefulWidget {
  final void Function(PreAuthAnswers answers) onComplete;
  final VoidCallback onBack;
  final VoidCallback? onLogin;

  const PreAuthQuestionsPage({
    super.key,
    required this.onComplete,
    required this.onBack,
    this.onLogin,
  });

  @override
  State<PreAuthQuestionsPage> createState() => _PreAuthQuestionsPageState();
}

class _PreAuthQuestionsPageState extends State<PreAuthQuestionsPage>
    with TickerProviderStateMixin {
  final PageController _pageController = PageController();
  final TextEditingController _nameController = TextEditingController();

  int _currentPage = 0;
  String _selectedLanguage = 'vi';
  UiText? _nameError;

  late final AnimationController _fadeController;
  late final Animation<double> _fadeAnimation;

  static const int _totalPages = 2;

  static final List<_LangOption> _languages = [
    ...AppLocales.supportedLocales.map(
      (locale) => _LangOption(
        locale.languageCode,
        AppLocales.nameOf(locale.languageCode),
      ),
    ),
    const _LangOption('other', 'preAuth.otherLanguage'),
  ];

  @override
  void initState() {
    super.initState();
    _fadeController = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 400),
    );
    _fadeAnimation = CurvedAnimation(
      parent: _fadeController,
      curve: Curves.easeOut,
    );
    _fadeController.forward();
  }

  @override
  void dispose() {
    _pageController.dispose();
    _nameController.dispose();
    _fadeController.dispose();
    super.dispose();
  }

  void _goNext() {
    if (_currentPage == 0) {
      final trimmed = _nameController.text.trim();
      if (trimmed.isEmpty) {
        setState(() => _nameError = UiText.key('auth.pleaseEnterName'));
        return;
      }
      setState(() => _nameError = null);
    }

    if (_currentPage < _totalPages - 1) {
      _pageController.nextPage(
        duration: const Duration(milliseconds: 280),
        curve: Curves.easeOutCubic,
      );
    } else {
      widget.onComplete(
        PreAuthAnswers(
          name: _nameController.text.trim(),
          nativeLanguage: _selectedLanguage,
        ),
      );
    }
  }

  void _goBack() {
    if (_currentPage > 0) {
      _pageController.previousPage(
        duration: const Duration(milliseconds: 280),
        curve: Curves.easeOutCubic,
      );
    } else {
      widget.onBack();
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;

    return Scaffold(
      backgroundColor: isDark
          ? AppColors.accentMintDark
          : AppColors.backgroundLight,
      body: FadeTransition(
        opacity: _fadeAnimation,
        child: SafeArea(
          child: Align(
            alignment: Alignment.topCenter,
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 680),
              child: Padding(
                padding: const EdgeInsets.fromLTRB(20, AppSpacing.lg, 20, 20),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    // Top bar
                    Row(
                      children: [
                        IconButton(
                          onPressed: _goBack,
                          tooltip: 'common.back'.tr(),
                          icon: Icon(
                            Icons.arrow_back_rounded,
                            color: isDark
                                ? AppColors.onGradient
                                : Theme.of(context).colorScheme.onSurface,
                          ),
                        ),
                        Expanded(
                          child: Text(
                            'preAuth.quickSetup'.tr(),
                            textAlign: TextAlign.center,
                            style: theme.textTheme.titleMedium?.copyWith(
                              fontWeight: FontWeight.w600,
                              color: isDark
                                  ? AppColors.onGradient
                                  : Theme.of(context).colorScheme.onSurface,
                            ),
                          ),
                        ),
                        Text(
                          '${_currentPage + 1}/$kOnboardingSurveySteps',
                          style: theme.textTheme.labelLarge?.copyWith(
                            color: isDark
                                ? Colors.white60
                                : Theme.of(
                                    context,
                                  ).colorScheme.onSurfaceVariant,
                          ),
                        ),
                        const SizedBox(width: 6),
                        const LanguageSwitcherButton(),
                      ],
                    ),
                    const SizedBox(height: 10),
                    // Progress bar
                    ClipRRect(
                      borderRadius: BorderRadius.circular(AppRadius.pill),
                      child: LinearProgressIndicator(
                        value: (_currentPage + 1) / kOnboardingSurveySteps,
                        minHeight: 6,
                        backgroundColor: isDark
                            ? AppColors.slate800
                            : AppColors.slate200,
                        valueColor: const AlwaysStoppedAnimation(
                          AppColors.accentMint,
                        ),
                      ),
                    ),
                    const SizedBox(height: 20),
                    // Pages
                    Expanded(
                      child: PageView(
                        controller: _pageController,
                        physics: const NeverScrollableScrollPhysics(),
                        onPageChanged: (index) {
                          setState(() => _currentPage = index);
                        },
                        children: [
                          _buildNameStep(context, isDark, theme),
                          _buildLanguageStep(context, isDark, theme),
                        ],
                      ),
                    ),
                    const SizedBox(height: AppSpacing.md),
                    // Continue button
                    SizedBox(
                      width: double.infinity,
                      height: 54,
                      child: FilledButton(
                        onPressed: _goNext,
                        style: FilledButton.styleFrom(
                          backgroundColor: AppColors.accentMint,
                          foregroundColor: AppColors.accentMintDark,
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(AppRadius.md),
                          ),
                          elevation: 0,
                        ),
                        child: Text(
                          _currentPage < _totalPages - 1
                              ? 'preAuth.continue'.tr()
                              : 'preAuth.createMyAccount'.tr(),
                          style: Theme.of(context).textTheme.bodyLarge
                              ?.copyWith(fontWeight: FontWeight.bold),
                        ),
                      ),
                    ),
                    if (_currentPage == _totalPages - 1) ...[
                      const SizedBox(height: 10),
                      SizedBox(
                        width: double.infinity,
                        height: 48,
                        child: TextButton(
                          onPressed: widget.onLogin,
                          child: Text(
                            'auth.alreadyHaveAccount'.tr(),
                            style: TextStyle(
                              color: isDark
                                  ? Colors.white60
                                  : Theme.of(
                                      context,
                                    ).colorScheme.onSurfaceVariant,
                              fontWeight: FontWeight.w500,
                            ),
                          ),
                        ),
                      ),
                    ],
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildNameStep(BuildContext context, bool isDark, ThemeData theme) {
    return SingleChildScrollView(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const SizedBox(height: 20),
          // Icon
          Center(
            child: Container(
              width: 80,
              height: 80,
              decoration: BoxDecoration(
                color: AppColors.accentMint.withValues(alpha: 0.15),
                shape: BoxShape.circle,
              ),
              child: const Icon(
                Icons.person_outline_rounded,
                size: 44,
                color: AppColors.accentMint,
              ),
            ),
          ),
          const SizedBox(height: AppSpacing.xl),
          Text(
            'preAuth.nameQuestion'.tr(),
            textAlign: TextAlign.center,
            style: theme.textTheme.headlineSmall?.copyWith(
              fontWeight: FontWeight.bold,
              color: isDark
                  ? AppColors.onGradient
                  : Theme.of(context).colorScheme.onSurface,
              height: 1.2,
            ),
          ),
          const SizedBox(height: 10),
          Text(
            'preAuth.nameHint'.tr(),
            textAlign: TextAlign.center,
            style: theme.textTheme.bodyMedium?.copyWith(
              color: isDark
                  ? Colors.white60
                  : Theme.of(context).colorScheme.onSurfaceVariant,
            ),
          ),
          const SizedBox(height: AppSpacing.xxl),
          TextField(
            controller: _nameController,
            autofocus: true,
            textCapitalization: TextCapitalization.words,
            style: theme.textTheme.bodyLarge?.copyWith(
              color: isDark
                  ? AppColors.onGradient
                  : Theme.of(context).colorScheme.onSurface,
              fontWeight: FontWeight.w500,
            ),
            decoration: InputDecoration(
              hintText: 'preAuth.namePlaceholder'.tr(),
              hintStyle: TextStyle(
                color: isDark
                    ? Colors.white38
                    : Theme.of(context).colorScheme.onSurfaceVariant,
              ),
              prefixIcon: const Icon(
                Icons.badge_outlined,
                color: AppColors.accentMint,
              ),
              errorText: _nameError?.resolve(),
              filled: true,
              fillColor: isDark
                  ? AppColors.slate800.withValues(alpha: 0.6)
                  : AppColors.onGradient,
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(AppRadius.md),
                borderSide: BorderSide.none,
              ),
              focusedBorder: OutlineInputBorder(
                borderRadius: BorderRadius.circular(AppRadius.md),
                borderSide: const BorderSide(
                  color: AppColors.accentMint,
                  width: 2,
                ),
              ),
              contentPadding: const EdgeInsets.symmetric(
                horizontal: AppSpacing.lg,
                vertical: AppSpacing.lg,
              ),
            ),
            onSubmitted: (_) => _goNext(),
          ),
          const SizedBox(height: AppSpacing.lg),
          Text(
            'preAuth.nameChangeLater'.tr(),
            textAlign: TextAlign.center,
            style: theme.textTheme.labelMedium?.copyWith(
              color: isDark
                  ? Colors.white38
                  : Theme.of(context).colorScheme.onSurfaceVariant,
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildLanguageStep(
    BuildContext context,
    bool isDark,
    ThemeData theme,
  ) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const SizedBox(height: AppSpacing.sm),
        Text(
          'preAuth.nativeLanguageQuestion'.tr(),
          textAlign: TextAlign.center,
          style: theme.textTheme.headlineSmall?.copyWith(
            fontWeight: FontWeight.bold,
            color: isDark
                ? AppColors.onGradient
                : Theme.of(context).colorScheme.onSurface,
            height: 1.2,
          ),
        ),
        const SizedBox(height: AppSpacing.sm),
        Text(
          'preAuth.nativeLanguageHint'.tr(),
          textAlign: TextAlign.center,
          style: theme.textTheme.bodyMedium?.copyWith(
            color: isDark
                ? Colors.white60
                : Theme.of(context).colorScheme.onSurfaceVariant,
          ),
        ),
        const SizedBox(height: 20),
        Expanded(
          child: GridView.count(
            crossAxisCount: 2,
            crossAxisSpacing: 12,
            mainAxisSpacing: 12,
            childAspectRatio: 2.4,
            children: _languages.map((lang) {
              final isSelected = _selectedLanguage == lang.code;
              return GestureDetector(
                onTap: () => setState(() => _selectedLanguage = lang.code),
                child: AnimatedContainer(
                  duration: const Duration(milliseconds: 200),
                  decoration: BoxDecoration(
                    color: isSelected
                        ? AppColors.accentMint.withValues(alpha: 0.2)
                        : isDark
                        ? AppColors.slate800.withValues(alpha: 0.5)
                        : AppColors.onGradient,
                    border: Border.all(
                      color: isSelected
                          ? AppColors.accentMint
                          : isDark
                          ? AppColors.slate800
                          : AppColors.slate200,
                      width: isSelected ? 2 : 1,
                    ),
                    borderRadius: BorderRadius.circular(AppRadius.md),
                  ),
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      _LanguageOptionIcon(code: lang.code),
                      const SizedBox(width: AppSpacing.sm),
                      Flexible(
                        child: Text(
                          lang.localizedLabel(context),
                          style: theme.textTheme.bodyMedium?.copyWith(
                            fontWeight: isSelected
                                ? FontWeight.w700
                                : FontWeight.w500,
                            color: isSelected
                                ? AppColors.accentMint
                                : isDark
                                ? AppColors.onGradient
                                : Theme.of(context).colorScheme.onSurface,
                          ),
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                      if (isSelected) ...[
                        const SizedBox(width: AppSpacing.xs),
                        const Icon(
                          Icons.check_circle_rounded,
                          color: AppColors.accentMint,
                          size: 18,
                        ),
                      ],
                    ],
                  ),
                ),
              );
            }).toList(),
          ),
        ),
      ],
    );
  }
}

class _LangOption {
  final String code;
  final String label;

  const _LangOption(this.code, this.label);

  String localizedLabel(BuildContext context) {
    if (code == 'other') {
      return label.tr();
    }
    return label;
  }
}

class _LanguageOptionIcon extends StatelessWidget {
  const _LanguageOptionIcon({required this.code});

  final String code;

  @override
  Widget build(BuildContext context) {
    if (code == 'other') {
      return const Icon(Icons.public, size: 20);
    }

    return LanguageFlag(languageCode: code, width: 24, height: 24);
  }
}
