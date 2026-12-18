import 'dart:async';
import 'dart:math' as math;
import 'package:flutter/foundation.dart';
import '../../core/utils/haptics_helper.dart';
import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:latlong2/latlong.dart';
import 'package:url_launcher/url_launcher.dart';
import 'package:webview_flutter/webview_flutter.dart';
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
import '../../data/models/athlete.dart';
import '../../data/models/club_achievement_card.dart';
import '../../data/models/meet.dart';
import '../../data/repositories/swim_repository.dart';
import '../../shared/widgets/animated_count_text.dart';
import '../../shared/widgets/brand_header_bar.dart';
import '../../shared/widgets/club_achievement_card_widget.dart';
import '../../shared/widgets/modern_filter_chips.dart';
import '../meets/meet_club_cards_screen.dart';
import '../meets/meet_search_screen.dart';

/// Kulüp Profili, İletişim/Sosyal Medya Kartı ve Sporcuları
class ClubDetailScreen extends StatefulWidget {
  final int clubId;
  final String clubName;
  final SwimRepository repository;
  final ValueChanged<MeetSummary>? onMeetSelected;

  const ClubDetailScreen({
    super.key,
    required this.clubId,
    required this.clubName,
    required this.repository,
    this.onMeetSelected,
  });

  @override
  State<ClubDetailScreen> createState() => _ClubDetailScreenState();
}

class _ClubDetailScreenState extends State<ClubDetailScreen> {
  final ScrollController _scrollController = ScrollController();

  bool _isLoading = true;
  String? _error;
  ClubDetailModel? _detail;

  // Kulübün son müsabakaları ve seçili müsabaka başarı kartları
  bool _isLoadingMeets = true;
  List<MeetSummary> _recentMeets = [];
  MeetSummary? _selectedCardMeet;
  bool _isLoadingClubCards = false;
  String? _clubCardsError;
  ClubCardsEntry? _clubCardsEntry;

  @override
  void initState() {
    super.initState();
    _loadDetail();
  }

  @override
  void dispose() {
    _scrollController.dispose();
    super.dispose();
  }

  Future<void> _loadDetail() async {
    setState(() {
      _isLoading = true;
      _error = null;
    });
    _loadRecentMeets();
    try {
      final detail = await widget.repository.getClubDetail(widget.clubId);
      if (!mounted) return;
      setState(() {
        _detail = detail;
        _isLoading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.toString();
        _isLoading = false;
      });
    }
  }

  Future<void> _loadRecentMeets() async {
    setState(() {
      _isLoadingMeets = true;
      _clubCardsError = null;
    });
    try {
      final meets = await widget.repository.searchMeets(
        clubId: widget.clubId,
        page: 1,
      );
      if (!mounted) return;
      final recent = meets.take(8).toList();
      setState(() {
        _recentMeets = recent;
        _isLoadingMeets = false;
      });
      if (recent.isNotEmpty) {
        final target = (_selectedCardMeet != null &&
                recent.any((m) => m.id == _selectedCardMeet!.id))
            ? _selectedCardMeet!
            : recent.first;
        await _loadClubCardsForMeet(target);
      } else {
        setState(() {
          _selectedCardMeet = null;
          _clubCardsEntry = null;
        });
      }
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _isLoadingMeets = false;
        _clubCardsError = 'Kulübün müsabaka geçmişi alınamadı.';
      });
    }
  }

  Future<void> _loadClubCardsForMeet(MeetSummary meet) async {
    setState(() {
      _selectedCardMeet = meet;
      _isLoadingClubCards = true;
      _clubCardsError = null;
    });
    try {
      final report = await widget.repository.getMeetClubCards(
        meet.id,
        clubId: widget.clubId,
        includeSummary: true,
      );
      if (!mounted || _selectedCardMeet?.id != meet.id) return;
      final matched = report.clubs.where((c) => c.clubId == widget.clubId).firstOrNull ??
          (report.clubs.isNotEmpty ? report.clubs.first : null);
      setState(() {
        _clubCardsEntry = matched;
        _isLoadingClubCards = false;
      });
    } catch (_) {
      if (!mounted || _selectedCardMeet?.id != meet.id) return;
      setState(() {
        _clubCardsEntry = null;
        _clubCardsError = 'Bu müsabaka için başarı kartı hesaplanamadı.';
        _isLoadingClubCards = false;
      });
    }
  }

  Future<void> _openExternalUrl(String rawUrl) async {
    final trimmed = rawUrl.trim();
    if (trimmed.isEmpty) return;
    final uri = Uri.tryParse(
      trimmed.startsWith('http://') ||
              trimmed.startsWith('https://') ||
              trimmed.startsWith('tel:')
          ? trimmed
          : 'https://$trimmed',
    );
    if (uri == null) return;
    final launched = await launchUrl(uri, mode: LaunchMode.externalApplication);
    if (!launched && mounted) {
      unawaited(HapticsHelper.error());
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Bağlantı açılamadı')),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;

    return PrimaryScrollController(
      controller: _scrollController,
      child: Scaffold(
        backgroundColor: palette.background,
        body: AmbientBackground(
          child: SafeArea(
            bottom: false,
            child: ResponsiveCenter(
              maxWidth: 1040,
              child: Column(
                children: [
                  _buildTopBar(palette),
                  Expanded(child: _buildBody(palette)),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildTopBar(AppColorPalette palette) {
    return BrandHeaderBar(
      subtitle: 'Kulüp Detayı',
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.lg,
        AppSpacing.sm,
        AppSpacing.lg,
        AppSpacing.sm,
      ),
      actions: [
        ListenableBuilder(
          listenable: SelectedClubService.instance,
          builder: (context, _) {
            final isSelected = SelectedClubService.instance.matches(
              _detail?.name ?? widget.clubName,
              widget.clubId,
            );
            return InkWell(
              borderRadius: BorderRadius.circular(12),
              onTap: () async {
                if (isSelected) {
                  await SelectedClubService.instance.clearClub();
                } else {
                  await SelectedClubService.instance.setClub(
                    id: widget.clubId,
                    name: _detail?.name ?? widget.clubName,
                  );
                }
              },
              child: Container(
                width: 38,
                height: 38,
                decoration: BoxDecoration(
                  color: isSelected
                      ? palette.statusWarning.withValues(alpha: 0.14)
                      : palette.surface,
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(
                    color: isSelected
                        ? palette.statusWarning.withValues(alpha: 0.4)
                        : palette.border,
                  ),
                ),
                child: Icon(
                  isSelected
                      ? Icons.star_rounded
                      : Icons.star_outline_rounded,
                  size: 20,
                  color: isSelected
                      ? palette.statusWarning
                      : palette.textSecondary,
                ),
              ),
            );
          },
        ),
      ],
    );
  }

  Widget _buildBody(AppColorPalette palette) {
    if (_isLoading) {
      return Padding(
        padding: const EdgeInsets.all(AppSpacing.lg),
        child: AppSkeletonList(
          itemCount: 4,
          itemBuilder: (_, __) => const Padding(
            padding: EdgeInsets.only(bottom: 12),
            child: AppSkeleton(height: 92),
          ),
        ),
      );
    }

    if (_error != null || _detail == null) {
      return EmptyStateWidget(
        icon: Icons.wifi_off_rounded,
        title: 'Kulüp bilgileri alınamadı',
        message: 'Bağlantınızı kontrol edip tekrar deneyin.',
        actionText: 'Tekrar Dene',
        onAction: _loadDetail,
      );
    }

    final club = _detail!;
    return RefreshIndicator(
      onRefresh: _loadDetail,
      child: Scrollbar(
        controller: _scrollController,
        child: ListView(
          controller: _scrollController,
          padding: EdgeInsets.only(
            top: AppSpacing.xs,
            bottom: BottomPadding.of(context, minimum: AppSpacing.xxl),
          ),
          children: [
            Padding(
              padding: AppSpacing.paddingHorizontalLg,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (club.hasContactInfo && context.isMasterDetail)
                    IntrinsicHeight(
                      child: Row(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Expanded(child: _buildHeaderCard(palette, club)),
                          AppSpacing.hMd,
                          Expanded(child: _buildContactCard(palette, club)),
                        ],
                      ),
                    )
                  else ...[
                    _buildHeaderCard(palette, club),
                    if (club.hasContactInfo) ...[
                      AppSpacing.vMd,
                      _buildContactCard(palette, club),
                    ],
                  ],
                  AppSpacing.vLg,
                  Row(
                    children: [
                      const Expanded(
                        child: SectionHeader(title: 'Müsabaka Başarı Kartları'),
                      ),
                      GestureDetector(
                        behavior: HitTestBehavior.opaque,
                        onTap: () => ClubCardsMetricGuideSheet.show(context),
                        child: Padding(
                          padding: const EdgeInsets.symmetric(
                            horizontal: AppSpacing.xs,
                            vertical: AppSpacing.xs,
                          ),
                          child: Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Icon(
                                Icons.help_outline_rounded,
                                size: 15,
                                color: palette.primary,
                              ),
                              AppSpacing.hXs,
                              Text(
                                'Metrikler ne demek?',
                                style: AppTextStyles.badge.copyWith(
                                  color: palette.primary,
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
            AppSpacing.vSm,
            _buildAchievementCardsSection(palette),
            Padding(
              padding: AppSpacing.paddingHorizontalLg,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  AppSpacing.vLg,
                  const SectionHeader(title: 'Kulüp Özeti ve Aktif Yaş Dağılımı'),
                  AppSpacing.vSm,
                  _buildSummaryCard(palette, club.summary),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildAchievementCardsSection(AppColorPalette palette) {
    if (_isLoadingMeets) {
      return const Padding(
        padding: AppSpacing.paddingHorizontalLg,
        child: AppSkeleton.card(height: 180),
      );
    }

    if (_recentMeets.isEmpty) {
      return Padding(
        padding: AppSpacing.paddingHorizontalLg,
        child: EmptyStateWidget(
          icon: Icons.workspace_premium_outlined,
          title: 'Başarı kartı için müsabaka kaydı yok',
          message:
              'Kulübün resmi müsabaka sonuçları yüklendiğinde objektif başarı kartları burada görünür.',
        ),
      );
    }

    final selectedMeet = _selectedCardMeet ?? _recentMeets.first;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        // Kenardan kenara yatay son müsabaka seçici
        SizedBox(
          height: 40,
          child: ListView.separated(
            scrollDirection: Axis.horizontal,
            padding: AppSpacing.paddingHorizontalLg,
            itemCount: _recentMeets.length,
            separatorBuilder: (_, __) => AppSpacing.hSm,
            itemBuilder: (_, index) {
              final meet = _recentMeets[index];
              final shortName = StringUtils.toTitleCase(meet.name);
              final label = shortName.length > 34
                  ? '${shortName.substring(0, 33)}…'
                  : shortName;
              return ModernFilterChip(
                label: label,
                isSelected: selectedMeet.id == meet.id,
                onTap: () => _loadClubCardsForMeet(meet),
              );
            },
          ),
        ),
        AppSpacing.v12,
        Padding(
          padding: AppSpacing.paddingHorizontalLg,
          child: _isLoadingClubCards
              ? const AppSkeleton.card(height: 210)
              : _clubCardsError != null
                  ? EmptyStateWidget(
                      icon: Icons.analytics_outlined,
                      title: 'Başarı kartı yüklenemedi',
                      message: _clubCardsError!,
                      actionText: 'Tekrar Dene',
                      onAction: () => _loadClubCardsForMeet(selectedMeet),
                    )
                  : (_clubCardsEntry == null ||
                          (_clubCardsEntry!.achievementCards.isEmpty &&
                              _clubCardsEntry!.unifiedMetrics.isEmpty))
                      ? EmptyStateWidget(
                          icon: Icons.workspace_premium_outlined,
                          title: 'Bu müsabakada kulüp kartı üretilmedi',
                          message:
                              'Farklı bir müsabaka seçerek kulübün başarı kartlarını inceleyebilirsiniz.',
                        )
                      : Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            ClubUnifiedCardWidget(
                              entry: _clubCardsEntry!,
                              repository: widget.repository,
                              showClubHeader: false,
                              initiallyExpandAll: true,
                            ),
                            AppSpacing.v12,
                            SizedBox(
                              width: double.infinity,
                              child: OutlinedButton.icon(
                                onPressed: () {
                                  Navigator.of(context).push(
                                    MaterialPageRoute(
                                      builder: (_) => MeetClubCardsScreen(
                                        meetId: selectedMeet.id,
                                        meetName: selectedMeet.name,
                                        repository: widget.repository,
                                        highlightClubId: widget.clubId,
                                      ),
                                    ),
                                  );
                                },
                                icon: const Icon(
                                  Icons.workspace_premium_rounded,
                                  size: 18,
                                ),
                                label: const Text(
                                  'Müsabakanın Tüm Kulüp Kartlarını Gör',
                                ),
                                style: OutlinedButton.styleFrom(
                                  foregroundColor: palette.primary,
                                  side: BorderSide(color: palette.border),
                                  shape: RoundedRectangleBorder(
                                    borderRadius: AppRadius.buttonRadius,
                                  ),
                                  padding: const EdgeInsets.symmetric(
                                    vertical: AppSpacing.s12,
                                  ),
                                ),
                              ),
                            ),
                          ],
                        ),
        ),
      ],
    );
  }

  Widget _buildHeaderCard(AppColorPalette palette, ClubDetailModel club) {
    final displayName = StringUtils.toTitleCase(club.name);
    final dateRange = (club.firstRaceDate != null || club.lastRaceDate != null)
        ? '${club.firstRaceDate ?? '-'} → ${club.lastRaceDate ?? '-'}'
        : null;

    return SoftGlassPanel(
      padding: const EdgeInsets.all(AppSpacing.lg),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                width: 46,
                height: 46,
                decoration: BoxDecoration(
                  color: (club.isSchool ? palette.infoCyan : palette.accent)
                      .withValues(alpha: 0.14),
                  borderRadius: BorderRadius.circular(14),
                ),
                child: Icon(
                  club.isSchool ? Icons.school_rounded : Icons.shield_rounded,
                  size: 24,
                  color: club.isSchool ? palette.infoCyan : palette.accent,
                ),
              ),
              AppSpacing.h12,
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Wrap(
                      spacing: 6,
                      runSpacing: 4,
                      children: [
                        _InfoChip(
                          icon: club.isSchool
                              ? Icons.school_outlined
                              : Icons.verified_outlined,
                          label: club.isSchool ? 'Okul Takımı' : 'Resmî Kulüp',
                          color: club.isSchool
                              ? palette.infoCyan
                              : palette.statusSuccess,
                        ),
                        if (club.city != null)
                          _InfoChip(
                            icon: Icons.location_on_outlined,
                            label: StringUtils.toTitleCase(club.city!),
                            color: palette.primary,
                          ),
                      ],
                    ),
                    const SizedBox(height: 6),
                    Text(
                      displayName,
                      style: TextStyle(
                        fontFamily: AppTextStyles.fontFamily,
                        fontSize: 18,
                        fontWeight: FontWeight.w800,
                        color: palette.textPrimary,
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
          if (dateRange != null) ...[
            AppSpacing.vSm,
            Row(
              children: [
                Icon(
                  Icons.calendar_today_outlined,
                  size: 14,
                  color: palette.textMuted,
                ),
                const SizedBox(width: 6),
                Text(
                  'Faaliyet: $dateRange',
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 12,
                    color: palette.textSecondary,
                  ),
                ),
              ],
            ),
          ],
          AppSpacing.vMd,
          Row(
            children: [
              Expanded(
                child: _StatBox(
                  label: 'Sporcu',
                  value: '${club.athleteCount}',
                  color: palette.primary,
                  palette: palette,
                ),
              ),
              AppSpacing.hSm,
              Expanded(
                child: _StatBox(
                  label: 'Toplam Yarış',
                  value: '${club.raceCount}',
                  color: palette.statusSuccess,
                  palette: palette,
                ),
              ),
            ],
          ),
          AppSpacing.vMd,
          SizedBox(
            width: double.infinity,
            child: OutlinedButton.icon(
              onPressed: () {
                Navigator.of(context).push(
                  MaterialPageRoute(
                    builder: (_) => MeetSearchScreen(
                      repository: widget.repository,
                      initialClub: club.name,
                      initialClubId: widget.clubId,
                      onMeetSelected: widget.onMeetSelected,
                    ),
                  ),
                );
              },
              icon: const Icon(Icons.pool_rounded, size: 18),
              label: const Text('Kulübün Müsabakalarını Gör'),
              style: OutlinedButton.styleFrom(
                foregroundColor: palette.primary,
                side: BorderSide(color: palette.border),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(12),
                ),
                padding: const EdgeInsets.symmetric(vertical: 11),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildContactCard(AppColorPalette palette, ClubDetailModel club) {
    final hasAddress = club.address != null || club.googleMapsUrl != null;
    final hasLinks =
        club.website != null || club.instagram != null || club.facebook != null;

    return SoftGlassPanel(
      padding: const EdgeInsets.all(AppSpacing.lg),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Row(
                children: [
                  Icon(
                    Icons.contact_phone_outlined,
                    size: 18,
                    color: palette.primary,
                  ),
                  const SizedBox(width: 8),
                  Text(
                    'İletişim ve Sosyal Medya',
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 15,
                      fontWeight: FontWeight.w700,
                      color: palette.textPrimary,
                    ),
                  ),
                ],
              ),
              if (club.contactUpdatedAt != null &&
                  club.contactUpdatedAt!.length >= 10)
                Text(
                  club.contactUpdatedAt!.substring(0, 10),
                  style: TextStyle(
                    fontFamily: AppTextStyles.monoFontFamily,
                    fontSize: 11,
                    color: palette.textMuted,
                  ),
                ),
            ],
          ),
          if (hasAddress) ...[
            AppSpacing.vMd,
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                _ContactIconBox(
                  icon: Icons.location_on_rounded,
                  color: palette.primary,
                ),
                AppSpacing.h12,
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        'ADRES',
                        style: TextStyle(
                          fontFamily: AppTextStyles.fontFamily,
                          fontSize: 10.5,
                          fontWeight: FontWeight.w700,
                          letterSpacing: 0.6,
                          color: palette.textMuted,
                        ),
                      ),
                      const SizedBox(height: 2),
                      if (club.address != null)
                        Text(
                          club.address!,
                          style: TextStyle(
                            fontFamily: AppTextStyles.fontFamily,
                            fontSize: 13,
                            height: 1.4,
                            color: palette.textPrimary,
                          ),
                        ),
                      if (club.googleMapsUrl != null) ...[
                        const SizedBox(height: 6),
                        InkWell(
                          borderRadius: BorderRadius.circular(8),
                          onTap: () => _openExternalUrl(club.googleMapsUrl!),
                          child: Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Icon(
                                Icons.map_outlined,
                                size: 15,
                                color: palette.primary,
                              ),
                              const SizedBox(width: 5),
                              Text(
                                'Google Maps\'te Aç',
                                style: TextStyle(
                                  fontFamily: AppTextStyles.fontFamily,
                                  fontSize: 12.5,
                                  fontWeight: FontWeight.w700,
                                  color: palette.primary,
                                ),
                              ),
                            ],
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              ],
            ),
          ],
          if (club.phone != null) ...[
            AppSpacing.vMd,
            InkWell(
              borderRadius: BorderRadius.circular(12),
              onTap: () => _openExternalUrl('tel:${club.phone!}'),
              child: Row(
                children: [
                  _ContactIconBox(
                    icon: Icons.phone_rounded,
                    color: palette.statusSuccess,
                  ),
                  AppSpacing.h12,
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          'TELEFON',
                          style: TextStyle(
                            fontFamily: AppTextStyles.fontFamily,
                            fontSize: 10.5,
                            fontWeight: FontWeight.w700,
                            letterSpacing: 0.6,
                            color: palette.textMuted,
                          ),
                        ),
                        const SizedBox(height: 2),
                        Text(
                          club.phone!,
                          style: TextStyle(
                            fontFamily: AppTextStyles.monoFontFamily,
                            fontSize: 13.5,
                            fontWeight: FontWeight.w700,
                            color: palette.textPrimary,
                          ),
                        ),
                      ],
                    ),
                  ),
                  Icon(
                    Icons.call_made_rounded,
                    size: 16,
                    color: palette.textMuted,
                  ),
                ],
              ),
            ),
          ],
          if (hasLinks) ...[
            AppSpacing.vMd,
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                if (club.website != null)
                  _SocialActionChip(
                    icon: Icons.language_rounded,
                    label: 'Web Sitesi',
                    color: palette.primary,
                    onTap: () => _openExternalUrl(club.website!),
                  ),
                if (club.instagram != null)
                  _SocialActionChip(
                    icon: Icons.camera_alt_outlined,
                    label: 'Instagram',
                    color: const Color(0xFFE1306C),
                    onTap: () => _openExternalUrl(club.instagram!),
                  ),
                if (club.facebook != null)
                  _SocialActionChip(
                    icon: Icons.facebook_rounded,
                    label: 'Facebook',
                    color: const Color(0xFF1877F2),
                    onTap: () => _openExternalUrl(club.facebook!),
                  ),
              ],
            ),
          ],
          if (club.latitude != null && club.longitude != null) ...[
            AppSpacing.vMd,
            _buildMiniMapBox(palette, club),
          ],
          if (club.instagram != null) ...[
            AppSpacing.vSm,
            _buildInstagramPreviewBox(palette, club),
          ],
        ],
      ),
    );
  }

  Widget _buildMiniMapBox(AppColorPalette palette, ClubDetailModel club) {
    final point = LatLng(club.latitude!, club.longitude!);
    final mapsTarget =
        club.googleMapsUrl ??
        'https://www.google.com/maps/search/?api=1&query=${club.latitude},${club.longitude}';
    return Container(
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: palette.border),
      ),
      clipBehavior: Clip.antiAlias,
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            child: Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Row(
                  children: [
                    const Icon(
                      Icons.pin_drop_rounded,
                      size: 16,
                      color: Color(0xFFEA4335),
                    ),
                    const SizedBox(width: 6),
                    Text(
                      'Konum Haritası',
                      style: TextStyle(
                        fontFamily: AppTextStyles.fontFamily,
                        fontSize: 12.5,
                        fontWeight: FontWeight.w700,
                        color: palette.textPrimary,
                      ),
                    ),
                  ],
                ),
                InkWell(
                  onTap: () => _openExternalUrl(mapsTarget),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Text(
                        'Yol Tarifi',
                        style: TextStyle(
                          fontFamily: AppTextStyles.fontFamily,
                          fontSize: 12,
                          fontWeight: FontWeight.w700,
                          color: palette.primary,
                        ),
                      ),
                      const SizedBox(width: 4),
                      Icon(
                        Icons.open_in_new_rounded,
                        size: 14,
                        color: palette.primary,
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
          SizedBox(
            height: 180,
            child: FlutterMap(
              options: MapOptions(
                initialCenter: point,
                initialZoom: 15,
                interactionOptions: const InteractionOptions(
                  flags: InteractiveFlag.pinchZoom | InteractiveFlag.drag,
                ),
              ),
              children: [
                TileLayer(
                  urlTemplate:
                      'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
                  userAgentPackageName: 'com.kulvar.swim_mobile_app',
                ),
                MarkerLayer(
                  markers: [
                    Marker(
                      point: point,
                      width: 210,
                      height: 38,
                      alignment: Alignment.centerLeft,
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Transform.rotate(
                            angle: -math.pi / 4,
                            child: Container(
                              width: 34,
                              height: 34,
                              decoration: BoxDecoration(
                                color: palette.accent,
                                borderRadius: const BorderRadius.only(
                                  topLeft: Radius.circular(999),
                                  topRight: Radius.circular(999),
                                  bottomRight: Radius.circular(999),
                                  bottomLeft: Radius.circular(4),
                                ),
                                border: Border.all(
                                  color: Colors.white,
                                  width: 2.5,
                                ),
                                boxShadow: [
                                  BoxShadow(
                                    color: Colors.black.withValues(alpha: 0.25),
                                    blurRadius: 8,
                                    offset: const Offset(-2, 3),
                                  ),
                                ],
                              ),
                              child: Transform.rotate(
                                angle: math.pi / 4,
                                child: Icon(
                                  club.isSchool
                                      ? Icons.school_rounded
                                      : Icons.shield_rounded,
                                  size: 16,
                                  color: Colors.white,
                                ),
                              ),
                            ),
                          ),
                          const SizedBox(width: 6),
                          Flexible(
                            child: Container(
                              padding: const EdgeInsets.symmetric(
                                horizontal: AppSpacing.sm,
                                vertical: AppSpacing.xs,
                              ),
                              decoration: BoxDecoration(
                                color: palette.surface.withValues(alpha: 0.92),
                                borderRadius: AppRadius.small,
                                border: Border.all(
                                  color: palette.border,
                                ),
                                boxShadow: [
                                  BoxShadow(
                                    color: palette.shadowTint.withValues(alpha: 0.12),
                                    blurRadius: 4,
                                    offset: const Offset(0, 2),
                                  ),
                                ],
                              ),
                              child: Text(
                                StringUtils.toTitleCase(club.name),
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: TextStyle(
                                  fontFamily: AppTextStyles.fontFamily,
                                  fontSize: 11.5,
                                  fontWeight: FontWeight.w700,
                                  color: palette.textPrimary,
                                ),
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildInstagramPreviewBox(
    AppColorPalette palette,
    ClubDetailModel club,
  ) {
    final igUrl = club.instagram!.trim();
    final clean = igUrl.replaceAll(RegExp(r'/+$'), '').split('?').first;
    final segment = clean.split('/').last.replaceFirst('@', '');
    final hasUsername =
        segment.isNotEmpty && !segment.toLowerCase().contains('instagram.com');
    final handle =
        hasUsername ? '@$segment' : StringUtils.toTitleCase(club.name);

    return Container(
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: palette.border),
      ),
      clipBehavior: Clip.antiAlias,
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            child: Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Row(
                  children: [
                    const Icon(
                      Icons.camera_alt_rounded,
                      size: 16,
                      color: Color(0xFFE1306C),
                    ),
                    const SizedBox(width: 6),
                    Text(
                      handle,
                      style: TextStyle(
                        fontFamily: AppTextStyles.fontFamily,
                        fontSize: 12.5,
                        fontWeight: FontWeight.w700,
                        color: palette.textPrimary,
                      ),
                    ),
                  ],
                ),
                InkWell(
                  onTap: () => _openExternalUrl(igUrl),
                  child: const Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Text(
                        'Instagram\'da Aç',
                        style: TextStyle(
                          fontFamily: AppTextStyles.fontFamily,
                          fontSize: 12,
                          fontWeight: FontWeight.w700,
                          color: Color(0xFFE1306C),
                        ),
                      ),
                      SizedBox(width: 4),
                      Icon(
                        Icons.open_in_new_rounded,
                        size: 14,
                        color: Color(0xFFE1306C),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
          if (hasUsername && !kIsWeb)
            _InstagramEmbedWebView(username: segment)
          else
            InkWell(
              onTap: () => _openExternalUrl(igUrl),
              child: Padding(
                padding: const EdgeInsets.all(14),
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    const Icon(
                      Icons.open_in_new_rounded,
                      size: 16,
                      color: Color(0xFFE1306C),
                    ),
                    const SizedBox(width: 6),
                    Text(
                      'Profili Instagram\'da Görüntüle',
                      style: TextStyle(
                        fontFamily: AppTextStyles.fontFamily,
                        fontSize: 13,
                        fontWeight: FontWeight.w600,
                        color: palette.textPrimary,
                      ),
                    ),
                  ],
                ),
              ),
            ),
        ],
      ),
    );
  }

  Widget _buildSummaryCard(AppColorPalette palette, ClubSummaryModel summary) {
    return SoftGlassPanel(
      padding: const EdgeInsets.all(AppSpacing.lg),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: _StatBox(
                  label: 'Müsabaka',
                  value: '${summary.meetCount}',
                  color: palette.primary,
                  palette: palette,
                ),
              ),
              AppSpacing.hSm,
              Expanded(
                child: _StatBox(
                  label: 'Farklı İl',
                  value: '${summary.cityCount}',
                  color: palette.infoCyan,
                  palette: palette,
                ),
              ),
              AppSpacing.hSm,
              Expanded(
                child: _StatBox(
                  label: 'Max FINA',
                  value: summary.maxFina != null ? '${summary.maxFina}' : '-',
                  color: palette.statusWarning,
                  palette: palette,
                ),
              ),
            ],
          ),
          AppSpacing.vMd,
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              _InfoChip(
                icon: Icons.emoji_events_outlined,
                label: '🥇 ${summary.gold}  🥈 ${summary.silver}  🥉 ${summary.bronze}',
                color: palette.statusWarning,
              ),
              _InfoChip(
                icon: Icons.groups_outlined,
                label: 'Aktif ${summary.activeAthletes} · E ${summary.maleAthletes} / K ${summary.femaleAthletes}',
                color: palette.primary,
              ),
              if (summary.avgFina != null)
                _InfoChip(
                  icon: Icons.speed_rounded,
                  label: 'Ort. FINA: ${summary.avgFina}',
                  color: palette.statusSuccess,
                ),
            ],
          ),
          if (summary.ageGroups.isNotEmpty) ...[
            AppSpacing.vMd,
            Text(
              'SON 1 YILDA AKTİF SPORCU YAŞ & CİNSİYET DAĞILIMI',
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 10.5,
                fontWeight: FontWeight.w700,
                letterSpacing: 0.6,
                color: palette.textMuted,
              ),
            ),
            AppSpacing.vSm,
            ...summary.ageGroups.map(
              (ag) => Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Text(
                          ag.label,
                          style: TextStyle(
                            fontFamily: AppTextStyles.fontFamily,
                            fontSize: 12.5,
                            fontWeight: FontWeight.w600,
                            color: palette.textPrimary,
                          ),
                        ),
                        Text(
                          'E: ${ag.male} · K: ${ag.female} · ${ag.count} (%${ag.pct})',
                          style: TextStyle(
                            fontFamily: AppTextStyles.monoFontFamily,
                            fontSize: 11.5,
                            color: palette.textSecondary,
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 4),
                    ClipRRect(
                      borderRadius: BorderRadius.circular(99),
                      child: LinearProgressIndicator(
                        value: (ag.pct.clamp(0, 100)) / 100.0,
                        minHeight: 6,
                        backgroundColor: palette.border,
                        valueColor: AlwaysStoppedAnimation<Color>(palette.accent),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _InstagramEmbedWebView extends StatefulWidget {
  final String username;

  const _InstagramEmbedWebView({required this.username});

  @override
  State<_InstagramEmbedWebView> createState() => _InstagramEmbedWebViewState();
}

class _InstagramEmbedWebViewState extends State<_InstagramEmbedWebView> {
  late final WebViewController _controller;

  @override
  void initState() {
    super.initState();
    _controller = WebViewController()
      ..setJavaScriptMode(JavaScriptMode.unrestricted)
      ..loadRequest(
        Uri.parse('https://www.instagram.com/${widget.username}/embed/'),
      );
  }

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      height: 360,
      child: WebViewWidget(controller: _controller),
    );
  }
}

class _InfoChip extends StatelessWidget {
  final IconData icon;
  final String label;
  final Color color;

  const _InfoChip({
    required this.icon,
    required this.label,
    required this.color,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(8),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 12, color: color),
          const SizedBox(width: 4),
          Text(
            label,
            style: TextStyle(
              fontFamily: AppTextStyles.fontFamily,
              fontSize: 11,
              fontWeight: FontWeight.w700,
              color: color,
            ),
          ),
        ],
      ),
    );
  }
}

class _StatBox extends StatelessWidget {
  final String label;
  final String value;
  final Color color;
  final AppColorPalette palette;

  const _StatBox({
    required this.label,
    required this.value,
    required this.color,
    required this.palette,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(vertical: 10, horizontal: 12),
      decoration: BoxDecoration(
        color: palette.background.withValues(alpha: 0.55),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: palette.border),
      ),
      child: Column(
        children: [
          AnimatedCountText(
            value,
            style: TextStyle(
              fontFamily: AppTextStyles.monoFontFamily,
              fontSize: 18,
              fontWeight: FontWeight.w800,
              color: color,
            ),
          ),
          const SizedBox(height: 2),
          Text(
            label,
            style: TextStyle(
              fontFamily: AppTextStyles.fontFamily,
              fontSize: 11,
              color: palette.textMuted,
            ),
          ),
        ],
      ),
    );
  }
}

class _ContactIconBox extends StatelessWidget {
  final IconData icon;
  final Color color;

  const _ContactIconBox({required this.icon, required this.color});

  @override
  Widget build(BuildContext context) {
    return Container(
      width: 36,
      height: 36,
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(10),
      ),
      child: Icon(icon, size: 18, color: color),
    );
  }
}

class _SocialActionChip extends StatelessWidget {
  final IconData icon;
  final String label;
  final Color color;
  final VoidCallback onTap;

  const _SocialActionChip({
    required this.icon,
    required this.label,
    required this.color,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return InkWell(
      borderRadius: BorderRadius.circular(20),
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
        decoration: BoxDecoration(
          color: color.withValues(alpha: 0.1),
          borderRadius: BorderRadius.circular(20),
          border: Border.all(color: color.withValues(alpha: 0.3)),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 15, color: color),
            const SizedBox(width: 6),
            Text(
              label,
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 12.5,
                fontWeight: FontWeight.w700,
                color: color,
              ),
            ),
          ],
        ),
      ),
    );
  }
}
