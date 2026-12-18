import 'package:flutter/material.dart';

import '../../core/theme/tokens/tokens.dart';
import '../../data/models/live_meet.dart';

/// Canlı yarış akışı ve kulüp yarış bazlı listesinde ortak kullanılan
/// yarış başlık bileşeni (Mesafe dairesi, stil, cinsiyet, Yarış No, durum ve gün/saat/yaş çipleri).
class LiveEventHeader extends StatelessWidget {
  final LiveEventProgramItem event;
  final bool? isDoneOverride;
  final int? athleteCountBadge;
  final bool showStatusIcon;
  final bool showChevron;
  final bool showDayChip;

  const LiveEventHeader({
    super.key,
    required this.event,
    this.isDoneOverride,
    this.athleteCountBadge,
    this.showStatusIcon = true,
    this.showChevron = true,
    this.showDayChip = true,
  });

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;
    final hasDistance = event.distance != null && event.distance! > 0;
    final strokeText = (hasDistance && event.strokeLabel.isNotEmpty)
        ? event.strokeLabel
        : event.displayTitle;
    final genderText = event.genderLabel;
    final isFemale = genderText == 'Kadınlar';
    final isMale = genderText == 'Erkekler';
    final isDone = isDoneOverride ??
        (!event.isPending || event.status.toLowerCase().contains('sonu'));
    final ageText = (event.ageGroup ?? '').trim();
    final dayText =
        (showDayChip && event.day != null && event.day! > 0)
            ? '${event.day}. Gün'
            : '';
    final timeText = (event.estimatedTime ?? '').trim();
    final roundText = (event.round ?? '').trim();
    final dayTimeText = [
      if (dayText.isNotEmpty) dayText,
      if (timeText.isNotEmpty) timeText,
    ].join(' · ');

    final genderColor = isFemale
        ? palette.statusLive
        : (isMale ? palette.accent : palette.infoCyan);
    final badgeColor = genderText.isNotEmpty ? genderColor : palette.accent;
    final genderIcon = isFemale
        ? Icons.female_rounded
        : (isMale ? Icons.male_rounded : Icons.wc_rounded);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        Row(
          children: [
            if (hasDistance || genderText.isNotEmpty) ...[
              Tooltip(
                message: [
                  if (hasDistance) '${event.distance}m',
                  if (genderText.isNotEmpty) genderText,
                ].join(' · '),
                child: SizedBox(
                  width: 32,
                  height: 32,
                  child: Stack(
                    clipBehavior: Clip.none,
                    children: [
                      Container(
                        width: 32,
                        height: 32,
                        padding: const EdgeInsets.all(2),
                        decoration: BoxDecoration(
                          shape: BoxShape.circle,
                          gradient: LinearGradient(
                            begin: Alignment.topLeft,
                            end: Alignment.bottomRight,
                            colors: [
                              badgeColor.withValues(alpha: 0.22),
                              badgeColor.withValues(alpha: 0.08),
                            ],
                          ),
                          border: Border.all(
                            color: badgeColor.withValues(alpha: 0.42),
                            width: 1.2,
                          ),
                          boxShadow: [
                            BoxShadow(
                              color: badgeColor.withValues(alpha: 0.12),
                              blurRadius: 6,
                              offset: const Offset(0, 2),
                            ),
                          ],
                        ),
                        child: Container(
                          decoration: BoxDecoration(
                            shape: BoxShape.circle,
                            color: palette.surface.withValues(alpha: 0.72),
                          ),
                          padding: const EdgeInsets.all(2),
                          child: Center(
                            child: hasDistance
                                ? FittedBox(
                                    fit: BoxFit.scaleDown,
                                    child: Text(
                                      '${event.distance}',
                                      maxLines: 1,
                                      softWrap: false,
                                      style: TextStyle(
                                        fontFamily:
                                            AppTextStyles.displayFontFamily,
                                        fontSize: 11,
                                        fontWeight: FontWeight.w800,
                                        letterSpacing: -0.3,
                                        color: badgeColor,
                                        fontFeatures: const [
                                          FontFeature.tabularFigures(),
                                        ],
                                      ),
                                    ),
                                  )
                                : Icon(
                                    genderIcon,
                                    size: 15,
                                    color: badgeColor,
                                  ),
                          ),
                        ),
                      ),
                      if (hasDistance && genderText.isNotEmpty)
                        Positioned(
                          right: -1,
                          bottom: -1,
                          child: Container(
                            width: 13,
                            height: 13,
                            decoration: BoxDecoration(
                              color: palette.surface,
                              shape: BoxShape.circle,
                              border: Border.all(
                                color: badgeColor.withValues(alpha: 0.55),
                                width: 1.0,
                              ),
                            ),
                            child: Icon(
                              genderIcon,
                              size: 9.5,
                              color: badgeColor,
                            ),
                          ),
                        ),
                    ],
                  ),
                ),
              ),
              const SizedBox(width: 8),
            ],
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                children: [
                  Row(
                    children: [
                      Flexible(
                        child: Text(
                          strokeText,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            fontFamily: AppTextStyles.displayFontFamily,
                            fontSize: 13.5,
                            fontWeight: FontWeight.w700,
                            color: palette.textPrimary,
                          ),
                        ),
                      ),
                      if (roundText.isNotEmpty) ...[
                        const SizedBox(width: 6),
                        Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 6,
                            vertical: 2,
                          ),
                          decoration: BoxDecoration(
                            color: palette.accent.withValues(alpha: 0.12),
                            borderRadius: BorderRadius.circular(6),
                          ),
                          child: Text(
                            roundText,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              fontFamily: AppTextStyles.fontFamily,
                              fontSize: 10.5,
                              fontWeight: FontWeight.w700,
                              color: palette.accent,
                            ),
                          ),
                        ),
                      ],
                    ],
                  ),
                  if (dayTimeText.isNotEmpty) ...[
                    const SizedBox(height: 2),
                    Row(
                      children: [
                        Icon(
                          Icons.schedule_rounded,
                          size: 11,
                          color: palette.textSecondary,
                        ),
                        const SizedBox(width: 4),
                        Flexible(
                          child: Text(
                            dayTimeText,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              fontFamily: AppTextStyles.fontFamily,
                              fontSize: 11,
                              fontWeight: FontWeight.w600,
                              color: palette.textSecondary,
                              fontFeatures: const [
                                FontFeature.tabularFigures(),
                              ],
                            ),
                          ),
                        ),
                      ],
                    ),
                  ],
                ],
              ),
            ),
            if (event.eventNo.trim().isNotEmpty) ...[
              const SizedBox(width: 6),
              Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: 7,
                  vertical: 3,
                ),
                decoration: BoxDecoration(
                  color: palette.surfaceContrast,
                  borderRadius: BorderRadius.circular(6),
                ),
                child: Text(
                  'Yarış ${event.eventNo.trim()}',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 10.5,
                    fontWeight: FontWeight.w700,
                    color: palette.textOnContrast,
                    fontFeatures: const [
                      FontFeature.tabularFigures(),
                    ],
                  ),
                ),
              ),
            ],
            if (showStatusIcon) ...[
              const SizedBox(width: 6),
              Tooltip(
                message: event.status,
                child: Icon(
                  isDone ? Icons.check_circle_rounded : Icons.schedule_rounded,
                  size: 17,
                  color: isDone ? palette.statusSuccess : palette.statusWarning,
                ),
              ),
            ],
            if (showChevron) ...[
              const SizedBox(width: 6),
              Container(
                width: 26,
                height: 26,
                decoration: BoxDecoration(
                  color: palette.accent.withValues(alpha: 0.1),
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Icon(
                  Icons.chevron_right_rounded,
                  size: 16,
                  color: palette.accent,
                ),
              ),
            ],
          ],
        ),
        if (ageText.isNotEmpty || athleteCountBadge != null) ...[
          const SizedBox(height: 6),
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: [
              if (ageText.isNotEmpty)
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 8,
                    vertical: 3,
                  ),
                  decoration: BoxDecoration(
                    color: palette.surface,
                    borderRadius: BorderRadius.circular(7),
                    border: Border.all(
                      color: palette.border.withValues(alpha: 0.7),
                      width: 1,
                    ),
                  ),
                  child: Text(
                    ageText,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 11,
                      fontWeight: FontWeight.w500,
                      color: palette.textSecondary,
                    ),
                  ),
                ),
              if (athleteCountBadge != null)
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 8,
                    vertical: 3,
                  ),
                  decoration: BoxDecoration(
                    color: palette.accent.withValues(alpha: 0.08),
                    borderRadius: BorderRadius.circular(7),
                    border: Border.all(
                      color: palette.accent.withValues(alpha: 0.25),
                      width: 1,
                    ),
                  ),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(
                        Icons.person_outline_rounded,
                        size: 12,
                        color: palette.accent,
                      ),
                      const SizedBox(width: 3),
                      Text(
                        '$athleteCountBadge',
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
                    ],
                  ),
                ),
            ],
          ),
        ],
      ],
    );
  }
}
