import 'package:flutter/foundation.dart';
import 'package:lexilingo_app/core/l10n/ui_text.dart';
import 'package:lexilingo_app/core/state/reset_epoch.dart';
import 'package:lexilingo_app/core/utils/freshness.dart';
import 'package:lexilingo_app/features/recommendations/domain/entities/recommendation_item.dart';
import 'package:lexilingo_app/features/recommendations/domain/repositories/recommendations_repository.dart';

class RecommendationsProvider extends ChangeNotifier with ResetEpoch {
  RecommendationsProvider({required RecommendationsRepository repository})
    : _repository = repository;

  /// Asked for more than shown: unsupported types are dropped client-side.
  static const int fetchLimit = 5;
  static const int visibleLimit = 3;

  final RecommendationsRepository _repository;
  final Freshness _freshness = Freshness();

  List<RecommendationItem> _items = const [];
  bool _isLoading = false;
  UiText? _error;
  Future<void>? _inFlight;

  List<RecommendationItem> get items => _items;
  bool get isLoading => _isLoading;
  UiText? get error => _error;

  Future<void> load({Duration? maxAge}) {
    if (_freshness.isFresh(maxAge)) return Future<void>.value();
    final inFlight = _inFlight;
    if (inFlight != null) return inFlight;
    final run = _load();
    _inFlight = run;
    return run.whenComplete(() {
      if (identical(_inFlight, run)) _inFlight = null;
    });
  }

  Future<void> _load() async {
    final epoch = resetEpoch;
    _isLoading = true;
    _error = null;
    notifyListeners();

    final result = await _repository.getHome(limit: fetchLimit);
    if (isStale(epoch)) return;

    result.fold((failure) => _error = UiText.failure(failure), (response) {
      _items = response.items.take(visibleLimit).toList(growable: false);
      _freshness.mark();
    });
    _isLoading = false;
    notifyListeners();
  }

  void reset() {
    bumpResetEpoch();
    _freshness.invalidate();
    _inFlight = null;
    _items = const [];
    _isLoading = false;
    _error = null;
    notifyListeners();
  }
}
