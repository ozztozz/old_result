import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../../core/components/ambient_canvas.dart';
import '../../core/components/app_bottom_sheet.dart';
import '../../core/components/app_skeleton.dart';
import '../../core/components/empty_state_widget.dart';
import '../../core/components/section_header.dart';
import '../../core/components/soft_glass_panel.dart';
import '../../core/services/favorite_athletes_service.dart';
import '../../core/services/live_sse_service.dart';
import '../../core/services/selected_athlete_service.dart';
import '../../core/services/selected_club_service.dart';
import '../../core/theme/tokens/tokens.dart';
import '../../core/utils/baraj_matcher.dart';
import '../../core/utils/race_result_sorter.dart';
import '../../core/utils/responsive.dart';
import '../../core/utils/string_utils.dart';
import '../../data/models/baraj_rule.dart';
import '../../data/models/live_meet.dart';
import '../../data/models/race_result.dart';
import '../../data/repositories/swim_repository.dart';
import '../../shared/widgets/live_result_row.dart';
import '../../shared/widgets/modern_filter_chips.dart';
import '../../shared/widgets/status_badge.dart';
import '../athletes/athlete_profile_screen.dart';

const double _raceActionButtonOffset = (24 * 1.2 - 40) / 2;

/// TYF Yüzme Sonuçları — Canlı Yarış Sonuçları Ekranı (v2.0)
/// Apple Esintili Spor Gösterge Paneli
/// Kulüp seçili olduğunda en başta kulüp sporcularının özet kartı (Pinned Section) gösterilir.
class LiveRaceResultsScreen extends StatefulWidget {
  final LiveMeetSummary live;
  final LiveEventProgramItem event;
  final SwimRepository repository;
  final bool asSheet;
  final ScrollController? sheetScrollController;
  final String? selectedBarajName;
  final List<BarajRule> selectedBarajRules;

  const LiveRaceResultsScreen({
    super.key,
    required this.live,
    required this.event,
    required this.repository,
    this.asSheet = false,
    this.sheetScrollController,
    this.selectedBarajName,
    this.selectedBarajRules = const [],
  });

  static Future<void> showSheet(
    BuildContext context, {
    required LiveMeetSummary live,
    required LiveEventProgramItem event,
    required SwimRepository repository,
    String? selectedBarajName,
    List<BarajRule> selectedBarajRules = const [],
  }) {
    FocusManager.instance.primaryFocus?.unfocus();
    return AppBottomSheet.show<void>(
      context,
      builder: (ctx) => DraggableScrollableSheet(
        initialChildSize: 0.82,
        minChildSize: 0.38,
        maxChildSize: 0.85,
        expand: false,
        builder: (sheetCtx, scrollController) => AppBottomSheet(
          scrollable: false,
          child: LiveRaceResultsScreen(
            live: live,
            event: event,
            repository: repository,
            asSheet: true,
            sheetScrollController: scrollController,
            selectedBarajName: selectedBarajName,
            selectedBarajRules: selectedBarajRules,
          ),
        ),
      ),
    );
  }

  @override
  State<LiveRaceResultsScreen> createState() => _LiveRaceResultsScreenState();
}

class _LiveRaceResultsScreenState extends State<LiveRaceResultsScreen> {
  bool _isLoading = true;
  String? _errorMessage;
  bool _isAutoRefresh = false;
  Timer? _refreshTimer;
  LiveSseClient? _sseClient;
  StreamSubscription<LiveSseEvent>? _sseSub;

  List<RaceResult> _allResults = [];
  List<RaceResult> _filteredResults = [];
  List<({String? title, List<RaceResult> results})> _groupedResults = const [];
  final Map<int, int> _overallRankById = {};

  String _selectedStatus = 'all'; // 'all', 'finished', 'pending'
  String _searchQuery = '';
  bool _groupByAge = false;
  int _detailTabIndex = 0; // 0: Seriler, 1: İstatistik
  final Set<String> _collapsedGroupKeys = {};
  final TextEditingController _searchController = TextEditingController();
  late final FocusNode _searchFocusNode;
  bool _isSearchFocused = false;

  @override
  void initState() {
    super.initState();
    _searchFocusNode = FocusNode()..addListener(_handleSearchFocusChange);
    SelectedClubService.instance.addListener(_onClubChanged);
    SelectedAthleteService.instance.addListener(_onClubChanged);
    FavoriteAthletesService.instance.addListener(_onClubChanged);
    _loadResults();
    if (widget.live.id > 0) {
      _sseClient = LiveSseClient(meetId: widget.live.id);
      _sseSub = _sseClient!.stream.listen((ev) {
        if ((ev.event == 'result_update' || ev.event == 'baraj_update') &&
            mounted) {
          final rawVer = ev.data['version'];
          final sseVersion =
              rawVer is int ? rawVer : int.tryParse(rawVer?.toString() ?? '');
          _loadResults(silent: true, cacheVersion: sseVersion);
        }
      });
      _sseClient!.connect();
    }
  }

  @override
  void dispose() {
    _searchFocusNode.removeListener(_handleSearchFocusChange);
    _searchFocusNode.dispose();
    SelectedClubService.instance.removeListener(_onClubChanged);
    SelectedAthleteService.instance.removeListener(_onClubChanged);
    FavoriteAthletesService.instance.removeListener(_onClubChanged);
    _refreshTimer?.cancel();
    _sseSub?.cancel();
    _sseClient?.dispose();
    _searchController.dispose();
    super.dispose();
  }

  void _handleSearchFocusChange() {
    if (mounted && _isSearchFocused != _searchFocusNode.hasFocus) {
      setState(() => _isSearchFocused = _searchFocusNode.hasFocus);
    }
  }

  void _onClubChanged() {
    if (mounted) setState(() {});
  }

  void _toggleAutoRefresh(bool enable) {
    HapticFeedback.lightImpact();
    setState(() => _isAutoRefresh = enable);
    _refreshTimer?.cancel();
    if (enable) {
      _refreshTimer = Timer.periodic(const Duration(seconds: 15), (_) {
        _loadResults(silent: true);
      });
    }
  }

  Future<void> _loadResults({bool silent = false, int? cacheVersion}) async {
    if (!silent) {
      setState(() {
        _isLoading = true;
        _errorMessage = null;
      });
    }

    try {
      final List<RaceResult> list;
      if (widget.live.id > 0) {
        final feed = await widget.repository.getLiveFeedResponse(
          widget.live.id,
          eventNo: widget.event.eventNo,
          cacheVersion: cacheVersion,
        );
        final targetRound = widget.event.round?.trim();
        list = List<RaceResult>.from(
          targetRound != null && targetRound.isNotEmpty
              ? feed.results.where((r) => (r.round ?? '').trim() == targetRound)
              : feed.results,
        );
      } else if (widget.live.meetId != null) {
        final collected = <RaceResult>[];
        for (var page = 1; page <= 5; page++) {
          final batch = await widget.repository.getMeetResults(
            widget.live.meetId!,
            eventNo: widget.event.eventNo,
            page: page,
          );
          collected.addAll(batch);
          if (batch.length < 50) break;
        }
        list = collected;
      } else {
        list = [];
      }
      RaceResultSorter.sort(list);
      final rankMap = <int, int>{};
      for (var i = 0; i < list.length; i++) {
        rankMap[list[i].id] = i + 1;
      }

      if (mounted) {
        setState(() {
          _allResults = list;
          _overallRankById
            ..clear()
            ..addAll(rankMap);
          _errorMessage = null;
          _isLoading = false;
        });
        _applyFilter();
      }
    } catch (_) {
      if (mounted && !silent) {
        setState(() {
          _errorMessage = 'Yarış sonuçları yüklenirken bir sorun oluştu.';
          _isLoading = false;
        });
      }
    }
  }

  bool _hasValidRaceTime(RaceResult r) => LiveResultRow.hasValidRaceTime(r);

  BarajMatchResult? _evaluateBaraj(RaceResult result) {
    if (widget.selectedBarajRules.isEmpty) return null;
    return BarajMatcher.evaluate(
      result,
      widget.selectedBarajRules,
      fallbackDistance: widget.event.distance,
      fallbackStroke: widget.event.stroke.isNotEmpty
          ? widget.event.stroke
          : widget.event.strokeLabel,
      fallbackGender: widget.event.gender,
    );
  }

  void _applyFilter() {
    var filtered = List<RaceResult>.from(_allResults);

    // Durum filtresi
    if (_selectedStatus == 'finished') {
      filtered = filtered.where((r) {
        final rawStatus = r.resultStatus.trim().toUpperCase();
        final isWait = rawStatus == 'WAITING';
        final isDq = rawStatus == 'DQ' ||
            rawStatus == 'DSQ' ||
            rawStatus == 'DNS' ||
            rawStatus == 'DNF' ||
            r.rank.toUpperCase().startsWith('DQ') ||
            r.rank.toUpperCase().startsWith('DSQ');
        return !isWait && !isDq && _hasValidRaceTime(r);
      }).toList();
    } else if (_selectedStatus == 'pending') {
      filtered = filtered.where((r) {
        final isWait = r.resultStatus.trim().toUpperCase() == 'WAITING';
        return isWait || !_hasValidRaceTime(r);
      }).toList();
    }

    // Arama filtresi
    if (_searchQuery.trim().isNotEmpty) {
      final q = _searchQuery.toLowerCase();
      filtered = filtered.where((r) {
        return r.athleteName.toLowerCase().contains(q) ||
            r.clubName.toLowerCase().contains(q);
      }).toList();
    }

    final grouped = _groupByAge
        ? RaceResultSorter.groupByAge(filtered)
        : RaceResultSorter.splitMultipleRankings(filtered);

    setState(() {
      _filteredResults = filtered;
      _groupedResults = grouped;
    });
  }

  /// Seçili kulübe ait sporcuların bu yarıştaki sonuçları
  List<RaceResult> get _myClubResults {
    if (!SelectedClubService.instance.hasSelectedClub) return [];
    return _allResults.where((r) {
      return SelectedClubService.instance.matches(r.clubName, r.clubId);
    }).toList();
  }

  /// Seçili sporcunun bu yarıştaki sonucu (varsa)
  List<RaceResult> get _myAthleteResults {
    final athleteService = SelectedAthleteService.instance;
    if (!athleteService.hasSelectedAthlete) return [];
    final targetId = athleteService.athleteId;
    final targetName = athleteService.athleteName?.trim().toLowerCase() ?? '';
    if (targetId != null && targetId > 0) {
      final byId = _allResults.where((r) => r.athleteId == targetId).toList();
      if (byId.isNotEmpty) return byId;
    }
    if (targetName.isNotEmpty) {
      return _allResults
          .where((r) => r.athleteName.trim().toLowerCase() == targetName)
          .toList();
    }
    return [];
  }

  /// Favori sporcuların (seçili sporcu/kulüp listesinde olmayanların) bu yarıştaki sonuçları
  List<RaceResult> get _myFavoriteResults {
    final favService = FavoriteAthletesService.instance;
    if (favService.isEmpty) return [];
    final alreadyPinnedIds = <int>{
      for (final r in _myAthleteResults) r.id,
      for (final r in _myClubResults) r.id,
    };
    return _allResults.where((r) {
      if (alreadyPinnedIds.contains(r.id)) return false;
      return r.athleteId > 0 && favService.isFavorite(r.athleteId);
    }).toList();
  }

  /// Sporcunun genel yarış sıralamasındaki kesin sırası
  int? _getOverallRank(RaceResult result) {
    final parsed = int.tryParse(result.rank.replaceAll('.', '').trim());
    if (parsed != null && parsed > 0) return parsed;
    return _overallRankById[result.id];
  }

  void _openAthleteProfile(RaceResult result) {
    if (result.athleteId > 0) {
      Navigator.push(
        context,
        MaterialPageRoute(
          builder: (_) => AthleteProfileScreen(
            athleteId: result.athleteId,
            athleteName: result.athleteName,
            repository: widget.repository,
          ),
        ),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;
    final title = widget.event.name.isNotEmpty
        ? widget.event.name
        : '${widget.event.distance ?? ''} ${widget.event.strokeLabel}'.trim();

    final myClubResults = _myClubResults;
    final hasClubAthletes = myClubResults.isNotEmpty;
    final myAthleteResults = _myAthleteResults;
    final hasSelectedAthlete = myAthleteResults.isNotEmpty;
    final myFavoriteResults = _myFavoriteResults;
    final hasFavoriteAthletes = myFavoriteResults.isNotEmpty;
    final hasPinnedSection =
        hasSelectedAthlete || hasClubAthletes || hasFavoriteAthletes;

    final statusChips = <FilterChipItem>[
      const FilterChipItem(label: 'Tümü'),
      const FilterChipItem(label: 'Sonuçlananlar'),
      const FilterChipItem(label: 'Beklenenler'),
    ];
    final selectedChipLabel = switch (_selectedStatus) {
      'finished' => 'Sonuçlananlar',
      'pending' => 'Beklenenler',
      _ => 'Tümü',
    };

    final itemBuilders = <WidgetBuilder>[
      if (!widget.asSheet)
        (_) => Padding(
              padding: const EdgeInsets.only(bottom: AppSpacing.md),
              child: _buildRaceSummaryHero(palette, title),
            ),
      (_) => Padding(
            padding: const EdgeInsets.only(bottom: AppSpacing.md),
            child: _buildDetailTabPills(palette),
          ),
    ];

    if (_detailTabIndex == 1) {
      itemBuilders.add((_) => _buildRaceStatsSection(palette));
    } else {
      itemBuilders.add((_) => Padding(
            padding: const EdgeInsets.only(bottom: AppSpacing.s12),
            child: _buildSearchField(palette),
          ));
      itemBuilders.add((_) => Padding(
            padding: const EdgeInsets.only(bottom: AppSpacing.lg),
            child: Row(
              children: [
                Expanded(
                  child: ModernFilterChipBar(
                    chips: statusChips,
                    selectedChip: selectedChipLabel,
                    onSelected: (label) {
                      HapticFeedback.selectionClick();
                      setState(() {
                        _selectedStatus = switch (label) {
                          'Sonuçlananlar' => 'finished',
                          'Beklenenler' => 'pending',
                          _ => 'all',
                        };
                      });
                      _applyFilter();
                    },
                  ),
                ),
                const SizedBox(width: AppSpacing.xs),
                Tooltip(
                  message: _groupByAge
                      ? 'Genel sıralamaya dön'
                      : 'Yaşa göre grupla ve sırala',
                  child: ModernFilterChip(
                    label: 'Yaş Sıralaması',
                    icon: Icons.layers_outlined,
                    isSelected: _groupByAge,
                    onTap: () {
                      HapticFeedback.selectionClick();
                      setState(() {
                        _groupByAge = !_groupByAge;
                        _collapsedGroupKeys.clear();
                      });
                      _applyFilter();
                    },
                  ),
                ),
              ],
            ),
          ));

      if (!_isLoading && hasSelectedAthlete) {
        itemBuilders.add((ctx) => Padding(
              padding: const EdgeInsets.only(bottom: AppSpacing.lg),
              child: _buildAthletePinnedSection(ctx, myAthleteResults),
            ));
      }
      if (!_isLoading && hasClubAthletes) {
        itemBuilders.add((ctx) => Padding(
              padding: const EdgeInsets.only(bottom: AppSpacing.lg),
              child: _buildClubPinnedSection(ctx, myClubResults),
            ));
      }
      if (!_isLoading && hasFavoriteAthletes) {
        itemBuilders.add((ctx) => Padding(
              padding: const EdgeInsets.only(bottom: AppSpacing.lg),
              child: _buildFavoritesPinnedSection(ctx, myFavoriteResults),
            ));
      }

      itemBuilders.add((_) => Padding(
            padding: const EdgeInsets.only(bottom: AppSpacing.s12),
            child: SectionHeader(
              title: hasPinnedSection
                  ? 'Tüm Yarış Sıralaması'
                  : 'Yarış Sıralaması',
              trailingText: '${_filteredResults.length} Sporcu',
            ),
          ));

      if (_isLoading) {
        itemBuilders.add((_) => _buildLoadingSkeleton());
      } else if (_filteredResults.isEmpty) {
        itemBuilders.add((_) => const SoftGlassPanel(
              level: 2,
              borderRadius: AppRadius.cardRadius,
              padding: AppSpacing.paddingAllLg,
              child: EmptyStateWidget(
                title: 'Sonuç bulunamadı',
                message: 'Kriterlere uygun yarış sonucu bulunamadı.',
                icon: Icons.person_search_outlined,
                compact: true,
              ),
            ));
      } else {
        _appendGroupedResultBuilders(itemBuilders, palette);
      }
    }

    final resultsListView = ListView.builder(
      controller: widget.sheetScrollController,
      keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
      padding: EdgeInsets.fromLTRB(
        widget.asSheet ? 0 : AppSpacing.s20,
        AppSpacing.sm,
        widget.asSheet ? 0 : AppSpacing.s20,
        widget.asSheet
            ? (AppSpacing.lg + MediaQuery.viewPaddingOf(context).bottom)
            : (64 +
                AppSpacing.md +
                MediaQuery.paddingOf(context).bottom +
                AppSpacing.lg),
      ),
      itemCount: itemBuilders.length,
      itemBuilder: (ctx, index) => itemBuilders[index](ctx),
    );

    final bodyContent = Expanded(
      child: _errorMessage != null && _allResults.isEmpty
          ? Center(
              child: EmptyStateWidget(
                title: 'Bağlantı Hatası',
                message: _errorMessage!,
                icon: Icons.cloud_off_outlined,
                actionText: 'Tekrar Dene',
                onAction: () => _loadResults(),
              ),
            )
          : (widget.asSheet
              ? resultsListView
              : RefreshIndicator(
                  color: palette.primary,
                  onRefresh: () => _loadResults(),
                  child: resultsListView,
                )),
    );

    if (widget.asSheet) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _buildSheetHeader(context, palette, title),
          bodyContent,
        ],
      );
    }

    return AmbientBackground(
      artStyle: AmbientArtStyle.none,
      child: Scaffold(
        backgroundColor: Colors.transparent,
        body: ResponsiveCenter(
          maxWidth: 1040,
          child: SafeArea(
          bottom: false,
          child: Column(
            children: [
              _buildHeader(context, palette, title),
              bodyContent,
            ],
          ),
        ),
        ),
      ),
    );
  }

  Widget _buildSheetHeader(
    BuildContext context,
    AppColorPalette palette,
    String title,
  ) {
    final subtitleParts = <String>[
      if (widget.event.genderLabel.isNotEmpty) widget.event.genderLabel,
      if ((widget.event.ageGroup ?? '').trim().isNotEmpty)
        widget.event.ageGroup!.trim(),
      if (widget.event.day != null && widget.event.day! > 0)
        '${widget.event.day}. Gün',
      if ((widget.event.estimatedTime ?? '').trim().isNotEmpty)
        widget.event.estimatedTime!.trim(),
    ];
    final distance = widget.event.distance;
    final hasDistance = distance != null && distance > 0;
    final sheetTitle = (hasDistance && widget.event.strokeLabel.isNotEmpty)
        ? StringUtils.toTitleCase(widget.event.strokeLabel)
        : StringUtils.toTitleCase(title);
    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.sm),
      child: Row(
        children: [
          if (hasDistance) ...[
            Container(
              width: 36,
              height: 36,
              padding: const EdgeInsets.all(2),
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                gradient: LinearGradient(
                  begin: Alignment.topLeft,
                  end: Alignment.bottomRight,
                  colors: [
                    palette.accent.withValues(alpha: 0.2),
                    palette.infoCyan.withValues(alpha: 0.1),
                  ],
                ),
                border: Border.all(
                  color: palette.accent.withValues(alpha: 0.38),
                  width: 1.2,
                ),
              ),
              child: Container(
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: palette.surface.withValues(alpha: 0.65),
                ),
                padding: const EdgeInsets.all(2),
                child: Center(
                  child: FittedBox(
                    fit: BoxFit.scaleDown,
                    child: Text(
                      '$distance',
                      maxLines: 1,
                      softWrap: false,
                      style: TextStyle(
                        fontFamily: AppTextStyles.displayFontFamily,
                        fontSize: 12,
                        fontWeight: FontWeight.w800,
                        letterSpacing: -0.3,
                        color: palette.accent,
                        fontFeatures: const [FontFeature.tabularFigures()],
                      ),
                    ),
                  ),
                ),
              ),
            ),
            const SizedBox(width: 10),
          ],
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  sheetTitle,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontFamily: AppTextStyles.displayFontFamily,
                    fontSize: 17,
                    fontWeight: FontWeight.w700,
                    color: palette.textPrimary,
                  ),
                ),
                if (subtitleParts.isNotEmpty) ...[
                  const SizedBox(height: 2),
                  Text(
                    subtitleParts.join(' · '),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 12,
                      color: palette.textSecondary,
                    ),
                  ),
                ],
              ],
            ),
          ),
          AppSpacing.hSm,
          Tooltip(
            message: _isAutoRefresh
                ? 'Otomatik Yenileme Açık'
                : 'Otomatik Yenileme Kapalı',
            child: GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTap: () => _toggleAutoRefresh(!_isAutoRefresh),
              child: SizedBox(
                width: 44,
                height: 44,
                child: Center(
                  child: Container(
                    width: 34,
                    height: 34,
                    decoration: BoxDecoration(
                      color: _isAutoRefresh
                          ? palette.accent.withValues(alpha: 0.14)
                          : palette.surfaceSecondary,
                      shape: BoxShape.circle,
                    ),
                    child: Icon(
                      Icons.autorenew_rounded,
                      size: 17,
                      color: _isAutoRefresh
                          ? palette.accent
                          : palette.textSecondary,
                    ),
                  ),
                ),
              ),
            ),
          ),
          Tooltip(
            message: 'Kapat',
            child: GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTap: () => Navigator.maybePop(context),
              child: SizedBox(
                width: 44,
                height: 44,
                child: Center(
                  child: Container(
                    width: 34,
                    height: 34,
                    decoration: BoxDecoration(
                      color: palette.surfaceSecondary,
                      shape: BoxShape.circle,
                    ),
                    child: Icon(
                      Icons.close_rounded,
                      size: 18,
                      color: palette.textSecondary,
                    ),
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildDetailTabPills(AppColorPalette palette) {
    const tabs = [(0, 'Seriler'), (1, 'İstatistik')];
    return Row(
      children: [
        for (final tab in tabs)
          Expanded(
            child: Padding(
              padding: EdgeInsets.only(right: tab.$1 == 0 ? 8 : 0),
              child: GestureDetector(
                behavior: HitTestBehavior.opaque,
                onTap: () {
                  if (_detailTabIndex != tab.$1) {
                    HapticFeedback.selectionClick();
                    setState(() => _detailTabIndex = tab.$1);
                  }
                },
                child: AnimatedContainer(
                  duration: const Duration(milliseconds: 180),
                  padding: const EdgeInsets.symmetric(vertical: 10),
                  decoration: BoxDecoration(
                    color: _detailTabIndex == tab.$1
                        ? palette.accent
                        : palette.surface,
                    borderRadius: AppRadius.buttonRadius,
                    boxShadow: [
                      BoxShadow(
                        color: (_detailTabIndex == tab.$1
                                ? palette.accent
                                : palette.textPrimary)
                            .withValues(
                          alpha: _detailTabIndex == tab.$1 ? 0.24 : 0.04,
                        ),
                        blurRadius: _detailTabIndex == tab.$1 ? 10 : 8,
                        offset: const Offset(0, 3),
                      ),
                    ],
                  ),
                  child: Center(
                    child: FittedBox(
                      fit: BoxFit.scaleDown,
                      child: Text(
                        tab.$2,
                        maxLines: 1,
                        style: TextStyle(
                          fontFamily: AppTextStyles.fontFamily,
                          fontSize: 13,
                          fontWeight: FontWeight.w700,
                          color: _detailTabIndex == tab.$1
                              ? Theme.of(context).colorScheme.onPrimary
                              : palette.textSecondary,
                        ),
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ),
      ],
    );
  }

  Widget _buildRaceStatsSection(AppColorPalette palette) {
    if (_isLoading) return _buildLoadingSkeleton();
    if (_allResults.isEmpty) {
      return const SoftGlassPanel(
        level: 2,
        borderRadius: AppRadius.cardRadius,
        padding: AppSpacing.paddingAllLg,
        child: EmptyStateWidget(
          title: 'İstatistik verisi yok',
          message: 'Bu yarış için henüz sporcu veya seri verisi bulunmuyor.',
          icon: Icons.bar_chart_rounded,
        ),
      );
    }

    int finished = 0;
    int pending = 0;
    int passedStandard = 0;
    final clubCounts = <String, int>{};

    for (final r in _allResults) {
      final isDone = r.resultStatus != 'WAITING' &&
          ((r.time != null && r.time!.trim().isNotEmpty) ||
              r.resultStatus == 'DQ' ||
              r.resultStatus == 'DNS' ||
              r.resultStatus == 'DNF');
      if (isDone) {
        finished++;
      } else {
        pending++;
      }
      if (_evaluateBaraj(r)?.passed == true) {
        passedStandard++;
      }
      final club = r.clubName.trim().isNotEmpty
          ? StringUtils.toTitleCase(r.clubName)
          : 'Ferdi Sporcu';
      clubCounts[club] = (clubCounts[club] ?? 0) + 1;
    }

    final total = _allResults.length;
    final topClubs = clubCounts.entries.toList()
      ..sort((a, b) => b.value.compareTo(a.value));

    Widget buildDualStatRow({
      required String title,
      required String leftLabel,
      required int leftVal,
      required String rightLabel,
      required int rightVal,
      required Color leftColor,
      required Color rightColor,
    }) {
      final sum = leftVal + rightVal;
      final leftRatio = sum > 0 ? (leftVal / sum).clamp(0.0, 1.0) : 0.5;
      final rightRatio = sum > 0 ? (rightVal / sum).clamp(0.0, 1.0) : 0.5;
      return Padding(
        padding: const EdgeInsets.symmetric(vertical: 10),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Text(
                  '$leftVal',
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 15,
                    fontWeight: FontWeight.w700,
                    color: leftColor,
                    fontFeatures: const [FontFeature.tabularFigures()],
                  ),
                ),
                Expanded(
                  child: Text(
                    title,
                    textAlign: TextAlign.center,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 12.5,
                      fontWeight: FontWeight.w600,
                      color: palette.textPrimary,
                    ),
                  ),
                ),
                Text(
                  '$rightVal',
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 15,
                    fontWeight: FontWeight.w700,
                    color: rightColor,
                    fontFeatures: const [FontFeature.tabularFigures()],
                  ),
                ),
              ],
            ),
            const SizedBox(height: 3),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Text(
                  leftLabel,
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 11,
                    color: palette.textSecondary,
                  ),
                ),
                Text(
                  rightLabel,
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 11,
                    color: palette.textSecondary,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 6),
            Row(
              children: [
                Expanded(
                  child: Container(
                    height: 6,
                    decoration: BoxDecoration(
                      color: palette.progressTrack,
                      borderRadius: const BorderRadius.horizontal(
                        left: AppRadius.rXs,
                      ),
                    ),
                    child: Align(
                      alignment: Alignment.centerRight,
                      child: FractionallySizedBox(
                        widthFactor: leftRatio,
                        child: Container(
                          decoration: BoxDecoration(
                            color: leftColor,
                            borderRadius: const BorderRadius.horizontal(
                              left: AppRadius.rXs,
                            ),
                          ),
                        ),
                      ),
                    ),
                  ),
                ),
                AppSpacing.hXs,
                Expanded(
                  child: Container(
                    height: 6,
                    decoration: BoxDecoration(
                      color: palette.progressTrack,
                      borderRadius: const BorderRadius.horizontal(
                        right: AppRadius.rXs,
                      ),
                    ),
                    child: Align(
                      alignment: Alignment.centerLeft,
                      child: FractionallySizedBox(
                        widthFactor: rightRatio,
                        child: Container(
                          decoration: BoxDecoration(
                            color: rightColor,
                            borderRadius: const BorderRadius.horizontal(
                              right: AppRadius.rXs,
                            ),
                          ),
                        ),
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ],
        ),
      );
    }

    return SoftGlassPanel(
      level: 2,
      borderRadius: AppRadius.cardRadius,
      padding: AppSpacing.paddingAllMd,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          buildDualStatRow(
            title: 'Yarış İlerlemesi',
            leftLabel: 'Tamamlanan',
            leftVal: finished,
            rightLabel: 'Beklenen',
            rightVal: pending,
            leftColor: palette.statusSuccess,
            rightColor: palette.statusWarning,
          ),
          if (widget.selectedBarajRules.isNotEmpty) ...[
            Divider(height: 1, color: palette.divider),
            buildDualStatRow(
              title: widget.selectedBarajName != null &&
                      widget.selectedBarajName!.trim().isNotEmpty
                  ? 'Baraj (${widget.selectedBarajName!.trim()})'
                  : 'Baraj Durumu',
              leftLabel: 'Barajı Geçen',
              leftVal: passedStandard,
              rightLabel: 'Diğer',
              rightVal: (total - passedStandard).clamp(0, total),
              leftColor: palette.accent,
              rightColor: palette.textSecondary,
            ),
          ],
          if (topClubs.isNotEmpty) ...[
            Divider(height: 1, color: palette.divider),
            AppSpacing.v12,
            Text(
              'Katılım Sağlayan Kulüpler',
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 13,
                fontWeight: FontWeight.w700,
                color: palette.textPrimary,
              ),
            ),
            AppSpacing.vSm,
            for (final entry in topClubs.take(5))
              Padding(
                padding: const EdgeInsets.only(bottom: AppSpacing.sm),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Row(
                      children: [
                        Expanded(
                          child: Text(
                            entry.key,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              fontFamily: AppTextStyles.fontFamily,
                              fontSize: 12,
                              fontWeight: FontWeight.w500,
                              color: palette.textPrimary,
                            ),
                          ),
                        ),
                        AppSpacing.hSm,
                        Text(
                          '${entry.value} sporcu',
                          style: TextStyle(
                            fontFamily: AppTextStyles.fontFamily,
                            fontSize: 11.5,
                            fontWeight: FontWeight.w700,
                            color: palette.accent,
                            fontFeatures: const [FontFeature.tabularFigures()],
                          ),
                        ),
                      ],
                    ),
                    AppSpacing.vXs,
                    ClipRRect(
                      borderRadius: const BorderRadius.all(AppRadius.rXs),
                      child: LinearProgressIndicator(
                        value: (entry.value / total).clamp(0.0, 1.0),
                        minHeight: 5,
                        backgroundColor: palette.progressTrack,
                        valueColor:
                            AlwaysStoppedAnimation<Color>(palette.accent),
                      ),
                    ),
                  ],
                ),
              ),
          ],
        ],
      ),
    );
  }

  Widget _buildHeader(
    BuildContext context,
    AppColorPalette palette,
    String title,
  ) {
    final raceCount = widget.live.resultListProgress.total > 0
        ? widget.live.resultListProgress.total
        : widget.live.startListProgress.total;
    final cityText = widget.live.city.trim();
    final meetLabel = cityText.isNotEmpty
        ? (raceCount > 0 ? '$cityText • $raceCount yarış' : cityText)
        : (raceCount > 0
            ? '$raceCount yarış'
            : StringUtils.toTitleCase(widget.live.name));

    return Padding(
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.s20,
        AppSpacing.s12,
        AppSpacing.s20,
        AppSpacing.md,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              const SizedBox(width: 40 + AppSpacing.sm),
              Expanded(
                child: Text(
                  meetLabel,
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 13,
                    fontWeight: FontWeight.w500,
                    letterSpacing: 0.2,
                    color: palette.textSecondary,
                  ),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              const SizedBox(width: 88 + AppSpacing.sm),
            ],
          ),
          AppSpacing.vXs,
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Transform.translate(
                offset: const Offset(0, _raceActionButtonOffset),
                child: GlassCircleButton(
                  icon: Icons.arrow_back_outlined,
                  iconSize: 20,
                  iconColor: palette.textTertiary,
                  tooltip: 'Geri',
                  onTap: () => Navigator.maybePop(context),
                ),
              ),
              AppSpacing.hSm,
              const Spacer(),
              AppSpacing.hSm,
              Transform.translate(
                offset: const Offset(0, _raceActionButtonOffset),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    GlassCircleButton(
                      icon: _isAutoRefresh
                          ? Icons.sync_outlined
                          : Icons.sync_disabled_outlined,
                      iconSize: 20,
                      iconColor: _isAutoRefresh
                          ? palette.accent
                          : palette.textTertiary,
                      tooltip: _isAutoRefresh
                          ? 'Otomatik Yenileme Açık'
                          : 'Otomatik Yenileme Kapalı',
                      onTap: () => _toggleAutoRefresh(!_isAutoRefresh),
                    ),
                    AppSpacing.hSm,
                    GlassCircleButton(
                      icon: Icons.refresh_outlined,
                      iconSize: 20,
                      iconColor: palette.textTertiary,
                      tooltip: 'Yenile',
                      onTap: () => _loadResults(),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildRaceSummaryHero(AppColorPalette palette, String title) {
    final statusLower = widget.event.status.toLowerCase();
    final isCompleted = !widget.event.isPending ||
        statusLower.contains('tamam') ||
        statusLower.contains('sonuc');
    final isTrulyLive = !isCompleted &&
        (statusLower.contains('canl') ||
            statusLower.contains('isleniyor') ||
            statusLower.contains('live'));

    final StatusBadge statusBadge;
    if (isTrulyLive) {
      statusBadge = const StatusBadge.live(label: 'Canlı');
    } else if (isCompleted) {
      statusBadge = StatusBadge(
        label: 'Sonuçlandı',
        variant: StatusBadgeVariant.success,
        textColor: palette.successText,
      );
    } else {
      statusBadge = const StatusBadge.neutral(label: 'Bekleniyor');
    }

    final metaParts = <String>[
      if (widget.event.distance != null && widget.event.distance! > 0)
        '${widget.event.distance}m',
      if (widget.event.strokeLabel.isNotEmpty)
        StringUtils.toTitleCase(widget.event.strokeLabel),
      if (widget.event.gender != null && widget.event.gender!.isNotEmpty)
        StringUtils.toTitleCase(widget.event.gender!),
      if (widget.event.ageGroup != null && widget.event.ageGroup!.isNotEmpty)
        StringUtils.toTitleCase(widget.event.ageGroup!),
    ];

    return SoftGlassPanel(
      level: 1,
      tier: GlassTier.hero,
      ambientGlowBehind: true,
      borderRadius: AppRadius.rounded,
      padding: AppSpacing.cardPadding,
      artStyle: AmbientArtStyle.none,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: double.infinity,
            child: Wrap(
              spacing: AppSpacing.sm,
              runSpacing: AppSpacing.xs,
              alignment: WrapAlignment.spaceBetween,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                statusBadge,
                Text(
                  '${_allResults.length} Sporcu',
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 12.5,
                    fontWeight: FontWeight.w500,
                    color: palette.textSecondary,
                    fontFeatures: const [FontFeature.tabularFigures()],
                  ),
                ),
              ],
            ),
          ),
          AppSpacing.v12,
          Text(
            StringUtils.toTitleCase(title),
            style: TextStyle(
              fontFamily: AppTextStyles.fontFamily,
              fontSize: 17,
              fontWeight: FontWeight.w600,
              letterSpacing: -0.2,
              color: palette.textPrimary,
            ),
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
          ),
          if (metaParts.isNotEmpty) ...[
            AppSpacing.vXs,
            Text(
              metaParts.join(' • '),
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 13,
                color: palette.textSecondary,
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildSearchField(AppColorPalette palette) {
    return Container(
      height: 46,
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.md,
      ),
      decoration: BoxDecoration(
        color: palette.surface,
        borderRadius: AppRadius.inputRadius,
        border: Border.all(
          color: _isSearchFocused
              ? palette.accent.withValues(alpha: 0.45)
              : palette.border.withValues(alpha: 0.6),
          width: 1,
        ),
        boxShadow: [
          BoxShadow(
            color: palette.textPrimary.withValues(alpha: 0.04),
            blurRadius: 12,
            offset: const Offset(0, 3),
          ),
        ],
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.center,
        children: [
          Icon(
            Icons.search_outlined,
            color: palette.textSecondary,
            size: 20,
          ),
          AppSpacing.h12,
          Expanded(
            child: TextField(
              controller: _searchController,
              focusNode: _searchFocusNode,
              textInputAction: TextInputAction.search,
              onChanged: (val) {
                _searchQuery = val;
                _applyFilter();
              },
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 15,
                color: palette.textPrimary,
              ),
              decoration: InputDecoration(
                hintText: 'Sporcu veya kulüp ara...',
                hintStyle: TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 14.5,
                  fontWeight: FontWeight.w400,
                  color: palette.textSecondary.withValues(alpha: 0.85),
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
          if (_searchQuery.isNotEmpty)
            IconButton(
              tooltip: 'Aramayı temizle',
              padding: EdgeInsets.zero,
              constraints: const BoxConstraints(
                minWidth: 40,
                minHeight: 40,
              ),
              visualDensity: VisualDensity.compact,
              onPressed: () {
                _searchController.clear();
                _searchQuery = '';
                _applyFilter();
              },
              icon: Icon(
                Icons.close_outlined,
                size: 18,
                color: palette.textSecondary,
              ),
            ),
        ],
      ),
    );
  }

  void _appendGroupedResultBuilders(
    List<WidgetBuilder> itemBuilders,
    AppColorPalette palette,
  ) {
    final groups = _groupedResults;
    final isMultiGroup = groups.length > 1;

    for (var gIdx = 0; gIdx < groups.length; gIdx++) {
      final group = groups[gIdx];
      final groupKey = '${gIdx}_${group.title}';
      final showGroupHeader =
          group.title != null && (isMultiGroup || _groupByAge);
      final isExpanded =
          !showGroupHeader || !_collapsedGroupKeys.contains(groupKey);

      if (showGroupHeader) {
        final topPad = gIdx > 0 ? AppSpacing.md : 0.0;
        final bottomPad = isExpanded ? AppSpacing.xs : 0.0;
        itemBuilders.add(
          (_) => Padding(
            padding: EdgeInsets.only(top: topPad, bottom: bottomPad),
            child: Material(
              color: Colors.transparent,
              child: InkWell(
                onTap: () {
                  setState(() {
                    if (isExpanded) {
                      _collapsedGroupKeys.add(groupKey);
                    } else {
                      _collapsedGroupKeys.remove(groupKey);
                    }
                  });
                },
                borderRadius: AppRadius.smallRadius,
                child: Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppSpacing.xs,
                    vertical: AppSpacing.xs,
                  ),
                  child: Row(
                    children: [
                      Expanded(
                        child: Text(
                          group.title!,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            fontFamily: AppTextStyles.displayFontFamily,
                            fontSize: 16,
                            fontWeight: FontWeight.w700,
                            letterSpacing: -0.2,
                            color: palette.textPrimary,
                          ),
                        ),
                      ),
                      AppSpacing.hSm,
                      Text(
                        '${group.results.length} Sporcu',
                        style: TextStyle(
                          fontFamily: AppTextStyles.fontFamily,
                          fontSize: 12.5,
                          fontWeight: FontWeight.w500,
                          color: palette.textSecondary,
                          fontFeatures: const [FontFeature.tabularFigures()],
                        ),
                      ),
                      AppSpacing.hXs,
                      Icon(
                        isExpanded
                            ? Icons.keyboard_arrow_up_rounded
                            : Icons.keyboard_arrow_down_rounded,
                        size: 20,
                        color: palette.textSecondary,
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        );
      }

      if (!isExpanded) continue;

      final total = group.results.length;
      for (var index = 0; index < total; index++) {
        final result = group.results[index];
        final isFirst = index == 0;
        final isLast = index == total - 1;
        final rankIdx = _groupByAge
            ? _getOverallRank(result)
            : (isMultiGroup ? (index + 1) : _getOverallRank(result));
        final ageRankIdx = _groupByAge ? (index + 1) : null;

        itemBuilders.add(
          (_) => _buildVirtualizedResultRow(
            palette,
            result,
            rankIndex: rankIdx,
            ageRankIndex: ageRankIdx,
            isFirst: isFirst,
            isLast: isLast,
          ),
        );
      }
    }
  }

  Widget _buildVirtualizedResultRow(
    AppColorPalette palette,
    RaceResult result, {
    required int? rankIndex,
    int? ageRankIndex,
    required bool isFirst,
    required bool isLast,
  }) {
    final isDark = palette.isDark;
    final fillColor = palette.isCrispCardTheme
        ? palette.surface
        : (isDark
            ? Colors.white.withValues(alpha: 0.10)
            : Colors.white.withValues(alpha: 0.20));
    final borderColor = palette.isCrispCardTheme
        ? palette.border
        : Colors.white.withValues(alpha: isDark ? 0.18 : 0.30);
    final side = BorderSide(color: borderColor, width: 1.0);
    final radius = BorderRadius.vertical(
      top: isFirst ? AppRadius.cardRadius.topLeft : Radius.zero,
      bottom: isLast ? AppRadius.cardRadius.bottomLeft : Radius.zero,
    );

    final rowWidget = LiveResultRow(
      result: result,
      rankIndex: rankIndex,
      ageRankIndex: ageRankIndex,
      showDivider: !isLast,
      eventDistance: widget.event.distance,
      barajMatch: _evaluateBaraj(result),
      onTap: () => _openAthleteProfile(result),
    );

    return Container(
      decoration: BoxDecoration(
        color: fillColor,
        borderRadius: radius,
        border: Border(
          left: side,
          right: side,
          top: isFirst ? side : BorderSide.none,
          bottom: isLast ? side : BorderSide.none,
        ),
      ),
      child: (isFirst || isLast)
          ? ClipRRect(borderRadius: radius, child: rowWidget)
          : rowWidget,
    );
  }

  Widget _buildLoadingSkeleton() {
    return const Column(
      children: [
        AppSkeleton.card(height: 64),
        AppSpacing.v12,
        AppSkeleton.card(height: 64),
        AppSpacing.v12,
        AppSkeleton.card(height: 64),
      ],
    );
  }

  /// Seçili Sporcunun Listenin Başında Ayrı ve Vurgulu Gösterildiği Vitrin Paneli
  Widget _buildAthletePinnedSection(
    BuildContext context,
    List<RaceResult> athleteResults,
  ) {
    final rawClub = athleteResults.first.clubName.trim().isNotEmpty
        ? athleteResults.first.clubName.trim()
        : (SelectedAthleteService.instance.clubName ?? '').trim();
    final sectionTitle = rawClub.isNotEmpty
        ? StringUtils.toTitleCase(rawClub)
        : 'Seçili Sporcu';

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SectionHeader(
          title: sectionTitle,
          trailingText: '${athleteResults.length} Sporcu',
        ),
        AppSpacing.v12,
        SoftGlassPanel(
          level: 2,
          borderRadius: AppRadius.cardRadius,
          padding: EdgeInsets.zero,
          child: Column(
            children: athleteResults.asMap().entries.map((entry) {
              final idx = entry.key;
              final result = entry.value;
              final isLast = idx == athleteResults.length - 1;
              final overallRank = _getOverallRank(result);

              return LiveResultRow(
                result: result,
                rankIndex: overallRank,
                showDivider: !isLast,
                isPinnedClubRow: true,
                eventDistance: widget.event.distance,
                barajMatch: _evaluateBaraj(result),
                onTap: () => _openAthleteProfile(result),
              );
            }).toList(),
          ),
        ),
      ],
    );
  }

  /// Favori Sporcuların Listenin Başında Ayrı ve Vurgulu Gösterildiği Vitrin Paneli
  Widget _buildFavoritesPinnedSection(
    BuildContext context,
    List<RaceResult> favoriteResults,
  ) {
    final distinctClubs = favoriteResults
        .map((r) => r.clubName.trim())
        .where((c) => c.isNotEmpty && c.toLowerCase() != 'ferdi')
        .toSet();
    final sectionTitle = distinctClubs.length == 1
        ? StringUtils.toTitleCase(distinctClubs.first)
        : 'Favori Sporcular';

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SectionHeader(
          title: sectionTitle,
          trailingText: '${favoriteResults.length} Sporcu',
        ),
        AppSpacing.v12,
        SoftGlassPanel(
          level: 2,
          borderRadius: AppRadius.cardRadius,
          padding: EdgeInsets.zero,
          child: Column(
            children: favoriteResults.asMap().entries.map((entry) {
              final idx = entry.key;
              final result = entry.value;
              final isLast = idx == favoriteResults.length - 1;
              final overallRank = _getOverallRank(result);

              return LiveResultRow(
                result: result,
                rankIndex: overallRank,
                showDivider: !isLast,
                isPinnedClubRow: true,
                eventDistance: widget.event.distance,
                barajMatch: _evaluateBaraj(result),
                onTap: () => _openAthleteProfile(result),
              );
            }).toList(),
          ),
        ),
      ],
    );
  }

  /// Kulüp Sporcularının Listenin Başında Ayrı ve Vurgulu Gösterildiği Vitrin Paneli
  Widget _buildClubPinnedSection(
    BuildContext context,
    List<RaceResult> clubResults,
  ) {
    final clubName = SelectedClubService.instance.clubName ?? 'Kulübünüz';

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SectionHeader(
          title: StringUtils.toTitleCase(clubName),
          trailingText: '${clubResults.length} Sporcu',
        ),
        AppSpacing.v12,
        SoftGlassPanel(
          level: 2,
          borderRadius: AppRadius.cardRadius,
          padding: EdgeInsets.zero,
          child: Column(
            children: clubResults.asMap().entries.map((entry) {
              final idx = entry.key;
              final result = entry.value;
              final isLast = idx == clubResults.length - 1;
              final overallRank = _getOverallRank(result);

              return LiveResultRow(
                result: result,
                rankIndex: overallRank,
                showDivider: !isLast,
                isPinnedClubRow: true,
                eventDistance: widget.event.distance,
                barajMatch: _evaluateBaraj(result),
                onTap: () => _openAthleteProfile(result),
              );
            }).toList(),
          ),
        ),
      ],
    );
  }
}
