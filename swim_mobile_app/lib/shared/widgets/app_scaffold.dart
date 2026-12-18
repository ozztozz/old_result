import 'dart:async';

import 'package:flutter/material.dart';
import '../../core/components/soft_glass_panel.dart';
import '../../core/theme/tokens/tokens.dart';
import '../../core/utils/haptics_helper.dart';
import '../../core/utils/responsive.dart';

/// TYF Yüzme Sonuçları — Yüzen Yarı Saydam Cam Navigasyon Kabuğu
/// Doğrudan [SoftGlassPanel] (`GlassTier.dock`) kullanır.
class AppScaffold extends StatelessWidget {
  final int currentIndex;
  final ValueChanged<int> onNavigationChanged;
  final List<Widget> screens;

  const AppScaffold({
    super.key,
    required this.currentIndex,
    required this.onNavigationChanged,
    required this.screens,
  });

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;
    final isWide = context.isWide;
    final tabStack = _AnimatedTabStack(
      currentIndex: currentIndex,
      children: screens,
    );

    return Scaffold(
      backgroundColor: palette.background,
      extendBody: !isWide,
      body: isWide
          ? Row(
              children: [
                _buildSideRail(context, palette, extended: context.isExpanded),
                VerticalDivider(
                  width: 1,
                  thickness: 1,
                  color: palette.border,
                ),
                Expanded(child: tabStack),
              ],
            )
          : tabStack,
      bottomNavigationBar: isWide
          ? null
          : DecoratedBox(
              decoration: BoxDecoration(
                color: palette.navFill,
                border: palette.isDark
                    ? Border(top: BorderSide(color: palette.border, width: 1))
                    : null,
              ),
              child: SafeArea(
                top: false,
                child: Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppSpacing.md,
                    vertical: 4,
                  ),
                  child: SizedBox(
                    height: 46,
                    child: Row(
                      children: [
                        _buildNavItem(
                          context,
                          0,
                          'Ana Sayfa',
                          Icons.home_outlined,
                          Icons.home_outlined,
                        ),
                        _buildNavItem(
                          context,
                          1,
                          'Canlı Takip',
                          Icons.sensors,
                          Icons.sensors,
                        ),
                        _buildNavItem(
                          context,
                          2,
                          'Favorilerim',
                          Icons.star_border,
                          Icons.star_border,
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
    );
  }

  Widget _buildSideRail(
    BuildContext context,
    AppColorPalette palette, {
    required bool extended,
  }) {
    final activeBg = palette.navLabelActive;
    final onActive = activeBg.computeLuminance() > 0.42
        ? palette.navFill
        : Colors.white;
    final onRailBg = palette.navFill.computeLuminance() > 0.42
        ? palette.textPrimary
        : Colors.white;

    return NavigationRail(
      extended: extended,
      selectedIndex: currentIndex,
      onDestinationSelected: (index) {
        unawaited(HapticsHelper.light());
        onNavigationChanged(index);
      },
      backgroundColor: palette.navFill,
      indicatorColor: activeBg,
      indicatorShape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(14),
      ),
      labelType: extended
          ? NavigationRailLabelType.none
          : NavigationRailLabelType.all,
      selectedIconTheme: IconThemeData(color: onActive, size: 22),
      unselectedIconTheme:
          IconThemeData(color: palette.navLabelInactive, size: 22),
      selectedLabelTextStyle: TextStyle(
        fontFamily: AppTextStyles.fontFamily,
        fontSize: 12,
        fontWeight: FontWeight.w700,
        color: onRailBg,
      ),
      unselectedLabelTextStyle: TextStyle(
        fontFamily: AppTextStyles.fontFamily,
        fontSize: 12,
        fontWeight: FontWeight.w500,
        color: palette.navLabelInactive,
      ),
      leading: Padding(
        padding: EdgeInsets.symmetric(
          vertical: AppSpacing.md,
          horizontal: extended ? AppSpacing.md : AppSpacing.sm,
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            SizedBox(
              width: 34,
              height: 34,
              child: ClipOval(
                child: Image.asset(
                  'assets/images/app_logo.png',
                  fit: BoxFit.cover,
                ),
              ),
            ),
            if (extended) ...[
              const SizedBox(width: 10),
              Text.rich(
                TextSpan(
                  style: TextStyle(
                    fontFamily: AppTextStyles.displayFontFamily,
                    fontSize: 18,
                    fontWeight: FontWeight.w800,
                    letterSpacing: -0.4,
                  ),
                  children: [
                    TextSpan(text: 'Kulva', style: TextStyle(color: onRailBg)),
                    TextSpan(
                      text: 'R',
                      style: TextStyle(color: palette.statusLive),
                    ),
                  ],
                ),
              ),
            ],
          ],
        ),
      ),
      destinations: const [
        NavigationRailDestination(
          icon: Icon(Icons.home_outlined),
          selectedIcon: Icon(Icons.home_outlined),
          label: Text('Ana Sayfa'),
        ),
        NavigationRailDestination(
          icon: Icon(Icons.sensors),
          selectedIcon: Icon(Icons.sensors),
          label: Text('Canlı Takip'),
        ),
        NavigationRailDestination(
          icon: Icon(Icons.star_border),
          selectedIcon: Icon(Icons.star_border),
          label: Text('Favorilerim'),
        ),
      ],
    );
  }

  Widget _buildNavItem(
    BuildContext context,
    int index,
    String label,
    IconData icon,
    IconData activeIcon,
  ) {
    final palette = context.palette;
    final isSelected = currentIndex == index;
    final activeBg = palette.navLabelActive;
    final onActive = activeBg.computeLuminance() > 0.42
        ? palette.navFill
        : Colors.white;
    final contentColor = isSelected ? onActive : palette.navLabelInactive;

    return Expanded(
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          onTap: () {
            unawaited(HapticsHelper.light());
            onNavigationChanged(index);
          },
          borderRadius: BorderRadius.circular(12),
          child: AnimatedContainer(
            duration: const Duration(milliseconds: 220),
            curve: Curves.easeOutCubic,
            margin: const EdgeInsets.symmetric(horizontal: AppSpacing.xs),
            padding: const EdgeInsets.symmetric(vertical: 4),
            decoration: BoxDecoration(
              color: isSelected ? activeBg : Colors.transparent,
              borderRadius: BorderRadius.circular(12),
            ),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                Icon(
                  isSelected ? activeIcon : icon,
                  size: 19,
                  color: contentColor,
                ),
                const SizedBox(height: 2),
                Text(
                  label,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontFamily: AppTextStyles.fontFamily,
                    fontSize: 10.5,
                    fontWeight: isSelected ? FontWeight.w700 : FontWeight.w500,
                    letterSpacing: 0.1,
                    color: contentColor,
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// Sekme durumlarını korurken (`IndexedStack`) geçişlerde yumuşak fade + yönlü kayma uygular.
class _AnimatedTabStack extends StatefulWidget {
  final int currentIndex;
  final List<Widget> children;

  const _AnimatedTabStack({
    required this.currentIndex,
    required this.children,
  });

  @override
  State<_AnimatedTabStack> createState() => _AnimatedTabStackState();
}

class _AnimatedTabStackState extends State<_AnimatedTabStack>
    with SingleTickerProviderStateMixin {
  late final AnimationController _controller;
  late Animation<double> _fadeAnimation;
  late Animation<Offset> _slideAnimation;

  @override
  void initState() {
    super.initState();
    _controller = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 220),
      value: 1.0,
    );
    _configureAnimations(forward: true);
  }

  void _configureAnimations({required bool forward}) {
    final curved = CurvedAnimation(
      parent: _controller,
      curve: Curves.easeOutCubic,
    );
    _fadeAnimation = Tween<double>(begin: 0.35, end: 1.0).animate(curved);
    _slideAnimation = Tween<Offset>(
      begin: Offset(forward ? 0.03 : -0.03, 0),
      end: Offset.zero,
    ).animate(curved);
  }

  @override
  void didUpdateWidget(covariant _AnimatedTabStack oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.currentIndex != oldWidget.currentIndex) {
      _configureAnimations(
        forward: widget.currentIndex > oldWidget.currentIndex,
      );
      _controller.forward(from: 0.0);
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return FadeTransition(
      opacity: _fadeAnimation,
      child: SlideTransition(
        position: _slideAnimation,
        child: IndexedStack(
          index: widget.currentIndex,
          children: widget.children,
        ),
      ),
    );
  }
}
