---
description: KulvaR (swim_mobile_app) Güncel Tasarım Sistemi, Çoklu Tema Mimarisi ve Bileşen Odaklı Geliştirme Kuralları
globs: swim_mobile_app/**/*.dart
---

# KulvaR (`swim_mobile_app`) — Tasarım Sistemi ve Mimari Kuralları

Bu Flutter projesinde tüm UI geliştirmeleri, mevcut **Design Tokens → Global Theme → Atomik Bileşenler → Domain Widget'lar → Ekranlar** hiyerarşisine ve `ThemeService` tabanlı çoklu tema mimarisine uygun olarak yapılır.

Yeni bir özellik, ekran veya bileşen geliştirirken aşağıdaki güncel kurallara uyulmalıdır:

---

### 1. Hardcoded Değer Yasağı
- Ekran ve widget dosyalarında doğrudan renk (`Color(0x...)`), keyfi boşluk (`SizedBox(height: 16)`), rastgele padding veya `BorderRadius.circular(...)` tanımlanmaz.
- Tüm değerler merkezi token sınıflarından (`AppSpacing`, `AppRadius`, `AppTextStyles`, `AppColors`) veya aktif tema paletinden (`context.palette` / `Theme.of(context)`) okunur.
- Renk seçimi hiçbir zaman tek bir açık/koyu palete sabitlenmez; her bileşen `context.palette` üzerinden hem Soft Glass hem de Crisp (`shadcn/ui`) temalarına uyum sağlamalıdır.

---

### 2. Katmanlı Mimari Hiyerarşisi

1. **Design Tokens (`lib/core/theme/tokens/`):**
   - `app_color_palette.dart`: `AppColorPalette` arayüzü, `AppPaletteExtension` (`context.palette`) ve tüm palet implementasyonları (`CoolSophisticatedLightPalette`, `CoolSophisticatedDarkPalette`, `ShadcnLightPalette`, `ShadcnDarkPalette`, `LightColorPalette`, `DarkColorPalette`, `OlympicPoolPalette`, `NationalTeamPalette`, `NightArenaNeonPalette`, `FinalNightGoldPalette`).
   - `app_spacing.dart`: 4pt tabanlı boşluk birimleri (`xs=4`, `sm=8`, `s12=12`, `md=16`, `s20=20`, `lg=24`, `xl=32`, `xxl=48`), `const SizedBox` sabitleri (`vXs`–`vXxl`, `hXs`–`hXxl`) ve düzen padding'leri (`cardPadding`, `pagePadding`, `screenPadding` — yüzen alt navigasyon için altta `96.0` boşluk).
   - `app_radius.dart`: Köşe yuvarlatma sabitleri (`small=8`, `medium=14` / `buttonRadius` / `inputRadius`, `radius16=16`, `large=20` / `cardRadius`, `rounded=26` / `sheetRadius`, `full=999` / `chipRadius`).
   - `app_typography.dart`: `Inter` (ana), `PlusJakartaSans` (display), `JetBrainsMono` (mono) ve `NotoSansSymbols2` fallback fontları; derece ve kulvar/sıra metriklerinde `FontFeature.tabularFigures()` kullanımı (`AppTextStyles`).
   - `app_colors.dart`: Temel sabitler ve geriye dönük uyumluluk takma adları.

2. **Global Tema ve Çoklu Palet Yönetimi (`lib/core/theme/` & `lib/core/services/theme_service.dart`):**
   - `AppTheme.light`, `AppTheme.dark`, `AppTheme.fromPalette(palette)` (Material 3 tabanlı merkezi `ThemeData`).
   - `SwimTheme` & `SwimColors`: Yüzme sporuna özel durum/madalya/PB uzantıları.
   - `ThemeService` (`AppThemePreset`): Varsayılan tema **`coolGlassSystem` (Cool Horizon — Soft Glass + Ambient Glass)** olup kullanıcı `ThemePickerSheet` üzerinden `shadcnSystem` (Minimalist Zinc, `isCrispCardTheme`), `classic`, `olympicPool`, `nationalTeam`, `nightArena`, `finalNightGold` önayarları arasında geçiş yapabilir.

3. **Atomik UI Bileşenleri (`lib/core/components/components.dart`):**
   - Genel amaçlı yapı taşları: `AppCard`, `AppButton`, `AppSkeleton`, `EmptyStateWidget`, `AmbientCanvas`, `SoftGlassPanel`, `SectionHeader`, `AppBottomSheet`, `AppDialog`.
   - Yeni ekranlarda cam/yüzey efektleri `SoftGlassPanel` ve `AmbientCanvas` üzerinden kurulur; `isCrispCardTheme` aktifken (`shadcn/ui`) bileşenler otomatik olarak net kenarlıklı düz kart davranışına geçer.

4. **Paylaşılan Domain Widget'ları (`lib/shared/widgets/`):**
   - Uygulamaya özgü tekrar kullanılabilir bileşenler: `AppScaffold`, `AppPageShell`, `BrandHeaderBar`, `HeroRaceCard`, `ModernRaceCard`, `SwimResultCard`, `LiveResultRow`, `ModernFilterChips`, `ModernSegmentedTabBar`, `StatusBadge`, `ActionTileCard`, `AnimatedCountText`, `ThemePickerSheet`.
   - Ortak bir kart, filtre çubuğu, sekme veya sonuç satırı gerekiyorsa sıfırdan yazılmak yerine bu dizindeki mevcut bileşenler kullanılır veya genişletilir.

5. **Ekranlar (`lib/features/<feature>/*_screen.dart`):**
   - Ekranlar yalnızca token'ları, atomik bileşenleri ve domain widget'larını bir araya getirir.
   - Sayfa iskeleti olarak `AppPageShell` / `AppScaffold` kullanılır; yüzen alt navigasyon çubuğu nedeniyle kaydırılabilir içeriklerde `AppSpacing.screenPadding` veya eşdeğeri alt boşluk korunur.

---

### 3. Geliştirme Kontrol Listesi
- **Tema uyumu:** Yeni widget hem `Cool Horizon` (Soft Glass) hem `shadcn/ui` (Crisp) hem de Açık/Koyu modlarda okunabilir ve kontrastlı mı?
- **Tabular rakamlar:** Süre, derece, puan, kulvar ve sıra numaraları `AppTextStyles.officialTime` / `laneRank` veya `FontFeature.tabularFigures()` kullanıyor mu?
- **Yüklenme & Boş durum:** Veri beklerken `AppSkeleton`, veri yokken `EmptyStateWidget` kullanılıyor mu?
