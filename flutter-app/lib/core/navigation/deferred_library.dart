/// A `deferred as` library that remembers it has loaded, so a page in it can be
/// built in the same frame the next time.
class DeferredLibrary {
  DeferredLibrary(this._load);

  final Future<void> Function() _load;

  bool _loaded = false;
  bool get isLoaded => _loaded;

  Future<void> load() async {
    await _load();
    _loaded = true;
  }
}
