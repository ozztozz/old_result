import 'package:flutter/material.dart';
import '../../core/components/empty_state_widget.dart';
import '../../core/components/soft_glass_panel.dart';
import '../../core/services/favorite_athletes_service.dart';
import '../../core/services/selected_athlete_service.dart';
import '../../core/services/selected_club_service.dart';
import '../../core/theme/tokens/tokens.dart';
import '../../core/utils/bottom_navigation_reselect.dart';
import '../../core/utils/responsive.dart';
import '../../core/utils/string_utils.dart';
import '../../data/models/athlete.dart';
import '../../data/repositories/swim_repository.dart';
import '../../shared/widgets/app_page_shell.dart';
import '../athletes/athlete_profile_screen.dart';
import '../home/home_screen.dart';

/// 5. Ekran: Favorilerim & Hızlı Takip (Soft Glass + Ambient Glass)
class FavoritesScreen extends StatefulWidget {
  final SwimRepository repository;
  final VoidCallback? onGoToDiscover;

  const FavoritesScreen({
    super.key,
    required this.repository,
    this.onGoToDiscover,
  });

  @override
  State<FavoritesScreen> createState() => _FavoritesScreenState();
}

class _FavoritesScreenState extends State<FavoritesScreen> {
  bool _isLoading = false;
  String? _errorMessage;
  List<AthleteSummaryItem> _favoritesData = [];
  String _searchQuery = '';
  bool _isSearchFocused = false;

  @override
  void initState() {
    super.initState();
    BottomNavigationReselect.favoritesSearchFocusNode
        .addListener(_handleSearchFocusChange);
    FavoriteAthletesService.instance.addListener(_onFavoritesChanged);
    SelectedAthleteService.instance.addListener(_onFavoritesChanged);
    SelectedClubService.instance.addListener(_onFavoritesChanged);
    _loadFavorites();
  }

  @override
  void dispose() {
    BottomNavigationReselect.favoritesSearchFocusNode
        .removeListener(_handleSearchFocusChange);
    FavoriteAthletesService.instance.removeListener(_onFavoritesChanged);
    SelectedAthleteService.instance.removeListener(_onFavoritesChanged);
    SelectedClubService.instance.removeListener(_onFavoritesChanged);
    super.dispose();
  }

  void _handleSearchFocusChange() {
    if (mounted &&
        _isSearchFocused !=
            BottomNavigationReselect.favoritesSearchFocusNode.hasFocus) {
      setState(
        () => _isSearchFocused =
            BottomNavigationReselect.favoritesSearchFocusNode.hasFocus,
      );
    }
  }

  void _onFavoritesChanged() {
    if (mounted) {
      _loadFavorites();
    }
  }

  bool get _isClubMode =>
      SelectedClubService.instance.hasSelectedClub &&
      !SelectedAthleteService.instance.hasSelectedAthlete;

  Future<void> _loadFavorites() async {
    final clubService = SelectedClubService.instance;
    if (_isClubMode) {
      await _loadClubActiveAthletes(clubService);
      return;
    }

    final favoriteIds = FavoriteAthletesService.instance.favoriteIds;
    if (favoriteIds.isEmpty) {
      if (mounted) {
        setState(() {
          _favoritesData = [];
          _errorMessage = null;
          _isLoading = false;
        });
      }
      return;
    }

    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });

    try {
      final list = await widget.repository.getAthletesSummary(favoriteIds);
      if (mounted) {
        setState(() {
          _favoritesData = list;
          _isLoading = false;
        });
      }
    } catch (_) {
      if (mounted) {
        setState(() {
          _errorMessage = 'Favori sporcular yüklenirken bir sorun oluştu.';
          _isLoading = false;
        });
      }
    }
  }

  Future<void> _loadClubActiveAthletes(SelectedClubService clubService) async {
    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });

    try {
      final meets = await widget.repository.searchMeets(
        clubId: clubService.clubId,
        club: clubService.clubName,
        page: 1,
      );
      final recentMeets = meets.take(6).toList();
      final athleteIds = <int>{};

      await Future.wait(
        recentMeets.map((m) async {
          try {
            final page1 = await widget.repository.getMeetResults(
              m.id,
              clubId: clubService.clubId,
              page: 1,
            );
            for (final r in page1) {
              if (r.athleteId > 0 &&
                  (clubService.clubId != null ||
                      clubService.matches(r.clubName, r.clubId))) {
                athleteIds.add(r.athleteId);
              }
            }
            if (page1.length >= 50) {
              final page2 = await widget.repository.getMeetResults(
                m.id,
                clubId: clubService.clubId,
                page: 2,
              );
              for (final r in page2) {
                if (r.athleteId > 0 &&
                    (clubService.clubId != null ||
                        clubService.matches(r.clubName, r.clubId))) {
                  athleteIds.add(r.athleteId);
                }
              }
            }
          } catch (_) {}
        }),
      );

      final idsList = athleteIds.toList();
      final chunks = <List<int>>[];
      for (var i = 0; i < idsList.length; i += 40) {
        chunks.add(idsList.sublist(i, (i + 40).clamp(0, idsList.length)));
      }

      final summaryBatches = await Future.wait(
        chunks.map((c) => widget.repository.getAthletesSummary(c)),
      );
      final combined = summaryBatches.expand((b) => b).toList()
        ..sort((a, b) {
          final ptsA = a.topPerformance?.points ?? -1;
          final ptsB = b.topPerformance?.points ?? -1;
          if (ptsB != ptsA) return ptsB.compareTo(ptsA);
          return a.name.compareTo(b.name);
        });

      if (mounted) {
        setState(() {
          _favoritesData = combined;
          _isLoading = false;
        });
      }
    } catch (_) {
      if (mounted) {
        setState(() {
          _errorMessage = 'Kulüp sporcuları yüklenirken bir sorun oluştu.';
          _isLoading = false;
        });
      }
    }
  }

  void _goToDiscover() {
    if (widget.onGoToDiscover != null) {
      widget.onGoToDiscover!();
      return;
    }
    if (Navigator.of(context).canPop()) {
      Navigator.of(context).pop();
    } else {
      Navigator.of(context).push(
        MaterialPageRoute(
          builder: (_) => HomeScreen(repository: widget.repository),
        ),
      );
    }
  }

  List<AthleteSummaryItem> get _filteredFavorites {
    final q = _searchQuery.trim().toLowerCase();
    if (q.isEmpty) return _favoritesData;
    return _favoritesData.where((fav) {
      return fav.name.toLowerCase().contains(q) ||
          fav.clubName.toLowerCase().contains(q);
    }).toList();
  }

  int get _distinctClubsCount {
    return _favoritesData
        .map((f) => f.clubName.trim())
        .where((c) => c.isNotEmpty)
        .toSet()
        .length;
  }

  int get _highestFina {
    int best = 0;
    for (final f in _favoritesData) {
      final pts = f.topPerformance?.points ?? 0;
      if (pts > best) best = pts;
    }
    return best;
  }

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;
    final filtered = _filteredFavorites;
    final clubService = SelectedClubService.instance;
    final hasClub = _isClubMode;

    return AppPageShell(
      subtitle: hasClub
          ? '${StringUtils.toTitleCase(clubService.clubName!)} · Sporcular'
          : 'Favori Sporcular',
      showBack: false,
      maxWidth: null,
      actions: [
        GlassCircleButton(
          icon: Icons.refresh_outlined,
          iconSize: 20,
          iconColor: palette.textPrimary,
          tooltip: 'Yenile',
          onTap: _loadFavorites,
        ),
      ],
      body: _isLoading
          ? Center(
                        child: CircularProgressIndicator(
                          strokeWidth: 2.2,
                          color: palette.primary,
                        ),
                      )
                    : _errorMessage != null
                        ? Center(
                            child: EmptyStateWidget(
                              title: 'Bağlantı Hatası',
                              message: _errorMessage!,
                              icon: Icons.error_outline,
                              actionText: 'Tekrar Dene',
                              onAction: _loadFavorites,
                            ),
                          )
                        : _favoritesData.isEmpty
                            ? _buildEmptyState(context, palette)
                            : ResponsiveCenter(
                                maxWidth: 960,
                                child: RefreshIndicator(
                                  color: palette.primary,
                                  onRefresh: _loadFavorites,
                                  child: ListView(
                                  controller: BottomNavigationReselect.favoritesScrollController,
                                  keyboardDismissBehavior:
                                      ScrollViewKeyboardDismissBehavior.onDrag,
                                  padding: EdgeInsets.fromLTRB(
                                    AppSpacing.s20,
                                    AppSpacing.sm,
                                    AppSpacing.s20,
                                    64 +
                                        AppSpacing.md +
                                        MediaQuery.viewPaddingOf(context)
                                            .bottom +
                                        AppSpacing.lg,
                                  ),
                                  children: [
                                    // Level 1 Hero Özet Paneli
                                    _buildOverviewHero(palette),
                                    AppSpacing.vLg,

                                    // Level 3 Arama Çubuğu
                                    SoftGlassPanel(
                                      level: 3,
                                      height: 48,
                                      borderRadius: AppRadius.full,
                                      padding: const EdgeInsets.symmetric(
                                        horizontal: AppSpacing.md,
                                      ),
                                      animationDuration:
                                          const Duration(milliseconds: 180),
                                      fillAlphaOverride: palette.isDark
                                          ? (_isSearchFocused ? 0.15 : 0.09)
                                          : (_isSearchFocused ? 0.20 : 0.14),
                                      borderAlphaOverride: palette.isDark
                                          ? (_isSearchFocused ? 0.34 : 0.16)
                                          : (_isSearchFocused ? 0.50 : 0.25),
                                      child: Row(
                                        crossAxisAlignment:
                                            CrossAxisAlignment.center,
                                        children: [
                                          Icon(
                                            Icons.search_outlined,
                                            color: palette.textSecondary,
                                            size: 20,
                                          ),
                                          AppSpacing.h12,
                                          Expanded(
                                            child: TextField(
                                              focusNode: BottomNavigationReselect.favoritesSearchFocusNode,
                                              textInputAction:
                                                  TextInputAction.search,
                                              onChanged: (val) => setState(
                                                () => _searchQuery = val,
                                              ),
                                              style: TextStyle(
                                                fontFamily:
                                                    AppTextStyles.fontFamily,
                                                fontSize: 15,
                                                color: palette.textPrimary,
                                              ),
                                              decoration: InputDecoration(
                                                hintText: hasClub
                                                    ? 'Kulüp sporcusu ara...'
                                                    : 'Sporcu veya kulüp ara...',
                                                hintStyle: TextStyle(
                                                  fontFamily:
                                                      AppTextStyles.fontFamily,
                                                  fontSize: 14.5,
                                                  fontWeight: FontWeight.w400,
                                                  color: palette.textSecondary
                                                      .withValues(alpha: 0.85),
                                                ),
                                                filled: false,
                                                border: InputBorder.none,
                                                enabledBorder: InputBorder.none,
                                                focusedBorder: InputBorder.none,
                                                contentPadding: EdgeInsets.zero,
                                                isDense: true,
                                              ),
                                            ),
                                          ),
                                        ],
                                      ),
                                    ),
                                    AppSpacing.vLg,

                                    // Level 2 Favori Sporcu Kartları
                                    if (filtered.isEmpty)
                                      const EmptyStateWidget(
                                        title: 'Sonuç bulunamadı',
                                        message:
                                            'Arama kriterlerinize uygun favori sporcu bulunamadı.',
                                        icon: Icons.search_off_outlined,
                                        compact: true,
                                      )
                                    else
                                      LayoutBuilder(
                                        builder: (context, constraints) {
                                          if (constraints.maxWidth < 680) {
                                            return Column(
                                              children: filtered
                                                  .map(
                                                    (fav) => _buildFavoriteCard(
                                                      context,
                                                      palette,
                                                      fav,
                                                    ),
                                                  )
                                                  .toList(),
                                            );
                                          }
                                          const spacing = AppSpacing.s12;
                                          final cardWidth =
                                              (constraints.maxWidth - spacing) /
                                                  2;
                                          return Wrap(
                                            spacing: spacing,
                                            runSpacing: 0,
                                            children: filtered
                                                .map(
                                                  (fav) => SizedBox(
                                                    width: cardWidth,
                                                    child: _buildFavoriteCard(
                                                      context,
                                                      palette,
                                                      fav,
                                                    ),
                                                  ),
                                                )
                                                .toList(),
                                          );
                                        },
                                      ),
                                  ],
                                ),
                              ),
                            ),
    );
  }

  /// Koyu Lacivert Hero İstatistik Paneli
  Widget _buildOverviewHero(AppColorPalette palette) {
    final onContrast = palette.textOnContrast;
    return Container(
      decoration: BoxDecoration(
        color: palette.surfaceContrast,
        borderRadius: BorderRadius.circular(20),
      ),
      padding: AppSpacing.cardPadding,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  _isClubMode ? 'KULÜP SPORCULARI' : 'TAKİP ÖZETİ',
                  style: TextStyle(
                    fontFamily: AppTextStyles.displayFontFamily,
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                    letterSpacing: 1.1,
                    color: palette.primary,
                  ),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              AppSpacing.hSm,
              Text(
                'Güncel veriler',
                style: TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 12,
                  color: onContrast.withAlpha(170),
                ),
              ),
            ],
          ),
          AppSpacing.v20,
          Row(
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              Expanded(
                child: _buildHeroMetric(
                  value: '${_favoritesData.length}',
                  label: 'Sporcu',
                  palette: palette,
                ),
              ),
              _buildHeroDivider(palette),
              Expanded(
                child: _buildHeroMetric(
                  value: '$_distinctClubsCount',
                  label: 'Kulüp',
                  palette: palette,
                ),
              ),
              _buildHeroDivider(palette),
              Expanded(
                child: _buildHeroMetric(
                  value: _highestFina > 0 ? '$_highestFina' : '-',
                  label: 'En İyi FINA',
                  palette: palette,
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildHeroMetric({
    required String value,
    required String label,
    required AppColorPalette palette,
  }) {
    final onContrast = palette.textOnContrast;
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: AppSpacing.xs),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.center,
        children: [
          SizedBox(
            height: 46,
            child: Center(
              child: FittedBox(
                fit: BoxFit.scaleDown,
                alignment: Alignment.center,
                child: Text(
                  value,
                  maxLines: 1,
                  softWrap: false,
                  textAlign: TextAlign.center,
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 38,
                    fontWeight: FontWeight.w700,
                    letterSpacing: -0.5,
                    height: 1.0,
                    color: onContrast,
                    fontFeatures: const [FontFeature.tabularFigures()],
                  ),
                ),
              ),
            ),
          ),
          AppSpacing.vXs,
          Text(
            label,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            textAlign: TextAlign.center,
            style: TextStyle(
              fontFamily: AppTextStyles.fontFamily,
              fontSize: 13,
              fontWeight: FontWeight.w500,
              color: onContrast.withAlpha(180),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildHeroDivider(AppColorPalette palette) {
    return Container(
      width: 1,
      height: 36,
      color: palette.textOnContrast.withAlpha(36),
    );
  }

  Widget _buildFavoriteCard(
    BuildContext context,
    AppColorPalette palette,
    AthleteSummaryItem fav,
  ) {
    final latest = fav.latestRace;
    final top = fav.topPerformance;
    final athleteName = StringUtils.formatAthleteName(fav.name);
    final clubName = StringUtils.toTitleCase(fav.clubName);

    final initials = athleteName
        .split(' ')
        .where((w) => w.isNotEmpty)
        .map((w) => w[0])
        .take(2)
        .join()
        .toUpperCase();

    return SoftGlassPanel(
      level: 2,
      borderRadius: AppRadius.cardRadius,
      margin: const EdgeInsets.only(bottom: AppSpacing.s12),
      padding: AppSpacing.cardPadding,
      onTap: () {
        Navigator.of(context).push(
          MaterialPageRoute(
            builder: (_) => AthleteProfileScreen(
              athleteId: fav.id,
              athleteName: fav.name,
              repository: widget.repository,
            ),
          ),
        );
      },
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              Container(
                width: 46,
                height: 46,
                decoration: BoxDecoration(
                  color: palette.accentSoft,
                  shape: BoxShape.circle,
                  border: Border.all(
                    color: palette.accent.withAlpha(90),
                    width: 1.5,
                  ),
                ),
                alignment: Alignment.center,
                child: Text(
                  initials.isEmpty ? 'SP' : initials,
                  style: TextStyle(
                    fontFamily: AppTextStyles.displayFontFamily,
                    fontSize: 15,
                    fontWeight: FontWeight.w800,
                    color: palette.accent,
                  ),
                ),
              ),
              AppSpacing.h12,
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Flexible(
                          child: Text(
                            athleteName,
                            style: TextStyle(
                              fontFamily: AppTextStyles.displayFontFamily,
                              fontFamilyFallback: AppTextStyles.fontFamilyFallback,
                              fontWeight: FontWeight.w700,
                              fontSize: 16.5,
                              letterSpacing: -0.2,
                              color: palette.textPrimary,
                            ),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                        if (fav.birthYear != null) ...[
                          const SizedBox(width: 6),
                          Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 6,
                              vertical: 2,
                            ),
                            decoration: BoxDecoration(
                              color: palette.accentSoft,
                              borderRadius: BorderRadius.circular(6),
                            ),
                            child: Text(
                              '${fav.birthYear}',
                              style: TextStyle(
                                fontFamily: 'JetBrainsMono',
                                fontSize: 10.5,
                                fontWeight: FontWeight.w700,
                                color: palette.accent,
                              ),
                            ),
                          ),
                        ],
                      ],
                    ),
                    const SizedBox(height: 3),
                    Text(
                      clubName,
                      style: TextStyle(
                        fontFamily: AppTextStyles.fontFamily,
                        color: palette.textSecondary,
                        fontSize: 13,
                        fontWeight: FontWeight.w500,
                      ),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 4),
              IconButton(
                icon: Icon(
                  Icons.star_rounded,
                  color: palette.statusWarning,
                  size: 22,
                ),
                tooltip: 'Favorilerden çıkar',
                visualDensity: VisualDensity.compact,
                onPressed: () =>
                    FavoriteAthletesService.instance.removeFavorite(fav.id),
              ),
              Icon(
                Icons.chevron_right_rounded,
                size: 20,
                color: palette.textMuted,
              ),
            ],
          ),
          if (latest != null || top != null) ...[
            const SizedBox(height: 12),
            Row(
              children: [
                if (latest != null)
                  Expanded(
                    child: _buildFavStatBox(
                      palette,
                      label: 'SON YARIŞ',
                      value: latest.time,
                      sub:
                          '${latest.distance}m ${StringUtils.toTitleCase(latest.stroke)}',
                      accentColor: palette.accent,
                    ),
                  ),
                if (latest != null && top != null) const SizedBox(width: 8),
                if (top != null)
                  Expanded(
                    child: _buildFavStatBox(
                      palette,
                      label: 'EN İYİ FINA',
                      value: top.points != null ? '${top.points} pt' : top.time,
                      sub:
                          '${top.distance}m ${StringUtils.toTitleCase(top.stroke)}',
                      accentColor: palette.statusSuccess,
                    ),
                  ),
              ],
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildFavStatBox(
    AppColorPalette palette, {
    required String label,
    required String value,
    required String sub,
    required Color accentColor,
  }) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
      decoration: BoxDecoration(
        color: palette.isDark
            ? Colors.white.withAlpha(14)
            : palette.surfaceSecondary,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(
          color: palette.divider,
          width: 0.8,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            label,
            style: TextStyle(
              fontFamily: AppTextStyles.fontFamily,
              fontSize: 9.5,
              fontWeight: FontWeight.w700,
              letterSpacing: 0.6,
              color: palette.textMuted,
            ),
          ),
          const SizedBox(height: 2),
          Row(
            crossAxisAlignment: CrossAxisAlignment.baseline,
            textBaseline: TextBaseline.alphabetic,
            children: [
              Flexible(
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  alignment: Alignment.centerLeft,
                  child: Text(
                    value,
                    maxLines: 1,
                    style: TextStyle(
                      fontFamily: 'JetBrainsMono',
                      fontSize: 13.5,
                      fontWeight: FontWeight.w700,
                      color: accentColor,
                      fontFeatures: const [FontFeature.tabularFigures()],
                    ),
                  ),
                ),
              ),
              const SizedBox(width: 6),
              Expanded(
                child: Text(
                  sub,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 11.5,
                    fontWeight: FontWeight.w500,
                    color: palette.textSecondary,
                  ),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildEmptyState(BuildContext context, AppColorPalette palette) {
    return Center(
      child: SingleChildScrollView(
        padding: EdgeInsets.fromLTRB(
          AppSpacing.s20,
          AppSpacing.lg,
          AppSpacing.s20,
          64 + AppSpacing.md + MediaQuery.of(context).padding.bottom + AppSpacing.lg,
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.center,
          children: [
            SizedBox(
              width: 96,
              height: 96,
              child: Stack(
                alignment: Alignment.center,
                children: [
                  Container(
                    width: 92,
                    height: 92,
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      border: Border.all(
                        color: palette.textSecondary.withValues(alpha: 0.25),
                        width: 1.0,
                      ),
                    ),
                  ),
                  SoftGlassPanel(
                    level: 3,
                    shape: BoxShape.circle,
                    width: 58,
                    height: 58,
                    padding: EdgeInsets.zero,
                    child: Center(
                      child: Icon(
                        Icons.star_outline_rounded,
                        size: 26,
                        color: palette.primary,
                      ),
                    ),
                  ),
                ],
              ),
            ),
            AppSpacing.vMd,
            Text(
              'Henüz favori sporcu eklemediniz',
              textAlign: TextAlign.center,
              style: AppTextStyles.raceTitle.copyWith(
                color: palette.textPrimary,
              ),
            ),
            AppSpacing.vXs,
            Text(
              'Sporcu profilindeki yıldız simgesine dokunarak takip etmek istediğiniz sporcuları buraya ekleyebilirsiniz.',
              textAlign: TextAlign.center,
              style: AppTextStyles.categorySeries.copyWith(
                color: palette.textSecondary,
              ),
            ),
            AppSpacing.vMd,
            SoftGlassPanel(
              level: 3,
              borderRadius: AppRadius.full,
              padding: const EdgeInsets.symmetric(
                horizontal: AppSpacing.lg,
                vertical: AppSpacing.s12,
              ),
              onTap: _goToDiscover,
              child: Text(
                "Keşfet'e Git",
                style: TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 14,
                  fontWeight: FontWeight.w600,
                  color: palette.textPrimary,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
