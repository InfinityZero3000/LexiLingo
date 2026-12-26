# LexiLingo mobile administration

The admin panel is launched from the learner profile. It has its own navigator and theme. Its native client uses the existing learner session, checks the admin profile, then loads effective permissions from the backend. Hiding an action is a usability measure. API authorization remains authoritative.

## Mobile workflow

On a phone, the bottom row offers frequently used destinations that the current account may open. Menu opens a searchable, grouped directory. On a tablet the directory remains alongside the current screen. Selecting the row opens the Flutter page. The separate external-link icon opens the equivalent web tool in the device browser.

| Area | Flutter controls | Full web tool |
| --- | --- | --- |
| Overview and analytics | Permission-aware shortcuts, KPIs, course performance, completion and activation funnels | Extended charts and drill-downs |
| Learners | Filter and sort, inspect grading, wallet and Premium, rename, activate or suspend one account, gift gems within the daily limit | Roles, other gifts, wallet adjustment, Premium grants, bulk status changes, permanent deletion |
| Curriculum, content and IELTS | Course, unit and lesson lists, lesson exercises, content editors, IELTS validation, prerequisite proposals and review | Deletion, bulk file import, media tools, advanced authoring and generation |
| Engagement | Independently authorized shop and achievement tabs, campaign, ads, ranking and gem ledger | Asset management and advanced campaign workflows |
| Operations | Health, AI quality and monitoring, log filters and server-generated CSV, roles and limits read only, error-report settings | Role and permission editing, gem limits, complete monitoring dashboards and advanced configuration |
| Super admin | Administrator list, partner key list, database and model status | Issuing and revoking partner keys, full super-admin dashboards |

Permanent deletion, bulk changes, roles, money and partner keys stay on the web by design; `admin_web_only_actions_test.dart` fails if the app calls one of those endpoints. The one money action on the phone is a gem gift. It carries an `X-Idempotency-Key` that is kept until the gift succeeds, so a retry after a timeout gives the gems once.

The exercise editor sends back only what was edited, in the shape it was stored in, with the content hash of the version it loaded. If someone else saved in between, the server refuses and the draft stays on screen.

The navigation contract test reads the web menu and checks each path and permission. It covers destinations, not equivalence of every control. The browser is independently authenticated. The mobile client passes only an allowlisted path. Browser login restores an internal destination subject to the existing web role guards. Production uses https://admin.lexilingo.me. For a separate deployment, build with a trusted HTTPS origin using `--dart-define=ADMIN_WEB_ORIGIN=https://admin.example.org`. An unconfigured non-production API does not silently open the production console.

## Checks before release

- Run `flutter test test/features/admin test/guards` from the Flutter project with the sibling web project present.
- Run the web build and Vitest suite from admin-service.
- Test a restricted admin, a read-only admin and a super admin. Revoke access while a confirmation sheet is open and check that the server receives no write from the revoked action.
- In staging, verify Google login handoff, CSV sharing and email delivery. Use disposable accounts for sensitive operations.
- Check screen readers, large text, dark mode and the on-screen keyboard on an actual phone. Device browser and share-sheet behavior are outside widget tests.

## Shared pieces

- `shared/admin_labels.dart` turns what the server sends into what a person reads: `adminLabel` for field names, statuses and categories (`admin.fields.*`), `adminValue` for dates and numbers, `adminRowTitle` and `adminRowCaption` for report rows. An unknown word is shown spaced out, so a new server field still appears. Add its translation there, not on the screen.
- A form keeps a stored value it has no entry for (`optionsWith`). Falling back to the first entry used to change the record on the next save.
- `AdminMetricGrid` lays out metric cards, `AdminShell.menuButton` is the only app bar menu button, and `AdminAsyncBody` has one empty state that can be pulled to refresh.
