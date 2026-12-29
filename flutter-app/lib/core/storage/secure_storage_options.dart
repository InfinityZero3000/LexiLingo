import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// For every [FlutterSecureStorage] in the app (they share one Android file, and
/// the first one used decides how it is opened).
///
/// The package default, `resetOnError: true`, deletes a value after one failed
/// read, and can then answer with the text "Data has been reset". The Android
/// keystore does refuse reads for a moment, which must not sign a learner out.
const androidSecureStorage = AndroidOptions(resetOnError: false);

/// Opens the storage anew when its key is lost for good (a restored backup, a
/// damaged keystore): nothing in it can be read again, and with
/// [androidSecureStorage] even deleting fails.
const androidSecureStorageReset = AndroidOptions(resetOnError: true);
