import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../core/components/app_bottom_sheet.dart';
import '../../core/components/empty_state_widget.dart';
import '../../core/components/soft_glass_panel.dart';
import '../../core/network/api_client.dart';
import '../../core/services/favorite_athletes_service.dart';
import '../../core/services/selected_club_service.dart';
import '../../core/theme/tokens/tokens.dart';
import '../../core/utils/string_utils.dart';
import '../../data/models/athlete.dart';
import '../../data/models/baraj_rule.dart';
import '../../data/repositories/swim_repository.dart';
import '../../features/athletes/athlete_profile_screen.dart';
import '../../features/barajlar/barajlar_screen.dart';
import '../../features/barajlar/federasyon_karmasi_screen.dart';
import '../../features/calendar/event_calendar_screen.dart';
import '../../features/clubs/club_search_screen.dart';
import '../../features/clubs/relay_simulator_screen.dart';
import '../../features/live/club_baraj_screen.dart';
import '../../features/meets/meet_search_screen.dart';
import '../../features/onboarding/onboarding_screen.dart';
import '../../features/rankings/rankings_screen.dart';
import 'theme_picker_sheet.dart';

/// Hızlı Arama / Komut Paleti öğesi.
class AppCommandItem {
  final String title;
  final String subtitle;
  final IconData icon;
  final List<String> keywords;
  final bool isShortcut;
  final int? tabIndex;
  final VoidCallback onTap;

  const AppCommandItem({
    required this.title,
    required this.subtitle,
    required this.icon,
    this.keywords = const [],
    this.isShortcut = false,
    this.tabIndex,
    required this.onTap,
  });

  bool matches(String normalizedQuery) {
    if (normalizedQuery.isEmpty) return true;
    final haystack = StringUtils.normalizeForSearch(
      '$title $subtitle ${keywords.join(' ')}',
    );
    final tokens = normalizedQuery.split(' ').where((t) => t.isNotEmpty);
    return tokens.every(haystack.contains);
  }
}

/// Ana kabuk tarafından sağlanan sekme değiştirme ve repository bağlantısı.
class CommandPaletteRegistry {
  CommandPaletteRegistry._();
  static final CommandPaletteRegistry instance = CommandPaletteRegistry._();

  SwimRepository? repository;
  ValueChanged<int>? onSelectTab;
  int currentTabIndex = 0;

  void configure({
    required SwimRepository repository,
    required ValueChanged<int> onSelectTab,
    int currentTabIndex = 0,
  }) {
    this.repository = repository;
    this.onSelectTab = onSelectTab;
    this.currentTabIndex = currentTabIndex;
  }
}

/// Uygulama içi hızlı arama / komut paleti alt sayfası.
class CommandPaletteSheet extends StatefulWidget {
  final SwimRepository? repository;
  final ValueChanged<int>? onSelectTab;

  const CommandPaletteSheet({
    super.key,
    this.repository,
    this.onSelectTab,
  });

  static Future<void> show(
    BuildContext context, {
    SwimRepository? repository,
    ValueChanged<int>? onSelectTab,
  }) {
    FocusManager.instance.primaryFocus?.unfocus();
    return AppBottomSheet.show<void>(
      context,
      useRootNavigator: true,
      builder: (_) => CommandPaletteSheet(
        repository: repository,
        onSelectTab: onSelectTab,
      ),
    );
  }

  @override
  State<CommandPaletteSheet> createState() => _CommandPaletteSheetState();
}

class _CommandPaletteSheetState extends State<CommandPaletteSheet> {
  final TextEditingController _searchCtrl = TextEditingController();
  final ScrollController _scrollCtrl = ScrollController();
  String _query = '';
  Timer? _debounce;
  int _searchSeq = 0;
  bool _isSearchingAthletes = false;
  List<AthleteSearchItem> _athleteResults = const [];
  List<BarajEventOption> _barajEvents = const [];
  bool _barajLoaded = false;

  @override
  void initState() {
    super.initState();
    _preloadBarajEvents();
  }

  Future<void> _preloadBarajEvents() async {
    if (_barajLoaded) return;
    try {
      final res = await _repo.getBarajlar(eventsOnly: true);
      if (!mounted) return;
      setState(() {
        _barajEvents = res.events;
        _barajLoaded = true;
      });
    } catch (_) {
      _barajLoaded = true;
    }
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _searchCtrl.dispose();
    _scrollCtrl.dispose();
    super.dispose();
  }

  void _onQueryChanged(String value) {
    setState(() => _query = value);
    _debounce?.cancel();
    final trimmed = value.trim();
    if (trimmed.length < 2) {
      _searchSeq++;
      if (_athleteResults.isNotEmpty || _isSearchingAthletes) {
        setState(() {
          _athleteResults = const [];
          _isSearchingAthletes = false;
        });
      }
      return;
    }

    final clubService = SelectedClubService.instance;
    final favService = FavoriteAthletesService.instance;
    if (!clubService.hasSelectedClub && favService.favoriteIds.isEmpty) {
      _searchSeq++;
      if (_athleteResults.isNotEmpty || _isSearchingAthletes) {
        setState(() {
          _athleteResults = const [];
          _isSearchingAthletes = false;
        });
      }
      return;
    }

    final seq = ++_searchSeq;
    setState(() => _isSearchingAthletes = true);
    _debounce = Timer(const Duration(milliseconds: 250), () async {
      try {
        final res = await _repo.searchGlobal(
          trimmed,
          type: 'athlete',
          clubId: clubService.clubId,
          athleteIds: favService.favoriteIds,
        );
        if (!mounted || seq != _searchSeq) return;
        final filteredAthletes = res.athletes.where((a) {
          final inClub =
              clubService.hasSelectedClub && clubService.matches(a.clubName);
          final inFavs = favService.isFavorite(a.id);
          return inClub || inFavs;
        }).toList();
        setState(() {
          _athleteResults = filteredAthletes;
          _isSearchingAthletes = false;
        });
      } catch (_) {
        if (!mounted || seq != _searchSeq) return;
        setState(() {
          _athleteResults = const [];
          _isSearchingAthletes = false;
        });
      }
    });
  }

  SwimRepository get _repo =>
      widget.repository ??
      CommandPaletteRegistry.instance.repository ??
      SwimRepository(apiClient: ApiClient());

  void _navigateToTab(int index) {
    final navigator = Navigator.of(context, rootNavigator: true);
    navigator.pop();
    final tabCallback =
        widget.onSelectTab ?? CommandPaletteRegistry.instance.onSelectTab;
    tabCallback?.call(index);
  }

  void _pushPage(Widget page) {
    final navigator = Navigator.of(context, rootNavigator: true);
    navigator.pop();
    navigator.push(MaterialPageRoute(builder: (_) => page));
  }

  List<AppCommandItem> _buildCommands() {
    final hasClub = SelectedClubService.instance.hasSelectedClub;
    return [
      AppCommandItem(
        title: 'Ana Sayfa',
        subtitle: 'Duyurular, hızlı araçlar ve özet',
        icon: Icons.home_outlined,
        keywords: const ['ana sayfa', 'home', 'duyuru', 'haber', 'ozet'],
        isShortcut: true,
        tabIndex: 0,
        onTap: () => _navigateToTab(0),
      ),
      AppCommandItem(
        title: 'Canlı Takip',
        subtitle: 'Anlık sonuçlar ve yarış programı',
        icon: Icons.sensors_rounded,
        keywords: const ['canli', 'live', 'yaris', 'sonuc', 'seri', 'musabaka'],
        isShortcut: true,
        tabIndex: 1,
        onTap: () => _navigateToTab(1),
      ),
      AppCommandItem(
        title: 'Sporcular',
        subtitle: 'Yaş grupları ve PB dereceleri',
        icon: Icons.people_outline_rounded,
        keywords: const ['sporcu', 'pb', 'derece', 'en iyi', 'yas grubu', 'favori'],
        isShortcut: true,
        tabIndex: 2,
        onTap: () => _navigateToTab(2),
      ),
      AppCommandItem(
        title: 'Barajlar',
        subtitle: hasClub ? 'Kulüp baraj durumu ve hedefler' : 'Resmi A / B baraj süreleri',
        icon: Icons.timer_outlined,
        keywords: const ['baraj', 'sure', 'katilim', 'hedef', 'reglaman'],
        isShortcut: true,
        onTap: () => _pushPage(
          hasClub
              ? ClubBarajScreen(repository: _repo)
              : BarajlarScreen(repository: _repo),
        ),
      ),
      AppCommandItem(
        title: 'Top 25 Sıralama',
        subtitle: 'Branş ve yaşa göre en iyiler',
        icon: Icons.emoji_events_outlined,
        keywords: const ['top 25', 'siralama', 'ranking', 'fina', 'rekor', 'brans'],
        isShortcut: true,
        onTap: () => _pushPage(RankingsScreen(repository: _repo)),
      ),
      AppCommandItem(
        title: 'Yarış Takvimi',
        subtitle: 'Yaklaşan müsabaka tarihleri ve yerleri',
        icon: Icons.calendar_month_outlined,
        keywords: const ['takvim', 'calendar', 'tarih', 'etkinlik', 'program'],
        isShortcut: true,
        onTap: () => _pushPage(EventCalendarScreen(repository: _repo)),
      ),
      AppCommandItem(
        title: 'Müsabaka Ara',
        subtitle: 'Geçmiş ve güncel tüm müsabaka sonuçları',
        icon: Icons.pool_rounded,
        keywords: const ['musabaka', 'yaris ara', 'arsiv', 'sonuclar', 'meet'],
        onTap: () => _pushPage(MeetSearchScreen(repository: _repo)),
      ),
      AppCommandItem(
        title: 'Kulüp Ara',
        subtitle: 'Kulüp profilleri, şehirler ve istatistikler',
        icon: Icons.groups_outlined,
        keywords: const ['kulup', 'takim', 'club', 'sehir', 'ara'],
        onTap: () => _pushPage(ClubSearchScreen(repository: _repo)),
      ),
      AppCommandItem(
        title: 'Bayrak Simülatörü',
        subtitle: 'Kulüp için en hızlı bayrak takımı hesaplama',
        icon: Icons.swap_calls_rounded,
        keywords: const ['bayrak', 'relay', '4x100', '4x50', 'simulator'],
        onTap: () => _pushPage(RelaySimulatorScreen(repository: _repo)),
      ),
      AppCommandItem(
        title: 'Federasyon Karması',
        subtitle: 'Milli takım ve federasyon karması seçme barajları',
        icon: Icons.workspace_premium_outlined,
        keywords: const ['federasyon', 'karma', 'milli takim', 'secme'],
        onTap: () => _pushPage(FederasyonKarmasiScreen(repository: _repo)),
      ),
      AppCommandItem(
        title: 'Tema & Görünüm',
        subtitle: 'Açık, koyu ve buz mavisi renk temaları',
        icon: Icons.palette_outlined,
        keywords: const ['tema', 'renk', 'koyu', 'acik', 'gorunum', 'palet'],
        onTap: () {
          final rootCtx = Navigator.of(context, rootNavigator: true).context;
          Navigator.of(context, rootNavigator: true).pop();
          ThemePickerSheet.show(rootCtx);
        },
      ),
      AppCommandItem(
        title: 'Profil / Kulüp Değiştir',
        subtitle: 'Aktif sporcu veya kulüp seçimini güncelle',
        icon: Icons.manage_accounts_outlined,
        keywords: const ['profil', 'kulup degistir', 'hesap', 'secim', 'onboarding'],
        onTap: () => _pushPage(
          OnboardingScreen(repository: _repo),
        ),
      ),
    ];
  }

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;
    final allCommands = _buildCommands();
    final normalizedQuery = StringUtils.normalizeForSearch(_query);
    final activeTab = CommandPaletteRegistry.instance.currentTabIndex;
    final filtered = normalizedQuery.isEmpty
        ? allCommands
            .where((c) => c.isShortcut && c.tabIndex != activeTab)
            .take(5)
            .toList()
        : allCommands.where((c) => c.matches(normalizedQuery)).toList();

    final queryTokens = normalizedQuery
        .split(' ')
        .where((t) => t.isNotEmpty)
        .toList();
    final filteredBarajlar = normalizedQuery.length < 2
        ? const <BarajEventOption>[]
        : _barajEvents.where((b) {
            final haystack = StringUtils.normalizeForSearch(
              '${b.title} ${b.barajAdi} ${b.city} ${b.dateText}',
            );
            return queryTokens.every(haystack.contains);
          }).toList();

    return AppBottomSheet(
      scrollable: false,
      fillColorOverride:
          palette.isDark ? palette.surface : const Color(0xFFF4F9FB),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Icon(
                Icons.bolt_rounded,
                size: 20,
                color: palette.primary,
              ),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  'Hızlı Arama',
                  style: TextStyle(
                    fontFamily: AppTextStyles.displayFontFamily,
                    fontSize: 17,
                    fontWeight: FontWeight.w700,
                    color: palette.textPrimary,
                  ),
                ),
              ),
            ],
          ),
          AppSpacing.v12,
          SoftGlassPanel(
            level: 3,
            height: 46,
            borderRadius: AppRadius.inputRadius,
            padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md),
            child: Row(
              children: [
                Icon(
                  Icons.search_rounded,
                  size: 19,
                  color: palette.textSecondary,
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: TextField(
                    controller: _searchCtrl,
                    autofocus: true,
                    autocorrect: false,
                    textInputAction: TextInputAction.search,
                    onChanged: _onQueryChanged,
                    onSubmitted: (_) {
                      if (filtered.isNotEmpty) {
                        HapticFeedback.selectionClick();
                        filtered.first.onTap();
                      } else if (_athleteResults.isNotEmpty) {
                        final a = _athleteResults.first;
                        final displayName = FavoriteAthletesService.instance
                            .resolveDisplayName(a.id, a.name);
                        HapticFeedback.selectionClick();
                        _pushPage(
                          AthleteProfileScreen(
                            athleteId: a.id,
                            athleteName: displayName,
                            repository: _repo,
                          ),
                        );
                      }
                    },
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 14.5,
                      color: palette.textPrimary,
                    ),
                    decoration: InputDecoration(
                      hintText: 'Sporcu, baraj veya sayfa ara...',
                      hintStyle: TextStyle(
                        fontFamily: AppTextStyles.fontFamily,
                        fontSize: 13.5,
                        color: palette.textSecondary.withValues(alpha: 0.8),
                      ),
                      border: InputBorder.none,
                      enabledBorder: InputBorder.none,
                      focusedBorder: InputBorder.none,
                      isDense: true,
                      contentPadding: EdgeInsets.zero,
                    ),
                  ),
                ),
                if (_query.isNotEmpty)
                  GestureDetector(
                    behavior: HitTestBehavior.opaque,
                    onTap: () {
                      _searchCtrl.clear();
                      _onQueryChanged('');
                    },
                    child: Icon(
                      Icons.close_rounded,
                      size: 18,
                      color: palette.textSecondary,
                    ),
                  ),
              ],
            ),
          ),
          AppSpacing.v12,
          Flexible(
            child: (filtered.isEmpty &&
                    filteredBarajlar.isEmpty &&
                    _athleteResults.isEmpty &&
                    !_isSearchingAthletes)
                ? const Center(
                    child: EmptyStateWidget(
                      title: 'Eşleşen işlev bulunamadı',
                      message: 'Farklı bir anahtar kelime deneyin.',
                      icon: Icons.search_off_rounded,
                      compact: true,
                    ),
                  )
                : Scrollbar(
                    controller: _scrollCtrl,
                    child: ListView(
                      controller: _scrollCtrl,
                      keyboardDismissBehavior:
                          ScrollViewKeyboardDismissBehavior.onDrag,
                      shrinkWrap: true,
                      children: [
                        if (filtered.isNotEmpty) ...[
                          Text(
                            normalizedQuery.isEmpty
                                ? 'SIK KULLANILANLAR'
                                : 'EŞLEŞEN İŞLEVLER',
                            style: TextStyle(
                              fontFamily: AppTextStyles.fontFamily,
                              fontSize: 11,
                              fontWeight: FontWeight.w700,
                              letterSpacing: 0.8,
                              color: palette.textMuted,
                            ),
                          ),
                          AppSpacing.vSm,
                          for (var i = 0; i < filtered.length; i++) ...[
                            if (i > 0) const SizedBox(height: 6),
                            _buildCommandTile(palette, filtered[i]),
                          ],
                        ],
                        if (filteredBarajlar.isNotEmpty) ...[
                          if (filtered.isNotEmpty) AppSpacing.vMd,
                          Text(
                            'BARAJLAR',
                            style: TextStyle(
                              fontFamily: AppTextStyles.fontFamily,
                              fontSize: 11,
                              fontWeight: FontWeight.w700,
                              letterSpacing: 0.8,
                              color: palette.textMuted,
                            ),
                          ),
                          AppSpacing.vSm,
                          for (var i = 0; i < filteredBarajlar.length; i++) ...[
                            if (i > 0) const SizedBox(height: 6),
                            _buildBarajTile(palette, filteredBarajlar[i]),
                          ],
                        ],
                        if (_isSearchingAthletes ||
                            _athleteResults.isNotEmpty) ...[
                          if (filtered.isNotEmpty ||
                              filteredBarajlar.isNotEmpty)
                            AppSpacing.vMd,
                          Row(
                            children: [
                              Text(
                                'SPORCULAR',
                                style: TextStyle(
                                  fontFamily: AppTextStyles.fontFamily,
                                  fontSize: 11,
                                  fontWeight: FontWeight.w700,
                                  letterSpacing: 0.8,
                                  color: palette.textMuted,
                                ),
                              ),
                              if (_isSearchingAthletes) ...[
                                const SizedBox(width: 8),
                                SizedBox(
                                  width: 12,
                                  height: 12,
                                  child: CircularProgressIndicator(
                                    strokeWidth: 1.8,
                                    color: palette.primary,
                                  ),
                                ),
                              ],
                            ],
                          ),
                          AppSpacing.vSm,
                          for (var i = 0; i < _athleteResults.length; i++) ...[
                            if (i > 0) const SizedBox(height: 6),
                            _buildAthleteTile(palette, _athleteResults[i]),
                          ],
                        ],
                      ],
                    ),
                  ),
          ),
        ],
      ),
    );
  }

  Widget _buildCommandTile(AppColorPalette palette, AppCommandItem item) {
    return SoftGlassPanel(
      level: 2,
      borderRadius: AppRadius.medium,
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.s12,
        vertical: 10,
      ),
      onTap: () {
        HapticFeedback.selectionClick();
        item.onTap();
      },
      child: Row(
        children: [
          Container(
            width: 34,
            height: 34,
            decoration: BoxDecoration(
              color: palette.primary.withValues(alpha: 0.12),
              borderRadius: AppRadius.small,
            ),
            child: Icon(
              item.icon,
              size: 18,
              color: palette.primary,
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  item.title,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontFamily: AppTextStyles.displayFontFamily,
                    fontSize: 14,
                    fontWeight: FontWeight.w700,
                    color: palette.textPrimary,
                  ),
                ),
                const SizedBox(height: 1),
                Text(
                  item.subtitle,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 12,
                    color: palette.textSecondary,
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(width: 6),
          Icon(
            Icons.chevron_right_rounded,
            size: 18,
            color: palette.textMuted,
          ),
        ],
      ),
    );
  }

  Widget _buildBarajTile(AppColorPalette palette, BarajEventOption baraj) {
    final subtitleParts = <String>[
      if (baraj.dateText.trim().isNotEmpty) baraj.dateText.trim(),
      if (baraj.city.trim().isNotEmpty) baraj.city.trim(),
    ];
    final subtitle = subtitleParts.isNotEmpty
        ? subtitleParts.join(' · ')
        : 'Resmi Baraj';

    return SoftGlassPanel(
      level: 2,
      borderRadius: AppRadius.medium,
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.s12,
        vertical: 10,
      ),
      onTap: () {
        HapticFeedback.selectionClick();
        _pushPage(
          BarajlarScreen(
            repository: _repo,
            initialBarajName: baraj.barajAdi,
            initialEventId: baraj.eventId,
          ),
        );
      },
      child: Row(
        children: [
          Container(
            width: 34,
            height: 34,
            decoration: BoxDecoration(
              color: palette.statusSuccess.withValues(alpha: 0.14),
              borderRadius: AppRadius.small,
            ),
            child: Icon(
              Icons.timer_outlined,
              size: 18,
              color: palette.statusSuccess,
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  baraj.title,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontFamily: AppTextStyles.displayFontFamily,
                    fontSize: 14,
                    fontWeight: FontWeight.w700,
                    color: palette.textPrimary,
                  ),
                ),
                const SizedBox(height: 1),
                Text(
                  subtitle,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 12,
                    color: palette.textSecondary,
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(width: 6),
          Icon(
            Icons.chevron_right_rounded,
            size: 18,
            color: palette.textMuted,
          ),
        ],
      ),
    );
  }

  Widget _buildAthleteTile(AppColorPalette palette, AthleteSearchItem athlete) {
    final displayName = FavoriteAthletesService.instance.resolveDisplayName(
      athlete.id,
      athlete.name,
    );
    final clubText = StringUtils.toTitleCase(athlete.clubName);
    final subtitle = athlete.birthYear != null
        ? '${athlete.birthYear} · $clubText'
        : clubText;

    return SoftGlassPanel(
      level: 2,
      borderRadius: AppRadius.medium,
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.s12,
        vertical: 10,
      ),
      onTap: () {
        HapticFeedback.selectionClick();
        _pushPage(
          AthleteProfileScreen(
            athleteId: athlete.id,
            athleteName: displayName,
            repository: _repo,
          ),
        );
      },
      child: Row(
        children: [
          Container(
            width: 34,
            height: 34,
            decoration: BoxDecoration(
              color: palette.accent.withValues(alpha: 0.14),
              borderRadius: AppRadius.small,
            ),
            child: Icon(
              Icons.person_outline_rounded,
              size: 18,
              color: palette.accent,
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  displayName,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontFamily: AppTextStyles.displayFontFamily,
                    fontSize: 14,
                    fontWeight: FontWeight.w700,
                    color: palette.textPrimary,
                  ),
                ),
                const SizedBox(height: 1),
                Text(
                  subtitle,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 12,
                    color: palette.textSecondary,
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(width: 6),
          Icon(
            Icons.chevron_right_rounded,
            size: 18,
            color: palette.textMuted,
          ),
        ],
      ),
    );
  }
}
