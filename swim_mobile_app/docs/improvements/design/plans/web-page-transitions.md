# Fix: Web and desktop use mobile slide-and-fade page transitions

> Follow the steps in order. Run every check. If anything in "STOP if"
> happens, stop and report instead of improvising.

- **Link**: https://flutterpro.design/details/md/web-page-transitions
- **Needs new dependency**: none

## Why

On web and desktop (`windows/`, `macos/`, `linux/`), pages are expected to open immediately on click. Applying mobile slide-and-fade route animations on web and desktop makes navigation feel sluggish and out of place.

## Where

`AppTheme._buildTheme` applies `_SmoothFadeSlidePageTransitionsBuilder()` unconditionally across all platforms, including `TargetPlatform.windows`, `TargetPlatform.macOS`, `TargetPlatform.linux`, and web:

```dart
// lib/core/theme/app_theme.dart:193-246 — current
      pageTransitionsTheme: const PageTransitionsTheme(
        builders: {
          TargetPlatform.android: _SmoothFadeSlidePageTransitionsBuilder(),
          TargetPlatform.iOS: _SmoothFadeSlidePageTransitionsBuilder(),
          TargetPlatform.windows: _SmoothFadeSlidePageTransitionsBuilder(),
          TargetPlatform.macOS: _SmoothFadeSlidePageTransitionsBuilder(),
          TargetPlatform.linux: _SmoothFadeSlidePageTransitionsBuilder(),
        },
      ),

      // Tipografi
      textTheme: AppTextStyles.textTheme.apply(
        fontFamily: AppTextStyles.fontFamily,
        fontFamilyFallback: AppTextStyles.fontFamilyFallback,
        bodyColor: palette.textPrimary,
        displayColor: palette.textPrimary,
      ),

      // ThemeExtension ile dinamik AppColorPalette entegrasyonu
      extensions: [
        AppPaletteExtension(palette: palette),
      ],
    );
  }
}

/// Sayfa geçişlerinde yumuşak fade + hafif yatay kayma animasyonu sağlar.
class _SmoothFadeSlidePageTransitionsBuilder extends PageTransitionsBuilder {
  const _SmoothFadeSlidePageTransitionsBuilder();

  @override
  Widget buildTransitions<T>(
    PageRoute<T> route,
    BuildContext context,
    Animation<double> animation,
    Animation<double> secondaryAnimation,
    Widget child,
  ) {
```

## The fix

Add `_NoPageTransitionsBuilder` (with `Duration.zero` transition/reverseTransition durations and returning `child` directly) and update `pageTransitionsTheme` in `lib/core/theme/app_theme.dart` using `kIsWeb` from `package:flutter/foundation.dart`:

```dart
// target
const PageTransitionsTheme _appPageTransitionsTheme = PageTransitionsTheme(
  builders: {
    TargetPlatform.android: kIsWeb
        ? _NoPageTransitionsBuilder()
        : _SmoothFadeSlidePageTransitionsBuilder(),
    TargetPlatform.iOS: kIsWeb
        ? _NoPageTransitionsBuilder()
        : _SmoothFadeSlidePageTransitionsBuilder(),
    TargetPlatform.macOS: _NoPageTransitionsBuilder(),
    TargetPlatform.windows: _NoPageTransitionsBuilder(),
    TargetPlatform.linux: _NoPageTransitionsBuilder(),
    TargetPlatform.fuchsia: _NoPageTransitionsBuilder(),
  },
);

class _NoPageTransitionsBuilder extends PageTransitionsBuilder {
  const _NoPageTransitionsBuilder();

  @override
  Duration get transitionDuration => Duration.zero;

  @override
  Duration get reverseTransitionDuration => Duration.zero;

  @override
  Widget buildTransitions<T>(
    PageRoute<T> route,
    BuildContext context,
    Animation<double> animation,
    Animation<double> secondaryAnimation,
    Widget child,
  ) {
    return child;
  }
}
```

## Steps

1. In `lib/core/theme/app_theme.dart`, add `import 'package:flutter/foundation.dart' show kIsWeb;`.
2. Define `_appPageTransitionsTheme` and `_NoPageTransitionsBuilder` in `lib/core/theme/app_theme.dart` as shown in "The fix", keeping `_SmoothFadeSlidePageTransitionsBuilder` for native Android and iOS.
3. Replace the `pageTransitionsTheme: const PageTransitionsTheme(...)` block inside `_buildTheme` (lines 193-201) with `pageTransitionsTheme: _appPageTransitionsTheme,`.

## Check it

`dart analyze` exits clean, then verify:

- `grep -c "_NoPageTransitionsBuilder" lib/core/theme/app_theme.dart` → at least `7`
- `grep -c "kIsWeb" lib/core/theme/app_theme.dart` → `2`
- `grep -c "TargetPlatform.windows: _SmoothFadeSlidePageTransitionsBuilder" lib/core/theme/app_theme.dart` → `0`

## Don't touch

- Do not remove `_SmoothFadeSlidePageTransitionsBuilder` for native Android and iOS.
- Do not modify `SplashScreen`'s custom `PageRouteBuilder` fade transition (`lib/features/splash/splash_screen.dart`).
- No new dependencies, no unrelated theme edits.

## STOP if

- The code in `lib/core/theme/app_theme.dart` doesn't match the quoted excerpt.
- A check fails twice.

## When you're done

Tell the developer, in two or three sentences, that pages on Flutter Web and desktop platforms now switch instantaneously without mobile slide animations, while native Android and iOS keep their smooth mobile transitions. Mention navigating to any detail screen in Chrome or Windows to see the instant page switch.
