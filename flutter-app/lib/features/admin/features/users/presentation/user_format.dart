export '../../../shared/admin_labels.dart'
    show formatAdminDate, formatAdminDateTime;

/// `+12` / `-3`, so a ledger shows direction at a glance.
String signedAmount(int amount) => amount > 0 ? '+$amount' : '$amount';
