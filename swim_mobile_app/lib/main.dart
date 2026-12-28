import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'core/components/friendly_error_view.dart';
import 'core/network/api_client.dart';
import 'core/services/favorite_athletes_service.dart';
import 'core/services/favorite_live_meets_service.dart';
import 'core/services/notification_service.dart';
import 'core/services/selected_athlete_service.dart';
import 'core/services/selected_club_service.dart';
import 'core/services/theme_service.dart';
import 'core/utils/bottom_navigation_reselect.dart';
import 'data/models/live_meet.dart';
import 'data/models/meet.dart';
import 'data/repositories/swim_repository.dart';
import 'features/home/athlete_home_screen.dart';
import 'features/home/home_screen.dart';
import 'features/live/live_screen.dart';
import 'features/favorites/favorites_screen.dart';
import 'features/onboarding/onboarding_screen.dart';
import 'features/splash/splash_screen.dart';
import 'shared/widgets/app_scaffold.dart';
import 'shared/widgets/command_palette_sheet.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  try {
    await SystemChrome.setEnabledSystemUIMode(SystemUiMode.edgeToEdge);
  } catch (_) {}

  // Global Tercihler, Tema, Kulüp, Seçili Sporcu ve Favori Sporcular Servisi
  await Future.wait([
    ThemeService.instance.init().catchError((_) {}),
    SelectedClubService.instance.init().catchError((_) {}),
    SelectedAthleteService.instance.init().catchError((_) {}),
    FavoriteAthletesService.instance.init().catchError((_) {}),
    FavoriteLiveMeetsService.instance.init().catchError((_) {}),
  ]);

  if (SelectedAthleteService.instance.hasSelectedAthlete &&
      SelectedClubService.instance.hasSelectedClub) {
    await SelectedClubService.instance.clearClub();
  }

  try {
    await NotificationService.instance.init(
      initialFavoriteMeetIds: FavoriteLiveMeetsService.instance.favoriteIds,
      initialFavoriteClubId: SelectedClubService.instance.clubId,
    );
  } catch (_) {}

  // Merkezi HTTP ve Veri Deposu
  final apiClient = ApiClient();
  final repository = SwimRepository(apiClient: apiClient);

  // Kulüp adı seçili ancak ID'si yoksa (örn. ClubSelectionSheet üzerinden seçildiyse)
  // arka planda kulüp ID'sini çözüp FCM topic aboneliğini tamamla.
  String? resolvingClubName;
  Future<void> resolveClubIdIfNeeded() async {
    final clubService = SelectedClubService.instance;
    final name = clubService.clubName?.trim();
    if (!clubService.hasSelectedClub ||
        clubService.clubId != null ||
        name == null ||
        name.isEmpty ||
        resolvingClubName == name) {
      return;
    }
    resolvingClubName = name;
    try {
      final results = await repository.searchClubs(q: name);
      if (clubService.clubName?.trim() != name || clubService.clubId != null) {
        return;
      }
      for (final item in results) {
        if (clubService.matches(item.name, item.id)) {
          await clubService.setClub(id: item.id, name: name);
          break;
        }
      }
    } catch (_) {
      // Ağ hatası varsa sessizce geç; bir sonraki açılışta tekrar denenir
    }
  }

  SelectedClubService.instance.addListener(() {
    unawaited(resolveClubIdIfNeeded());
  });
  unawaited(resolveClubIdIfNeeded());

  ErrorWidget.builder = (details) => FriendlyErrorView(details: details);
  runApp(SwimApp(repository: repository));
}

class SwimApp extends StatelessWidget {
  final SwimRepository repository;

  const SwimApp({super.key, required this.repository});

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: ThemeService.instance,
      builder: (context, _) {
        final themeService = ThemeService.instance;
        final platformDark =
            MediaQuery.platformBrightnessOf(context) == Brightness.dark;
        final isDark = themeService.themeMode == ThemeMode.dark ||
            (themeService.themeMode == ThemeMode.system && platformDark);
        return AnnotatedRegion<SystemUiOverlayStyle>(
          value: SystemUiOverlayStyle(
            statusBarColor: Colors.transparent,
            statusBarIconBrightness:
                isDark ? Brightness.light : Brightness.dark,
            statusBarBrightness: isDark ? Brightness.dark : Brightness.light,
            systemNavigationBarColor: Colors.transparent,
            systemNavigationBarIconBrightness:
                isDark ? Brightness.light : Brightness.dark,
          ),
          child: MaterialApp(
            title: 'KulvaR',
            debugShowCheckedModeBanner: false,
            theme: themeService.lightTheme,
            darkTheme: themeService.darkTheme,
            themeMode: themeService.themeMode,
            builder: (context, child) {
              final mq = MediaQuery.of(context);
              final maxScale = mq.size.width < 360
                  ? 1.1
                  : (mq.size.width < 400 ? 1.15 : 1.25);
              return MediaQuery(
                data: mq.copyWith(
                  textScaler: mq.textScaler.clamp(
                    minScaleFactor: 0.85,
                    maxScaleFactor: maxScale,
                  ),
                ),
                child: child ?? const SizedBox.shrink(),
              );
            },
            home: kIsWeb
                ? (SelectedAthleteService.instance.hasSelectedAthlete ||
                        SelectedClubService.instance.hasSelectedClub
                    ? MainNavigationContainer(repository: repository)
                    : OnboardingScreen(repository: repository))
                : SplashScreen(repository: repository),
          ),
        );
      },
    );
  }
}

class MainNavigationContainer extends StatefulWidget {
  final SwimRepository repository;

  const MainNavigationContainer({super.key, required this.repository});

  @override
  State<MainNavigationContainer> createState() => _MainNavigationContainerState();
}

class _MainNavigationContainerState extends State<MainNavigationContainer> {
  int _currentIndex = 0; // Ana Sayfa ile açılış
  late final List<GlobalKey<NavigatorState>> _navigatorKeys;
  final ValueNotifier<int?> _requestedLiveMeetId = ValueNotifier<int?>(null);
  final ValueNotifier<LiveMeetSummary?> _requestedLiveMeet =
      ValueNotifier<LiveMeetSummary?>(null);
  StreamSubscription<int>? _notificationTapSub;

  @override
  void initState() {
    super.initState();
    _navigatorKeys = [
      GlobalKey<NavigatorState>(),
      GlobalKey<NavigatorState>(),
      GlobalKey<NavigatorState>(),
    ];
    _notificationTapSub =
        NotificationService.instance.onLiveMeetTap.listen(_openLiveMeetInLiveTab);
    final pendingMeetId = NotificationService.instance.consumePendingLiveMeetId();
    if (pendingMeetId != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _openLiveMeetInLiveTab(pendingMeetId);
      });
    }
  }

  @override
  void dispose() {
    _notificationTapSub?.cancel();
    _requestedLiveMeetId.dispose();
    _requestedLiveMeet.dispose();
    super.dispose();
  }

  void _openLiveMeetInLiveTab(int liveMeetId) {
    if (_requestedLiveMeetId.value == liveMeetId) {
      _requestedLiveMeetId.value = null;
    }
    _requestedLiveMeetId.value = liveMeetId;
    if (_currentIndex != 1) {
      setState(() => _currentIndex = 1);
    }
    _navigatorKeys[1].currentState?.popUntil((route) => route.isFirst);
  }

  void _openMeetInLiveTab(MeetSummary meet) {
    final live = LiveMeetSummary.fromMeetSummary(meet);
    if (_requestedLiveMeet.value?.id == live.id &&
        _requestedLiveMeet.value?.meetId == live.meetId) {
      _requestedLiveMeet.value = null;
    }
    _requestedLiveMeet.value = live;
    if (_currentIndex != 1) {
      setState(() => _currentIndex = 1);
    }
    _navigatorKeys[1].currentState?.popUntil((route) => route.isFirst);
  }

  void _onNavigationChanged(int index) {
    if (index == _currentIndex) {
      final nav = _navigatorKeys[index].currentState;
      if (nav != null && nav.canPop()) {
        nav.popUntil((route) => route.isFirst);
      } else {
        BottomNavigationReselect.scrollToTopOrFocusSearch(index);
      }
    } else {
      setState(() => _currentIndex = index);
    }
  }

  Widget _buildTabNavigator(int index, Widget rootScreen) {
    return Navigator(
      key: _navigatorKeys[index],
      onGenerateRoute: (routeSettings) {
        return MaterialPageRoute(
          builder: (context) => rootScreen,
          settings: routeSettings,
        );
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    CommandPaletteRegistry.instance.configure(
      repository: widget.repository,
      onSelectTab: _onNavigationChanged,
      currentTabIndex: _currentIndex,
    );
    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, result) {
        if (didPop) return;
        final currentNavigator = _navigatorKeys[_currentIndex].currentState;
        if (currentNavigator != null && currentNavigator.canPop()) {
          currentNavigator.pop();
        } else if (_currentIndex != 0) {
          setState(() => _currentIndex = 0);
        } else {
          SystemNavigator.pop();
        }
      },
      child: AppScaffold(
        currentIndex: _currentIndex,
        onNavigationChanged: _onNavigationChanged,
        screens: [
          _buildTabNavigator(
            0,
            SelectedAthleteService.instance.hasSelectedAthlete
                ? AthleteHomeScreen(repository: widget.repository)
                : HomeScreen(
                    repository: widget.repository,
                    onOpenLiveMeet: _openLiveMeetInLiveTab,
                    onOpenMeetInLive: _openMeetInLiveTab,
                  ),
          ),
          _buildTabNavigator(
            1,
            LiveScreen(
              repository: widget.repository,
              selectedMeetIdListenable: _requestedLiveMeetId,
              selectedMeetListenable: _requestedLiveMeet,
              isActive: _currentIndex == 1,
            ),
          ),
          _buildTabNavigator(2, FavoritesScreen(repository: widget.repository)),
        ],
      ),
    );
  }
}
