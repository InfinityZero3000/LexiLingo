# LexiLingo mobile administration

The admin panel is launched from the learner profile. It has its own navigator and theme. Its native client uses the existing learner session, checks the admin profile, then loads effective permissions from the backend. Hiding an action is a usability measure. API authorization remains authoritative.

## Mobile workflow

On a phone, the bottom row offers frequently used destinations that the current account may open. Menu opens a searchable, grouped directory. On a tablet the directory remains alongside the current screen. Selecting the row opens the Flutter page. The separate external-link icon opens the equivalent web tool in the device browser.

| Area | Flutter controls | Full web tool |
| --- | --- | --- |
| Overview and analytics | Permission-aware shortcuts, KPIs, course performance, completion and activation funnels | Extended charts and drill-downs |
| Learners | Filter and sort, inspect grading, rename, activate or suspend accounts individually or in groups, manage roles, gifts, wallet and Premium, confirm permanent deletion | Full user-management workspace |
| Curriculum, content and IELTS | Course, unit and lesson lists, lesson exercises, content editors, protected deletion, category deactivation, IELTS validation, prerequisite proposals and review | Bulk file import, media tools, advanced authoring and generation |
| Engagement | Independently authorized shop and achievement tabs, campaign, ads, ranking and gem ledger | Asset management and advanced campaign workflows |
| Operations | Health, AI quality and monitoring, log filters and server-generated CSV, role permission editor, gift limits and error reports | Complete monitoring dashboards and advanced configuration |
| Super admin | Administrator list, partner key creation and revocation, database and model status | Full super-admin dashboards |

The navigation contract test reads the web menu and checks each path and permission. It covers destinations, not equivalence of every control. The browser is independently authenticated. The mobile client passes only an allowlisted path. Browser login restores an internal destination subject to the existing web role guards. Production uses https://admin.lexilingo.me. For a separate deployment, build with a trusted HTTPS origin using `--dart-define=ADMIN_WEB_ORIGIN=https://admin.example.org`. An unconfigured non-production API does not silently open the production console.

## Checks before release

- Run `flutter test test/features/admin test/guards` from the Flutter project with the sibling web project present.
- Run the web build and Vitest suite from admin-service.
- Test a restricted admin, a read-only admin and a super admin. Revoke access while a confirmation sheet is open and check that the server receives no write from the revoked action.
- In staging, verify Google login handoff, CSV sharing, one-time partner key display and email delivery. Use disposable accounts for sensitive operations.
- Check screen readers, large text, dark mode and the on-screen keyboard on an actual phone. Device browser and share-sheet behavior are outside widget tests.
