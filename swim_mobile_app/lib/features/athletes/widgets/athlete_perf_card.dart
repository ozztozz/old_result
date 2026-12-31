import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../../../core/theme/tokens/tokens.dart';
import '../../../core/utils/swim_time_formatter.dart';
import '../../../data/models/athlete_profile_card_model.dart';

/// 60 sn üzeri için dk:sn.ss, altı için sn.ss formatlar.
String formatSwimSeconds(double? seconds) {
  if (seconds == null || seconds <= 0) return '-';
  final cs = (seconds * 100).round();
  return SwimTimeFormatter.formatCs(cs);
}

String formatBranchLabel(String branch) => formatSwimBranchTr(branch);

enum AthletePerfCardMode { all, general, branch }

/// Sporcu Profili: Performans Tahmini (CQR + SHAP) ve Hedef Merdiveni Kartı.
/// Kaydırma performansı için BackdropFilter/ağır gölge içermez (elevation: 0).
class AthletePerfCard extends StatelessWidget {
  final AthleteProfileCard? card;
  final bool isLoading;
  final String? errorMessage;
  final VoidCallback? onRetry;
  final List<String> availableBranches;
  final String? selectedBranch;
  final ValueChanged<String>? onBranchChanged;
  final AthletePerfCardMode mode;

  const AthletePerfCard({
    super.key,
    this.card,
    this.isLoading = false,
    this.errorMessage,
    this.onRetry,
    this.availableBranches = const [],
    this.selectedBranch,
    this.onBranchChanged,
    this.mode = AthletePerfCardMode.all,
  });

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;

    return Card(
      elevation: 0,
      margin: EdgeInsets.zero,
      surfaceTintColor: Colors.transparent,
      color: palette.surface,
      shape: RoundedRectangleBorder(
        borderRadius: AppRadius.medium,
        side: BorderSide(color: palette.border),
      ),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: _buildBody(context, palette),
      ),
    );
  }

  Widget _buildBody(BuildContext context, AppColorPalette palette) {
    if (isLoading) {
      return Padding(
        padding: const EdgeInsets.symmetric(vertical: 20),
        child: Row(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            SizedBox(
              width: 18,
              height: 18,
              child: CircularProgressIndicator(
                strokeWidth: 2,
                color: palette.primary,
              ),
            ),
            const SizedBox(width: 10),
            Text(
              'Performans tahmini yükleniyor...',
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 13,
                color: palette.textSecondary,
              ),
            ),
          ],
        ),
      );
    }

    if (errorMessage != null) {
      return Padding(
        padding: const EdgeInsets.symmetric(vertical: 12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              errorMessage!,
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 12.5,
                color: palette.statusDanger,
              ),
            ),
            if (onRetry != null) ...[
              const SizedBox(height: 8),
              OutlinedButton.icon(
                onPressed: onRetry,
                icon: const Icon(Icons.refresh_rounded, size: 16),
                label: const Text('Tekrar Dene'),
              ),
            ],
          ],
        ),
      );
    }

    final data = card;
    if (data == null) {
      return Text(
        'Bu sporcu için 50m (7–20 yaş) tahmin verisi bulunmuyor.',
        style: TextStyle(
          fontFamily: AppTextStyles.fontFamily,
          fontSize: 12.5,
          color: palette.textSecondary,
        ),
      );
    }

    final profile = data.profile;
    final activeBranch = selectedBranch ?? profile.selectedBranch;
    final effectiveBranches = <String>[
      if (activeBranch.isNotEmpty && !availableBranches.contains(activeBranch))
        activeBranch,
      ...availableBranches,
    ];

    final showGeneral =
        mode == AthletePerfCardMode.all || mode == AthletePerfCardMode.general;
    final showBranch =
        mode == AthletePerfCardMode.all || mode == AthletePerfCardMode.branch;
    final hasPowerProfile = data.branchPowerProfile != null &&
        data.branchPowerProfile!.strokes.isNotEmpty;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        // =====================================================================
        // A. ÜST BLOK — Genel Değerlendirme (Branş Güç Profili + 01-05 Kartları)
        // =====================================================================
        if (showGeneral) ...[
          if (mode == AthletePerfCardMode.general) ...[
            if (hasPowerProfile) ...[
              _buildDarkBranchPowerCard(
                palette,
                power: data.branchPowerProfile!,
              ),
              const SizedBox(height: 10),
            ],
            _buildGeneralInsightGrid(palette, profile),
          ] else ...[
            _buildGeneralInsightGrid(palette, profile),
            if (hasPowerProfile) ...[
              const SizedBox(height: 10),
              _buildDarkBranchPowerCard(
                palette,
                power: data.branchPowerProfile!,
              ),
            ],
          ],
        ],

        // =====================================================================
        // B. ALT BLOK — Seçili Branş Analizi & Tahmin (Koyu Kart Teması)
        // =====================================================================
        if (showBranch) ...[
          if (effectiveBranches.isNotEmpty) ...[
            if (showGeneral) const SizedBox(height: 14),
            _buildDarkBranchSelector(
              palette,
              effectiveBranches: effectiveBranches,
              activeBranch: activeBranch,
              dominantBranch: profile.dominantBranch,
            ),
            const SizedBox(height: 12),
          ],

          _buildDarkPredictionBandCard(
            palette,
            data: data,
            activeBranch: activeBranch,
          ),

          const SizedBox(height: 10),
          _buildDarkBranchKpiStrip(
            palette,
            profile: profile,
            branchAnalysis: data.branchAnalysis,
            pbSec: data.currentBestSeconds > 0 ? data.currentBestSeconds : null,
          ),

          if (data.peerComparisonChart != null &&
              data.peerComparisonChart!.athleteSeries.isNotEmpty) ...[
            const SizedBox(height: 10),
            _buildDarkPeerComparisonCard(
              palette,
              chart: data.peerComparisonChart!,
            ),
          ],

          const SizedBox(height: 10),
          _buildDarkShapAndGoalCard(
            palette,
            data: data,
          ),

          if (data.goalLadder.isNotEmpty) ...[
            const SizedBox(height: 10),
            _buildDarkGoalLadderCard(palette, data.goalLadder),
          ],
        ],
      ],
    );
  }

  static String _formatBranchTransition(String careerBr, String recentBr) {
    final cParts = careerBr.trim().split(' ');
    final rParts = recentBr.trim().split(' ');
    if (cParts.length >= 2 && rParts.length >= 2) {
      final cStroke = cParts.sublist(1).join(' ');
      final rStroke = rParts.sublist(1).join(' ');
      if (cStroke == rStroke) {
        return '${cParts.first} → ${rParts.first} $rStroke';
      }
    }
    return '$careerBr → $recentBr';
  }

  Widget _buildGeneralInsightGrid(
    AppColorPalette palette,
    AthleteProfileInfo profile,
  ) {
    final recentBr = profile.dominantBranchRecentTr ?? profile.dominantBranchTr;
    final careerBr = profile.dominantBranchCareerTr ?? profile.dominantBranchTr;
    final winMonths = profile.profileWindowMonths ?? 6;
    final hasShift =
        recentBr.isNotEmpty && careerBr.isNotEmpty && recentBr != careerBr;
    final branchValue =
        hasShift ? _formatBranchTransition(careerBr, recentBr) : recentBr;
    final branchSub = hasShift
        ? 'Kariyerde $careerBr, son $winMonths ayda $recentBr önde.'
        : 'Kariyerde ve son $winMonths ayda $recentBr önde.';

    final recEnd = profile.enduranceProfileRecent;
    final carEnd = profile.enduranceProfileCareer;
    final activeScore = recEnd?.score ?? carEnd?.score ?? profile.sprinterEnduranceScore;
    final activeLabel =
        recEnd?.labelTr ?? carEnd?.labelTr ?? profile.enduranceProfileLabel ?? 'Dengeli Profil';
    final shortTag = activeLabel.contains('Sprinter')
        ? 'Sprinter'
        : (activeLabel.contains('Dayanıklılık') ? 'Dayanıklılık' : 'Dengeli');
    final endValue = activeLabel;
    final String endComment;
    final IconData endIcon;
    final Color endAccentColor;
    if (shortTag == 'Sprinter') {
      endComment = 'Kısa mesafe dereceleri uzun mesafelere göre daha güçlü.';
      endIcon = Icons.bolt_rounded;
      endAccentColor = const Color(0xFFEF4444);
    } else if (shortTag == 'Dayanıklılık') {
      endComment = 'Uzun mesafe dereceleri kısa mesafelere göre daha güçlü.';
      endIcon = Icons.waves_rounded;
      endAccentColor = const Color(0xFF10B981);
    } else {
      endComment = 'Kısa ve uzun mesafe dereceleri birbirine yakın.';
      endIcon = Icons.balance_rounded;
      endAccentColor = const Color(0xFF38BDF8);
    }

    final bool isLongTermPositive = (profile.recentPbCount ?? 0) >= 2 ||
        profile.consistencyLabel == 'İstikrarlı Gelişim' ||
        profile.consistencyLabel == 'Hızlı Yükseliş';
    double? yearlyZRelMean;
    if (profile.formTimeline.isNotEmpty) {
      double weightedSum = 0.0;
      int totalRaces = 0;
      for (final pt in profile.formTimeline) {
        final w = pt.raceCount > 0 ? pt.raceCount : 1;
        weightedSum += pt.zRelMean * w;
        totalRaces += w;
      }
      if (totalRaces > 0) {
        yearlyZRelMean = weightedSum / totalRaces;
      }
    }
    final bool isYearPositive =
        yearlyZRelMean != null ? yearlyZRelMean >= 0.0 : isLongTermPositive;
    final bool isUpYearStrong =
        yearlyZRelMean != null ? yearlyZRelMean >= -0.05 : isLongTermPositive;

    final String growthTitle =
        (profile.recentFormLabel != null && profile.recentFormLabel!.isNotEmpty)
            ? profile.recentFormLabel!
                .replaceAll(RegExp(r'^Yakın [Ff]orm:\s*'), '')
            : 'Veri Yetersiz';
    final String growthSub;
    final IconData growthIcon;
    final Color growthAccentColor;
    switch (profile.recentFormStatus) {
      case 'down':
        growthSub = isYearPositive
            ? 'Son yarışlarda yavaşlama var; yıl geneli ise olumlu.'
            : 'Son yarışlarda yavaşlama var; teknik takip önerilir.';
        growthIcon = Icons.trending_down_rounded;
        growthAccentColor = const Color(0xFFFB923C);
        break;
      case 'flat':
        growthSub = isYearPositive
            ? 'Son yarışlar dengeli; yıl geneli gelişim sürüyor.'
            : 'Son yarışlar dengeli; düzenli takip önerilir.';
        growthIcon = Icons.trending_flat_rounded;
        growthAccentColor = const Color(0xFF38BDF8);
        break;
      case 'up':
        growthSub = isUpYearStrong
            ? 'Son yarışlarda yükseliş var; yıl geneli de güçlü.'
            : 'Son yarışlarda toparlanma var; yıl geneli kariyer ortalamasının altında.';
        growthIcon = Icons.trending_up_rounded;
        growthAccentColor = const Color(0xFF10B981);
        break;
      default:
        growthSub = 'Kısa dönem eğilimi için daha fazla güncel yarış gerekli.';
        growthIcon = Icons.info_outline_rounded;
        growthAccentColor = const Color(0xFF94A3B8);
    }

    final String tierDesc;
    if (profile.tierDescTr != null && profile.tierDescTr!.isNotEmpty) {
      tierDesc = profile.tierDescTr!;
    } else {
      switch (profile.athleteTier) {
        case 'tier_elit':
        case 'tier_1_elit':
          tierDesc = 'Yaş grubunun zirvesinde performans sergiliyor.';
          break;
        case 'tier_gelisen_rekabetci':
        case 'tier_2_gelisen_rekabetci':
          tierDesc = 'Güçlü bir rekabet temeli oluşturmuş.';
          break;
        default:
          tierDesc = 'Her yarış yeni bir deneyim ve kişisel ilerleme fırsatı.';
      }
    }

    final cards = [
      _buildDarkInsightCard(
        palette,
        number: '01',
        icon: Icons.swap_horiz_rounded,
        accentColor: const Color(0xFF22A6B3),
        value: branchValue.isNotEmpty ? branchValue : 'Branş Evrimi',
        valueMaxLines: 2,
        subtitle: branchSub,
      ),
      _buildDarkInsightCard(
        palette,
        number: '02',
        icon: endIcon,
        accentColor: endAccentColor,
        value: endValue,
        subtitle: endComment,
        middleExtra: activeScore != null
            ? Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  _buildCompactDualDotAxis(
                    recentScore: recEnd?.score ?? activeScore,
                    careerScore: carEnd?.score,
                  ),
                  if (recEnd != null || carEnd != null) ...[
                    const SizedBox(height: 5),
                    Row(
                      children: [
                        _buildLegendDotLabel(
                          dotColor: const Color(0xFFEF4444),
                          borderColor: Colors.white,
                          text: 'Son $winMonths Ay',
                        ),
                        const Padding(
                          padding: EdgeInsets.symmetric(horizontal: 6),
                          child: Text(
                            '·',
                            style: TextStyle(
                              fontFamily: AppTextStyles.fontFamily,
                              fontSize: 10.5,
                              color: Colors.white54,
                            ),
                          ),
                        ),
                        _buildLegendDotLabel(
                          dotColor: Colors.white.withAlpha(110),
                          text: 'Tüm Kariyer',
                        ),
                      ],
                    ),
                  ],
                ],
              )
            : null,
      ),
      _buildDarkInsightCard(
        palette,
        number: '03',
        icon: growthIcon,
        accentColor: growthAccentColor,
        value: growthTitle,
        subtitle: growthSub,
        middleExtra: Builder(
          builder: (context) {
            final raceCnt = profile.recentRaceCount ?? 0;
            final pbCnt = profile.recentPbCount ?? 0;
            final pbRatio = raceCnt > 0
                ? (pbCnt / raceCnt).clamp(0.0, 1.0)
                : 0.0;
            final String lineText;
            final consLbl = profile.consistencyLabel;
            if (raceCnt > 0) {
              lineText = (consLbl != null && consLbl.isNotEmpty)
                  ? '$consLbl · $raceCnt yarış / $pbCnt PB'
                  : 'Son 12 ay: $raceCnt yarış / $pbCnt PB';
            } else if (profile.recentRaceCount == 0) {
              lineText = 'Son 12 ayda yarış kaydı yok';
            } else if (profile.totalRacesCount != null) {
              lineText = 'Toplam ${profile.totalRacesCount} resmi yarış';
            } else {
              lineText = 'Son 12 ayda yarış kaydı yok';
            }
            return Padding(
              padding: const EdgeInsets.only(top: 6),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Container(
                    height: 4,
                    width: double.infinity,
                    decoration: BoxDecoration(
                      color: Colors.white.withAlpha(45),
                      borderRadius: BorderRadius.circular(2),
                    ),
                    child: FractionallySizedBox(
                      alignment: Alignment.centerLeft,
                      widthFactor: pbRatio,
                      child: Container(
                        decoration: BoxDecoration(
                          color: growthAccentColor,
                          borderRadius: BorderRadius.circular(2),
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(height: 5),
                  Text(
                    lineText,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 10.5,
                      fontWeight: FontWeight.w500,
                      color: Colors.white60,
                    ),
                  ),
                ],
              ),
            );
          },
        ),
      ),
      _buildDarkInsightCard(
        palette,
        number: '04',
        icon: Icons.workspace_premium_outlined,
        accentColor: const Color(0xFF60A5FA),
        value: profile.tierLabelTr,
        subtitle: tierDesc,
        middleExtra: Builder(
          builder: (context) {
            final tierTotal = profile.tierTotal ?? 12;
            final tierIdx = (profile.tierIndex ?? 6).clamp(1, tierTotal);
            final barFill = (profile.tierBarLevel ??
                    ((tierIdx / (tierTotal / 4.0)).ceil().clamp(1, 4)))
                .clamp(1, 4);
            final tierText =
                profile.peerPercentileLabel ?? 'Kademe $tierIdx / $tierTotal';
            return Padding(
              padding: const EdgeInsets.only(top: 6),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: List.generate(4, (i) {
                      final filled = i < barFill;
                      return Expanded(
                        child: Container(
                          height: 4,
                          margin: EdgeInsets.only(right: i < 3 ? 4 : 0),
                          decoration: BoxDecoration(
                            color: filled
                                ? const Color(0xFF60A5FA)
                                : Colors.white.withAlpha(45),
                            borderRadius: BorderRadius.circular(2),
                          ),
                        ),
                      );
                    }),
                  ),
                  const SizedBox(height: 5),
                  Text(
                    tierText,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 11,
                      fontWeight: FontWeight.w500,
                      color: Colors.white70,
                    ),
                  ),
                ],
              ),
            );
          },
        ),
      ),
    ];

    final gridWidget = LayoutBuilder(
      builder: (context, constraints) {
        if (constraints.maxWidth >= 720) {
          return IntrinsicHeight(
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Expanded(child: cards[0]),
                const SizedBox(width: 12),
                Expanded(child: cards[1]),
                const SizedBox(width: 12),
                Expanded(child: cards[2]),
                const SizedBox(width: 12),
                Expanded(child: cards[3]),
              ],
            ),
          );
        }
        if (constraints.maxWidth >= 360) {
          return Column(
            children: [
              IntrinsicHeight(
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Expanded(child: cards[0]),
                    const SizedBox(width: 12),
                    Expanded(child: cards[1]),
                  ],
                ),
              ),
              const SizedBox(height: 12),
              IntrinsicHeight(
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Expanded(child: cards[2]),
                    const SizedBox(width: 12),
                    Expanded(child: cards[3]),
                  ],
                ),
              ),
            ],
          );
        }
        return Column(
          children: [
            cards[0],
            const SizedBox(height: 10),
            cards[1],
            const SizedBox(height: 10),
            cards[2],
            const SizedBox(height: 10),
            cards[3],
          ],
        );
      },
    );

    if (profile.formTimeline.length < 2) {
      return gridWidget;
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        gridWidget,
        const SizedBox(height: 12),
        _buildFormTimelineCard(palette, profile, growthAccentColor),
      ],
    );
  }

  Widget _buildFormTimelineCard(
    AppColorPalette palette,
    AthleteProfileInfo profile,
    Color accentColor,
  ) {
    final navy = palette.surfaceContrast;
    final secondaryStop = Color.lerp(navy, const Color(0xFF1A3E5C), 0.6)!;
    final pts = profile.formTimeline;

    String shortDate(String iso) {
      final p = iso.split('-');
      if (p.length >= 3) return '${p[2]}.${p[1]}';
      return iso;
    }

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(18),
        gradient: LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [navy, secondaryStop],
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Row(
                children: [
                  Icon(Icons.show_chart_rounded, size: 20, color: accentColor),
                  const SizedBox(width: 8),
                  const Text(
                    'Son 12 Ay Form Grafiği',
                    style: TextStyle(
                      fontFamily: AppTextStyles.displayFontFamily,
                      fontFamilyFallback: AppTextStyles.fontFamilyFallback,
                      fontSize: 15,
                      fontWeight: FontWeight.w700,
                      color: Colors.white,
                    ),
                  ),
                ],
              ),
              Text(
                '05',
                style: TextStyle(
                  fontFamily: AppTextStyles.displayFontFamily,
                  fontSize: 11,
                  fontWeight: FontWeight.w600,
                  color: accentColor,
                  fontFeatures: const [FontFeature.tabularFigures()],
                ),
              ),
            ],
          ),
          const SizedBox(height: 4),
          const Text(
            'Kendi branş medyanlarına göre (0.00 = kariyer ortalaması)',
            style: TextStyle(
              fontFamily: AppTextStyles.fontFamily,
              fontSize: 11,
              color: Colors.white60,
            ),
          ),
          const SizedBox(height: 12),
          SizedBox(
            height: 92,
            width: double.infinity,
            child: CustomPaint(
              painter: _FormTimelinePainter(
                points: pts,
                accentColor: accentColor,
              ),
            ),
          ),
          const SizedBox(height: 6),
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(
                shortDate(pts.first.date),
                style: const TextStyle(
                  fontFamily: AppTextStyles.monoFontFamily,
                  fontSize: 10,
                  color: Colors.white54,
                ),
              ),
              if (pts.length >= 3)
                Text(
                  shortDate(pts[pts.length ~/ 2].date),
                  style: const TextStyle(
                    fontFamily: AppTextStyles.monoFontFamily,
                    fontSize: 10,
                    color: Colors.white54,
                  ),
                ),
              Text(
                shortDate(pts.last.date),
                style: const TextStyle(
                  fontFamily: AppTextStyles.monoFontFamily,
                  fontSize: 10,
                  color: Colors.white70,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildLegendDotLabel({
    required Color dotColor,
    Color? borderColor,
    required String text,
  }) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Container(
          width: 7,
          height: 7,
          decoration: BoxDecoration(
            color: dotColor,
            shape: BoxShape.circle,
            border: borderColor != null
                ? Border.all(color: borderColor, width: 1)
                : null,
          ),
        ),
        const SizedBox(width: 5),
        Flexible(
          child: FittedBox(
            fit: BoxFit.scaleDown,
            alignment: Alignment.centerLeft,
            child: Text(
              text,
              maxLines: 1,
              style: const TextStyle(
                fontFamily: AppTextStyles.monoFontFamily,
                fontSize: 10.5,
                fontWeight: FontWeight.w600,
                color: Colors.white70,
              ),
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildCompactDualDotAxis({
    required double recentScore,
    double? careerScore,
  }) {
    final recClamp = recentScore.clamp(-1.0, 1.0);
    final carClamp = careerScore?.clamp(-1.0, 1.0);
    return Padding(
      padding: const EdgeInsets.only(top: 6, bottom: 2),
      child: Column(
        children: [
          const Row(
            children: [
              Expanded(
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  alignment: Alignment.centerLeft,
                  child: Text(
                    'Sprint',
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 9.5,
                      color: Colors.white54,
                    ),
                  ),
                ),
              ),
              Expanded(
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  alignment: Alignment.center,
                  child: Text(
                    'Dengeli',
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 9.5,
                      color: Colors.white54,
                    ),
                  ),
                ),
              ),
              Expanded(
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  alignment: Alignment.centerRight,
                  child: Text(
                    'Dayanıklılık',
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 9.5,
                      color: Colors.white54,
                    ),
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 3),
          SizedBox(
            height: 10,
            child: Stack(
          alignment: Alignment.center,
          children: [
            Container(
              height: 3,
              decoration: BoxDecoration(
                color: Colors.white.withAlpha(45),
                borderRadius: BorderRadius.circular(2),
              ),
            ),
            Align(
              alignment: Alignment.center,
              child: Container(
                width: 1,
                height: 7,
                color: Colors.white.withAlpha(90),
              ),
            ),
            if (carClamp != null)
              Align(
                alignment: Alignment(-carClamp, 0),
                child: Container(
                  width: 7,
                  height: 7,
                  decoration: BoxDecoration(
                    color: Colors.white.withAlpha(110),
                    shape: BoxShape.circle,
                  ),
                ),
              ),
            Align(
              alignment: Alignment(-recClamp, 0),
              child: Container(
                width: 9,
                height: 9,
                decoration: BoxDecoration(
                  color: Colors.white,
                  shape: BoxShape.circle,
                  border: Border.all(
                    color: const Color(0xFFEF4444),
                    width: 1.5,
                  ),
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

  Widget _buildDarkInsightCard(
    AppColorPalette palette, {
    required String number,
    required IconData icon,
    required Color accentColor,
    required String value,
    int valueMaxLines = 1,
    required String subtitle,
    String? caption,
    String? extraSubtitle,
    String? extraCaption,
    Widget? middleExtra,
    Widget? customBody,
  }) {
    final navy = palette.surfaceContrast;
    final secondaryStop = Color.lerp(navy, const Color(0xFF1A3E5C), 0.6)!;

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(18),
        gradient: LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [navy, secondaryStop],
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Icon(icon, size: 21, color: accentColor),
              Text(
                number,
                style: TextStyle(
                  fontFamily: AppTextStyles.displayFontFamily,
                  fontSize: 11,
                  fontWeight: FontWeight.w600,
                  color: accentColor,
                  fontFeatures: const [FontFeature.tabularFigures()],
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              if (valueMaxLines > 1)
                Text(
                  value,
                  maxLines: valueMaxLines,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(
                    fontFamily: AppTextStyles.displayFontFamily,
                    fontFamilyFallback: AppTextStyles.fontFamilyFallback,
                    fontSize: 15.5,
                    fontWeight: FontWeight.w700,
                    color: Colors.white,
                    height: 1.18,
                  ),
                )
              else
                FittedBox(
                  fit: BoxFit.scaleDown,
                  alignment: Alignment.centerLeft,
                  child: Text(
                    value,
                    maxLines: 1,
                    style: const TextStyle(
                      fontFamily: AppTextStyles.displayFontFamily,
                      fontFamilyFallback: AppTextStyles.fontFamilyFallback,
                      fontSize: 16,
                      fontWeight: FontWeight.w700,
                      color: Colors.white,
                      height: 1.15,
                    ),
                  ),
                ),
              if (middleExtra != null) middleExtra,
              if (customBody != null)
                customBody
              else ...[
                const SizedBox(height: 4),
                Text(
                  subtitle,
                  maxLines: 3,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 12,
                    height: 1.3,
                    color: Colors.white70,
                  ),
                ),
              ],
              if (caption != null) ...[
                const SizedBox(height: 2),
                Text(
                  caption,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 10.5,
                    height: 1.25,
                    color: Colors.white54,
                  ),
                ),
              ],
              if (extraSubtitle != null) ...[
                const SizedBox(height: 5),
                Text(
                  extraSubtitle,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontFamily: AppTextStyles.monoFontFamily,
                    fontSize: 11,
                    fontWeight: FontWeight.w600,
                    color: Colors.white70,
                  ),
                ),
              ],
              if (extraCaption != null) ...[
                const SizedBox(height: 2),
                Text(
                  extraCaption,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 10.5,
                    height: 1.25,
                    color: Colors.white54,
                  ),
                ),
              ],
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildDarkBranchSelector(
    AppColorPalette palette, {
    required List<String> effectiveBranches,
    required String activeBranch,
    required String dominantBranch,
  }) {
    const strokeOrder = ['free', 'back', 'breast', 'fly', 'medley'];
    const strokeNamesTr = {
      'free': 'Serbest',
      'back': 'Sırtüstü',
      'breast': 'Kurbağalama',
      'fly': 'Kelebek',
      'medley': 'Karışık',
    };

    // Stile göre mesafeleri ve orijinal sıra önceliğini topla
    final Map<String, List<int>> distsByStroke = {};
    final Map<String, String> firstBranchByStroke = {};
    for (final raw in effectiveBranches) {
      final parts = raw.trim().toLowerCase().split('_');
      if (parts.length != 2) continue;
      final st = parts[0];
      final d = int.tryParse(parts[1]);
      if (d == null) continue;
      firstBranchByStroke.putIfAbsent(st, () => '${st}_$d');
      final list = distsByStroke.putIfAbsent(st, () => <int>[]);
      if (!list.contains(d)) list.add(d);
    }
    for (final list in distsByStroke.values) {
      list.sort();
    }

    final activeParts = activeBranch.trim().toLowerCase().split('_');
    final activeStroke = activeParts.isNotEmpty ? activeParts[0] : '';
    final activeDist =
        activeParts.length == 2 ? int.tryParse(activeParts[1]) : null;

    if (activeStroke.isNotEmpty && activeDist != null) {
      final list = distsByStroke.putIfAbsent(activeStroke, () => <int>[]);
      if (!list.contains(activeDist)) {
        list.add(activeDist);
        list.sort();
      }
      firstBranchByStroke.putIfAbsent(
        activeStroke,
        () => '${activeStroke}_$activeDist',
      );
    }

    final orderedStrokes = <String>[
      for (final st in strokeOrder)
        if (distsByStroke.containsKey(st)) st,
      for (final st in distsByStroke.keys)
        if (!strokeOrder.contains(st)) st,
    ];

    final activeDists = distsByStroke[activeStroke] ?? const <int>[];
    final navy = palette.surfaceContrast;
    final secondaryStop = Color.lerp(navy, const Color(0xFF1A3E5C), 0.6)!;

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.fromLTRB(14, 12, 14, 12),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(18),
        gradient: LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [navy, secondaryStop],
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // 1. Satır: Stil Sekmeleri
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: List.generate(orderedStrokes.length, (idx) {
                final st = orderedStrokes[idx];
                final isSel = st == activeStroke;
                final stLabel = strokeNamesTr[st] ?? st;
                return Padding(
                  padding: EdgeInsets.only(
                    right: idx < orderedStrokes.length - 1 ? 6 : 0,
                  ),
                  child: Material(
                    color: Colors.transparent,
                    child: InkWell(
                      borderRadius: BorderRadius.circular(20),
                      onTap: onBranchChanged == null || isSel
                          ? null
                          : () {
                              final domParts =
                                  dominantBranch.trim().toLowerCase().split('_');
                              if (domParts.length == 2 && domParts[0] == st) {
                                final domD = int.tryParse(domParts[1]);
                                if (domD != null &&
                                    (distsByStroke[st]?.contains(domD) ??
                                        false)) {
                                  onBranchChanged!('${st}_$domD');
                                  return;
                                }
                              }
                              final fallback = firstBranchByStroke[st] ??
                                  '${st}_${distsByStroke[st]!.first}';
                              onBranchChanged!(fallback);
                            },
                      child: Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 9,
                          vertical: 6,
                        ),
                        decoration: BoxDecoration(
                          color: isSel
                              ? const Color(0xFF22A6B3)
                              : Colors.white.withAlpha(20),
                          borderRadius: BorderRadius.circular(20),
                          border: Border.all(
                            color: isSel
                                ? const Color(0xFF38BDF8)
                                : Colors.white.withAlpha(35),
                          ),
                        ),
                        child: Text(
                          stLabel,
                          style: TextStyle(
                            fontFamily: AppTextStyles.fontFamily,
                            fontSize: 12,
                            fontWeight:
                                isSel ? FontWeight.w700 : FontWeight.w500,
                            color: isSel ? Colors.white : Colors.white70,
                          ),
                        ),
                      ),
                    ),
                  ),
                );
              }),
            ),
          ),
          if (activeDists.isNotEmpty) ...[
            const SizedBox(height: 8),
            // 2. Satır: Seçili stile ait mesafeler
            SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(
                children: activeDists.map((d) {
                  final isSel = d == activeDist;
                  final brCode = '${activeStroke}_$d';
                  return Padding(
                    padding: const EdgeInsets.only(right: 6),
                    child: Material(
                      color: Colors.transparent,
                      child: InkWell(
                        borderRadius: BorderRadius.circular(12),
                        onTap: onBranchChanged == null || isSel
                            ? null
                            : () => onBranchChanged!(brCode),
                        child: Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 11,
                            vertical: 5,
                          ),
                          decoration: BoxDecoration(
                            color: isSel
                                ? const Color(0xFF10B981)
                                : Colors.white.withAlpha(14),
                            borderRadius: BorderRadius.circular(12),
                            border: Border.all(
                              color: isSel
                                  ? Colors.white.withAlpha(180)
                                  : Colors.white.withAlpha(30),
                            ),
                          ),
                          child: Text(
                            '${d}m',
                            style: TextStyle(
                              fontFamily: AppTextStyles.monoFontFamily,
                              fontSize: 12,
                              fontWeight:
                                  isSel ? FontWeight.w700 : FontWeight.w500,
                              color: isSel ? Colors.white : Colors.white70,
                            ),
                          ),
                        ),
                      ),
                    ),
                  );
                }).toList(),
              ),
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildDarkPredictionBandCard(
    AppColorPalette palette, {
    required AthleteProfileCard data,
    required String activeBranch,
  }) {
    final pred = data.nextRacePrediction;
    final navy = palette.surfaceContrast;
    final secondaryStop = Color.lerp(navy, const Color(0xFF1A3E5C), 0.6)!;
    final isWide = pred.showWideUncertaintyBadge;
    final badgeColor =
        isWide ? const Color(0xFFFB923C) : const Color(0xFF10B981);
    final badgeText = isWide ? 'Geniş Tahmin Aralığı' : 'Yüksek Tutarlılık';

    final p10 = pred.cqrLowSecondsP10;
    final p90 = pred.cqrHighSecondsP90;
    final p50 = pred.expectedSecondsP50;
    final pb = data.currentBestSeconds > 0 ? data.currentBestSeconds : null;
    final lastRace = data.branchAnalysis?.lastRaceSec;
    final bool isLastSameAsPb =
        pb != null && lastRace != null && (pb - lastRace).abs() <= 0.01;

    double? normPos(double? sec) {
      if (sec == null || p10 == null || p90 == null) return null;
      double lo = p10;
      double hi = p90;
      if (pb != null) {
        if (pb < lo) lo = pb;
        if (pb > hi) hi = pb;
      }
      final center = p50 ?? ((p10 + p90) / 2.0);
      final halfLeft = (center - lo).abs();
      final halfRight = (hi - center).abs();
      final halfSpan = (halfLeft > halfRight ? halfLeft : halfRight)
          .clamp(0.01, double.infinity);
      final axisHalf = halfSpan * 1.45;
      final axisMin = center - axisHalf;
      final axisMax = center + axisHalf;
      // Sol uç = Yavaş (axisMax), Sağ uç = Hızlı (axisMin), Tahmin ortada
      return ((axisMax - sec) / (axisMax - axisMin)).clamp(0.0, 1.0);
    }

    final p50Pos = normPos(p50);
    final pbPos = normPos(pb);
    final lastPos = (lastRace != null && !isLastSameAsPb) ? normPos(lastRace) : null;
    double? bandStart;
    double? bandEnd;
    if (p10 != null && p90 != null) {
      bandStart = normPos(p90);
      bandEnd = normPos(p10);
    }

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(18),
        gradient: LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [navy, secondaryStop],
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text.rich(
                  TextSpan(
                    text: '${formatBranchLabel(activeBranch)} • Sıradaki Yarış Tahmini',
                    style: const TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 11.5,
                      fontWeight: FontWeight.w600,
                      color: Colors.white70,
                    ),
                    children: [
                      if ((data.branchAnalysis?.branchRacesCount ?? 0) > 0)
                        TextSpan(
                          text:
                              ' • ${data.branchAnalysis!.branchRacesCount} yarış',
                          style: const TextStyle(
                            fontSize: 10.5,
                            fontWeight: FontWeight.w500,
                            color: Colors.white54,
                          ),
                        ),
                    ],
                  ),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              const SizedBox(width: 8),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                decoration: BoxDecoration(
                  color: badgeColor.withAlpha(35),
                  borderRadius: BorderRadius.circular(8),
                  border: Border.all(color: badgeColor.withAlpha(140)),
                ),
                child: Text(
                  badgeText,
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 10.5,
                    fontWeight: FontWeight.w700,
                    color: badgeColor,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          Center(
            child: Text(
              formatSwimSeconds(p50),
              textAlign: TextAlign.center,
              style: const TextStyle(
                fontFamily: AppTextStyles.monoFontFamily,
                fontSize: 30,
                fontWeight: FontWeight.w800,
                color: Colors.white,
              ),
            ),
          ),
          if (p10 != null && p90 != null) ...[
            const SizedBox(height: 4),
            LayoutBuilder(
              builder: (context, constraints) {
                final w = constraints.maxWidth;
                final bLeft = (bandStart ?? 0.15) * w;
                final bRight = (bandEnd ?? 0.85) * w;
                final bW = (bRight - bLeft).clamp(8.0, w);
                final p50X = (p50Pos ?? 0.5) * w;

                double placeLabelLeft(double dotX, double labelW) {
                  if (dotX >= p50X) {
                    var l = (dotX + 7).clamp(0.0, w - labelW);
                    if (l <= p50X + 4 && dotX - (labelW + 4) >= 0) {
                      l = (dotX - (labelW + 6)).clamp(0.0, w - labelW);
                    }
                    return l;
                  } else {
                    var l = (dotX - (labelW + 6)).clamp(0.0, w - labelW);
                    if (l + labelW >= p50X - 4 && dotX + 7 <= w - labelW) {
                      l = (dotX + 7).clamp(0.0, w - labelW);
                    }
                    return l;
                  }
                }

                TextAlign placeLabelAlign(double dotX, double leftPos, double labelW) {
                  return leftPos + labelW / 2 >= dotX ? TextAlign.left : TextAlign.right;
                }

                const pbLabelStyle = TextStyle(
                  fontFamily: AppTextStyles.monoFontFamily,
                  fontSize: 12,
                  fontWeight: FontWeight.w600,
                  color: Color(0xFF38BDF8),
                );
                const lastLabelStyle = TextStyle(
                  fontFamily: AppTextStyles.monoFontFamily,
                  fontSize: 10.5,
                  fontWeight: FontWeight.w600,
                  color: Color(0xFFFBBF24),
                );
                double measureLabelW(String text, TextStyle style) {
                  if (text.isEmpty) return 0.0;
                  final tp = TextPainter(
                    text: TextSpan(text: text, style: style),
                    maxLines: 1,
                    textDirection: TextDirection.ltr,
                  )..layout();
                  return (tp.width + 4.0).clamp(0.0, w);
                }

                final pbText = isLastSameAsPb
                    ? 'PB · Son ${formatSwimSeconds(pb)}'
                    : (pb != null ? 'PB ${formatSwimSeconds(pb)}' : '');
                final pbLabelW = measureLabelW(pbText, pbLabelStyle);
                double pbLabelLeft = 0.0;
                TextAlign pbAlign = TextAlign.center;
                if (pbPos != null) {
                  final pbX = pbPos * w;
                  pbLabelLeft = placeLabelLeft(pbX, pbLabelW);
                  pbAlign = placeLabelAlign(pbX, pbLabelLeft, pbLabelW);
                }

                final lastText = lastPos != null
                    ? 'Son ${formatSwimSeconds(lastRace)}'
                    : '';
                final lastLabelW = measureLabelW(lastText, lastLabelStyle);
                double lastLabelLeft = 0.0;
                TextAlign lastAlign = TextAlign.center;
                bool staggerSon = false;
                if (lastPos != null) {
                  final lastX = lastPos * w;
                  lastLabelLeft = placeLabelLeft(lastX, lastLabelW);
                  lastAlign = placeLabelAlign(lastX, lastLabelLeft, lastLabelW);
                  if (pbPos != null) {
                    staggerSon = (pbLabelLeft < lastLabelLeft + lastLabelW + 4) &&
                        (lastLabelLeft < pbLabelLeft + pbLabelW + 4);
                  }
                }

                final trackTop = staggerSon ? 44.0 : 28.0;
                final totalH = staggerSon ? 71.0 : 55.0;
                final pbLabelTop = staggerSon ? 19.0 : 2.0;
                const lastLabelTop = 2.0;

                return SizedBox(
                  height: totalH,
                  child: Stack(
                    alignment: Alignment.centerLeft,
                    children: [
                      // Tüm eksen arka plan çubuğu (koyu soluk #253B4E)
                      Positioned(
                        top: trackTop,
                        left: 0,
                        right: 0,
                        child: Container(
                          height: 4,
                          decoration: BoxDecoration(
                            color: const Color(0xFF253B4E),
                            borderRadius: BorderRadius.circular(2),
                          ),
                        ),
                      ),
                      // p10-p90 tahmin aralığı (ortada daraltılmış turkuaz/yeşil segment)
                      Positioned(
                        top: trackTop - 1,
                        left: bLeft,
                        child: Container(
                          height: 6,
                          width: bW,
                          decoration: BoxDecoration(
                            gradient: const LinearGradient(
                              colors: [
                                Color(0xFF22A6B3),
                                Color(0xFF10B981),
                              ],
                            ),
                            borderRadius: BorderRadius.circular(3),
                          ),
                        ),
                      ),
                      // Bant sol uç noktası + p90 süresi (hemen altında)
                      Positioned(
                        top: trackTop - 1.5,
                        left: (bLeft - 3.5).clamp(0.0, w - 7),
                        child: Container(
                          width: 7,
                          height: 7,
                          decoration: BoxDecoration(
                            color: const Color(0xFF22A6B3),
                            shape: BoxShape.circle,
                            border: Border.all(color: Colors.white70, width: 1),
                          ),
                        ),
                      ),
                      Positioned(
                        top: trackTop + 10,
                        left: (bLeft - 24).clamp(0.0, w - 48),
                        width: 48,
                        child: Text(
                          formatSwimSeconds(p90),
                          textAlign: TextAlign.center,
                          style: const TextStyle(
                            fontFamily: AppTextStyles.monoFontFamily,
                            fontSize: 10,
                            color: Colors.white70,
                          ),
                        ),
                      ),
                      // Bant sağ uç noktası + p10 süresi (hemen altında)
                      Positioned(
                        top: trackTop - 1.5,
                        left: (bRight - 3.5).clamp(0.0, w - 7),
                        child: Container(
                          width: 7,
                          height: 7,
                          decoration: BoxDecoration(
                            color: const Color(0xFF10B981),
                            shape: BoxShape.circle,
                            border: Border.all(color: Colors.white70, width: 1),
                          ),
                        ),
                      ),
                      Positioned(
                        top: trackTop + 10,
                        left: (bRight - 24).clamp(0.0, w - 48),
                        width: 48,
                        child: Text(
                          formatSwimSeconds(p10),
                          textAlign: TextAlign.center,
                          style: const TextStyle(
                            fontFamily: AppTextStyles.monoFontFamily,
                            fontSize: 10,
                            fontWeight: FontWeight.w600,
                            color: Color(0xFF10B981),
                          ),
                        ),
                      ),
                      // PB noktası + etiketi (üstte)
                      if (pbPos != null && pb != null) ...[
                        Positioned(
                          top: pbLabelTop,
                          left: pbLabelLeft,
                          width: pbLabelW,
                          child: Text(
                            pbText,
                            textAlign: pbAlign,
                            maxLines: 1,
                            softWrap: false,
                            style: pbLabelStyle,
                          ),
                        ),
                        Positioned(
                          top: trackTop - 3,
                          left: (pbPos * w - 5).clamp(0.0, w - 10),
                          child: Container(
                            width: 10,
                            height: 10,
                            decoration: BoxDecoration(
                              color: const Color(0xFF38BDF8),
                              shape: BoxShape.circle,
                              border: Border.all(
                                color: Colors.white.withAlpha(210),
                                width: 1.2,
                              ),
                            ),
                          ),
                        ),
                      ],
                      // Son Yarış noktası + etiketi (üstte, gerekirse kademeli)
                      if (lastPos != null) ...[
                        Positioned(
                          top: lastLabelTop,
                          left: lastLabelLeft,
                          width: lastLabelW,
                          child: Text(
                            lastText,
                            textAlign: lastAlign,
                            maxLines: 1,
                            softWrap: false,
                            style: lastLabelStyle,
                          ),
                        ),
                        Positioned(
                          top: trackTop - 1.5,
                          left: (lastPos * w - 3.5).clamp(0.0, w - 7),
                          child: Container(
                            width: 7,
                            height: 7,
                            decoration: BoxDecoration(
                              color: const Color(0xFFFBBF24),
                              shape: BoxShape.circle,
                              border: Border.all(
                                color: Colors.white.withAlpha(190),
                                width: 1,
                              ),
                            ),
                          ),
                        ),
                      ],
                      // Tahmin noktası + yukarıdaki büyük dereceye dikey bağlantı çizgisi
                      if (p50Pos != null) ...[
                        Positioned(
                          top: 0,
                          left: (p50X - 0.75).clamp(0.0, w - 1.5),
                          child: Container(
                            width: 1.5,
                            height: trackTop - 4,
                            color: const Color(0xFF10B981).withAlpha(200),
                          ),
                        ),
                        Positioned(
                          top: trackTop - 5,
                          left: (p50X - 7).clamp(0.0, w - 14),
                          child: Container(
                            width: 14,
                            height: 14,
                            decoration: BoxDecoration(
                              color: const Color(0xFF10B981),
                              shape: BoxShape.circle,
                              border: Border.all(color: Colors.white, width: 2.2),
                              boxShadow: const [
                                BoxShadow(
                                  color: Color(0x6610B981),
                                  blurRadius: 6,
                                  spreadRadius: 1,
                                ),
                              ],
                            ),
                          ),
                        ),
                      ],
                    ],
                  ),
                );
              },
            ),
          ],
          if (pred.imHybridApplied) ...[
            const SizedBox(height: 8),
            Text(
              pred.imV3RawP50 != null && pred.imCompositeRefSeconds != null
                  ? '50/50 Hibrit (v3: ${formatSwimSeconds(pred.imV3RawP50)} · 4×100m Ref: ${formatSwimSeconds(pred.imCompositeRefSeconds)})'
                  : '4×100m stil toplamı ve v3 tahmini 50/50 hibrit birleştirildi.',
              style: const TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 10.5,
                color: Colors.white60,
              ),
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildDarkBranchKpiStrip(
    AppColorPalette palette, {
    required AthleteProfileInfo profile,
    required BranchAnalysis? branchAnalysis,
    double? pbSec,
  }) {
    final navy = palette.surfaceContrast;
    final secondaryStop = Color.lerp(navy, const Color(0xFF1A3E5C), 0.6)!;
    final pbDays = branchAnalysis?.daysSincePb ?? profile.daysSincePb;
    final pbText = pbDays != null ? '$pbDays gün önce' : '-';
    final pbColor =
        (pbDays != null && pbDays > 365) ? const Color(0xFFFB923C) : Colors.white;

    int? lastRaceDays;
    final lastDateStr = branchAnalysis?.lastRaceDate;
    if (lastDateStr != null && lastDateStr.isNotEmpty) {
      final dt = DateTime.tryParse(lastDateStr);
      if (dt != null) {
        final diff = DateTime.now().difference(dt).inDays;
        lastRaceDays = diff < 0 ? 0 : diff;
      }
    }
    final lastSec = branchAnalysis?.lastRaceSec;
    final bool isLastSameAsPb = (lastSec != null &&
            pbSec != null &&
            (lastSec - pbSec).abs() <= 0.01) ||
        (lastRaceDays != null && pbDays != null && lastRaceDays == pbDays);
    final String? pbSubLbl = isLastSameAsPb
        ? 'Son yarış: PB'
        : (lastRaceDays != null ? 'Son: $lastRaceDays gün' : null);

    final slope = branchAnalysis?.slopeVal ??
        branchAnalysis?.slopeZ12m ??
        profile.slopeZ12m;
    final slopeWin = branchAnalysis?.slopeWindow;
    final String slopeText;
    final Color slopeColor;
    final IconData slopeIcon;
    final Color slopeIconColor;
    if (slope == null) {
      slopeText = '-';
      slopeColor = Colors.white54;
      slopeIcon = Icons.trending_flat_rounded;
      slopeIconColor = Colors.white54;
    } else if (slope > 0.05) {
      slopeText = '↑ Yükselişte';
      slopeColor = const Color(0xFF10B981);
      slopeIcon = Icons.trending_up_rounded;
      slopeIconColor = const Color(0xFF10B981);
    } else if (slope < -0.05) {
      slopeText = '↓ Yavaşladı';
      slopeColor = const Color(0xFFFB923C);
      slopeIcon = Icons.trending_down_rounded;
      slopeIconColor = const Color(0xFFFB923C);
    } else {
      slopeText = '→ Dengeli';
      slopeColor = Colors.white70;
      slopeIcon = Icons.trending_flat_rounded;
      slopeIconColor = Colors.white70;
    }

    final int? brPct = branchAnalysis?.branchPercentile;
    final String pctText = brPct != null ? 'İlk %$brPct' : '-';
    final Color pctColor;
    final Color pctIconColor;
    if (brPct == null) {
      pctColor = Colors.white54;
      pctIconColor = Colors.white54;
    } else if (brPct <= 15) {
      pctColor = const Color(0xFF10B981);
      pctIconColor = const Color(0xFF10B981);
    } else if (brPct <= 50) {
      pctColor = const Color(0xFF38BDF8);
      pctIconColor = const Color(0xFF38BDF8);
    } else {
      pctColor = Colors.white70;
      pctIconColor = Colors.white70;
    }

    Widget kpiItem(
      IconData icon,
      String lbl,
      String val,
      Color valColor, {
      String? subLbl,
      Color? iconColor,
    }) {
      return Expanded(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.center,
          children: [
            Row(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                Icon(
                  icon,
                  size: 13,
                  color: iconColor ?? const Color(0xFF38BDF8),
                ),
                const SizedBox(width: 4),
                Flexible(
                  child: Text(
                    lbl,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 10.5,
                      color: Colors.white60,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 4),
            Text(
              val,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              textAlign: TextAlign.center,
              style: TextStyle(
                fontFamily: AppTextStyles.monoFontFamily,
                fontSize: 12.5,
                fontWeight: FontWeight.w700,
                color: valColor,
              ),
            ),
            if (subLbl != null && subLbl.isNotEmpty) ...[
              const SizedBox(height: 2),
              Text(
                subLbl,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                textAlign: TextAlign.center,
                style: const TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 9.5,
                  color: Colors.white54,
                ),
              ),
            ],
          ],
        ),
      );
    }

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 12),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(18),
        gradient: LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [navy, secondaryStop],
        ),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          kpiItem(
            Icons.history_rounded,
            'PB',
            pbText,
            pbColor,
            subLbl: pbSubLbl,
          ),
          Container(width: 1, height: 28, color: Colors.white.withAlpha(35)),
          kpiItem(
            slopeIcon,
            'Yaş Gelişimi',
            slopeText,
            slopeColor,
            subLbl: slope != null ? slopeWin : null,
            iconColor: slopeIconColor,
          ),
          Container(width: 1, height: 28, color: Colors.white.withAlpha(35)),
          kpiItem(
            Icons.leaderboard_rounded,
            'Yaşıt Dilimi',
            pctText,
            pctColor,
            subLbl: brPct != null ? 'PB bazlı' : null,
            iconColor: pctIconColor,
          ),
        ],
      ),
    );
  }

  Widget _buildDarkShapAndGoalCard(
    AppColorPalette palette, {
    required AthleteProfileCard data,
  }) {
    final pred = data.nextRacePrediction;
    final navy = palette.surfaceContrast;
    final secondaryStop = Color.lerp(navy, const Color(0xFF1A3E5C), 0.6)!;

    final breakdown = List<FactorBreakdownItem>.from(pred.factorBreakdownSeconds)
      ..sort((a, b) => b.deltaSeconds.abs().compareTo(a.deltaSeconds.abs()));
    final baseSec = pred.baseReferenceSeconds;
    final p50Sec = pred.expectedSecondsP50;
    final canShowWaterfall =
        breakdown.isNotEmpty && baseSec != null && p50Sec != null;

    String? nextGoal = data.branchAnalysis?.nextTierGoalTr;
    if (nextGoal == null || nextGoal.isEmpty) {
      final unreached = data.goalLadder.where((g) => !g.reached).toList();
      if (unreached.isNotEmpty) {
        nextGoal =
            '${unreached.first.displayLabel} (${unreached.first.gapSeconds.abs().toStringAsFixed(2)} sn)';
      } else if (data.goalLadder.isNotEmpty) {
        nextGoal = 'Zirve bandını koruma / yeni PB';
      }
    }

    Widget waterfallRow({
      required String title,
      String? subtitle,
      required String deltaText,
      required Color deltaColor,
      required String runningText,
      Color runningColor = Colors.white70,
      bool isMuted = false,
      bool isTotal = false,
    }) {
      return Container(
        padding: EdgeInsets.symmetric(
          horizontal: isTotal ? 8 : 0,
          vertical: isTotal ? 8 : 6,
        ),
        decoration: isTotal
            ? BoxDecoration(
                color: Colors.white.withAlpha(18),
                borderRadius: BorderRadius.circular(10),
                border: Border(
                  top: BorderSide(color: Colors.white.withAlpha(35)),
                ),
              )
            : null,
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    title,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: isTotal ? 12 : (isMuted ? 11 : 11.5),
                      fontWeight: isTotal
                          ? FontWeight.w700
                          : (isMuted ? FontWeight.w500 : FontWeight.w600),
                      color: isMuted ? Colors.white60 : Colors.white,
                    ),
                  ),
                  if (subtitle != null && subtitle.isNotEmpty) ...[
                    const SizedBox(height: 1.5),
                    Text(
                      subtitle,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                        fontFamily: AppTextStyles.fontFamily,
                        fontSize: 10,
                        color: Colors.white54,
                      ),
                    ),
                  ],
                ],
              ),
            ),
            const SizedBox(width: 8),
            SizedBox(
              width: 72,
              child: Text(
                deltaText,
                textAlign: TextAlign.right,
                style: TextStyle(
                  fontFamily: AppTextStyles.monoFontFamily,
                  fontSize: isTotal ? 11.5 : 11,
                  fontWeight: isTotal ? FontWeight.w700 : FontWeight.w600,
                  color: deltaColor,
                  fontFeatures: const [FontFeature.tabularFigures()],
                ),
              ),
            ),
            const SizedBox(width: 8),
            SizedBox(
              width: 58,
              child: Text(
                runningText,
                textAlign: TextAlign.right,
                style: TextStyle(
                  fontFamily: AppTextStyles.monoFontFamily,
                  fontSize: isTotal ? 12 : 11,
                  fontWeight: isTotal ? FontWeight.w700 : FontWeight.w600,
                  color: runningColor,
                  fontFeatures: const [FontFeature.tabularFigures()],
                ),
              ),
            ),
          ],
        ),
      );
    }

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(18),
        gradient: LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [navy, secondaryStop],
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: const [
              Text(
                'Etki Faktörleri',
                style: TextStyle(
                  fontFamily: AppTextStyles.displayFontFamily,
                  fontSize: 13.5,
                  fontWeight: FontWeight.w700,
                  color: Colors.white,
                ),
              ),
              Text(
                '– hızlandırır · + yavaşlatır',
                style: TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 10,
                  color: Colors.white54,
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          if (canShowWaterfall) ...[
            const Row(
              children: [
                Expanded(
                  child: Text(
                    'Faktör',
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 10,
                      color: Colors.white54,
                    ),
                  ),
                ),
                SizedBox(width: 8),
                SizedBox(
                  width: 72,
                  child: Text(
                    'Etki',
                    textAlign: TextAlign.right,
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 10,
                      color: Colors.white54,
                    ),
                  ),
                ),
                SizedBox(width: 8),
                SizedBox(
                  width: 58,
                  child: Text(
                    'Kalan Süre',
                    textAlign: TextAlign.right,
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 10,
                      color: Colors.white54,
                    ),
                  ),
                ),
              ],
            ),
            Divider(height: 10, thickness: 1, color: Colors.white.withAlpha(25)),
            waterfallRow(
              title: 'Taban Süre',
              subtitle: 'Yaş × branş referansı',
              deltaText: '—',
              deltaColor: Colors.white54,
              runningText: formatSwimSeconds(baseSec),
              runningColor: Colors.white,
            ),
            ...() {
              var runningSec = baseSec;
              final rows = <Widget>[];
              for (final item in breakdown) {
                final dSec = item.deltaSeconds;
                runningSec += dSec;
                final isFast = dSec < 0 || item.direction == 'faster';
                final isSlow = dSec > 0 || item.direction == 'slower';
                final dColor = isFast
                    ? const Color(0xFF10B981)
                    : (isSlow ? const Color(0xFFFB923C) : Colors.white54);
                final sign = dSec > 0 ? '+' : '';
                rows.add(
                  Divider(
                    height: 2,
                    thickness: 0.6,
                    color: Colors.white.withAlpha(14),
                  ),
                );
                rows.add(
                  waterfallRow(
                    title: item.label,
                    subtitle: item.detailTr,
                    deltaText: '$sign${dSec.toStringAsFixed(2)} sn',
                    deltaColor: dColor,
                    runningText: formatSwimSeconds(runningSec),
                  ),
                );
              }
              final rem = p50Sec - runningSec;
              if (rem.abs() >= 0.05) {
                final remSign = rem > 0 ? '+' : '';
                final remColor = rem < 0
                    ? const Color(0xFF10B981).withAlpha(210)
                    : const Color(0xFFFB923C).withAlpha(210);
                rows.add(
                  Divider(
                    height: 2,
                    thickness: 0.6,
                    color: Colors.white.withAlpha(14),
                  ),
                );
                rows.add(
                  waterfallRow(
                    title: 'Diğer küçük etkiler',
                    deltaText: '$remSign${rem.toStringAsFixed(2)} sn',
                    deltaColor: remColor,
                    runningText: formatSwimSeconds(p50Sec),
                    runningColor: Colors.white60,
                    isMuted: true,
                  ),
                );
              }
              return rows;
            }(),
            const SizedBox(height: 6),
            Builder(
              builder: (context) {
                final totalDelta = p50Sec - baseSec;
                final tSign = totalDelta > 0 ? '+' : '';
                final tColor = totalDelta < 0
                    ? const Color(0xFF10B981)
                    : (totalDelta > 0
                        ? const Color(0xFFFB923C)
                        : Colors.white70);
                return waterfallRow(
                  title: 'Tahmin (P50)',
                  deltaText: '$tSign${totalDelta.toStringAsFixed(2)} sn',
                  deltaColor: tColor,
                  runningText: formatSwimSeconds(p50Sec),
                  runningColor: Colors.white,
                  isTotal: true,
                );
              },
            ),
            const SizedBox(height: 8),
          ] else if (pred.uiExplanationsTr.isNotEmpty)
            for (final exp in pred.uiExplanationsTr.take(3))
              Padding(
                padding: const EdgeInsets.only(bottom: 4),
                child: Text(
                  '• $exp',
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 11.5,
                    color: Colors.white70,
                  ),
                ),
              ),
          if (nextGoal != null && nextGoal.isNotEmpty) ...[
            const SizedBox(height: 4),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
              decoration: BoxDecoration(
                color: const Color(0xFF22A6B3).withAlpha(35),
                borderRadius: BorderRadius.circular(10),
                border: Border.all(
                  color: const Color(0xFF22A6B3).withAlpha(110),
                ),
              ),
              child: Row(
                children: [
                  const Icon(
                    Icons.flag_rounded,
                    size: 14,
                    color: Color(0xFF38BDF8),
                  ),
                  const SizedBox(width: 6),
                  Expanded(
                    child: Text(
                      'Hedef: $nextGoal',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                        fontFamily: AppTextStyles.fontFamily,
                        fontSize: 11.5,
                        fontWeight: FontWeight.w600,
                        color: Colors.white,
                      ),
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

  Widget _buildDarkGoalLadderCard(
    AppColorPalette palette,
    List<GoalStep> ladder,
  ) {
    final navy = palette.surfaceContrast;
    final secondaryStop = Color.lerp(navy, const Color(0xFF1A3E5C), 0.6)!;

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(18),
        gradient: LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [navy, secondaryStop],
        ),
        border: Border.all(color: Colors.white.withAlpha(25)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Row(
            children: [
              Icon(
                Icons.flag_rounded,
                size: 18,
                color: Color(0xFF38BDF8),
              ),
              SizedBox(width: 8),
              Text(
                'Hedef Basamakları',
                style: TextStyle(
                  fontFamily: AppTextStyles.displayFontFamily,
                  fontSize: 13.5,
                  fontWeight: FontWeight.w700,
                  color: Colors.white,
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          for (var i = 0; i < ladder.length; i++)
            _buildGoalStepRow(
              ladder[i],
              isFirst: i == 0,
              isLast: i == ladder.length - 1,
            ),
        ],
      ),
    );
  }

  Widget _buildGoalStepRow(
    GoalStep step, {
    required bool isFirst,
    required bool isLast,
  }) {
    final isReached = step.reached;
    final isNext = step.isNextTarget;
    final isMilli = step.step == 'milli_takim';

    String? subLabel;
    if (isMilli && step.source == 'official_katilim') {
      subLabel = step.barajEvent ?? '14-17 Nisan 2027 Seçmesi';
    } else if (step.source == 'top3_proxy') {
      subLabel = 'İlk 3 Sporcu Ort.';
    }

    final gapText = isReached
        ? 'Geçildi'
        : '-${step.gapSeconds.abs().toStringAsFixed(2)} sn';

    final rowBg = isNext
        ? const Color(0xFF38BDF8).withAlpha(26)
        : (isMilli ? const Color(0xFF38BDF8).withAlpha(12) : Colors.transparent);
    final rowBorder = isNext
        ? Border.all(color: const Color(0xFF38BDF8).withAlpha(95))
        : (isMilli
            ? Border.all(color: const Color(0xFF38BDF8).withAlpha(45))
            : null);

    return IntrinsicHeight(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          SizedBox(
            width: 24,
            child: Column(
              children: [
                Expanded(
                  child: isFirst
                      ? const SizedBox.shrink()
                      : Container(
                          width: 1.5,
                          color: Colors.white.withAlpha(35),
                        ),
                ),
                Icon(
                  isReached
                      ? Icons.check_circle_rounded
                      : (isNext
                          ? Icons.flag_rounded
                          : Icons.radio_button_unchecked),
                  size: isNext ? 16 : 14,
                  color: isReached
                      ? const Color(0xFF10B981)
                      : (isNext ? const Color(0xFF38BDF8) : Colors.white38),
                ),
                Expanded(
                  child: isLast
                      ? const SizedBox.shrink()
                      : Container(
                          width: 1.5,
                          color: Colors.white.withAlpha(35),
                        ),
                ),
              ],
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: Container(
              margin: EdgeInsets.only(bottom: isLast ? 0 : 6),
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
              decoration: BoxDecoration(
                color: rowBg,
                borderRadius: BorderRadius.circular(10),
                border: rowBorder,
              ),
              child: Row(
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            Flexible(
                              child: Text(
                                step.displayLabel,
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: TextStyle(
                                  fontFamily: AppTextStyles.fontFamily,
                                  fontSize: 12,
                                  fontWeight:
                                      isNext ? FontWeight.w700 : FontWeight.w600,
                                  color: isMilli
                                      ? const Color(0xFF7DD3FC)
                                      : Colors.white,
                                ),
                              ),
                            ),
                            if (isMilli) ...[
                              const SizedBox(width: 6),
                              Container(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 6,
                                  vertical: 1.5,
                                ),
                                decoration: BoxDecoration(
                                  color: const Color(0xFF38BDF8).withAlpha(30),
                                  borderRadius: BorderRadius.circular(6),
                                ),
                                child: const Text(
                                  'Seçme',
                                  style: TextStyle(
                                    fontFamily: AppTextStyles.fontFamily,
                                    fontSize: 9.5,
                                    fontWeight: FontWeight.w600,
                                    color: Color(0xFF7DD3FC),
                                  ),
                                ),
                              ),
                            ],
                          ],
                        ),
                        if (subLabel != null) ...[
                          const SizedBox(height: 2),
                          Text(
                            subLabel,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(
                              fontFamily: AppTextStyles.fontFamily,
                              fontSize: 10,
                              color: Colors.white60,
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
                  const SizedBox(width: 8),
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      Text(
                        formatSwimSeconds(step.targetSeconds),
                        style: TextStyle(
                          fontFamily: AppTextStyles.monoFontFamily,
                          fontSize: 12,
                          fontWeight: FontWeight.w700,
                          color: isNext ? Colors.white : Colors.white.withAlpha(220),
                          fontFeatures: const [FontFeature.tabularFigures()],
                        ),
                      ),
                      Text(
                        gapText,
                        style: TextStyle(
                          fontFamily: AppTextStyles.monoFontFamily,
                          fontSize: 10.5,
                          fontWeight: FontWeight.w600,
                          color: isReached
                              ? const Color(0xFF10B981)
                              : (isNext
                                  ? const Color(0xFF38BDF8)
                                  : Colors.white54),
                          fontFeatures: const [FontFeature.tabularFigures()],
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _FormTimelinePainter extends CustomPainter {
  final List<FormTimelinePoint> points;
  final Color accentColor;

  _FormTimelinePainter({
    required this.points,
    required this.accentColor,
  });

  @override
  void paint(Canvas canvas, Size size) {
    if (points.length < 2) return;
    const padX = 14.0;
    const padTop = 16.0;
    const padBot = 10.0;
    final drawW = (size.width - padX * 2).clamp(1.0, double.infinity);
    final drawH = (size.height - padTop - padBot).clamp(1.0, double.infinity);

    double minY = 0.0;
    double maxY = 0.0;
    for (final p in points) {
      if (p.zRelMean < minY) minY = p.zRelMean;
      if (p.zRelMean > maxY) maxY = p.zRelMean;
    }
    minY = (minY - 0.15).clamp(-3.0, -0.25);
    maxY = (maxY + 0.15).clamp(0.25, 3.0);
    final spanY = (maxY - minY).abs() < 1e-6 ? 1.0 : (maxY - minY);

    double toX(int idx) => padX + (idx / (points.length - 1)) * drawW;
    double toY(double v) => padTop + (1.0 - (v - minY) / spanY) * drawH;

    // 0.00 referans çizgisi
    final zeroY = toY(0.0);
    final zeroPaint = Paint()
      ..color = Colors.white.withAlpha(65)
      ..strokeWidth = 1.0;
    const dashW = 4.0;
    const dashGap = 4.0;
    double dx = padX;
    while (dx < size.width - padX) {
      final nextX = (dx + dashW).clamp(padX, size.width - padX);
      canvas.drawLine(Offset(dx, zeroY), Offset(nextX, zeroY), zeroPaint);
      dx += dashW + dashGap;
    }

    // Çizgi
    final linePaint = Paint()
      ..color = accentColor.withAlpha(220)
      ..strokeWidth = 2.2
      ..style = PaintingStyle.stroke
      ..strokeCap = StrokeCap.round
      ..strokeJoin = StrokeJoin.round;
    final path = Path();
    for (int i = 0; i < points.length; i++) {
      final o = Offset(toX(i), toY(points[i].zRelMean));
      if (i == 0) {
        path.moveTo(o.dx, o.dy);
      } else {
        path.lineTo(o.dx, o.dy);
      }
    }
    canvas.drawPath(path, linePaint);

    // Noktalar ve ilk/son değer etiketleri
    for (int i = 0; i < points.length; i++) {
      final pt = points[i];
      final o = Offset(toX(i), toY(pt.zRelMean));
      final inWin = pt.inFormWindow;
      final r = inWin ? 4.2 : 3.0;
      final fillPaint = Paint()
        ..color = inWin ? accentColor : Colors.white.withAlpha(135)
        ..style = PaintingStyle.fill;
      canvas.drawCircle(o, r, fillPaint);
      if (inWin) {
        final borderPaint = Paint()
          ..color = Colors.white
          ..strokeWidth = 1.3
          ..style = PaintingStyle.stroke;
        canvas.drawCircle(o, r, borderPaint);
      }

      if (i == 0 || i == points.length - 1) {
        final sign = pt.zRelMean >= 0 ? '+' : '';
        final tp = TextPainter(
          text: TextSpan(
            text: '$sign${pt.zRelMean.toStringAsFixed(2)}',
            style: TextStyle(
              fontFamily: AppTextStyles.monoFontFamily,
              fontSize: 9.5,
              fontWeight: FontWeight.w600,
              color: inWin ? Colors.white : Colors.white70,
            ),
          ),
          textDirection: TextDirection.ltr,
        )..layout();
        final labelX = (o.dx - tp.width / 2).clamp(2.0, size.width - tp.width - 2.0);
        final labelY = (o.dy - 14.0).clamp(0.0, size.height - tp.height);
        tp.paint(canvas, Offset(labelX, labelY));
      }
    }
  }

  @override
  bool shouldRepaint(covariant _FormTimelinePainter oldDelegate) {
    return oldDelegate.points != points || oldDelegate.accentColor != accentColor;
  }
}

Widget _buildDarkPeerComparisonCard(
  AppColorPalette palette, {
  required PeerComparisonChart chart,
}) {
  final navy = palette.surfaceContrast;
  final secondaryStop = Color.lerp(navy, const Color(0xFF1A3E5C), 0.6)!;
  final ath = chart.athleteSeries;
  final band = chart.peerBandSeries;
  final fc = chart.forecastPoint;

  String shortDate(String iso) {
    final p = iso.split('-');
    if (p.length >= 3) return '${p[2]}.${p[1]}.${p[0].substring(2)}';
    return iso;
  }

  final nColor =
      chart.lowSample ? const Color(0xFFFB923C) : const Color(0xFF38BDF8);

  return Container(
    width: double.infinity,
    padding: const EdgeInsets.all(16),
    decoration: BoxDecoration(
      borderRadius: BorderRadius.circular(18),
      gradient: LinearGradient(
        begin: Alignment.topLeft,
        end: Alignment.bottomRight,
        colors: [navy, secondaryStop],
      ),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            const Row(
              children: [
                Icon(
                  Icons.insights_rounded,
                  size: 18,
                  color: Color(0xFF38BDF8),
                ),
                SizedBox(width: 8),
                Text(
                  'Yaşıt Gelişim Kıyaslaması',
                  style: TextStyle(
                    fontFamily: AppTextStyles.displayFontFamily,
                    fontFamilyFallback: AppTextStyles.fontFamilyFallback,
                    fontSize: 14,
                    fontWeight: FontWeight.w700,
                    color: Colors.white,
                  ),
                ),
              ],
            ),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
              decoration: BoxDecoration(
                color: nColor.withAlpha(30),
                borderRadius: BorderRadius.circular(8),
                border: Border.all(color: nColor.withAlpha(110)),
              ),
              child: Text(
                chart.lowSample
                    ? 'N=${chart.cohortN} (Düşük)'
                    : 'N=${chart.cohortN} yaşıt',
                style: TextStyle(
                  fontFamily: AppTextStyles.monoFontFamily,
                  fontSize: 10,
                  fontWeight: FontWeight.w600,
                  color: nColor,
                ),
              ),
            ),
          ],
        ),
        const SizedBox(height: 4),
        Text(
          chart.cohortLabel,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: const TextStyle(
            fontFamily: AppTextStyles.fontFamily,
            fontSize: 11,
            color: Colors.white60,
          ),
        ),
        const SizedBox(height: 12),
        SizedBox(
          height: 118,
          width: double.infinity,
          child: CustomPaint(
            painter: _PeerComparisonPainter(
              athleteSeries: ath,
              peerBandSeries: band,
              forecastPoint: fc,
            ),
          ),
        ),
        const SizedBox(height: 6),
        Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            Text(
              shortDate(ath.first.date),
              style: const TextStyle(
                fontFamily: AppTextStyles.monoFontFamily,
                fontSize: 9.5,
                color: Colors.white54,
              ),
            ),
            if (ath.length >= 2)
              Text(
                shortDate(ath.last.date),
                style: const TextStyle(
                  fontFamily: AppTextStyles.monoFontFamily,
                  fontSize: 9.5,
                  color: Colors.white54,
                ),
              ),
            const Text(
              'Tahmin',
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 9.5,
                fontWeight: FontWeight.w600,
                color: Color(0xFF10B981),
              ),
            ),
          ],
        ),
        const SizedBox(height: 8),
        const Wrap(
          spacing: 12,
          runSpacing: 4,
          children: [
            Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(Icons.circle, size: 8, color: Color(0xFF10B981)),
                SizedBox(width: 4),
                Text(
                  'Senin Derecelerin',
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 10,
                    color: Colors.white70,
                  ),
                ),
              ],
            ),
            Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(Icons.square_rounded, size: 9, color: Color(0xFF38BDF8)),
                SizedBox(width: 4),
                Text(
                  'Yaşıt Bandı (P25–P75)',
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 10,
                    color: Colors.white70,
                  ),
                ),
              ],
            ),
            Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(Icons.auto_awesome, size: 10, color: Color(0xFF10B981)),
                SizedBox(width: 4),
                Text(
                  'Tahmin & CQR',
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 10,
                    color: Colors.white70,
                  ),
                ),
              ],
            ),
          ],
        ),
      ],
    ),
  );
}

class _PeerComparisonPainter extends CustomPainter {
  final List<PeerAthletePoint> athleteSeries;
  final List<PeerBandPoint> peerBandSeries;
  final PeerForecastPoint? forecastPoint;

  _PeerComparisonPainter({
    required this.athleteSeries,
    required this.peerBandSeries,
    required this.forecastPoint,
  });

  @override
  void paint(Canvas canvas, Size size) {
    if (athleteSeries.isEmpty) return;

    final allSecs = <double>[];
    for (final p in athleteSeries) {
      allSecs.add(p.sec);
    }
    for (final b in peerBandSeries) {
      allSecs.add(b.lowSec);
      allSecs.add(b.highSec);
    }
    if (forecastPoint?.p50Sec != null) allSecs.add(forecastPoint!.p50Sec!);
    if (forecastPoint?.cqrLowSec != null) {
      allSecs.add(forecastPoint!.cqrLowSec!);
    }
    if (forecastPoint?.cqrHighSec != null) {
      allSecs.add(forecastPoint!.cqrHighSec!);
    }
    if (allSecs.isEmpty) return;

    var minSec = allSecs.reduce((a, b) => a < b ? a : b);
    var maxSec = allSecs.reduce((a, b) => a > b ? a : b);
    if ((maxSec - minSec).abs() < 0.5) {
      minSec -= 0.5;
      maxSec += 0.5;
    } else {
      final pad = (maxSec - minSec) * 0.12;
      minSec -= pad;
      maxSec += pad;
    }

    const leftPad = 44.0;
    const rightPad = 14.0;
    const topPad = 8.0;
    const bottomPad = 8.0;
    final plotW = (size.width - leftPad - rightPad).clamp(10.0, size.width);
    final plotH = (size.height - topPad - bottomPad).clamp(10.0, size.height);

    // Yukarı = hızlı (minSec), Aşağı = yavaş (maxSec)
    double yFor(double sec) {
      final r = (sec - minSec) / (maxSec - minSec);
      return topPad + r.clamp(0.0, 1.0) * plotH;
    }

    final hasForecast = forecastPoint?.p50Sec != null;
    final histRightFrac = hasForecast ? 0.86 : 1.0;

    // Gerçek zaman ekseni (firstDate .. lastDate)
    final allDatesMs = <int>[];
    for (final p in athleteSeries) {
      final dt = DateTime.tryParse(p.date);
      if (dt != null) allDatesMs.add(dt.millisecondsSinceEpoch);
    }
    for (final b in peerBandSeries) {
      final dt = DateTime.tryParse(b.date);
      if (dt != null) allDatesMs.add(dt.millisecondsSinceEpoch);
    }
    final minMs =
        allDatesMs.isNotEmpty ? allDatesMs.reduce((a, b) => a < b ? a : b) : 0;
    final maxMs =
        allDatesMs.isNotEmpty ? allDatesMs.reduce((a, b) => a > b ? a : b) : 0;
    final spanMs = maxMs - minMs;

    double xForDate(String dateStr, int fallbackIdx, int fallbackLen) {
      final dt = DateTime.tryParse(dateStr);
      if (dt != null && spanMs > 0) {
        final t = ((dt.millisecondsSinceEpoch - minMs) / spanMs).clamp(0.0, 1.0);
        return leftPad + t * plotW * histRightFrac;
      }
      if (fallbackLen <= 1) return leftPad + plotW * histRightFrac * 0.5;
      return leftPad + (fallbackIdx / (fallbackLen - 1)) * plotW * histRightFrac;
    }

    final gridPaint = Paint()
      ..color = Colors.white.withAlpha(22)
      ..strokeWidth = 1.0;
    for (final frac in [0.0, 0.5, 1.0]) {
      final y = topPad + frac * plotH;
      canvas.drawLine(Offset(leftPad, y), Offset(leftPad + plotW, y), gridPaint);
    }

    void drawSecLabel(double sec, double y, Color c) {
      final tp = TextPainter(
        text: TextSpan(
          text: formatSwimSeconds(sec),
          style: TextStyle(
            fontFamily: AppTextStyles.monoFontFamily,
            fontSize: 9,
            color: c,
          ),
        ),
        textDirection: TextDirection.ltr,
      )..layout();
      tp.paint(
        canvas,
        Offset(0, (y - tp.height / 2).clamp(0.0, size.height - tp.height)),
      );
    }

    drawSecLabel(minSec, topPad, Colors.white54);
    drawSecLabel((minSec + maxSec) / 2, topPad + plotH * 0.5, Colors.white38);
    drawSecLabel(maxSec, topPad + plotH, Colors.white54);

    // Yumuşak eğri (Catmull-Rom -> Cubic Bezier, taşma önlemeli)
    void addSmoothCurve(Path path, List<Offset> pts, {bool moveToFirst = true}) {
      if (pts.isEmpty) return;
      if (moveToFirst) path.moveTo(pts.first.dx, pts.first.dy);
      if (pts.length == 1) return;
      const smoothness = 0.28;
      for (var i = 0; i < pts.length - 1; i++) {
        final p0 = i > 0 ? pts[i - 1] : pts[i];
        final p1 = pts[i];
        final p2 = pts[i + 1];
        final p3 = i + 2 < pts.length ? pts[i + 2] : p2;

        final dx12 = p2.dx - p1.dx;
        final c1x = p1.dx + dx12 * smoothness;
        final c2x = p2.dx - dx12 * smoothness;

        final rawC1y = p1.dy + (p2.dy - p0.dy) * (smoothness * 0.5);
        final rawC2y = p2.dy - (p3.dy - p1.dy) * (smoothness * 0.5);
        final yMinSeg = math.min(p1.dy, p2.dy);
        final yMaxSeg = math.max(p1.dy, p2.dy);
        final c1y = rawC1y.clamp(yMinSeg, yMaxSeg);
        final c2y = rawC2y.clamp(yMinSeg, yMaxSeg);

        path.cubicTo(c1x, c1y, c2x, c2y, p2.dx, p2.dy);
      }
    }

    if (peerBandSeries.length >= 2) {
      final upperPts = <Offset>[];
      final lowerPts = <Offset>[];
      final medPts = <Offset>[];
      for (var i = 0; i < peerBandSeries.length; i++) {
        final b = peerBandSeries[i];
        final x = xForDate(b.date, i, peerBandSeries.length);
        upperPts.add(Offset(x, yFor(b.lowSec)));
        lowerPts.add(Offset(x, yFor(b.highSec)));
        medPts.add(Offset(x, yFor(b.medSec)));
      }
      final poly = Path();
      addSmoothCurve(poly, upperPts, moveToFirst: true);
      poly.lineTo(lowerPts.last.dx, lowerPts.last.dy);
      addSmoothCurve(poly, lowerPts.reversed.toList(), moveToFirst: false);
      poly.close();
      canvas.drawPath(
        poly,
        Paint()..color = const Color(0xFF38BDF8).withAlpha(42),
      );

      final medPath = Path();
      addSmoothCurve(medPath, medPts, moveToFirst: true);
      canvas.drawPath(
        medPath,
        Paint()
          ..color = const Color(0xFF38BDF8).withAlpha(155)
          ..style = PaintingStyle.stroke
          ..strokeWidth = 1.5,
      );
    }

    final nPts = athleteSeries.length;
    final athPts = <Offset>[
      for (var i = 0; i < nPts; i++)
        Offset(xForDate(athleteSeries[i].date, i, nPts), yFor(athleteSeries[i].sec)),
    ];
    if (athPts.length >= 2) {
      final athPath = Path()..moveTo(athPts.first.dx, athPts.first.dy);
      for (var i = 1; i < athPts.length; i++) {
        athPath.lineTo(athPts[i].dx, athPts[i].dy);
      }
      canvas.drawPath(
        athPath,
        Paint()
          ..color = const Color(0xFF10B981)
          ..style = PaintingStyle.stroke
          ..strokeWidth = 2.2
          ..strokeCap = StrokeCap.round
          ..strokeJoin = StrokeJoin.round,
      );
    }

    for (var i = 0; i < athPts.length; i++) {
      final pt = athPts[i];
      final isPb = athleteSeries[i].isPb;
      canvas.drawCircle(
        pt,
        isPb ? 4.2 : 3.2,
        Paint()..color = isPb ? const Color(0xFFFBBF24) : const Color(0xFF10B981),
      );
      canvas.drawCircle(
        pt,
        isPb ? 4.2 : 3.2,
        Paint()
          ..color = Colors.white
          ..style = PaintingStyle.stroke
          ..strokeWidth = 1.2,
      );
    }

    if (hasForecast) {
      final fx = leftPad + plotW;
      final fy = yFor(forecastPoint!.p50Sec!);

      if (athPts.isNotEmpty) {
        final lastPt = athPts.last;
        const dash = 4.0;
        const gap = 3.0;
        final dx = fx - lastPt.dx;
        final dy = fy - lastPt.dy;
        final dist = math.sqrt(dx * dx + dy * dy);
        if (dist > 0) {
          var d = 0.0;
          final dashPaint = Paint()
            ..color = const Color(0xFF10B981).withAlpha(180)
            ..strokeWidth = 1.6;
          while (d < dist) {
            final dEnd = math.min(d + dash, dist);
            canvas.drawLine(
              Offset(lastPt.dx + dx * (d / dist), lastPt.dy + dy * (d / dist)),
              Offset(lastPt.dx + dx * (dEnd / dist), lastPt.dy + dy * (dEnd / dist)),
              dashPaint,
            );
            d += dash + gap;
          }
        }
      }

      if (forecastPoint!.cqrLowSec != null &&
          forecastPoint!.cqrHighSec != null) {
        final yLo = yFor(forecastPoint!.cqrLowSec!);
        final yHi = yFor(forecastPoint!.cqrHighSec!);
        final barPaint = Paint()
          ..color = const Color(0xFF10B981).withAlpha(170)
          ..strokeWidth = 2.0;
        canvas.drawLine(Offset(fx, yLo), Offset(fx, yHi), barPaint);
        canvas.drawLine(Offset(fx - 4, yLo), Offset(fx + 4, yLo), barPaint);
        canvas.drawLine(Offset(fx - 4, yHi), Offset(fx + 4, yHi), barPaint);
      }

      canvas.drawCircle(
        Offset(fx, fy),
        5.5,
        Paint()..color = const Color(0xFF10B981),
      );
      canvas.drawCircle(
        Offset(fx, fy),
        5.5,
        Paint()
          ..color = Colors.white
          ..style = PaintingStyle.stroke
          ..strokeWidth = 1.8,
      );
    }
  }

  @override
  bool shouldRepaint(covariant _PeerComparisonPainter oldDelegate) {
    return oldDelegate.athleteSeries != athleteSeries ||
        oldDelegate.peerBandSeries != peerBandSeries ||
        oldDelegate.forecastPoint != forecastPoint;
  }
}

Widget _buildDarkBranchPowerCard(
  AppColorPalette palette, {
  required BranchPowerProfile power,
}) {
  final navy = palette.surfaceContrast;
  final secondaryStop = Color.lerp(navy, const Color(0xFF1A3E5C), 0.6)!;

  return Container(
    width: double.infinity,
    padding: const EdgeInsets.all(16),
    decoration: BoxDecoration(
      borderRadius: BorderRadius.circular(18),
      gradient: LinearGradient(
        begin: Alignment.topLeft,
        end: Alignment.bottomRight,
        colors: [navy, secondaryStop],
      ),
      border: Border.all(color: Colors.white.withAlpha(25)),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            const Text(
              'Branş Güç Profili',
              style: TextStyle(
                fontFamily: AppTextStyles.displayFontFamily,
                fontSize: 14,
                fontWeight: FontWeight.w700,
                color: Colors.white,
              ),
            ),
            if (power.bestStroke != null && power.bestStroke!.isNotEmpty)
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                decoration: BoxDecoration(
                  color: const Color(0xFF10B981).withAlpha(24),
                  borderRadius: BorderRadius.circular(8),
                  border: Border.all(
                    color: const Color(0xFF10B981).withAlpha(110),
                  ),
                ),
                child: Text(
                  'Ana Stil: ${power.bestStroke}',
                  style: const TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 10.5,
                    fontWeight: FontWeight.w600,
                    color: Color(0xFF10B981),
                  ),
                ),
              ),
          ],
        ),
        const SizedBox(height: 12),
        for (final st in power.strokes) ...[
          Builder(
            builder: (context) {
              final pct = st.percentile;
              final hasData = pct != null;
              final fillRatio =
                  hasData ? ((100 - pct) / 100.0).clamp(0.05, 1.0) : 0.0;
              final barColor = st.isBest
                  ? const Color(0xFF10B981)
                  : const Color(0xFF22A6B3);
              return Padding(
                padding: const EdgeInsets.only(bottom: 9),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Text(
                          st.label,
                          style: TextStyle(
                            fontFamily: AppTextStyles.fontFamily,
                            fontSize: 12,
                            fontWeight:
                                st.isBest ? FontWeight.w700 : FontWeight.w500,
                            color: hasData ? Colors.white : Colors.white54,
                          ),
                        ),
                        if (st.isBest) ...[
                          const SizedBox(width: 6),
                          Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 6,
                              vertical: 1.5,
                            ),
                            decoration: BoxDecoration(
                              color: const Color(0xFF10B981).withAlpha(32),
                              borderRadius: BorderRadius.circular(6),
                            ),
                            child: const Text(
                              'En Güçlü',
                              style: TextStyle(
                                fontFamily: AppTextStyles.fontFamily,
                                fontSize: 9.5,
                                fontWeight: FontWeight.w700,
                                color: Color(0xFF10B981),
                              ),
                            ),
                          ),
                        ],
                        const Spacer(),
                        Text(
                          hasData ? 'İlk %$pct' : 'Veri yok',
                          style: TextStyle(
                            fontFamily: AppTextStyles.monoFontFamily,
                            fontSize: 11.5,
                            fontWeight:
                                st.isBest ? FontWeight.w700 : FontWeight.w600,
                            color: hasData
                                ? (st.isBest
                                    ? const Color(0xFF10B981)
                                    : Colors.white)
                                : Colors.white38,
                            fontFeatures: const [FontFeature.tabularFigures()],
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 4),
                    Container(
                      height: 5,
                      width: double.infinity,
                      decoration: BoxDecoration(
                        color: Colors.white.withAlpha(28),
                        borderRadius: BorderRadius.circular(3),
                      ),
                      child: hasData
                          ? FractionallySizedBox(
                              alignment: Alignment.centerLeft,
                              widthFactor: fillRatio,
                              child: Container(
                                decoration: BoxDecoration(
                                  color: barColor,
                                  borderRadius: BorderRadius.circular(3),
                                ),
                              ),
                            )
                          : const SizedBox.shrink(),
                    ),
                  ],
                ),
              );
            },
          ),
        ],
        if (power.distanceGroups.isNotEmpty) ...[
          Divider(height: 14, thickness: 1, color: Colors.white.withAlpha(28)),
          Wrap(
            spacing: 8,
            runSpacing: 6,
            children: [
              for (final dg in power.distanceGroups)
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 9,
                    vertical: 5,
                  ),
                  decoration: BoxDecoration(
                    color: dg.isBest
                        ? const Color(0xFF38BDF8).withAlpha(28)
                        : Colors.white.withAlpha(14),
                    borderRadius: BorderRadius.circular(8),
                    border: Border.all(
                      color: dg.isBest
                          ? const Color(0xFF38BDF8).withAlpha(140)
                          : Colors.white.withAlpha(35),
                    ),
                  ),
                  child: Text(
                    dg.percentile != null
                        ? '${dg.label} · İlk %${dg.percentile}'
                        : '${dg.label} · Veri yok',
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 10.5,
                      fontWeight:
                          dg.isBest ? FontWeight.w700 : FontWeight.w500,
                      color: dg.isBest
                          ? Colors.white
                          : (dg.percentile != null
                              ? Colors.white70
                              : Colors.white38),
                      fontFeatures: const [FontFeature.tabularFigures()],
                    ),
                  ),
                ),
            ],
          ),
        ],
      ],
    ),
  );
}
