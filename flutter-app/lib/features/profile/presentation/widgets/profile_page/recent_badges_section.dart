import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/features/achievements/domain/entities/achievement_entity.dart';
import 'package:lexilingo_app/features/achievements/presentation/screens/achievements_screen.dart';
import 'package:lexilingo_app/features/achievements/presentation/widgets/achievement_widgets.dart';
import 'package:lexilingo_app/features/profile/presentation/providers/profile_provider.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/storage/fresh_preferences.dart';

/// Pins store only IDs. The account's current unlocks remain authoritative.
class RecentBadgesSection extends StatefulWidget {
  const RecentBadgesSection({super.key, this.userId});
  final String? userId;
  @override
  State<RecentBadgesSection> createState() => _RecentBadgesSectionState();
}

class _RecentBadgesSectionState extends State<RecentBadgesSection> {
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
    _restore();
  }

  @override
  void didUpdateWidget(RecentBadgesSection oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.userId != widget.userId) {
      _pins = [];
      _selection = null;
      _saving = false;
      _ready = false;
      _failed = false;
      _restore();
    }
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
                if (!editing)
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
                      onPressed: _saving
                          ? null
                          : () => setState(() {
                              _selection = null;
                              _failed = false;
                            }),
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
              if (!editing && _ready)
                Align(
                  alignment: Alignment.center,
                  child: TextButton.icon(
                    key: const ValueKey('edit-pins'),
                    onPressed: () => _restore(startEditing: true),
                    icon: const Icon(Icons.push_pin_outlined, size: 18),
                    label: Text('profile.pinBadges'.tr()),
                  ),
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
                          child: AchievementBadge(
                            achievement: a,
                            isUnlocked: true,
                            size: 72,
                          ),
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
