# Fix: Closing a modal reopens the keyboard for an earlier text field

> Follow the steps in order. Run every check. If anything in "STOP if"
> happens, stop and report instead of improvising.

- **Link**: https://flutterpro.design/details/md/unfocus-before-modal
- **Needs new dependency**: none

## Why

When a user types into a search or filter field and then taps a button or item that opens a bottom sheet or popup menu, the field keeps focus behind the modal. As soon as the modal closes, the keyboard jumps back up even though the user was finished typing.

## Where

The following files have both a `TextField` and modal/sheet/menu openers that do not call `FocusManager.instance.primaryFocus?.unfocus()` before opening:

```dart
// lib/features/calendar/event_calendar_screen.dart:188 — current
    showModalBottomSheet<void>(
      context: context,
      useRootNavigator: true,
      isScrollControlled: true,
```

```dart
// lib/features/calendar/event_calendar_screen.dart:412 — current
                          PopupMenuButton<String>(
                            onSelected: (val) {
                              setState(() => _selectedCity = val);
                              _loadCalendar();
                            },
```

```dart
// lib/features/live/live_club_tab.dart:960 — current
  Future<void> _showOpaqueDetailSheet(
    BuildContext context,
    AppColorPalette palette, {
    required WidgetBuilder builder,
  }) {
    return showModalBottomSheet<void>(
```

```dart
// lib/features/live/club_meet_search_screen.dart:144 — current
  Future<void> _openClubPicker() async {
    await ClubSelectionSheet.show(
      context,
      availableClubs: widget.availableClubs,
      clubIdsByName: widget.clubIdsByName,
    );
  }
```

```dart
// lib/features/live/club_baraj_screen.dart:159 — current
  Future<void> _openClubPicker() async {
    await ClubSelectionSheet.show(
      context,
      availableClubs: widget.availableClubs,
      clubIdsByName: widget.clubIdsByName,
    );
  }
```

```dart
// lib/features/live/club_baraj_screen.dart:482 — current
        onTap: () {
          AppBottomSheet.show(
            context,
            builder: (_) => _buildAthleteBarajSheet(context, palette, athlete),
          );
        },
```

```dart
// lib/features/clubs/club_search_screen.dart:40 — current
  static Future<void> showClubActionsSheet(
    BuildContext context, {
    required ClubSearchItem club,
    required SwimRepository repository,
    ValueChanged<MeetSummary>? onMeetSelected,
  }) {
    final palette = context.palette;
    final isSelected =
        SelectedClubService.instance.matches(club.name, club.id);
    final displayName = StringUtils.toTitleCase(club.name);

    return AppBottomSheet.show<void>(
```

```dart
// lib/features/live/live_race_results_screen.dart:61 — current
    return AppBottomSheet.show<void>(
      context,
      builder: (ctx) => DraggableScrollableSheet(
```

```dart
// lib/features/meets/meet_club_cards_screen.dart:248 — current
                      GestureDetector(
                        behavior: HitTestBehavior.opaque,
                        onTap: () => ClubCardsMetricGuideSheet.show(context),
```

## The fix

Call `FocusManager.instance.primaryFocus?.unfocus();` right before opening each modal, bottom sheet, or popup menu, matching how `lib/features/meets/meet_club_cards_screen.dart:113` already does it:

```dart
// target
FocusManager.instance.primaryFocus?.unfocus();
```

For `PopupMenuButton` in `event_calendar_screen.dart`, pass `onOpened: () => FocusManager.instance.primaryFocus?.unfocus(),`. Never use `FocusScope.of(context).unfocus()`.

## Steps

1. In `lib/features/calendar/event_calendar_screen.dart`, add `FocusManager.instance.primaryFocus?.unfocus();` before `showModalBottomSheet<void>(...)` (line 188), and add `onOpened: () => FocusManager.instance.primaryFocus?.unfocus(),` to `PopupMenuButton<String>` (line 412).
2. In `lib/features/live/live_club_tab.dart`, add `FocusManager.instance.primaryFocus?.unfocus();` at the start of `_showOpaqueDetailSheet` (line 960).
3. In `lib/features/live/club_meet_search_screen.dart`, add `FocusManager.instance.primaryFocus?.unfocus();` at the start of `_openClubPicker` (line 144).
4. In `lib/features/live/club_baraj_screen.dart`, add `FocusManager.instance.primaryFocus?.unfocus();` at the start of `_openClubPicker` (line 159) and inside `onTap` before `AppBottomSheet.show(...)` (line 483).
5. In `lib/features/clubs/club_search_screen.dart`, add `FocusManager.instance.primaryFocus?.unfocus();` at the start of `showClubActionsSheet` before `AppBottomSheet.show<void>(...)` (line 47).
6. In `lib/features/live/live_race_results_screen.dart`, add `FocusManager.instance.primaryFocus?.unfocus();` before `AppBottomSheet.show<void>(...)` (line 61).
7. In `lib/features/meets/meet_club_cards_screen.dart`, update line 250 to:
   ```dart
   onTap: () {
     FocusManager.instance.primaryFocus?.unfocus();
     ClubCardsMetricGuideSheet.show(context);
   },
   ```

## Check it

`dart analyze` exits clean, then verify:

- `grep -c "FocusManager.instance.primaryFocus?.unfocus()" lib/features/calendar/event_calendar_screen.dart` → `2`
- `grep -c "FocusManager.instance.primaryFocus?.unfocus()" lib/features/live/live_club_tab.dart` → `1`
- `grep -c "FocusManager.instance.primaryFocus?.unfocus()" lib/features/live/club_meet_search_screen.dart` → `1`
- `grep -c "FocusManager.instance.primaryFocus?.unfocus()" lib/features/live/club_baraj_screen.dart` → `2`
- `grep -c "FocusManager.instance.primaryFocus?.unfocus()" lib/features/clubs/club_search_screen.dart` → `1`
- `grep -c "FocusManager.instance.primaryFocus?.unfocus()" lib/features/live/live_race_results_screen.dart` → `1`
- `grep -c "FocusManager.instance.primaryFocus?.unfocus()" lib/features/meets/meet_club_cards_screen.dart` → `3`

## Don't touch

- Do not use `FocusScope.of(context).unfocus()`.
- Do not remove existing `FocusManager.instance.primaryFocus?.unfocus()` calls in `meet_club_cards_screen.dart`, `athlete_development_sheet.dart`, or `club_achievement_card_widget.dart`.
- No new dependencies, no unrelated edits.

## STOP if

- The code at any location in "Where" doesn't match the quoted excerpt.
- A check fails twice.

## When you're done

Tell the developer, in two or three sentences, that opening any bottom sheet or filter menu while typing in a search field now clears focus first so the keyboard stays closed after the modal is dismissed. Mention typing in Club Search or Event Calendar and tapping an item or city filter to verify.
