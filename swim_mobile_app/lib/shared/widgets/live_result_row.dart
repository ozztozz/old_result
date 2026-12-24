import 'package:flutter/material.dart';

import '../../core/services/favorite_athletes_service.dart';
import '../../core/services/selected_athlete_service.dart';
import '../../core/services/selected_club_service.dart';
import '../../core/theme/tokens/tokens.dart';
import '../../core/utils/baraj_matcher.dart';
import '../../core/utils/string_utils.dart';
import '../../core/utils/swim_time_formatter.dart';
import '../../data/models/race_result.dart';
import 'status_badge.dart';

/// Canlı yarış sonuçları ve kulüp takip ekranlarında ortak kullanılan
/// sonuç/beklenen yarış satırı bileşeni.
class LiveResultRow extends StatefulWidget {
  final RaceResult result;
  final int? rankIndex;
  final int? ageRankIndex;
  final bool showDivider;
  final bool isPinnedClubRow;
  final bool highlightMyTeam;
  final int? eventDistance;
  final String? titleOverride;
  final String? subtitleOverride;
  final String? leadingBadgeText;
  final VoidCallback? onTap;
  final Future<Map<String, String>?> Function()? onLoadSplits;
  final BarajMatchResult? barajMatch;

  const LiveResultRow({
    super.key,
    required this.result,
    this.rankIndex,
    this.ageRankIndex,
    this.showDivider = false,
    this.isPinnedClubRow = false,
    this.highlightMyTeam = true,
    this.eventDistance,
    this.titleOverride,
    this.subtitleOverride,
    this.leadingBadgeText,
    this.onTap,
    this.onLoadSplits,
    this.barajMatch,
  });

  /// Verilen sonucun geçerli bir yarış derecesi içerip içermediğini döndürür.
  static bool hasValidRaceTime(RaceResult r) {
    if ((r.timeCs ?? 0) > 0) return true;
    final trimmed = r.time?.trim() ?? '';
    if (trimmed.isEmpty ||
        trimmed == '-' ||
        trimmed == '0' ||
        trimmed == '00:00.00') {
      return false;
    }
    final upper = trimmed.toUpperCase();
    return upper != 'DNS' &&
        upper != 'DNF' &&
        upper != 'DQ' &&
        upper != 'DSQ' &&
        upper != 'WAITING' &&
        upper != 'BEKLENİYOR' &&
        upper != 'BEKLENIYOR';
  }

  /// Zaman metnini (`mm:ss.cc` veya `ss.cc`) saliseye çevirir.
  static int? parseTimeToCs(String? s) {
    if (s == null) return null;
    final clean = s.trim();
    if (clean.isEmpty || clean == '-' || clean == '0' || clean == '00:00.00') {
      return null;
    }
    try {
      final parts = clean.split(':');
      if (parts.length == 2) {
        final m = int.parse(parts[0]);
        final secParts = parts[1].split('.');
        final sec = int.parse(secParts[0]);
        final cs = secParts.length > 1
            ? int.parse(secParts[1].padRight(2, '0').substring(0, 2))
            : 0;
        return (m * 60 + sec) * 100 + cs;
      } else if (parts.length == 1) {
        final secParts = parts[0].split('.');
        final sec = int.parse(secParts[0]);
        final cs = secParts.length > 1
            ? int.parse(secParts[1].padRight(2, '0').substring(0, 2))
            : 0;
        return sec * 100 + cs;
      }
    } catch (_) {
      return null;
    }
    return null;
  }

  @override
  State<LiveResultRow> createState() => _LiveResultRowState();
}

class _LiveResultRowState extends State<LiveResultRow> {
  bool _isExpanded = false;
  bool _isLoadingSplits = false;
  bool _didAttemptLoadSplits = false;
  Map<String, String>? _loadedSplits;

  Future<void> _handleToggleExpand() async {
    if (_isLoadingSplits) return;
    final hasExisting =
        (widget.result.splitTimes?.isNotEmpty ?? false) ||
        (_loadedSplits?.isNotEmpty ?? false);
    if (hasExisting) {
      setState(() => _isExpanded = !_isExpanded);
      return;
    }
    if (widget.onLoadSplits == null || _didAttemptLoadSplits) return;
    setState(() => _isLoadingSplits = true);
    try {
      final fetched = await widget.onLoadSplits!();
      if (!mounted) return;
      setState(() {
        _loadedSplits = fetched;
        _didAttemptLoadSplits = true;
        _isLoadingSplits = false;
        if (fetched != null && fetched.isNotEmpty) {
          _isExpanded = true;
        }
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _didAttemptLoadSplits = true;
        _isLoadingSplits = false;
      });
    }
  }

  String? _getDisplaySeedTime(RaceResult result) {
    if (result.seedTime != null &&
        result.seedTime!.isNotEmpty &&
        result.seedTime != '0' &&
        result.seedTime != '00:00.00' &&
        result.seedTime != '-') {
      var s = result.seedTime!.trim();
      if (s.startsWith('00:')) s = s.substring(3);
      return s;
    }
    if (result.seedTimeCs != null && result.seedTimeCs! > 0) {
      return SwimTimeFormatter.formatCs(result.seedTimeCs);
    }
    return null;
  }

  String? _getDisplayPbTime(RaceResult result) {
    if (result.pbTime != null &&
        result.pbTime!.isNotEmpty &&
        result.pbTime != '0' &&
        result.pbTime != '00:00.00' &&
        result.pbTime != '-') {
      var s = result.pbTime!.trim();
      if (s.startsWith('00:')) s = s.substring(3);
      return s;
    }
    if (result.pbTimeCs != null && result.pbTimeCs! > 0) {
      return SwimTimeFormatter.formatCs(result.pbTimeCs);
    }
    return null;
  }

  int? _parseTimeToCs(String? s) => LiveResultRow.parseTimeToCs(s);

  List<({String label, String lapTime, String? cumulativeTime})>
      _buildSplitLegs(
    RaceResult result, {
    required bool isCompleted,
    required int? finishCs,
    required String formattedTime,
  }) {
    final splits =
        (result.splitTimes != null && result.splitTimes!.isNotEmpty)
            ? result.splitTimes
            : _loadedSplits;
    if (splits == null || splits.isEmpty) return const [];

    int parseDist(String key) =>
        int.tryParse(key.replaceAll(RegExp(r'[^\d]'), '')) ?? 0;

    final checkpoints = <({int dist, int cs, String? rawVal, String label})>[];
    for (final entry in splits.entries) {
      final dist = parseDist(entry.key);
      final rawVal = entry.value.trim();
      final cs = _parseTimeToCs(rawVal);
      if (dist > 0 && cs != null && cs > 0) {
        checkpoints.add((dist: dist, cs: cs, rawVal: rawVal, label: entry.key));
      }
    }

    if (checkpoints.isEmpty) {
      return splits.entries
          .map(
            (e) => (
              label: e.key,
              lapTime: e.value.trim(),
              cumulativeTime: null,
            ),
          )
          .toList();
    }

    checkpoints.sort((a, b) => a.dist.compareTo(b.dist));

    final totalDistance = result.distance ?? widget.eventDistance ?? 0;
    if (isCompleted &&
        finishCs != null &&
        finishCs > 0 &&
        totalDistance > checkpoints.last.dist &&
        finishCs > checkpoints.last.cs) {
      checkpoints.add((
        dist: totalDistance,
        cs: finishCs,
        rawVal: formattedTime,
        label: '${totalDistance}m',
      ));
    }

    final legs = <({String label, String lapTime, String? cumulativeTime})>[];
    int prevDist = 0;
    int prevCs = 0;

    for (final cp in checkpoints) {
      if (cp.dist <= prevDist || cp.cs <= prevCs) continue;
      final gap = cp.dist - prevDist;
      final deltaCs = cp.cs - prevCs;

      if (gap > 50 && gap % 50 == 0) {
        final steps = gap ~/ 50;
        var runningPrevCs = prevCs;
        for (int s = 1; s <= steps; s++) {
          final stepDist = prevDist + s * 50;
          final isMeasuredEnd = s == steps;
          final stepCumulCs = isMeasuredEnd
              ? cp.cs
              : prevCs + (deltaCs * s / steps).round();
          final stepLapCs = stepCumulCs - runningPrevCs;
          final isFirstEver = legs.isEmpty;

          legs.add((
            label: isMeasuredEnd ? cp.label : '~${stepDist}m',
            lapTime: SwimTimeFormatter.formatCs(stepLapCs),
            cumulativeTime: isFirstEver
                ? null
                : (isMeasuredEnd
                    ? (cp.rawVal ?? SwimTimeFormatter.formatCs(stepCumulCs))
                    : SwimTimeFormatter.formatCs(stepCumulCs)),
          ));
          runningPrevCs = stepCumulCs;
        }
      } else {
        final isFirstEver = legs.isEmpty;
        legs.add((
          label: cp.label,
          lapTime: SwimTimeFormatter.formatCs(deltaCs),
          cumulativeTime: isFirstEver
              ? null
              : (cp.rawVal ?? SwimTimeFormatter.formatCs(cp.cs)),
        ));
      }

      prevDist = cp.dist;
      prevCs = cp.cs;
    }

    return legs;
  }

  void _showQualifyingInfoSheet(
    BuildContext context,
    AppColorPalette palette,
    QualifyingStandard standard,
    String athleteTitle,
    String formattedTime,
  ) {
    final details = standard.details;
    showModalBottomSheet<void>(
      context: context,
      backgroundColor: palette.surface,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
      ),
      builder: (ctx) {
        return SafeArea(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(
              AppSpacing.md,
              AppSpacing.md,
              AppSpacing.md,
              AppSpacing.lg,
            ),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Row(
                  children: [
                    Container(
                      padding: const EdgeInsets.all(8),
                      decoration: BoxDecoration(
                        color: palette.statusSuccess.withValues(alpha: 0.14),
                        borderRadius: BorderRadius.circular(10),
                      ),
                      child: Icon(
                        Icons.verified_rounded,
                        size: 20,
                        color: palette.statusSuccess,
                      ),
                    ),
                    AppSpacing.h12,
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'Geçilen Katılım Barajları',
                            style: TextStyle(
                              fontFamily: AppTextStyles.displayFontFamily,
                              fontSize: 16,
                              fontWeight: FontWeight.w700,
                              color: palette.textPrimary,
                            ),
                          ),
                          Text(
                            '$athleteTitle • $formattedTime',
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
                    ),
                    IconButton(
                      onPressed: () => Navigator.of(ctx).pop(),
                      icon: Icon(
                        Icons.close_rounded,
                        color: palette.textSecondary,
                      ),
                    ),
                  ],
                ),
                AppSpacing.v12,
                if (details.isEmpty)
                  Container(
                    padding: const EdgeInsets.all(AppSpacing.md),
                    decoration: BoxDecoration(
                      color: palette.surfaceSecondary,
                      borderRadius: AppRadius.cardRadius,
                      border: Border.all(
                        color: palette.border.withValues(alpha: 0.6),
                      ),
                    ),
                    child: Text(
                      StringUtils.toTitleCase(standard.badge),
                      style: TextStyle(
                        fontFamily: AppTextStyles.fontFamily,
                        fontSize: 13.5,
                        fontWeight: FontWeight.w600,
                        color: palette.textPrimary,
                      ),
                    ),
                  )
                else
                  ConstrainedBox(
                    constraints: const BoxConstraints(maxHeight: 340),
                    child: ListView.separated(
                      shrinkWrap: true,
                      itemCount: details.length,
                      separatorBuilder: (_, __) => const SizedBox(height: 8),
                      itemBuilder: (_, idx) {
                        final item = details[idx];
                        final metaParts = <String>[];
                        if ((item.date ?? '').isNotEmpty) {
                          metaParts.add(item.date!);
                        }
                        if ((item.pool ?? '').isNotEmpty) {
                          metaParts.add(item.pool!);
                        }
                        if ((item.ageLabel ?? '').isNotEmpty) {
                          metaParts.add(item.ageLabel!);
                        }
                        return Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: AppSpacing.md,
                            vertical: AppSpacing.s12,
                          ),
                          decoration: BoxDecoration(
                            color: palette.surfaceSecondary,
                            borderRadius: AppRadius.cardRadius,
                            border: Border.all(
                              color: palette.border.withValues(alpha: 0.6),
                            ),
                          ),
                          child: Row(
                            children: [
                              Expanded(
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(
                                      StringUtils.toTitleCase(item.meetName),
                                      style: TextStyle(
                                        fontFamily: AppTextStyles.fontFamily,
                                        fontSize: 13,
                                        fontWeight: FontWeight.w600,
                                        color: palette.textPrimary,
                                      ),
                                    ),
                                    if (metaParts.isNotEmpty) ...[
                                      const SizedBox(height: 3),
                                      Text(
                                        metaParts.join(' • '),
                                        style: TextStyle(
                                          fontFamily: AppTextStyles.fontFamily,
                                          fontSize: 11.5,
                                          color: palette.textSecondary,
                                        ),
                                      ),
                                    ],
                                  ],
                                ),
                              ),
                              if ((item.standardTime ?? '').isNotEmpty) ...[
                                AppSpacing.hSm,
                                Container(
                                  padding: const EdgeInsets.symmetric(
                                    horizontal: 8,
                                    vertical: 4,
                                  ),
                                  decoration: BoxDecoration(
                                    color: palette.statusSuccess
                                        .withValues(alpha: 0.12),
                                    borderRadius: BorderRadius.circular(8),
                                  ),
                                  child: Text(
                                    item.standardTime!,
                                    style: TextStyle(
                                      fontFamily:
                                          AppTextStyles.displayFontFamily,
                                      fontSize: 12,
                                      fontWeight: FontWeight.w700,
                                      color: palette.statusSuccess,
                                      fontFeatures: const [
                                        FontFeature.tabularFigures(),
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
                  ),
              ],
            ),
          ),
        );
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;
    final result = widget.result;

    final rawStatus = result.resultStatus.trim().toUpperCase();
    final isWaiting = rawStatus == 'WAITING';
    final isDns = rawStatus == 'DNS';
    final isDnf = rawStatus == 'DNF';
    final isDsq = rawStatus == 'DQ' ||
        rawStatus == 'DSQ' ||
        result.rank.toUpperCase().startsWith('DQ') ||
        result.rank.toUpperCase().startsWith('DSQ');
    final isNonFinish = isDns || isDnf || isDsq;
    final isSwimming = rawStatus == 'SWIMMING' || rawStatus == 'HAVUZDA';

    final hasValidTime = LiveResultRow.hasValidRaceTime(result);
    final isCompleted = !isWaiting && !isNonFinish && !isSwimming && hasValidTime;

    final rawRank = result.rank.replaceAll('.', '').trim();
    final parsedRank = int.tryParse(rawRank);
    final effectiveRank = (parsedRank != null && parsedRank > 0)
        ? parsedRank
        : (widget.rankIndex != null && widget.rankIndex! > 0
            ? widget.rankIndex
            : null);

    final isPodium = isCompleted && effectiveRank != null && effectiveRank <= 3;

    final heatMatch = RegExp(r'\d+').firstMatch(result.heat);
    final cleanHeat = heatMatch?.group(0) ?? '';
    final heatStr = cleanHeat.isNotEmpty
        ? cleanHeat
        : (result.heat.isNotEmpty ? result.heat : '-');
    final laneStr =
        result.lane != null && result.lane! > 0 ? '${result.lane}' : '-';

    final String rankOrLaneText = isCompleted && effectiveRank != null
        ? '$effectiveRank.'
        : '$heatStr/$laneStr';

    final athleteService = SelectedAthleteService.instance;
    final bool isMyAthlete = widget.highlightMyTeam &&
        athleteService.hasSelectedAthlete &&
        ((athleteService.athleteId != null &&
                result.athleteId > 0 &&
                result.athleteId == athleteService.athleteId) ||
            (athleteService.athleteName != null &&
                athleteService.athleteName!.trim().isNotEmpty &&
                result.athleteName.trim().toLowerCase() ==
                    athleteService.athleteName!.trim().toLowerCase()));
    final bool isFavoriteAthlete = widget.highlightMyTeam &&
        result.athleteId > 0 &&
        FavoriteAthletesService.instance.isFavorite(result.athleteId);
    final bool isMyTeam = (widget.highlightMyTeam &&
            SelectedClubService.instance.matches(
              result.clubName,
              result.clubId,
            )) ||
        isMyAthlete ||
        isFavoriteAthlete;

    final primaryTitle = widget.titleOverride ??
        StringUtils.formatAthleteName(result.athleteName);
    final clubName = result.clubName.trim().isNotEmpty
        ? StringUtils.toTitleCase(result.clubName)
        : 'Ferdi Sporcu';

    final String? subtitleText;
    if (widget.subtitleOverride != null) {
      subtitleText =
          widget.subtitleOverride!.trim().isNotEmpty ? widget.subtitleOverride : null;
    } else if (widget.isPinnedClubRow) {
      final hasHeat = cleanHeat.isNotEmpty || result.heat.trim().isNotEmpty;
      final heatDisplay = cleanHeat.isNotEmpty ? cleanHeat : result.heat.trim();
      final hasLane = result.lane != null && result.lane! > 0;
      final estTime = (result.estimatedTime ?? '').trim();
      final baseParts = <String>[
        if (hasHeat) 'Seri $heatDisplay',
        if (hasLane) 'Kulvar ${result.lane}',
        if (estTime.isNotEmpty) estTime,
      ];
      subtitleText = baseParts.isNotEmpty ? baseParts.join(' • ') : null;
    } else {
      subtitleText = clubName;
    }

    final Color? podiumBadgeColor;
    if (isCompleted && effectiveRank == 1) {
      podiumBadgeColor = palette.statusWarning;
    } else if (isCompleted && effectiveRank == 2) {
      podiumBadgeColor = palette.textSecondary;
    } else if (isCompleted && effectiveRank == 3) {
      podiumBadgeColor = palette.accent;
    } else {
      podiumBadgeColor = null;
    }

    final chipFill = podiumBadgeColor != null
        ? podiumBadgeColor.withValues(alpha: 0.15)
        : palette.surfaceSecondary;
    final chipBorder = podiumBadgeColor != null
        ? podiumBadgeColor.withValues(alpha: 0.28)
        : palette.border.withValues(alpha: 0.6);

    final String formattedTime;
    if (result.timeCs != null && result.timeCs! > 0) {
      formattedTime = SwimTimeFormatter.formatCs(result.timeCs);
    } else if (result.time != null && result.time!.trim().isNotEmpty) {
      var t = result.time!.trim();
      if (t.startsWith('00:')) t = t.substring(3);
      formattedTime = t;
    } else {
      formattedTime = '-';
    }

    final seedDisplay = _getDisplaySeedTime(result);
    final pbDisplay = _getDisplayPbTime(result);
    final finishCs = result.timeCs ?? _parseTimeToCs(result.time);
    final seedCs = (result.seedTimeCs != null && result.seedTimeCs! > 0)
        ? result.seedTimeCs
        : _parseTimeToCs(result.seedTime);
    final pbCs = (result.pbTimeCs != null && result.pbTimeCs! > 0)
        ? result.pbTimeCs
        : _parseTimeToCs(result.pbTime);
    final isNewOrTiedPb = isCompleted &&
        finishCs != null &&
        pbCs != null &&
        finishCs > 0 &&
        pbCs > 0 &&
        finishCs <= pbCs;
    final isSeedSameAsPb =
        (seedCs != null && pbCs != null && seedCs > 0 && pbCs > 0 && seedCs == pbCs) ||
        (seedDisplay != null && pbDisplay != null && seedDisplay == pbDisplay);
    final isFasterThanSeed = isCompleted &&
        finishCs != null &&
        seedCs != null &&
        finishCs > 0 &&
        seedCs > 0 &&
        finishCs < seedCs;
    final isSlowerThanSeed = isCompleted &&
        finishCs != null &&
        seedCs != null &&
        finishCs > 0 &&
        seedCs > 0 &&
        finishCs > seedCs;

    Widget buildPbBadge() {
      return Container(
        padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 1),
        decoration: BoxDecoration(
          color: palette.statusSuccess.withValues(alpha: 0.14),
          borderRadius: BorderRadius.circular(4),
        ),
        child: Text(
          '★ PB',
          maxLines: 1,
          softWrap: false,
          style: TextStyle(
            fontFamily: AppTextStyles.fontFamily,
            fontSize: 10,
            fontWeight: FontWeight.w700,
            color: palette.statusSuccess,
          ),
        ),
      );
    }

    Widget? buildMetaTimeRow({required bool compare}) {
      final hasSeed = seedDisplay != null && seedDisplay.isNotEmpty;
      final hasInlinePb = pbDisplay != null &&
          pbDisplay.isNotEmpty &&
          !isSeedSameAsPb &&
          !(compare && isNewOrTiedPb);
      if (!hasSeed && !hasInlinePb) return null;

      final faster = compare && isFasterThanSeed;
      final slower = compare && isSlowerThanSeed;
      return Row(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.center,
        children: [
          if (hasSeed) ...[
            if (faster)
              Icon(
                Icons.arrow_drop_up_outlined,
                size: 16,
                color: palette.successText,
              )
            else if (slower)
              Icon(
                Icons.arrow_drop_down_outlined,
                size: 16,
                color: palette.statusDanger,
              ),
            Text(
              seedDisplay,
              maxLines: 1,
              softWrap: false,
              textAlign: TextAlign.right,
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 11.5,
                fontWeight: (faster || slower) ? FontWeight.w600 : FontWeight.w400,
                color: faster
                    ? palette.successText
                    : (slower ? palette.statusDanger : palette.textSecondary),
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
            ),
          ],
          if (hasSeed && hasInlinePb)
            Text(
              ' · ',
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 11,
                color: palette.textMuted,
              ),
            ),
          if (hasInlinePb)
            Text(
              'PB $pbDisplay',
              maxLines: 1,
              softWrap: false,
              textAlign: TextAlign.right,
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 11,
                fontWeight: FontWeight.w500,
                color: palette.textMuted,
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
            ),
        ],
      );
    }

    Widget trailingWidget;
    if (isDns) {
      trailingWidget = const StatusBadge.neutral(label: 'Başlamadı');
    } else if (isDnf) {
      trailingWidget = const StatusBadge.neutral(label: 'Tamamlamadı');
    } else if (isDsq) {
      trailingWidget = StatusBadge(
        label: 'Diskalifiye',
        variant: StatusBadgeVariant.error,
        leading: Padding(
          padding: const EdgeInsets.only(right: AppSpacing.xs),
          child: Icon(
            Icons.cancel_outlined,
            size: 13,
            color: palette.statusDanger,
          ),
        ),
      );
    } else if (isSwimming) {
      final metaRow = buildMetaTimeRow(compare: false);
      trailingWidget = Column(
        crossAxisAlignment: CrossAxisAlignment.end,
        mainAxisSize: MainAxisSize.min,
        children: [
          const StatusBadge.live(label: 'Havuzda'),
          if (metaRow != null) ...[
            const SizedBox(height: 2),
            metaRow,
          ],
        ],
      );
    } else if (!isCompleted) {
      if (seedDisplay != null && seedDisplay.isNotEmpty) {
        final hasPb =
            pbDisplay != null && pbDisplay.isNotEmpty && !isSeedSameAsPb;
        trailingWidget = Column(
          crossAxisAlignment: CrossAxisAlignment.end,
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              seedDisplay,
              maxLines: 1,
              softWrap: false,
              textAlign: TextAlign.right,
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 14,
                fontWeight: FontWeight.w600,
                color: palette.textSecondary,
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
            ),
            const SizedBox(height: 2),
            Text(
              hasPb ? 'Giriş · PB $pbDisplay' : 'Giriş derecesi',
              maxLines: 1,
              softWrap: false,
              textAlign: TextAlign.right,
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 11,
                fontWeight: FontWeight.w400,
                color: palette.textSecondary,
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
            ),
          ],
        );
      } else if (pbDisplay != null && pbDisplay.isNotEmpty) {
        trailingWidget = Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              'PB $pbDisplay',
              maxLines: 1,
              softWrap: false,
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 11,
                fontWeight: FontWeight.w500,
                color: palette.textMuted,
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
            ),
            const SizedBox(width: 6),
            const StatusBadge.neutral(label: 'Bekleniyor'),
          ],
        );
      } else {
        trailingWidget = const StatusBadge.neutral(label: 'Bekleniyor');
      }
    } else {
      final metaRow = buildMetaTimeRow(compare: true);
      trailingWidget = Column(
        crossAxisAlignment: CrossAxisAlignment.end,
        mainAxisSize: MainAxisSize.min,
        children: [
          Row(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              if (isNewOrTiedPb) ...[
                buildPbBadge(),
                const SizedBox(width: 5),
              ],
              Text(
                formattedTime,
                maxLines: 1,
                softWrap: false,
                textAlign: TextAlign.right,
                style: TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 14.5,
                  fontWeight: FontWeight.w700,
                  color: palette.textPrimary,
                  fontFeatures: const [FontFeature.tabularFigures()],
                ),
              ),
            ],
          ),
          if (metaRow != null) ...[
            const SizedBox(height: 2),
            metaRow,
          ],
          if (widget.barajMatch != null) ...[
            const SizedBox(height: 3),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 1.5),
              decoration: BoxDecoration(
                color: (widget.barajMatch!.passed
                        ? palette.statusSuccess
                        : palette.statusDanger)
                    .withValues(alpha: 0.14),
                borderRadius: BorderRadius.circular(5),
              ),
              child: Text(
                widget.barajMatch!.passed
                    ? '✓ Baraj ${widget.barajMatch!.formattedSure}'
                    : 'Baraj ${widget.barajMatch!.formattedSure} (${SwimTimeFormatter.formatDeltaCs(widget.barajMatch!.deltaCs)})',
                maxLines: 1,
                softWrap: false,
                style: TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 10,
                  fontWeight: FontWeight.w700,
                  color: widget.barajMatch!.passed
                      ? palette.statusSuccess
                      : palette.statusDanger,
                  fontFeatures: const [FontFeature.tabularFigures()],
                ),
              ),
            ),
          ],
        ],
      );
    }

    final splits = _buildSplitLegs(
      result,
      isCompleted: isCompleted,
      finishCs: finishCs,
      formattedTime: formattedTime,
    );
    final totalDist = result.distance ?? widget.eventDistance ?? 0;
    final canLazyLoadSplits = isCompleted &&
        totalDist >= 100 &&
        widget.onLoadSplits != null &&
        !_didAttemptLoadSplits;
    final showExpandButton = splits.isNotEmpty || canLazyLoadSplits;
    final isExpanded = splits.isNotEmpty && _isExpanded;

    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        Material(
          color: isMyTeam
              ? palette.accent.withValues(alpha: palette.isDark ? 0.14 : 0.12)
              : Colors.transparent,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              InkWell(
                onTap: widget.onTap,
                child: ConstrainedBox(
                  constraints: const BoxConstraints(minHeight: 48),
                  child: LayoutBuilder(
                    builder: (context, constraints) {
                      final maxWidth = constraints.maxWidth;
                      final isCompact = maxWidth < 380;
                      final trailingWidth = maxWidth < 360 ? 94.0 : 108.0;
                      return Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: AppSpacing.s12,
                          vertical: AppSpacing.s12,
                        ),
                        child: Row(
                      crossAxisAlignment: CrossAxisAlignment.center,
                      children: [
                        Container(
                          constraints: BoxConstraints(minWidth: isCompact ? 34 : 38),
                          padding: EdgeInsets.symmetric(
                            horizontal: isCompact ? 6 : AppSpacing.sm,
                            vertical: AppSpacing.xs,
                          ),
                          decoration: BoxDecoration(
                            color: chipFill,
                            borderRadius: AppRadius.smallRadius,
                            border: Border.all(color: chipBorder, width: 1),
                          ),
                          alignment: Alignment.center,
                          child: Text(
                            rankOrLaneText,
                            maxLines: 1,
                            softWrap: false,
                            style: TextStyle(
                              fontFamily: AppTextStyles.fontFamily,
                              fontSize: 12,
                              fontWeight:
                                  isPodium ? FontWeight.w700 : FontWeight.w600,
                              color: podiumBadgeColor ?? palette.textSecondary,
                              fontFeatures: const [
                                FontFeature.tabularFigures(),
                              ],
                            ),
                          ),
                        ),
                        if (isCompleted &&
                            widget.ageRankIndex != null &&
                            widget.ageRankIndex! > 0) ...[
                          const SizedBox(width: 4),
                          Container(
                            padding: EdgeInsets.symmetric(
                              horizontal: isCompact ? 5 : 6,
                              vertical: AppSpacing.xs,
                            ),
                            decoration: BoxDecoration(
                              color: palette.accent.withValues(alpha: 0.14),
                              borderRadius: AppRadius.smallRadius,
                              border: Border.all(
                                color: palette.accent.withValues(alpha: 0.35),
                                width: 1,
                              ),
                            ),
                            alignment: Alignment.center,
                            child: Text(
                              '${widget.ageRankIndex}.',
                              maxLines: 1,
                              softWrap: false,
                              style: TextStyle(
                                fontFamily: AppTextStyles.fontFamily,
                                fontSize: 11,
                                fontWeight: FontWeight.w700,
                                color: palette.accent,
                                fontFeatures: const [
                                  FontFeature.tabularFigures(),
                                ],
                              ),
                            ),
                          ),
                        ],
                        AppSpacing.hSm,
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Row(
                                children: [
                                  if (isMyTeam) ...[
                                    Padding(
                                      padding: const EdgeInsets.only(
                                        right: AppSpacing.xs,
                                      ),
                                      child: Icon(
                                        Icons.star_rounded,
                                        size: 14,
                                        color: palette.accent,
                                      ),
                                    ),
                                  ],
                                  if (widget.leadingBadgeText != null &&
                                      widget.leadingBadgeText!
                                          .trim()
                                          .isNotEmpty) ...[
                                    Container(
                                      padding: const EdgeInsets.symmetric(
                                        horizontal: 6,
                                        vertical: 2,
                                      ),
                                      decoration: BoxDecoration(
                                        color: palette.surfaceContrast,
                                        borderRadius: BorderRadius.circular(5),
                                      ),
                                      child: Text(
                                        widget.leadingBadgeText!.trim(),
                                        style: TextStyle(
                                          fontFamily: AppTextStyles.fontFamily,
                                          fontSize: 10,
                                          fontWeight: FontWeight.w700,
                                          color: palette.textOnContrast,
                                        ),
                                      ),
                                    ),
                                    const SizedBox(width: 6),
                                  ],
                                  Expanded(
                                    child: widget.titleOverride != null
                                        ? FittedBox(
                                            fit: BoxFit.scaleDown,
                                            alignment: Alignment.centerLeft,
                                            child: Text(
                                              primaryTitle,
                                              style: TextStyle(
                                                fontFamily:
                                                    AppTextStyles.fontFamily,
                                                fontSize: isCompact ? 13.5 : 14.5,
                                                fontWeight: FontWeight.w600,
                                                height: 1.2,
                                                color: palette.textPrimary,
                                              ),
                                              maxLines: 1,
                                            ),
                                          )
                                        : Text(
                                            primaryTitle,
                                            style: TextStyle(
                                              fontFamily:
                                                  AppTextStyles.fontFamily,
                                              fontSize: isCompact ? 13.5 : 14.5,
                                              fontWeight: FontWeight.w600,
                                              height: 1.2,
                                              color: palette.textPrimary,
                                            ),
                                            maxLines: 2,
                                            overflow: TextOverflow.ellipsis,
                                          ),
                                  ),
                                ],
                              ),
                              if (subtitleText != null) ...[
                                const SizedBox(height: 2),
                                widget.subtitleOverride != null
                                    ? FittedBox(
                                        fit: BoxFit.scaleDown,
                                        alignment: Alignment.centerLeft,
                                        child: Text(
                                          subtitleText,
                                          style: TextStyle(
                                            fontFamily:
                                                AppTextStyles.fontFamily,
                                            fontSize: isCompact ? 11 : 12,
                                            color: palette.textSecondary,
                                            fontFeatures: const [
                                              FontFeature.tabularFigures(),
                                            ],
                                          ),
                                          maxLines: 1,
                                        ),
                                      )
                                    : Text(
                                        subtitleText,
                                        style: TextStyle(
                                          fontFamily: AppTextStyles.fontFamily,
                                          fontSize: isCompact ? 11 : 12,
                                          color: palette.textSecondary,
                                          fontFeatures: const [
                                            FontFeature.tabularFigures(),
                                          ],
                                        ),
                                        maxLines: 1,
                                        overflow: TextOverflow.ellipsis,
                                      ),
                              ],
                              if ((widget.barajMatch != null &&
                                      isCompleted &&
                                      result.qualifyingStandard != null &&
                                      result.qualifyingStandard!.passed &&
                                      result.qualifyingStandard!.badge
                                          .trim()
                                          .isNotEmpty) ||
                                  (!isDsq &&
                                      RegExp(r'^[ABC] Final$').hasMatch(
                                        (result.warningNote ?? '').trim(),
                                      ))) ...[
                                const SizedBox(height: 4),
                                Wrap(
                                  spacing: 6,
                                  runSpacing: 4,
                                  crossAxisAlignment: WrapCrossAlignment.center,
                                  children: [
                                    if (widget.barajMatch != null &&
                                        isCompleted &&
                                        result.qualifyingStandard != null &&
                                        result.qualifyingStandard!.passed &&
                                        result.qualifyingStandard!.badge
                                            .trim()
                                            .isNotEmpty)
                                      Builder(
                                        builder: (ctx) {
                                          final qs = result.qualifyingStandard!;
                                          final badgeTitle =
                                              StringUtils.toTitleCase(
                                            qs.badge.trim(),
                                          );
                                          final countSuffix =
                                              qs.details.length > 1
                                                  ? ' (${qs.details.length})'
                                                  : '';
                                          return InkWell(
                                            onTap: () =>
                                                _showQualifyingInfoSheet(
                                              ctx,
                                              palette,
                                              qs,
                                              primaryTitle,
                                              formattedTime,
                                            ),
                                            borderRadius:
                                                BorderRadius.circular(5),
                                            child: Container(
                                              padding:
                                                  const EdgeInsets.symmetric(
                                                horizontal: 6,
                                                vertical: 2,
                                              ),
                                              decoration: BoxDecoration(
                                                color: palette.statusSuccess
                                                    .withValues(alpha: 0.12),
                                                borderRadius:
                                                    BorderRadius.circular(5),
                                                border: Border.all(
                                                  color: palette.statusSuccess
                                                      .withValues(alpha: 0.30),
                                                  width: 0.8,
                                                ),
                                              ),
                                              child: Row(
                                                mainAxisSize: MainAxisSize.min,
                                                children: [
                                                  Icon(
                                                    Icons.check_circle_rounded,
                                                    size: 11,
                                                    color:
                                                        palette.statusSuccess,
                                                  ),
                                                  const SizedBox(width: 4),
                                                  Flexible(
                                                    child: Text(
                                                      '$badgeTitle$countSuffix',
                                                      style: TextStyle(
                                                        fontFamily: AppTextStyles
                                                            .fontFamily,
                                                        fontSize: 10.5,
                                                        fontWeight:
                                                            FontWeight.w600,
                                                        color: palette
                                                            .statusSuccess,
                                                      ),
                                                      maxLines: 1,
                                                      overflow:
                                                          TextOverflow.ellipsis,
                                                    ),
                                                  ),
                                                  const SizedBox(width: 4),
                                                  Icon(
                                                    Icons.info_outline_rounded,
                                                    size: 11,
                                                    color:
                                                        palette.statusSuccess,
                                                  ),
                                                ],
                                              ),
                                            ),
                                          );
                                        },
                                      ),
                                    if (!isDsq &&
                                        RegExp(r'^[ABC] Final$').hasMatch(
                                          (result.warningNote ?? '').trim(),
                                        ))
                                      Container(
                                        padding: const EdgeInsets.symmetric(
                                          horizontal: 7,
                                          vertical: 2,
                                        ),
                                        decoration: BoxDecoration(
                                          color: palette.accent
                                              .withValues(alpha: 0.12),
                                          borderRadius:
                                              BorderRadius.circular(6),
                                        ),
                                        child: Text(
                                          result.warningNote!.trim(),
                                          style: TextStyle(
                                            fontFamily:
                                                AppTextStyles.fontFamily,
                                            fontSize: 10.5,
                                            fontWeight: FontWeight.w700,
                                            color: palette.accent,
                                          ),
                                        ),
                                      ),
                                  ],
                                ),
                              ],
                            ],
                          ),
                        ),
                        if (showExpandButton) ...[
                          AppSpacing.hSm,
                          Tooltip(
                            message: 'Ara dereceler',
                            child: InkWell(
                              onTap: _handleToggleExpand,
                              borderRadius: BorderRadius.circular(10),
                              child: AnimatedContainer(
                                duration: const Duration(milliseconds: 160),
                                width: 32,
                                height: 32,
                                decoration: BoxDecoration(
                                  color: isExpanded
                                      ? palette.accent.withValues(alpha: 0.14)
                                      : palette.surfaceSecondary,
                                  borderRadius: BorderRadius.circular(10),
                                  border: Border.all(
                                    color: isExpanded
                                        ? palette.accent.withValues(alpha: 0.35)
                                        : palette.border.withValues(alpha: 0.6),
                                  ),
                                ),
                                child: _isLoadingSplits
                                    ? Center(
                                        child: SizedBox(
                                          width: 14,
                                          height: 14,
                                          child: CircularProgressIndicator(
                                            strokeWidth: 1.8,
                                            color: palette.accent,
                                          ),
                                        ),
                                      )
                                    : Icon(
                                        Icons.timer_outlined,
                                        size: 16,
                                        color: isExpanded
                                            ? palette.accent
                                            : palette.textSecondary,
                                      ),
                              ),
                            ),
                          ),
                        ],
                        SizedBox(width: isCompact ? 6 : AppSpacing.sm),
                        SizedBox(
                          width: trailingWidth,
                          child: FittedBox(
                            fit: BoxFit.scaleDown,
                            alignment: Alignment.centerRight,
                            child: trailingWidget,
                          ),
                        ),
                      ],
                    ),
                  );
                    },
                  ),
                ),
              ),
              if (isDsq && (result.warningNote ?? '').trim().isNotEmpty)
                Padding(
                  padding: const EdgeInsets.fromLTRB(
                    AppSpacing.md,
                    0,
                    AppSpacing.md,
                    AppSpacing.s12,
                  ),
                  child: Container(
                    width: double.infinity,
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppSpacing.sm,
                      vertical: AppSpacing.xs,
                    ),
                    decoration: BoxDecoration(
                      color: palette.statusDanger.withValues(alpha: 0.08),
                      borderRadius: AppRadius.smallRadius,
                      border: Border.all(
                        color: palette.statusDanger.withValues(alpha: 0.22),
                      ),
                    ),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Padding(
                          padding: const EdgeInsets.only(top: 1.5),
                          child: Icon(
                            Icons.info_outline_rounded,
                            size: 13,
                            color: palette.statusDanger,
                          ),
                        ),
                        const SizedBox(width: 6),
                        Expanded(
                          child: Text(
                            result.warningNote!
                                .trim()
                                .replaceFirst(
                                  RegExp(r'^(?:DSQ|DQ)\s*-\s*',
                                      caseSensitive: false),
                                  '',
                                )
                                .trim(),
                            style: TextStyle(
                              fontFamily: AppTextStyles.fontFamily,
                              fontSize: 11.5,
                              fontWeight: FontWeight.w500,
                              color: palette.statusDanger,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              AnimatedSize(
                duration: const Duration(milliseconds: 180),
                curve: Curves.easeOut,
                child: isExpanded
                    ? Padding(
                        padding: const EdgeInsets.fromLTRB(
                          AppSpacing.md,
                          0,
                          AppSpacing.md,
                          AppSpacing.s12,
                        ),
                        child: Container(
                          width: double.infinity,
                          padding: const EdgeInsets.symmetric(
                            horizontal: AppSpacing.s12,
                            vertical: AppSpacing.sm,
                          ),
                          decoration: BoxDecoration(
                            color: palette.textPrimary.withValues(
                              alpha: palette.isDark ? 0.05 : 0.03,
                            ),
                            borderRadius: AppRadius.smallRadius,
                            border: Border.all(color: palette.divider),
                          ),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Text(
                                'Ara Dereceler',
                                style: TextStyle(
                                  fontFamily: AppTextStyles.fontFamily,
                                  fontSize: 11.5,
                                  fontWeight: FontWeight.w600,
                                  color: palette.textSecondary,
                                ),
                              ),
                              AppSpacing.vXs,
                              Wrap(
                                spacing: AppSpacing.sm,
                                runSpacing: AppSpacing.xs,
                                children: splits.map((e) {
                                  return Container(
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: AppSpacing.sm,
                                      vertical: AppSpacing.xs,
                                    ),
                                    decoration: BoxDecoration(
                                      color: palette.textPrimary.withValues(
                                        alpha: palette.isDark ? 0.06 : 0.04,
                                      ),
                                      borderRadius: AppRadius.smallRadius,
                                      border: Border.all(
                                        color: palette.divider,
                                      ),
                                    ),
                                    child: Text.rich(
                                      TextSpan(
                                        children: [
                                          TextSpan(
                                            text: '${e.label} ',
                                            style: TextStyle(
                                              fontFamily:
                                                  AppTextStyles.fontFamily,
                                              fontSize: 11.5,
                                              fontWeight: FontWeight.w500,
                                              color: palette.textSecondary,
                                            ),
                                          ),
                                          TextSpan(
                                            text: e.lapTime,
                                            style: TextStyle(
                                              fontFamily:
                                                  AppTextStyles.fontFamily,
                                              fontSize: 12,
                                              fontWeight: FontWeight.w700,
                                              color: palette.textPrimary,
                                              fontFeatures: const [
                                                FontFeature.tabularFigures(),
                                              ],
                                            ),
                                          ),
                                          if (e.cumulativeTime != null)
                                            TextSpan(
                                              text: ' (${e.cumulativeTime})',
                                              style: TextStyle(
                                                fontFamily:
                                                    AppTextStyles.fontFamily,
                                                fontSize: 11,
                                                fontWeight: FontWeight.w400,
                                                color: palette.textSecondary,
                                                fontFeatures: const [
                                                  FontFeature.tabularFigures(),
                                                ],
                                              ),
                                            ),
                                        ],
                                      ),
                                    ),
                                  );
                                }).toList(),
                              ),
                            ],
                          ),
                        ),
                      )
                    : const SizedBox.shrink(),
              ),
            ],
          ),
        ),
        if (widget.showDivider)
          Divider(height: 1, thickness: 1, color: palette.divider),
      ],
    );
  }
}
