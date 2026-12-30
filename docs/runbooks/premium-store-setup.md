# Premium: store and RevenueCat setup

The code is ready (`PurchasesService`, `EntitlementService`, the webhook); what is missing are accounts,
products and keys (debt D-009). Do the steps in order: each needs the one before it. **Owner** steps need an
identity, a payment or a secret, so nobody else can do them.

Names the code expects:

| What | Value |
|---|---|
| Entitlement in RevenueCat | `premium` (exactly) |
| Offering | the *current* one, with a Monthly and an Annual package |
| Android package | `com.lexilingo.lexilingo_app` |
| iOS bundle id | `com.lexilingo.lexilingoApp` |
| Suggested product ids | `premium_monthly`, `premium_annual` (the code does not read them) |
| Webhook URL | `https://api.lexilingo.me/api/v1/entitlements/revenuecat/webhook` |

## 1. Google Play (Android first: no Mac signing needed)

1. **Owner**: create a developer account at `play.google.com/console` (one-time fee, identity check).
2. **Owner**: set up the merchant/payments profile; without it no subscription can be created.
3. Create the app, then upload a **signed release** to a closed test track. Products do not load for an app that was never uploaded.
4. Create the two subscriptions, each with one auto-renewing base plan.
5. Add the tester account to the track **and** to License testing, then open the opt-in link on the phone. Products do not load before that.

## 2. App Store (iOS)

1. **Owner**: Apple Developer Program membership (yearly fee), then the Paid Apps agreement, bank and tax forms.
2. Create the app and one subscription group with the two products.
3. App Review needs the price, the period, and working links to the terms and the privacy policy on the paywall.

## 3. RevenueCat

1. **Owner**: create the account and the project.
2. Add the Play Store app and upload its service account JSON
   ([RevenueCat guide](https://www.revenuecat.com/docs/service-credentials/creating-play-service-credentials)). Add the App Store app the same way.
3. Import the products, attach both to the entitlement `premium`, and put them in the current offering.
4. Webhook: the URL above; the **Authorization header** is a long random value (`openssl rand -hex 32`), sent as it is, without `Bearer`.

## 4. Keys

| Key | Where | Secret? |
|---|---|---|
| Public Android / iOS SDK keys | `REVENUECAT_API_KEY_ANDROID`, `REVENUECAT_API_KEY_IOS` in `flutter-app/assets/env/prod_config` | No, they ship in the app |
| Secret API key | `REVENUECAT_SECRET_API_KEY` in `/opt/lexilingo/.env.production.secrets` | **Yes** |
| Webhook header value | `REVENUECAT_WEBHOOK_SECRET`, same file | **Yes** |

Then `scripts/deploy-one-shot.sh`. Until the webhook secret is set the webhook answers 503.

## 5. Test, then close the sandbox

1. Buy as a tester: the paywall shows both plans, Premium turns on, the admin web shows the source `revenuecat`.
2. Cancel: Premium stays until the period ends. Refund: it ends at once. Restore on a second install works.
3. Before the public release set `REVENUECAT_ACCEPT_SANDBOX=false`. It defaults to `true`, and then a **free test purchase gives real Premium** on prod.
   App Review buys in the sandbox, so turn it off after the review, not before.
