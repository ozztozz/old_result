# Fix: Tapping the active bottom navigation item does not scroll the page to top

> Follow the steps in order. Run every check. If anything in "STOP if"
> happens, stop and report instead of improvising.

- **Link**: https://flutterpro.design/details/md/bottom-nav-reselect
- **Needs new dependency**: none

## Why

Tapping the bottom navigation bar item you are already on should scroll that page back to the top (and focus its search field when already at the top). Currently, reselecting the active tab only pops nested routes and leaves the root list scrolled wherever the user left it.

## Where

`MainNavigationContainer` handles tab selection in `_onNavigationChanged` without scrolling any root list, and the 3 tab root screens (`HomeScreen` / `AthleteHomeScreen`, `LiveScreen`, `FavoritesScreen`) do not attach shared scroll controllers:

```dart
// lib/main.dart:187-194 — current
  void _onNavigationChanged(int index) {
    if (index == _currentIndex) {
      // Aktif sekmeye tekrar tıklandığında o sekmenin kök sayfasına dön
      _navigatorKeys[index].currentState?.popUntil((route) => route.isFirst);
    } else {
      setState(() => _currentIndex = index);
    }
  }
```

```dart
// lib/features/home/home_screen.dart:341 — current
                      child: ListView(
                        padding: EdgeInsets.only(bottom: 100 + bottomInset),
```

```dart
// lib/features/home/athlete_home_screen.dart:269 — current
            child: CustomScrollView(
              physics: const AlwaysScrollableScrollPhysics(),
              slivers: [
```

```dart
// lib/features/live/live_screen.dart:2071-2130 — current
                                        ? ListView(
                                            physics:
                                                const AlwaysScrollableScrollPhysics(),
                                            padding: EdgeInsets.only(
                                              top: 12,
                                              bottom: listBottomPadding,
                                            ),
...
                                              return ListView.separated(
                                                physics:
                                                    const AlwaysScrollableScrollPhysics(),
                                                padding: EdgeInsets.only(
                                                  top: 2,
                                                  bottom: listBottomPadding,
                                                ),
```

```dart
// lib/features/favorites/favorites_screen.dart:286 — current
                                  child: ListView(
                                  keyboardDismissBehavior:
                                      ScrollViewKeyboardDismissBehavior.onDrag,
```

```dart
// lib/features/favorites/favorites_screen.dart:41-47 — current
  String _searchQuery = '';
  late final FocusNode _searchFocusNode;
  bool _isSearchFocused = false;

  @override
  void initState() {
    super.initState();
    _searchFocusNode = FocusNode()..addListener(_handleSearchFocusChange);
```

## The fix

Create `lib/core/utils/bottom_navigation_reselect.dart` holding the root tab `ScrollController`s and `FavoritesScreen`'s `FocusNode`. When `index == _currentIndex` in `MainNavigationContainer._onNavigationChanged`:

1. If the nested navigator for `index` can pop (`canPop()`), pop back to its first route (`popUntil((route) => route.isFirst)`).
2. Otherwise (already on the tab's root screen), call `BottomNavigationReselect.scrollToTopOrFocusSearch(index)`: if any attached controller for that tab has `offset > 0`, animate it to `0` (`300ms`, `Curves.easeOutCubic`); if already at the top on tab `2` (`FavoritesScreen`), request focus on `favoritesSearchFocusNode`.

Use a separate `ScrollController` per `TabBarView` page in `LiveScreen` (`liveFeedScrollControllers` of length 3) so two offstage/animating pages in `TabBarView` never share the same `ScrollController`.

```dart
// lib/core/utils/bottom_navigation_reselect.dart — target
import 'package:flutter/material.dart';

class BottomNavigationReselect {
  BottomNavigationReselect._();

  static final ScrollController homeScrollController = ScrollController();
  static final ScrollController athleteHomeScrollController = ScrollController();
  static final List<ScrollController> liveFeedScrollControllers = [
    ScrollController(),
    ScrollController(),
    ScrollController(),
  ];
  static final ScrollController favoritesScrollController = ScrollController();

  static final FocusNode favoritesSearchFocusNode = FocusNode();

  static void scrollToTopOrFocusSearch(int index) {
    final List<ScrollController> candidates = switch (index) {
      0 => [homeScrollController, athleteHomeScrollController],
      1 => liveFeedScrollControllers,
      2 => [favoritesScrollController],
      _ => const [],
    };

    var scrolledAny = false;
    for (final scroller in candidates) {
      if (scroller.hasClients && scroller.offset > 0) {
        scroller.animateTo(
          0,
          duration: const Duration(milliseconds: 300),
          curve: Curves.easeOutCubic,
        );
        scrolledAny = true;
      }
    }

    if (scrolledAny) return;

    if (index == 2 && favoritesSearchFocusNode.canRequestFocus) {
      favoritesSearchFocusNode.requestFocus();
    }
  }
}
```

## Steps

1. Create `lib/core/utils/bottom_navigation_reselect.dart` with the `BottomNavigationReselect` class shown in "The fix".
2. In `lib/main.dart`, import `core/utils/bottom_navigation_reselect.dart` and update `_onNavigationChanged(int index)` (line 187):
   ```dart
   void _onNavigationChanged(int index) {
     if (index == _currentIndex) {
       final nav = _navigatorKeys[index].currentState;
       if (nav != null && nav.canPop()) {
         nav.popUntil((route) => route.isFirst);
       } else {
         BottomNavigationReselect.scrollToTopOrFocusSearch(index);
       }
     } else {
       setState(() => _currentIndex = index);
     }
   }
   ```
3. In `lib/features/home/home_screen.dart`, import `../../core/utils/bottom_navigation_reselect.dart` and pass `controller: BottomNavigationReselect.homeScrollController,` to the root `ListView` (line 341).
4. In `lib/features/home/athlete_home_screen.dart`, import `../../core/utils/bottom_navigation_reselect.dart` and pass `controller: BottomNavigationReselect.athleteHomeScrollController,` to the root `CustomScrollView` (line 269).
5. In `lib/features/live/live_screen.dart`, import `../../core/utils/bottom_navigation_reselect.dart` and pass `controller: !widget.showBack ? BottomNavigationReselect.liveFeedScrollControllers[pageIndex] : null,` to both `ListView` (line 2071) and `ListView.separated` (line 2130) inside `_buildSelectedStoryFeedSection`.
6. In `lib/features/favorites/favorites_screen.dart`, import `../../core/utils/bottom_navigation_reselect.dart`, attach `controller: BottomNavigationReselect.favoritesScrollController,` to the root `ListView` (line 286), and use `BottomNavigationReselect.favoritesSearchFocusNode` instead of creating/disposing a local `_searchFocusNode` (add/remove `_handleSearchFocusChange` on `BottomNavigationReselect.favoritesSearchFocusNode` in `initState`/`dispose` without calling `.dispose()` on the shared `FocusNode`).

## Check it

`dart analyze` exits clean, then verify:

- `grep -c "BottomNavigationReselect" lib/core/utils/bottom_navigation_reselect.dart` → `1`
- `grep -c "BottomNavigationReselect.scrollToTopOrFocusSearch" lib/main.dart` → `1`
- `grep -c "BottomNavigationReselect.homeScrollController" lib/features/home/home_screen.dart` → `1`
- `grep -c "BottomNavigationReselect.athleteHomeScrollController" lib/features/home/athlete_home_screen.dart` → `1`
- `grep -c "BottomNavigationReselect.liveFeedScrollControllers" lib/features/live/live_screen.dart` → `2`
- `grep -c "BottomNavigationReselect.favoritesScrollController" lib/features/favorites/favorites_screen.dart` → `1`
- `grep -c "BottomNavigationReselect.favoritesSearchFocusNode" lib/features/favorites/favorites_screen.dart` → at least `4`

## Don't touch

- Do not dispose the static `ScrollController`s or `FocusNode` inside `HomeScreen`, `AthleteHomeScreen`, `LiveScreen`, or `FavoritesScreen` `dispose()`.
- Do not modify `AppScaffold` (`lib/shared/widgets/app_scaffold.dart`) layout or tab ordering.
- No new dependencies, no unrelated refactors.

## STOP if

- The code at any location in "Where" doesn't match the quoted excerpt.
- `LiveScreen` can be pushed standalone with `showBack: true` while already mounted as tab `1` and would share controllers (guard with `!widget.showBack`).
- A check fails twice.

## When you're done

Tell the developer, in two or three sentences, that tapping the currently active bottom navigation tab now smoothly scrolls that page back to the top (and focuses search on the Favorites tab when already at the top). Mention scrolling down in Canlı Takip or Favorilerim and tapping the same tab again to see it scroll back up.
