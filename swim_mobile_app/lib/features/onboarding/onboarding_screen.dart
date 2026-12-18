import 'dart:async';

import 'package:flutter/material.dart';
import '../../core/utils/ui_essentials.dart';

import '../../core/components/ambient_canvas.dart';
import '../../core/components/empty_state_widget.dart';
import '../../core/components/soft_glass_panel.dart';
import '../../core/services/selected_athlete_service.dart';
import '../../core/services/selected_club_service.dart';
import '../../core/theme/tokens/tokens.dart';
import '../../core/utils/string_utils.dart';
import '../../data/models/athlete.dart';
import '../../data/repositories/swim_repository.dart';
import '../../main.dart';
import '../clubs/club_map_search_screen.dart';

enum _OnboardingStep { roleSelection, athleteSearch, clubSearch }

/// İlk girişte kullanıcıya Sporcu veya Kulüp seçimi yaptıran açılış ekranı.
class OnboardingScreen extends StatefulWidget {
  final SwimRepository repository;
  final bool startWithAthleteSearch;
  final VoidCallback? onAthleteSelected;

  const OnboardingScreen({
    super.key,
    required this.repository,
    this.startWithAthleteSearch = false,
    this.onAthleteSelected,
  });

  @override
  State<OnboardingScreen> createState() => _OnboardingScreenState();
}

class _OnboardingScreenState extends State<OnboardingScreen> {
  late _OnboardingStep _step;
  final TextEditingController _searchController = TextEditingController();
  final FocusNode _searchFocusNode = FocusNode();
  Timer? _debounce;

  bool _isSearching = false;
  bool _isSaving = false;
  String? _searchError;
  List<AthleteSearchItem> _athleteResults = [];
  List<ClubSearchItem> _clubResults = [];
  String _lastQuery = '';

  @override
  void initState() {
    super.initState();
    _step = widget.startWithAthleteSearch
        ? _OnboardingStep.athleteSearch
        : _OnboardingStep.roleSelection;
    if (_step != _OnboardingStep.roleSelection) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _searchFocusNode.requestFocus();
      });
    }
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _searchController.dispose();
    _searchFocusNode.dispose();
    super.dispose();
  }

  void _openSearchStep(_OnboardingStep step) {
    _debounce?.cancel();
    _searchController.clear();
    setState(() {
      _step = step;
      _isSearching = false;
      _searchError = null;
      _athleteResults = [];
      _clubResults = [];
      _lastQuery = '';
    });
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _searchFocusNode.requestFocus();
    });
  }

  void _onSearchChanged(String value) {
    _debounce?.cancel();
    final trimmed = value.trim();
    if (trimmed.length < 2) {
      setState(() {
        _isSearching = false;
        _searchError = null;
        _athleteResults = [];
        _clubResults = [];
        _lastQuery = trimmed;
      });
      return;
    }

    _debounce = Timer(const Duration(milliseconds: 300), () {
      _performSearch(trimmed);
    });
  }

  Future<void> _performSearch(String query) async {
    final activeStep = _step;
    setState(() {
      _isSearching = true;
      _searchError = null;
      _lastQuery = query;
    });

    try {
      if (activeStep == _OnboardingStep.clubSearch) {
        final clubs = await widget.repository.searchClubs(q: query);
        if (!mounted || _lastQuery != query || _step != activeStep) return;
        setState(() {
          _clubResults = clubs;
          _isSearching = false;
        });
      } else {
        final res = await widget.repository.searchGlobal(query, type: 'athlete');
        if (!mounted || _lastQuery != query || _step != activeStep) return;
        setState(() {
          _athleteResults = res.athletes;
          _isSearching = false;
        });
      }
    } catch (_) {
      if (!mounted || _lastQuery != query || _step != activeStep) return;
      setState(() {
        _searchError = activeStep == _OnboardingStep.clubSearch
            ? 'Kulüpler aranırken bir hata oluştu.'
            : 'Sporcular aranırken bir hata oluştu.';
        _isSearching = false;
      });
    }
  }

  Future<void> _selectClub(ClubSearchItem club) async {
    if (_isSaving) return;
    setState(() => _isSaving = true);

    if (SelectedAthleteService.instance.hasSelectedAthlete) {
      await SelectedAthleteService.instance.clearAthlete();
    }
    await SelectedClubService.instance.setClub(
      id: club.id,
      name: club.name,
    );

    if (!mounted) return;
    Navigator.of(context).pushAndRemoveUntil(
      MaterialPageRoute(
        builder: (_) => MainNavigationContainer(repository: widget.repository),
      ),
      (_) => false,
    );
  }

  Future<void> _selectAthlete(AthleteSearchItem athlete) async {
    if (_isSaving) return;
    setState(() => _isSaving = true);

    await SelectedAthleteService.instance.setAthlete(
      id: athlete.id,
      name: athlete.name,
      clubName: athlete.clubName,
      birthYear: athlete.birthYear,
    );

    if (!mounted) return;
    if (widget.onAthleteSelected != null) {
      setState(() => _isSaving = false);
      widget.onAthleteSelected!();
      return;
    }

    Navigator.of(context).pushAndRemoveUntil(
      MaterialPageRoute(
        builder: (_) => MainNavigationContainer(repository: widget.repository),
      ),
      (_) => false,
    );
  }

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;

    return Scaffold(
      backgroundColor: palette.background,
      body: AmbientBackground(
        child: SafeArea(
          bottom: false,
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 560),
              child: AnimatedSwitcher(
                duration: const Duration(milliseconds: 240),
                child: _step == _OnboardingStep.roleSelection
                    ? _buildRoleSelectionStep(palette)
                    : _buildSearchStep(palette),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildBrandHeader(AppColorPalette palette) {
    return Row(
      children: [
        SizedBox(
          width: 40,
          height: 40,
          child: ClipOval(
            child: Image.asset(
              'assets/images/app_logo.png',
              fit: BoxFit.cover,
              errorBuilder: (_, __, ___) => Container(
                color: palette.primary.withAlpha(24),
                child: Icon(Icons.pool_rounded, color: palette.primary),
              ),
            ),
          ),
        ),
        const SizedBox(width: 11),
        Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text.rich(
              TextSpan(
                style: TextStyle(
                  fontFamily: AppTextStyles.displayFontFamily,
                  fontFamilyFallback: AppTextStyles.fontFamilyFallback,
                  fontSize: 21,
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
                    style: TextStyle(color: palette.statusLive),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 2),
            Text(
              'Yüzme Platformu',
              style: TextStyle(
                fontFamily: AppTextStyles.displayFontFamily,
                fontSize: 11.5,
                fontWeight: FontWeight.w600,
                color: palette.primary,
                letterSpacing: 0.2,
              ),
            ),
          ],
        ),
      ],
    );
  }

  Widget _buildRoleSelectionStep(AppColorPalette palette) {
    final onContrast = palette.textOnContrast;

    return SingleChildScrollView(
      key: const ValueKey('role-selection'),
      padding: EdgeInsets.fromLTRB(
        AppSpacing.lg,
        AppSpacing.lg,
        AppSpacing.lg,
        BottomPadding.of(context, minimum: AppSpacing.lg),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _buildBrandHeader(palette),
          const SizedBox(height: AppSpacing.xl),
          // Tek koyu odak noktası (Hero Panel — design.md)
          SoftGlassPanel(
            tier: GlassTier.hero,
            borderRadius: AppRadius.rounded,
            artStyle: AmbientArtStyle.flowLines,
            fillColorOverride: palette.surfaceContrast,
            fillAlphaOverride: 1.0,
            borderColor: onContrast.withAlpha(28),
            padding: const EdgeInsets.all(AppSpacing.lg),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 10,
                    vertical: 4,
                  ),
                  decoration: BoxDecoration(
                    color: onContrast.withAlpha(24),
                    borderRadius: AppRadius.full,
                  ),
                  child: Text(
                    'Kişisel Takip',
                    style: AppTextStyles.badge.copyWith(
                      color: onContrast.withAlpha(220),
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ),
                const SizedBox(height: AppSpacing.md),
                Text(
                  'Hangi profili takip etmek istersiniz?',
                  style: TextStyle(
                    fontFamily: AppTextStyles.displayFontFamily,
                    fontFamilyFallback: AppTextStyles.fontFamilyFallback,
                    fontSize: 22,
                    fontWeight: FontWeight.w700,
                    letterSpacing: -0.4,
                    height: 1.24,
                    color: onContrast,
                  ),
                ),
                const SizedBox(height: AppSpacing.xs),
                Text(
                  'Seçtiğiniz profile göre ana ekranınız sadeleştirilir ve sadece ihtiyacınız olan sonuçlar gösterilir.',
                  style: AppTextStyles.categorySeries.copyWith(
                    color: onContrast.withAlpha(195),
                    height: 1.45,
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: AppSpacing.lg),
          _RoleChoiceCard(
            key: const Key('onboarding_athlete_card'),
            tier: GlassTier.card,
            icon: Icons.person_search_rounded,
            title: 'Sporcu Seç',
            description:
                'Sporcu kartını, kariyer istatistiklerini ve tüm yarış sonuçlarını ana ekranda görüntüleyin.',
            accentColor: palette.primary,
            trailing: Icon(
              Icons.arrow_forward_ios_rounded,
              size: 16,
              color: palette.primary,
            ),
            onTap: () => _openSearchStep(_OnboardingStep.athleteSearch),
          ),
          const SizedBox(height: AppSpacing.md),
          _RoleChoiceCard(
            key: const Key('onboarding_club_card'),
            tier: GlassTier.card,
            icon: Icons.groups_rounded,
            title: 'Kulüp Seç',
            description:
                'Kulübünüzün canlı yarış takibini, baraj analizlerini ve takım sonuçlarını görüntüleyin.',
            accentColor: palette.accent,
            trailing: Icon(
              Icons.arrow_forward_ios_rounded,
              size: 16,
              color: palette.accent,
            ),
            onTap: () => _openSearchStep(_OnboardingStep.clubSearch),
          ),
        ],
      ),
    );
  }

  Widget _buildSearchStep(AppColorPalette palette) {
    final isClub = _step == _OnboardingStep.clubSearch;
    return Padding(
      key: ValueKey(isClub ? 'club-search' : 'athlete-search'),
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.lg,
        vertical: AppSpacing.md,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              SoftGlassPanel(
                tier: GlassTier.subtle,
                shape: BoxShape.circle,
                width: 40,
                height: 40,
                padding: EdgeInsets.zero,
                child: Material(
                  color: Colors.transparent,
                  child: InkWell(
                    customBorder: const CircleBorder(),
                    onTap: () {
                      if (widget.startWithAthleteSearch &&
                          !isClub &&
                          Navigator.of(context).canPop()) {
                        Navigator.of(context).pop();
                      } else {
                        setState(() => _step = _OnboardingStep.roleSelection);
                      }
                    },
                    child: Icon(
                      Icons.arrow_back_ios_new_rounded,
                      size: 18,
                      color: palette.textPrimary,
                    ),
                  ),
                ),
              ),
              const SizedBox(width: AppSpacing.md),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      isClub ? 'Kulüp Seç' : 'Sporcu Seç',
                      style: TextStyle(
                        fontFamily: AppTextStyles.displayFontFamily,
                        fontFamilyFallback: AppTextStyles.fontFamilyFallback,
                        fontSize: 20,
                        fontWeight: FontWeight.w700,
                        letterSpacing: -0.3,
                        color: palette.textPrimary,
                      ),
                    ),
                    Text(
                      isClub
                          ? 'Kulüp adı ile kulüp arayın'
                          : 'Ad veya soyad ile sporcu arayın',
                      style: AppTextStyles.categorySeries.copyWith(
                        color: palette.textSecondary,
                      ),
                    ),
                  ],
                ),
              ),
              if (isClub)
                SoftGlassPanel(
                  tier: GlassTier.subtle,
                  borderRadius: AppRadius.full,
                  padding: EdgeInsets.zero,
                  child: Material(
                    color: Colors.transparent,
                    child: InkWell(
                      key: const Key('onboarding_club_map_button'),
                      borderRadius: AppRadius.full,
                      onTap: () {
                        Navigator.of(context).push(
                          MaterialPageRoute(
                            builder: (_) => ClubMapSearchScreen(
                              repository: widget.repository,
                            ),
                          ),
                        );
                      },
                      child: Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 12,
                          vertical: 8,
                        ),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Icon(
                              Icons.map_outlined,
                              size: 16,
                              color: palette.accent,
                            ),
                            const SizedBox(width: 5),
                            Text(
                              'Haritada Göster',
                              style: AppTextStyles.filterChip.copyWith(
                                color: palette.textPrimary,
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
                ),
            ],
          ),
          const SizedBox(height: AppSpacing.md),
          SoftGlassPanel(
            tier: GlassTier.subtle,
            padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md),
            borderRadius: AppRadius.large,
            child: TextField(
              key: Key(isClub
                  ? 'onboarding_club_search_field'
                  : 'onboarding_athlete_search_field'),
              controller: _searchController,
              focusNode: _searchFocusNode,
              onChanged: _onSearchChanged,
              textInputAction: TextInputAction.search,
              style: AppTextStyles.athleteName.copyWith(
                color: palette.textPrimary,
              ),
              decoration: InputDecoration(
                filled: false,
                border: InputBorder.none,
                enabledBorder: InputBorder.none,
                focusedBorder: InputBorder.none,
                hintText: isClub
                    ? 'Örn: Galatasaray (en az 2 harf)'
                    : 'Örn: Ahmet Yılmaz (en az 2 harf)',
                hintStyle: AppTextStyles.athleteName.copyWith(
                  color: palette.textMuted,
                ),
                icon: Icon(
                  Icons.search_rounded,
                  color: isClub ? palette.accent : palette.primary,
                ),
                suffixIcon: _searchController.text.isNotEmpty
                    ? IconButton(
                        icon: Icon(
                          Icons.close_rounded,
                          size: 18,
                          color: palette.textSecondary,
                        ),
                        onPressed: () {
                          _searchController.clear();
                          _onSearchChanged('');
                        },
                      )
                    : null,
              ),
            ),
          ),
          const SizedBox(height: AppSpacing.md),
          Expanded(
            child: _buildSearchResultsBody(palette),
          ),
        ],
      ),
    );
  }

  Widget _buildSearchResultsBody(AppColorPalette palette) {
    final isClub = _step == _OnboardingStep.clubSearch;
    if (_isSearching || _isSaving) {
      return const Center(child: CircularProgressIndicator());
    }

    if (_searchError != null) {
      return EmptyStateWidget(
        icon: Icons.wifi_off_rounded,
        title: 'Arama Başarısız',
        message: _searchError!,
        actionText: 'Tekrar Dene',
        onAction: () {
          if (_lastQuery.length >= 2) {
            _performSearch(_lastQuery);
          }
        },
      );
    }

    if (_lastQuery.length < 2) {
      return EmptyStateWidget(
        icon: isClub ? Icons.groups_rounded : Icons.person_search_rounded,
        title: isClub ? 'Kulüp Arayın' : 'Sporcu Arayın',
        message: isClub
            ? 'Takip etmek istediğiniz kulübün adını yazmaya başlayın.'
            : 'Takip etmek istediğiniz sporcunun adını yazmaya başlayın.',
      );
    }

    final itemCount = isClub ? _clubResults.length : _athleteResults.length;
    if (itemCount == 0) {
      return EmptyStateWidget(
        icon: Icons.search_off_rounded,
        title: isClub ? 'Kulüp Bulunamadı' : 'Sporcu Bulunamadı',
        message: isClub
            ? 'Farklı bir kulüp adı ile tekrar deneyin.'
            : 'Farklı bir ad veya soyad ile tekrar deneyin.',
      );
    }

    return ListView.separated(
      keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
      padding: EdgeInsets.only(bottom: BottomPadding.of(context, minimum: AppSpacing.lg)),
      itemCount: itemCount,
      separatorBuilder: (_, __) => const SizedBox(height: AppSpacing.sm),
      itemBuilder: (context, index) {
        if (isClub) {
          return _buildClubResultCard(palette, _clubResults[index]);
        }
        return _buildAthleteResultCard(palette, _athleteResults[index]);
      },
    );
  }

  Widget _buildClubResultCard(AppColorPalette palette, ClubSearchItem club) {
    final displayName = StringUtils.toTitleCase(club.name);
    final subtitle = club.city != null && club.city!.isNotEmpty
        ? '${StringUtils.toTitleCase(club.city!)} · ${club.athleteCount} Sporcu'
        : '${club.athleteCount} Sporcu';

    return SoftGlassPanel(
      tier: GlassTier.card,
      borderRadius: AppRadius.large,
      padding: EdgeInsets.zero,
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          borderRadius: AppRadius.large,
          onTap: () => _selectClub(club),
          child: Padding(
            padding: const EdgeInsets.symmetric(
              horizontal: AppSpacing.md,
              vertical: AppSpacing.sm + 4,
            ),
            child: Row(
              children: [
                Container(
                  width: 42,
                  height: 42,
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    color: palette.accent.withAlpha(24),
                    shape: BoxShape.circle,
                    border: Border.all(
                      color: palette.accent.withAlpha(70),
                    ),
                  ),
                  child: Icon(
                    Icons.shield_rounded,
                    size: 20,
                    color: palette.accent,
                  ),
                ),
                const SizedBox(width: AppSpacing.md),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        displayName,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: AppTextStyles.athleteName.copyWith(
                          color: palette.textPrimary,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        subtitle,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: AppTextStyles.clubName.copyWith(
                          color: palette.textSecondary,
                        ),
                      ),
                    ],
                  ),
                ),
                const SizedBox(width: AppSpacing.xs),
                Icon(
                  Icons.chevron_right_rounded,
                  color: palette.textMuted,
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildAthleteResultCard(
      AppColorPalette palette, AthleteSearchItem athlete) {
    final displayName = StringUtils.formatAthleteName(athlete.name);
    final clubDisplay = athlete.clubName.trim().isNotEmpty
        ? StringUtils.toTitleCase(athlete.clubName)
        : 'Ferdi';
    final initials = _initialsFor(displayName);

    return SoftGlassPanel(
      tier: GlassTier.card,
      borderRadius: AppRadius.large,
      padding: EdgeInsets.zero,
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          borderRadius: AppRadius.large,
          onTap: () => _selectAthlete(athlete),
          child: Padding(
            padding: const EdgeInsets.symmetric(
              horizontal: AppSpacing.md,
              vertical: AppSpacing.sm + 4,
            ),
            child: Row(
              children: [
                Container(
                  width: 42,
                  height: 42,
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    color: palette.primary.withAlpha(24),
                    shape: BoxShape.circle,
                    border: Border.all(
                      color: palette.primary.withAlpha(70),
                    ),
                  ),
                  child: Text(
                    initials,
                    style: TextStyle(
                      fontFamily: AppTextStyles.displayFontFamily,
                      fontSize: 14,
                      fontWeight: FontWeight.w800,
                      color: palette.primary,
                    ),
                  ),
                ),
                const SizedBox(width: AppSpacing.md),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        displayName,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: AppTextStyles.athleteName.copyWith(
                          color: palette.textPrimary,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        clubDisplay,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: AppTextStyles.clubName.copyWith(
                          color: palette.textSecondary,
                        ),
                      ),
                    ],
                  ),
                ),
                if (athlete.birthYear != null) ...[
                  const SizedBox(width: AppSpacing.sm),
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 8,
                      vertical: 4,
                    ),
                    decoration: BoxDecoration(
                      color: palette.accentSoft,
                      borderRadius: AppRadius.small,
                    ),
                    child: Text(
                      '${athlete.birthYear}',
                      style: AppTextStyles.laneRank.copyWith(
                        fontSize: 12,
                        color: palette.textPrimary,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ),
                ],
                const SizedBox(width: AppSpacing.xs),
                Icon(
                  Icons.chevron_right_rounded,
                  color: palette.textMuted,
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  String _initialsFor(String name) {
    final parts =
        name.trim().split(RegExp(r'\s+')).where((p) => p.isNotEmpty).toList();
    if (parts.isEmpty) return '?';
    if (parts.length == 1) return parts.first.substring(0, 1).toUpperCase();
    return '${parts.first[0]}${parts.last[0]}'.toUpperCase();
  }
}

class _RoleChoiceCard extends StatelessWidget {
  final GlassTier tier;
  final IconData icon;
  final String title;
  final String description;
  final Color accentColor;
  final Widget? trailing;
  final VoidCallback onTap;

  const _RoleChoiceCard({
    super.key,
    required this.tier,
    required this.icon,
    required this.title,
    required this.description,
    required this.accentColor,
    this.trailing,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final palette = context.palette;

    return SoftGlassPanel(
      tier: tier,
      borderRadius: AppRadius.rounded,
      padding: EdgeInsets.zero,
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          borderRadius: AppRadius.rounded,
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.all(AppSpacing.lg),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Container(
                    width: 48,
                    height: 48,
                    decoration: BoxDecoration(
                      color: accentColor.withAlpha(24),
                      shape: BoxShape.circle,
                      border: Border.all(
                        color: accentColor.withAlpha(65),
                        width: 1.5,
                      ),
                    ),
                    child: Icon(icon, size: 24, color: accentColor),
                  ),
                  const SizedBox(width: AppSpacing.md),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          title,
                          style: AppTextStyles.raceTitle.copyWith(
                            fontFamily: AppTextStyles.displayFontFamily,
                            color: palette.textPrimary,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                        const SizedBox(height: 6),
                        Text(
                          description,
                          style: AppTextStyles.categorySeries.copyWith(
                            color: palette.textSecondary,
                            height: 1.4,
                          ),
                        ),
                      ],
                    ),
                  ),
                  if (trailing != null) ...[
                    const SizedBox(width: AppSpacing.sm),
                    Padding(
                      padding: const EdgeInsets.only(top: 12),
                      child: trailing!,
                    ),
                  ],
                ],
              ),
            ),
          ),
        ),
      );
  }
}
