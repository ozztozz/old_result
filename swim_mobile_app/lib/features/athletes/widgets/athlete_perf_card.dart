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

  const AthletePerfCard({
    super.key,
    this.card,
    this.isLoading = false,
    this.errorMessage,
    this.onRetry,
    this.availableBranches = const [],
    this.selectedBranch,
    this.onBranchChanged,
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
    final pred = data.nextRacePrediction;
    final activeBranch = selectedBranch ?? profile.selectedBranch;
    final isWide = pred.showWideUncertaintyBadge;

    final badgeBg = isWide ? palette.statusWarningBg : palette.statusSuccessBg;
    final badgeFg = isWide ? palette.statusWarning : palette.statusSuccess;
    final badgeText = isWide ? 'Geniş Tahmin Aralığı' : 'Yüksek Tutarlılık';

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        // =====================================================================
        // A. ÜST BLOK — Sabit Sporcu Profili (Cinsiyet rozeti yok)
        // =====================================================================
        Wrap(
          spacing: 8,
          runSpacing: 6,
          children: [
            _buildProfilePill(
              palette,
              '${profile.ageExact.toStringAsFixed(1)} Yaş',
              bg: palette.surfaceSecondary,
              fg: palette.textPrimary,
              border: palette.border,
              bold: true,
            ),
            _buildProfilePill(
              palette,
              profile.tierLabelTr,
              bg: palette.surfaceSecondary,
              fg: palette.textPrimary,
              border: palette.border,
            ),
            if (profile.dominantBranchRecentTr != null &&
                profile.dominantBranchCareerTr != null &&
                profile.dominantBranchRecentTr != profile.dominantBranchCareerTr)
              _buildProfilePill(
                palette,
                'Güncel (Son 12 Ay): ${profile.dominantBranchRecentTr}  ·  Tarihsel: ${profile.dominantBranchCareerTr}',
                bg: palette.surfaceSecondary,
                fg: palette.textSecondary,
                border: palette.border,
              )
            else if (profile.dominantBranchTr.isNotEmpty ||
                profile.dominantBranch.isNotEmpty)
              _buildProfilePill(
                palette,
                'Baskın: ${profile.dominantBranchTr.isNotEmpty ? profile.dominantBranchTr : formatBranchLabel(profile.dominantBranch)}',
                bg: palette.surfaceSecondary,
                fg: palette.textSecondary,
                border: palette.border,
              ),
            if (profile.isHistoryLeftCensored)
              _buildProfilePill(
                palette,
                'Kısıtlı Eski Geçmiş',
                bg: palette.surfaceSecondary,
                fg: palette.textMuted,
                border: palette.border,
              ),
          ],
        ),

        if (profile.branchShiftNoteTr != null) ...[
          const SizedBox(height: 6),
          Text(
            profile.branchShiftNoteTr!,
            style: TextStyle(
              fontFamily: AppTextStyles.fontFamily,
              fontSize: 11,
              color: palette.textMuted,
            ),
          ),
        ],

        if (profile.enduranceProfileRecent != null ||
            profile.enduranceProfileCareer != null) ...[
          const SizedBox(height: 10),
          _buildEnduranceComparisonSection(palette, profile),
        ] else if (profile.sprinterEnduranceScore != null &&
            profile.enduranceProfileLabel != null) ...[
          const SizedBox(height: 10),
          _buildEnduranceGauge(
            palette,
            profile.sprinterEnduranceScore!,
            profile.enduranceProfileLabel!,
          ),
        ],

        const SizedBox(height: 10),
        _buildSummaryBox(
          palette,
          data.buildGeneralProfileSummaryTr(),
          devSignals: profile.developmentSignals,
        ),

        // =====================================================================
        // Branş Seçici Çipleri
        // =====================================================================
        if (availableBranches.length > 1 && onBranchChanged != null) ...[
          const SizedBox(height: 12),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: availableBranches.map((br) {
                final isSel = br == activeBranch;
                return Padding(
                  padding: const EdgeInsets.only(right: 6),
                  child: ChoiceChip(
                    label: Text(
                      formatBranchLabel(br),
                      style: TextStyle(
                        fontFamily: AppTextStyles.fontFamily,
                        fontSize: 11.5,
                        fontWeight: isSel ? FontWeight.w700 : FontWeight.w500,
                      ),
                    ),
                    selected: isSel,
                    onSelected: (_) => onBranchChanged!(br),
                    visualDensity: VisualDensity.compact,
                    materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
                  ),
                );
              }).toList(),
            ),
          ),
        ],

        const SizedBox(height: 12),

        // =====================================================================
        // B. ALT BLOK — Seçili Branş Analizi
        // =====================================================================
        Text(
          'Seçili Branş Analizi',
          style: TextStyle(
            fontFamily: AppTextStyles.fontFamily,
            fontSize: 10.5,
            fontWeight: FontWeight.w600,
            color: palette.textMuted,
          ),
        ),
        const SizedBox(height: 2),
        Row(
          crossAxisAlignment: CrossAxisAlignment.center,
          children: [
            Expanded(
              child: Text(
                '${formatBranchLabel(activeBranch)} • Güncel PB: ${formatSwimSeconds(data.currentBestSeconds)}',
                style: TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 13.5,
                  fontWeight: FontWeight.w700,
                  color: palette.textPrimary,
                ),
              ),
            ),
            const SizedBox(width: 8),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 4),
              decoration: BoxDecoration(
                color: badgeBg,
                borderRadius: AppRadius.small,
                border: Border.all(color: badgeFg.withAlpha(80)),
              ),
              child: Text(
                badgeText,
                style: TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 11,
                  fontWeight: FontWeight.w700,
                  color: badgeFg,
                ),
              ),
            ),
          ],
        ),

        if (profile.daysSincePbLabel != null ||
            profile.trendLabelTr != null ||
            profile.totalRacesCount != null) ...[
          const SizedBox(height: 10),
          _buildKpiStrip(palette, profile),
        ],

        const SizedBox(height: 10),
        _buildSummaryBox(palette, data.buildBranchInsightTr()),

        const SizedBox(height: 12),

        // 2. CQR Tahmin Bandı & SHAP Gerekçeleri
        Container(
          width: double.infinity,
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(
            color: palette.surfaceSecondary,
            borderRadius: AppRadius.small,
            border: Border.all(color: palette.border),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Sıradaki Yarış Tahmini (50m)',
                style: TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 11.5,
                  fontWeight: FontWeight.w600,
                  color: palette.textSecondary,
                ),
              ),
              const SizedBox(height: 4),
              Row(
                crossAxisAlignment: CrossAxisAlignment.baseline,
                textBaseline: TextBaseline.alphabetic,
                children: [
                  Text(
                    formatSwimSeconds(pred.expectedSecondsP50),
                    style: TextStyle(
                      fontFamily: AppTextStyles.monoFontFamily,
                      fontSize: 22,
                      fontWeight: FontWeight.w700,
                      color: palette.primary,
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(
                      'Band: ${formatSwimSeconds(pred.cqrLowSecondsP10)} – ${formatSwimSeconds(pred.cqrHighSecondsP90)}'
                      '${pred.bandWidthSeconds != null ? ' (±${(pred.bandWidthSeconds! / 2).toStringAsFixed(2)}s)' : ''}',
                      style: TextStyle(
                        fontFamily: AppTextStyles.monoFontFamily,
                        fontSize: 11.5,
                        color: palette.textSecondary,
                      ),
                    ),
                  ),
                ],
              ),
              if (isWide) ...[
                const SizedBox(height: 6),
                Text(
                  'Bu yaş veya branşta yarıştan yarışa süre oynaklığı doğaldır; tek bir süre yerine yukarıdaki aralığı referans alın.',
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 11,
                    color: palette.textSecondary,
                  ),
                ),
              ],
              if (pred.uiExplanationsTr.isNotEmpty) ...[
                const SizedBox(height: 8),
                for (final exp in pred.uiExplanationsTr)
                  Padding(
                    padding: const EdgeInsets.only(top: 3),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          '• ',
                          style: TextStyle(
                            fontSize: 12,
                            color: palette.textSecondary,
                          ),
                        ),
                        Expanded(
                          child: Text(
                            exp,
                            style: TextStyle(
                              fontFamily: AppTextStyles.fontFamily,
                              fontSize: 11.5,
                              color: palette.textPrimary,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
              ],
            ],
          ),
        ),

        if (pred.factorBreakdownSeconds.isNotEmpty) ...[
          const SizedBox(height: 12),
          _buildFactorBreakdownTable(palette, pred),
        ],

        const SizedBox(height: 10),
        _buildHowCalculatedInfoBox(context, palette),

        if (data.branchAnalysis != null) ...[
          const SizedBox(height: 12),
          _buildDetailedAnalysisExpansion(
            context,
            palette,
            data.branchAnalysis!,
            data.currentBestSeconds,
            profile.developmentSignals,
          ),
        ],

        const SizedBox(height: 12),

        // 3. Hedef Basamakları (yavaştan -> hızlıya)
        Text(
          'Hedef Basamakları',
          style: TextStyle(
            fontFamily: AppTextStyles.fontFamily,
            fontSize: 13,
            fontWeight: FontWeight.w700,
            color: palette.textPrimary,
          ),
        ),
        const SizedBox(height: 6),
        for (final step in data.goalLadder) _buildGoalRow(palette, step),
      ],
    );
  }

  Widget _buildProfilePill(
    AppColorPalette palette,
    String text, {
    required Color bg,
    required Color fg,
    required Color border,
    bool bold = false,
  }) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
      decoration: BoxDecoration(
        color: bg,
        borderRadius: AppRadius.small,
        border: Border.all(color: border),
      ),
      child: Text(
        text,
        style: TextStyle(
          fontFamily: AppTextStyles.fontFamily,
          fontSize: 11,
          fontWeight: bold ? FontWeight.w700 : FontWeight.w600,
          color: fg,
        ),
      ),
    );
  }

  Widget _buildSummaryBox(
    AppColorPalette palette,
    String summaryText, {
    DevelopmentSignals? devSignals,
  }) {
    final hasGrowthNote =
        devSignals != null && devSignals.growthPhaseNoteTr != null;
    final hasRatios = devSignals != null &&
        (devSignals.enduranceRatio10050 != null ||
            devSignals.enduranceRatio200100 != null ||
            devSignals.clubEnvironmentZ != null);

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: palette.surfaceSecondary,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: palette.border),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Padding(
            padding: const EdgeInsets.only(top: 2),
            child: Icon(
              Icons.insights_outlined,
              size: 16,
              color: palette.primary,
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  summaryText,
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 12,
                    height: 1.45,
                    color: palette.textPrimary,
                  ),
                ),
                if (hasGrowthNote) ...[
                  const SizedBox(height: 6),
                  Text(
                    devSignals.growthPhaseNoteTr!,
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 11.5,
                      height: 1.4,
                      color: palette.textSecondary,
                    ),
                  ),
                ],
                if (hasRatios) ...[
                  const SizedBox(height: 8),
                  Wrap(
                    spacing: 8,
                    runSpacing: 4,
                    children: [
                      if (devSignals.enduranceRatio10050 != null)
                        _buildMiniMetricTag(
                          palette,
                          '100/50 Oranı: ${devSignals.enduranceRatio10050!.toStringAsFixed(2)}',
                        ),
                      if (devSignals.enduranceRatio200100 != null)
                        _buildMiniMetricTag(
                          palette,
                          '200/100 Oranı: ${devSignals.enduranceRatio200100!.toStringAsFixed(2)}',
                        ),
                      if (devSignals.clubEnvironmentZ != null)
                        _buildMiniMetricTag(
                          palette,
                          'Kulüp Ortamı: ${devSignals.clubEnvironmentZ! >= 0 ? '+' : ''}${devSignals.clubEnvironmentZ!.toStringAsFixed(2)} SD',
                        ),
                    ],
                  ),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildMiniMetricTag(AppColorPalette palette, String text) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
      decoration: BoxDecoration(
        color: palette.surface,
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: palette.border),
      ),
      child: Text(
        text,
        style: TextStyle(
          fontFamily: AppTextStyles.monoFontFamily,
          fontSize: 10.5,
          fontWeight: FontWeight.w600,
          color: palette.textSecondary,
        ),
      ),
    );
  }

  Widget _buildFactorBreakdownTable(
    AppColorPalette palette,
    RacePrediction pred,
  ) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: palette.surfaceSecondary,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: palette.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  'Tahmine Etki Eden Kriterler',
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 12.5,
                    fontWeight: FontWeight.w700,
                    color: palette.textPrimary,
                  ),
                ),
              ),
              Text(
                '− hızlandırır | + yavaşlatır',
                style: TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 10.5,
                  color: palette.textMuted,
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          for (final item in pred.factorBreakdownSeconds) ...[
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 4),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          item.label,
                          style: TextStyle(
                            fontFamily: AppTextStyles.fontFamily,
                            fontSize: 11.5,
                            fontWeight: FontWeight.w600,
                            color: palette.textPrimary,
                          ),
                        ),
                        if (item.detailTr.isNotEmpty)
                          Text(
                            item.detailTr,
                            style: TextStyle(
                              fontFamily: AppTextStyles.fontFamily,
                              fontSize: 10.5,
                              color: palette.textMuted,
                            ),
                          ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 8),
                  Text(
                    '${item.deltaSeconds > 0 ? '+' : ''}${item.deltaSeconds.toStringAsFixed(2)} sn',
                    style: TextStyle(
                      fontFamily: AppTextStyles.monoFontFamily,
                      fontSize: 11.5,
                      fontWeight: FontWeight.w700,
                      color: item.direction == 'faster'
                          ? palette.statusSuccess
                          : (item.direction == 'slower'
                              ? palette.statusWarning
                              : palette.textSecondary),
                    ),
                  ),
                ],
              ),
            ),
          ],
          Divider(height: 14, thickness: 1, color: palette.border),
          Row(
            children: [
              Expanded(
                child: Text(
                  pred.baseReferenceSeconds != null
                      ? 'Tahmin (P50) • Taban: ${formatSwimSeconds(pred.baseReferenceSeconds)}'
                      : 'Tahmin (P50)',
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                    color: palette.textPrimary,
                  ),
                ),
              ),
              Text(
                formatSwimSeconds(pred.expectedSecondsP50),
                style: TextStyle(
                  fontFamily: AppTextStyles.monoFontFamily,
                  fontSize: 13,
                  fontWeight: FontWeight.w700,
                  color: palette.primary,
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildHowCalculatedInfoBox(
    BuildContext context,
    AppColorPalette palette,
  ) {
    return Container(
      width: double.infinity,
      decoration: BoxDecoration(
        color: palette.surfaceSecondary,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: palette.border),
      ),
      child: Theme(
        data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
        child: ExpansionTile(
          tilePadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 0),
          childrenPadding: const EdgeInsets.fromLTRB(12, 0, 12, 12),
          initiallyExpanded: false,
          leading: Icon(
            Icons.help_outline_rounded,
            size: 16,
            color: palette.textSecondary,
          ),
          title: Text(
            'Tahmin ve Aralık Nasıl Hesaplanır?',
            style: TextStyle(
              fontFamily: AppTextStyles.fontFamily,
              fontSize: 12,
              fontWeight: FontWeight.w600,
              color: palette.textPrimary,
            ),
          ),
          children: [
            _buildHowBullet(
              palette,
              'Model; yaş gelişimi, kişisel en iyi derece (PB), son yarış formu ve yarış sıklığı verilerini birleştirerek yaş grubu referansına göre saniye tahmini üretir.',
            ),
            const SizedBox(height: 6),
            _buildHowBullet(
              palette,
              'Tahmin aralığı (P10 – P90), benzer yarış geçmişine sahip sporcuların yaklaşık %80 oranında içinde kaldığı gerçekçi performans bandını gösterir; yarış verisi arttıkça bu bant daralır.',
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildHowBullet(AppColorPalette palette, String text) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          '• ',
          style: TextStyle(
            fontFamily: AppTextStyles.fontFamily,
            fontSize: 11.5,
            fontWeight: FontWeight.w700,
            color: palette.primary,
          ),
        ),
        Expanded(
          child: Text(
            text,
            style: TextStyle(
              fontFamily: AppTextStyles.fontFamily,
              fontSize: 11.5,
              height: 1.4,
              color: palette.textSecondary,
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildDetailedAnalysisExpansion(
    BuildContext context,
    AppColorPalette palette,
    BranchAnalysis analysis,
    double currentBestSeconds,
    DevelopmentSignals? devSignals,
  ) {
    final cons = analysis.consistency;
    final bigMeet = analysis.bigMeetResponse;

    return Container(
      width: double.infinity,
      decoration: BoxDecoration(
        color: palette.surfaceSecondary,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: palette.border),
      ),
      child: Theme(
        data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
        child: ExpansionTile(
          tilePadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 2),
          childrenPadding: const EdgeInsets.fromLTRB(12, 0, 12, 12),
          initiallyExpanded: false,
          title: Text(
            'Detaylı Gelişim & Müsabaka Analizi',
            style: TextStyle(
              fontFamily: AppTextStyles.fontFamily,
              fontSize: 12.5,
              fontWeight: FontWeight.w700,
              color: palette.textPrimary,
            ),
          ),
          children: [
            if (cons != null && cons.labelTr != null) ...[
              Row(
                children: [
                  Text(
                    'Yarış Tutarlılığı',
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 11.5,
                      fontWeight: FontWeight.w600,
                      color: palette.textSecondary,
                    ),
                  ),
                  const Spacer(),
                  _buildMiniMetricTag(
                    palette,
                    cons.spreadSecLast5 != null
                        ? '${cons.labelTr!} (±${cons.spreadSecLast5!.toStringAsFixed(2)} sn)'
                        : cons.labelTr!,
                  ),
                ],
              ),
              if (cons.noteTr != null) ...[
                const SizedBox(height: 4),
                Align(
                  alignment: Alignment.centerLeft,
                  child: Text(
                    cons.noteTr!,
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 11.5,
                      height: 1.4,
                      color: palette.textMuted,
                    ),
                  ),
                ),
              ],
              const SizedBox(height: 8),
            ],
            if (analysis.last3MedianSeconds != null)
              _buildDetailMetricRow(
                palette,
                'Son 3 Yarış Ortancası / Güncel PB',
                '${formatSwimSeconds(analysis.last3MedianSeconds)} / ${formatSwimSeconds(currentBestSeconds)}',
              ),
            if (bigMeet != null && bigMeet.labelTr != null)
              _buildDetailMetricRow(
                palette,
                'Kritik Yarış Tepkisi',
                bigMeet.deltaVsNormalZ != null
                    ? '${bigMeet.labelTr!} (${bigMeet.deltaVsNormalZ! >= 0 ? '+' : ''}${bigMeet.deltaVsNormalZ!.toStringAsFixed(2)} SD)'
                    : bigMeet.labelTr!,
              ),
            if (analysis.trendR2 != null || analysis.fieldStrengthZ != null)
              _buildDetailMetricRow(
                palette,
                'Trend İstikrarı (R²) / Rakip Havuzu',
                '${analysis.trendR2 != null ? analysis.trendR2!.toStringAsFixed(2) : '-'} / ${analysis.fieldStrengthZ != null ? '${analysis.fieldStrengthZ! >= 0 ? '+' : ''}${analysis.fieldStrengthZ!.toStringAsFixed(2)} SD' : '-'}',
              ),
            if (analysis.dqRatePct != null && analysis.dqRatePct! > 0)
              _buildDetailMetricRow(
                palette,
                'Diskalifiye Oranı',
                '%${analysis.dqRatePct!.toStringAsFixed(1)}',
              ),
            if (devSignals != null &&
                (devSignals.enduranceRatio10050 != null ||
                    devSignals.enduranceRatio200100 != null))
              _buildDetailMetricRow(
                palette,
                'Dayanıklılık Katsayıları (100/50 • 200/100)',
                '${devSignals.enduranceRatio10050?.toStringAsFixed(2) ?? '-'} • ${devSignals.enduranceRatio200100?.toStringAsFixed(2) ?? '-'}',
              ),
          ],
        ),
      ),
    );
  }

  Widget _buildDetailMetricRow(
    AppColorPalette palette,
    String label,
    String value,
  ) {
    return Padding(
      padding: const EdgeInsets.only(top: 6),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Expanded(
            child: Text(
              label,
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 11.5,
                color: palette.textSecondary,
              ),
            ),
          ),
          const SizedBox(width: 8),
          Text(
            value,
            style: TextStyle(
              fontFamily: AppTextStyles.monoFontFamily,
              fontSize: 11.5,
              fontWeight: FontWeight.w600,
              color: palette.textPrimary,
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildKpiStrip(AppColorPalette palette, AthleteProfileInfo profile) {
    final pbDays = profile.daysSincePb;
    final pbColor = (pbDays != null && pbDays > 365)
        ? palette.statusWarning
        : palette.textPrimary;

    final slope = profile.slopeZ12m;
    final trendColor = slope == null
        ? palette.textPrimary
        : (slope > 0.05
            ? palette.statusSuccess
            : (slope < -0.05 ? palette.statusWarning : palette.textPrimary));

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
      decoration: BoxDecoration(
        color: palette.surfaceSecondary,
        borderRadius: AppRadius.small,
        border: Border.all(color: palette.border),
      ),
      child: Row(
        children: [
          Expanded(
            child: _buildKpiCell(
              palette,
              label: 'Son PB',
              value: profile.daysSincePbLabel ?? '-',
              valueColor: pbColor,
            ),
          ),
          Container(width: 1, height: 24, color: palette.border),
          Expanded(
            child: _buildKpiCell(
              palette,
              label: '12 Ay Trend',
              value: profile.trendLabelTr ?? '-',
              valueColor: trendColor,
            ),
          ),
          Container(width: 1, height: 24, color: palette.border),
          Expanded(
            child: _buildKpiCell(
              palette,
              label: 'Yarış Sayısı',
              value: profile.totalRacesCount != null
                  ? '${profile.totalRacesCount} resmi yarış'
                  : '-',
              valueColor: palette.textPrimary,
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildKpiCell(
    AppColorPalette palette, {
    required String label,
    required String value,
    required Color valueColor,
  }) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 4),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.center,
        children: [
          Text(
            label,
            style: TextStyle(
              fontFamily: AppTextStyles.fontFamily,
              fontSize: 10,
              color: palette.textMuted,
            ),
          ),
          const SizedBox(height: 2),
          Text(
            value,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            textAlign: TextAlign.center,
            style: TextStyle(
              fontFamily: AppTextStyles.fontFamily,
              fontSize: 11,
              fontWeight: FontWeight.w700,
              color: valueColor,
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildEnduranceComparisonSection(
    AppColorPalette palette,
    AthleteProfileInfo profile,
  ) {
    final recent = profile.enduranceProfileRecent;
    final career = profile.enduranceProfileCareer;

    Widget buildBarRow(String prefix, EnduranceWindowProfile w) {
      final clamped = w.score.clamp(-1.0, 1.0);
      final signStr = w.score > 0 ? '+' : '';
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  '$prefix: ${w.labelTr} ($signStr${w.score.toStringAsFixed(2)}) · ${w.sprintN}s/${w.enduranceN}d',
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 11,
                    fontWeight: FontWeight.w600,
                    color: palette.textPrimary,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 4),
          SizedBox(
            height: 10,
            child: Stack(
              alignment: Alignment.center,
              children: [
                Container(
                  height: 4,
                  decoration: BoxDecoration(
                    color: palette.border,
                    borderRadius: BorderRadius.circular(2),
                  ),
                ),
                Align(
                  alignment: Alignment.center,
                  child: Container(
                    width: 1,
                    height: 8,
                    color: palette.textMuted.withAlpha(120),
                  ),
                ),
                Align(
                  alignment: Alignment(-clamped, 0),
                  child: Container(
                    width: 9,
                    height: 9,
                    decoration: BoxDecoration(
                      color: palette.primary,
                      shape: BoxShape.circle,
                      border: Border.all(color: palette.surface, width: 1.5),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ],
      );
    }

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
      decoration: BoxDecoration(
        color: palette.surfaceSecondary,
        borderRadius: AppRadius.small,
        border: Border.all(color: palette.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(
                'Sprinter',
                style: TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 10,
                  color: palette.textMuted,
                ),
              ),
              Text(
                'Dayanıklılık',
                style: TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 10,
                  color: palette.textMuted,
                ),
              ),
            ],
          ),
          const SizedBox(height: 4),
          if (recent != null)
            buildBarRow('Son 12 Ay', recent)
          else
            Text(
              'Son 12 ayda yeterli yarış verisi yok',
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 11,
                color: palette.textMuted,
              ),
            ),
          if (career != null) ...[
            const SizedBox(height: 6),
            buildBarRow('Tüm Kariyer', career),
          ],
          if (profile.enduranceShiftNoteTr != null) ...[
            const SizedBox(height: 6),
            Text(
              profile.enduranceShiftNoteTr!,
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 10.5,
                color: palette.textSecondary,
              ),
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildEnduranceGauge(
    AppColorPalette palette,
    double score,
    String label,
  ) {
    final clamped = score.clamp(-1.0, 1.0);
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
      decoration: BoxDecoration(
        color: palette.surfaceSecondary,
        borderRadius: AppRadius.small,
        border: Border.all(color: palette.border),
      ),
      child: Column(
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(
                'Sprinter',
                style: TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 10.5,
                  color: palette.textMuted,
                ),
              ),
              Text(
                label,
                style: TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 11,
                  fontWeight: FontWeight.w700,
                  color: palette.textPrimary,
                ),
              ),
              Text(
                'Dayanıklılık',
                style: TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 10.5,
                  color: palette.textMuted,
                ),
              ),
            ],
          ),
          const SizedBox(height: 6),
          SizedBox(
            height: 12,
            child: Stack(
              alignment: Alignment.center,
              children: [
                Container(
                  height: 4,
                  decoration: BoxDecoration(
                    color: palette.border,
                    borderRadius: BorderRadius.circular(2),
                  ),
                ),
                Align(
                  alignment: Alignment.center,
                  child: Container(
                    width: 1,
                    height: 10,
                    color: palette.textMuted.withAlpha(120),
                  ),
                ),
                Align(
                  alignment: Alignment(-clamped, 0),
                  child: Container(
                    width: 10,
                    height: 10,
                    decoration: BoxDecoration(
                      color: palette.primary,
                      shape: BoxShape.circle,
                      border: Border.all(color: palette.surface, width: 1.5),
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

  Widget _buildGoalRow(AppColorPalette palette, GoalStep step) {
    final isReached = step.reached;
    final isNext = step.isNextTarget;

    String? subLabel;
    if (step.step == 'milli_takim' && step.source == 'official_katilim') {
      subLabel = step.barajEvent ?? '14-17 Nisan 2027 Seçmesi';
    } else if (step.source == 'top3_proxy') {
      subLabel = 'İlk 3 Sporcu Ort.';
    }

    final rowBg = isNext
        ? palette.primary.withAlpha(16)
        : (isReached ? palette.statusSuccessBg.withAlpha(90) : Colors.transparent);
    final rowBorder = isNext ? palette.primary.withAlpha(90) : palette.border;

    final gapText = isReached
        ? 'Geçildi'
        : '-${step.gapSeconds.abs().toStringAsFixed(2)} sn';

    return Container(
      margin: const EdgeInsets.only(bottom: 6),
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
      decoration: BoxDecoration(
        color: rowBg,
        borderRadius: AppRadius.small,
        border: Border.all(color: rowBorder),
      ),
      child: Row(
        children: [
          Icon(
            isReached
                ? Icons.check_circle_rounded
                : (isNext ? Icons.flag_rounded : Icons.radio_button_unchecked),
            size: 16,
            color: isReached
                ? palette.statusSuccess
                : (isNext ? palette.primary : palette.textMuted),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  step.displayLabel,
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 12.5,
                    fontWeight: isNext ? FontWeight.w700 : FontWeight.w600,
                    color: palette.textPrimary,
                  ),
                ),
                if (subLabel != null)
                  Text(
                    subLabel,
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 10.5,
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
                formatSwimSeconds(step.targetSeconds),
                style: TextStyle(
                  fontFamily: AppTextStyles.monoFontFamily,
                  fontSize: 12.5,
                  fontWeight: FontWeight.w700,
                  color: palette.textPrimary,
                ),
              ),
              Text(
                gapText,
                style: TextStyle(
                  fontFamily: AppTextStyles.monoFontFamily,
                  fontSize: 11,
                  fontWeight: FontWeight.w600,
                  color: isReached ? palette.statusSuccess : palette.textSecondary,
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}
