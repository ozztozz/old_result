# Fix: Scrolling a searchable list leaves the keyboard covering the screen

> Follow the steps in order. Run every check. If anything in "STOP if"
> happens, stop and report instead of improvising.

- **Link**: https://flutterpro.design/details/md/dismiss-keyboard-on-scroll
- **Needs new dependency**: none

## Why

After typing in a search field and scrolling down to browse results, the keyboard stays open and covers half the screen unless dismissed manually. Setting `keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag` automatically hides the keyboard the moment the user begins scrolling.

## Where

Most searchable screens already set `ScrollViewKeyboardDismissBehavior.onDrag`, but the following list views paired with a `TextField` in the same widget do not:

```dart
// lib/shared/widgets/club_selection_sheet.dart:225 — current
                : ListView.separated(
                    padding: const EdgeInsets.symmetric(vertical: AppSpacing.xs),
                    itemCount: clubs.length,
```

```dart
// lib/features/meets/meet_club_cards_screen.dart:165 — current
                      Expanded(
                        child: ListView.separated(
                          itemCount: filtered.length,
                          separatorBuilder: (_, __) => Divider(height: 1, color: palette.divider),
```

## The fix

Add `keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag` to both `ListView.separated` widgets so dragging the results list dismisses the search keyboard, matching `lib/features/clubs/club_search_screen.dart:474-476`:

```dart
// target
ListView.separated(
  keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
  ...
)
```

## Steps

1. In `lib/shared/widgets/club_selection_sheet.dart` inside `ListView.separated` (line 225), add `keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,`.
2. In `lib/features/meets/meet_club_cards_screen.dart` inside the club-picker `ListView.separated` (line 165), add `keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,`.

## Check it

`dart analyze` exits clean, then verify:

- `grep -c "ScrollViewKeyboardDismissBehavior.onDrag" lib/shared/widgets/club_selection_sheet.dart` → `1`
- `grep -c "ScrollViewKeyboardDismissBehavior.onDrag" lib/features/meets/meet_club_cards_screen.dart` → `2`

## Don't touch

- Do not touch `lib/features/live/live_club_tab.dart` lines 1094 and 1250 unless they enclose a `TextField` (they are read-only result sheets).
- Do not touch screens that already have `ScrollViewKeyboardDismissBehavior.onDrag` (`rankings_screen.dart`, `onboarding_screen.dart`, `meet_search_screen.dart`, `event_calendar_screen.dart`, `relay_simulator_screen.dart`, `club_search_screen.dart`, `club_baraj_screen.dart`, `club_meet_search_screen.dart`, `live_race_results_screen.dart`, `favorites_screen.dart`, `athlete_compare_screen.dart`).
- No new dependencies, no refactors.

## STOP if

- The code at any location in "Where" doesn't match the quoted excerpt.
- A check fails twice.

## When you're done

Tell the developer, in two or three sentences, that scrolling the club picker sheets now automatically dismisses the on-screen keyboard so results are unobstructed. Mention opening the club selection sheet and scrolling after typing a search query.
