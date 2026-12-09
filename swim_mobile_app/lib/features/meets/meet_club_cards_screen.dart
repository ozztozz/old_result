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

  String _selectedLeague = 'all'; // 'all' | 'gelisim' | 'yukselen' | 'elit'
  String? _selectedMetricCategory;
  bool _includeSummary = true;
  String _searchQuery = '';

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
        if (_selectedLeague != 'all' &&
            !report.leagueSummary.containsKey(_selectedLeague)) {
          _selectedLeague = 'all';
        }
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
    if (widget.highlightClubId != null && entry.clubId == widget.highlightClubId) {
      return true;
    }
    return SelectedClubService.instance.matches(entry.clubName, entry.clubId);
  }

  MeetMetricSummary? get _activeMetricSummary {
    final cat = _selectedMetricCategory;
    if (cat == null) return null;
    final summaries = _report?.metricSummaries ?? const <MeetMetricSummary>[];
    for (final s in summaries) {
      if (s.category == cat) return s;
    }
    return null;
  }

  List<ClubCardsEntry> get _filteredClubs {
    final all = _report?.clubs ?? const <ClubCardsEntry>[];
    final q = StringUtils.toTurkishLower(_searchQuery.trim());
    final activeCat = _selectedMetricCategory;
    final filtered = all.where((entry) {
      if (activeCat != null) {
        if (entry.metricByCategory(activeCat) == null) return false;
      } else if (!_includeSummary && !entry.eligibleForRanking) {
        return false;
      }
      if (_selectedLeague != 'all' && entry.league.code != _selectedLeague) {
        return false;
      }
      if (q.isNotEmpty) {
        final nameMatch =
            StringUtils.toTurkishLower(entry.clubName).contains(q);
        final provMatch =
            StringUtils.toTurkishLower(entry.province).contains(q);
        final catMatch = entry.achievementCards.any(
              (c) => StringUtils.toTurkishLower(c.title).contains(q),
            ) ||
            entry.unifiedMetrics.any(
              (m) => StringUtils.toTurkishLower(m.title).contains(q),
            );
        if (!nameMatch && !provMatch && !catMatch) return false;
      }
      return true;
    }).toList();

    // Kullanıcının seçili/vurgulanan kulübünü başa sabitle; metrik seçiliyse o metriğe göre sırala
    filtered.sort((a, b) {
      final aPin = _isHighlightedClub(a) ? 0 : 1;
      final bPin = _isHighlightedClub(b) ? 0 : 1;
      if (aPin != bPin) return aPin.compareTo(bPin);
      if (activeCat != null) {
        final rowA = a.metricByCategory(activeCat);
        final rowB = b.metricByCategory(activeCat);
        if (rowA != null && rowB != null) {
          final rankA = rowA.rankings['turkiye_genel']?.rank ??
              rowA.activeRank.rank;
          final rankB = rowB.rankings['turkiye_genel']?.rank ??
              rowB.activeRank.rank;
          if (rankA != null && rankB != null && rankA != rankB) {
            return rankA.compareTo(rankB);
          }
          final scoreA = rowA.ciLowerBound ?? rowA.rawValue ?? -1e9;
          final scoreB = rowB.ciLowerBound ?? rowB.rawValue ?? -1e9;
          if (scoreA != scoreB) return scoreB.compareTo(scoreA);
          return rowB.n.compareTo(rowA.n);
        }
      }
      return 0;
    });
    return filtered;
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
                        onTap: () => ClubCardsMetricGuideSheet.show(context),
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
    final clubs = _filteredClubs;
    final activeMetricSummary = _activeMetricSummary;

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

            // 2. Yarışın Metrik Özeti (Her metrik için yarış geneli özet + lider kulüp)
            if (report.metricSummaries.isNotEmpty) ...[
              AppSpacing.vMd,
              Padding(
                padding: AppSpacing.horizontalPadding,
                child: Row(
                  children: [
                    const Expanded(
                      child: SectionHeader(title: 'Yarışın Metrik Özeti'),
                    ),
                    Text(
                      'Sıralamak için dokun',
                      style: AppTextStyles.labelMuted.copyWith(
                        fontSize: 11,
                        color: palette.textMuted,
                      ),
                    ),
                  ],
                ),
              ),
              AppSpacing.vSm,
              _buildMeetMetricSummariesStrip(report.metricSummaries),
            ],
            AppSpacing.vMd,

            // 3. Kenardan kenara yatay Lig Filtre Çubuğu
            _buildLeagueFilterBar(palette, report),
            AppSpacing.v12,

            // 4. Kulüp / İl Arama + Takım Özeti Gösterim Çipi
            Padding(
              padding: AppSpacing.horizontalPadding,
              child: _buildSearchAndToggle(palette),
            ),
            AppSpacing.vMd,

            // 5. Aktif Metrik Sıralama Şeridi (eğer bir metrik özetine dokunulduysa)
            if (activeMetricSummary != null) ...[
              Padding(
                padding: AppSpacing.horizontalPadding,
                child: _buildActiveMetricFilterBanner(
                  palette,
                  activeMetricSummary,
                ),
              ),
              AppSpacing.v12,
            ],

            // 6. Sonuç Başlığı
            Padding(
              padding: AppSpacing.horizontalPadding,
              child: SectionHeader(
                title: 'Takım Kartları (${clubs.length.humanizedCount()})',
              ),
            ),
            AppSpacing.vSm,

            // 7. Takım Bazında Tekleşmiş Kulüp Kartları Listesi
            if (clubs.isEmpty)
              Padding(
                padding: AppSpacing.horizontalPadding,
                child: EmptyStateWidget(
                  icon: Icons.filter_alt_off_rounded,
                  title: 'Bu filtrede takım kartı bulunamadı',
                  message:
                      'Metrik, lig filtresini veya arama metnini değiştirerek tekrar deneyin.',
                  actionText: 'Filtreleri Sıfırla',
                  onAction: () {
                    _searchController.clear();
                    setState(() {
                      _selectedLeague = 'all';
                      _selectedMetricCategory = null;
                      _includeSummary = true;
                      _searchQuery = '';
                    });
                  },
                ),
              )
            else
              for (final entry in clubs)
                Padding(
                  padding: const EdgeInsets.fromLTRB(
                    AppSpacing.md,
                    0,
                    AppSpacing.md,
                    AppSpacing.s12,
                  ),
                  child: ClubUnifiedCardWidget(
                    entry: entry,
                    repository: widget.repository,
                    showClubHeader: true,
                    highlightAsMyClub: _isHighlightedClub(entry),
                    activeMetricCategory: _selectedMetricCategory,
                    onClubTap: () => _openClubDetail(entry),
                  ),
                ),
          ],
        ),
      ),
    );
  }

  Widget _buildMeetMetricSummariesStrip(List<MeetMetricSummary> summaries) {
    return SizedBox(
      height: 186,
      child: ListView.separated(
        scrollDirection: Axis.horizontal,
        padding: AppSpacing.horizontalPadding,
        itemCount: summaries.length,
        separatorBuilder: (_, __) => AppSpacing.hSm,
        itemBuilder: (_, index) {
          final summary = summaries[index];
          final isSelected = _selectedMetricCategory == summary.category;
          return MeetMetricSummaryTile(
            summary: summary,
            isSelected: isSelected,
            onTap: () {
              setState(() {
                _selectedMetricCategory =
                    isSelected ? null : summary.category;
              });
            },
          );
        },
      ),
    );
  }

  Widget _buildActiveMetricFilterBanner(
    AppColorPalette palette,
    MeetMetricSummary summary,
  ) {
    final accent = clubCardCategoryColor(palette, summary.category);
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.s12,
        vertical: AppSpacing.sm,
      ),
      decoration: BoxDecoration(
        color: accent.withValues(alpha: 0.12),
        borderRadius: AppRadius.medium,
        border: Border.all(color: accent.withValues(alpha: 0.40)),
      ),
      child: Row(
        children: [
          Icon(Icons.sort_rounded, size: 16, color: accent),
          AppSpacing.hSm,
          Expanded(
            child: Text(
              'Sıralama: ${summary.code} · ${summary.title}',
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: AppTextStyles.badge.copyWith(
                color: palette.textPrimary,
                fontWeight: FontWeight.w700,
              ),
            ),
          ),
          AppSpacing.hSm,
          GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTap: () => setState(() => _selectedMetricCategory = null),
            child: Container(
              padding: const EdgeInsets.symmetric(
                horizontal: AppSpacing.sm,
                vertical: AppSpacing.xs,
              ),
              decoration: BoxDecoration(
                color: palette.surface,
                borderRadius: AppRadius.chipRadius,
                border: Border.all(color: palette.border),
              ),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(
                    'Temizle',
                    style: AppTextStyles.labelMuted.copyWith(
                      fontWeight: FontWeight.w700,
                      color: palette.textPrimary,
                    ),
                  ),
                  AppSpacing.hXs,
                  Icon(
                    Icons.close_rounded,
                    size: 13,
                    color: palette.textSecondary,
                  ),
                ],
              ),
            ),
          ),
        ],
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

  Widget _buildLeagueFilterBar(
    AppColorPalette palette,
    MeetClubCardsReport report,
  ) {
    final buckets = report.leagueSummary.values.toList();
    if (buckets.length <= 1) {
      return const SizedBox.shrink();
    }

    final items = <(String, String)>[
      ('all', 'Tümü (${report.meet.totalClubs})'),
      for (final bucket in buckets)
        (
          bucket.code,
          bucket.rangeLabel.isUsable
              ? '${bucket.displayShortName} · ${bucket.rangeLabel} (${bucket.totalClubs})'
              : '${bucket.displayShortName} (${bucket.totalClubs})',
        ),
    ];

    return SizedBox(
      height: 40,
      child: ListView.separated(
        scrollDirection: Axis.horizontal,
        padding: AppSpacing.horizontalPadding,
        itemCount: items.length,
        separatorBuilder: (_, __) => AppSpacing.hSm,
        itemBuilder: (_, index) {
          final (code, label) = items[index];
          return ModernFilterChip(
            label: label,
            isSelected: _selectedLeague == code,
            onTap: () => setState(() => _selectedLeague = code),
          );
        },
      ),
    );
  }

  Widget _buildSearchAndToggle(AppColorPalette palette) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SoftGlassPanel(
          level: 3,
          borderRadius: AppRadius.inputRadius,
          padding: const EdgeInsets.symmetric(
            horizontal: AppSpacing.s12,
            vertical: AppSpacing.xs,
          ),
          child: Row(
            children: [
              Icon(Icons.search_rounded, size: 18, color: palette.textMuted),
              AppSpacing.hSm,
              Expanded(
                child: TextField(
                  controller: _searchController,
                  autocorrect: false,
                  textInputAction: TextInputAction.search,
                  style: AppTextStyles.athleteName.copyWith(
                    fontSize: 13.5,
                    color: palette.textPrimary,
                  ),
                  decoration: InputDecoration(
                    hintText: 'Kulüp, il veya kategori ara…',
                    hintStyle: AppTextStyles.categorySeries.copyWith(
                      color: palette.textMuted,
                    ),
                    border: InputBorder.none,
                    enabledBorder: InputBorder.none,
                    focusedBorder: InputBorder.none,
                    isDense: true,
                    contentPadding: const EdgeInsets.symmetric(
                      vertical: AppSpacing.sm,
                    ),
                  ),
                  onChanged: (value) => setState(() => _searchQuery = value),
                ),
              ),
              if (_searchQuery.isNotEmpty)
                IconButton(
                  tooltip: 'Temizle',
                  padding: EdgeInsets.zero,
                  constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
                  onPressed: () {
                    _searchController.clear();
                    setState(() => _searchQuery = '');
                  },
                  icon: Icon(
                    Icons.close_rounded,
                    size: 16,
                    color: palette.textSecondary,
                  ),
                ),
            ],
          ),
        ),
        AppSpacing.vSm,
        ModernFilterChip(
          label: 'Min. 8 start altı takım özetlerini göster',
          isSelected: _includeSummary,
          onTap: () => setState(() => _includeSummary = !_includeSummary),
        ),
      ],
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
