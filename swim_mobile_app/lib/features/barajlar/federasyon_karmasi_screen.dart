import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../core/components/empty_state_widget.dart';
import '../../core/components/soft_glass_panel.dart';
import '../../core/services/selected_athlete_service.dart';
import '../../core/theme/tokens/tokens.dart';
import '../../core/utils/string_utils.dart';
import '../../data/repositories/swim_repository.dart';
import '../../shared/widgets/app_page_shell.dart';
import '../../shared/widgets/modern_segmented_tab_bar.dart';
import '../athletes/athlete_profile_screen.dart';

const String _tyfCriteriaPdfUrl =
    'https://dosya.tyf.gov.tr/public/upload/0/2026-12/2027-FEDERASYON-KARMASI-13-16-YAS-TAKIM-SECILME-KRITERLERI-Revize-07-12-2026.pdf';

class FederasyonKarmasiScreen extends StatefulWidget {
  final SwimRepository repository;
  final int? initialAthleteId;
  final int? initialBirthYear;
  final String? initialGender;

  const FederasyonKarmasiScreen({
    super.key,
    required this.repository,
    this.initialAthleteId,
    this.initialBirthYear,
    this.initialGender,
  });

  @override
  State<FederasyonKarmasiScreen> createState() =>
      _FederasyonKarmasiScreenState();
}

class _FederasyonKarmasiScreenState extends State<FederasyonKarmasiScreen>
    with SingleTickerProviderStateMixin {
  late final TabController _tabController;

  int _birthYear = 2014;
  String _gender = 'Kadın';
  String _mode = 'simulation'; // 'simulation' | 'official'
  int _selectedBolge = 0; // 0 = Tümü, 1..6

  bool _isLoadingRankings = true;
  String? _rankingsError;
  Map<String, dynamic> _rankingsData = {};

  int? _focusedAthleteId;
  bool _isLoadingAthlete = false;
  String? _athleteError;
  Map<String, dynamic>? _athleteData;

  @override
  void initState() {
    super.initState();
    _tabController = TabController(length: 3, vsync: this);

    final selBirth =
        widget.initialBirthYear ?? SelectedAthleteService.instance.birthYear;
    if (selBirth != null &&
        (selBirth == 2011 ||
            selBirth == 2012 ||
            selBirth == 2013 ||
            selBirth == 2014)) {
      _birthYear = selBirth;
    }
    if (widget.initialGender == 'Erkek' || widget.initialGender == 'Kadın') {
      _gender = widget.initialGender!;
    }

    _focusedAthleteId =
        widget.initialAthleteId ?? SelectedAthleteService.instance.athleteId;
    if (_focusedAthleteId != null) {
      _tabController.index = 1;
      _loadAthleteScore(_focusedAthleteId!);
    }
    _loadRankings();
  }

  @override
  void dispose() {
    _tabController.dispose();
    super.dispose();
  }

  Future<void> _loadRankings() async {
    setState(() {
      _isLoadingRankings = true;
      _rankingsError = null;
    });
    try {
      final data = await widget.repository.getFederasyonKarmasiRankings(
        birthYear: _birthYear,
        gender: _gender,
        mode: _mode,
        bolge: _selectedBolge == 0 ? null : _selectedBolge,
      );
      if (!mounted) return;
      setState(() {
        _rankingsData = data;
        _isLoadingRankings = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _rankingsError = 'Federasyon Karması sıralaması yüklenemedi.';
        _isLoadingRankings = false;
      });
    }
  }

  Future<void> _loadAthleteScore(int athleteId) async {
    setState(() {
      _focusedAthleteId = athleteId;
      _isLoadingAthlete = true;
      _athleteError = null;
    });
    try {
      final data = await widget.repository.getFederasyonKarmasiAthlete(
        athleteId,
        mode: _mode,
      );
      if (!mounted) return;
      setState(() {
        _athleteData = data;
        _isLoadingAthlete = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _athleteError = 'Sporcu puanı hesaplanamadı.';
        _isLoadingAthlete = false;
      });
    }
  }

  Future<void> _openPdf() async {
    final uri = Uri.tryParse(_tyfCriteriaPdfUrl);
    if (uri != null) {
      await launchUrl(uri, mode: LaunchMode.externalApplication);
    }
  }

  String _safeText(dynamic val, [String fallback = '-']) {
    if (val == null) return fallback;
    final s = val.toString().trim();
    if (s.isEmpty || s.toLowerCase() == 'null') return fallback;
    return s;
  }

  double _bottomPadding(BuildContext context) {
    final viewPad = MediaQuery.viewPaddingOf(context).bottom;
    return viewPad > 24 ? viewPad : 24;
  }

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;
    final officialStatus =
        _rankingsData['official_meets_status'] as Map<String, dynamic>?;
    final hasOfficialResults = officialStatus?['has_official_results'] == true;

    return AppPageShell(
      subtitle: '2027 Federasyon Karması (13–16 Yaş)',
      actions: [
        TextButton.icon(
          onPressed: _openPdf,
          icon: Icon(
            Icons.picture_as_pdf_outlined,
            size: 17,
            color: palette.accent,
          ),
          label: Text(
            'Kriterler',
            style: TextStyle(
              fontFamily: AppTextStyles.fontFamily,
              fontSize: 12.5,
              fontWeight: FontWeight.w700,
              color: palette.accent,
            ),
          ),
        ),
      ],
      body: Column(
        children: [
          _buildFilterHeader(palette),
          if (_mode == 'official' && !hasOfficialResults)
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 4, 16, 4),
              child: SoftGlassPanel(
                level: 2,
                padding:
                    const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                borderRadius: AppRadius.cardRadius,
                child: Row(
                  children: [
                    Icon(Icons.info_outline,
                        size: 18, color: palette.accent),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Text(
                        '17–20 Aralık 2026 ve 14–17 Nisan 2027 seçme yarışları henüz başlamadı. Canlı/resmi sonuçlar eklendikçe burada görünecektir.',
                        style: TextStyle(
                          fontFamily: AppTextStyles.fontFamily,
                          fontSize: 12,
                          color: palette.textSecondary,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 6, 16, 8),
            child: ModernSegmentedTabBar(
              controller: _tabController,
              tabs: const [
                TabItemData(title: 'Sıralama', icon: Icons.leaderboard_outlined),
                TabItemData(title: 'Sporcu Detay', icon: Icons.person_outline),
                TabItemData(title: 'Barajlar', icon: Icons.table_chart_outlined),
              ],
            ),
          ),
          Expanded(
            child: TabBarView(
              controller: _tabController,
              children: [
                _buildRankingsTab(palette),
                _buildAthleteTab(palette),
                _buildThresholdsTab(palette),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildFilterHeader(AppColorPalette palette) {
    const years = [
      (2014, '13 Yaş (2014)'),
      (2013, '14 Yaş (2013)'),
      (2012, '15 Yaş (2012)'),
      (2011, '16 Yaş (2011)'),
    ];

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SizedBox(
          height: 44,
          child: ListView.separated(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: 16),
            itemCount: years.length,
            separatorBuilder: (_, __) => const SizedBox(width: 8),
            itemBuilder: (_, idx) {
              final (y, label) = years[idx];
              final selected = _birthYear == y;
              return _filterChip(
                label: label,
                selected: selected,
                palette: palette,
                onTap: () {
                  if (_birthYear == y) return;
                  HapticFeedback.selectionClick();
                  setState(() => _birthYear = y);
                  _loadRankings();
                },
              );
            },
          ),
        ),
        const SizedBox(height: 6),
        SizedBox(
          height: 42,
          child: ListView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: 16),
            children: [
              _filterChip(
                label: 'Kadın',
                selected: _gender == 'Kadın',
                palette: palette,
                onTap: () {
                  if (_gender == 'Kadın') return;
                  HapticFeedback.selectionClick();
                  setState(() => _gender = 'Kadın');
                  _loadRankings();
                },
              ),
              const SizedBox(width: 8),
              _filterChip(
                label: 'Erkek',
                selected: _gender == 'Erkek',
                palette: palette,
                onTap: () {
                  if (_gender == 'Erkek') return;
                  HapticFeedback.selectionClick();
                  setState(() => _gender = 'Erkek');
                  _loadRankings();
                },
              ),
              const SizedBox(width: 14),
              _filterChip(
                label: 'Simülasyon (50m PB)',
                selected: _mode == 'simulation',
                palette: palette,
                onTap: () {
                  if (_mode == 'simulation') return;
                  HapticFeedback.selectionClick();
                  setState(() => _mode = 'simulation');
                  _loadRankings();
                  if (_focusedAthleteId != null) {
                    _loadAthleteScore(_focusedAthleteId!);
                  }
                },
              ),
              const SizedBox(width: 8),
              _filterChip(
                label: 'Resmi Seçme (Ara \'26 / Nis \'27)',
                selected: _mode == 'official',
                palette: palette,
                onTap: () {
                  if (_mode == 'official') return;
                  HapticFeedback.selectionClick();
                  setState(() => _mode = 'official');
                  _loadRankings();
                  if (_focusedAthleteId != null) {
                    _loadAthleteScore(_focusedAthleteId!);
                  }
                },
              ),
            ],
          ),
        ),
      ],
    );
  }

  Widget _filterChip({
    required String label,
    required bool selected,
    required AppColorPalette palette,
    required VoidCallback onTap,
  }) {
    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: onTap,
      child: ConstrainedBox(
        constraints: const BoxConstraints(minHeight: 40),
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
          decoration: BoxDecoration(
            color: selected
                ? palette.accent.withValues(alpha: 0.18)
                : palette.surface.withValues(alpha: 0.65),
            borderRadius: AppRadius.chipRadius,
            border: Border.all(
              color: selected
                  ? palette.accent
                  : palette.border.withValues(alpha: 0.4),
            ),
          ),
          alignment: Alignment.center,
          child: Text(
            label,
            style: TextStyle(
              fontFamily: AppTextStyles.fontFamily,
              fontSize: 12.5,
              fontWeight: selected ? FontWeight.w700 : FontWeight.w500,
              color: selected ? palette.accent : palette.textSecondary,
            ),
          ),
        ),
      ),
    );
  }

  // ═════════════════════════════════════════════════════════════
  // 1. SEKME: TÜRKİYE & BÖLGE SIRALAMASI
  // ═════════════════════════════════════════════════════════════

  Widget _buildRankingsTab(AppColorPalette palette) {
    final entries =
        (_rankingsData['entries'] as List<dynamic>?) ?? const [];
    final trQuota = _rankingsData['turkey_quota'];
    final totalScored = _rankingsData['total_scored_athletes'] ?? 0;

    return Column(
      children: [
        SizedBox(
          height: 42,
          child: ListView.separated(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: 16),
            itemCount: 7,
            separatorBuilder: (_, __) => const SizedBox(width: 8),
            itemBuilder: (_, idx) {
              final label = idx == 0 ? 'Türkiye Geneli' : '$idx. Bölge';
              return _filterChip(
                label: label,
                selected: _selectedBolge == idx,
                palette: palette,
                onTap: () {
                  if (_selectedBolge == idx) return;
                  HapticFeedback.selectionClick();
                  setState(() => _selectedBolge = idx);
                  _loadRankings();
                },
              );
            },
          ),
        ),
        const SizedBox(height: 8),
        if (!_isLoadingRankings && _rankingsError == null)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16),
            child: Row(
              children: [
                Text(
                  'Toplam $totalScored puanlı sporcu',
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 12,
                    color: palette.textSecondary,
                  ),
                ),
                const Spacer(),
                if (trQuota != null)
                  Text(
                    'TR Kotası: İlk $trQuota',
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 12,
                      fontWeight: FontWeight.w700,
                      color: palette.accent,
                    ),
                  ),
              ],
            ),
          ),
        const SizedBox(height: 6),
        Expanded(
          child: _isLoadingRankings
              ? const Center(child: CircularProgressIndicator())
              : _rankingsError != null
                  ? EmptyStateWidget(
                      icon: Icons.error_outline,
                      title: 'Hata',
                      message: _rankingsError!,
                    )
                  : entries.isEmpty
                      ? EmptyStateWidget(
                          icon: Icons.emoji_events_outlined,
                          title: 'Sonuç Bulunamadı',
                          message: _mode == 'official'
                              ? 'Seçme müsabakaları için henüz puanlı derece bulunmuyor.'
                              : 'Bu yaş ve bölge için puanlı sporcu bulunamadı.',
                        )
                      : Scrollbar(
                          child: ListView.separated(
                            padding: EdgeInsets.fromLTRB(
                                16, 4, 16, _bottomPadding(context)),
                            itemCount: entries.length,
                            separatorBuilder: (_, __) =>
                                const SizedBox(height: 8),
                            itemBuilder: (_, idx) {
                              final row =
                                  entries[idx] as Map<String, dynamic>;
                              return _buildRankingCard(row, palette);
                            },
                          ),
                        ),
        ),
      ],
    );
  }

  Widget _buildRankingCard(
    Map<String, dynamic> row,
    AppColorPalette palette,
  ) {
    final rank = row['display_rank'] ?? row['turkey_rank'] ?? '-';
    final name = StringUtils.toTitleCase(_safeText(row['athlete_name']));
    final club = StringUtils.toTitleCase(_safeText(row['club_name'], 'Ferdi'));
    final city = _safeText(row['city'], '');
    final bolge = row['bolge'];
    final totalPts = row['total_points'] ?? 0;
    final qual = row['qualification_status']?.toString();
    final tie = (row['tiebreaker_points'] as List<dynamic>?) ?? const [];
    final selectedEvents =
        (row['selected_events'] as List<dynamic>?) ?? const [];
    final athleteId = row['athlete_id'] as int?;

    Color? badgeColor;
    String? badgeLabel;
    if (qual == 'TURKEY_QUOTA') {
      badgeColor = palette.statusSuccess;
      badgeLabel = 'TR Kotası';
    } else if (qual == 'REGION_QUOTA') {
      badgeColor = palette.accent;
      badgeLabel = 'Bölge Kotası';
    }

    return SoftGlassPanel(
      level: 2,
      borderRadius: AppRadius.cardRadius,
      padding: const EdgeInsets.all(12),
      child: InkWell(
        onTap: athleteId == null
            ? null
            : () {
                HapticFeedback.selectionClick();
                _loadAthleteScore(athleteId);
                _tabController.animateTo(1);
              },
        borderRadius: AppRadius.cardRadius,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Container(
                  width: 34,
                  height: 34,
                  decoration: BoxDecoration(
                    color: (badgeColor ?? palette.accent)
                        .withValues(alpha: 0.14),
                    borderRadius: BorderRadius.circular(10),
                  ),
                  alignment: Alignment.center,
                  child: Text(
                    '#$rank',
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 12.5,
                      fontWeight: FontWeight.w800,
                      color: badgeColor ?? palette.accent,
                    ),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        name,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          fontFamily: AppTextStyles.fontFamily,
                          fontSize: 14,
                          fontWeight: FontWeight.w700,
                          color: palette.textPrimary,
                        ),
                      ),
                      Text(
                        [
                          club,
                          if (city.isNotEmpty) city,
                          if (bolge != null) '$bolge. Bölge',
                        ].join(' • '),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          fontFamily: AppTextStyles.fontFamily,
                          fontSize: 11.5,
                          color: palette.textSecondary,
                        ),
                      ),
                    ],
                  ),
                ),
                const SizedBox(width: 8),
                Column(
                  crossAxisAlignment: CrossAxisAlignment.end,
                  children: [
                    Text(
                      '$totalPts Puan',
                      style: TextStyle(
                        fontFamily: AppTextStyles.fontFamily,
                        fontSize: 15,
                        fontWeight: FontWeight.w800,
                        color: palette.accent,
                      ),
                    ),
                    if (badgeLabel != null)
                      Container(
                        margin: const EdgeInsets.only(top: 2),
                        padding: const EdgeInsets.symmetric(
                            horizontal: 6, vertical: 2),
                        decoration: BoxDecoration(
                          color: badgeColor!.withValues(alpha: 0.16),
                          borderRadius: BorderRadius.circular(6),
                        ),
                        child: Text(
                          badgeLabel,
                          style: TextStyle(
                            fontFamily: AppTextStyles.fontFamily,
                            fontSize: 10,
                            fontWeight: FontWeight.w700,
                            color: badgeColor,
                          ),
                        ),
                      ),
                  ],
                ),
              ],
            ),
            if (selectedEvents.isNotEmpty) ...[
              const SizedBox(height: 8),
              Wrap(
                spacing: 6,
                runSpacing: 4,
                children: selectedEvents.map((e) {
                  final ev = e as Map<String, dynamic>;
                  return Container(
                    padding:
                        const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                    decoration: BoxDecoration(
                      color: palette.surface.withValues(alpha: 0.6),
                      borderRadius: BorderRadius.circular(8),
                    ),
                    child: Text(
                      '${_safeText(ev['label'])} · ${_safeText(ev['time_formatted'])} (${ev['points']}p)',
                      style: TextStyle(
                        fontFamily: AppTextStyles.fontFamily,
                        fontSize: 11,
                        color: palette.textPrimary,
                      ),
                    ),
                  );
                }).toList(),
              ),
            ],
            if (tie.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: 6),
                child: Text(
                  'Eşitlik bozma (4.+ yarış): ${tie.take(4).join(' / ')}',
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 11,
                    color: palette.textSecondary,
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }

  // ═════════════════════════════════════════════════════════════
  // 2. SEKME: SPORCU DETAY PUANI
  // ═════════════════════════════════════════════════════════════

  Widget _buildAthleteTab(AppColorPalette palette) {
    if (_focusedAthleteId == null) {
      return const EmptyStateWidget(
        icon: Icons.person_search_outlined,
        title: 'Sporcu Seçilmedi',
        message:
            'Sıralama sekmesinden bir sporcuya dokunun veya ana ekrandan sporcu profilinizi seçin.',
      );
    }
    if (_isLoadingAthlete) {
      return const Center(child: CircularProgressIndicator());
    }
    if (_athleteError != null || _athleteData == null) {
      return EmptyStateWidget(
        icon: Icons.error_outline,
        title: 'Hata',
        message: _athleteError ?? 'Sporcu verisi alınamadı.',
      );
    }

    final d = _athleteData!;
    final eligible = d['eligible'] == true;
    final name = StringUtils.toTitleCase(_safeText(d['athlete_name']));
    final club = StringUtils.toTitleCase(_safeText(d['club_name'], 'Ferdi'));
    final bolge = d['bolge'];
    final totalPts = d['total_points'] ?? 0;
    final meetsMin7 = d['meets_region_min_7'] == true;
    final selectedEvents = (d['selected_events'] as List<dynamic>?) ?? const [];
    final allEvents = (d['all_events'] as List<dynamic>?) ?? const [];
    final tie = (d['tiebreaker_points'] as List<dynamic>?) ?? const [];

    return Scrollbar(
      child: ListView(
        padding: EdgeInsets.fromLTRB(16, 4, 16, _bottomPadding(context)),
        children: [
          SoftGlassPanel(
            level: 2,
            borderRadius: AppRadius.cardRadius,
            padding: const EdgeInsets.all(14),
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
                            name,
                            style: TextStyle(
                              fontFamily: AppTextStyles.fontFamily,
                              fontSize: 16,
                              fontWeight: FontWeight.w800,
                              color: palette.textPrimary,
                            ),
                          ),
                          const SizedBox(height: 2),
                          Text(
                            [
                              club,
                              if (d['age_label'] != null)
                                '${d['age_label']} (${d['birth_year']})',
                              if (bolge != null) '$bolge. Bölge',
                            ].join(' • '),
                            style: TextStyle(
                              fontFamily: AppTextStyles.fontFamily,
                              fontSize: 12,
                              color: palette.textSecondary,
                            ),
                          ),
                        ],
                      ),
                    ),
                    IconButton(
                      tooltip: 'Sporcu Profili',
                      onPressed: () {
                        Navigator.push(
                          context,
                          MaterialPageRoute(
                            builder: (_) => AthleteProfileScreen(
                              athleteId: _focusedAthleteId!,
                              athleteName: name,
                              repository: widget.repository,
                            ),
                          ),
                        );
                      },
                      icon: Icon(Icons.open_in_new, color: palette.accent),
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                if (!eligible)
                  Text(
                    _safeText(
                      d['ineligible_reason'],
                      'Bu sporcu 2027 Federasyon Karması (2011–2014) yaş grubunda değil.',
                    ),
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 13,
                      color: palette.statusDanger,
                      fontWeight: FontWeight.w600,
                    ),
                  )
                else ...[
                  Row(
                    children: [
                      _statPill(
                        'En İyi 3 Toplam',
                        '$totalPts / 27',
                        palette.accent,
                        palette,
                      ),
                      const SizedBox(width: 8),
                      _statPill(
                        'Bölge Taban (7+)',
                        meetsMin7 ? 'Geçti' : 'Eksik (${7 - (totalPts as int)}p)',
                        meetsMin7 ? palette.statusSuccess : palette.statusWarning,
                        palette,
                      ),
                    ],
                  ),
                  if (tie.isNotEmpty) ...[
                    const SizedBox(height: 8),
                    Text(
                      'Eşitlik Bozma (4.-5.-6. yarışlar): ${tie.join(', ')}',
                      style: TextStyle(
                        fontFamily: AppTextStyles.fontFamily,
                        fontSize: 11.5,
                        color: palette.textSecondary,
                      ),
                    ),
                  ],
                ],
              ],
            ),
          ),
          if (eligible) ...[
            const SizedBox(height: 14),
            Text(
              'Seçilen En İyi 3 Yarış (Maks. 1×50m, Maks. 1×800/1500m)',
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 12.5,
                fontWeight: FontWeight.w700,
                color: palette.textSecondary,
              ),
            ),
            const SizedBox(height: 8),
            if (selectedEvents.isEmpty)
              SoftGlassPanel(
                level: 1,
                borderRadius: AppRadius.cardRadius,
                padding: const EdgeInsets.all(12),
                child: Text(
                  _mode == 'official'
                      ? 'Seçme yarışlarında henüz puan getiren derece yok.'
                      : 'Henüz 1 puan barajını geçen 50m derecesi bulunmuyor.',
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 12.5,
                    color: palette.textSecondary,
                  ),
                ),
              )
            else
              ...selectedEvents.map((e) {
                final ev = e as Map<String, dynamic>;
                return Padding(
                  padding: const EdgeInsets.only(bottom: 8),
                  child: _buildEventScoreRow(ev, palette, highlight: true),
                );
              }),
            const SizedBox(height: 12),
            Text(
              'Tüm Branşlar (17 Branş)',
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 12.5,
                fontWeight: FontWeight.w700,
                color: palette.textSecondary,
              ),
            ),
            const SizedBox(height: 8),
            ...allEvents.map((e) {
              final ev = e as Map<String, dynamic>;
              return Padding(
                padding: const EdgeInsets.only(bottom: 6),
                child: _buildEventScoreRow(ev, palette),
              );
            }),
          ],
        ],
      ),
    );
  }

  Widget _statPill(
    String label,
    String value,
    Color color,
    AppColorPalette palette,
  ) {
    return Expanded(
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
        decoration: BoxDecoration(
          color: color.withValues(alpha: 0.12),
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: color.withValues(alpha: 0.35)),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              label,
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 11,
                color: palette.textSecondary,
              ),
            ),
            const SizedBox(height: 2),
            Text(
              value,
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 15,
                fontWeight: FontWeight.w800,
                color: color,
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildEventScoreRow(
    Map<String, dynamic> ev,
    AppColorPalette palette, {
    bool highlight = false,
  }) {
    final pts = (ev['points'] as num?)?.toInt() ?? 0;
    final isSelected = ev['selected'] == true;
    final nextPts = ev['next_points'];
    final nextTarget = _safeText(ev['next_target_formatted'], '');
    final diffCs = (ev['diff_to_next_cs'] as num?)?.toInt();

    String hintText = '1p Barajı: ${_safeText(ev['one_point_formatted'])}';
    if (pts == 9) {
      hintText = 'Maksimum 9 puan!';
    } else if (nextPts != null && nextTarget.isNotEmpty) {
      if (diffCs != null && diffCs > 0) {
        final secStr = (diffCs / 100.0).toStringAsFixed(2);
        hintText = '${nextPts}p ($nextTarget) için -$secStr sn';
      } else {
        hintText = '${nextPts}p barajı: $nextTarget';
      }
    }

    return SoftGlassPanel(
      level: highlight ? 3 : 1,
      borderRadius: AppRadius.cardRadius,
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Text(
                      _safeText(ev['label']),
                      style: TextStyle(
                        fontFamily: AppTextStyles.fontFamily,
                        fontSize: 13.5,
                        fontWeight: FontWeight.w700,
                        color: palette.textPrimary,
                      ),
                    ),
                    if (isSelected && !highlight) ...[
                      const SizedBox(width: 6),
                      Container(
                        padding: const EdgeInsets.symmetric(
                            horizontal: 5, vertical: 1),
                        decoration: BoxDecoration(
                          color: palette.accent.withValues(alpha: 0.16),
                          borderRadius: BorderRadius.circular(5),
                        ),
                        child: Text(
                          'İlk 3',
                          style: TextStyle(
                            fontFamily: AppTextStyles.fontFamily,
                            fontSize: 9.5,
                            fontWeight: FontWeight.w700,
                            color: palette.accent,
                          ),
                        ),
                      ),
                    ],
                  ],
                ),
                const SizedBox(height: 2),
                Text(
                  hintText,
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 11,
                    color: palette.textSecondary,
                  ),
                ),
              ],
            ),
          ),
          Column(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Text(
                _safeText(ev['time_formatted']),
                style: TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 13.5,
                  fontWeight: FontWeight.w700,
                  color: palette.textPrimary,
                ),
              ),
              Text(
                '$pts Puan',
                style: TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 11.5,
                  fontWeight: FontWeight.w800,
                  color: pts > 0 ? palette.accent : palette.textSecondary,
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  // ═════════════════════════════════════════════════════════════
  // 3. SEKME: RESMİ 1–9 PUAN BARAJ TABLOSU
  // ═════════════════════════════════════════════════════════════

  Widget _buildThresholdsTab(AppColorPalette palette) {
    final rows =
        (_rankingsData['thresholds'] as List<dynamic>?) ?? const [];
    if (_isLoadingRankings && rows.isEmpty) {
      return const Center(child: CircularProgressIndicator());
    }
    if (rows.isEmpty) {
      return const EmptyStateWidget(
        icon: Icons.table_chart_outlined,
        title: 'Tablo Yüklenemedi',
        message: 'Baraj tablosu verisi bulunamadı.',
      );
    }

    return Scrollbar(
      child: ListView.separated(
        padding: EdgeInsets.fromLTRB(16, 4, 16, _bottomPadding(context)),
        itemCount: rows.length,
        separatorBuilder: (_, __) => const SizedBox(height: 8),
        itemBuilder: (_, idx) {
          final r = rows[idx] as Map<String, dynamic>;
          final times = (r['thresholds'] as List<dynamic>?) ?? const [];
          return SoftGlassPanel(
            level: 2,
            borderRadius: AppRadius.cardRadius,
            padding: const EdgeInsets.all(12),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  _safeText(r['label']),
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 13.5,
                    fontWeight: FontWeight.w800,
                    color: palette.textPrimary,
                  ),
                ),
                const SizedBox(height: 8),
                SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: Row(
                    children: List.generate(times.length, (i) {
                      return Container(
                        margin: const EdgeInsets.only(right: 6),
                        padding: const EdgeInsets.symmetric(
                            horizontal: 8, vertical: 5),
                        decoration: BoxDecoration(
                          color: palette.surface.withValues(alpha: 0.6),
                          borderRadius: BorderRadius.circular(8),
                        ),
                        child: Column(
                          children: [
                            Text(
                              '${i + 1}P',
                              style: TextStyle(
                                fontFamily: AppTextStyles.fontFamily,
                                fontSize: 10,
                                fontWeight: FontWeight.w800,
                                color: palette.accent,
                              ),
                            ),
                            const SizedBox(height: 2),
                            Text(
                              _safeText(times[i]),
                              style: TextStyle(
                                fontFamily: AppTextStyles.fontFamily,
                                fontSize: 11.5,
                                fontWeight: FontWeight.w600,
                                color: palette.textPrimary,
                              ),
                            ),
                          ],
                        ),
                      );
                    }),
                  ),
                ),
              ],
            ),
          );
        },
      ),
    );
  }
}
