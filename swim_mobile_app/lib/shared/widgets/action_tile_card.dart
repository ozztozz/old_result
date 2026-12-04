import 'package:flutter/material.dart';

import '../../core/theme/tokens/tokens.dart';

/// Eski ve yeni ana sayfada ortak kullanılan koyu gradientli araç kartı.
class ActionTileCard extends StatelessWidget {
  final String number;
  final IconData icon;
  final Color accentColor;
  final String title;
  final String subtitle;
  final VoidCallback onTap;
  final Color? baseColor;
  final double height;

  const ActionTileCard({
    super.key,
    required this.number,
    required this.icon,
    required this.accentColor,
    required this.title,
    required this.subtitle,
    required this.onTap,
    this.baseColor,
    this.height = 120,
  });

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;
    final navy = baseColor ?? palette.surfaceContrast;
    final secondaryStop = Color.lerp(navy, const Color(0xFF1A3E5C), 0.6)!;

    return Material(
      color: Colors.transparent,
      borderRadius: BorderRadius.circular(18),
      child: Ink(
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(18),
          gradient: LinearGradient(
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
            colors: [navy, secondaryStop],
          ),
        ),
        child: InkWell(
          onTap: onTap,
          borderRadius: BorderRadius.circular(18),
          child: SizedBox(
            height: height,
            child: Padding(
              padding: const EdgeInsets.all(15),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Icon(icon, size: 28, color: accentColor),
                      Text(
                        number,
                        style: TextStyle(
                          fontFamily: AppTextStyles.displayFontFamily,
                          fontSize: 12,
                          fontWeight: FontWeight.w700,
                          color: accentColor,
                          fontFeatures: const [FontFeature.tabularFigures()],
                        ),
                      ),
                    ],
                  ),
                  const Spacer(),
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Text(
                              title,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(
                                fontFamily: AppTextStyles.displayFontFamily,
                                fontFamilyFallback:
                                    AppTextStyles.fontFamilyFallback,
                                fontSize: 15.5,
                                fontWeight: FontWeight.w800,
                                color: Colors.white,
                                height: 1.1,
                              ),
                            ),
                            const SizedBox(height: 3),
                            Text(
                              subtitle,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(
                                fontFamily: AppTextStyles.displayFontFamily,
                                fontFamilyFallback:
                                    AppTextStyles.fontFamilyFallback,
                                fontSize: 11.5,
                                fontWeight: FontWeight.w500,
                                color: Colors.white.withAlpha(232),
                              ),
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(width: 4),
                      Icon(
                        Icons.chevron_right_rounded,
                        size: 18,
                        color: Colors.white.withAlpha(190),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
