# Fix: System navigation bar covers or cuts off the bottom of scrollable lists

> Follow the steps in order. Run every check. If anything in "STOP if"
> happens, stop and report instead of improvising.

- **Link**: https://flutterpro.design/details/md/safe-area-replacement
- **Needs new dependency**: none

## Why

The last item of scrollable lists gets obscured by the system navigation bar or cut off early by a `SafeArea` wrapper. Leaving dynamic space as tall as the device's bottom system bar via `BottomPadding` gives the last item breathing room while letting items scroll smoothly behind the bar.

## Where

The app already has `BottomPadding` in `lib/core/utils/ui_essentials.dart`, and `lib/features/clubs/club_detail_screen.dart` already uses it. The following vertical scrollables still use fixed bottom padding instead of `BottomPadding.of(context)` (or wrap a vertical scrollable in `SafeArea(bottom: true)`):

```dart
// lib/features/barajlar/barajlar_screen.dart:427 — current
                                      if (constraints.maxWidth < 720) {
                                        return ListView.builder(
                                          padding: const EdgeInsets.fromLTRB(
                                            16,
                                            4,
                                            16,
                                            28,
                                          ),
```

```dart
// lib/features/barajlar/barajlar_screen.dart:455 — current
                                      return SingleChildScrollView(
                                        physics:
                                            const AlwaysScrollableScrollPhysics(),
                                        padding: const EdgeInsets.fromLTRB(
                                          16,
                                          4,
                                          16,
                                          28,
                                        ),
```

```dart
// lib/features/home/athlete_home_screen.dart:277 — current
                      child: Padding(
                        padding: EdgeInsets.fromLTRB(
                          horizontalPadding,
                          AppSpacing.md,
                          horizontalPadding,
                          110,
                        ),
```

```dart
// lib/features/live/club_live_screen.dart:426 — current
      child: ListView.separated(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
```

```dart
// lib/features/live/live_screen.dart:1050 — current
    return ListView.separated(
      padding: const EdgeInsets.only(bottom: 24),
```

```dart
// lib/shared/widgets/component_gallery_screen.dart:39 — current
        body: ListView(
          padding: const EdgeInsets.all(16),
```

```dart
// lib/features/onboarding/onboarding_screen.dart:191 — current
      body: AmbientBackground(
        child: SafeArea(
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 560),
              child: AnimatedSwitcher(
```

## The fix

Replace hardcoded bottom padding values with `BottomPadding.of(context, minimum: ...)` from `package:swim_mobile_app/core/utils/ui_essentials.dart` (already imported as `../../core/utils/ui_essentials.dart` or `../core/utils/ui_essentials.dart`), and remove the bottom `SafeArea` constraint on `OnboardingScreen` while adding `BottomPadding.of(context, minimum: AppSpacing.lg)` to its `SingleChildScrollView` / `ListView.separated`.

Imitate `lib/features/clubs/club_detail_screen.dart:297-302`:

```dart
// target pattern
padding: EdgeInsets.fromLTRB(
  16,
  4,
  16,
  BottomPadding.of(context, minimum: 28),
),
```

## Steps

1. In `lib/features/barajlar/barajlar_screen.dart`, import `../../core/utils/ui_essentials.dart`. Replace both `28` bottom padding values in `ListView.builder` (line 432) and `SingleChildScrollView` (line 462) with `BottomPadding.of(context, minimum: 28)` (removing `const` on `EdgeInsets.fromLTRB`).
2. In `lib/features/home/athlete_home_screen.dart`, import `../../core/utils/ui_essentials.dart`. Replace `110` in `EdgeInsets.fromLTRB(horizontalPadding, AppSpacing.md, horizontalPadding, 110)` (line 281) with `90 + BottomPadding.of(context, minimum: 20)` so it keeps clearing the floating bottom nav bar dynamically on every device.
3. In `lib/features/live/club_live_screen.dart`, import `../../core/utils/ui_essentials.dart`. Replace `const EdgeInsets.fromLTRB(16, 4, 16, 24)` (line 428) with `EdgeInsets.fromLTRB(16, 4, 16, BottomPadding.of(context, minimum: 24))`.
4. In `lib/features/live/live_screen.dart`, import `../../core/utils/ui_essentials.dart`. In `_buildMasterMeetList` (line 1051), replace `const EdgeInsets.only(bottom: 24)` with `EdgeInsets.only(bottom: BottomPadding.of(context, minimum: 24))`.
5. In `lib/shared/widgets/component_gallery_screen.dart`, import `../../core/utils/ui_essentials.dart`. Replace `const EdgeInsets.all(16)` (line 40) with `const EdgeInsets.all(16).copyWith(bottom: BottomPadding.of(context, minimum: 16))`.
6. In `lib/features/onboarding/onboarding_screen.dart`, import `../../core/utils/ui_essentials.dart`. Set `bottom: false` on the outer `SafeArea` (line 192), change `_buildRoleSelectionStep`'s `SingleChildScrollView` padding (line 276) to `EdgeInsets.fromLTRB(AppSpacing.lg, AppSpacing.lg, AppSpacing.lg, BottomPadding.of(context, minimum: AppSpacing.lg))`, and add `padding: EdgeInsets.only(bottom: BottomPadding.of(context, minimum: AppSpacing.lg))` to `_buildSearchResultsBody`'s `ListView.separated` (line 587).

## Check it

Run `dart analyze` inside `swim_mobile_app` and verify it exits clean, then run:

- `grep -c "BottomPadding.of" lib/features/barajlar/barajlar_screen.dart` → `2`
- `grep -c "BottomPadding.of" lib/features/home/athlete_home_screen.dart` → `1`
- `grep -c "BottomPadding.of" lib/features/live/club_live_screen.dart` → `1`
- `grep -c "BottomPadding.of" lib/features/live/live_screen.dart` → `1`
- `grep -c "BottomPadding.of" lib/shared/widgets/component_gallery_screen.dart` → `1`
- `grep -c "BottomPadding.of" lib/features/onboarding/onboarding_screen.dart` → `2`

## Don't touch

- Do not modify `lib/core/utils/ui_essentials.dart`; `BottomPadding` is already implemented there.
- Do not modify scrollables inside `AppBottomSheet` (`app_bottom_sheet.dart`) or files already using `BottomPadding.of` / `MediaQuery.viewPaddingOf(context).bottom` (`club_detail_screen.dart`, `meet_club_cards_screen.dart`, `favorites_screen.dart`, `club_search_screen.dart`, `meet_search_screen.dart`, `rankings_screen.dart`, `event_calendar_screen.dart`, `athlete_profile_screen.dart`, `federasyon_karmasi_screen.dart`, `athlete_compare_screen.dart`, `relay_simulator_screen.dart`, `club_baraj_screen.dart`, `club_meet_search_screen.dart`, `live_club_tab.dart`, `live_race_results_screen.dart`).
- No new dependencies, no refactors, no renames beyond the fix.

## STOP if

- The code at any location in "Where" doesn't match the quoted excerpt.
- Any `SafeArea` change causes a header or non-scrollable step in `OnboardingScreen` to collide with the bottom gesture area.
- A check fails twice.

## When you're done

Tell the developer, in two or three sentences, that scrollable lists across the app now reserve dynamic space matching each device's bottom navigation bar instead of using fixed pixel paddings or clipping items with `SafeArea`. Mention opening the Barajlar screen or Onboarding search list to verify the last item has clean breathing room at the bottom.
