import 'package:flutter/material.dart';

import '../../core/components/app_bottom_sheet.dart';
import '../../core/components/soft_glass_panel.dart';
import '../../core/theme/tokens/tokens.dart';
import '../../core/utils/string_utils.dart';
import '../../core/utils/ui_essentials.dart';
import '../../data/models/club_achievement_card.dart';
import '../../data/repositories/swim_repository.dart';

/// Antrenör için sporcu gelişim puanı, veri güveni ve bu müsabakadaki
/// yarış karşılaştırmalarını sunan açılır pencere (modal bottom sheet).
class AthleteDevelopmentSheet extends StatelessWidget {
  final MeetClubAthleteDetail athlete;
  final String clubName;
  final SwimRepository repository;

  const AthleteDevelopmentSheet({
    super.key,
    required this.athlete,
    required this.clubName,
    required this.repository,
  });

  static Future<void> show(
    BuildContext context, {
    required MeetClubAthleteDetail athlete,
    required String clubName,
    required SwimRepository repository,
  }) {
    FocusManager.instance.primaryFocus?.unfocus();
    return AppBottomSheet.show<void>(
      context,
      builder: (_) => AthleteDevelopmentSheet(
        athlete: athlete,
        clubName: clubName,
        repository: repository,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;
    final a = athlete;
    final hasScore = a.devScore != null;
    final devVal = a.devScore ?? 0.0;
    final idxVal = a.devIndex50 ?? (50.0 + 40.0 * devVal).clamp(1.0, 99.0);
    final pct = a.devPercentile;
    final topPct = pct != null ? (100.0 - pct).clamp(1.0, 99.0) : null;

    final devStatus = AthleteDevStatus.resolve(a.devScore);
    final statusLabel = devStatus.label;
    final statusDesc = devStatus.description;

    final scoreColor = !hasScore
        ? palette.textMuted
        : (devStatus.tone >= 1
            ? palette.statusSuccess
            : (devStatus.tone == 0
                ? palette.infoCyan
                : (devStatus.tone == -1
                    ? palette.statusWarning
                    : palette.statusDanger)));

    final relPct = a.reliabilityScore != null
        ? (a.reliabilityScore! * 100).toStringAsFixed(0)
        : null;
    final relText = a.reliabilityLabel == 'high'
        ? 'Yüksek Güven'
        : (a.reliabilityLabel == 'medium'
            ? 'Orta Güven'
            : (a.reliabilityLabel == 'low' ? 'Az Veri' : 'Yetersiz Veri'));
    final relColor = a.reliabilityLabel == 'high'
        ? palette.statusSuccess
        : (a.reliabilityLabel == 'medium'
            ? palette.infoCyan
            : palette.statusWarning);

    return AppBottomSheet(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          // 1. Üst Başlık
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      StringUtils.toTitleCase(a.athleteName.orPlaceholder()),
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: AppTextStyles.clubName.copyWith(
                        fontSize: 18,
                        fontWeight: FontWeight.w800,
                        color: palette.textPrimary,
                      ),
                    ),
                    const SizedBox(height: 3),
                    Text(
                      '${StringUtils.toTitleCase(clubName.orPlaceholder())}${a.age != null ? ' · ${a.age} yaş' : ''}',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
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
          AppSpacing.vSm,

          // Yarış özeti satırı
          Text(
            'Bu yarışta ${a.startsInMeet} start · En iyi derece: ${a.bestEvent}${a.bestTime != null ? ' (${a.bestTime})' : ''}',
            style: AppTextStyles.labelMuted.copyWith(
              color: palette.textSecondary,
              fontWeight: FontWeight.w600,
            ),
          ),
          AppSpacing.vMd,

          // 2. Gelişim Puanı & Güvenilirlik (iki ayrı kutu)
          Row(
            children: [
              Expanded(
                child: SoftGlassPanel(
                  level: 2,
                  borderRadius: AppRadius.medium,
                  borderColor: scoreColor.withValues(alpha: 0.35),
                  padding: const EdgeInsets.all(AppSpacing.s12),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        'Gelişim Puanı',
                        style: AppTextStyles.labelMuted.copyWith(
                          color: palette.textSecondary,
                        ),
                      ),
                      const SizedBox(height: 4),
                      Text(
                        hasScore ? '${idxVal.toStringAsFixed(0)} / 100' : '—',
                        style: AppTextStyles.officialTime.copyWith(
                          fontFamily: AppTextStyles.monoFontFamily,
                          fontSize: 20,
                          fontWeight: FontWeight.w800,
                          color: scoreColor,
                        ),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        pct != null && pct >= 50.0
                            ? '$statusLabel · En İyi %${topPct!.toStringAsFixed(0)}'
                            : (pct != null
                                ? '$statusLabel · %${pct.toStringAsFixed(0)} dilim'
                                : statusLabel),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: AppTextStyles.badge.copyWith(
                          color: scoreColor,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
              AppSpacing.hSm,
              Expanded(
                child: SoftGlassPanel(
                  level: 2,
                  borderRadius: AppRadius.medium,
                  borderColor: relColor.withValues(alpha: 0.35),
                  padding: const EdgeInsets.all(AppSpacing.s12),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        'Bu Puana Güven',
                        style: AppTextStyles.labelMuted.copyWith(
                          color: palette.textSecondary,
                        ),
                      ),
                      const SizedBox(height: 4),
                      Text(
                        relPct != null ? '%$relPct' : '—',
                        style: AppTextStyles.officialTime.copyWith(
                          fontFamily: AppTextStyles.monoFontFamily,
                          fontSize: 20,
                          fontWeight: FontWeight.w800,
                          color: relColor,
                        ),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        relText,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: AppTextStyles.badge.copyWith(
                          color: relColor,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ],
          ),
          AppSpacing.vSm,

          // Antrenör açıklaması + aralık + gelecek dönem
          SoftGlassPanel(
            level: 1,
            borderRadius: AppRadius.medium,
            borderColor: palette.border,
            padding: const EdgeInsets.all(AppSpacing.s12),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  statusDesc,
                  style: AppTextStyles.labelMuted.copyWith(
                    color: palette.textPrimary,
                    height: 1.35,
                  ),
                ),
                if (hasScore) ...[
                  AppSpacing.vSm,
                  Wrap(
                    spacing: AppSpacing.sm,
                    runSpacing: AppSpacing.xs,
                    children: [
                      if (a.ciLow != null && a.ciHigh != null)
                        Text(
                          'Tahmini Puan Aralığı: ${(50.0 + 40.0 * a.ciLow!).clamp(1.0, 99.0).toStringAsFixed(0)}–${(50.0 + 40.0 * a.ciHigh!).clamp(1.0, 99.0).toStringAsFixed(0)} (50 = normal)',
                          style: AppTextStyles.labelMuted.copyWith(
                            fontSize: 11,
                            color: palette.textSecondary,
                          ),
                        ),
                      if (a.cal1Pred != null)
                        Text(
                          a.cal1Pred! >= 0.02
                              ? '· Sonraki Dönem: Hızlanma Bekleniyor'
                              : (a.cal1Pred! <= -0.02
                                  ? '· Sonraki Dönem: Takip Önerilir'
                                  : '· Sonraki Dönem: Dengeli Seyir'),
                          style: AppTextStyles.labelMuted.copyWith(
                            fontSize: 11,
                            fontWeight: FontWeight.w700,
                            color: palette.infoCyan,
                          ),
                        ),
                    ],
                  ),
                ],
              ],
            ),
          ),
          AppSpacing.vMd,

          // 2b. Antrenör Özeti: Dilim, Dilim Atlama, Rakiplere Göre İlerleme
          if (a.levelTier != null && a.levelTier!.isNotEmpty) ...[
            CoachTierSummaryPanel(
              levelTier: a.levelTier,
              levelPercentile: a.levelPercentile,
              peerDevPercentile: a.peerDevPercentile,
              tierJumped: a.tierJumped,
              tierChangeLabel: a.tierChangeLabel,
              palette: palette,
            ),
            AppSpacing.vMd,
          ],

          // 2c. 3 Aylık Dönemsel Gelişim Grafiği
          if (a.quarterlyTrend.isNotEmpty) ...[
            QuarterlyTrendPanel(points: a.quarterlyTrend, palette: palette),
            AppSpacing.vMd,
          ],

          // 3. Bu Müsabakadaki Yarışlar (Tahmin vs Gerçekleşen + Gelişim)
          if (a.meetRaces.isNotEmpty) ...[
            Text(
              'Bu Yarıştaki Dereceleri (${a.meetRaces.length})',
              style: AppTextStyles.sectionHeader.copyWith(
                color: palette.textPrimary,
              ),
            ),
            AppSpacing.vSm,
            for (final mr in a.meetRaces) ...[
              _MeetRaceComparisonTile(race: mr, palette: palette),
              AppSpacing.vXs,
            ],
          ],
        ],
      ),
    );
  }
}

class CoachTierSummaryPanel extends StatelessWidget {
  final String? levelTier;
  final double? levelPercentile;
  final double? peerDevPercentile;
  final bool tierJumped;
  final String tierChangeLabel;
  final AppColorPalette palette;

  const CoachTierSummaryPanel({
    super.key,
    required this.levelTier,
    required this.levelPercentile,
    required this.peerDevPercentile,
    required this.tierJumped,
    required this.tierChangeLabel,
    required this.palette,
  });

  @override
  Widget build(BuildContext context) {
    final tier = levelTier ?? '—';
    final lvlPct = levelPercentile;
    final peerPct = peerDevPercentile;
    final jumped = tierJumped;
    final changeLbl = tierChangeLabel;

    return SoftGlassPanel(
      level: 1,
      borderRadius: AppRadius.medium,
      borderColor: jumped
          ? palette.statusSuccess.withValues(alpha: 0.45)
          : palette.border,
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
                      'Seviye Dilimi',
                      style: AppTextStyles.labelMuted.copyWith(
                        fontSize: 11,
                        color: palette.textSecondary,
                      ),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      lvlPct != null
                          ? '$tier · %${lvlPct.toStringAsFixed(0)}'
                          : tier,
                      style: AppTextStyles.badge.copyWith(
                        fontSize: 13,
                        fontWeight: FontWeight.w800,
                        color: palette.textPrimary,
                      ),
                    ),
                  ],
                ),
              ),
              if (peerPct != null)
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      Text(
                        'Kendi Dilimindeki İlerleme',
                        style: AppTextStyles.labelMuted.copyWith(
                          fontSize: 11,
                          color: palette.textSecondary,
                        ),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        'Rakiplerinin %${peerPct.toStringAsFixed(0)}\'inden iyi',
                        style: AppTextStyles.badge.copyWith(
                          fontSize: 12,
                          fontWeight: FontWeight.w700,
                          color: peerPct >= 50.0
                              ? palette.statusSuccess
                              : palette.infoCyan,
                        ),
                      ),
                    ],
                  ),
                ),
            ],
          ),
          if (changeLbl.isNotEmpty) ...[
            AppSpacing.vSm,
            Container(
              padding: const EdgeInsets.symmetric(
                horizontal: AppSpacing.sm,
                vertical: 4,
              ),
              decoration: BoxDecoration(
                color: (jumped ? palette.statusSuccess : palette.statusWarning)
                    .withValues(alpha: 0.14),
                borderRadius: AppRadius.small,
              ),
              child: Text(
                jumped ? 'Dilim Atladı: $changeLbl' : 'Son Dönem: $changeLbl',
                style: AppTextStyles.badge.copyWith(
                  fontSize: 11,
                  fontWeight: FontWeight.w700,
                  color: jumped ? palette.statusSuccess : palette.statusWarning,
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class QuarterlyTrendPanel extends StatelessWidget {
  final List<QuarterlyDevelopmentPoint> points;
  final AppColorPalette palette;

  const QuarterlyTrendPanel({
    super.key,
    required this.points,
    required this.palette,
  });

  @override
  Widget build(BuildContext context) {
    return SoftGlassPanel(
      level: 1,
      borderRadius: AppRadius.medium,
      borderColor: palette.border,
      padding: const EdgeInsets.all(AppSpacing.s12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            '3 Aylık Seviye ve İlerleme (${points.length} Dönem)',
            style: AppTextStyles.sectionHeader.copyWith(
              fontSize: 13,
              color: palette.textPrimary,
            ),
          ),
          AppSpacing.vSm,
          SizedBox(
            height: 108,
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.end,
              children: [
                for (final p in points)
                  Expanded(
                    child: Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 3),
                      child: Column(
                        mainAxisAlignment: MainAxisAlignment.end,
                        children: [
                          if (p.tierJumped)
                            Icon(
                              Icons.arrow_upward_rounded,
                              size: 12,
                              color: palette.statusSuccess,
                            )
                          else
                            const SizedBox(height: 12),
                          Text(
                            p.index50.toStringAsFixed(0),
                            style: AppTextStyles.badge.copyWith(
                              fontSize: 10,
                              fontFamily: AppTextStyles.monoFontFamily,
                              fontWeight: FontWeight.w700,
                              color: palette.textPrimary,
                            ),
                          ),
                          const SizedBox(height: 3),
                          Flexible(
                            child: FractionallySizedBox(
                              heightFactor: (p.index50 / 100.0).clamp(0.12, 1.0),
                              alignment: Alignment.bottomCenter,
                              child: Container(
                                decoration: BoxDecoration(
                                  color: p.tierJumped
                                      ? palette.statusSuccess
                                      : ((p.adjDeltaZ ?? 0.0) >= 0.0
                                          ? palette.infoCyan
                                          : palette.statusWarning),
                                  borderRadius: const BorderRadius.vertical(
                                    top: Radius.circular(4),
                                  ),
                                ),
                              ),
                            ),
                          ),
                          const SizedBox(height: 4),
                          Text(
                            p.quarter.length >= 6
                                ? p.quarter.substring(2)
                                : p.quarter,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: AppTextStyles.labelMuted.copyWith(
                              fontSize: 10,
                              color: palette.textSecondary,
                            ),
                          ),
                        ],
                      ),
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

class _MeetRaceComparisonTile extends StatelessWidget {
  final MeetRaceComparison race;
  final AppColorPalette palette;

  const _MeetRaceComparisonTile({
    required this.race,
    required this.palette,
  });

  @override
  Widget build(BuildContext context) {
    final hasDelta = race.deltaSec != null;
    final isFaster = (race.deltaSec ?? 0) < -0.005;
    final isSlower = (race.deltaSec ?? 0) > 0.005;
    final deltaColor = isFaster
        ? palette.statusSuccess
        : (isSlower ? palette.statusWarning : palette.infoCyan);

    String deltaText = '';
    if (hasDelta) {
      final absSec = race.deltaSec!.abs().toStringAsFixed(2);
      final pctTxt = race.deltaPct != null
          ? ' (%${race.deltaPct!.abs().toStringAsFixed(1)})'
          : '';
      if (isFaster) {
        deltaText = '-$absSec sn hızlandı$pctTxt';
      } else if (isSlower) {
        deltaText = '+$absSec sn yavaş$pctTxt';
      } else {
        deltaText = 'Tahminle aynı';
      }
    }

    return SoftGlassPanel(
      level: 1,
      borderRadius: AppRadius.medium,
      borderColor: race.isPbImproved
          ? palette.statusSuccess.withValues(alpha: 0.45)
          : palette.border,
      padding: const EdgeInsets.all(AppSpacing.s12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  '${race.eventLabel}${race.rank != null ? ' · #${race.rank}' : ''}',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: AppTextStyles.athleteName.copyWith(
                    fontSize: 13.5,
                    fontWeight: FontWeight.w800,
                    color: palette.textPrimary,
                  ),
                ),
              ),
              if (race.isPbImproved)
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                  decoration: BoxDecoration(
                    color: palette.statusSuccess.withValues(alpha: 0.14),
                    borderRadius: AppRadius.chipRadius,
                  ),
                  child: Text(
                    'EN İYİ DERECE (PB)',
                    style: AppTextStyles.labelMuted.copyWith(
                      fontSize: 9.5,
                      fontWeight: FontWeight.w800,
                      color: palette.statusSuccess,
                    ),
                  ),
                ),
            ],
          ),
          AppSpacing.vSm,
          Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Giriş Derecesi',
                      style: AppTextStyles.labelMuted.copyWith(
                        fontSize: 10,
                        color: palette.textSecondary,
                      ),
                    ),
                    Text(
                      (race.entryTime ?? '').isNotEmpty ? race.entryTime! : '—',
                      style: AppTextStyles.officialTime.copyWith(
                        fontFamily: AppTextStyles.monoFontFamily,
                        fontSize: 13,
                        fontWeight: FontWeight.w700,
                        color: palette.textSecondary,
                      ),
                    ),
                  ],
                ),
              ),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Yarış Öncesi Tahmin',
                      style: AppTextStyles.labelMuted.copyWith(
                        fontSize: 10,
                        color: palette.textSecondary,
                      ),
                    ),
                    Text(
                      race.predictedTime ?? race.prevPbTime ?? 'İlk Yarış',
                      style: AppTextStyles.officialTime.copyWith(
                        fontFamily: AppTextStyles.monoFontFamily,
                        fontSize: 13,
                        fontWeight: FontWeight.w700,
                        color: palette.textSecondary,
                      ),
                    ),
                  ],
                ),
              ),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Gerçekleşen',
                      style: AppTextStyles.labelMuted.copyWith(
                        fontSize: 10,
                        color: palette.textSecondary,
                      ),
                    ),
                    Text(
                      race.actualTime,
                      style: AppTextStyles.officialTime.copyWith(
                        fontFamily: AppTextStyles.monoFontFamily,
                        fontSize: 13.5,
                        fontWeight: FontWeight.w800,
                        color: palette.primary,
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
          if (hasDelta) ...[
            AppSpacing.vXs,
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
              decoration: BoxDecoration(
                color: deltaColor.withValues(alpha: 0.12),
                borderRadius: AppRadius.chipRadius,
              ),
              child: Text(
                deltaText,
                style: AppTextStyles.labelMuted.copyWith(
                  fontSize: 10.5,
                  fontWeight: FontWeight.w700,
                  color: deltaColor,
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }
}
