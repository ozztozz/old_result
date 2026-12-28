import 'package:flutter/material.dart';
import '../../core/components/soft_glass_panel.dart';
import '../../core/theme/tokens/tokens.dart';
import 'command_palette_sheet.dart';

/// Uygulama genelinde sabit marka başlığı (Logo + KulvaR + Sayfa Alt Başlığı)
/// ve alt sayfalarda geri butonu sağlayan ortak üst bar.
class BrandHeaderBar extends StatelessWidget {
  const BrandHeaderBar({
    super.key,
    this.subtitle = 'Yüzme Platformu',
    this.showBack,
    this.actions = const [],
    this.padding = const EdgeInsets.fromLTRB(
      AppSpacing.s20,
      6,
      AppSpacing.s20,
      4,
    ),
  });

  final String subtitle;
  final bool? showBack;
  final List<Widget> actions;
  final EdgeInsetsGeometry padding;

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;
    final canPop = showBack ?? (ModalRoute.of(context)?.canPop ?? false);
    final coralColor =
        palette.isDark ? const Color(0xFFFF7A6B) : const Color(0xFFE85D4A);

    return Padding(
      padding: padding,
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.center,
        children: [
          if (canPop) ...[
            GlassCircleButton(
              icon: Icons.arrow_back_outlined,
              iconSize: 20,
              iconColor: palette.textPrimary,
              tooltip: 'Geri',
              onTap: () => Navigator.maybePop(context),
            ),
            const SizedBox(width: 10),
          ],
          Expanded(
            child: GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTap: () => CommandPaletteSheet.show(context),
              child: Row(
                children: [
                  SizedBox(
                    width: 32,
                    height: 32,
                    child: ClipOval(
                      child: Image.asset(
                        'assets/images/app_logo.png',
                        fit: BoxFit.cover,
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text.rich(
                          TextSpan(
                            style: TextStyle(
                              fontFamily: AppTextStyles.displayFontFamily,
                              fontFamilyFallback:
                                  AppTextStyles.fontFamilyFallback,
                              fontSize: 17,
                              fontWeight: FontWeight.w800,
                              letterSpacing: -0.5,
                              height: 1.0,
                            ),
                            children: [
                              TextSpan(
                                text: 'Kulva',
                                style: TextStyle(color: palette.textPrimary),
                              ),
                              TextSpan(
                                text: 'R',
                                style: TextStyle(color: coralColor),
                              ),
                            ],
                          ),
                        ),
                        const SizedBox(height: 1),
                        Text(
                          subtitle,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            fontFamily: AppTextStyles.displayFontFamily,
                            fontFamilyFallback: AppTextStyles.fontFamilyFallback,
                            fontSize: 10.5,
                            fontWeight: FontWeight.w600,
                            color: palette.accent,
                            letterSpacing: 0.2,
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ),
          IconButton(
            key: const ValueKey('brand_header_quick_search'),
            onPressed: () => CommandPaletteSheet.show(context),
            tooltip: 'Hızlı Arama',
            visualDensity: VisualDensity.compact,
            icon: Icon(
              Icons.search_rounded,
              size: 20,
              color: palette.textSecondary,
            ),
          ),
          if (actions.isNotEmpty) ...[
            const SizedBox(width: 4),
            ...actions,
          ],
        ],
      ),
    );
  }
}
