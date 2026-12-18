import 'dart:async';
import 'dart:math' as math;
import 'dart:typed_data';
import '../../core/utils/haptics_helper.dart';

import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../core/components/app_bottom_sheet.dart';
import '../../core/components/app_skeleton.dart';
import '../../core/components/soft_glass_panel.dart';
import '../../core/theme/tokens/tokens.dart';
import '../../core/utils/string_utils.dart';
import '../../core/utils/ui_essentials.dart';
import '../../data/models/club_achievement_card.dart';
import '../../data/repositories/swim_repository.dart';
import 'modern_filter_chips.dart';

/// Kategori koduna göre aktif tema paletinden yüksek kontrastlı vurgu rengini çözümler.
Color clubCardCategoryColor(AppColorPalette palette, String category) {
  switch (category) {
    case 'category_a':
      return palette.infoCyan;
    case 'category_b':
      return palette.statusSuccess;
    case 'category_c':
      return palette.gold;
    case 'category_d':
      return palette.accent;
    case 'category_e':
      return palette.primary;
    case 'category_h':
      return palette.statusWarning;
    case 'club_summary':
    default:
      return palette.primary;
  }
}

/// Kulüp adından 2–3 harfli kurumsal monogram üretir (logo fallback).
String clubMonogram(String clubName) {
  const stopWords = {
    'VE',
    'SPOR',
    'KULÜBÜ',
    'KULUBU',
    'SK',
    'GSK',
    'GENÇLİK',
    'GENCLIK',
    'DERNEĞİ',
  };
  final tokens = StringUtils.toTurkishUpper(clubName)
      .split(RegExp(r'[\s\-/.,()]+'))
      .where((t) => t.isNotEmpty)
      .toList();
  final meaningful = tokens.where((t) => !stopWords.contains(t)).toList();
  final source = meaningful.isNotEmpty ? meaningful : tokens;
  if (source.isEmpty) return 'SK';
  if (source.length == 1) {
    final single = source.first;
    return single.length <= 3 ? single : single.substring(0, 3);
  }
  final initials = source.take(3).map((t) => t[0]).join();
  return initials;
}

/// Adil Kulüp Başarı Kartı (veya Eşik Altı "Kulüp İçi Takım Özeti") domain bileşeni.
///
/// Hem Müsabaka (`MeetClubCardsScreen`) hem de Kulüp (`ClubDetailScreen`) sayfalarında
/// yeniden kullanılır; Cool Horizon (Soft Glass) ve shadcn/ui (Crisp) temalarına uyumludur.
class ClubAchievementCardWidget extends StatefulWidget {
  final ClubAchievementCardModel card;
  final SwimRepository repository;
  final bool showClubHeader;
  final bool highlightAsMyClub;
  final VoidCallback? onClubTap;

  const ClubAchievementCardWidget({
    super.key,
    required this.card,
    required this.repository,
    this.showClubHeader = true,
    this.highlightAsMyClub = false,
    this.onClubTap,
  });

  @override
  State<ClubAchievementCardWidget> createState() =>
      _ClubAchievementCardWidgetState();
}

class _ClubAchievementCardWidgetState extends State<ClubAchievementCardWidget> {
  bool _showMethodologyDetails = false;

  void _openImagePreview() {
    FocusManager.instance.primaryFocus?.unfocus();
    ClubCardImagePreviewSheet.show(
      context,
      card: widget.card,
      repository: widget.repository,
    );
  }

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;
    final card = widget.card;
    final accent = clubCardCategoryColor(palette, card.category);
    final isSummary = card.isSummary;
    final highlightRank = card.highlightRank;
    final transparency = card.transparency;
    final displayClubName = StringUtils.toTitleCase(card.clubName.orPlaceholder());
    final hasValidRank =
        !isSummary && highlightRank != null && highlightRank.rankAvailable;

    return SoftGlassPanel(
      level: 2,
      borderRadius: AppRadius.cardRadius,
      borderColor: widget.highlightAsMyClub
          ? accent.withValues(alpha: 0.65)
          : accent.withValues(alpha: 0.28),
      padding: AppSpacing.cardPadding,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // 1. Üst Rozet Satırı: Lig + İl + Kategori
          Wrap(
            spacing: AppSpacing.sm,
            runSpacing: AppSpacing.xs,
            children: [
              _TonePill(
                label: card.league.rangeLabel.isUsable
                    ? '${card.league.name} · ${card.league.rangeLabel}'
                    : card.league.name,
                color: accent,
                icon: isSummary
                    ? Icons.groups_outlined
                    : Icons.workspace_premium_rounded,
              ),
              if (card.province.isUsable)
                _TonePill(
                  label: StringUtils.toTitleCase(card.province),
                  color: palette.textSecondary,
                  icon: Icons.location_on_outlined,
                ),
              if (widget.highlightAsMyClub)
                _TonePill(
                  label: 'Kulübüm',
                  color: palette.statusWarning,
                  icon: Icons.star_rounded,
                ),
            ],
          ),
          AppSpacing.v12,

          // 2. Kulüp Başlığı (Müsabaka sayfasında gösterilir)
          if (widget.showClubHeader) ...[
            GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTap: widget.onClubTap,
              child: Row(
                children: [
                  Container(
                    width: 42,
                    height: 42,
                    decoration: BoxDecoration(
                      color: accent.withValues(alpha: 0.14),
                      borderRadius: AppRadius.medium,
                      border: Border.all(
                        color: accent.withValues(alpha: 0.45),
                      ),
                    ),
                    alignment: Alignment.center,
                    child: Text(
                      clubMonogram(card.clubName),
                      style: AppTextStyles.badge.copyWith(
                        fontFamily: AppTextStyles.displayFontFamily,
                        fontSize: 13,
                        fontWeight: FontWeight.w800,
                        color: accent,
                      ),
                    ),
                  ),
                  AppSpacing.h12,
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          displayClubName,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: AppTextStyles.cardTitle.copyWith(
                            fontSize: 15.5,
                            fontWeight: FontWeight.w700,
                            color: palette.textPrimary,
                          ),
                        ),
                        if (card.meet.name.isUsable) ...[
                          const SizedBox(height: 2),
                          Text(
                            '${StringUtils.toTitleCase(card.meet.name)} · ${card.meet.startDate.orPlaceholder()}',
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: AppTextStyles.labelMuted.copyWith(
                              color: palette.textSecondary,
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
                  if (widget.onClubTap != null)
                    Icon(
                      Icons.chevron_right_rounded,
                      size: 20,
                      color: palette.textMuted,
                    ),
                ],
              ),
            ),
            AppSpacing.v12,
          ],

          // 3. Ana Başarı / Özet Metrik Paneli
          Container(
            width: double.infinity,
            padding: AppSpacing.cardPadding,
            decoration: BoxDecoration(
              color: palette.surfaceSecondary.withValues(
                alpha: palette.isDark ? 0.55 : 0.72,
              ),
              borderRadius: AppRadius.radius16,
              border: Border.all(
                color: accent.withValues(alpha: 0.25),
              ),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  card.badge.orPlaceholder(card.title),
                  style: AppTextStyles.badge.copyWith(
                    color: accent,
                    fontWeight: FontWeight.w700,
                    letterSpacing: 0.6,
                  ),
                ),
                AppSpacing.vSm,
                Row(
                  crossAxisAlignment: CrossAxisAlignment.end,
                  children: [
                    Text(
                      card.heroMetric.value.orPlaceholder(),
                      style: AppTextStyles.metricHero.copyWith(
                        fontFamily: AppTextStyles.monoFontFamily,
                        fontSize: 30,
                        fontWeight: FontWeight.w700,
                        color: palette.textPrimary,
                        height: 1.05,
                      ),
                    ),
                    AppSpacing.h12,
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            card.heroMetric.label.orPlaceholder(),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: AppTextStyles.athleteName.copyWith(
                              fontSize: 13.5,
                              fontWeight: FontWeight.w700,
                              color: accent,
                            ),
                          ),
                          if (card.heroMetric.ciDisplay.isUsable)
                            Text(
                              card.heroMetric.ciDisplay,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: AppTextStyles.labelMuted.copyWith(
                                fontFamily: AppTextStyles.monoFontFamily,
                                fontSize: 11.5,
                                color: palette.textSecondary,
                                fontFeatures: const [
                                  FontFeature.tabularFigures(),
                                ],
                              ),
                            ),
                        ],
                      ),
                    ),
                  ],
                ),
                if (card.heroMetric.subtitle.isUsable) ...[
                  AppSpacing.vSm,
                  Text(
                    card.heroMetric.subtitle,
                    style: AppTextStyles.clubName.copyWith(
                      fontSize: 12.5,
                      fontWeight: FontWeight.w500,
                      color: palette.textPrimary,
                    ),
                  ),
                ],
                AppSpacing.vXs,
                Text(
                  card.resolvedExplanation,
                  style: AppTextStyles.labelMuted.copyWith(
                    fontSize: 11.5,
                    height: 1.4,
                    color: palette.textSecondary,
                  ),
                ),
                if (hasValidRank) ...[
                  AppSpacing.v12,
                  _RankPercentileBar(
                    highlightRank: highlightRank,
                    sampleN: transparency?.n ?? 0,
                    accent: accent,
                    palette: palette,
                  ),
                ] else if (isSummary) ...[
                  AppSpacing.vSm,
                  Container(
                    width: double.infinity,
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppSpacing.s12,
                      vertical: AppSpacing.sm,
                    ),
                    decoration: BoxDecoration(
                      color: palette.primary.withValues(alpha: 0.08),
                      borderRadius: AppRadius.small,
                    ),
                    child: Text(
                      'Sıralama ve yüzdelik içermez · Min. 8 geçerli start altı takım özeti',
                      style: AppTextStyles.labelMuted.copyWith(
                        color: palette.textSecondary,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ),
                ],
              ],
            ),
          ),

          // 4. İkincil Metrik Kutuları
          if (card.secondaryStats.isNotEmpty) ...[
            AppSpacing.v12,
            Row(
              children: [
                for (var i = 0; i < card.secondaryStats.length; i++) ...[
                  if (i > 0) AppSpacing.hSm,
                  Expanded(
                    child: _SecondaryMetricTile(
                      label: card.secondaryStats[i].label,
                      value: card.secondaryStats[i].value,
                      palette: palette,
                    ),
                  ),
                ],
              ],
            ),
          ],

          // 4b. Antrenör Özeti: Veri Güveni, Puan Aralığı ve Gelecek Beklentisi
          if (card.category == 'category_b' &&
              transparency != null &&
              transparency.modelCApplied) ...[
            AppSpacing.vSm,
            Wrap(
              spacing: AppSpacing.sm,
              runSpacing: AppSpacing.xs,
              children: [
                if (transparency.meanReliability != null)
                  _TonePill(
                    label:
                        'Veri Güveni: ${transparency.meanReliability! >= 0.65 ? 'Yüksek' : (transparency.meanReliability! >= 0.35 ? 'Orta' : 'Az Veri')} (%${(transparency.meanReliability! * 100).toStringAsFixed(0)})',
                    color: transparency.meanReliability! >= 0.65
                        ? palette.statusSuccess
                        : palette.statusWarning,
                    icon: Icons.verified_outlined,
                  ),
                if (transparency.clubEngineCi != null &&
                    transparency.clubEngineCi!.length == 2)
                  _TonePill(
                    label:
                        'Puan Aralığı: ${(50.0 + 40.0 * transparency.clubEngineCi![0]).clamp(1.0, 99.0).toStringAsFixed(0)}–${(50.0 + 40.0 * transparency.clubEngineCi![1]).clamp(1.0, 99.0).toStringAsFixed(0)}',
                    color: palette.textSecondary,
                    icon: Icons.straighten_rounded,
                  ),
                if (transparency.cal1PredMean != null)
                  _TonePill(
                    label: transparency.cal1PredMean! >= 0.02
                        ? 'Gelecek Dönem: Hızlanma Bekleniyor'
                        : (transparency.cal1PredMean! <= -0.02
                            ? 'Gelecek Dönem: Takip Önerilir'
                            : 'Gelecek Dönem: Dengeli Seyir'),
                    color: palette.infoCyan,
                    icon: Icons.trending_up_rounded,
                  ),
              ],
            ),
          ],

          // 5. 3 Kırılımlı Sıralama Şeridi (yalnızca başarı kartlarında)
          if (!isSummary && card.rankings != null) ...[
            AppSpacing.v12,
            _ScopeRankStrip(
              rankings: card.rankings!,
              leagueName: card.league.shortName,
              province: card.province,
              accent: accent,
              palette: palette,
            ),
          ],

          // 6. Metodoloji Dipnotu + Post/Story Görsel Önizleme Butonu
          AppSpacing.v12,
          Divider(height: 1, color: palette.divider),
          AppSpacing.vSm,
          Row(
            children: [
              Expanded(
                child: GestureDetector(
                  behavior: HitTestBehavior.opaque,
                  onTap: () {
                    setState(
                      () => _showMethodologyDetails = !_showMethodologyDetails,
                    );
                  },
                  child: Row(
                    children: [
                      Icon(
                        Icons.info_outline_rounded,
                        size: 15,
                        color: palette.textMuted,
                      ),
                      AppSpacing.hXs,
                      Flexible(
                        child: Text(
                          _showMethodologyDetails
                              ? 'Açıklamayı Gizle'
                              : 'Bu metrik nasıl hesaplanır?',
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: AppTextStyles.labelMuted.copyWith(
                            color: palette.textSecondary,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ),
                      Icon(
                        _showMethodologyDetails
                            ? Icons.expand_less_rounded
                            : Icons.expand_more_rounded,
                        size: 16,
                        color: palette.textMuted,
                      ),
                    ],
                  ),
                ),
              ),
              AppSpacing.hSm,
              OutlinedButton.icon(
                onPressed: _openImagePreview,
                icon: const Icon(Icons.image_outlined, size: 15),
                label: const Text('Post / Story'),
                style: OutlinedButton.styleFrom(
                  foregroundColor: accent,
                  side: BorderSide(color: accent.withValues(alpha: 0.45)),
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppSpacing.s12,
                    vertical: AppSpacing.xs,
                  ),
                  minimumSize: const Size(0, 34),
                  shape: RoundedRectangleBorder(
                    borderRadius: AppRadius.buttonRadius,
                  ),
                  textStyle: AppTextStyles.badge.copyWith(
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ),
            ],
          ),
          if (_showMethodologyDetails) ...[
            AppSpacing.vSm,
            Container(
              width: double.infinity,
              padding: AppSpacing.cardPadding,
              decoration: BoxDecoration(
                color: palette.surfaceSecondary.withValues(
                  alpha: palette.isDark ? 0.45 : 0.65,
                ),
                borderRadius: AppRadius.medium,
                border: Border.all(color: palette.border),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  if (!isSummary) ...[
                    Text(
                      'Neden "Adil Sıra Puanı" var?',
                      style: AppTextStyles.badge.copyWith(
                        color: palette.textPrimary,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    AppSpacing.vXs,
                    Text(
                      card.adjustmentPlainExplanation,
                      style: AppTextStyles.labelMuted.copyWith(
                        color: palette.textSecondary,
                        height: 1.4,
                      ),
                    ),
                    AppSpacing.vSm,
                    Text(
                      'Bir grupta 5 kulüpten az takım varsa adil kıyas olmayacağı için "Sıralama Yok" yazar.',
                      style: AppTextStyles.labelMuted.copyWith(
                        color: palette.textMuted,
                        height: 1.35,
                      ),
                    ),
                    AppSpacing.vSm,
                    Divider(height: 1, color: palette.divider),
                    AppSpacing.vSm,
                  ],
                  Text(
                    card.footnoteLine1.orPlaceholder(),
                    style: AppTextStyles.labelMuted.copyWith(
                      color: palette.textMuted,
                      height: 1.35,
                    ),
                  ),
                  if (card.footnoteLine2.isUsable) ...[
                    AppSpacing.vXs,
                    Text(
                      card.footnoteLine2,
                      style: AppTextStyles.labelMuted.copyWith(
                        fontFamily: AppTextStyles.monoFontFamily,
                        color: palette.textSecondary,
                        fontFeatures: const [FontFeature.tabularFigures()],
                      ),
                    ),
                  ],
                  if (card.leagueBasis.isUsable) ...[
                    AppSpacing.vXs,
                    Text(
                      'Lig tanımı: ${card.leagueBasis}.',
                      style: AppTextStyles.labelMuted.copyWith(
                        color: palette.textMuted,
                        height: 1.35,
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _TonePill extends StatelessWidget {
  final String label;
  final Color color;
  final IconData? icon;

  const _TonePill({
    required this.label,
    required this.color,
    this.icon,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.sm,
        vertical: AppSpacing.xs,
      ),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: AppRadius.chipRadius,
        border: Border.all(color: color.withValues(alpha: 0.32)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (icon != null) ...[
            Icon(icon, size: 13, color: color),
            AppSpacing.hXs,
          ],
          Flexible(
            child: Text(
              label,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: AppTextStyles.badge.copyWith(
                color: color,
                fontWeight: FontWeight.w700,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _RankPercentileBar extends StatelessWidget {
  final ScopeRankInfo highlightRank;
  final int sampleN;
  final Color accent;
  final AppColorPalette palette;

  const _RankPercentileBar({
    required this.highlightRank,
    required this.sampleN,
    required this.accent,
    required this.palette,
  });

  @override
  Widget build(BuildContext context) {
    final pct = (highlightRank.percentile ?? 0.0).clamp(0.0, 100.0);
    final rk = highlightRank.rank ?? 0;
    final tot = highlightRank.totalClubs;
    final scopeLabel = highlightRank.scopeLabel.orPlaceholder('Lig');
    final topPct = math.max(1, (100.0 - pct).ceil());
    final summaryText = pct >= 50.0
        ? '$scopeLabel: $rk. Sıra / $tot · En İyi %$topPct · n=$sampleN'
        : '$scopeLabel: $rk. Sıra / $tot · n=$sampleN';

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Expanded(
              child: Text(
                summaryText,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: AppTextStyles.badge.copyWith(
                  fontSize: 11.5,
                  fontWeight: FontWeight.w700,
                  color: palette.textPrimary,
                  fontFeatures: const [FontFeature.tabularFigures()],
                ),
              ),
            ),
            AppSpacing.hSm,
            Text(
              '%${pct.toStringAsFixed(1)}',
              style: AppTextStyles.officialTime.copyWith(
                fontFamily: AppTextStyles.monoFontFamily,
                fontSize: 12.5,
                fontWeight: FontWeight.w700,
                color: accent,
              ),
            ),
          ],
        ),
        AppSpacing.vXs,
        ClipRRect(
          borderRadius: AppRadius.full,
          child: LinearProgressIndicator(
            value: pct / 100.0,
            minHeight: 7,
            backgroundColor: palette.progressTrack,
            valueColor: AlwaysStoppedAnimation<Color>(accent),
          ),
        ),
      ],
    );
  }
}

class _SecondaryMetricTile extends StatelessWidget {
  final String label;
  final String value;
  final AppColorPalette palette;

  const _SecondaryMetricTile({
    required this.label,
    required this.value,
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
        color: palette.surface.withValues(alpha: palette.isDark ? 0.45 : 0.75),
        borderRadius: AppRadius.medium,
        border: Border.all(color: palette.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            label.orPlaceholder(),
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: AppTextStyles.labelMuted.copyWith(
              fontSize: 10.5,
              color: palette.textMuted,
            ),
          ),
          AppSpacing.vXs,
          Text(
            value.orPlaceholder(),
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: AppTextStyles.officialTime.copyWith(
              fontFamily: AppTextStyles.monoFontFamily,
              fontSize: 13.5,
              fontWeight: FontWeight.w700,
              color: palette.textPrimary,
            ),
          ),
        ],
      ),
    );
  }
}

class _ScopeRankStrip extends StatelessWidget {
  final Map<String, ScopeRankInfo> rankings;
  final String leagueName;
  final String province;
  final Color accent;
  final AppColorPalette palette;

  const _ScopeRankStrip({
    required this.rankings,
    required this.leagueName,
    required this.province,
    required this.accent,
    required this.palette,
  });

  @override
  Widget build(BuildContext context) {
    final items = <(String, ScopeRankInfo?)>[
      ('YARIŞ', rankings['turkiye_genel']),
      (StringUtils.toTurkishUpper(leagueName), rankings['lig_bazli']),
      (
        province.isUsable ? StringUtils.toTurkishUpper(province) : 'İL BAZLI',
        rankings['il_bazli'],
      ),
    ];

    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.sm,
        vertical: AppSpacing.sm,
      ),
      decoration: BoxDecoration(
        color: palette.surfaceSecondary.withValues(
          alpha: palette.isDark ? 0.35 : 0.55,
        ),
        borderRadius: AppRadius.medium,
        border: Border.all(color: palette.border),
      ),
      child: Row(
        children: [
          for (var i = 0; i < items.length; i++) ...[
            if (i > 0)
              Container(
                width: 1,
                height: 30,
                margin: const EdgeInsets.symmetric(horizontal: AppSpacing.xs),
                color: palette.divider,
              ),
            Expanded(
              child: _ScopeCell(
                title: items[i].$1,
                info: items[i].$2,
                accent: accent,
                palette: palette,
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _ScopeCell extends StatelessWidget {
  final String title;
  final ScopeRankInfo? info;
  final Color accent;
  final AppColorPalette palette;

  const _ScopeCell({
    required this.title,
    required this.info,
    required this.accent,
    required this.palette,
  });

  @override
  Widget build(BuildContext context) {
    final avail = info != null && info!.rankAvailable;
    final rankText = avail
        ? '#${info!.rank} / ${info!.totalClubs}'
        : 'Sıralama Yok';
    final subText = avail
        ? '%${info!.percentile!.toStringAsFixed(1)}'
        : (info != null ? 'n=${info!.totalClubs} (<5)' : '-');

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          title,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: AppTextStyles.labelMuted.copyWith(
            fontSize: 9.5,
            fontWeight: FontWeight.w700,
            letterSpacing: 0.4,
            color: palette.textMuted,
          ),
        ),
        const SizedBox(height: 2),
        Row(
          children: [
            Flexible(
              child: Text(
                rankText,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: AppTextStyles.laneRank.copyWith(
                  fontFamily: AppTextStyles.monoFontFamily,
                  fontSize: avail ? 12.5 : 10.5,
                  fontWeight: FontWeight.w700,
                  color: avail ? palette.textPrimary : palette.textMuted,
                ),
              ),
            ),
            if (avail) ...[
              AppSpacing.hXs,
              Text(
                subText,
                style: AppTextStyles.labelMuted.copyWith(
                  fontFamily: AppTextStyles.monoFontFamily,
                  fontSize: 10.5,
                  fontWeight: FontWeight.w600,
                  color: accent,
                  fontFeatures: const [FontFeature.tabularFigures()],
                ),
              ),
            ],
          ],
        ),
      ],
    );
  }
}

/// Sunucudan dinamik üretilen 1080×1080 (Post) ve 1080×1920 (Story) PNG önizleme penceresi.
class ClubCardImagePreviewSheet extends StatefulWidget {
  final ClubAchievementCardModel card;
  final List<ClubAchievementCardModel> availableCards;
  final SwimRepository repository;

  const ClubCardImagePreviewSheet({
    super.key,
    required this.card,
    this.availableCards = const [],
    required this.repository,
  });

  static Future<void> show(
    BuildContext context, {
    required ClubAchievementCardModel card,
    List<ClubAchievementCardModel> availableCards = const [],
    required SwimRepository repository,
  }) {
    FocusManager.instance.primaryFocus?.unfocus();
    return AppBottomSheet.show<void>(
      context,
      builder: (_) => AppBottomSheet(
        child: ClubCardImagePreviewSheet(
          card: card,
          availableCards: availableCards,
          repository: repository,
        ),
      ),
    );
  }

  @override
  State<ClubCardImagePreviewSheet> createState() =>
      _ClubCardImagePreviewSheetState();
}

class _ClubCardImagePreviewSheetState extends State<ClubCardImagePreviewSheet> {
  late ClubAchievementCardModel _activeCard;
  String _selectedFormat = 'post'; // 'post' | 'story'
  bool _isLoading = true;
  String? _error;
  Uint8List? _imageBytes;

  List<ClubAchievementCardModel> get _cardChoices =>
      widget.availableCards.isNotEmpty
          ? widget.availableCards
          : <ClubAchievementCardModel>[widget.card];

  @override
  void initState() {
    super.initState();
    _activeCard = widget.card;
    _loadImage();
  }

  Future<void> _loadImage() async {
    final targetCard = _activeCard;
    final targetFormat = _selectedFormat;
    setState(() {
      _isLoading = true;
      _error = null;
    });
    try {
      final bytes = await widget.repository.fetchClubCardImageBytes(
        targetCard.meet.id,
        targetCard.clubId,
        format: targetFormat,
        category: targetCard.category,
      );
      if (!mounted) return;
      if (_activeCard.category != targetCard.category ||
          _selectedFormat != targetFormat) {
        return;
      }
      setState(() {
        _imageBytes = bytes;
        _isLoading = false;
      });
    } catch (_) {
      if (!mounted) return;
      if (_activeCard.category != targetCard.category ||
          _selectedFormat != targetFormat) {
        return;
      }
      setState(() {
        _error = 'PNG kart görseli yüklenemedi.';
        _isLoading = false;
      });
    }
  }

  Future<void> _openImageInBrowser() async {
    final card = _activeCard;
    final rawUrl = _selectedFormat == 'story'
        ? (card.storyImageUrl.isUsable
            ? card.storyImageUrl!
            : widget.repository.buildClubCardImageUrl(
                card.meet.id,
                card.clubId,
                format: 'story',
                category: card.category,
              ))
        : (card.postImageUrl.isUsable
            ? card.postImageUrl!
            : widget.repository.buildClubCardImageUrl(
                card.meet.id,
                card.clubId,
                format: 'post',
                category: card.category,
              ));
    final uri = Uri.tryParse(rawUrl);
    if (uri == null) return;
    final launched = await launchUrl(uri, mode: LaunchMode.externalApplication);
    if (!launched && mounted) {
      unawaited(HapticsHelper.error());
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Görsel bağlantısı açılamadı.')),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;
    final isStory = _selectedFormat == 'story';
    final choices = _cardChoices;

    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    StringUtils.toTitleCase(_activeCard.clubName.orPlaceholder()),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: AppTextStyles.cardTitle.copyWith(
                      color: palette.textPrimary,
                    ),
                  ),
                  Text(
                    _activeCard.title.orPlaceholder(),
                    style: AppTextStyles.labelMuted.copyWith(
                      color: palette.textSecondary,
                    ),
                  ),
                ],
              ),
            ),
            IconButton(
              tooltip: 'Kapat',
              onPressed: () => Navigator.of(context).pop(),
              icon: Icon(Icons.close_rounded, color: palette.textSecondary),
            ),
          ],
        ),
        if (choices.length > 1) ...[
          AppSpacing.vSm,
          Wrap(
            spacing: AppSpacing.sm,
            runSpacing: AppSpacing.xs,
            children: [
              for (final choice in choices)
                ModernFilterChip(
                  label: '${choice.categoryCode} · ${choice.title}',
                  isSelected: _activeCard.category == choice.category,
                  onTap: () {
                    if (_activeCard.category == choice.category) return;
                    setState(() => _activeCard = choice);
                    _loadImage();
                  },
                ),
            ],
          ),
        ],
        AppSpacing.v12,
        Row(
          children: [
            ModernFilterChip(
              label: 'Post (768×1024)',
              isSelected: !isStory,
              onTap: () {
                if (_selectedFormat == 'post') return;
                setState(() => _selectedFormat = 'post');
                _loadImage();
              },
            ),
            AppSpacing.hSm,
            ModernFilterChip(
              label: 'Story (768×1024)',
              isSelected: isStory,
              onTap: () {
                if (_selectedFormat == 'story') return;
                setState(() => _selectedFormat = 'story');
                _loadImage();
              },
            ),
          ],
        ),
        AppSpacing.vMd,
        // Görüntü gelmeden önce sabit AspectRatio ile sıçramayı önle
        Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(
              maxWidth: 360,
            ),
            child: ClipRRect(
              borderRadius: AppRadius.radius16,
              child: AspectRatio(
                aspectRatio: 3 / 4,
                child: AnimatedSwitcher(
                  duration: const Duration(milliseconds: 220),
                  child: _isLoading
                      ? const AppSkeleton(
                          key: ValueKey('loading'),
                          width: double.infinity,
                          height: double.infinity,
                        )
                      : _error != null || _imageBytes == null
                          ? Container(
                              key: const ValueKey('error'),
                              color: palette.surfaceSecondary,
                              padding: AppSpacing.cardPadding,
                              child: Column(
                                mainAxisAlignment: MainAxisAlignment.center,
                                children: [
                                  Icon(
                                    Icons.broken_image_outlined,
                                    size: 32,
                                    color: palette.textMuted,
                                  ),
                                  AppSpacing.vSm,
                                  Text(
                                    _error ?? 'Görsel alınamadı.',
                                    textAlign: TextAlign.center,
                                    style: AppTextStyles.clubName.copyWith(
                                      color: palette.textSecondary,
                                    ),
                                  ),
                                  AppSpacing.v12,
                                  OutlinedButton.icon(
                                    onPressed: _loadImage,
                                    icon: const Icon(Icons.refresh_rounded, size: 16),
                                    label: const Text('Tekrar Dene'),
                                  ),
                                ],
                              ),
                            )
                          : Image.memory(
                              _imageBytes!,
                              key: ValueKey(
                                'img_${_activeCard.category}_$_selectedFormat',
                              ),
                              fit: BoxFit.contain,
                            ),
                ),
              ),
            ),
          ),
        ),
        AppSpacing.vMd,
        FilledButton.icon(
          onPressed: _openImageInBrowser,
          icon: const Icon(Icons.download_rounded, size: 18),
          label: Text(
            isStory
                ? 'Story PNG Görselini Aç / İndir'
                : 'Post PNG Görselini Aç / İndir',
          ),
          style: FilledButton.styleFrom(
            backgroundColor: palette.primary,
            foregroundColor: palette.activeChipText,
            padding: const EdgeInsets.symmetric(vertical: AppSpacing.s12),
            shape: RoundedRectangleBorder(
              borderRadius: AppRadius.buttonRadius,
            ),
          ),
        ),
      ],
    );
  }
}

/// Yarışın genelinde her bir metrik (A–I) için özet KPI ve 1. sıradaki lider kulüp kartı.
class MeetMetricSummaryTile extends StatelessWidget {
  final MeetMetricSummary summary;
  final bool isSelected;
  final VoidCallback onTap;

  const MeetMetricSummaryTile({
    super.key,
    required this.summary,
    required this.isSelected,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;
    final accent = clubCardCategoryColor(palette, summary.category);
    final leader = summary.leader;

    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: onTap,
      child: SizedBox(
        width: 262,
        child: SoftGlassPanel(
          level: isSelected ? 1 : 2,
          borderRadius: AppRadius.cardRadius,
          borderColor: isSelected
              ? accent
              : accent.withValues(alpha: 0.28),
          padding: AppSpacing.cardPadding,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Container(
                    width: 24,
                    height: 24,
                    decoration: BoxDecoration(
                      color: isSelected
                          ? accent
                          : accent.withValues(alpha: 0.16),
                      borderRadius: AppRadius.small,
                    ),
                    alignment: Alignment.center,
                    child: Text(
                      summary.code.orPlaceholder('•'),
                      style: AppTextStyles.badge.copyWith(
                        fontFamily: AppTextStyles.monoFontFamily,
                        fontSize: 11.5,
                        fontWeight: FontWeight.w800,
                        color: isSelected ? palette.activeChipText : accent,
                      ),
                    ),
                  ),
                  AppSpacing.hSm,
                  Expanded(
                    child: Text(
                      summary.title.orPlaceholder(),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: AppTextStyles.athleteName.copyWith(
                        fontSize: 13,
                        fontWeight: FontWeight.w700,
                        color: palette.textPrimary,
                      ),
                    ),
                  ),
                  AppSpacing.hXs,
                  Icon(
                    isSelected
                        ? Icons.check_circle_rounded
                        : Icons.filter_list_rounded,
                    size: 16,
                    color: isSelected ? accent : palette.textMuted,
                  ),
                ],
              ),
              AppSpacing.vSm,
              Row(
                crossAxisAlignment: CrossAxisAlignment.baseline,
                textBaseline: TextBaseline.alphabetic,
                children: [
                  Text(
                    summary.headlineValue.orPlaceholder(),
                    style: AppTextStyles.metricHero.copyWith(
                      fontFamily: AppTextStyles.monoFontFamily,
                      fontSize: 23,
                      fontWeight: FontWeight.w800,
                      color: accent,
                      height: 1.05,
                    ),
                  ),
                  AppSpacing.hSm,
                  Expanded(
                    child: Text(
                      '${summary.eligibleClubs.humanizedCount()} kulüp',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      textAlign: TextAlign.end,
                      style: AppTextStyles.labelMuted.copyWith(
                        fontSize: 11,
                        color: palette.textMuted,
                        fontFeatures: const [FontFeature.tabularFigures()],
                      ),
                    ),
                  ),
                ],
              ),
              AppSpacing.vXs,
              Text(
                summary.summaryText.orPlaceholder(summary.plainExplanation),
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: AppTextStyles.labelMuted.copyWith(
                  fontSize: 11.5,
                  height: 1.35,
                  color: palette.textSecondary,
                ),
              ),
              const Spacer(),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.symmetric(
                  horizontal: AppSpacing.sm,
                  vertical: AppSpacing.xs,
                ),
                decoration: BoxDecoration(
                  color: palette.surfaceSecondary.withValues(
                    alpha: palette.isDark ? 0.50 : 0.75,
                  ),
                  borderRadius: AppRadius.small,
                  border: Border.all(
                    color: isSelected
                        ? accent.withValues(alpha: 0.40)
                        : palette.border,
                  ),
                ),
                child: leader != null
                    ? Row(
                        children: [
                          Icon(
                            Icons.emoji_events_outlined,
                            size: 14,
                            color: accent,
                          ),
                          AppSpacing.hXs,
                          Expanded(
                            child: Text(
                              StringUtils.toTitleCase(
                                leader.clubName.orPlaceholder(),
                              ),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: AppTextStyles.badge.copyWith(
                                fontSize: 11,
                                fontWeight: FontWeight.w600,
                                color: palette.textPrimary,
                              ),
                            ),
                          ),
                          AppSpacing.hSm,
                          Text(
                            leader.valueDisplay.orPlaceholder(),
                            style: AppTextStyles.officialTime.copyWith(
                              fontFamily: AppTextStyles.monoFontFamily,
                              fontSize: 11.5,
                              fontWeight: FontWeight.w700,
                              color: accent,
                            ),
                          ),
                        ],
                      )
                    : Text(
                        'Sıralamaya giren lider kulüp yok',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: AppTextStyles.labelMuted.copyWith(
                          fontSize: 11,
                          color: palette.textMuted,
                        ),
                      ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Kulübün o müsabakadaki TÜM uygun metriklerini (A–I) tek bir takım kartında toplar.
///
/// En az 8 geçerli yarış eşiğini geçemeyen kulüplerde sıralama ve yüzdelik olmadan
/// dürüst "Kulüp İçi Takım Özeti" görünümünü sunar.
class ClubUnifiedCardWidget extends StatefulWidget {
  final ClubCardsEntry entry;
  final SwimRepository repository;
  final bool showClubHeader;
  final bool highlightAsMyClub;
  final bool initiallyExpandAll;
  final String? activeMetricCategory;
  final VoidCallback? onClubTap;

  const ClubUnifiedCardWidget({
    super.key,
    required this.entry,
    required this.repository,
    this.showClubHeader = true,
    this.highlightAsMyClub = false,
    this.initiallyExpandAll = false,
    this.activeMetricCategory,
    this.onClubTap,
  });

  @override
  State<ClubUnifiedCardWidget> createState() => _ClubUnifiedCardWidgetState();
}

class _ClubUnifiedCardWidgetState extends State<ClubUnifiedCardWidget> {
  static const int _collapsedMetricLimit = 4;

  late bool _showAllMetrics;
  String? _expandedMetricCategory;
  bool _showMethodologyDetails = false;

  @override
  void initState() {
    super.initState();
    _showAllMetrics = widget.initiallyExpandAll;
    _expandedMetricCategory = widget.activeMetricCategory;
  }

  @override
  void didUpdateWidget(covariant ClubUnifiedCardWidget oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.activeMetricCategory != oldWidget.activeMetricCategory &&
        widget.activeMetricCategory != null) {
      _expandedMetricCategory = widget.activeMetricCategory;
    }
  }

  List<ClubUnifiedMetricRow> get _orderedMetrics {
    final rows = List<ClubUnifiedMetricRow>.from(widget.entry.unifiedMetrics);
    final activeCat = widget.activeMetricCategory;
    if (activeCat != null) {
      final idx = rows.indexWhere((r) => r.category == activeCat);
      if (idx > 0) {
        final chosen = rows.removeAt(idx);
        rows.insert(0, chosen);
      }
    }
    return rows;
  }

  void _openImagePreview() {
    final cards = widget.entry.achievementCards;
    if (cards.isEmpty) return;
    ClubAchievementCardModel initialCard =
        widget.entry.primaryCard ?? cards.first;
    final activeCat = widget.activeMetricCategory;
    if (activeCat != null) {
      for (final c in cards) {
        if (c.category == activeCat) {
          initialCard = c;
          break;
        }
      }
    }
    ClubCardImagePreviewSheet.show(
      context,
      card: initialCard,
      availableCards: cards,
      repository: widget.repository,
    );
  }

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;
    final entry = widget.entry;
    final primaryCard = entry.primaryCard ??
        (entry.achievementCards.isNotEmpty ? entry.achievementCards.first : null);
    final metrics = _orderedMetrics;
    final activeRow = widget.activeMetricCategory != null
        ? entry.metricByCategory(widget.activeMetricCategory!)
        : null;
    final spotlightCategory = activeRow?.category ??
        primaryCard?.category ??
        (metrics.isNotEmpty ? metrics.first.category : 'club_summary');
    final accent = clubCardCategoryColor(palette, spotlightCategory);
    final displayClubName = StringUtils.toTitleCase(entry.clubName.orPlaceholder());
    final visibleMetrics = _showAllMetrics || metrics.length <= _collapsedMetricLimit
        ? metrics
        : metrics.take(_collapsedMetricLimit).toList();
    final hiddenCount = metrics.length - visibleMetrics.length;

    return SoftGlassPanel(
      level: 2,
      borderRadius: AppRadius.cardRadius,
      borderColor: widget.highlightAsMyClub
          ? accent.withValues(alpha: 0.68)
          : accent.withValues(alpha: 0.28),
      padding: AppSpacing.cardPadding,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // 1. Üst Rozet Satırı: Lig + İl + Hızlı Özet + Kulübüm
          Wrap(
            spacing: AppSpacing.sm,
            runSpacing: AppSpacing.xs,
            children: [
              _TonePill(
                label: entry.league.rangeLabel.isUsable
                    ? '${entry.league.name} · ${entry.league.rangeLabel}'
                    : entry.league.name,
                color: accent,
                icon: entry.eligibleForRanking
                    ? Icons.workspace_premium_rounded
                    : Icons.groups_outlined,
              ),
              if (entry.province.isUsable)
                _TonePill(
                  label: StringUtils.toTitleCase(entry.province),
                  color: palette.textSecondary,
                  icon: Icons.location_on_outlined,
                ),
              _TonePill(
                label:
                    '${entry.meetAthletes.humanizedCount()} sporcu · ${entry.validStarts.humanizedCount()} yarış',
                color: palette.textSecondary,
                icon: Icons.pool_rounded,
              ),
              if (widget.highlightAsMyClub)
                _TonePill(
                  label: 'Kulübüm',
                  color: palette.statusWarning,
                  icon: Icons.star_rounded,
                ),
            ],
          ),
          AppSpacing.v12,

          // 2. Kulüp Başlığı (Müsabaka ekranında görünür)
          if (widget.showClubHeader) ...[
            GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTap: widget.onClubTap,
              child: Row(
                children: [
                  Container(
                    width: 42,
                    height: 42,
                    decoration: BoxDecoration(
                      color: accent.withValues(alpha: 0.14),
                      borderRadius: AppRadius.medium,
                      border: Border.all(
                        color: accent.withValues(alpha: 0.45),
                      ),
                    ),
                    alignment: Alignment.center,
                    child: Text(
                      clubMonogram(entry.clubName),
                      style: AppTextStyles.badge.copyWith(
                        fontFamily: AppTextStyles.displayFontFamily,
                        fontSize: 13,
                        fontWeight: FontWeight.w800,
                        color: accent,
                      ),
                    ),
                  ),
                  AppSpacing.h12,
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          displayClubName,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: AppTextStyles.cardTitle.copyWith(
                            fontSize: 15.5,
                            fontWeight: FontWeight.w700,
                            color: palette.textPrimary,
                          ),
                        ),
                        if (primaryCard != null &&
                            primaryCard.meet.name.isUsable) ...[
                          const SizedBox(height: 2),
                          Text(
                            '${StringUtils.toTitleCase(primaryCard.meet.name)} · ${primaryCard.meet.startDate.orPlaceholder()}',
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: AppTextStyles.labelMuted.copyWith(
                              color: palette.textSecondary,
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
                  if (widget.onClubTap != null)
                    Icon(
                      Icons.chevron_right_rounded,
                      size: 20,
                      color: palette.textMuted,
                    ),
                ],
              ),
            ),
            AppSpacing.v12,
          ],

          // 3. Öne Çıkan Alan Bandı veya Eşik Altı Takım Özeti
          if (entry.eligibleForRanking)
            _buildSpotlightBanner(
              palette: palette,
              accent: accent,
              activeRow: activeRow,
              primaryCard: primaryCard,
            )
          else
            _buildSummaryOnlyBanner(
              palette: palette,
              accent: accent,
              primaryCard: primaryCard,
            ),

          // 4. Kulübün Tüm Metrikleri (Tek Kartta Birleştirilmiş Liste)
          if (metrics.isNotEmpty) ...[
            AppSpacing.v12,
            Row(
              children: [
                Expanded(
                  child: Text(
                    'TÜM TAKIM METRİKLERİ (${metrics.length})',
                    style: AppTextStyles.labelMuted.copyWith(
                      fontSize: 10.5,
                      fontWeight: FontWeight.w700,
                      letterSpacing: 0.6,
                      color: palette.textMuted,
                    ),
                  ),
                ),
                Text(
                  'Detay için dokun',
                  style: AppTextStyles.labelMuted.copyWith(
                    fontSize: 10.5,
                    color: palette.textMuted,
                  ),
                ),
              ],
            ),
            AppSpacing.vSm,
            for (var i = 0; i < visibleMetrics.length; i++) ...[
              if (i > 0) AppSpacing.vSm,
              _UnifiedMetricRowTile(
                row: visibleMetrics[i],
                leagueShortName: entry.league.shortName,
                province: entry.province,
                isExpanded:
                    _expandedMetricCategory == visibleMetrics[i].category,
                isActiveFilter:
                    widget.activeMetricCategory == visibleMetrics[i].category,
                palette: palette,
                onTap: () {
                  setState(() {
                    if (_expandedMetricCategory == visibleMetrics[i].category) {
                      _expandedMetricCategory = null;
                    } else {
                      _expandedMetricCategory = visibleMetrics[i].category;
                    }
                  });
                },
              ),
            ],
            if (metrics.length > _collapsedMetricLimit) ...[
              AppSpacing.vSm,
              GestureDetector(
                behavior: HitTestBehavior.opaque,
                onTap: () => setState(() => _showAllMetrics = !_showAllMetrics),
                child: Container(
                  width: double.infinity,
                  padding: const EdgeInsets.symmetric(
                    vertical: AppSpacing.sm,
                    horizontal: AppSpacing.s12,
                  ),
                  decoration: BoxDecoration(
                    color: palette.surfaceSecondary.withValues(
                      alpha: palette.isDark ? 0.35 : 0.60,
                    ),
                    borderRadius: AppRadius.medium,
                    border: Border.all(color: palette.border),
                  ),
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      Text(
                        _showAllMetrics
                            ? 'Daha az metrik göster'
                            : 'Diğer $hiddenCount metriği göster',
                        style: AppTextStyles.badge.copyWith(
                          color: palette.primary,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      AppSpacing.hXs,
                      Icon(
                        _showAllMetrics
                            ? Icons.expand_less_rounded
                            : Icons.expand_more_rounded,
                        size: 16,
                        color: palette.primary,
                      ),
                    ],
                  ),
                ),
              ),
            ],
          ],

          // 5. Alt Bilgi: Hesaplama Açıklaması + Post / Story Görsel Önizleme
          AppSpacing.v12,
          Divider(height: 1, color: palette.divider),
          AppSpacing.vSm,
          Row(
            children: [
              Expanded(
                child: GestureDetector(
                  behavior: HitTestBehavior.opaque,
                  onTap: () => setState(
                    () => _showMethodologyDetails = !_showMethodologyDetails,
                  ),
                  child: Row(
                    children: [
                      Icon(
                        Icons.info_outline_rounded,
                        size: 15,
                        color: palette.textMuted,
                      ),
                      AppSpacing.hXs,
                      Flexible(
                        child: Text(
                          _showMethodologyDetails
                              ? 'Açıklamayı Gizle'
                              : 'Bu metrikler nasıl hesaplanır?',
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: AppTextStyles.labelMuted.copyWith(
                            color: palette.textSecondary,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ),
                      Icon(
                        _showMethodologyDetails
                            ? Icons.expand_less_rounded
                            : Icons.expand_more_rounded,
                        size: 16,
                        color: palette.textMuted,
                      ),
                    ],
                  ),
                ),
              ),
              if (entry.achievementCards.isNotEmpty) ...[
                AppSpacing.hSm,
                OutlinedButton.icon(
                  onPressed: _openImagePreview,
                  icon: const Icon(Icons.image_outlined, size: 15),
                  label: const Text('Post / Story'),
                  style: OutlinedButton.styleFrom(
                    foregroundColor: accent,
                    side: BorderSide(color: accent.withValues(alpha: 0.45)),
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppSpacing.s12,
                      vertical: AppSpacing.xs,
                    ),
                    minimumSize: const Size(0, 34),
                    shape: RoundedRectangleBorder(
                      borderRadius: AppRadius.buttonRadius,
                    ),
                    textStyle: AppTextStyles.badge.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
              ],
            ],
          ),
          if (_showMethodologyDetails && primaryCard != null) ...[
            AppSpacing.vSm,
            _buildMethodologyBox(palette: palette, primaryCard: primaryCard),
          ],
        ],
      ),
    );
  }

  Widget _buildSpotlightBanner({
    required AppColorPalette palette,
    required Color accent,
    required ClubUnifiedMetricRow? activeRow,
    required ClubAchievementCardModel? primaryCard,
  }) {
    final isFilteredSpotlight = activeRow != null;
    final tagLabel = isFilteredSpotlight
        ? 'SEÇİLİ METRİK · ${activeRow.code}'
        : (primaryCard != null
            ? 'EN GÜÇLÜ ALAN · ${primaryCard.categoryCode}'
            : 'ÖNE ÇIKAN ALAN');
    final title = isFilteredSpotlight
        ? activeRow.title
        : (primaryCard?.title ?? '');
    final value = isFilteredSpotlight
        ? activeRow.valueDisplay
        : (primaryCard?.heroMetric.value ?? '—');
    final detail = isFilteredSpotlight
        ? activeRow.detailDisplay
        : (primaryCard?.heroMetric.subtitle ?? '');
    final explanation = isFilteredSpotlight
        ? activeRow.plainExplanation
        : (primaryCard?.resolvedExplanation ?? '');
    final rankInfo = isFilteredSpotlight
        ? activeRow.activeRank
        : primaryCard?.highlightRank;
    final sampleN = isFilteredSpotlight
        ? activeRow.n
        : (primaryCard?.transparency?.n ?? widget.entry.validStarts);

    return Container(
      width: double.infinity,
      padding: AppSpacing.cardPadding,
      decoration: BoxDecoration(
        color: palette.surfaceSecondary.withValues(
          alpha: palette.isDark ? 0.55 : 0.72,
        ),
        borderRadius: AppRadius.radius16,
        border: Border.all(color: accent.withValues(alpha: 0.28)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  tagLabel,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: AppTextStyles.badge.copyWith(
                    color: accent,
                    fontWeight: FontWeight.w700,
                    letterSpacing: 0.5,
                  ),
                ),
              ),
              if (widget.entry.achievementCards.length > 1 &&
                  !isFilteredSpotlight)
                Text(
                  '${widget.entry.achievementCards.length} öne çıkan alan',
                  style: AppTextStyles.labelMuted.copyWith(
                    fontSize: 10.5,
                    color: palette.textMuted,
                  ),
                ),
            ],
          ),
          AppSpacing.vSm,
          Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Text(
                value.orPlaceholder(),
                style: AppTextStyles.metricHero.copyWith(
                  fontFamily: AppTextStyles.monoFontFamily,
                  fontSize: 28,
                  fontWeight: FontWeight.w800,
                  color: palette.textPrimary,
                  height: 1.05,
                ),
              ),
              AppSpacing.h12,
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      title.orPlaceholder(),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: AppTextStyles.athleteName.copyWith(
                        fontSize: 13.5,
                        fontWeight: FontWeight.w700,
                        color: accent,
                      ),
                    ),
                    if (detail.isUsable)
                      Text(
                        detail,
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
            ],
          ),
          if (explanation.isUsable) ...[
            AppSpacing.vSm,
            Text(
              explanation,
              style: AppTextStyles.labelMuted.copyWith(
                fontSize: 11.5,
                height: 1.38,
                color: palette.textSecondary,
              ),
            ),
          ],
          if (rankInfo != null && rankInfo.rankAvailable) ...[
            AppSpacing.v12,
            _RankPercentileBar(
              highlightRank: rankInfo,
              sampleN: sampleN,
              accent: accent,
              palette: palette,
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildSummaryOnlyBanner({
    required AppColorPalette palette,
    required Color accent,
    required ClubAchievementCardModel? primaryCard,
  }) {
    final entry = widget.entry;
    return Container(
      width: double.infinity,
      padding: AppSpacing.cardPadding,
      decoration: BoxDecoration(
        color: palette.surfaceSecondary.withValues(
          alpha: palette.isDark ? 0.55 : 0.72,
        ),
        borderRadius: AppRadius.radius16,
        border: Border.all(color: accent.withValues(alpha: 0.25)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'KULÜP İÇİ TAKIM ÖZETİ',
            style: AppTextStyles.badge.copyWith(
              color: accent,
              fontWeight: FontWeight.w700,
              letterSpacing: 0.5,
            ),
          ),
          AppSpacing.vSm,
          Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Text(
                entry.validStarts.humanizedCount(),
                style: AppTextStyles.metricHero.copyWith(
                  fontFamily: AppTextStyles.monoFontFamily,
                  fontSize: 28,
                  fontWeight: FontWeight.w800,
                  color: palette.textPrimary,
                  height: 1.05,
                ),
              ),
              AppSpacing.h12,
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Geçerli Resmi Yarış',
                      style: AppTextStyles.athleteName.copyWith(
                        fontSize: 13.5,
                        fontWeight: FontWeight.w700,
                        color: accent,
                      ),
                    ),
                    Text(
                      '${entry.meetAthletes} sporcu · ${entry.debutantStarts} ilk yarış · ${entry.dsqCount} DSQ',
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
            ],
          ),
          AppSpacing.vSm,
          Container(
            width: double.infinity,
            padding: const EdgeInsets.symmetric(
              horizontal: AppSpacing.s12,
              vertical: AppSpacing.sm,
            ),
            decoration: BoxDecoration(
              color: palette.primary.withValues(alpha: 0.08),
              borderRadius: AppRadius.small,
            ),
            child: Text(
              'Sıralama ve yüzdelik içermez · 8 geçerli yarışın altındaki kulüpler sıralamaya girmez, sadece takım özeti gösterilir.',
              style: AppTextStyles.labelMuted.copyWith(
                color: palette.textSecondary,
                fontWeight: FontWeight.w600,
                height: 1.35,
              ),
            ),
          ),
          if (primaryCard != null && primaryCard.secondaryStats.isNotEmpty) ...[
            AppSpacing.v12,
            Row(
              children: [
                for (var i = 0; i < primaryCard.secondaryStats.length; i++) ...[
                  if (i > 0) AppSpacing.hSm,
                  Expanded(
                    child: _SecondaryMetricTile(
                      label: primaryCard.secondaryStats[i].label,
                      value: primaryCard.secondaryStats[i].value,
                      palette: palette,
                    ),
                  ),
                ],
              ],
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildMethodologyBox({
    required AppColorPalette palette,
    required ClubAchievementCardModel primaryCard,
  }) {
    final medals = primaryCard.medalsInfo;
    return Container(
      width: double.infinity,
      padding: AppSpacing.cardPadding,
      decoration: BoxDecoration(
        color: palette.surfaceSecondary.withValues(
          alpha: palette.isDark ? 0.45 : 0.65,
        ),
        borderRadius: AppRadius.medium,
        border: Border.all(color: palette.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (widget.entry.eligibleForRanking) ...[
            Text(
              'Adil Sıralama Nasıl Çalışır?',
              style: AppTextStyles.badge.copyWith(
                color: palette.textPrimary,
                fontWeight: FontWeight.w700,
              ),
            ),
            AppSpacing.vXs,
            Text(
              'Her kulüp kendi sporcu sayısına göre liginde yarışır. Az yarışla çıkan yüksek oranların büyük takımları haksız yere geçmemesi için adil taban puanı kullanılır; 5 kulüpten az olan gruplarda "Sıralama Yok" yazar.',
              style: AppTextStyles.labelMuted.copyWith(
                color: palette.textSecondary,
                height: 1.4,
              ),
            ),
            AppSpacing.vSm,
            Divider(height: 1, color: palette.divider),
            AppSpacing.vSm,
          ],
          Text(
            primaryCard.footnoteLine1.orPlaceholder(),
            style: AppTextStyles.labelMuted.copyWith(
              color: palette.textMuted,
              height: 1.35,
            ),
          ),
          if (primaryCard.footnoteLine2.isUsable) ...[
            AppSpacing.vXs,
            Text(
              primaryCard.footnoteLine2,
              style: AppTextStyles.labelMuted.copyWith(
                fontFamily: AppTextStyles.monoFontFamily,
                color: palette.textSecondary,
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
            ),
          ],
          if (primaryCard.leagueBasis.isUsable) ...[
            AppSpacing.vXs,
            Text(
              'Lig tanımı: ${primaryCard.leagueBasis}.',
              style: AppTextStyles.labelMuted.copyWith(
                color: palette.textMuted,
                height: 1.35,
              ),
            ),
          ],
          if (medals != null && medals.total > 0) ...[
            AppSpacing.vXs,
            Text(
              'Bilgi notu (sıralama metriği değildir): ${medals.gold} Altın · ${medals.silver} Gümüş · ${medals.bronze} Bronz',
              style: AppTextStyles.labelMuted.copyWith(
                color: palette.textMuted,
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _UnifiedMetricRowTile extends StatelessWidget {
  final ClubUnifiedMetricRow row;
  final String leagueShortName;
  final String province;
  final bool isExpanded;
  final bool isActiveFilter;
  final AppColorPalette palette;
  final VoidCallback onTap;

  const _UnifiedMetricRowTile({
    required this.row,
    required this.leagueShortName,
    required this.province,
    required this.isExpanded,
    required this.isActiveFilter,
    required this.palette,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final accent = clubCardCategoryColor(palette, row.category);
    final hasRank = row.activeRank.rankAvailable &&
        row.activeRank.rank != null &&
        row.activeRank.percentile != null;

    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: onTap,
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 180),
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.s12,
          vertical: AppSpacing.sm,
        ),
        decoration: BoxDecoration(
          color: isActiveFilter
              ? accent.withValues(alpha: palette.isDark ? 0.16 : 0.10)
              : palette.surface.withValues(alpha: palette.isDark ? 0.42 : 0.78),
          borderRadius: AppRadius.medium,
          border: Border.all(
            color: isActiveFilter || isExpanded
                ? accent.withValues(alpha: 0.55)
                : palette.border,
          ),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Container(
                  width: 26,
                  height: 26,
                  decoration: BoxDecoration(
                    color: accent.withValues(alpha: 0.14),
                    borderRadius: AppRadius.small,
                    border: Border.all(color: accent.withValues(alpha: 0.35)),
                  ),
                  alignment: Alignment.center,
                  child: Text(
                    row.code.orPlaceholder('•'),
                    style: AppTextStyles.badge.copyWith(
                      fontFamily: AppTextStyles.monoFontFamily,
                      fontSize: 11.5,
                      fontWeight: FontWeight.w800,
                      color: accent,
                    ),
                  ),
                ),
                AppSpacing.hSm,
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Flexible(
                            child: Text(
                              row.title.orPlaceholder(),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: AppTextStyles.athleteName.copyWith(
                                fontSize: 13,
                                fontWeight: FontWeight.w700,
                                color: palette.textPrimary,
                              ),
                            ),
                          ),
                          if (row.isFeatured) ...[
                            AppSpacing.hXs,
                            Icon(
                              Icons.star_rounded,
                              size: 14,
                              color: accent,
                            ),
                          ],
                        ],
                      ),
                      if (row.detailDisplay.isUsable)
                        Text(
                          row.detailDisplay,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: AppTextStyles.labelMuted.copyWith(
                            fontSize: 11,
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
                      row.valueDisplay.orPlaceholder(),
                      style: AppTextStyles.officialTime.copyWith(
                        fontFamily: AppTextStyles.monoFontFamily,
                        fontSize: 14,
                        fontWeight: FontWeight.w800,
                        color: palette.textPrimary,
                      ),
                    ),
                    Text(
                      hasRank
                          ? '#${row.activeRank.rank}/${row.activeRank.totalClubs} · %${row.activeRank.percentile!.toStringAsFixed(0)}'
                          : 'Sıralama Yok',
                      style: AppTextStyles.labelMuted.copyWith(
                        fontFamily: AppTextStyles.monoFontFamily,
                        fontSize: 10.5,
                        fontWeight: FontWeight.w600,
                        color: hasRank ? accent : palette.textMuted,
                        fontFeatures: const [FontFeature.tabularFigures()],
                      ),
                    ),
                  ],
                ),
                AppSpacing.hXs,
                Icon(
                  isExpanded
                      ? Icons.expand_less_rounded
                      : Icons.expand_more_rounded,
                  size: 18,
                  color: palette.textMuted,
                ),
              ],
            ),
            if (isExpanded) ...[
              AppSpacing.vSm,
              Divider(height: 1, color: palette.divider),
              AppSpacing.vSm,
              if (row.plainExplanation.isUsable)
                Text(
                  row.plainExplanation,
                  style: AppTextStyles.labelMuted.copyWith(
                    fontSize: 11.5,
                    height: 1.38,
                    color: palette.textSecondary,
                  ),
                ),
              if (row.adjustedDisplay.isUsable) ...[
                AppSpacing.vXs,
                Text(
                  '${row.adjustedDisplay} · n=${row.n}',
                  style: AppTextStyles.labelMuted.copyWith(
                    fontFamily: AppTextStyles.monoFontFamily,
                    fontSize: 11,
                    color: palette.textMuted,
                    fontFeatures: const [FontFeature.tabularFigures()],
                  ),
                ),
              ],
              if (row.rankings.isNotEmpty) ...[
                AppSpacing.vSm,
                _ScopeRankStrip(
                  rankings: row.rankings,
                  leagueName: leagueShortName,
                  province: province,
                  accent: accent,
                  palette: palette,
                ),
              ],
            ],
          ],
        ),
      ),
    );
  }
}

/// Tüm sıklet liglerini ve 9 objektif başarı metriğini sade Türkçeyle açıklayan rehber penceresi.
class ClubCardsMetricGuideSheet extends StatelessWidget {
  const ClubCardsMetricGuideSheet({super.key});

  static Future<void> show(BuildContext context) {
    FocusManager.instance.primaryFocus?.unfocus();
    return AppBottomSheet.show<void>(
      context,
      builder: (_) => const AppBottomSheet(
        child: ClubCardsMetricGuideSheet(),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;

    const categories = <(String, String, String, String)>[
      (
        'category_a',
        'A · Kişisel Rekor Oranı (PB)',
        'Her sporcunun kendi rekorunu kırma oranı',
        'Tek bir sporcunun veya tek yarışlık sonuçların ortalamayı bozmaması için her sporcu en fazla 3 yarış ağırlığıyla hesaba katılır.',
      ),
      (
        'category_b',
        'B · Puan Yükselişi (TR-Rudolph)',
        'Takım son 1 yıla göre ne kadar hızlandı?',
        'Sporcuların bu yarıştaki puanı aynı branşta son 1 yıldaki kendi ortalamasına göre kaç puan yükseldi (her sporcu en fazla 3 yarış ağırlığıyla katılır).',
      ),
      (
        'category_c',
        'C · Sürpriz Hızlı Yarışlar',
        'Beklenenden çok daha hızlı yüzülen yarışlar',
        'Sporcuların geçmiş derecelerine göre beklenenden belirgin şekilde daha hızlı yüzdüğü yarışların oranı.',
      ),
      (
        'category_d',
        'D · Takım Dengesi ve Temiz Yarış',
        'Başarı tüm takıma dengeli mi dağıldı?',
        'Puanların tek bir sporcuda toplanmadan takıma dengeli yayılması ve diskalifiyesiz yarış oranı.',
      ),
      (
        'category_e',
        'E · Baraj ve Final Başarısı',
        'Baraj geçme ve finale kalma oranı',
        'Müsabakada suya girilen yarışların yüzde kaçında baraj geçildi veya finale kalındı.',
      ),
      (
        'category_h',
        'H · Genç ve Yeni Sporcu Başarısı',
        'Küçük yaş ve yeni sporcuların katkısı',
        'Yarışın alt yaş grubu ile ilk kez yarışan sporcuların takımdaki payı ve yarış puanını gösterir (tek yaşlı yarışlarda yalnız yeni sporcular sayılır).',
      ),
    ];

    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Icon(Icons.menu_book_rounded, size: 20, color: palette.accent),
            AppSpacing.hSm,
            Expanded(
              child: Text(
                'Kartlar Nasıl Okunur?',
                style: AppTextStyles.cardTitle.copyWith(
                  color: palette.textPrimary,
                ),
              ),
            ),
            IconButton(
              tooltip: 'Kapat',
              onPressed: () => Navigator.of(context).pop(),
              icon: Icon(Icons.close_rounded, color: palette.textSecondary),
            ),
          ],
        ),
        AppSpacing.vSm,
        Text(
          'Küçük, orta ve büyük kulüpleri adil kıyaslamak için 3 basit kural vardır:',
          style: AppTextStyles.clubName.copyWith(
            fontSize: 12.5,
            height: 1.4,
            color: palette.textSecondary,
          ),
        ),
        AppSpacing.v12,
        _GuideRuleBox(
          icon: Icons.layers_outlined,
          title: '1. Her Kulüp Kendi Ölçeğinde Yarışır',
          body:
              'Takımlar bu yarışa katılan benzersiz sporcu sayılarına göre otomatik olarak dengeli liglere (Gelişim, Yükselen, Elit) ayrılır.',
          color: palette.primary,
          palette: palette,
        ),
        AppSpacing.vSm,
        _GuideRuleBox(
          icon: Icons.verified_user_outlined,
          title: '2. Az Yarışla Haksız Sıra Olmaz',
          body:
              'En az 8 geçerli yarışı olmayan kulüpler sıralamaya girmez, sadece takım özeti alır. Bir grupta 5 kulüpten az varsa sıralama yapılmaz.',
          color: palette.statusSuccess,
          palette: palette,
        ),
        AppSpacing.vSm,
        _GuideRuleBox(
          icon: Icons.cake_outlined,
          title: '3. Yarışın Yaş Sınırı Dikkate Alınır',
          body:
              'Örneğin 11–12 Yaş yarışında kulübün tüm sporcuları değil, yalnızca 11–12 yaş grubundaki aktif sporcuları katılım ve devamlılık hesabına girer.',
          color: palette.infoCyan,
          palette: palette,
        ),
        AppSpacing.vMd,
        Text(
          'BAŞARI KATEGORİLERİ (A–I)',
          style: AppTextStyles.sectionHeader.copyWith(
            color: palette.textPrimary,
          ),
        ),
        AppSpacing.vSm,
        for (final item in categories) ...[
          Container(
            width: double.infinity,
            margin: const EdgeInsets.only(bottom: AppSpacing.sm),
            padding: AppSpacing.cardPaddingCompact.copyWith(
              left: AppSpacing.s12,
              right: AppSpacing.s12,
              top: AppSpacing.sm,
              bottom: AppSpacing.sm,
            ),
            decoration: BoxDecoration(
              color: palette.surfaceSecondary.withValues(
                alpha: palette.isDark ? 0.45 : 0.65,
              ),
              borderRadius: AppRadius.medium,
              border: Border.all(
                color: clubCardCategoryColor(palette, item.$1)
                    .withValues(alpha: 0.30),
              ),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  item.$2,
                  style: AppTextStyles.athleteName.copyWith(
                    fontSize: 13.5,
                    fontWeight: FontWeight.w700,
                    color: clubCardCategoryColor(palette, item.$1),
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  item.$3,
                  style: AppTextStyles.badge.copyWith(
                    color: palette.textPrimary,
                    fontWeight: FontWeight.w600,
                  ),
                ),
                AppSpacing.vXs,
                Text(
                  item.$4,
                  style: AppTextStyles.labelMuted.copyWith(
                    color: palette.textSecondary,
                    height: 1.38,
                  ),
                ),
              ],
            ),
          ),
        ],
      ],
    );
  }
}

class _GuideRuleBox extends StatelessWidget {
  final IconData icon;
  final String title;
  final String body;
  final Color color;
  final AppColorPalette palette;

  const _GuideRuleBox({
    required this.icon,
    required this.title,
    required this.body,
    required this.color,
    required this.palette,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      padding: AppSpacing.cardPadding,
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.08),
        borderRadius: AppRadius.medium,
        border: Border.all(color: color.withValues(alpha: 0.28)),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, size: 18, color: color),
          AppSpacing.h12,
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: AppTextStyles.athleteName.copyWith(
                    fontSize: 13,
                    fontWeight: FontWeight.w700,
                    color: palette.textPrimary,
                  ),
                ),
                AppSpacing.vXs,
                Text(
                  body,
                  style: AppTextStyles.labelMuted.copyWith(
                    color: palette.textSecondary,
                    height: 1.4,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
