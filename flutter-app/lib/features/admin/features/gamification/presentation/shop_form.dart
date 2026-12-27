import 'dart:convert';

import 'package:dio/dio.dart' show DioException;
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import '../../../core/network/admin_api_error.dart';
import '../../../shared/widgets/growth_form.dart';
import '../data/gamification_repository.dart';

/// Used until `/gamification/item-types` answers, or if it cannot.
const _fallbackTypes = [
  'streak_freeze',
  'double_xp',
  'hint_pack',
  'heart_refill',
  'avatar',
  'time_freeze',
  'extra_time',
  'skip_token',
  'reveal_hint',
  'translate_hint',
  'mistake_shield',
  'extra_heart',
  'lucky_clover',
  'score_multiplier',
  'pair_swap',
];

class ShopForm extends StatefulWidget {
  const ShopForm({
    super.key,
    this.item,
    this.canSave,
    required this.repository,
  });

  final ShopItem? item;
  final GamificationRepository repository;
  final bool Function()? canSave;

  @override
  State<ShopForm> createState() => _ShopFormState();
}

class _ShopFormState extends State<ShopForm> {
  late final TextEditingController _name,
      _description,
      _price,
      _stock,
      _icon,
      _effects;
  late String _type;
  List<String> _types = _fallbackTypes;
  late bool _available;
  bool _saving = false, _submitted = false;
  String? _error;
  String? _effectsError;

  @override
  void initState() {
    super.initState();
    final i = widget.item;
    _name = TextEditingController(text: i?.name);
    _description = TextEditingController(text: i?.description);
    _price = TextEditingController(text: '${i?.priceGems ?? 50}');
    _stock = TextEditingController(text: i?.stock?.toString() ?? '');
    _icon = TextEditingController(text: i?.iconUrl);
    _effects = TextEditingController(
      text: const JsonEncoder.withIndent('  ').convert(i?.effects ?? {}),
    );
    // An item keeps its own type even when this list does not know it;
    // falling back to the first entry silently retyped the item on save.
    _type = i?.itemType ?? _fallbackTypes.first;
    widget.repository.listItemTypes().then((types) {
      if (mounted && types.isNotEmpty) setState(() => _types = types);
    }, onError: (_) {});
    _available = i == null || i.isAvailable;
  }

  @override
  void dispose() {
    for (final c in [_name, _description, _price, _stock, _icon, _effects]) {
      c.dispose();
    }
    super.dispose();
  }

  String? _required(TextEditingController c) =>
      _submitted && c.text.trim().isEmpty
      ? 'adminGrowth.gamify.required'.tr()
      : null;

  Future<void> _save() async {
    if (widget.canSave?.call() == false) {
      Navigator.pop(context, false);
      return;
    }
    setState(() => _submitted = true);
    final stockText = _stock.text.trim();
    if (_name.text.trim().isEmpty ||
        _description.text.trim().isEmpty ||
        int.tryParse(_price.text.trim()) == null ||
        (stockText.isNotEmpty && int.tryParse(stockText) == null)) {
      return;
    }
    dynamic effects;
    try {
      effects = jsonDecode(_effects.text.trim().isEmpty ? '{}' : _effects.text);
    } catch (_) {
      setState(() => _effectsError = 'adminGrowth.gamify.effectsInvalid'.tr());
      return;
    }
    if (effects is! Map) {
      setState(() => _effectsError = 'adminGrowth.gamify.effectsObject'.tr());
      return;
    }
    setState(() {
      _saving = true;
      _error = null;
      _effectsError = null;
    });
    try {
      await widget.repository.saveShop(widget.item?.id, {
        'name': _name.text.trim(),
        'description': _description.text.trim(),
        'item_type': _type,
        'price_gems': int.parse(_price.text.trim()),
        'is_available': _available,
        'stock_quantity': stockText.isEmpty ? null : int.parse(stockText),
        'icon_url': _icon.text.trim().isEmpty ? null : _icon.text.trim(),
        'effects': effects,
      });
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (!mounted) return;
      final api = AdminApiError.from(e);
      setState(() {
        _saving = false;
        _error = api.isForbidden
            ? api.message.resolve()
            // 422 names what makes the item unusable (unknown type, an
            // effect out of range): show the server's words.
            : _serverMessage(e) ?? 'adminGrowth.common.saveFailed'.tr();
      });
    }
  }

  static String? _serverMessage(Object e) {
    if (e is! DioException || e.response?.statusCode != 422) return null;
    final body = e.response?.data;
    final error = body is Map ? body['error'] : null;
    final message = error is Map ? error['message'] : null;
    return message is String && message.isNotEmpty ? message : null;
  }

  @override
  Widget build(BuildContext context) => GrowthFormSheet(
    title: widget.item == null
        ? 'adminGrowth.gamify.newShop'.tr()
        : 'adminGrowth.gamify.editShop'.tr(),
    saving: _saving,
    error: _error,
    onSave: _save,
    children: [
      IgnorePointer(
        ignoring: widget.item != null,
        child: Opacity(
          opacity: widget.item != null ? 0.6 : 1,
          child: GrowthDropdown(
            label: 'adminGrowth.gamify.itemType'.tr(),
            value: _type,
            options: [..._types, if (!_types.contains(_type)) _type],
            onChanged: (v) => setState(() => _type = v),
          ),
        ),
      ),
      GrowthField(
        controller: _name,
        label: 'adminGrowth.gamify.name'.tr(),
        errorText: _required(_name),
      ),
      GrowthField(
        controller: _description,
        label: 'adminGrowth.gamify.description'.tr(),
        lines: 2,
        errorText: _required(_description),
      ),
      Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Expanded(
            child: GrowthField(
              controller: _price,
              label: 'adminGrowth.gamify.price'.tr(),
              number: true,
              errorText: _submitted && int.tryParse(_price.text.trim()) == null
                  ? 'adminGrowth.gamify.badNumber'.tr()
                  : null,
            ),
          ),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: GrowthField(
              controller: _stock,
              label: 'adminGrowth.gamify.stock'.tr(),
              number: true,
            ),
          ),
        ],
      ),
      GrowthField(controller: _icon, label: 'adminGrowth.gamify.iconUrl'.tr()),
      GrowthField(
        controller: _effects,
        label: 'adminGrowth.gamify.effects'.tr(),
        lines: 4,
        errorText: _effectsError,
      ),
      SwitchListTile(
        contentPadding: EdgeInsets.zero,
        title: Text('adminGrowth.gamify.available'.tr()),
        value: _available,
        onChanged: (v) => setState(() => _available = v),
      ),
    ],
  );
}
