# Fix: Key taps and feedback moments happen without haptic feedback

> Follow the steps in order. Run every check. If anything in "STOP if"
> happens, stop and report instead of improvising.

- **Link**: https://flutterpro.design/details/md/haptic-feedback
- **Needs new dependency**: `haptic_feedback` (used by the article's `HapticsHelper`)

## Why

The app currently feels flat when switching main tabs or receiving an error/confirmation snackbar because those interactions happen in silence. Adding a subtle, platform-appropriate haptic response via a shared helper makes navigation and feedback moments feel crisp and responsive.

## Where

Main navigation taps in `AppScaffold` and `MainNavigationContainer`, plus error/confirmation `SnackBar` paths across the app, have no haptic calls:

```dart
// lib/shared/widgets/app_scaffold.dart:111 — current
    return NavigationRail(
      extended: extended,
      selectedIndex: currentIndex,
      onDestinationSelected: onNavigationChanged,
```

```dart
// lib/shared/widgets/app_scaffold.dart:199 — current
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          onTap: () => onNavigationChanged(index),
```

```dart
// lib/features/athletes/athlete_profile_screen.dart:173 — current
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          added
              ? 'Sporcu favorilere eklendi.'
              : 'Sporcu favorilerden çıkarıldı.',
```

```dart
// lib/features/live/club_live_screen.dart:231 — current
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Müsabaka kulüp verileri yüklenemedi.'),
          duration: Duration(seconds: 2),
        ),
      );
```

```dart
// lib/features/live/club_meet_search_screen.dart:239 — current
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Müsabaka kulüp sonuçları yüklenemedi.'),
          duration: Duration(seconds: 2),
        ),
      );
```

```dart
// lib/features/live/live_screen.dart:1490 — current
                          ScaffoldMessenger.of(context).showSnackBar(
                            SnackBar(
                              content: Text(msg),
                              duration: const Duration(seconds: 2),
                            ),
                          );
```

```dart
// lib/features/clubs/club_detail_screen.dart:176 — current
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Bağlantı açılamadı')),
      );
```

```dart
// lib/features/clubs/club_map_search_screen.dart:119 — current
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(content: Text('Konum servisi kapalı.')),
          );
```

```dart
// lib/features/clubs/club_map_search_screen.dart:132 — current
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(content: Text('Konum izni gerekli.')),
          );
```

```dart
// lib/features/clubs/club_map_search_screen.dart:150 — current
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Konum alınamadı.')),
        );
```

```dart
// lib/shared/widgets/club_achievement_card_widget.dart:990 — current
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Görsel bağlantısı açılamadı.')),
      );
```

```dart
// lib/shared/widgets/component_gallery_screen.dart:32 — current
                ScaffoldMessenger.of(context).showSnackBar(
                  const SnackBar(content: Text('WCAG AA Uyumlu Yüzme Tasarım Sistemi')),
                );
```

## The fix

Add the `haptic_feedback` package and create `lib/core/utils/haptics_helper.dart` using the exact `HapticsHelper` pattern from the article (guarding `kIsWeb` so web builds safely no-op):

```dart
import 'dart:async';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:haptic_feedback/haptic_feedback.dart';

class HapticsHelper {
  HapticsHelper._();

  static bool? _canVibrate;

  static Future<void> _vibrate(HapticsType type) async {
    if (kIsWeb) return;
    _canVibrate ??= await Haptics.canVibrate();
    if (_canVibrate ?? false) {
      await Haptics.vibrate(type);
    }
  }

  static Future<void> success() => _vibrate(HapticsType.success);
  static Future<void> warning() => _vibrate(HapticsType.warning);
  static Future<void> error() => _vibrate(HapticsType.error);
  static Future<void> light() => _vibrate(HapticsType.light);
  static Future<void> medium() => _vibrate(HapticsType.medium);
  static Future<void> heavy() => _vibrate(HapticsType.heavy);
  static Future<void> selection() => _vibrate(HapticsType.selection);
}
```

Use `unawaited(HapticsHelper.light())` for bottom nav / navigation rail tab switches, `unawaited(HapticsHelper.success())` when adding a favorite (or `HapticsHelper.light()` when removing), and `unawaited(HapticsHelper.error())` (or `warning()`) on error snackbars.

## Steps

1. Run `flutter pub add haptic_feedback` inside `swim_mobile_app`.
2. Create `lib/core/utils/haptics_helper.dart` with the `HapticsHelper` class shown in "The fix".
3. In `lib/shared/widgets/app_scaffold.dart`, import `dart:async` and `../../core/utils/haptics_helper.dart`. Wrap `onDestinationSelected` in `NavigationRail` (line 111) and `onTap` in `_buildNavItem` (line 199) to call `unawaited(HapticsHelper.light()); onNavigationChanged(index);`.
4. In `lib/features/athletes/athlete_profile_screen.dart`, import `dart:async` and `../../core/utils/haptics_helper.dart`, and before showing the favorite `SnackBar` (line 173), call `unawaited(added ? HapticsHelper.success() : HapticsHelper.light());`.
5. In `lib/features/live/club_live_screen.dart` (line 231), `lib/features/live/club_meet_search_screen.dart` (line 239), `lib/features/live/live_screen.dart` (line 1490), `lib/features/clubs/club_detail_screen.dart` (line 176), `lib/features/clubs/club_map_search_screen.dart` (lines 119, 132, 150), and `lib/shared/widgets/club_achievement_card_widget.dart` (line 990), import `dart:async` and `HapticsHelper` (`../../core/utils/haptics_helper.dart`) and trigger `unawaited(HapticsHelper.error())` (or `HapticsHelper.warning()` for location permission/service off in `club_map_search_screen.dart`, and `HapticsHelper.light()` for favorite toggle in `live_screen.dart`) right before `ScaffoldMessenger.of(context).showSnackBar(...)`.
6. In `lib/shared/widgets/component_gallery_screen.dart` (line 32), import `dart:async` and `../../core/utils/haptics_helper.dart` and call `unawaited(HapticsHelper.light())` before showing the `SnackBar`.

## Check it

`dart analyze` exits clean, then verify:

- `grep -c "haptic_feedback" pubspec.yaml` → `1`
- `grep -c "HapticsHelper" lib/core/utils/haptics_helper.dart` → `1`
- `grep -c "HapticsHelper.light" lib/shared/widgets/app_scaffold.dart` → `2`
- `grep -c "HapticsHelper." lib/features/athletes/athlete_profile_screen.dart` → `2`
- `grep -c "HapticsHelper.error" lib/features/live/club_live_screen.dart` → `1`
- `grep -c "HapticsHelper.error" lib/features/live/club_meet_search_screen.dart` → `1`
- `grep -c "HapticsHelper.error" lib/features/clubs/club_detail_screen.dart` → `1`
- `grep -c "HapticsHelper." lib/features/clubs/club_map_search_screen.dart` → `3`
- `grep -c "HapticsHelper.error" lib/shared/widgets/club_achievement_card_widget.dart` → `1`
- `grep -c "HapticsHelper.light" lib/features/live/live_screen.dart` → `1`
- `grep -c "HapticsHelper.light" lib/shared/widgets/component_gallery_screen.dart` → `1`

## Don't touch

- Do not rewrite existing `HapticFeedback.selectionClick()` calls in files that already trigger haptics; leave them working as-is.
- No unrelated refactors, renames, or cleanups.

## STOP if

- The code at any location in "Where" doesn't match the quoted excerpt.
- `flutter pub add haptic_feedback` fails or conflicts with existing dependencies.
- A check fails twice.

## When you're done

Tell the developer, in two or three sentences, that bottom navigation tab switches, favorite actions, and error alerts now give subtle haptic feedback tailored to each event. Mention tapping between the bottom tabs or toggling a favorite athlete to feel it.
