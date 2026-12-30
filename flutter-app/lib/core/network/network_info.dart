import 'package:connectivity_plus/connectivity_plus.dart';
import 'package:flutter/foundation.dart';

abstract class NetworkInfo {
  Future<bool> get isConnected;
}

/// Says "offline" only when the device has no network interface at all.
///
/// It never probes a well-known host: a network that blocks that name, or is
/// slow to answer for it, would fail every request before it was sent although
/// our own server is reachable. A real outage fails the request itself.
///
/// On web it never blocks: connectivity_plus can only read
/// `navigator.onLine` there, which stays false for a while after a VPN/WARP
/// toggle, a network switch or a sleep/wake even though requests go through.
class NetworkInfoImpl implements NetworkInfo {
  final Connectivity connectivity;
  final bool _isWeb;

  NetworkInfoImpl({Connectivity? connectivity, bool? isWeb})
    : connectivity = connectivity ?? Connectivity(),
      _isWeb = isWeb ?? kIsWeb;

  @override
  Future<bool> get isConnected async {
    if (_isWeb) return true;
    final statuses = await connectivity.checkConnectivity();
    return statuses.any((s) => s != ConnectivityResult.none);
  }
}
