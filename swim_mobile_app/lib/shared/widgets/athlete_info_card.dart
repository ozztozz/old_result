import 'package:flutter/material.dart';

import '../../core/theme/tokens/tokens.dart';
import '../../core/utils/string_utils.dart';

/// Koyu sporcu kartı içinde kullanılan yuvarlak aksiyon butonu.
class AthleteHeroCircleButton extends StatelessWidget {
  final IconData icon;
  final Color iconColor;
  final Color onContrast;
  final String tooltip;
  final VoidCallback onTap;
  final double size;

  const AthleteHeroCircleButton({
    super.key,
    required this.icon,
    required this.iconColor,
    required this.onContrast,
    required this.tooltip,
    required this.onTap,
    this.size = 34,
  });

  @override
  Widget build(BuildContext context) {
    return Tooltip(
      message: tooltip,
      child: Material(
        color: onContrast.withAlpha(24),
        shape: const CircleBorder(),
        child: InkWell(
          onTap: onTap,
          customBorder: const CircleBorder(),
          child: Container(
            width: size,
            height: size,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              border: Border.all(
                color: onContrast.withAlpha(55),
                width: 1,
              ),
            ),
            alignment: Alignment.center,
            child: Icon(icon, size: 17, color: iconColor),
          ),
        ),
      ),
    );
  }
}

/// Sporcu detay ve sporcu ana sayfasında ortak kullanılan sporcu bilgisi kartı.
class AthleteInfoCard extends StatelessWidget {
  final String name;
  final int? birthYear;
  final int? age;
  final String gender;
  final String? clubName;
  final List<Widget> actions;
  final VoidCallback? onTap;

  const AthleteInfoCard({
    super.key,
    required this.name,
    this.birthYear,
    this.age,
    this.gender = '',
    this.clubName,
    this.actions = const [],
    this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;
    final onContrast = palette.textOnContrast;

    final athleteName = StringUtils.formatAthleteName(name);
    final initials = athleteName
        .split(' ')
        .where((w) => w.isNotEmpty)
        .map((w) => w[0])
        .take(2)
        .join()
        .toUpperCase();

    final displayClub = (clubName != null && clubName!.trim().isNotEmpty)
        ? StringUtils.toTitleCase(clubName!)
        : 'Ferdi Sporcu';

    final metaItems = <String>[];
    if (birthYear != null) metaItems.add('$birthYear');
    if (age != null) metaItems.add('$age Yaş');
    if (gender.trim().isNotEmpty) {
      metaItems.add(
        gender == 'M'
            ? 'Erkek'
            : gender == 'F'
                ? 'Kadın'
                : StringUtils.toTitleCase(gender),
      );
    }
    final metaText = metaItems.join(' · ');

    final content = Padding(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.center,
        children: [
          Container(
            width: 40,
            height: 40,
            decoration: BoxDecoration(
              color: palette.primary.withAlpha(42),
              shape: BoxShape.circle,
              border: Border.all(
                color: palette.primary,
                width: 1.5,
              ),
            ),
            alignment: Alignment.center,
            child: Text(
              initials.isEmpty ? 'SP' : initials,
              style: TextStyle(
                fontFamily: AppTextStyles.displayFontFamily,
                fontSize: 14,
                fontWeight: FontWeight.w800,
                color: onContrast,
              ),
            ),
          ),
          AppSpacing.h12,
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(
                  athleteName,
                  style: TextStyle(
                    fontFamily: AppTextStyles.displayFontFamily,
                    fontFamilyFallback: AppTextStyles.fontFamilyFallback,
                    fontSize: 17,
                    fontWeight: FontWeight.w800,
                    letterSpacing: -0.3,
                    height: 1.15,
                    color: onContrast,
                  ),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
                if (metaText.isNotEmpty) ...[
                  const SizedBox(height: 2),
                  Text(
                    metaText,
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 12,
                      fontWeight: FontWeight.w500,
                      color: onContrast.withAlpha(200),
                      fontFeatures: const [FontFeature.tabularFigures()],
                    ),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ],
                const SizedBox(height: 2),
                Text(
                  displayClub,
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 12,
                    fontWeight: FontWeight.w600,
                    color: palette.primary,
                  ),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ],
            ),
          ),
          if (actions.isNotEmpty) ...[
            AppSpacing.hSm,
            Row(
              mainAxisSize: MainAxisSize.min,
              children: actions,
            ),
          ],
        ],
      ),
    );

    final radius = BorderRadius.circular(16);
    return Material(
      color: palette.surfaceContrast,
      borderRadius: radius,
      child: onTap != null
          ? InkWell(
              borderRadius: radius,
              onTap: onTap,
              child: content,
            )
          : content,
    );
  }
}
