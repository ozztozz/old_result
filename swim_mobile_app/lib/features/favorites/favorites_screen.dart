import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../../core/components/app_bottom_sheet.dart';
import '../../core/components/app_button.dart';
import '../../core/components/empty_state_widget.dart';
import '../../core/components/section_header.dart';
import '../../core/components/soft_glass_panel.dart';
import '../../core/services/favorite_athletes_service.dart';
import '../../core/services/selected_athlete_service.dart';
import '../../core/services/selected_club_service.dart';
import '../../core/theme/tokens/tokens.dart';
import '../../core/utils/bottom_navigation_reselect.dart';
import '../../core/utils/responsive.dart';
import '../../core/utils/string_utils.dart';
import '../../core/utils/ui_essentials.dart';
import '../../data/models/athlete.dart';
import '../../data/models/meet.dart';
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
  List<int> _loadedFavoriteIds = [];
  bool _loadedClubMode = false;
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
    if (!mounted) return;
    final currentIds = FavoriteAthletesService.instance.favoriteIds;
    final sameMode = _isClubMode == _loadedClubMode;
    final sameIds = _isClubMode || _listEquals(currentIds, _loadedFavoriteIds);
    if (sameMode && sameIds && _favoritesData.isNotEmpty) {
      setState(() {});
      return;
    }
    _loadFavorites();
  }

  bool _listEquals(List<int> a, List<int> b) {
    if (a.length != b.length) return false;
    for (var i = 0; i < a.length; i++) {
      if (a[i] != b[i]) return false;
    }
    return true;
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
    _loadedClubMode = false;
    _loadedFavoriteIds = List<int>.from(favoriteIds);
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
      final list = await _fetchBatchedAthleteSummaries(favoriteIds);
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

  Future<List<AthleteSummaryItem>> _fetchBatchedAthleteSummaries(
    List<int> ids,
  ) async {
    if (ids.isEmpty) return const [];
    final chunks = <List<int>>[];
    for (var i = 0; i < ids.length; i += 40) {
      chunks.add(ids.sublist(i, (i + 40).clamp(0, ids.length)));
    }
    final batches = await Future.wait(
      chunks.map((c) => widget.repository.getAthletesSummary(c)),
    );
    return batches.expand((b) => b).toList();
  }

  Future<void> _loadClubActiveAthletes(SelectedClubService clubService) async {
    _loadedClubMode = true;
    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });

    try {
      final allMeets = <MeetSummary>[];
      var meetPage = 1;
      while (true) {
        final pageMeets = await widget.repository.searchMeets(
          clubId: clubService.clubId,
          club: clubService.clubName,
          page: meetPage,
        );
        if (pageMeets.isEmpty) break;
        allMeets.addAll(pageMeets);
        if (pageMeets.length < 20) break;
        meetPage++;
      }

      final athleteIds = <int>{};
      for (var i = 0; i < allMeets.length; i += 5) {
        final meetBatch = allMeets.sublist(
          i,
          (i + 5).clamp(0, allMeets.length),
        );
        await Future.wait(
          meetBatch.map((m) async {
            try {
              var resultPage = 1;
              while (true) {
                final results = await widget.repository.getMeetResults(
                  m.id,
                  clubId: clubService.clubId,
                  page: resultPage,
                );
                if (results.isEmpty) break;
                for (final r in results) {
                  if (r.athleteId > 0 &&
                      (clubService.clubId != null ||
                          clubService.matches(r.clubName, r.clubId))) {
                    athleteIds.add(r.athleteId);
                  }
                }
                if (results.length < 50) break;
                resultPage++;
              }
            } catch (_) {}
          }),
        );
      }

      final allSummaries = await _fetchBatchedAthleteSummaries(
        athleteIds.toList(),
      );
      final combined = allSummaries
          .where((a) => clubService.matches(a.clubName))
          .toList()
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
      final resolvedName = FavoriteAthletesService.instance
          .resolveDisplayName(fav.id, fav.name)
          .toLowerCase();
      return resolvedName.contains(q) ||
          fav.name.toLowerCase().contains(q) ||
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
          : 'Sporcular',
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
                                  child: Scrollbar(
                                    controller: BottomNavigationReselect
                                        .favoritesScrollController,
                                    child: ListView(
                                      controller: BottomNavigationReselect
                                          .favoritesScrollController,
                                      keyboardDismissBehavior:
                                          ScrollViewKeyboardDismissBehavior
                                              .onDrag,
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

                                    // Level 2 Yaş Grubuna Göre Sporcu Kartları
                                    if (filtered.isEmpty)
                                      const EmptyStateWidget(
                                        title: 'Sonuç bulunamadı',
                                        message:
                                            'Arama kriterlerinize uygun sporcu bulunamadı.',
                                        icon: Icons.search_off_outlined,
                                        compact: true,
                                      )
                                    else
                                      ..._buildGroupedFavoriteSections(
                                        context,
                                        palette,
                                        filtered,
                                      ),
                                  ],
                                ),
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

  String _ageGroupTitle(int? birthYear) {
    if (birthYear == null || birthYear <= 1900) {
      return 'Yaş Grubu Belirtilmemiş';
    }
    final age = DateTime.now().year - birthYear;
    if (age > 0 && age < 120) {
      return '$age Yaş ($birthYear)';
    }
    return '$birthYear';
  }

  List<Widget> _buildGroupedFavoriteSections(
    BuildContext context,
    AppColorPalette palette,
    List<AthleteSummaryItem> athletes,
  ) {
    final grouped = <int?, List<AthleteSummaryItem>>{};
    for (final athlete in athletes) {
      final key = (athlete.birthYear != null && athlete.birthYear! > 1900)
          ? athlete.birthYear
          : null;
      grouped.putIfAbsent(key, () => []).add(athlete);
    }

    final sortedKeys = grouped.keys.toList()
      ..sort((a, b) {
        if (a == null && b == null) return 0;
        if (a == null) return 1;
        if (b == null) return -1;
        return b.compareTo(a);
      });

    final widgets = <Widget>[];
    for (var i = 0; i < sortedKeys.length; i++) {
      final key = sortedKeys[i];
      final items = grouped[key]!;
      if (i > 0) {
        widgets.add(AppSpacing.vSm);
      }
      widgets.add(
        SectionHeader(
          title: _ageGroupTitle(key),
          trailingText: '${items.length.humanizedCount()} sporcu',
        ),
      );
      widgets.add(AppSpacing.v12);
      widgets.add(
        LayoutBuilder(
          builder: (context, constraints) {
            if (constraints.maxWidth < 680) {
              return Column(
                children: items
                    .map((fav) => _buildFavoriteCard(context, palette, fav))
                    .toList(),
              );
            }
            const spacing = AppSpacing.s12;
            final cardWidth = (constraints.maxWidth - spacing) / 2;
            return Wrap(
              spacing: spacing,
              runSpacing: 0,
              children: items
                  .map(
                    (fav) => SizedBox(
                      width: cardWidth,
                      child: _buildFavoriteCard(context, palette, fav),
                    ),
                  )
                  .toList(),
            );
          },
        ),
      );
    }
    return widgets;
  }

  Widget _buildFavoriteCard(
    BuildContext context,
    AppColorPalette palette,
    AthleteSummaryItem fav,
  ) {
    final isMasked = StringUtils.isMaskedAthleteName(fav.name);
    final customName = FavoriteAthletesService.instance.getCustomName(fav.id);
    final hasCustomName =
        isMasked && customName != null && customName.trim().isNotEmpty;
    final athleteName = FavoriteAthletesService.instance.resolveDisplayName(
      fav.id,
      fav.name,
    );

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
              athleteName: athleteName,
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
                    Text(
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
                    if (isMasked && !hasCustomName) ...[
                      const SizedBox(height: 4),
                      GestureDetector(
                        behavior: HitTestBehavior.opaque,
                        onTap: () => _showEditMaskedNameSheet(context, fav),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Icon(
                              Icons.edit_outlined,
                              size: 13,
                              color: palette.primary,
                            ),
                            const SizedBox(width: 4),
                            Flexible(
                              child: Text(
                                'Doğru ismi yaz',
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: TextStyle(
                                  fontFamily: AppTextStyles.fontFamily,
                                  fontSize: 12,
                                  fontWeight: FontWeight.w600,
                                  color: palette.primary,
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ],
                ),
              ),
              const SizedBox(width: 4),
              if (isMasked && !hasCustomName)
                IconButton(
                  icon: Icon(
                    Icons.edit_outlined,
                    color: palette.primary,
                    size: 20,
                  ),
                  tooltip: 'Doğru ismi yaz',
                  visualDensity: VisualDensity.compact,
                  onPressed: () => _showEditMaskedNameSheet(context, fav),
                ),
              Icon(
                Icons.chevron_right_rounded,
                size: 20,
                color: palette.textMuted,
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
          64 + AppSpacing.md + MediaQuery.paddingOf(context).bottom + AppSpacing.lg,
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

  Future<void> _showEditMaskedNameSheet(
    BuildContext context,
    AthleteSummaryItem fav,
  ) async {
    FocusManager.instance.primaryFocus?.unfocus();
    final result = await AppBottomSheet.show<({String name, bool syncedToDb})>(
      context,
      builder: (_) => _EditMaskedAthleteNameSheet(
        athleteId: fav.id,
        rawMaskedName: fav.name,
        clubName: fav.clubName,
        repository: widget.repository,
        initialCustomName: FavoriteAthletesService.instance.getCustomName(fav.id),
      ),
    );
    if (!mounted || result == null) return;
    if (result.syncedToDb && result.name.isNotEmpty) {
      setState(() {
        _favoritesData = _favoritesData
            .map(
              (item) => item.id == fav.id
                  ? AthleteSummaryItem(
                      id: item.id,
                      name: result.name,
                      birthYear: item.birthYear,
                      clubName: item.clubName,
                      latestRace: item.latestRace,
                      topPerformance: item.topPerformance,
                    )
                  : item,
            )
            .toList();
      });
    } else if (!result.syncedToDb && result.name.isNotEmpty) {
      ScaffoldMessenger.of(this.context).showSnackBar(
        const SnackBar(
          content: Text('İsim yerelde kaydedildi, veritabanına yazılamadı.'),
        ),
      );
    }
  }
}

class _EditMaskedAthleteNameSheet extends StatefulWidget {
  final int athleteId;
  final String rawMaskedName;
  final String clubName;
  final SwimRepository repository;
  final String? initialCustomName;

  const _EditMaskedAthleteNameSheet({
    required this.athleteId,
    required this.rawMaskedName,
    required this.clubName,
    required this.repository,
    this.initialCustomName,
  });

  @override
  State<_EditMaskedAthleteNameSheet> createState() =>
      _EditMaskedAthleteNameSheetState();
}

class _EditMaskedAthleteNameSheetState
    extends State<_EditMaskedAthleteNameSheet> {
  late final TextEditingController _controller;
  bool _isSaving = false;
  String? _errorText;

  @override
  void initState() {
    super.initState();
    _controller = TextEditingController(text: widget.initialCustomName ?? '');
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (_isSaving) return;
    final trimmed = _controller.text.trim();
    if (trimmed.isEmpty) {
      setState(() => _errorText = 'Lütfen sporcu adını ve soyadını yazın.');
      return;
    }

    if (StringUtils.isMaskedAthleteName(widget.rawMaskedName) &&
        !StringUtils.matchesMaskedPattern(widget.rawMaskedName, trimmed)) {
      final maskedDisplay = StringUtils.formatAthleteName(widget.rawMaskedName);
      setState(
        () => _errorText =
            'Girilen ad maskeli kalıp ($maskedDisplay) ile uyuşmuyor.',
      );
      return;
    }

    setState(() {
      _isSaving = true;
      _errorText = null;
    });

    var savedName = trimmed;
    var syncedToDb = false;
    try {
      savedName = await widget.repository.updateAthleteName(
        widget.athleteId,
        trimmed,
      );
      syncedToDb = true;
    } catch (_) {
      syncedToDb = false;
    }

    await FavoriteAthletesService.instance.setCustomName(
      widget.athleteId,
      savedName,
    );
    if (mounted) {
      Navigator.of(context).pop((name: savedName, syncedToDb: syncedToDb));
    }
  }

  Future<void> _resetToDefault() async {
    if (_isSaving) return;
    setState(() => _isSaving = true);
    await FavoriteAthletesService.instance.clearCustomName(widget.athleteId);
    if (mounted) {
      Navigator.of(context).pop((name: '', syncedToDb: true));
    }
  }

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;
    final maskedDisplay = StringUtils.formatAthleteName(widget.rawMaskedName);
    final clubDisplay = StringUtils.toTitleCase(widget.clubName);
    final hasExistingCustomName = widget.initialCustomName.isUsable;

    return AppBottomSheet(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            'Sporcu İsmini Düzenle',
            style: TextStyle(
              fontFamily: AppTextStyles.displayFontFamily,
              fontSize: 18,
              fontWeight: FontWeight.w700,
              color: palette.textPrimary,
            ),
          ),
          AppSpacing.vXs,
          Text(
            clubDisplay.isUsable
                ? 'Maskeli kayıt: $maskedDisplay · $clubDisplay'
                : 'Maskeli kayıt: $maskedDisplay',
            style: TextStyle(
              fontFamily: AppTextStyles.fontFamily,
              fontSize: 13.5,
              color: palette.textSecondary,
            ),
          ),
          AppSpacing.vMd,
          TextField(
            controller: _controller,
            autofocus: true,
            maxLength: 50,
            inputFormatters: [
              FilteringTextInputFormatter.deny(RegExp('[0-9]')),
              FilteringTextInputFormatter.deny(RegExp(r'^\s')),
              FilteringTextInputFormatter.deny(
                RegExp(r'\s\s'),
                replacementString: ' ',
              ),
            ],
            textCapitalization: TextCapitalization.words,
            keyboardType: TextInputType.name,
            autofillHints: const [AutofillHints.name],
            autocorrect: false,
            textInputAction: TextInputAction.done,
            onChanged: (_) {
              if (_errorText != null) {
                setState(() => _errorText = null);
              }
            },
            onSubmitted: (_) => _save(),
            style: TextStyle(
              fontFamily: AppTextStyles.fontFamily,
              fontSize: 15.5,
              color: palette.textPrimary,
            ),
            decoration: InputDecoration(
              labelText: 'Sporcu Adı Soyadı',
              hintText: 'Örn. Elif Yılmaz',
              errorText: _errorText,
              errorMaxLines: 2,
              counterText: '',
              filled: true,
              fillColor: palette.isDark
                  ? Colors.white.withValues(alpha: 0.06)
                  : palette.surfaceSecondary,
              border: OutlineInputBorder(
                borderRadius: AppRadius.inputRadius,
                borderSide: BorderSide(color: palette.divider),
              ),
              enabledBorder: OutlineInputBorder(
                borderRadius: AppRadius.inputRadius,
                borderSide: BorderSide(color: palette.divider),
              ),
              focusedBorder: OutlineInputBorder(
                borderRadius: AppRadius.inputRadius,
                borderSide: BorderSide(color: palette.primary, width: 1.5),
              ),
            ),
          ),
          AppSpacing.vMd,
          Row(
            children: [
              Expanded(
                child: AppButton.secondary(
                  text: 'İptal',
                  onPressed:
                      _isSaving ? null : () => Navigator.of(context).pop(),
                ),
              ),
              AppSpacing.h12,
              Expanded(
                child: AppButton(
                  text: 'Kaydet',
                  isLoading: _isSaving,
                  onPressed: _isSaving ? null : _save,
                ),
              ),
            ],
          ),
          if (hasExistingCustomName) ...[
            AppSpacing.vSm,
            AppButton(
              text: 'Maskeli İsme Dön',
              variant: AppButtonVariant.text,
              onPressed: _isSaving ? null : _resetToDefault,
            ),
          ],
        ],
      ),
    );
  }
}
