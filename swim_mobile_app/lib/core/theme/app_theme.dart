import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'tokens/tokens.dart';

export 'tokens/tokens.dart';

/// Katman 2: Global ThemeData (AppTheme)
/// Material 3 tabanlı merkezi tema. FilledButton, TextField, Card, AppBar vb.
/// tüm standart bileşenlerin stillerini merkezi olarak tanımlar.
abstract final class AppTheme {
  /// Açık Tema Üreticisi
  static ThemeData light([AppColorPalette palette = const LightColorPalette()]) {
    return _buildTheme(palette);
  }

  /// Koyu Tema Üreticisi
  static ThemeData dark([AppColorPalette palette = const DarkColorPalette()]) {
    return _buildTheme(palette);
  }

  /// Herhangi bir AppColorPalette üzerinden dinamik ThemeData üretir
  static ThemeData fromPalette(AppColorPalette palette) {
    return _buildTheme(palette);
  }

  static ThemeData _buildTheme(AppColorPalette palette) {
    final onPrimary = palette.primary.computeLuminance() > 0.36
        ? const Color(0xFF090D16)
        : Colors.white;

    final colorScheme = palette.isDark
        ? ColorScheme.dark(
            primary: palette.primary,
            onPrimary: onPrimary,
            primaryContainer: palette.primaryContainer,
            secondary: palette.secondary,
            surface: palette.surface,
            onSurface: palette.textPrimary,
            error: palette.statusDanger,
            outline: palette.border,
            outlineVariant: palette.divider,
          )
        : ColorScheme.light(
            primary: palette.primary,
            onPrimary: onPrimary,
            primaryContainer: palette.primaryContainer,
            secondary: palette.secondary,
            surface: palette.surface,
            onSurface: palette.textPrimary,
            error: palette.statusDanger,
            outline: palette.border,
            outlineVariant: palette.divider,
          );

    return ThemeData(
      useMaterial3: true,
      fontFamily: AppTextStyles.fontFamily,
      brightness: palette.isDark ? Brightness.dark : Brightness.light,
      colorScheme: colorScheme,
      scaffoldBackgroundColor: palette.background,

      // AppBar Stili
      appBarTheme: AppBarTheme(
        backgroundColor: Colors.transparent,
        elevation: 0,
        scrolledUnderElevation: 0,
        surfaceTintColor: Colors.transparent,
        iconTheme: IconThemeData(color: palette.textPrimary),
        titleTextStyle: AppTextStyles.raceTitle.copyWith(
          color: palette.textPrimary,
        ),
      ),

      // Card Stili (0 elevation, 1px border, 16px radius)
      cardTheme: CardThemeData(
        color: palette.surface,
        elevation: 0,
        margin: EdgeInsets.zero,
        shape: RoundedRectangleBorder(
          borderRadius: AppRadius.cardRadius,
          side: BorderSide(color: palette.border),
        ),
      ),

      // FilledButton Stili
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          backgroundColor: palette.primary,
          foregroundColor: onPrimary,
          elevation: 0,
          minimumSize: const Size(0, 48),
          padding: AppSpacing.buttonPadding,
          shape: const RoundedRectangleBorder(
            borderRadius: AppRadius.buttonRadius,
          ),
          textStyle: AppTextStyles.tabSelected.copyWith(color: onPrimary),
        ),
      ),

      // OutlinedButton Stili
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          foregroundColor: palette.textPrimary,
          minimumSize: const Size(0, 48),
          padding: AppSpacing.buttonPadding,
          side: BorderSide(color: palette.border),
          shape: const RoundedRectangleBorder(
            borderRadius: AppRadius.buttonRadius,
          ),
          textStyle: AppTextStyles.tabSelected.copyWith(color: palette.textPrimary),
        ),
      ),

      // TextButton Stili
      textButtonTheme: TextButtonThemeData(
        style: TextButton.styleFrom(
          foregroundColor: palette.primary,
          padding: AppSpacing.paddingHorizontalSm,
          shape: const RoundedRectangleBorder(
            borderRadius: AppRadius.buttonRadius,
          ),
          textStyle: AppTextStyles.tabSelected.copyWith(color: palette.primary),
        ),
      ),

      // TextField / InputDecoration Stili
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: palette.surface,
        contentPadding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.md,
          vertical: AppSpacing.sm,
        ),
        hintStyle: AppTextStyles.labelMuted.copyWith(color: palette.textMuted),
        border: const OutlineInputBorder(
          borderRadius: AppRadius.inputRadius,
          borderSide: BorderSide.none,
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: AppRadius.inputRadius,
          borderSide: BorderSide(color: palette.border),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: AppRadius.inputRadius,
          borderSide: BorderSide(color: palette.primary, width: 1.5),
        ),
        errorBorder: OutlineInputBorder(
          borderRadius: AppRadius.inputRadius,
          borderSide: BorderSide(color: palette.statusDanger),
        ),
      ),

      // Divider Stili
      dividerTheme: DividerThemeData(
        color: palette.divider,
        thickness: 1.0,
        space: 1.0,
      ),

      // Chip Stili
      chipTheme: ChipThemeData(
        backgroundColor: palette.surface,
        selectedColor: palette.primaryContainer,
        side: BorderSide(color: palette.border),
        shape: const RoundedRectangleBorder(borderRadius: AppRadius.chipRadius),
        labelStyle: AppTextStyles.filterChip.copyWith(color: palette.textPrimary),
      ),

      // BottomSheet & Dialog & SnackBar Stilleri (Soft Glass uyumlu)
      bottomSheetTheme: const BottomSheetThemeData(
        backgroundColor: Colors.transparent,
        surfaceTintColor: Colors.transparent,
        elevation: 0,
        shape: RoundedRectangleBorder(borderRadius: AppRadius.sheetRadius),
      ),
      dialogTheme: DialogThemeData(
        backgroundColor: palette.surfaceElevated,
        surfaceTintColor: Colors.transparent,
        shape: RoundedRectangleBorder(
          borderRadius: AppRadius.rounded,
          side: BorderSide(color: palette.border),
        ),
      ),
      snackBarTheme: SnackBarThemeData(
        behavior: SnackBarBehavior.floating,
        backgroundColor: palette.isDark ? palette.surfaceElevated : palette.textPrimary,
        contentTextStyle: TextStyle(
          fontFamily: AppTextStyles.fontFamily,
          color: palette.isDark ? palette.textPrimary : Colors.white,
          fontSize: 13,
          fontWeight: FontWeight.w500,
        ),
        shape: RoundedRectangleBorder(borderRadius: AppRadius.medium),
      ),
      pageTransitionsTheme: _appPageTransitionsTheme,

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
    final primaryCurve = CurvedAnimation(
      parent: animation,
      curve: Curves.easeOutCubic,
      reverseCurve: Curves.easeInCubic,
    );
    final secondaryCurve = CurvedAnimation(
      parent: secondaryAnimation,
      curve: Curves.easeOutCubic,
      reverseCurve: Curves.easeInCubic,
    );

    return SlideTransition(
      position: Tween<Offset>(
        begin: Offset.zero,
        end: const Offset(-0.03, 0),
      ).animate(secondaryCurve),
      child: FadeTransition(
        opacity: Tween<double>(begin: 0.0, end: 1.0).animate(primaryCurve),
        child: SlideTransition(
          position: Tween<Offset>(
            begin: const Offset(0.04, 0),
            end: Offset.zero,
          ).animate(primaryCurve),
          child: child,
        ),
      ),
    );
  }
}
