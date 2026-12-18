import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../core/components/ambient_canvas.dart';
import '../../core/utils/ui_essentials.dart';
import '../../core/components/app_bottom_sheet.dart';
import '../../core/components/app_skeleton.dart';
import '../../core/components/empty_state_widget.dart';
import '../../core/components/section_header.dart';
import '../../core/components/soft_glass_panel.dart';
import '../../core/services/selected_athlete_service.dart';
import '../../core/theme/tokens/tokens.dart';
import '../../core/utils/baraj_matcher.dart';
import '../../core/utils/bottom_navigation_reselect.dart';
import '../../core/utils/responsive.dart';
import '../../core/utils/string_utils.dart';
import '../../data/models/athlete.dart';
import '../../data/models/baraj_rule.dart';
import '../../data/models/live_meet.dart';
import '../../data/repositories/swim_repository.dart';
import '../../shared/widgets/action_tile_card.dart';
import '../../shared/widgets/athlete_info_card.dart';
import '../../shared/widgets/baraj_event_selector.dart';
import '../../shared/widgets/live_result_row.dart';
import '../athletes/athlete_profile_screen.dart';
import '../live/live_race_results_screen.dart';
import '../live/live_screen.dart';
import '../onboarding/onboarding_screen.dart';
import '../rankings/rankings_screen.dart';

/// Seçili sporcunun kartını ve son yüzdüğü yarışın derecelerini gösteren sadeleştirilmiş ana ekran.
class AthleteHomeScreen extends StatefulWidget {
  final SwimRepository repository;

  const AthleteHomeScreen({
    super.key,
    required this.repository,
  });

  @override
  State<AthleteHomeScreen> createState() => _AthleteHomeScreenState();
}

class _AthleteHomeScreenState extends State<AthleteHomeScreen> {
  bool _isLoading = true;
  String? _errorMessage;
  AthleteDetail? _athlete;
  List<AthleteRaceHistoryItem> _races = [];
  int? _loadedAthleteId;
  List<BarajEventOption> _barajEvents = [];
  bool _isLoadingBarajEvents = false;
  BarajEventOption? _selectedBarajEvent;
  List<BarajRule> _selectedBarajRules = [];
  bool _isLoadingBarajRules = false;

  @override
  void initState() {
    super.initState();
    SelectedAthleteService.instance.addListener(_onSelectedAthleteChanged);
    _loadData();
  }

  @override
  void dispose() {
    SelectedAthleteService.instance.removeListener(_onSelectedAthleteChanged);
    super.dispose();
  }

  void _onSelectedAthleteChanged() {
    final currentId = SelectedAthleteService.instance.athleteId;
    if (mounted && currentId != _loadedAthleteId) {
      _loadData();
    }
  }

  Future<void> _loadData() async {
    final athleteId = SelectedAthleteService.instance.athleteId;
    if (athleteId == null) {
      if (mounted) {
        setState(() {
          _isLoading = false;
          _athlete = null;
          _races = [];
          _loadedAthleteId = null;
        });
      }
      return;
    }

    _loadedAthleteId = athleteId;
    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });

    try {
      final results = await Future.wait([
        widget.repository.getAthleteDetail(athleteId),
        widget.repository.getAthleteRaces(athleteId, pageSize: 100),
      ]);

      if (!mounted ||
          SelectedAthleteService.instance.athleteId != athleteId) {
        return;
      }

      setState(() {
        _athlete = results[0] as AthleteDetail;
        _races = results[1] as List<AthleteRaceHistoryItem>;
        _isLoading = false;
      });
    } catch (_) {
      if (!mounted ||
          SelectedAthleteService.instance.athleteId != athleteId) {
        return;
      }
      setState(() {
        _errorMessage = 'Sporcu bilgileri yüklenirken bir sorun oluştu.';
        _isLoading = false;
      });
    }
  }

  Future<void> _openBarajPicker() async {
    if (_barajEvents.isEmpty && !_isLoadingBarajEvents) {
      setState(() => _isLoadingBarajEvents = true);
      try {
        final resp = await widget.repository.getBarajlar();
        if (!mounted) return;
        setState(() {
          _barajEvents = resp.events;
          _isLoadingBarajEvents = false;
        });
      } catch (_) {
        if (!mounted) return;
        setState(() => _isLoadingBarajEvents = false);
        return;
      }
    }
    if (!mounted || _barajEvents.isEmpty) return;
    BarajEventSelector.showEventPickerSheet(
      context,
      events: _barajEvents,
      activeEvent: _selectedBarajEvent,
      onEventSelected: _selectBarajEvent,
    );
  }

  Future<void> _selectBarajEvent(BarajEventOption ev) async {
    setState(() {
      _selectedBarajEvent = ev;
      _isLoadingBarajRules = true;
    });
    try {
      final resp = await widget.repository.getBarajlar(
        eventId: ev.eventId,
        barajAdi: ev.eventId == null ? ev.barajAdi : null,
      );
      if (!mounted) return;
      setState(() {
        _selectedBarajRules = resp.rules;
        _isLoadingBarajRules = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _selectedBarajRules = [];
        _isLoadingBarajRules = false;
      });
    }
  }

  Future<void> _openChangeAthlete() async {
    await Navigator.of(context, rootNavigator: true).push(
      MaterialPageRoute(
        builder: (_) => OnboardingScreen(
          repository: widget.repository,
        ),
      ),
    );
  }

  void _openFullProfile() {
    final id = _athlete?.id ?? SelectedAthleteService.instance.athleteId;
    final name =
        _athlete?.name ?? SelectedAthleteService.instance.athleteName ?? '';
    if (id == null) return;

    Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => AthleteProfileScreen(
          athleteId: id,
          athleteName: name,
          repository: widget.repository,
        ),
      ),
    );
  }

  /// Sporcunun son yüzdüğü müsabakadaki tüm yarış derecelerini döndürür.
  List<AthleteRaceHistoryItem> get _latestMeetRaces {
    if (_races.isEmpty) return const [];
    final sorted = _races.toList()
      ..sort((a, b) => b.date.compareTo(a.date));
    final latest = sorted.first;
    if (latest.meetId > 0) {
      return sorted.where((r) => r.meetId == latest.meetId).toList();
    }
    return sorted
        .where((r) => r.meetName == latest.meetName && r.date == latest.date)
        .toList();
  }

  String _buildEventTitle(AthleteRaceHistoryItem item) {
    final strokeName =
        item.strokeLabel.isNotEmpty ? item.strokeLabel : item.stroke;
    if (item.distance != null && item.distance! > 0) {
      return '${item.distance}m $strokeName';
    }
    return strokeName;
  }

  String _buildEventSubtitle(AthleteRaceHistoryItem item) {
    final cleanHeat = item.heat
        .trim()
        .replaceFirst(RegExp(r'^seri\s*', caseSensitive: false), '')
        .replaceFirst(RegExp(r'^S-?\s*', caseSensitive: false), '');

    var heatNo = cleanHeat;
    var totalHeats = '';
    if (cleanHeat.contains('/')) {
      final heatParts = cleanHeat.split('/');
      heatNo = heatParts[0].trim();
      totalHeats = heatParts.sublist(1).join('/').trim();
    }

    final parts = <String>[];
    final cleanEventNo = item.eventNo
        .trim()
        .replaceFirst(RegExp(r'^Y-?\s*', caseSensitive: false), '');
    if (cleanEventNo.isNotEmpty) {
      parts.add(
        totalHeats.isNotEmpty ? 'Y-$cleanEventNo/$totalHeats' : 'Y-$cleanEventNo',
      );
    }

    if (heatNo.isNotEmpty) {
      parts.add(
        item.lane != null ? 'S$heatNo/${item.lane}' : 'S$heatNo',
      );
    } else if (item.lane != null) {
      parts.add('K${item.lane}');
    }

    return parts.join(' ');
  }

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;
    final horizontalPadding = context.isWide ? AppSpacing.xl : AppSpacing.md;

    return Scaffold(
      backgroundColor: palette.background,
      body: AmbientBackground(
        child: SafeArea(
          bottom: false,
          child: RefreshIndicator(
            onRefresh: _loadData,
            color: palette.primary,
            child: CustomScrollView(
              controller:
                  BottomNavigationReselect.athleteHomeScrollController,
              physics: const AlwaysScrollableScrollPhysics(),
              slivers: [
                SliverToBoxAdapter(
                  child: Center(
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 820),
                      child: Padding(
                        padding: EdgeInsets.fromLTRB(
                          horizontalPadding,
                          AppSpacing.md,
                          horizontalPadding,
                          90 + BottomPadding.of(context, minimum: 20),
                        ),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            _buildTopBar(palette),
                            const SizedBox(height: AppSpacing.md),
                            _buildAthleteHeroCard(palette),
                            const SizedBox(height: AppSpacing.sm + 2),
                            _buildQuickLinksRow(palette),
                            const SizedBox(height: AppSpacing.lg),
                            _buildLatestMeetSection(palette),
                          ],
                        ),
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildTopBar(AppColorPalette palette) {
    return Row(
      children: [
        SizedBox(
          width: 36,
          height: 36,
          child: ClipOval(
            child: Image.asset(
              'assets/images/app_logo.png',
              fit: BoxFit.cover,
              errorBuilder: (_, __, ___) => Container(
                color: palette.primary.withAlpha(24),
                child: Icon(
                  Icons.pool_rounded,
                  size: 20,
                  color: palette.primary,
                ),
              ),
            ),
          ),
        ),
        const SizedBox(width: 10),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text.rich(
                TextSpan(
                  style: TextStyle(
                    fontFamily: AppTextStyles.displayFontFamily,
                    fontFamilyFallback: AppTextStyles.fontFamilyFallback,
                    fontSize: context.screenWidth < 360 ? 18 : 20,
                    fontWeight: FontWeight.w800,
                    letterSpacing: -0.5,
                    height: 1.0,
                  ),
                  children: [
                    TextSpan(
                      text: 'Kulva',
                      style: TextStyle(color: palette.textPrimary),
                    ),
                    TextSpan(
                      text: 'R',
                      style: TextStyle(color: palette.statusLive),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 2),
              Text(
                'Sporcu Özeti',
                style: AppTextStyles.clubName.copyWith(
                  color: palette.textSecondary,
                  fontWeight: FontWeight.w500,
                ),
              ),
            ],
          ),
        ),
        SoftGlassPanel(
          tier: GlassTier.subtle,
          borderRadius: AppRadius.full,
          padding: EdgeInsets.zero,
          child: Material(
            color: Colors.transparent,
            child: InkWell(
              key: const Key('athlete_home_change_button'),
              borderRadius: AppRadius.full,
              onTap: _openChangeAthlete,
              child: Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: AppSpacing.md,
                  vertical: 8,
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(
                      Icons.swap_horiz_rounded,
                      size: 17,
                      color: palette.textPrimary,
                    ),
                    const SizedBox(width: 6),
                    Text(
                      'Sporcu Değiştir',
                      style: AppTextStyles.filterChip.copyWith(
                        color: palette.textPrimary,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ],
    );
  }

  void _openProfileSheet(int tabIndex) {
    final id = _athlete?.id ?? SelectedAthleteService.instance.athleteId;
    final name =
        _athlete?.name ?? SelectedAthleteService.instance.athleteName ?? '';
    if (id == null) return;

    AthleteProfileScreen.showTabSheet(
      context,
      athleteId: id,
      athleteName: name,
      repository: widget.repository,
      tabIndex: tabIndex,
      initialAthlete: _athlete,
    );
  }

  void _openRankingsSheet() {
    AppBottomSheet.show(
      context,
      builder: (sheetCtx) {
        final palette = sheetCtx.palette;
        return SizedBox(
          height: MediaQuery.sizeOf(sheetCtx).height * 0.85,
          child: AppBottomSheet(
            scrollable: false,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        'TOP 25 Sıralaması',
                        style: AppTextStyles.raceTitle.copyWith(
                          fontFamily: AppTextStyles.displayFontFamily,
                          fontSize: 17,
                          fontWeight: FontWeight.w700,
                          color: palette.textPrimary,
                        ),
                      ),
                    ),
                    IconButton(
                      onPressed: () => Navigator.of(sheetCtx).pop(),
                      icon: Icon(
                        Icons.close_rounded,
                        color: palette.textSecondary,
                      ),
                      tooltip: 'Kapat',
                      visualDensity: VisualDensity.compact,
                    ),
                  ],
                ),
                const SizedBox(height: AppSpacing.xs),
                Expanded(
                  child: RankingsScreen(
                    repository: widget.repository,
                    embedded: true,
                    initialGender: _athlete?.gender,
                    initialBirthYear: _athlete?.birthYear ??
                        SelectedAthleteService.instance.birthYear,
                  ),
                ),
              ],
            ),
          ),
        );
      },
    );
  }

  Widget _buildQuickLinksRow(AppColorPalette palette) {
    final pbCard = ActionTileCard(
      key: const ValueKey('athlete_home_link_pb'),
      number: '01',
      icon: Icons.timer_outlined,
      accentColor: const Color(0xFF38BDF8),
      title: 'BEST TIME',
      subtitle: 'Kişisel en iyiler',
      height: 108,
      onTap: () {
        HapticFeedback.selectionClick();
        _openProfileSheet(0);
      },
    );
    final barajCard = ActionTileCard(
      key: const ValueKey('athlete_home_link_baraj'),
      number: '02',
      icon: Icons.flag_outlined,
      accentColor: const Color(0xFFFB7185),
      title: 'BARAJLAR',
      subtitle: 'A / B baraj hedefleri',
      height: 108,
      onTap: () {
        HapticFeedback.selectionClick();
        _openProfileSheet(2);
      },
    );
    final takvimCard = ActionTileCard(
      key: const ValueKey('athlete_home_link_calendar'),
      number: '03',
      icon: Icons.calendar_month_outlined,
      accentColor: const Color(0xFF38BDF8),
      title: 'TAKVİM',
      subtitle: 'Yarış takvimi',
      height: 108,
      onTap: () {
        HapticFeedback.selectionClick();
        _openProfileSheet(1);
      },
    );
    final top25Card = ActionTileCard(
      key: const ValueKey('athlete_home_link_top25'),
      number: '04',
      icon: Icons.emoji_events_outlined,
      accentColor: const Color(0xFF7DD3FC),
      title: 'TOP 25',
      subtitle: 'Branş ve yaş sırası',
      height: 108,
      onTap: () {
        HapticFeedback.selectionClick();
        _openRankingsSheet();
      },
    );

    return LayoutBuilder(
      builder: (context, constraints) {
        if (constraints.maxWidth >= 720) {
          return Row(
        children: [
          Expanded(child: pbCard),
          const SizedBox(width: 12),
          Expanded(child: barajCard),
          const SizedBox(width: 12),
          Expanded(child: takvimCard),
          const SizedBox(width: 12),
          Expanded(child: top25Card),
        ],
      );
    }

    return Column(
      children: [
        Row(
          children: [
            Expanded(child: pbCard),
            const SizedBox(width: 12),
            Expanded(child: barajCard),
          ],
        ),
        const SizedBox(height: 12),
        Row(
          children: [
            Expanded(child: takvimCard),
            const SizedBox(width: 12),
            Expanded(child: top25Card),
          ],
        ),
      ],
    );
      },
    );
  }

  Widget _buildAthleteHeroCard(AppColorPalette palette) {
    if (_isLoading && _athlete == null) {
      return Container(
        decoration: BoxDecoration(
          color: palette.surfaceContrast,
          borderRadius: BorderRadius.circular(16),
        ),
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
        child: const Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            AppSkeleton(height: 20, width: 180),
            SizedBox(height: 8),
            AppSkeleton(height: 14, width: 140),
          ],
        ),
      );
    }

    final service = SelectedAthleteService.instance;
    final onContrast = palette.textOnContrast;
    return AthleteInfoCard(
      key: const Key('athlete_home_card'),
      name: _athlete?.name ?? service.athleteName ?? 'Sporcu',
      birthYear: _athlete?.birthYear ?? service.birthYear,
      age: _athlete?.age,
      gender: _athlete?.gender ?? '',
      clubName: _athlete?.clubName ?? service.clubName,
      onTap: _openFullProfile,
      actions: [
        AthleteHeroCircleButton(
          key: const Key('athlete_home_profile_button'),
          icon: Icons.analytics_outlined,
          iconColor: onContrast,
          onContrast: onContrast,
          tooltip: 'Tüm Profili & PB Derecelerini Gör',
          onTap: _openFullProfile,
        ),
      ],
    );
  }

  Widget _buildLatestMeetSection(AppColorPalette palette) {
    final latestRaces = _latestMeetRaces;

    if (_isLoading) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const SectionHeader(title: 'Son Yarış Dereceleri'),
          const SizedBox(height: AppSpacing.sm),
          SoftGlassPanel(
            tier: GlassTier.card,
            borderRadius: AppRadius.large,
            padding: const EdgeInsets.all(AppSpacing.md),
            child: const Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                AppSkeleton(height: 16, width: 200),
                SizedBox(height: 12),
                AppSkeleton(height: 44, width: double.infinity),
                SizedBox(height: 8),
                AppSkeleton(height: 44, width: double.infinity),
              ],
            ),
          ),
        ],
      );
    }

    if (_errorMessage != null) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const SectionHeader(title: 'Son Yarış Dereceleri'),
          const SizedBox(height: AppSpacing.sm),
          EmptyStateWidget(
            icon: Icons.cloud_off_rounded,
            title: 'Yarışlar Yüklenemedi',
            message: _errorMessage!,
            actionText: 'Tekrar Dene',
            onAction: _loadData,
          ),
        ],
      );
    }

    if (latestRaces.isEmpty) {
      return const Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          SectionHeader(title: 'Son Yarış Dereceleri'),
          SizedBox(height: AppSpacing.sm),
          EmptyStateWidget(
            icon: Icons.pool_rounded,
            title: 'Yarış Bulunamadı',
            message: 'Sporcuya ait kayıtlı yarış sonucu bulunmuyor.',
          ),
        ],
      );
    }

    final latestMeet = latestRaces.first;
    final courseLabel =
        latestMeet.course.toUpperCase() == 'SC' ? '25m Kısa Kulvar' : '50m Uzun Kulvar';

    void openMeetDetail() {
      if (latestMeet.meetId <= 0) return;
      final live = LiveMeetSummary(
        id: -latestMeet.meetId,
        meetId: latestMeet.meetId,
        name: latestMeet.meetName,
        city: '',
        date: latestMeet.date,
        status: 'TAMAMLANDI',
        totalAthletes: 0,
        startListProgress: LiveProgress(processed: 0, total: 0),
        resultListProgress: LiveProgress(processed: 0, total: 0),
      );
      Navigator.of(context).push(
        MaterialPageRoute(
          builder: (_) => LiveScreen(
            initialMeet: live,
            repository: widget.repository,
            showBack: true,
          ),
        ),
      );
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SectionHeader(
          title: 'Son Yarış Dereceleri',
          trailingText: '${latestRaces.length} derece',
        ),
        const SizedBox(height: AppSpacing.sm),
        SoftGlassPanel(
          tier: GlassTier.card,
          borderRadius: AppRadius.large,
          padding: EdgeInsets.zero,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Material(
                color: Colors.transparent,
                child: InkWell(
                  borderRadius: const BorderRadius.vertical(
                    top: AppRadius.rLg,
                  ),
                  onTap: latestMeet.meetId > 0 ? openMeetDetail : null,
                  child: Padding(
                    padding: const EdgeInsets.fromLTRB(
                      AppSpacing.md,
                      AppSpacing.md,
                      AppSpacing.md,
                      AppSpacing.sm + 2,
                    ),
                    child: Row(
                      children: [
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                StringUtils.toTitleCase(latestMeet.meetName),
                                maxLines: 2,
                                overflow: TextOverflow.ellipsis,
                                style: AppTextStyles.raceTitle.copyWith(
                                  fontFamily: AppTextStyles.displayFontFamily,
                                  fontSize: context.screenWidth < 360 ? 14 : 15.5,
                                  color: palette.textPrimary,
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                              const SizedBox(height: 4),
                              Text(
                                [
                                  if (latestMeet.date.isNotEmpty) latestMeet.date,
                                  courseLabel,
                                ].join(' · '),
                                style: AppTextStyles.clubName.copyWith(
                                  color: palette.textSecondary,
                                  fontFeatures: const [
                                    FontFeature.tabularFigures(),
                                  ],
                                ),
                              ),
                            ],
                          ),
                        ),
                        if (latestMeet.meetId > 0) ...[
                          const SizedBox(width: AppSpacing.sm),
                          Icon(
                            Icons.chevron_right_rounded,
                            color: palette.textMuted,
                          ),
                        ],
                      ],
                    ),
                  ),
                ),
              ),
              Padding(
                padding: const EdgeInsets.fromLTRB(
                  AppSpacing.md,
                  0,
                  AppSpacing.md,
                  AppSpacing.sm + 2,
                ),
                child: Align(
                  alignment: Alignment.centerLeft,
                  child: GestureDetector(
                    key: const ValueKey('athlete_home_select_baraj_button'),
                    behavior: HitTestBehavior.opaque,
                    onTap: () {
                      HapticFeedback.selectionClick();
                      _openBarajPicker();
                    },
                    child: Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 10,
                        vertical: 5,
                      ),
                      decoration: BoxDecoration(
                        color: _selectedBarajEvent != null
                            ? palette.primary.withAlpha(24)
                            : palette.textSecondary.withAlpha(20),
                        borderRadius: AppRadius.small,
                        border: Border.all(
                          color: _selectedBarajEvent != null
                              ? palette.primary.withAlpha(80)
                              : palette.divider,
                        ),
                      ),
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(
                            Icons.flag_outlined,
                            size: 13,
                            color: _selectedBarajEvent != null
                                ? palette.primary
                                : palette.textSecondary,
                          ),
                          const SizedBox(width: 5),
                          Flexible(
                            child: Text(
                              _selectedBarajEvent != null
                                  ? _selectedBarajEvent!.title
                                  : 'Baraj Seç',
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(
                                fontFamily: AppTextStyles.fontFamily,
                                fontSize: 11.5,
                                fontWeight: _selectedBarajEvent != null
                                    ? FontWeight.w700
                                    : FontWeight.w600,
                                color: _selectedBarajEvent != null
                                    ? palette.primary
                                    : palette.textSecondary,
                              ),
                            ),
                          ),
                          if (_isLoadingBarajEvents ||
                              _isLoadingBarajRules) ...[
                            const SizedBox(width: 6),
                            SizedBox(
                              width: 11,
                              height: 11,
                              child: CircularProgressIndicator(
                                strokeWidth: 1.6,
                                color: palette.primary,
                              ),
                            ),
                          ] else if (_selectedBarajEvent != null) ...[
                            const SizedBox(width: 6),
                            GestureDetector(
                              key: const ValueKey(
                                  'athlete_home_clear_baraj_button'),
                              behavior: HitTestBehavior.opaque,
                              onTap: () {
                                setState(() {
                                  _selectedBarajEvent = null;
                                  _selectedBarajRules = [];
                                });
                              },
                              child: Icon(
                                Icons.close_rounded,
                                size: 14,
                                color: palette.primary,
                              ),
                            ),
                          ] else ...[
                            const SizedBox(width: 2),
                            Icon(
                              Icons.keyboard_arrow_down_rounded,
                              size: 15,
                              color: palette.textSecondary,
                            ),
                          ],
                        ],
                      ),
                    ),
                  ),
                ),
              ),
              Divider(
                height: 1,
                thickness: 1,
                color: palette.divider,
              ),
              ..._buildGroupedRaceRows(
                palette: palette,
                races: latestRaces,
                meetId: latestMeet.meetId,
                onOpenMeetDetail: openMeetDetail,
              ),
            ],
          ),
        ),
      ],
    );
  }

  List<Widget> _buildGroupedRaceRows({
    required AppColorPalette palette,
    required List<AthleteRaceHistoryItem> races,
    required int meetId,
    required VoidCallback onOpenMeetDetail,
  }) {
    final grouped = <int?, List<AthleteRaceHistoryItem>>{};
    for (final r in races) {
      final key = (r.day != null && r.day! > 0) ? r.day : null;
      grouped.putIfAbsent(key, () => []).add(r);
    }

    final sortedDays = grouped.keys.toList()
      ..sort((a, b) {
        if (a == null && b == null) return 0;
        if (a == null) return 1;
        if (b == null) return -1;
        return a.compareTo(b);
      });

    final hasDayHeaders = sortedDays.any((d) => d != null);
    final widgets = <Widget>[];

    for (var gIdx = 0; gIdx < sortedDays.length; gIdx++) {
      final day = sortedDays[gIdx];
      final dayRaces = grouped[day]!
        ..sort((a, b) {
          final aNo = int.tryParse(
                a.eventNo.replaceAll(RegExp(r'[^\d]'), ''),
              ) ??
              9999;
          final bNo = int.tryParse(
                b.eventNo.replaceAll(RegExp(r'[^\d]'), ''),
              ) ??
              9999;
          return aNo.compareTo(bNo);
        });

      if (hasDayHeaders) {
        if (gIdx > 0) {
          widgets.add(
            Divider(height: 1, thickness: 1, color: palette.divider),
          );
        }
        widgets.add(
          Container(
            width: double.infinity,
            padding: const EdgeInsets.symmetric(
              horizontal: AppSpacing.md,
              vertical: 7,
            ),
            color: palette.primary.withAlpha(palette.isDark ? 38 : 22),
            child: Row(
              children: [
                Icon(
                  Icons.calendar_today_rounded,
                  size: 12.5,
                  color: palette.primary,
                ),
                const SizedBox(width: 6),
                Text(
                  day != null ? '$day. Gün' : 'Diğer',
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                    color: palette.primary,
                  ),
                ),
              ],
            ),
          ),
        );
        widgets.add(
          Divider(height: 1, thickness: 1, color: palette.divider),
        );
      }

      for (var i = 0; i < dayRaces.length; i++) {
        final item = dayRaces[i];
        final rankNum = int.tryParse(item.rank.replaceAll('.', '').trim());
        final raceResult = item.raceResult;
        final preferredPool =
            item.course.toUpperCase() == 'SC' ? '25m' : '50m';
        final barajMatch =
            (_selectedBarajEvent != null && _selectedBarajRules.isNotEmpty)
                ? BarajMatcher.evaluate(
                    raceResult,
                    _selectedBarajRules,
                    fallbackDistance: item.distance,
                    fallbackStroke: item.stroke.isNotEmpty
                        ? item.stroke
                        : item.strokeLabel,
                    fallbackGender: _athlete?.gender,
                    preferredPool: preferredPool,
                  )
                : null;
        widgets.add(
          LiveResultRow(
            result: raceResult,
            rankIndex: rankNum,
            eventDistance: item.distance,
            titleOverride: _buildEventTitle(item),
            subtitleOverride: _buildEventSubtitle(item),
            highlightMyTeam: false,
            showDivider: i < dayRaces.length - 1,
            barajMatch: barajMatch,
            onTap: meetId > 0
                ? () {
                    if (item.eventNo.trim().isEmpty) {
                      onOpenMeetDetail();
                      return;
                    }
                    _openRaceDetailSheet(item);
                  }
                : null,
          ),
        );
      }
    }

    return widgets;
  }

  void _openRaceDetailSheet(AthleteRaceHistoryItem item) {
    final live = LiveMeetSummary(
      id: item.meetId > 0 ? -item.meetId : 0,
      meetId: item.meetId,
      name: item.meetName,
      city: '',
      date: item.date,
      status: 'TAMAMLANDI',
      totalAthletes: 0,
      startListProgress: LiveProgress(processed: 0, total: 0),
      resultListProgress: LiveProgress(processed: 0, total: 0),
    );
    final event = LiveEventProgramItem(
      eventNo: item.eventNo,
      day: item.day,
      name: _buildEventTitle(item),
      distance: item.distance,
      stroke: item.stroke,
      strokeLabel: item.strokeLabel,
      gender: _athlete?.gender,
      isPending: false,
      status: 'Tamamlandı',
    );
    LiveRaceResultsScreen.showSheet(
      context,
      live: live,
      event: event,
      repository: widget.repository,
      selectedBarajName: _selectedBarajEvent?.title,
      selectedBarajRules: _selectedBarajRules,
    );
  }
}
