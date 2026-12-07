import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:intl/intl.dart';
import '../../core/components/ambient_canvas.dart';
import '../../core/components/app_skeleton.dart';
import '../../core/components/empty_state_widget.dart';
import '../../core/components/section_header.dart';
import '../../core/components/soft_glass_panel.dart';
import '../../core/theme/tokens/tokens.dart';
import '../../core/utils/race_result_sorter.dart';
import '../../core/utils/responsive.dart';
import '../../core/utils/string_utils.dart';
import '../../data/models/meet.dart';
import '../../data/models/race_result.dart';
import '../../data/repositories/swim_repository.dart';
import '../../shared/widgets/collapsible_result_group.dart';
import '../../shared/widgets/live_result_row.dart';
import '../../shared/widgets/modern_filter_chips.dart';
import '../../shared/widgets/status_badge.dart';
import '../athletes/athlete_profile_screen.dart';

const double _meetDetailActionButtonOffset = (22 * 1.2 - 40) / 2;

/// 2. Ekran: Müsabaka Detayı, Filtreler ve Yarış Sonuçları
class MeetDetailScreen extends StatefulWidget {
  final int meetId;
  final String meetTitle;
  final SwimRepository repository;

  const MeetDetailScreen({
    super.key,
    required this.meetId,
    required this.meetTitle,
    required this.repository,
  });

  @override
  State<MeetDetailScreen> createState() => _MeetDetailScreenState();
}

class _MeetDetailScreenState extends State<MeetDetailScreen> {
  bool _isLoading = true;
  bool _isLoadingResults = false;
  String? _errorMessage;

  MeetDetail? _meetDetail;
  MeetParticipants? _participants;
  List<RaceResult> _results = [];

  // Filtre Değerleri
  String? _selectedEventNo;
  int? _selectedClubId;
  int? _selectedAthleteId;
  String _selectedStatus = 'all';
  final Set<String> _collapsedGroupKeys = {};

  @override
  void initState() {
    super.initState();
    _loadInitialData();
  }

  Future<void> _loadInitialData() async {
    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });
    try {
      final results = await Future.wait([
        widget.repository.getMeetDetail(widget.meetId),
        widget.repository.getMeetParticipants(widget.meetId),
        widget.repository.getMeetResults(widget.meetId, page: 1),
      ]);

      if (mounted) {
        final list = results[2] as List<RaceResult>;
        RaceResultSorter.sort(list, preferRankFirst: false);
        setState(() {
          _meetDetail = results[0] as MeetDetail;
          _participants = results[1] as MeetParticipants;
          _results = list;
          _isLoading = false;
        });
      }
    } catch (_) {
      if (mounted) {
        setState(() {
          _errorMessage = 'Müsabaka detayları yüklenirken bir sorun oluştu.';
          _isLoading = false;
        });
      }
    }
  }

  Future<void> _filterResults() async {
    setState(() => _isLoadingResults = true);
    try {
      final res = await widget.repository.getMeetResults(
        widget.meetId,
        eventNo: _selectedEventNo,
        clubId: _selectedClubId,
        athleteId: _selectedAthleteId,
        status: _selectedStatus,
        page: 1,
      );
      if (mounted) {
        RaceResultSorter.sort(res, preferRankFirst: false);
        setState(() {
          _results = res;
          _isLoadingResults = false;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _isLoadingResults = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;
    return AmbientBackground(
      artStyle: AmbientArtStyle.none,
      child: Scaffold(
        backgroundColor: Colors.transparent,
        body: ResponsiveCenter(
          maxWidth: 1040,
          child: SafeArea(
          bottom: false,
          child: _isLoading
              ? _buildInitialLoadingSkeleton(context)
              : _errorMessage != null && _meetDetail == null
                  ? Center(
                      child: EmptyStateWidget(
                        title: 'Bağlantı Hatası',
                        message: _errorMessage!,
                        icon: Icons.cloud_off_outlined,
                        actionText: 'Tekrar Dene',
                        onAction: _loadInitialData,
                      ),
                    )
                  : Column(
                      children: [
                        _buildHeader(context, palette),
                        Expanded(
                          child: RefreshIndicator(
                            color: palette.primary,
                            onRefresh: _loadInitialData,
                            child: ListView(
                              padding: EdgeInsets.fromLTRB(
                                AppSpacing.s20,
                                AppSpacing.sm,
                                AppSpacing.s20,
                                64 +
                                    AppSpacing.md +
                                    MediaQuery.of(context).padding.bottom +
                                    AppSpacing.lg,
                              ),
                              children: [
                                if (_meetDetail != null) ...[
                                  _buildMeetSummaryHero(palette, _meetDetail!),
                                  AppSpacing.vLg,
                                ],
                                _buildFiltersSection(palette),
                                AppSpacing.vLg,
                                SectionHeader(
                                  title: 'Yarış Sonuçları',
                                  trailingText: '${_results.length} Sonuç',
                                ),
                                AppSpacing.v12,
                                if (_isLoadingResults)
                                  _buildResultsSkeleton()
                                else if (_results.isEmpty)
                                  const SoftGlassPanel(
                                    level: 2,
                                    borderRadius: AppRadius.cardRadius,
                                    padding: AppSpacing.paddingAllLg,
                                    child: EmptyStateWidget(
                                      title: 'Sonuç bulunamadı',
                                      message:
                                          'Kriterlere uygun sonuç bulunamadı.',
                                      icon: Icons.search_off_outlined,
                                      compact: true,
                                    ),
                                  )
                                else
                                  ..._buildGroupedMeetResultsPanels(
                                    context,
                                    palette,
                                  ),
                              ],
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

  List<Widget> _buildGroupedMeetResultsPanels(
    BuildContext context,
    AppColorPalette palette,
  ) {
    final groups = RaceResultSorter.splitMultipleRankings(
      _results,
      preferRankFirst: false,
    );
    final isMultiGroup = groups.length > 1;
    final widgets = <Widget>[];

    for (var gIdx = 0; gIdx < groups.length; gIdx++) {
      final group = groups[gIdx];
      final panel = SoftGlassPanel(
        level: 2,
        borderRadius: AppRadius.cardRadius,
        padding: EdgeInsets.zero,
        child: Column(
          children: group.results.asMap().entries.map((entry) {
            final index = entry.key;
            final r = entry.value;
            final isLast = index == group.results.length - 1;
            return LiveResultRow(
              result: r,
              rankIndex: index + 1,
              showDivider: !isLast,
              highlightMyTeam: true,
              onTap: () {
                Navigator.of(context).push(
                  MaterialPageRoute(
                    builder: (_) => AthleteProfileScreen(
                      athleteId: r.athleteId,
                      athleteName: r.athleteName,
                      repository: widget.repository,
                    ),
                  ),
                );
              },
            );
          }).toList(),
        ),
      );

      if (isMultiGroup && group.title != null) {
        if (gIdx > 0) widgets.add(AppSpacing.vMd);
        final groupKey = '${gIdx}_${group.title}';
        final isExpanded = !_collapsedGroupKeys.contains(groupKey);
        widgets.add(
          CollapsibleResultGroup(
            title: group.title!,
            count: group.results.length,
            isExpanded: isExpanded,
            onToggle: () {
              setState(() {
                if (isExpanded) {
                  _collapsedGroupKeys.add(groupKey);
                } else {
                  _collapsedGroupKeys.remove(groupKey);
                }
              });
            },
            child: panel,
          ),
        );
      } else {
        widgets.add(panel);
      }
    }

    return widgets;
  }

  Widget _buildInitialLoadingSkeleton(BuildContext context) {
    return ListView(
      padding: EdgeInsets.fromLTRB(
        AppSpacing.s20,
        AppSpacing.s12,
        AppSpacing.s20,
        64 + AppSpacing.md + MediaQuery.of(context).padding.bottom + AppSpacing.lg,
      ),
      children: [
        const AppSkeleton.line(width: 140, height: 14),
        AppSpacing.vSm,
        const AppSkeleton.line(width: 240, height: 24),
        AppSpacing.vLg,
        const AppSkeleton.card(height: 132),
        AppSpacing.vLg,
        const AppSkeleton.card(height: 44, borderRadius: AppRadius.chipRadius),
        AppSpacing.vLg,
        _buildResultsSkeleton(),
      ],
    );
  }

  Widget _buildResultsSkeleton() {
    return const Column(
      children: [
        AppSkeleton.card(height: 60),
        AppSpacing.v12,
        AppSkeleton.card(height: 60),
        AppSpacing.v12,
        AppSkeleton.card(height: 60),
      ],
    );
  }

  Widget _buildHeader(BuildContext context, AppColorPalette palette) {
    final detail = _meetDetail;
    final city = detail?.city.trim() ?? '';
    final raceCount =
        (detail?.totalRaces ?? 0) > 0 ? detail!.totalRaces : (detail?.events.length ?? 0);
    final topLabel = city.isNotEmpty
        ? (raceCount > 0 ? '$city • $raceCount yarış' : city)
        : (raceCount > 0 ? '$raceCount yarış' : 'Müsabaka Detayı');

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
                  topLabel,
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 13,
                    fontWeight: FontWeight.w500,
                    letterSpacing: 0.2,
                    color: palette.textSecondary,
                    fontFeatures: const [FontFeature.tabularFigures()],
                  ),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              const SizedBox(width: 40 + AppSpacing.sm),
            ],
          ),
          AppSpacing.vXs,
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Transform.translate(
                offset: const Offset(0, _meetDetailActionButtonOffset),
                child: GlassCircleButton(
                  icon: Icons.arrow_back_outlined,
                  iconSize: 20,
                  iconColor: palette.textTertiary,
                  tooltip: 'Geri',
                  onTap: () => Navigator.maybePop(context),
                ),
              ),
              AppSpacing.hSm,
              Expanded(
                child: Text(
                  StringUtils.toTitleCase(
                    (detail?.name.trim().isNotEmpty == true)
                        ? detail!.name
                        : widget.meetTitle,
                  ),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontFamily: AppTextStyles.displayFontFamily,
                    fontFamilyFallback: AppTextStyles.fontFamilyFallback,
                    fontSize: 18,
                    fontWeight: FontWeight.w700,
                    letterSpacing: -0.3,
                    height: 1.2,
                    color: palette.textPrimary,
                  ),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildMeetSummaryHero(AppColorPalette palette, MeetDetail detail) {
    final is25m = detail.course.toUpperCase() == 'SC';
    final poolLabel = is25m ? '25m Kısa Kulvar' : '50m Uzun Kulvar';
    final dateText = (detail.endDate.isNotEmpty && detail.endDate != detail.startDate)
        ? '${detail.startDate} – ${detail.endDate}'
        : detail.startDate;

    final effectiveRaces =
        detail.totalRaces > 0 ? detail.totalRaces : detail.events.length;
    final int effectiveAthletes;
    if (detail.totalAthletes > 0) {
      effectiveAthletes = detail.totalAthletes;
    } else if (_participants != null && _participants!.athletes.isNotEmpty) {
      effectiveAthletes = _participants!.athletes.length;
    } else {
      effectiveAthletes = _results
          .map((r) => r.athleteId > 0 ? '${r.athleteId}' : r.athleteName.trim())
          .where((k) => k.isNotEmpty)
          .toSet()
          .length;
    }

    final athleteFormatted = (_isLoading || (_isLoadingResults && effectiveAthletes == 0))
        ? '–'
        : NumberFormat('#,###', 'tr_TR').format(effectiveAthletes);
    final raceFormatted = _isLoading
        ? '–'
        : NumberFormat('#,###', 'tr_TR').format(effectiveRaces);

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
          Wrap(
            spacing: AppSpacing.sm,
            runSpacing: AppSpacing.xs,
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              StatusBadge(
                label: poolLabel,
                variant: StatusBadgeVariant.info,
              ),
              if (dateText.isNotEmpty)
                Text(
                  dateText,
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 12.5,
                    color: palette.textSecondary,
                    fontFeatures: const [FontFeature.tabularFigures()],
                  ),
                ),
            ],
          ),
          AppSpacing.vMd,
          Row(
            children: [
              Expanded(
                child: _buildSummaryMetric(
                  palette,
                  value: athleteFormatted,
                  label: 'Sporcu',
                ),
              ),
              _buildHeroDivider(palette),
              Expanded(
                child: _buildSummaryMetric(
                  palette,
                  value: raceFormatted,
                  label: 'Yarış',
                ),
              ),
              if (detail.city.isNotEmpty) ...[
                _buildHeroDivider(palette),
                Expanded(
                  child: _buildSummaryMetric(
                    palette,
                    value: StringUtils.toTitleCase(detail.city),
                    label: 'Şehir',
                  ),
                ),
              ],
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildSummaryMetric(
    AppColorPalette palette, {
    required String value,
    required String label,
  }) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: AppSpacing.xs),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          FittedBox(
            fit: BoxFit.scaleDown,
            child: Text(
              value,
              maxLines: 1,
              softWrap: false,
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 22,
                fontWeight: FontWeight.w600,
                color: palette.textPrimary,
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
            ),
          ),
          const SizedBox(height: 2),
          Text(
            label,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: TextStyle(
              fontFamily: AppTextStyles.fontFamily,
              fontSize: 12.5,
              color: palette.textSecondary,
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildHeroDivider(AppColorPalette palette) {
    return Container(
      width: 1,
      height: 30,
      decoration: BoxDecoration(
        gradient: LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [
            palette.divider.withValues(alpha: 0.0),
            palette.textSecondary.withValues(alpha: 0.35),
            palette.divider.withValues(alpha: 0.0),
          ],
        ),
      ),
    );
  }

  Widget _buildFiltersSection(AppColorPalette palette) {
    final events = _meetDetail?.events ?? [];
    final clubs = _participants?.clubs ?? [];

    final allAthletes = _participants?.athletes ?? [];
    final filteredAthletes = _selectedClubId == null
        ? allAthletes
        : allAthletes.where((a) => a.clubId == _selectedClubId).toList();

    final eventChips = <FilterChipItem>[
      const FilterChipItem(label: 'Tüm Yarışlar'),
      ...events.map((ev) {
        final dist = ev.distance != null ? '${ev.distance}m ' : '';
        return FilterChipItem(
          label: '$dist${StringUtils.toTitleCase(ev.strokeLabel)}',
        );
      }),
    ];

    String selectedEventLabel = 'Tüm Yarışlar';
    if (_selectedEventNo != null) {
      for (final ev in events) {
        if (ev.eventNo == _selectedEventNo) {
          final dist = ev.distance != null ? '${ev.distance}m ' : '';
          selectedEventLabel =
              '$dist${StringUtils.toTitleCase(ev.strokeLabel)}';
          break;
        }
      }
    }

    final statusChips = const <FilterChipItem>[
      FilterChipItem(label: 'Tümü'),
      FilterChipItem(label: 'Sonuçlanan'),
      FilterChipItem(label: 'Bekleyen'),
    ];
    final selectedStatusLabel = switch (_selectedStatus) {
      'finished' => 'Sonuçlanan',
      'pending' => 'Bekleyen',
      _ => 'Tümü',
    };

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (events.isNotEmpty) ...[
          ModernFilterChipBar(
            chips: eventChips,
            selectedChip: selectedEventLabel,
            onSelected: (label) {
              HapticFeedback.selectionClick();
              if (label == 'Tüm Yarışlar') {
                setState(() => _selectedEventNo = null);
              } else {
                final match = events.where((ev) {
                  final dist = ev.distance != null ? '${ev.distance}m ' : '';
                  return '$dist${StringUtils.toTitleCase(ev.strokeLabel)}' ==
                      label;
                });
                setState(() {
                  _selectedEventNo = match.isNotEmpty
                      ? (_selectedEventNo == match.first.eventNo
                          ? null
                          : match.first.eventNo)
                      : null;
                });
              }
              _filterResults();
            },
          ),
          AppSpacing.v12,
        ],

        // Bağımlı Kulüp ve Sporcu Seçici Dropdown'lar (Level 3)
        Row(
          children: [
            Expanded(
              child: SoftGlassPanel(
                level: 3,
                height: 44,
                borderRadius: AppRadius.medium,
                padding: const EdgeInsets.symmetric(horizontal: AppSpacing.s12),
                child: DropdownButtonHideUnderline(
                  child: DropdownButton<int?>(
                    value: _selectedClubId,
                    isExpanded: true,
                    dropdownColor: palette.surfaceElevated,
                    icon: Icon(
                      Icons.keyboard_arrow_down_outlined,
                      size: 20,
                      color: palette.textSecondary,
                    ),
                    hint: Text(
                      'Tüm Takımlar',
                      style: TextStyle(
                        fontFamily: AppTextStyles.fontFamily,
                        fontSize: 13,
                        color: palette.textSecondary,
                      ),
                      overflow: TextOverflow.ellipsis,
                    ),
                    items: [
                      DropdownMenuItem(
                        value: null,
                        child: Text(
                          'Tüm Takımlar',
                          style: TextStyle(
                            fontFamily: AppTextStyles.fontFamily,
                            fontSize: 13,
                            color: palette.textPrimary,
                          ),
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                      ...clubs.map(
                        (c) => DropdownMenuItem(
                          value: c.id,
                          child: Text(
                            StringUtils.toTitleCase(c.name),
                            style: TextStyle(
                              fontFamily: AppTextStyles.fontFamily,
                              fontSize: 13,
                              color: palette.textPrimary,
                            ),
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                      ),
                    ],
                    onChanged: (val) {
                      setState(() {
                        _selectedClubId = val;
                        if (_selectedAthleteId != null) {
                          final nextAthletes = val == null
                              ? allAthletes
                              : allAthletes.where((a) => a.clubId == val);
                          final match =
                              nextAthletes.any((a) => a.id == _selectedAthleteId);
                          if (!match) _selectedAthleteId = null;
                        }
                      });
                      _filterResults();
                    },
                  ),
                ),
              ),
            ),
            AppSpacing.hSm,
            Expanded(
              child: SoftGlassPanel(
                level: 3,
                height: 44,
                borderRadius: AppRadius.medium,
                padding: const EdgeInsets.symmetric(horizontal: AppSpacing.s12),
                child: DropdownButtonHideUnderline(
                  child: DropdownButton<int?>(
                    value: _selectedAthleteId,
                    isExpanded: true,
                    dropdownColor: palette.surfaceElevated,
                    icon: Icon(
                      Icons.keyboard_arrow_down_outlined,
                      size: 20,
                      color: palette.textSecondary,
                    ),
                    hint: Text(
                      'Tüm Sporcular',
                      style: TextStyle(
                        fontFamily: AppTextStyles.fontFamily,
                        fontSize: 13,
                        color: palette.textSecondary,
                      ),
                      overflow: TextOverflow.ellipsis,
                    ),
                    items: [
                      DropdownMenuItem(
                        value: null,
                        child: Text(
                          'Tüm Sporcular',
                          style: TextStyle(
                            fontFamily: AppTextStyles.fontFamily,
                            fontSize: 13,
                            color: palette.textPrimary,
                          ),
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                      ...filteredAthletes.map(
                        (a) => DropdownMenuItem(
                          value: a.id,
                          child: Text(
                            '${StringUtils.toTitleCase(a.name)}${a.birthYear != null ? " (${a.birthYear})" : ""}',
                            style: TextStyle(
                              fontFamily: AppTextStyles.fontFamily,
                              fontSize: 13,
                              color: palette.textPrimary,
                              fontFeatures: const [
                                FontFeature.tabularFigures(),
                              ],
                            ),
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                      ),
                    ],
                    onChanged: (val) {
                      setState(() => _selectedAthleteId = val);
                      _filterResults();
                    },
                  ),
                ),
              ),
            ),
          ],
        ),
        AppSpacing.v12,

        // Durum Filtresi
        ModernFilterChipBar(
          chips: statusChips,
          selectedChip: selectedStatusLabel,
          onSelected: (label) {
            HapticFeedback.selectionClick();
            setState(() {
              _selectedStatus = switch (label) {
                'Sonuçlanan' => 'finished',
                'Bekleyen' => 'pending',
                _ => 'all',
              };
            });
            _filterResults();
          },
        ),
      ],
    );
  }

}
