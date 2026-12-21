import 'dart:async';
import 'dart:ui' show lerpDouble;

import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/achievements/data/badge_asset_mapper.dart';
import 'package:lexilingo_app/features/achievements/domain/entities/achievement_entity.dart';
import 'package:lexilingo_app/features/achievements/presentation/screens/achievements_screen.dart';
import 'package:lexilingo_app/features/achievements/presentation/widgets/achievement_widgets.dart';
import 'package:lexilingo_app/features/profile/presentation/providers/profile_provider.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/storage/fresh_preferences.dart';

/// Pins store only IDs. The account's current unlocks remain authoritative.
class RecentBadgesSection extends StatefulWidget {
  const RecentBadgesSection({super.key, this.userId, this.picking = false});
  final String? userId;

  /// The pin picker, opened in a sheet from the all-badges screen.
  final bool picking;
  @override
  State<RecentBadgesSection> createState() => _RecentBadgesSectionState();
}

class _RecentBadgesSectionState extends State<RecentBadgesSection>
    with SingleTickerProviderStateMixin {
  late final AnimationController _badgeShineController;
  Timer? _shineTimer;
  ScrollPosition? _scroll;
  bool _tickerOn = true;
  bool _inView = false;
  bool _hasArt = false;
  static const _limit = 3;
  List<String> _pins = [];
  Set<String>? _selection;
  bool _saving = false;
  bool _failed = false;
  bool _ready = false;

  String get _key => 'profile.pins.v1.${widget.userId}';

  @override
  void initState() {
    super.initState();
    _badgeShineController = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 1860),
    );
    _restore(startEditing: widget.picking);
    if (widget.picking) {
      final profile = context.read<ProfileProvider>();
      if (profile.unlockedBadges.isEmpty) {
        WidgetsBinding.instance.addPostFrameCallback(
          (_) => profile.loadRecentBadges(),
        );
      }
    }
  }

  @override
  void didUpdateWidget(RecentBadgesSection oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.userId != widget.userId) {
      _shineTimer?.cancel();
      _badgeShineController.reset();
      _inView = false;
      _pins = [];
      _selection = null;
      _saving = false;
      _ready = false;
      _failed = false;
      _restore();
    }
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final scroll = Scrollable.maybeOf(context)?.position;
    if (scroll != _scroll) {
      _scroll?.removeListener(_shineWhenSeen);
      _scroll = scroll?..addListener(_shineWhenSeen);
    }
    final wasOn = _tickerOn;
    _tickerOn = TickerMode.of(context);
    // Pins may have changed on the screen that was covering this one.
    if (_tickerOn && !wasOn) _restore();
    if (FxPolicy.reduced(context) || FxPolicy.isLite) {
      _badgeShineController.stop();
    }
    _scheduleShine();
  }

  @override
  void dispose() {
    _shineTimer?.cancel();
    _scroll?.removeListener(_shineWhenSeen);
    _badgeShineController.dispose();
    super.dispose();
  }

  void _scheduleShine() =>
      WidgetsBinding.instance.addPostFrameCallback((_) => _shineWhenSeen());

  /// A sweep every 3 s, only while the showcase is on screen. Timer driven, so
  /// the pause between sweeps draws no frames.
  void _shineWhenSeen() {
    if (!mounted) return;
    final box = context.findRenderObject() as RenderBox?;
    if (box == null || !box.hasSize) return;
    final center = box.localToGlobal(box.size.center(Offset.zero)).dy;
    final inView =
        _tickerOn &&
        _hasArt &&
        center > 0 &&
        center < MediaQuery.sizeOf(context).height;
    if (inView == _inView) return;
    _inView = inView;
    _shineTimer?.cancel();
    if (!inView) return;
    _sweep();
    _shineTimer = Timer.periodic(const Duration(seconds: 3), (_) => _sweep());
  }

  void _sweep() {
    if (_selection == null && !FxPolicy.reduced(context) && !FxPolicy.isLite) {
      _badgeShineController.forward(from: 0);
    }
  }

  // Generated badges paint their own sweep.
  bool _hasImage(UserAchievementEntity badge) {
    final achievement = badge.achievement;
    return resolveBadgeImage(
          slug: achievement.slug ?? achievement.id,
          badgeIcon: achievement.badgeIcon,
        ).kind !=
        BadgeImageKind.none;
  }

  Future<void> _restore({bool startEditing = false}) async {
    if (widget.userId == null) return;
    final key = _key;
    try {
      final prefs = await freshPreferences();
      if (!mounted || key != _key) return;
      setState(() {
        _pins = (prefs.getStringList(key) ?? []).toSet().take(_limit).toList();
        if (startEditing) _selection ??= _pins.toSet();
        _failed = false;
        _ready = true;
      });
    } catch (_) {
      if (mounted && key == _key) setState(() => _failed = true);
    }
  }

  Future<void> _save() async {
    if (_saving || _selection == null) return;
    final key = _key;
    final valid = context
        .read<ProfileProvider>()
        .unlockedBadges
        .map((b) => b.achievement.id)
        .toSet();
    final ids = _selection!.where(valid.contains).take(_limit).toList();
    setState(() {
      _saving = true;
      _failed = false;
    });
    try {
      final prefs = await freshPreferences();
      if (!mounted || key != _key) return;
      final saved = await prefs.setStringList(key, ids);
      if (!mounted || key != _key) return;
      setState(() {
        if (saved) {
          _pins = ids;
          _selection = null;
        }
        _failed = !saved;
      });
      if (saved && widget.picking) Navigator.pop(context);
    } catch (_) {
      if (mounted && key == _key) setState(() => _failed = true);
    } finally {
      if (mounted && key == _key) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final provider = context.watch<ProfileProvider>();
    final all = provider.unlockedBadges;
    final byId = {for (final b in all) b.achievement.id: b};
    final pins = _pins.where(byId.containsKey).toList();
    // A refresh can remove a badge while the picker is open.
    final draft = _selection?.where(byId.containsKey).toSet();
    final editing = draft != null;
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    return Material(
      color: colors.surface,
      borderRadius: BorderRadius.circular(22),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Wrap(
              alignment: WrapAlignment.spaceBetween,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                Text(
                  'profile.showcase'.tr(),
                  style: theme.textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w800,
                  ),
                ),
                if (!editing && !widget.picking)
                  TextButton(
                    onPressed: () => Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => const AchievementsScreen(),
                      ),
                    ),
                    child: Text('achievements.viewAll'.tr()),
                  ),
              ],
            ),
            if (provider.badgesError != null || _failed)
              Wrap(
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  Text('errors.loadFailed'.tr()),
                  TextButton(
                    onPressed: () {
                      if (provider.badgesError != null) {
                        provider.loadRecentBadges();
                      }
                      if (_failed) {
                        setState(() => _failed = false);
                        if (!_ready) {
                          _restore();
                        } else if (editing) {
                          _save();
                        }
                      }
                    },
                    child: Text('common.retry'.tr()),
                  ),
                ],
              ),
            if (all.isEmpty && provider.isLoadingBadges)
              const LinearProgressIndicator()
            else if (all.isEmpty && provider.badgesError == null)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 18),
                child: Column(
                  children: [
                    Icon(
                      Icons.emoji_events_outlined,
                      color: colors.primary,
                      size: 38,
                    ),
                    const SizedBox(height: 8),
                    Text(
                      'profile.completeLessonsToEarnBadges'.tr(),
                      textAlign: TextAlign.center,
                    ),
                  ],
                ),
              )
            else if (all.isNotEmpty) ...[
              if (editing) ...[
                Text('profile.pinHint'.tr(), style: theme.textTheme.bodySmall),
                const SizedBox(height: 8),
                Wrap(
                  alignment: WrapAlignment.spaceBetween,
                  children: [
                    TextButton(
                      onPressed: _saving ? null : () => Navigator.pop(context),
                      child: Text('common.cancel'.tr()),
                    ),
                    FilledButton(
                      key: const ValueKey('save-pins'),
                      onPressed: _saving ? null : _save,
                      child: Text(
                        "${'common.save'.tr()} (${draft.length}/$_limit)",
                      ),
                    ),
                  ],
                ),
              ],
              const SizedBox(height: 6),
              LayoutBuilder(
                builder: (context, box) {
                  final columns =
                      (box.maxWidth /
                              MediaQuery.textScalerOf(context).scale(83))
                          .floor()
                          .clamp(2, editing ? 5 : 3);
                  final visible = editing
                      ? all
                      : [
                          for (final id in pins) byId[id]!,
                          ...all
                              .where((b) => !pins.contains(b.achievement.id))
                              .take(_limit - pins.length),
                        ];
                  final hasArt = !editing && visible.any(_hasImage);
                  if (hasArt != _hasArt) {
                    _hasArt = hasArt;
                    _scheduleShine();
                  }
                  return Wrap(
                    spacing: 6,
                    runSpacing: 10,
                    alignment: WrapAlignment.center,
                    children: [
                      for (final badge in visible)
                        SizedBox(
                          width: (box.maxWidth - (columns - 1) * 6) / columns,
                          child: _item(
                            badge,
                            draft?.contains(badge.achievement.id) ??
                                pins.contains(badge.achievement.id),
                            draft,
                          ),
                        ),
                    ],
                  );
                },
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _item(UserAchievementEntity badge, bool selected, Set<String>? draft) {
    final a = badge.achievement;
    final theme = Theme.of(context);
    final editing = draft != null;
    final enabled = editing && !_saving && (selected || draft.length < _limit);
    final tint = Color(a.rarityColorValue);
    final art = AchievementBadge(achievement: a, isUnlocked: true, size: 72);
    return Tooltip(
      message: '${a.name}\n${a.description}\n${badge.unlockedTimeAgo}',
      child: Semantics(
        selected: editing ? selected : null,
        child: Material(
          borderRadius: BorderRadius.circular(16),
          color: selected
              ? theme.colorScheme.primaryContainer.withValues(alpha: .55)
              : tint.withValues(alpha: .09),
          child: InkWell(
            key: ValueKey('badge-${a.id}'),
            borderRadius: BorderRadius.circular(16),
            onTap: enabled
                ? () => setState(() {
                    _selection = selected
                        ? (draft..remove(a.id))
                        : (draft..add(a.id));
                  })
                : null,
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 10, horizontal: 4),
              child: Column(
                children: [
                  Stack(
                    alignment: Alignment.topRight,
                    children: [
                      Center(
                        child: FittedBox(
                          fit: BoxFit.scaleDown,
                          child: !editing && _hasImage(badge)
                              ? _BadgeSweep(
                                  controller: _badgeShineController,
                                  child: art,
                                )
                              : art,
                        ),
                      ),
                      if (selected)
                        Icon(
                          editing ? Icons.check_circle : Icons.push_pin_rounded,
                          size: 17,
                          color: theme.colorScheme.primary,
                          semanticLabel: 'profile.pinned'.tr(),
                        ),
                    ],
                  ),
                  const SizedBox(height: 6),
                  SizedBox(
                    height: MediaQuery.textScalerOf(context).scale(34),
                    child: Center(
                      child: Text(
                        a.name,
                        textAlign: TextAlign.center,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: theme.textTheme.labelMedium?.copyWith(
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _BadgeSweep extends StatefulWidget {
  const _BadgeSweep({required this.controller, required this.child});

  final AnimationController controller;
  final Widget child;

  @override
  State<_BadgeSweep> createState() => _BadgeSweepState();
}

class _BadgeSweepState extends State<_BadgeSweep> {
  // Keep the image stream mounted while inserting/removing the shader layer.
  final _artKey = GlobalKey();

  @override
  Widget build(BuildContext context) => AnimatedBuilder(
    animation: widget.controller,
    child: KeyedSubtree(key: _artKey, child: widget.child),
    builder: (context, child) {
      if (!widget.controller.isAnimating ||
          FxPolicy.reduced(context) ||
          FxPolicy.isLite) {
        return child!;
      }
      final position = lerpDouble(
        -1.6,
        1.6,
        Curves.easeInOut.transform(widget.controller.value),
      )!;
      // Paint onto the badge's own alpha. A second mask image would
      // decode another bitmap (or download a CDN badge again).
      return ShaderMask(
        blendMode: BlendMode.srcATop,
        shaderCallback: (bounds) => LinearGradient(
          begin: Alignment(position - 0.45, -1.0),
          end: Alignment(position + 0.45, 1.0),
          colors: [
            AppColors.surfaceLight.withValues(alpha: 0),
            AppColors.surfaceLight.withValues(alpha: 0.06),
            AppColors.surfaceLight.withValues(alpha: 0.56),
            AppColors.surfaceLight.withValues(alpha: 0.06),
            AppColors.surfaceLight.withValues(alpha: 0),
          ],
          stops: const [0.0, 0.42, 0.5, 0.58, 1.0],
        ).createShader(bounds),
        child: child,
      );
    },
  );
}
