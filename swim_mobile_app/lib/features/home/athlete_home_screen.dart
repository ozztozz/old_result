import 'package:flutter/material.dart';

import '../../core/components/ambient_canvas.dart';
import '../../core/components/app_skeleton.dart';
import '../../core/components/empty_state_widget.dart';
import '../../core/components/section_header.dart';
import '../../core/components/soft_glass_panel.dart';
import '../../core/services/selected_athlete_service.dart';
import '../../core/theme/tokens/tokens.dart';
import '../../core/utils/baraj_matcher.dart';
import '../../core/utils/responsive.dart';
import '../../core/utils/string_utils.dart';
import '../../data/models/athlete.dart';
import '../../data/models/baraj_rule.dart';
import '../../data/models/race_result.dart';
import '../../data/repositories/swim_repository.dart';
import '../../shared/widgets/baraj_event_selector.dart';
import '../../shared/widgets/live_result_row.dart';
import '../athletes/athlete_profile_screen.dart';
import '../meets/meet_detail_screen.dart';
import '../onboarding/onboarding_screen.dart';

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
        builder: (routeContext) => OnboardingScreen(
          repository: widget.repository,
          startWithAthleteSearch: true,
          onAthleteSelected: () => Navigator.of(routeContext).pop(),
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

  RaceResult _toRaceResult(AthleteRaceHistoryItem item) {
    final athleteId =
        _athlete?.id ?? SelectedAthleteService.instance.athleteId ?? 0;
    final athleteName =
        _athlete?.name ?? SelectedAthleteService.instance.athleteName ?? '';
    return RaceResult(
      id: item.id,
      eventNo: item.eventNo,
      distance: item.distance,
      stroke: item.stroke,
      strokeLabel: item.strokeLabel,
      heat: item.heat,
      lane: item.lane,
      rank: item.rank,
      time: item.time,
      timeCs: item.timeCs,
      seedTime: item.seedTime,
      seedTimeCs: item.seedTimeCs,
      resultStatus: item.resultStatus,
      points: item.points,
      source: 'official',
      athleteId: athleteId,
      athleteName: athleteName,
      birthYear: _athlete?.birthYear,
      clubName: item.clubName,
    );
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
    if (item.day != null && item.day! > 0) {
      parts.add('G-${item.day}');
    }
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
                          110,
                        ),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            _buildTopBar(palette),
                            const SizedBox(height: AppSpacing.md),
                            _buildAthleteHeroCard(palette),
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
                    fontSize: 20,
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

  Widget _buildAthleteHeroCard(AppColorPalette palette) {
    final onContrast = palette.textOnContrast;

    if (_isLoading && _athlete == null) {
      return SoftGlassPanel(
        tier: GlassTier.hero,
        borderRadius: AppRadius.rounded,
        artStyle: AmbientArtStyle.flowLines,
        padding: const EdgeInsets.all(AppSpacing.lg),
        child: const Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            AppSkeleton(height: 22, width: 180),
            SizedBox(height: 10),
            AppSkeleton(height: 14, width: 140),
            SizedBox(height: 20),
            AppSkeleton(height: 54, width: double.infinity),
          ],
        ),
      );
    }

    final service = SelectedAthleteService.instance;
    final rawName = _athlete?.name ?? service.athleteName ?? 'Sporcu';
    final displayName = StringUtils.formatAthleteName(rawName);
    final rawClub = _athlete?.clubName ?? service.clubName ?? 'Ferdi Sporcu';
    final displayClub = rawClub.trim().isNotEmpty
        ? StringUtils.toTitleCase(rawClub)
        : 'Ferdi Sporcu';
    final birthYear = _athlete?.birthYear ?? service.birthYear;
    final age = _athlete?.age;
    final gender = _athlete?.gender ?? '';
    final school = _athlete?.school;

    final metaItems = <String>[];
    if (birthYear != null) metaItems.add('$birthYear');
    if (age != null) metaItems.add('$age Yaş');
    if (gender.trim().isNotEmpty) {
      metaItems.add(
        gender == 'M'
            ? 'Erkek'
            : gender == 'F'
                ? 'Kadın'
                : StringUtils.toTitleCase(gender),
      );
    }
    final metaText = metaItems.join(' · ');
    final stats = _athlete?.stats;

    return SoftGlassPanel(
      key: const Key('athlete_home_card'),
      tier: GlassTier.hero,
      borderRadius: AppRadius.rounded,
      artStyle: AmbientArtStyle.flowLines,
      padding: const EdgeInsets.all(AppSpacing.lg),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Container(
                width: 48,
                height: 48,
                alignment: Alignment.center,
                decoration: BoxDecoration(
                  color: palette.primary.withAlpha(42),
                  shape: BoxShape.circle,
                  border: Border.all(
                    color: palette.primary,
                    width: 1.5,
                  ),
                ),
                child: Text(
                  _initialsFor(displayName),
                  style: TextStyle(
                    fontFamily: AppTextStyles.displayFontFamily,
                    fontSize: 16,
                    fontWeight: FontWeight.w800,
                    color: onContrast,
                  ),
                ),
              ),
              const SizedBox(width: AppSpacing.md),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      displayName,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        fontFamily: AppTextStyles.displayFontFamily,
                        fontFamilyFallback: AppTextStyles.fontFamilyFallback,
                        fontSize: 20,
                        fontWeight: FontWeight.w700,
                        letterSpacing: -0.3,
                        height: 1.2,
                        color: onContrast,
                      ),
                    ),
                    if (metaText.isNotEmpty) ...[
                      const SizedBox(height: 3),
                      Text(
                        metaText,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          fontFamily: AppTextStyles.fontFamily,
                          fontSize: 12.5,
                          fontWeight: FontWeight.w500,
                          color: onContrast.withAlpha(200),
                          fontFeatures: const [FontFeature.tabularFigures()],
                        ),
                      ),
                    ],
                    const SizedBox(height: 3),
                    Text(
                      displayClub,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        fontFamily: AppTextStyles.fontFamily,
                        fontSize: 12.5,
                        fontWeight: FontWeight.w600,
                        color: palette.primary,
                      ),
                    ),
                    if (school != null && school.trim().isNotEmpty) ...[
                      const SizedBox(height: 2),
                      Text(
                        StringUtils.toTitleCase(school),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: AppTextStyles.labelMuted.copyWith(
                          color: onContrast.withAlpha(165),
                        ),
                      ),
                    ],
                  ],
                ),
              ),
            ],
          ),
          if (stats != null) ...[
            const SizedBox(height: AppSpacing.md),
            Row(
              children: [
                Expanded(
                  child: _HeroStatTile(
                    label: 'Yarış',
                    value: '${stats.totalRaces}',
                    onContrast: onContrast,
                  ),
                ),
                const SizedBox(width: AppSpacing.xs),
                Expanded(
                  child: _HeroStatTile(
                    label: 'Podyum',
                    value: '${stats.podiumCount}',
                    onContrast: onContrast,
                  ),
                ),
                const SizedBox(width: AppSpacing.xs),
                Expanded(
                  child: _HeroStatTile(
                    label: 'Podyum %',
                    value: '%${stats.podiumRate.toStringAsFixed(0)}',
                    onContrast: onContrast,
                  ),
                ),
                const SizedBox(width: AppSpacing.xs),
                Expanded(
                  child: _HeroStatTile(
                    label: 'Baraj',
                    value: '${stats.standardsPassed}',
                    onContrast: onContrast,
                  ),
                ),
              ],
            ),
          ],
          const SizedBox(height: AppSpacing.md),
          Material(
            color: onContrast.withAlpha(22),
            borderRadius: AppRadius.large,
            child: InkWell(
              key: const Key('athlete_home_profile_button'),
              borderRadius: AppRadius.large,
              onTap: _openFullProfile,
              child: Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: AppSpacing.md,
                  vertical: 11,
                ),
                decoration: BoxDecoration(
                  borderRadius: AppRadius.large,
                  border: Border.all(color: onContrast.withAlpha(38)),
                ),
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    Icon(
                      Icons.analytics_outlined,
                      size: 18,
                      color: onContrast,
                    ),
                    const SizedBox(width: 8),
                    Text(
                      'Tüm Profili & PB Derecelerini Gör',
                      style: AppTextStyles.filterChip.copyWith(
                        color: onContrast,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ],
      ),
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
      Navigator.of(context).push(
        MaterialPageRoute(
          builder: (_) => MeetDetailScreen(
            meetId: latestMeet.meetId,
            meetTitle: latestMeet.meetName,
            repository: widget.repository,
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
                                  fontSize: 15.5,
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
                    onTap: _openBarajPicker,
                    child: Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 10,
                        vertical: 5,
                      ),
                      decoration: BoxDecoration(
                        color: _selectedBarajEvent != null
                            ? palette.primary.withAlpha(24)
                            : palette.textSecondary.withAlpha(20),
                        borderRadius: BorderRadius.circular(8),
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
              ...List.generate(latestRaces.length, (index) {
                final item = latestRaces[index];
                final rankNum =
                    int.tryParse(item.rank.replaceAll('.', '').trim());
                final raceResult = _toRaceResult(item);
                final preferredPool =
                    item.course.toUpperCase() == 'SC' ? '25m' : '50m';
                final barajMatch = (_selectedBarajEvent != null &&
                        _selectedBarajRules.isNotEmpty)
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
                return LiveResultRow(
                  result: raceResult,
                  rankIndex: rankNum,
                  eventDistance: item.distance,
                  titleOverride: _buildEventTitle(item),
                  subtitleOverride: _buildEventSubtitle(item),
                  highlightMyTeam: false,
                  showDivider: index < latestRaces.length - 1,
                  barajMatch: barajMatch,
                  onTap: latestMeet.meetId > 0 ? openMeetDetail : null,
                );
              }),
            ],
          ),
        ),
      ],
    );
  }

  String _initialsFor(String name) {
    final parts =
        name.trim().split(RegExp(r'\s+')).where((p) => p.isNotEmpty).toList();
    if (parts.isEmpty) return '?';
    if (parts.length == 1) return parts.first.substring(0, 1).toUpperCase();
    return '${parts.first[0]}${parts.last[0]}'.toUpperCase();
  }
}

class _HeroStatTile extends StatelessWidget {
  final String label;
  final String value;
  final Color onContrast;

  const _HeroStatTile({
    required this.label,
    required this.value,
    required this.onContrast,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.xs,
        vertical: AppSpacing.sm,
      ),
      decoration: BoxDecoration(
        color: onContrast.withAlpha(18),
        borderRadius: AppRadius.medium,
        border: Border.all(color: onContrast.withAlpha(28)),
      ),
      child: Column(
        children: [
          Text(
            value,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: AppTextStyles.officialTime.copyWith(
              fontSize: 17,
              color: onContrast,
              fontWeight: FontWeight.w700,
            ),
          ),
          const SizedBox(height: 2),
          Text(
            label,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: AppTextStyles.labelMuted.copyWith(
              color: onContrast.withAlpha(185),
            ),
          ),
        ],
      ),
    );
  }
}
