import 'package:flutter/material.dart';

import '../../core/components/ambient_canvas.dart';
import '../../core/components/app_skeleton.dart';
import '../../core/components/empty_state_widget.dart';
import '../../core/components/section_header.dart';
import '../../core/components/soft_glass_panel.dart';
import '../../core/services/selected_club_service.dart';
import '../../core/theme/tokens/tokens.dart';
import '../../core/utils/responsive.dart';
import '../../core/utils/string_utils.dart';
import '../../core/utils/ui_essentials.dart';
import '../../data/models/club_achievement_card.dart';
import '../../data/repositories/swim_repository.dart';
import '../../shared/widgets/athlete_development_sheet.dart';
import '../../shared/widgets/brand_header_bar.dart';
import '../../shared/widgets/club_achievement_card_widget.dart';
import '../../shared/widgets/modern_filter_chips.dart';
import '../clubs/club_detail_screen.dart';

/// Müsabaka / Yarış Bazlı Adil Kulüp Başarı Kartları Ekranı.
///
/// Gelişim (1–25), Yükselen (26–75) ve Elit (76+) lig kırılımlarında
/// tüm kulüplerin objektif başarı kartlarını (veya min. 8 start altı takım özetlerini)
/// ve Post/Story PNG önizlemelerini sunar.
class MeetClubCardsScreen extends StatefulWidget {
  final int meetId;
  final String meetName;
  final SwimRepository repository;
  final int? highlightClubId;

  const MeetClubCardsScreen({
    super.key,
    required this.meetId,
    required this.meetName,
    required this.repository,
    this.highlightClubId,
  });

  @override
  State<MeetClubCardsScreen> createState() => _MeetClubCardsScreenState();
}

class _MeetClubCardsScreenState extends State<MeetClubCardsScreen> {
  final ScrollController _scrollController = ScrollController();
  final TextEditingController _searchController = TextEditingController();

  bool _isLoading = true;
  String? _error;
  MeetClubCardsReport? _report;

  String? _selectedMetricCategory;
  String _searchQuery = '';
  int? _overrideClubId;
  bool _onlyRankEligibleAthletes = false;

  @override
  void initState() {
    super.initState();
    _loadCards();
  }

  @override
  void dispose() {
    _scrollController.dispose();
    _searchController.dispose();
    super.dispose();
  }

  Future<void> _loadCards() async {
    setState(() {
      _isLoading = true;
      _error = null;
    });
    try {
      final report = await widget.repository.getMeetClubCards(
        widget.meetId,
        includeSummary: true,
      );
      if (!mounted) return;
      setState(() {
        _report = report;
        _isLoading = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _error = 'Kulüp başarı kartları alınırken bir sorun oluştu.';
        _isLoading = false;
      });
    }
  }

  bool _isHighlightedClub(ClubCardsEntry entry) {
    if (_overrideClubId != null) {
      return entry.clubId == _overrideClubId;
    }
    if (widget.highlightClubId != null && entry.clubId == widget.highlightClubId) {
      return true;
    }
    return SelectedClubService.instance.matches(entry.clubName, entry.clubId);
  }

  ClubCardsEntry? get _selectedClubEntry {
    final all = _report?.clubs ?? const <ClubCardsEntry>[];
    for (final entry in all) {
      if (_isHighlightedClub(entry)) return entry;
    }
    return null;
  }

  Future<void> _showClubPicker(AppColorPalette palette, List<ClubCardsEntry> allClubs) async {
    FocusManager.instance.primaryFocus?.unfocus();
    String pickerQuery = '';
    final picked = await showModalBottomSheet<ClubCardsEntry>(
      context: context,
      isScrollControlled: true,
      backgroundColor: palette.surface,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
      ),
      builder: (ctx) {
        return StatefulBuilder(
          builder: (ctx, setModalState) {
            final q = StringUtils.toTurkishLower(pickerQuery.trim());
            final filtered = allClubs.where((c) {
              if (q.isEmpty) return true;
              return StringUtils.toTurkishLower(c.clubName).contains(q) ||
                  StringUtils.toTurkishLower(c.province).contains(q);
            }).toList();
            return SafeArea(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(
                  AppSpacing.md,
                  AppSpacing.md,
                  AppSpacing.md,
                  AppSpacing.md,
                ),
                child: SizedBox(
                  height: MediaQuery.sizeOf(ctx).height * 0.65,
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        'Kulüp Seç',
                        style: AppTextStyles.sectionHeader.copyWith(
                          color: palette.textPrimary,
                        ),
                      ),
                      AppSpacing.vSm,
                      TextField(
                        autofocus: false,
                        decoration: InputDecoration(
                          hintText: 'Kulüp veya il ara...',
                          prefixIcon: const Icon(Icons.search_rounded),
                          border: OutlineInputBorder(
                            borderRadius: AppRadius.medium,
                          ),
                          isDense: true,
                        ),
                        onChanged: (v) => setModalState(() => pickerQuery = v),
                      ),
                      AppSpacing.vSm,
                      Expanded(
                        child: ListView.separated(
                          keyboardDismissBehavior:
                              ScrollViewKeyboardDismissBehavior.onDrag,
                          itemCount: filtered.length,
                          separatorBuilder: (_, __) => Divider(height: 1, color: palette.divider),
                          itemBuilder: (_, i) {
                            final c = filtered[i];
                            return ListTile(
                              contentPadding: const EdgeInsets.symmetric(horizontal: AppSpacing.xs),
                              title: Text(
                                StringUtils.toTitleCase(c.clubName),
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: AppTextStyles.clubName.copyWith(
                                  color: palette.textPrimary,
                                  fontWeight: FontWeight.w600,
                                ),
                              ),
                              subtitle: Text(
                                '${c.province.isUsable ? StringUtils.toTitleCase(c.province) : '—'} · ${c.meetAthletes} sporcu · ${c.validStarts} start',
                                style: AppTextStyles.labelMuted.copyWith(
                                  color: palette.textSecondary,
                                ),
                              ),
                              trailing: Icon(Icons.chevron_right_rounded, color: palette.textMuted),
                              onTap: () => Navigator.of(ctx).pop(c),
                            );
                          },
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            );
          },
        );
      },
    );
    if (picked != null && mounted) {
      setState(() {
        _overrideClubId = picked.clubId;
        _searchController.clear();
        _searchQuery = '';
      });
    }
  }

  void _openClubDetail(ClubCardsEntry entry) {
    FocusManager.instance.primaryFocus?.unfocus();
    Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => ClubDetailScreen(
          clubId: entry.clubId,
          clubName: entry.clubName,
          repository: widget.repository,
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;

    return PrimaryScrollController(
      controller: _scrollController,
      child: Scaffold(
        backgroundColor: palette.background,
        body: AmbientBackground(
          child: ResponsiveCenter(
            maxWidth: 1040,
            child: Column(
              children: [
                SafeArea(
                  bottom: false,
                  child: BrandHeaderBar(
                    subtitle: 'Adil Kulüp Başarı Kartları',
                    padding: const EdgeInsets.fromLTRB(
                      AppSpacing.md,
                      AppSpacing.sm,
                      AppSpacing.md,
                      AppSpacing.sm,
                    ),
                    actions: [
                      GestureDetector(
                        behavior: HitTestBehavior.opaque,
                        onTap: () {
                          FocusManager.instance.primaryFocus?.unfocus();
                          ClubCardsMetricGuideSheet.show(context);
                        },
                        child: Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: AppSpacing.s12,
                            vertical: AppSpacing.sm,
                          ),
                          decoration: BoxDecoration(
                            color: palette.surface,
                            borderRadius: AppRadius.buttonRadius,
                            border: Border.all(color: palette.border),
                          ),
                          child: Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Icon(
                                Icons.help_outline_rounded,
                                size: 16,
                                color: palette.primary,
                              ),
                              AppSpacing.hXs,
                              Text(
                                'Metrik Rehberi',
                                style: AppTextStyles.badge.copyWith(
                                  color: palette.textPrimary,
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
                Expanded(child: _buildBody(palette)),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildBody(AppColorPalette palette) {
    if (_isLoading) {
      return ListView(
        controller: _scrollController,
        padding: EdgeInsets.fromLTRB(
          AppSpacing.md,
          AppSpacing.sm,
          AppSpacing.md,
          BottomPadding.of(context, minimum: AppSpacing.xl),
        ),
        children: const [
          AppSkeleton.card(height: 112),
          AppSpacing.vMd,
          AppSkeleton.card(height: 220),
          AppSpacing.v12,
          AppSkeleton.card(height: 220),
        ],
      );
    }

    if (_error != null || _report == null) {
      return EmptyStateWidget(
        icon: Icons.workspace_premium_outlined,
        title: 'Başarı kartları yüklenemedi',
        message: _error ?? 'Bağlantınızı kontrol edip tekrar deneyin.',
        actionText: 'Tekrar Dene',
        onAction: _loadCards,
      );
    }

    final report = _report!;
    final selectedClub = _selectedClubEntry;

    return RefreshIndicator(
      color: palette.primary,
      onRefresh: _loadCards,
      child: Scrollbar(
        controller: _scrollController,
        child: ListView(
          controller: _scrollController,
          keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
          padding: EdgeInsets.only(
            top: AppSpacing.xs,
            bottom: BottomPadding.of(context, minimum: AppSpacing.xl),
          ),
          children: [
            // 1. Müsabaka Analiz Özet Paneli
            Padding(
              padding: AppSpacing.horizontalPadding,
              child: _buildMeetSummaryHeader(palette, report.meet),
            ),
            AppSpacing.vMd,

            if (selectedClub == null)
              Padding(
                padding: AppSpacing.horizontalPadding,
                child: EmptyStateWidget(
                  icon: Icons.groups_outlined,
                  title: 'Seçili kulüp bu yarışta bulunamadı',
                  message:
                      'Yalnızca seçili kulübün metrikleri ve sporcu detayları gösterilir. İncelemek istediğiniz kulübü seçin.',
                  actionText: 'Kulüp Seç',
                  onAction: () => _showClubPicker(palette, report.clubs),
                ),
              )
            else ...[
              // 2. Seçili Kulüp Bilgi & Değiştirme Başlığı
              Padding(
                padding: AppSpacing.horizontalPadding,
                child: _buildSelectedClubHeader(palette, selectedClub, report.clubs),
              ),
              AppSpacing.vMd,

              // 3. Seçili Kulüp Metrik Kartı (Diğer kulüpler gösterilmez)
              Padding(
                padding: AppSpacing.horizontalPadding,
                child: const SectionHeader(title: 'Seçili Kulüp Metrikleri'),
              ),
              AppSpacing.vSm,
              Padding(
                padding: AppSpacing.horizontalPadding,
                child: ClubUnifiedCardWidget(
                  entry: selectedClub,
                  repository: widget.repository,
                  showClubHeader: false,
                  highlightAsMyClub: true,
                  activeMetricCategory: _selectedMetricCategory,
                  onClubTap: () => _openClubDetail(selectedClub),
                ),
              ),
              AppSpacing.vMd,

              // 4. Seçili Kulüp Sporcuları ve Ayrıntılı Gelişim Bilgileri
              Padding(
                padding: AppSpacing.horizontalPadding,
                child: _buildSelectedClubAthletesSection(palette, selectedClub),
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _buildMeetSummaryHeader(
    AppColorPalette palette,
    ClubCardsMeetMeta meet,
  ) {
    final title = meet.name.isUsable
        ? StringUtils.toTitleCase(meet.name)
        : StringUtils.toTitleCase(widget.meetName);
    final subtitleParts = <String>[
      if (meet.city.isUsable) StringUtils.toTitleCase(meet.city),
      if (meet.startDate.isUsable) meet.startDate,
      if (meet.courseLabel.isUsable) meet.courseLabel,
      if (meet.ageScopeLabel.isUsable) 'Yaş: ${meet.ageScopeLabel}',
    ];

    return SoftGlassPanel(
      level: 1,
      borderRadius: AppRadius.cardRadius,
      padding: AppSpacing.cardPadding,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            title,
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            style: AppTextStyles.raceTitle.copyWith(
              color: palette.textPrimary,
              fontWeight: FontWeight.w700,
            ),
          ),
          if (subtitleParts.isNotEmpty) ...[
            AppSpacing.vXs,
            Text(
              subtitleParts.join(' · '),
              style: AppTextStyles.clubName.copyWith(
                color: palette.textSecondary,
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
            ),
          ],
          AppSpacing.v12,
          Row(
            children: [
              Expanded(
                child: _HeaderKpi(
                  label: 'Sıralamalı Kulüp',
                  value: meet.eligibleClubs.humanizedCount(),
                  color: palette.statusSuccess,
                  palette: palette,
                ),
              ),
              AppSpacing.hSm,
              Expanded(
                child: _HeaderKpi(
                  label: 'Takım Özeti (<8)',
                  value: meet.summaryOnlyClubs.humanizedCount(),
                  color: palette.primary,
                  palette: palette,
                ),
              ),
              AppSpacing.hSm,
              Expanded(
                child: _HeaderKpi(
                  label: 'Geçerli Start',
                  value: meet.validStarts.humanizedCount(),
                  color: palette.accent,
                  palette: palette,
                ),
              ),
            ],
          ),
          if (meet.isAgeRestricted && meet.ageScopeNote.isUsable) ...[
            AppSpacing.v12,
            Container(
              width: double.infinity,
              padding: const EdgeInsets.symmetric(
                horizontal: AppSpacing.s12,
                vertical: AppSpacing.sm,
              ),
              decoration: BoxDecoration(
                color: palette.infoCyan.withValues(alpha: 0.10),
                borderRadius: AppRadius.medium,
                border: Border.all(
                  color: palette.infoCyan.withValues(alpha: 0.30),
                ),
              ),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Icon(
                    Icons.cake_outlined,
                    size: 15,
                    color: palette.infoCyan,
                  ),
                  AppSpacing.hSm,
                  Expanded(
                    child: Text(
                      meet.ageScopeNote,
                      style: AppTextStyles.labelMuted.copyWith(
                        color: palette.textSecondary,
                        height: 1.38,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ],
          if (meet.leagueBasis.isUsable) ...[
            AppSpacing.vSm,
            Text(
              'Lig tanımı: ${meet.leagueBasis}.',
              style: AppTextStyles.labelMuted.copyWith(
                color: palette.textMuted,
                height: 1.35,
              ),
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildSelectedClubHeader(
    AppColorPalette palette,
    ClubCardsEntry club,
    List<ClubCardsEntry> allClubs,
  ) {
    final displayClub = StringUtils.toTitleCase(club.clubName.orPlaceholder());
    final displayProvince = club.province.isUsable
        ? StringUtils.toTitleCase(club.province)
        : '—';
    return SoftGlassPanel(
      level: 2,
      borderRadius: AppRadius.cardRadius,
      borderColor: palette.primary.withValues(alpha: 0.35),
      padding: AppSpacing.cardPadding,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      displayClub,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: AppTextStyles.clubName.copyWith(
                        color: palette.textPrimary,
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                    AppSpacing.vXs,
                    Text(
                      '$displayProvince · ${club.league.name} (${club.league.rangeLabel})',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: AppTextStyles.labelMuted.copyWith(
                        color: palette.textSecondary,
                      ),
                    ),
                  ],
                ),
              ),
              AppSpacing.hSm,
              OutlinedButton.icon(
                onPressed: () => _showClubPicker(palette, allClubs),
                icon: const Icon(Icons.swap_horiz_rounded, size: 16),
                label: const Text('Değiştir'),
              ),
            ],
          ),
          AppSpacing.v12,
          Row(
            children: [
              Expanded(
                child: _HeaderKpi(
                  label: 'Yarış Sporcusu',
                  value: club.meetAthletes.humanizedCount(),
                  color: palette.primary,
                  palette: palette,
                ),
              ),
              AppSpacing.hSm,
              Expanded(
                child: _HeaderKpi(
                  label: 'Geçerli Start',
                  value: club.validStarts.humanizedCount(),
                  color: palette.infoCyan,
                  palette: palette,
                ),
              ),
              AppSpacing.hSm,
              Expanded(
                child: _HeaderKpi(
                  label: '180g Aktif',
                  value: club.eligibleActiveAthletes180d.humanizedCount(),
                  color: palette.statusSuccess,
                  palette: palette,
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildSelectedClubAthletesSection(
    AppColorPalette palette,
    ClubCardsEntry club,
  ) {
    final q = StringUtils.toTurkishLower(_searchQuery.trim());
    final allAthletes = club.athletes;
    final filtered = allAthletes.where((a) {
      if (_onlyRankEligibleAthletes && !a.rankEligible) return false;
      if (q.isNotEmpty) {
        final nameMatch = StringUtils.toTurkishLower(a.athleteName).contains(q);
        final evMatch = StringUtils.toTurkishLower(a.bestEvent).contains(q);
        if (!nameMatch && !evMatch) return false;
      }
      return true;
    }).toList();

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SectionHeader(
          title: 'Kulüp Sporcuları ve Gelişim (${filtered.length}/${allAthletes.length})',
        ),
        AppSpacing.vSm,
        Container(
          padding: const EdgeInsets.symmetric(horizontal: AppSpacing.s12),
          decoration: BoxDecoration(
            color: palette.surface,
            borderRadius: AppRadius.medium,
            border: Border.all(color: palette.border),
          ),
          child: Row(
            children: [
              Icon(Icons.search_rounded, size: 18, color: palette.textMuted),
              AppSpacing.hSm,
              Expanded(
                child: TextField(
                  controller: _searchController,
                  onChanged: (v) => setState(() => _searchQuery = v),
                  style: AppTextStyles.athleteName.copyWith(color: palette.textPrimary),
                  decoration: InputDecoration(
                    hintText: 'Sporcu adı veya branş ara...',
                    hintStyle: AppTextStyles.labelMuted.copyWith(color: palette.textMuted),
                    border: InputBorder.none,
                    isDense: true,
                    contentPadding: const EdgeInsets.symmetric(vertical: 11),
                  ),
                ),
              ),
              if (_searchQuery.isNotEmpty)
                GestureDetector(
                  behavior: HitTestBehavior.opaque,
                  onTap: () {
                    _searchController.clear();
                    setState(() => _searchQuery = '');
                  },
                  child: Icon(Icons.close_rounded, size: 18, color: palette.textMuted),
                ),
            ],
          ),
        ),
        AppSpacing.vSm,
        ModernFilterChip(
          label: 'Yalnızca yeterli yarışı olan sporcular',
          isSelected: _onlyRankEligibleAthletes,
          onTap: () => setState(
            () => _onlyRankEligibleAthletes = !_onlyRankEligibleAthletes,
          ),
        ),
        AppSpacing.v12,
        if (filtered.isEmpty)
          EmptyStateWidget(
            icon: Icons.person_search_outlined,
            title: 'Sporcu bulunamadı',
            message: 'Arama veya veri yeterliliği filtresini temizleyin.',
            actionText: 'Filtreyi Sıfırla',
            onAction: () {
              _searchController.clear();
              setState(() {
                _searchQuery = '';
                _onlyRankEligibleAthletes = false;
              });
            },
          )
        else
          for (final ath in filtered) ...[
            _AthleteDetailRowCard(
              athlete: ath,
              palette: palette,
              onTap: () => AthleteDevelopmentSheet.show(
                context,
                athlete: ath,
                clubName: club.clubName,
                repository: widget.repository,
              ),
            ),
            AppSpacing.vSm,
          ],
      ],
    );
  }
}

class _AthleteDetailRowCard extends StatelessWidget {
  final MeetClubAthleteDetail athlete;
  final AppColorPalette palette;
  final VoidCallback? onTap;

  const _AthleteDetailRowCard({
    required this.athlete,
    required this.palette,
    this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final hasScore = athlete.devScore != null;
    final devVal = athlete.devScore ?? 0.0;
    final idxVal = athlete.devIndex50 ?? (50.0 + 40.0 * devVal).clamp(1.0, 99.0);
    final pct = athlete.devPercentile;
    final topPct = pct != null ? (100.0 - pct).clamp(1.0, 99.0) : null;
    final devStatus = AthleteDevStatus.resolve(athlete.devScore);
    final statusLabel = devStatus.label;
    final scoreColor = !hasScore
        ? palette.textMuted
        : (devStatus.tone >= 1
            ? palette.statusSuccess
            : (devStatus.tone == 0
                ? palette.infoCyan
                : (devStatus.tone == -1
                    ? palette.statusWarning
                    : palette.statusDanger)));
    final relPct = athlete.reliabilityScore != null
        ? (athlete.reliabilityScore! * 100).toStringAsFixed(0)
        : null;
    final relText = athlete.reliabilityLabel == 'high'
        ? 'Yüksek Güven'
        : (athlete.reliabilityLabel == 'medium'
            ? 'Orta Güven'
            : (athlete.reliabilityLabel == 'low' ? 'Az Veri' : 'Yetersiz Veri'));
    final relColor = athlete.reliabilityLabel == 'high'
        ? palette.statusSuccess
        : (athlete.reliabilityLabel == 'medium'
            ? palette.infoCyan
            : palette.textMuted);

    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: onTap,
      child: SoftGlassPanel(
        level: 1,
        borderRadius: AppRadius.medium,
        borderColor: palette.border,
        padding: const EdgeInsets.all(AppSpacing.s12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        StringUtils.toTitleCase(athlete.athleteName.orPlaceholder()),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: AppTextStyles.athleteName.copyWith(
                          color: palette.textPrimary,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        '${athlete.age != null ? '${athlete.age} yaş · ' : ''}${athlete.startsInMeet} start · En iyi: ${athlete.bestEvent}${athlete.bestTime != null ? ' (${athlete.bestTime})' : ''}',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: AppTextStyles.labelMuted.copyWith(
                          fontSize: 11.5,
                          color: palette.textSecondary,
                        ),
                      ),
                    ],
                  ),
                ),
                AppSpacing.hSm,
                Column(
                  crossAxisAlignment: CrossAxisAlignment.end,
                  children: [
                    Text(
                      hasScore ? '${idxVal.toStringAsFixed(0)} / 100' : '—',
                      style: AppTextStyles.officialTime.copyWith(
                        fontFamily: AppTextStyles.monoFontFamily,
                        fontSize: 15,
                        fontWeight: FontWeight.w800,
                        color: scoreColor,
                      ),
                    ),
                    Text(
                      pct != null && pct >= 50.0
                          ? '$statusLabel · En İyi %${topPct!.toStringAsFixed(0)}'
                          : (pct != null
                              ? '$statusLabel · %${pct.toStringAsFixed(0)} dilim'
                              : statusLabel),
                      style: AppTextStyles.labelMuted.copyWith(
                        fontSize: 10.5,
                        fontWeight: FontWeight.w700,
                        color: scoreColor,
                      ),
                    ),
                  ],
                ),
                AppSpacing.hXs,
                Icon(Icons.chevron_right_rounded, size: 18, color: palette.textMuted),
              ],
            ),
            if (hasScore) ...[
              AppSpacing.vSm,
              Wrap(
                spacing: AppSpacing.sm,
                runSpacing: AppSpacing.xs,
                children: [
                  if (relPct != null)
                    Container(
                      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                      decoration: BoxDecoration(
                        color: relColor.withValues(alpha: 0.12),
                        borderRadius: AppRadius.chipRadius,
                      ),
                      child: Text(
                        '$relText (%$relPct)',
                        style: AppTextStyles.labelMuted.copyWith(
                          fontSize: 10.5,
                          fontWeight: FontWeight.w700,
                          color: relColor,
                        ),
                      ),
                    ),
                  if (athlete.ciLow != null && athlete.ciHigh != null)
                    Container(
                      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                      decoration: BoxDecoration(
                        color: palette.surface,
                        borderRadius: AppRadius.chipRadius,
                        border: Border.all(color: palette.border),
                      ),
                      child: Text(
                        'Puan Aralığı: ${(50.0 + 40.0 * athlete.ciLow!).clamp(1.0, 99.0).toStringAsFixed(0)}–${(50.0 + 40.0 * athlete.ciHigh!).clamp(1.0, 99.0).toStringAsFixed(0)}',
                        style: AppTextStyles.labelMuted.copyWith(
                          fontSize: 10.5,
                          color: palette.textSecondary,
                        ),
                      ),
                    ),
                  if (athlete.cal1Pred != null)
                    Container(
                      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                      decoration: BoxDecoration(
                        color: palette.infoCyan.withValues(alpha: 0.10),
                        borderRadius: AppRadius.chipRadius,
                      ),
                      child: Text(
                        athlete.cal1Pred! >= 0.02
                            ? 'Gelecek Dönem: Hızlanma'
                            : (athlete.cal1Pred! <= -0.02
                                ? 'Gelecek Dönem: Takip'
                                : 'Gelecek Dönem: Dengeli'),
                        style: AppTextStyles.labelMuted.copyWith(
                          fontSize: 10.5,
                          fontWeight: FontWeight.w600,
                          color: palette.infoCyan,
                        ),
                      ),
                    ),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _HeaderKpi extends StatelessWidget {
  final String label;
  final String value;
  final Color color;
  final AppColorPalette palette;

  const _HeaderKpi({
    required this.label,
    required this.value,
    required this.color,
    required this.palette,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.sm,
        vertical: AppSpacing.sm,
      ),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.10),
        borderRadius: AppRadius.medium,
        border: Border.all(color: color.withValues(alpha: 0.28)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            value,
            style: AppTextStyles.officialTime.copyWith(
              fontFamily: AppTextStyles.monoFontFamily,
              fontSize: 16,
              fontWeight: FontWeight.w800,
              color: color,
            ),
          ),
          const SizedBox(height: 2),
          Text(
            label,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: AppTextStyles.labelMuted.copyWith(
              fontSize: 10.5,
              color: palette.textSecondary,
            ),
          ),
        ],
      ),
    );
  }
}
