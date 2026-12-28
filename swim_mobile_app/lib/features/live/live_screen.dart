import 'dart:async';

import 'package:flutter/foundation.dart';
import '../../core/utils/haptics_helper.dart';
import '../../core/utils/ui_essentials.dart';
import 'package:flutter/material.dart';

import '../../core/components/ambient_canvas.dart';
import '../../core/components/app_bottom_sheet.dart';
import '../../core/components/empty_state_widget.dart';
import '../../core/components/soft_glass_panel.dart';
import '../../core/services/favorite_athletes_service.dart';
import '../../core/services/favorite_live_meets_service.dart';
import '../../core/services/live_sse_service.dart';
import '../../core/services/notification_service.dart';
import '../../core/services/selected_athlete_service.dart';
import '../../core/services/selected_club_service.dart';
import '../../core/theme/tokens/tokens.dart';
import '../../core/utils/baraj_matcher.dart';
import '../../core/utils/bottom_navigation_reselect.dart';
import '../../core/utils/responsive.dart';
import '../../core/utils/string_utils.dart';
import '../../core/utils/swim_time_formatter.dart';
import '../../data/models/baraj_rule.dart';
import '../../data/repositories/swim_repository.dart';
import '../../data/models/live_meet.dart';
import '../../data/models/meet.dart';
import '../../data/models/race_result.dart';
import '../../shared/widgets/baraj_event_selector.dart';
import '../../shared/widgets/brand_header_bar.dart';
import '../../shared/widgets/live_event_header.dart';
import '../../shared/widgets/live_result_row.dart';
import '../../shared/widgets/modern_filter_chips.dart';
import '../../shared/widgets/modern_segmented_tab_bar.dart';
import '../athletes/athlete_profile_screen.dart';
import '../meets/meet_club_cards_screen.dart';
import 'live_race_results_screen.dart';

/// TYF Yüzme Sonuçları — Canlı Müsabakalar Ekranı
/// Tarih zaman çizelgesi + odak merkezli (fisheye) kaydırma efekti.
class LiveScreen extends StatefulWidget {
  final SwimRepository repository;
  final ValueListenable<int?>? selectedMeetIdListenable;
  final ValueListenable<LiveMeetSummary?>? selectedMeetListenable;
  final bool isActive;
  final LiveMeetSummary? initialMeet;
  final bool showBack;

  const LiveScreen({
    super.key,
    required this.repository,
    this.selectedMeetIdListenable,
    this.selectedMeetListenable,
    this.isActive = true,
    this.initialMeet,
    this.showBack = false,
  });

  @override
  State<LiveScreen> createState() => _LiveScreenState();
}

// ---------------------------------------------------------------------------
// Yardımcı veri tipleri
// ---------------------------------------------------------------------------

class _MeetStatus {
  final bool completed;
  final bool live;
  final bool future;
  final double ratio;
  final int percent;
  final int total;
  final int processed;

  const _MeetStatus({
    required this.completed,
    required this.live,
    required this.future,
    required this.ratio,
    required this.percent,
    required this.total,
    required this.processed,
  });
}

// ---------------------------------------------------------------------------
// Ekran durumu
// ---------------------------------------------------------------------------

class _LiveScreenState extends State<LiveScreen>
    with WidgetsBindingObserver, SingleTickerProviderStateMixin {
  bool _isLoading = true;
  bool _isAppResumed = true;
  String? _errorMessage;
  List<LiveMeetSummary> _liveMeets = [];
  int? _selectedStoryMeetId;
  bool _storiesExpanded = true;
  bool _isFeedLoading = false;
  LiveFeedResponse? _selectedFeed;
  final Map<int, LiveFeedResponse> _feedCache = {};
  final Map<int, MeetParticipants> _participantsCache = {};
  final Map<int, String> _computedMeetAgeRanges = {};
  List<BarajEventOption> _barajEvents = [];
  bool _isLoadingBarajEvents = false;
  BarajEventOption? _selectedBarajEvent;
  List<BarajRule> _selectedBarajRules = [];
  bool _isLoadingBarajRules = false;
  String _selectedGender = 'Tümü';
  bool _showAllEvents = false;
  Timer? _autoRefreshTimer;
  LiveSseClient? _sseClient;
  StreamSubscription<LiveSseEvent>? _sseSub;

  late final TabController _feedTabController;

  @override
  void initState() {
    super.initState();
    _feedTabController = TabController(length: 3, vsync: this);
    WidgetsBinding.instance.addObserver(this);
    FavoriteLiveMeetsService.instance.addListener(_onFavoriteLiveMeetsChanged);
    SelectedAthleteService.instance.addListener(_onProfileOrClubChanged);
    SelectedClubService.instance.addListener(_onProfileOrClubChanged);
    FavoriteAthletesService.instance.addListener(_onClubOrFavoritesChanged);
    widget.selectedMeetIdListenable?.addListener(_onRequestedMeetIdChanged);
    widget.selectedMeetListenable?.addListener(_onRequestedMeetChanged);
    _autoRefreshTimer = Timer.periodic(
      const Duration(seconds: 30),
      (_) => _autoRefreshSelectedFeed(),
    );
    _sseClient = LiveSseClient();
    _sseSub = _sseClient!.stream.listen((ev) {
      if ((ev.event != 'result_update' && ev.event != 'baraj_update') ||
          !mounted ||
          !_isAppResumed) {
        return;
      }
      final evMeetId = ev.data['meet_id'];
      final rawVer = ev.data['version'];
      final sseVersion =
          rawVer is int ? rawVer : int.tryParse(rawVer?.toString() ?? '');
      if (_selectedStoryMeetId != null &&
          (evMeetId == null || evMeetId == _selectedStoryMeetId)) {
        _loadSelectedFeed(
          _selectedStoryMeetId!,
          forceRefresh: true,
          silent: true,
          cacheVersion: sseVersion,
        );
      }
    });
    _sseClient!.connect();
    if (widget.initialMeet != null) {
      _liveMeets = [widget.initialMeet!];
      _selectedStoryMeetId = widget.initialMeet!.id;
      _isLoading = false;
      _loadSelectedFeed(widget.initialMeet!.id);
    } else {
      _loadLiveMeets();
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _isAppResumed = state == AppLifecycleState.resumed;
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _autoRefreshTimer?.cancel();
    _sseSub?.cancel();
    _sseClient?.dispose();
    widget.selectedMeetListenable?.removeListener(_onRequestedMeetChanged);
    widget.selectedMeetIdListenable?.removeListener(_onRequestedMeetIdChanged);
    FavoriteLiveMeetsService.instance
        .removeListener(_onFavoriteLiveMeetsChanged);
    SelectedAthleteService.instance.removeListener(_onProfileOrClubChanged);
    SelectedClubService.instance.removeListener(_onProfileOrClubChanged);
    FavoriteAthletesService.instance.removeListener(_onClubOrFavoritesChanged);
    _feedTabController.dispose();
    super.dispose();
  }

  void _onProfileOrClubChanged() {
    if (!mounted) return;
    _feedCache.clear();
    _selectedFeed = null;
    _selectedStoryMeetId = null;
    _loadLiveMeets();
  }

  void _onClubOrFavoritesChanged() {
    if (!mounted) return;
    _feedCache.clear();
    setState(() {});
    if (_selectedStoryMeetId != null) {
      _loadSelectedFeed(_selectedStoryMeetId!, forceRefresh: true, silent: true);
    }
  }

  void _onFavoriteLiveMeetsChanged() {
    if (!mounted) return;
    setState(() {
      _liveMeets =
          FavoriteLiveMeetsService.instance.sortWithFavoritesFirst(_liveMeets);
    });
  }

  void _onRequestedMeetIdChanged() {
    final requestedId = widget.selectedMeetIdListenable?.value;
    if (requestedId == null || !mounted) return;
    final match = _liveMeets.where((m) => m.id == requestedId).firstOrNull;
    if (match != null) {
      _selectStoryMeet(match);
    }
  }

  void _onRequestedMeetChanged() {
    final requestedMeet = widget.selectedMeetListenable?.value;
    if (requestedMeet == null || !mounted || _isLoading) return;
    _selectOrInsertMeet(requestedMeet);
  }

  LiveMeetSummary? _findMatchingMeet(
    List<LiveMeetSummary> meets,
    LiveMeetSummary target,
  ) {
    return meets.where((m) {
      if (target.id > 0 && m.id == target.id) return true;
      if (target.meetId != null && m.meetId == target.meetId) return true;
      return m.id == target.id;
    }).firstOrNull;
  }

  void _selectOrInsertMeet(LiveMeetSummary requestedMeet) {
    final match = _findMatchingMeet(_liveMeets, requestedMeet);
    if (match != null) {
      _selectStoryMeet(match);
      return;
    }
    setState(() {
      _liveMeets = [requestedMeet, ..._liveMeets];
    });
    _selectStoryMeet(requestedMeet);
  }

  Future<void> _loadLiveMeets() async {
    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });
    try {
      await Future.wait([
        FavoriteLiveMeetsService.instance.init(),
        SelectedAthleteService.instance.init(),
        SelectedClubService.instance.init(),
        FavoriteAthletesService.instance.init(),
      ]);
      final athleteService = SelectedAthleteService.instance;
      final clubService = SelectedClubService.instance;
      final List<LiveMeetSummary> rawList;
      if (athleteService.hasSelectedAthlete &&
          athleteService.athleteId != null) {
        final allMeets = await widget.repository.getLiveMeets();
        rawList = await _filterMeetsForAthlete(
          allMeets,
          athleteService.athleteId!,
        );
      } else if (clubService.hasSelectedClub) {
        rawList = await widget.repository.getClubLiveMeets(
          clubId: clubService.clubId,
          clubName: clubService.clubName,
        );
      } else {
        rawList = await widget.repository.getLiveMeets();
      }
      final list =
          FavoriteLiveMeetsService.instance.sortWithFavoritesFirst(rawList);
      if (mounted) {
        final requestedMeet = widget.selectedMeetListenable?.value;
        final requestedId = widget.selectedMeetIdListenable?.value;
        LiveMeetSummary? initial;
        if (requestedMeet != null) {
          initial = _findMatchingMeet(list, requestedMeet);
          if (initial == null) {
            list.insert(0, requestedMeet);
            initial = requestedMeet;
          }
        }
        initial ??= requestedId == null
            ? null
            : list.where((m) => m.id == requestedId).firstOrNull;
        if (initial == null) {
          final favs = list.where(
            (m) => FavoriteLiveMeetsService.instance.isFavorite(m.id),
          );
          for (final m in favs) {
            if (_statusOf(m).live) {
              initial = m;
              break;
            }
          }
          initial ??= favs.firstOrNull;
        }
        if (initial == null) {
          for (final m in list) {
            if (_statusOf(m).live) {
              initial = m;
              break;
            }
          }
        }
        initial ??= list.isNotEmpty ? list.first : null;

        setState(() {
          _liveMeets = list;
          _isLoading = false;
          _selectedStoryMeetId = initial?.id;
        });
        if (initial != null) {
          _loadSelectedFeed(initial.id);
        }
        _prefetchMissingAgeRanges(list);
      }
    } catch (_) {
      if (mounted) {
        setState(() {
          _errorMessage = 'Canlı müsabakalar yüklenirken bir sorun oluştu.';
          _isLoading = false;
        });
      }
    }
  }

  Future<List<LiveMeetSummary>> _filterMeetsForAthlete(
    List<LiveMeetSummary> meets,
    int athleteId,
  ) async {
    if (meets.isEmpty) return [];
    final athleteName = SelectedAthleteService.instance.athleteName;
    final matches = await Future.wait(
      meets.map((m) async {
        try {
          if (m.id > 0) {
            final feed = await widget.repository.getLiveSummary(
              m.id,
              athleteName: athleteName,
              athleteIds: [athleteId],
            );
            return feed.results.any(_matchesActiveProfileResult) ? m : null;
          } else if (m.meetId != null) {
            final res = await widget.repository.getMeetResults(
              m.meetId!,
              athleteId: athleteId,
              page: 1,
            );
            return res.any(_matchesActiveProfileResult) ? m : null;
          }
        } catch (_) {}
        return null;
      }),
    );
    return matches.whereType<LiveMeetSummary>().toList();
  }

  void _selectStoryMeet(LiveMeetSummary meet) {
    if (_selectedStoryMeetId == meet.id) {
      if (_storiesExpanded) {
        setState(() => _storiesExpanded = false);
      }
      return;
    }
    setState(() {
      _selectedStoryMeetId = meet.id;
      _selectedFeed = _feedCache[meet.id];
      _storiesExpanded = false;
    });
    if (_feedTabController.index != 0) {
      _feedTabController.index = 0;
    }
    _loadSelectedFeed(meet.id);
  }

  Future<void> _autoRefreshSelectedFeed() async {
    final meetId = _selectedStoryMeetId;
    if (!mounted ||
        !widget.isActive ||
        !_isAppResumed ||
        meetId == null ||
        meetId <= 0 ||
        _isFeedLoading) {
      return;
    }
    final meet = _liveMeets.where((m) => m.id == meetId).firstOrNull;
    if (meet == null) return;
    final total = meet.resultListProgress.total;
    final processed = meet.resultListProgress.processed;
    if (total > 0 && processed >= total) return;
    await _loadSelectedFeed(meetId, forceRefresh: true, silent: true);
  }

  Future<void> _prefetchMissingAgeRanges(List<LiveMeetSummary> meets) async {
    final missing = meets
        .where((m) =>
            (m.ageRange == null || m.ageRange!.trim().isEmpty) &&
            m.meetId != null &&
            !_computedMeetAgeRanges.containsKey(m.id))
        .take(12)
        .toList();
    if (missing.isEmpty) return;

    final currentYear = DateTime.now().year;
    final computedUpdates = <int, String>{};
    await Future.wait(
      missing.map((m) async {
        try {
          final participants =
              await widget.repository.getMeetParticipants(m.meetId!);
          _participantsCache[m.meetId!] = participants;
          final isoMatch = RegExp(r'(\d{4})').firstMatch(m.date);
          final meetYear = int.tryParse(isoMatch?.group(1) ?? '') ?? currentYear;
          final ages = participants.athletes
              .map((a) => a.birthYear)
              .whereType<int>()
              .where((by) => by > 1900 && by < meetYear)
              .map((by) => meetYear - by)
              .where((age) => age > 0 && age < 100)
              .toList();
          if (ages.isNotEmpty) {
            final counts = <int, int>{};
            for (final age in ages) {
              counts[age] = (counts[age] ?? 0) + 1;
            }
            final total = ages.length;
            final threshold =
                total < 10 ? 1 : (total * 0.03).floor().clamp(3, total);
            var valid = counts.entries
                .where((e) => e.value >= threshold)
                .map((e) => e.key)
                .toList();
            if (valid.isEmpty) valid = counts.keys.toList();
            valid.sort();
            final label = valid.first == valid.last
                ? '${valid.first} Yaş'
                : '${valid.first}–${valid.last} Yaş';
            computedUpdates[m.id] = label;
          }
        } catch (_) {
          // Katılımcı listesi alınamazsa sessizce atla
        }
      }),
    );
    if (computedUpdates.isNotEmpty && mounted) {
      setState(() {
        _computedMeetAgeRanges.addAll(computedUpdates);
      });
    }
  }

  Future<void> _loadSelectedFeed(
    int liveMeetId, {
    bool forceRefresh = false,
    bool silent = false,
    int? cacheVersion,
  }) async {
    if (!forceRefresh && _feedCache.containsKey(liveMeetId)) {
      if (mounted && _selectedStoryMeetId == liveMeetId) {
        setState(() {
          _selectedFeed = _feedCache[liveMeetId];
          _isFeedLoading = false;
        });
      }
      return;
    }
    if (!silent && mounted) {
      setState(() => _isFeedLoading = true);
    }
    try {
      final LiveFeedResponse feed;
      final meet = _liveMeets.where((m) => m.id == liveMeetId).firstOrNull;
      if (meet?.meetId != null && !_participantsCache.containsKey(meet!.meetId!)) {
        widget.repository.getMeetParticipants(meet.meetId!).then((p) {
          if (mounted) {
            setState(() {
              _participantsCache[meet.meetId!] = p;
            });
          }
        }).catchError((_) {});
      }
      if (meet != null && meet.id <= 0 && meet.meetId != null) {
        final selectedAthleteId = SelectedAthleteService.instance.athleteId;
        var selectedClubId = SelectedClubService.instance.clubId;
        if (selectedClubId == null &&
            SelectedClubService.instance.hasSelectedClub) {
          final cachedP = _participantsCache[meet.meetId!] ??
              await widget.repository
                  .getMeetParticipants(meet.meetId!)
                  .catchError((_) => MeetParticipants(
                      meetId: meet.meetId!, clubs: [], athletes: []));
          _participantsCache[meet.meetId!] = cachedP;
          for (final c in cachedP.clubs) {
            if (SelectedClubService.instance.matches(c.name, c.id)) {
              selectedClubId = c.id;
              break;
            }
          }
        }
        final favIds = FavoriteAthletesService.instance.favoriteIds;

        Future<List<RaceResult>> fetchAllClubPages(int clubId) async {
          final collected = <RaceResult>[];
          for (var page = 1; page <= 6; page++) {
            final batch = await widget.repository.getMeetResults(
              meet.meetId!,
              clubId: clubId,
              page: page,
            );
            collected.addAll(batch);
            if (batch.length < 50) break;
          }
          return collected;
        }

        final extraFetches = <Future<List<RaceResult>>>[
          if (selectedAthleteId != null)
            widget.repository
                .getMeetResults(
                  meet.meetId!,
                  athleteId: selectedAthleteId,
                  page: 1,
                )
                .catchError((_) => <RaceResult>[]),
          if (selectedClubId != null)
            fetchAllClubPages(selectedClubId).catchError((_) => <RaceResult>[]),
          for (final favId in favIds)
            if (favId != selectedAthleteId)
              widget.repository
                  .getMeetResults(meet.meetId!, athleteId: favId, page: 1)
                  .catchError((_) => <RaceResult>[]),
        ];
        final responses = await Future.wait([
          widget.repository.getMeetDetail(meet.meetId!),
          widget.repository.getMeetResults(
            meet.meetId!,
            page: 1,
            summary: true,
          ),
          ...extraFetches,
        ]);
        final detail = responses[0] as MeetDetail;
        var results = List<RaceResult>.from(responses[1] as List<RaceResult>);
        final seenResultIds = results.map((r) => r.id).toSet();
        for (var i = 2; i < responses.length; i++) {
          for (final r in (responses[i] as List<RaceResult>)) {
            if (seenResultIds.add(r.id)) {
              results.add(r);
            }
          }
        }
        final mappedEvents = detail.events.map((e) {
          final lowerStatus = e.status.toLowerCase();
          final isDone = !e.isPending ||
              lowerStatus.contains('tamam') ||
              lowerStatus.contains('sonuc') ||
              lowerStatus.contains('sonuç');
          return LiveEventProgramItem(
            eventNo: e.eventNo,
            name: '${e.distance != null ? '${e.distance}m ' : ''}${e.strokeLabel}'
                .trim(),
            distance: e.distance,
            stroke: e.stroke,
            strokeLabel: e.strokeLabel,
            gender: e.gender,
            isPending: !isDone,
            status: e.status,
          );
        }).toList();

        // Eğer sunucu summary=1 desteklemiyorsa, ilk sayfada eksik kalan
        // tamamlanmış yarışların ilk sonuçlarını yarış bazında çek.
        if (results.isNotEmpty) {
          final coveredEvents =
              results.map((r) => r.eventNo.trim()).where((e) => e.isNotEmpty).toSet();
          final missingEvents = mappedEvents
              .where((ev) => !ev.isPending && !coveredEvents.contains(ev.eventNo.trim()))
              .toList();
          for (var i = 0; i < missingEvents.length; i += 6) {
            final chunk = missingEvents.skip(i).take(6).toList();
            final chunkResults = await Future.wait(
              chunk.map(
                (ev) => widget.repository
                    .getMeetResults(meet.meetId!, eventNo: ev.eventNo, page: 1)
                    .catchError((_) => <RaceResult>[]),
              ),
            );
            for (final list in chunkResults) {
              results.addAll(list.take(3));
            }
          }
        }

        feed = LiveFeedResponse(
          liveId: meet.id,
          status: 'TAMAMLANDI',
          events: mappedEvents,
          data: results,
        );
      } else {
        final selectedAthleteId = SelectedAthleteService.instance.athleteId;
        final favIds = FavoriteAthletesService.instance.favoriteIds;
        final athleteIds = <int>{
          if (selectedAthleteId != null) selectedAthleteId,
          ...favIds,
        }.toList();
        feed = await widget.repository.getLiveSummary(
          liveMeetId,
          clubId: SelectedClubService.instance.clubId,
          clubName: SelectedClubService.instance.clubName,
          athleteIds: athleteIds.isNotEmpty ? athleteIds : null,
          cacheVersion: cacheVersion,
        );
      }
      _feedCache[liveMeetId] = feed;
      if (mounted && _selectedStoryMeetId == liveMeetId) {
        setState(() {
          _selectedFeed = feed;
          _isFeedLoading = false;
        });
      }
    } catch (_) {
      if (!silent && mounted && _selectedStoryMeetId == liveMeetId) {
        setState(() => _isFeedLoading = false);
      }
    }
  }

  Future<void> _openBarajPicker() async {
    if (_barajEvents.isEmpty && !_isLoadingBarajEvents) {
      setState(() => _isLoadingBarajEvents = true);
      try {
        final resp = await widget.repository.getBarajlar();
        if (!mounted) return;
        setState(() {
          _barajEvents = resp.events;
          _isLoadingBarajEvents = false;
        });
      } catch (_) {
        if (!mounted) return;
        setState(() => _isLoadingBarajEvents = false);
        return;
      }
    }
    if (!mounted || _barajEvents.isEmpty) return;
    BarajEventSelector.showEventPickerSheet(
      context,
      events: _barajEvents,
      activeEvent: _selectedBarajEvent,
      onEventSelected: _selectBarajEvent,
    );
  }

  Future<void> _selectBarajEvent(BarajEventOption ev) async {
    setState(() {
      _selectedBarajEvent = ev;
      _isLoadingBarajRules = true;
    });
    try {
      final resp = await widget.repository.getBarajlar(
        eventId: ev.eventId,
        barajAdi: ev.eventId == null ? ev.barajAdi : null,
      );
      if (!mounted) return;
      setState(() {
        _selectedBarajRules = resp.rules;
        _isLoadingBarajRules = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _selectedBarajRules = [];
        _isLoadingBarajRules = false;
      });
    }
  }

  static const List<String> _trMonthsShort = [
    'Oca',
    'Şub',
    'Mar',
    'Nis',
    'May',
    'Haz',
    'Tem',
    'Ağu',
    'Eyl',
    'Eki',
    'Kas',
    'Ara',
  ];

  static String _formatBadgeStartDate(String rawDate, String fallbackName) {
    final trimmed = rawDate.trim();
    if (trimmed.isEmpty || trimmed == '-') {
      return _toTurkishTitleCase(fallbackName);
    }
    final isoMatch = RegExp(r'(\d{4})-(\d{2})-(\d{2})').firstMatch(trimmed);
    if (isoMatch != null) {
      final day = int.tryParse(isoMatch.group(3) ?? '') ?? 1;
      final month = int.tryParse(isoMatch.group(2) ?? '') ?? 1;
      final mAbbr =
          (month >= 1 && month <= 12) ? _trMonthsShort[month - 1] : '';
      return mAbbr.isNotEmpty ? '$day $mAbbr' : trimmed;
    }
    final dotMatch = RegExp(r'(\d{1,2})\.(\d{1,2})\.(\d{4})').firstMatch(trimmed);
    if (dotMatch != null) {
      final day = int.tryParse(dotMatch.group(1) ?? '') ?? 1;
      final month = int.tryParse(dotMatch.group(2) ?? '') ?? 1;
      final mAbbr =
          (month >= 1 && month <= 12) ? _trMonthsShort[month - 1] : '';
      return mAbbr.isNotEmpty ? '$day $mAbbr' : trimmed;
    }
    final textMatch = RegExp(
      r'^(\d{1,2})(?:\s*[-–]\s*\d{1,2})?\s+([A-Za-zÇĞİÖŞÜçğıöşü]+)',
    ).firstMatch(trimmed);
    if (textMatch != null) {
      final day = textMatch.group(1)!;
      final monthWord = textMatch.group(2)!;
      final shortMonth =
          monthWord.length >= 3 ? monthWord.substring(0, 3) : monthWord;
      return '$day $shortMonth';
    }
    return trimmed;
  }

  String? _extractBadgeAgeRange(LiveMeetSummary meet) {
    final apiRange = meet.ageRange?.trim() ?? '';
    if (apiRange.isNotEmpty) return apiRange;

    final computed = _computedMeetAgeRanges[meet.id];
    if (computed != null && computed.isNotEmpty) return computed;

    final cachedResults = _feedCache[meet.id]?.results;
    if (cachedResults != null && cachedResults.isNotEmpty) {
      final currentYear = DateTime.now().year;
      final ages = <int>[];
      for (final r in cachedResults) {
        if (r.age != null && r.age! > 0 && r.age! < 100) {
          ages.add(r.age!);
        } else if (r.birthYear != null && r.birthYear! > 1900) {
          final calc = currentYear - r.birthYear!;
          if (calc > 0 && calc < 100) ages.add(calc);
        }
      }
      if (ages.isNotEmpty) {
        ages.sort();
        final minA = ages.first;
        final maxA = ages.last;
        return minA == maxA ? '$minA Yaş' : '$minA–$maxA Yaş';
      }
    }

    final name = meet.name.trim();
    if (name.isEmpty) return null;

    final listMatch = RegExp(
      r'(\d{1,2}(?:\s*[-–,/]\s*\d{1,2})+)\s*yaş',
      caseSensitive: false,
    ).firstMatch(name);
    if (listMatch != null) {
      final nums = RegExp(r'\d{1,2}')
          .allMatches(listMatch.group(1)!)
          .map((m) => int.tryParse(m.group(0)!))
          .whereType<int>()
          .toList()
        ..sort();
      if (nums.isNotEmpty) {
        return nums.first == nums.last
            ? '${nums.first} Yaş'
            : '${nums.first}–${nums.last} Yaş';
      }
    }

    final plusMatch = RegExp(
      r'(\d{1,2}\s*\+)\s*yaş',
      caseSensitive: false,
    ).firstMatch(name);
    if (plusMatch != null) {
      return '${plusMatch.group(1)!.replaceAll(' ', '')} Yaş';
    }

    final singleMatch = RegExp(
      r'(\d{1,2})\s*yaş',
      caseSensitive: false,
    ).firstMatch(name);
    if (singleMatch != null) {
      return '${singleMatch.group(1)} Yaş';
    }

    return null;
  }

  static String _toTurkishTitleCase(String input) {
    final trimmed = input.trim();
    if (trimmed.isEmpty) return trimmed;
    return StringUtils.toTitleCase(trimmed);
  }

  static String _formatAthleteName(String raw) {
    return StringUtils.formatAthleteName(raw);
  }

  static bool _isFutureDate(String rawDate) {
    final trimmed = rawDate.trim();
    DateTime? parsed;
    final iso = RegExp(r'^(\d{4})-(\d{2})-(\d{2})').firstMatch(trimmed);
    if (iso != null) {
      parsed = DateTime.tryParse(
        '${iso.group(1)}-${iso.group(2)}-${iso.group(3)}',
      );
    } else {
      final dot =
          RegExp(r'^(\d{1,2})\.(\d{1,2})\.(\d{4})').firstMatch(trimmed);
      if (dot != null) {
        final d = int.tryParse(dot.group(1)!);
        final m = int.tryParse(dot.group(2)!);
        final y = int.tryParse(dot.group(3)!);
        if (d != null && m != null && y != null) {
          parsed = DateTime(y, m, d);
        }
      }
    }
    if (parsed == null) return false;
    final now = DateTime.now();
    final today = DateTime(now.year, now.month, now.day);
    return parsed.isAfter(today);
  }

  _MeetStatus _statusOf(LiveMeetSummary meet) {
    final total = meet.resultListProgress.total;
    final processed = meet.resultListProgress.processed;
    final ratio = total > 0 ? (processed / total).clamp(0.0, 1.0) : 0.0;
    final percent = (ratio * 100).round().clamp(0, 100);
    final s = meet.status.toLowerCase();
    final completed =
        (total > 0 && percent >= 100) || (total == 0 && s.contains('tamam'));
    final live = !completed &&
        (s.contains('canl') ||
            s.contains('isleniyor') ||
            s.contains('devam') ||
            s.contains('live'));
    final future = !completed && !live && _isFutureDate(meet.date);
    return _MeetStatus(
      completed: completed,
      live: live,
      future: future,
      ratio: ratio,
      percent: percent,
      total: total,
      processed: processed,
    );
  }

  Color _statusColor(AppColorPalette palette, _MeetStatus st) {
    if (st.live) return palette.statusLive;
    if (st.completed) return palette.primary;
    if (st.future) return const Color(0xFF5B7C99);
    return palette.gold;
  }

  @override
  Widget build(BuildContext context) {
    final meets = _liveMeets;
    final palette = context.palette;

    return AmbientBackground(
      artStyle: AmbientArtStyle.none,
      child: Scaffold(
        backgroundColor: Colors.transparent,
        body: SafeArea(
          bottom: false,
          child: _isLoading
                    ? _buildLoadingSkeleton()
                    : _errorMessage != null && _liveMeets.isEmpty
                        ? Center(
                            child: EmptyStateWidget(
                              title: 'Bağlantı Hatası',
                              message: _errorMessage!,
                              icon: Icons.cloud_off_outlined,
                              actionText: 'Tekrar Dene',
                              onAction: _loadLiveMeets,
                            ),
                          )
                        : Padding(
                            padding: const EdgeInsets.fromLTRB(14, 10, 14, 0),
                            child: _buildFixedLayoutBody(palette, meets),
                          ),
        ),
      ),
    );
  }

  /// Yükleme iskeleti (spinner yok). İstersen AppSkeleton.card ile değiştir.
  Widget _buildLoadingSkeleton() {
    final palette = context.palette;
    final bar = palette.textSecondary.withValues(alpha: 0.14);
    return ListView(
      physics: const NeverScrollableScrollPhysics(),
      padding: const EdgeInsets.fromLTRB(20, 8, 20, 24),
      children: [
        for (int i = 0; i < 4; i++)
          Padding(
            padding: const EdgeInsets.only(bottom: 12),
            child: SoftGlassPanel(
              level: 2,
              height: 92,
              borderRadius: BorderRadius.circular(18),
              padding: const EdgeInsets.all(14),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Container(
                    width: 120,
                    height: 14,
                    decoration: BoxDecoration(
                      color: bar,
                      borderRadius: BorderRadius.circular(7),
                    ),
                  ),
                  const SizedBox(height: 10),
                  Container(
                    width: double.infinity,
                    height: 10,
                    decoration: BoxDecoration(
                      color: bar,
                      borderRadius: BorderRadius.circular(5),
                    ),
                  ),
                  const SizedBox(height: 8),
                  Container(
                    width: 180,
                    height: 10,
                    decoration: BoxDecoration(
                      color: bar,
                      borderRadius: BorderRadius.circular(5),
                    ),
                  ),
                ],
              ),
            ),
          ),
      ],
    );
  }

  Widget _buildFixedLayoutBody(
    AppColorPalette palette,
    List<LiveMeetSummary> meets,
  ) {
    if (meets.isEmpty) {
      final athleteService = SelectedAthleteService.instance;
      final clubService = SelectedClubService.instance;
      final emptyMsg = athleteService.hasSelectedAthlete
          ? '${StringUtils.formatAthleteName(athleteService.athleteName ?? '')} için aktif canlı müsabaka bulunamadı.'
          : clubService.hasSelectedClub
              ? '${StringUtils.toTitleCase(clubService.clubName ?? '')} için aktif canlı müsabaka bulunamadı.'
              : 'Filtre kriterlerinize uyan canlı yarış şu anda bulunmuyor.';

      return RefreshIndicator(
        color: palette.primary,
        onRefresh: _loadLiveMeets,
        child: ListView(
          physics: const AlwaysScrollableScrollPhysics(),
          padding: const EdgeInsets.only(top: 12),
          children: [
            EmptyStateWidget(
              title: 'Aktif Müsabaka Bulunamadı',
              message: emptyMsg,
              icon: Icons.pool_outlined,
            ),
          ],
        ),
      );
    }

    final selectedStoryMeet = meets.firstWhere(
      (m) => m.id == _selectedStoryMeetId,
      orElse: () => meets.first,
    );

    final isMasterDetail = context.isMasterDetail;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        BrandHeaderBar(
          subtitle: SelectedAthleteService.instance.hasSelectedAthlete
              ? 'Canlı Takip · ${StringUtils.formatAthleteName(SelectedAthleteService.instance.athleteName ?? '')}'
              : (SelectedClubService.instance.hasSelectedClub
                  ? 'Canlı Takip · ${StringUtils.toTitleCase(SelectedClubService.instance.clubName ?? '')}'
                  : 'Canlı Takip'),
          showBack: widget.showBack,
          padding: const EdgeInsets.fromLTRB(6, 0, 6, 6),
        ),
        if (isMasterDetail)
          Expanded(
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                SizedBox(
                  width: context.isExpanded ? 360 : 310,
                  child: _buildMasterMeetList(
                    palette,
                    meets,
                    selectedStoryMeet,
                  ),
                ),
                const SizedBox(width: 12),
                VerticalDivider(
                  width: 1,
                  thickness: 1,
                  color: palette.border,
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: _buildSelectedStoryFeedSection(
                    palette,
                    selectedStoryMeet,
                  ),
                ),
              ],
            ),
          )
        else ...[
          if (_storiesExpanded) ...[
            _buildMeetStoriesStrip(palette, meets, selectedStoryMeet),
            const SizedBox(height: 8),
          ],
          Expanded(
            child: _buildSelectedStoryFeedSection(palette, selectedStoryMeet),
          ),
        ],
      ],
    );
  }

  Widget _buildMasterMeetList(
    AppColorPalette palette,
    List<LiveMeetSummary> meets,
    LiveMeetSummary selected,
  ) {
    return ListView.separated(
      padding: EdgeInsets.only(bottom: BottomPadding.of(context, minimum: 24)),
      itemCount: meets.length,
      separatorBuilder: (_, __) => const SizedBox(height: 8),
      itemBuilder: (context, index) {
        final meet = meets[index];
        final st = _statusOf(meet);
        final isSelected = selected.id == meet.id;
        final statusColor = _statusColor(palette, st);
        final city = meet.city.trim().isNotEmpty
            ? StringUtils.toTitleCase(meet.city.trim())
            : 'Türkiye';
        final isFav = FavoriteLiveMeetsService.instance.isFavorite(meet.id);

        return Material(
          color: isSelected
              ? palette.primary.withValues(alpha: palette.isDark ? 0.16 : 0.10)
              : palette.surface,
          borderRadius: AppRadius.cardRadius,
          child: InkWell(
            borderRadius: AppRadius.cardRadius,
            onTap: () => _selectStoryMeet(meet),
            child: Container(
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                borderRadius: AppRadius.cardRadius,
                border: Border.all(
                  color: isSelected ? statusColor : palette.border,
                  width: isSelected ? 1.5 : 1.0,
                ),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Container(
                        width: 8,
                        height: 8,
                        decoration: BoxDecoration(
                          color: statusColor,
                          shape: BoxShape.circle,
                        ),
                      ),
                      const SizedBox(width: 6),
                      Expanded(
                        child: Text(
                          '$city · ${_formatBadgeStartDate(meet.date, meet.name)}',
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            fontFamily: AppTextStyles.fontFamily,
                            fontSize: 11.5,
                            fontWeight: FontWeight.w600,
                            color: palette.textSecondary,
                          ),
                        ),
                      ),
                      if (isFav)
                        Icon(
                          Icons.star_rounded,
                          size: 16,
                          color: palette.statusWarning,
                        ),
                    ],
                  ),
                  const SizedBox(height: 6),
                  Text(
                    StringUtils.toTitleCase(meet.name),
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontFamily: AppTextStyles.displayFontFamily,
                      fontSize: 13.5,
                      fontWeight: FontWeight.w700,
                      color: palette.textPrimary,
                      height: 1.25,
                    ),
                  ),
                ],
              ),
            ),
          ),
        );
      },
    );
  }

  Widget _buildMeetStoriesStrip(
    AppColorPalette palette,
    List<LiveMeetSummary> meets,
    LiveMeetSummary? selected,
  ) {
    final selectedIndex =
        selected == null ? 0 : meets.indexWhere((m) => m.id == selected.id);
    final activeDotIndex = selectedIndex < 0 ? 0 : selectedIndex;

    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        SizedBox(
          height: 82,
          child: ListView.builder(
            scrollDirection: Axis.horizontal,
            clipBehavior: Clip.none,
            itemCount: meets.length,
            itemBuilder: (context, index) {
              final meet = meets[index];
              final st = _statusOf(meet);
              final isSelected = selected?.id == meet.id;
              final city =
                  meet.city.trim().isNotEmpty ? meet.city.trim() : 'Türkiye';
              final initials = city.length >= 3
                  ? city.substring(0, 3).toUpperCase()
                  : city.toUpperCase();
              final statusColor = _statusColor(palette, st);

              return Padding(
                padding: EdgeInsets.only(
                  right: index == meets.length - 1 ? 0 : 10,
                ),
                child: _KheloLiveOnTapScale(
                  onTap: () => _selectStoryMeet(meet),
                  child: SizedBox(
                    width: 66,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.center,
                      children: [
                        Stack(
                          clipBehavior: Clip.none,
                          children: [
                            AnimatedContainer(
                              duration: const Duration(milliseconds: 180),
                              curve: Curves.easeOutCubic,
                              width: 44,
                              height: 44,
                              padding: const EdgeInsets.all(2.5),
                              decoration: BoxDecoration(
                                shape: BoxShape.circle,
                                color: palette.surface,
                                border: Border.all(
                                  color: isSelected
                                      ? statusColor
                                      : statusColor.withValues(alpha: 0.72),
                                  width: isSelected ? 2.2 : 1.5,
                                ),
                              ),
                              child: CircleAvatar(
                                backgroundColor: isSelected
                                    ? palette.surfaceContrast
                                    : statusColor.withValues(alpha: 0.16),
                                child: Text(
                                  initials,
                                  style: TextStyle(
                                    fontFamily: AppTextStyles.displayFontFamily,
                                    fontSize: 10.5,
                                    fontWeight: FontWeight.w800,
                                    color: isSelected
                                        ? palette.textOnContrast
                                        : palette.textPrimary,
                                  ),
                                ),
                              ),
                            ),
                            if (FavoriteLiveMeetsService.instance
                                .isFavorite(meet.id))
                              Positioned(
                                right: -1,
                                top: -1,
                                child: Container(
                                  width: 14,
                                  height: 14,
                                  decoration: BoxDecoration(
                                    color: palette.statusWarning,
                                    shape: BoxShape.circle,
                                    border: Border.all(
                                      color: palette.surface,
                                      width: 1.5,
                                    ),
                                  ),
                                  child: const Icon(
                                    Icons.star_rounded,
                                    size: 8.5,
                                    color: Colors.white,
                                  ),
                                ),
                              ),
                            if (st.live)
                              Positioned(
                                right: 0,
                                bottom: 0,
                                child: Container(
                                  width: 10,
                                  height: 10,
                                  decoration: BoxDecoration(
                                    color: palette.statusLive,
                                    shape: BoxShape.circle,
                                    border: Border.all(
                                      color: palette.surface,
                                      width: 1.5,
                                    ),
                                  ),
                                ),
                              ),
                          ],
                        ),
                        const SizedBox(height: 5),
                        Expanded(
                          child: Column(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Flexible(
                                child: FittedBox(
                                  fit: BoxFit.scaleDown,
                                  child: Text(
                                    _formatBadgeStartDate(meet.date, meet.name),
                                    maxLines: 1,
                                    softWrap: false,
                                    textAlign: TextAlign.center,
                                    style: TextStyle(
                                      fontFamily: AppTextStyles.fontFamily,
                                      fontSize: 10.5,
                                      fontWeight: isSelected
                                          ? FontWeight.w700
                                          : FontWeight.w600,
                                      height: 1.1,
                                      color: isSelected
                                          ? palette.textPrimary
                                          : palette.textSecondary,
                                      fontFeatures: const [
                                        FontFeature.tabularFigures(),
                                      ],
                                    ),
                                  ),
                                ),
                              ),
                              if (_extractBadgeAgeRange(meet) != null) ...[
                                const SizedBox(height: 1),
                                Flexible(
                                  child: FittedBox(
                                    fit: BoxFit.scaleDown,
                                    child: Text(
                                      _extractBadgeAgeRange(meet)!,
                                      maxLines: 1,
                                      softWrap: false,
                                      textAlign: TextAlign.center,
                                      style: TextStyle(
                                        fontFamily: AppTextStyles.fontFamily,
                                        fontSize: 9.5,
                                        fontWeight: FontWeight.w500,
                                        height: 1.1,
                                        color: palette.textSecondary,
                                        fontFeatures: const [
                                          FontFeature.tabularFigures(),
                                        ],
                                      ),
                                    ),
                                  ),
                                ),
                              ],
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              );
            },
          ),
        ),
        if (meets.length > 1) ...[
          const SizedBox(height: 4),
          Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              for (int i = 0; i < meets.length && i < 8; i++)
                AnimatedContainer(
                  duration: const Duration(milliseconds: 180),
                  margin: const EdgeInsets.symmetric(horizontal: 2.5),
                  width: i == activeDotIndex ? 14 : 4,
                  height: 4,
                  decoration: BoxDecoration(
                    color: i == activeDotIndex
                        ? palette.accent
                        : palette.border,
                    borderRadius: BorderRadius.circular(2),
                  ),
                ),
            ],
          ),
        ],
      ],
    );
  }

  Widget _buildSelectedStoryFeedSection(
    AppColorPalette palette,
    LiveMeetSummary meet,
  ) {
    final city = meet.city.trim().isNotEmpty ? meet.city.trim() : 'Türkiye';
    final feed =
        (_selectedFeed?.liveId == meet.id) ? _selectedFeed : _feedCache[meet.id];
    final events = feed?.events ?? const <LiveEventProgramItem>[];
    final results = feed?.data ?? const <RaceResult>[];

    final resultsByEvent = <String, List<RaceResult>>{};
    for (final r in results) {
      final eno = r.eventNo;
      if (eno.isEmpty) continue;
      final rRound = r.round?.trim();
      final key = (rRound != null && rRound.isNotEmpty) ? '$eno::$rRound' : eno;
      resultsByEvent.putIfAbsent(key, () => []).add(r);
      if (key != eno) {
        resultsByEvent.putIfAbsent(eno, () => []).add(r);
      }
    }

    final st = _statusOf(meet);
    final totalRaces = meet.resultListProgress.total > 0
        ? '${meet.resultListProgress.processed}/${meet.resultListProgress.total}'
        : '${events.length}';

    final onContrast = palette.textOnContrast;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Container(
          decoration: BoxDecoration(
            color: palette.surfaceContrast,
            borderRadius: BorderRadius.circular(14),
          ),
          padding: const EdgeInsets.fromLTRB(10, 7, 10, 7),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(
                    child: Container(
                      key: const ValueKey('selected_story_meet_header'),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text.rich(
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            TextSpan(
                              children: [
                                WidgetSpan(
                                  alignment: PlaceholderAlignment.middle,
                                  child: Padding(
                                    padding: const EdgeInsets.only(right: 3),
                                    child: Icon(
                                      Icons.location_on_rounded,
                                      size: 11,
                                      color: palette.primary,
                                    ),
                                  ),
                                ),
                                TextSpan(
                                  text: city,
                                  style: TextStyle(
                                    fontFamily: AppTextStyles.fontFamily,
                                    fontSize: 10,
                                    fontWeight: FontWeight.w700,
                                    color: palette.primary,
                                  ),
                                ),
                                if (meet.date.trim().isNotEmpty) ...[
                                  TextSpan(
                                    text: ' · ',
                                    style: TextStyle(
                                      fontFamily: AppTextStyles.fontFamily,
                                      fontSize: 10,
                                      fontWeight: FontWeight.w700,
                                      color: onContrast.withAlpha(140),
                                    ),
                                  ),
                                  WidgetSpan(
                                    alignment: PlaceholderAlignment.middle,
                                    child: Padding(
                                      padding: const EdgeInsets.only(right: 3),
                                      child: Icon(
                                        Icons.calendar_today_rounded,
                                        size: 10,
                                        color: onContrast.withAlpha(180),
                                      ),
                                    ),
                                  ),
                                  TextSpan(
                                    text: meet.date.trim(),
                                    style: TextStyle(
                                      fontFamily: AppTextStyles.fontFamily,
                                      fontSize: 10,
                                      fontWeight: FontWeight.w500,
                                      color: onContrast.withAlpha(185),
                                      fontFeatures: const [
                                        FontFeature.tabularFigures(),
                                      ],
                                    ),
                                  ),
                                ],
                              ],
                            ),
                          ),
                          const SizedBox(height: 2),
                          Text(
                            _toTurkishTitleCase(meet.name),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              fontFamily: AppTextStyles.displayFontFamily,
                              fontSize: 12.5,
                              fontWeight: FontWeight.w800,
                              height: 1.15,
                              color: onContrast,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                  const SizedBox(width: 6),
                  ListenableBuilder(
                    listenable: NotificationService.instance,
                    builder: (context, _) {
                      final notifService = NotificationService.instance;
                      final isEnabled = notifService.liveNotificationsEnabled &&
                          notifService.hasPermission;
                      return IconButton(
                        key: const ValueKey('live_notifications_toggle'),
                        onPressed: () async {
                          final next = !isEnabled;
                          final ok =
                              await notifService.setLiveNotificationsEnabled(
                            next,
                            favoriteMeetIds:
                                FavoriteLiveMeetsService.instance.favoriteIds,
                          );
                          if (!context.mounted) return;
                          final msg = !ok
                              ? 'Bildirim izni verilmedi. Ayarlardan izin verebilirsiniz.'
                              : next
                                  ? 'Favori canlı yarış bildirimleri açıldı.'
                                  : 'Canlı yarış bildirimleri kapatıldı.';
                          unawaited(HapticsHelper.light());
                          ScaffoldMessenger.of(context).showSnackBar(
                            SnackBar(
                              content: Text(msg),
                              duration: const Duration(seconds: 2),
                            ),
                          );
                        },
                        tooltip: isEnabled
                            ? 'Canlı yarış bildirimlerini kapat'
                            : 'Canlı yarış bildirimlerini aç',
                        padding: EdgeInsets.zero,
                        constraints: const BoxConstraints(
                          minWidth: 24,
                          minHeight: 24,
                        ),
                        icon: Icon(
                          isEnabled
                              ? Icons.notifications_active_rounded
                              : Icons.notifications_off_outlined,
                          size: 16,
                          color: isEnabled
                              ? palette.primary
                              : onContrast.withAlpha(165),
                        ),
                      );
                    },
                  ),
                  Builder(
                    builder: (context) {
                      final isFav =
                          FavoriteLiveMeetsService.instance.isFavorite(meet.id);
                      return IconButton(
                        key: ValueKey('favorite_live_meet_${meet.id}'),
                        onPressed: () => FavoriteLiveMeetsService.instance
                            .toggleFavorite(meet.id),
                        tooltip: isFav
                            ? 'Favorilerden çıkar'
                            : 'Favori canlı yarışa ekle',
                        padding: EdgeInsets.zero,
                        constraints: const BoxConstraints(
                          minWidth: 24,
                          minHeight: 24,
                        ),
                        icon: Icon(
                          isFav
                              ? Icons.star_rounded
                              : Icons.star_outline_rounded,
                          size: 17,
                          color: isFav
                              ? palette.statusWarning
                              : onContrast.withAlpha(185),
                        ),
                      );
                    },
                  ),
                  if (!context.isMasterDetail) ...[
                    const SizedBox(width: 4),
                    GestureDetector(
                      key: const ValueKey('change_live_meet_button'),
                      behavior: HitTestBehavior.opaque,
                      onTap: () =>
                          setState(() => _storiesExpanded = !_storiesExpanded),
                      child: Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 6,
                          vertical: 3,
                        ),
                        decoration: BoxDecoration(
                          color: onContrast.withAlpha(24),
                          borderRadius: BorderRadius.circular(7),
                        ),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Text(
                              'Değiştir',
                              style: TextStyle(
                                fontFamily: AppTextStyles.fontFamily,
                                fontSize: 10,
                                fontWeight: FontWeight.w700,
                                color: palette.primary,
                              ),
                            ),
                            const SizedBox(width: 1),
                            Icon(
                              _storiesExpanded
                                  ? Icons.keyboard_arrow_up_rounded
                                  : Icons.keyboard_arrow_down_rounded,
                              size: 13,
                              color: palette.primary,
                            ),
                          ],
                        ),
                      ),
                    ),
                  ],
                ],
              ),
              const SizedBox(height: 5),
              Divider(
                height: 1,
                thickness: 1,
                color: onContrast.withAlpha(32),
              ),
              const SizedBox(height: 4),
              Row(
                children: [
                  Expanded(
                    child: FittedBox(
                      fit: BoxFit.scaleDown,
                      alignment: Alignment.centerLeft,
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Container(
                            width: 6,
                            height: 6,
                            decoration: BoxDecoration(
                              color: _statusColor(palette, st),
                              shape: BoxShape.circle,
                            ),
                          ),
                          const SizedBox(width: 4),
                          Text(
                            st.live
                                ? 'Canlı'
                                : (st.completed
                                    ? 'Tamamlandı'
                                    : (st.future ? 'İleri Tarihli' : 'Bekliyor')),
                            style: TextStyle(
                              fontFamily: AppTextStyles.fontFamily,
                              fontSize: 10.5,
                              fontWeight: FontWeight.w700,
                              color: onContrast,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                  Expanded(
                    child: FittedBox(
                      fit: BoxFit.scaleDown,
                      child: Text(
                        'Yarış: $totalRaces',
                        style: TextStyle(
                          fontFamily: AppTextStyles.fontFamily,
                          fontSize: 10.5,
                          fontWeight: FontWeight.w600,
                          color: onContrast.withAlpha(190),
                          fontFeatures: const [FontFeature.tabularFigures()],
                        ),
                      ),
                    ),
                  ),
                  Expanded(
                    child: FittedBox(
                      fit: BoxFit.scaleDown,
                      alignment: Alignment.centerRight,
                      child: Text(
                        meet.totalAthletes > 0
                            ? 'Sporcu: ${meet.totalAthletes}'
                            : 'Şehir: $city',
                        style: TextStyle(
                          fontFamily: AppTextStyles.fontFamily,
                          fontSize: 10.5,
                          fontWeight: FontWeight.w600,
                          color: onContrast.withAlpha(190),
                          fontFeatures: const [FontFeature.tabularFigures()],
                        ),
                      ),
                    ),
                  ),
                ],
              ),
              if (meet.resultListProgress.total > 0) ...[
                const SizedBox(height: 4),
                ClipRRect(
                  borderRadius: BorderRadius.circular(4),
                  child: LinearProgressIndicator(
                    value: (meet.resultListProgress.processed /
                            meet.resultListProgress.total)
                        .clamp(0.0, 1.0),
                    minHeight: 3,
                    backgroundColor: onContrast.withAlpha(36),
                    valueColor: AlwaysStoppedAnimation<Color>(
                      _statusColor(palette, st),
                    ),
                  ),
                ),
              ],
              const SizedBox(height: 5),
              Row(
                children: [
                  Expanded(
                    child: GestureDetector(
                      key: const ValueKey('select_baraj_button'),
                      behavior: HitTestBehavior.opaque,
                      onTap: _openBarajPicker,
                      child: Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 7,
                          vertical: 3,
                        ),
                        decoration: BoxDecoration(
                          color: _selectedBarajEvent != null
                              ? palette.primary.withAlpha(36)
                              : onContrast.withAlpha(20),
                          borderRadius: BorderRadius.circular(7),
                        ),
                        child: Row(
                          children: [
                            Icon(
                              Icons.flag_outlined,
                              size: 12,
                              color: _selectedBarajEvent != null
                                  ? palette.primary
                                  : onContrast.withAlpha(190),
                            ),
                            const SizedBox(width: 4),
                            Expanded(
                              child: Text(
                                _selectedBarajEvent != null
                                    ? _selectedBarajEvent!.title
                                    : 'Baraj Seç',
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: TextStyle(
                                  fontFamily: AppTextStyles.fontFamily,
                                  fontSize: 10.5,
                                  fontWeight: _selectedBarajEvent != null
                                      ? FontWeight.w700
                                      : FontWeight.w600,
                                  color: _selectedBarajEvent != null
                                      ? palette.primary
                                      : onContrast.withAlpha(210),
                                ),
                              ),
                            ),
                            if (_isLoadingBarajEvents ||
                                _isLoadingBarajRules) ...[
                              const SizedBox(width: 4),
                              SizedBox(
                                width: 11,
                                height: 11,
                                child: CircularProgressIndicator(
                                  strokeWidth: 1.6,
                                  color: palette.primary,
                                ),
                              ),
                            ] else if (_selectedBarajEvent != null) ...[
                              const SizedBox(width: 4),
                              GestureDetector(
                                key: const ValueKey('clear_baraj_button'),
                                behavior: HitTestBehavior.opaque,
                                onTap: () {
                                  setState(() {
                                    _selectedBarajEvent = null;
                                    _selectedBarajRules = [];
                                  });
                                },
                                child: Icon(
                                  Icons.close_rounded,
                                  size: 14,
                                  color: palette.primary,
                                ),
                              ),
                            ] else ...[
                              Icon(
                                Icons.keyboard_arrow_down_rounded,
                                size: 15,
                                color: onContrast.withAlpha(180),
                              ),
                            ],
                          ],
                        ),
                      ),
                    ),
                  ),
                  if (SelectedClubService.instance.hasSelectedClub &&
                      !SelectedAthleteService.instance.hasSelectedAthlete &&
                      feed != null) ...[
                    const SizedBox(width: 6),
                    GestureDetector(
                      key: const ValueKey('club_summary_button'),
                      behavior: HitTestBehavior.opaque,
                      onTap: () => _showClubSummarySheet(palette, meet, feed),
                      child: Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 8,
                          vertical: 3,
                        ),
                        decoration: BoxDecoration(
                          color: palette.accent.withAlpha(38),
                          borderRadius: BorderRadius.circular(7),
                          border: Border.all(
                            color: palette.accent.withAlpha(80),
                            width: 1,
                          ),
                        ),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Icon(
                              Icons.analytics_outlined,
                              size: 12,
                              color: palette.accent,
                            ),
                            const SizedBox(width: 4),
                            Text(
                              'Kulüp Özeti',
                              style: TextStyle(
                                fontFamily: AppTextStyles.fontFamily,
                                fontSize: 10.5,
                                fontWeight: FontWeight.w700,
                                color: onContrast,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ],
                  if ((meet.meetId ?? 0) > 0) ...[
                    const SizedBox(width: 6),
                    GestureDetector(
                      key: const ValueKey('meet_club_cards_button'),
                      behavior: HitTestBehavior.opaque,
                      onTap: () {
                        Navigator.of(context).push(
                          MaterialPageRoute(
                            builder: (_) => MeetClubCardsScreen(
                              meetId: meet.meetId!,
                              meetName: meet.name,
                              repository: widget.repository,
                            ),
                          ),
                        );
                      },
                      child: Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 9,
                          vertical: 3,
                        ),
                        decoration: BoxDecoration(
                          color: palette.gold.withValues(alpha: 0.16),
                          borderRadius: BorderRadius.circular(7),
                          border: Border.all(
                            color: palette.gold.withValues(alpha: 0.45),
                          ),
                        ),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Icon(
                              Icons.workspace_premium_rounded,
                              size: 12,
                              color: palette.gold,
                            ),
                            const SizedBox(width: 4),
                            Text(
                              'Başarı Kartları',
                              style: AppTextStyles.badge.copyWith(
                                fontSize: 10.5,
                                fontWeight: FontWeight.w700,
                                color: onContrast,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ],
                ],
              ),
            ],
          ),
        ),
        const SizedBox(height: 8),
          if (_isFeedLoading && feed == null)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 12),
              child: LinearProgressIndicator(
                minHeight: 3,
                backgroundColor: palette.progressTrack,
                valueColor: AlwaysStoppedAnimation<Color>(palette.accent),
              ),
            )
          else if (events.isEmpty)
            GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTap: () => _loadSelectedFeed(meet.id, forceRefresh: true),
              child: Container(
                width: double.infinity,
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: palette.surfaceSecondary,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Row(
                  children: [
                    Icon(
                      Icons.pool_rounded,
                      size: 18,
                      color: palette.accent,
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Text(
                        'Seri programı & sonuçları görüntülemek için dokunun',
                        style: TextStyle(
                          fontFamily: AppTextStyles.fontFamily,
                          fontSize: 12.5,
                          fontWeight: FontWeight.w500,
                          color: palette.textSecondary,
                        ),
                      ),
                    ),
                    Icon(
                      Icons.chevron_right_rounded,
                      size: 18,
                      color: palette.textSecondary,
                    ),
                  ],
                ),
              ),
            )
          else ...[
            Expanded(
              child: Builder(
                builder: (context) {
                  bool isEventDone(LiveEventProgramItem e) =>
                      !e.isPending || e.status.toLowerCase().contains('sonu');
                  int parseEventOrder(LiveEventProgramItem e) =>
                      int.tryParse(
                        e.eventNo.replaceAll(RegExp(r'[^0-9]'), ''),
                      ) ??
                      0;

                  final hasProfileFilter =
                      SelectedAthleteService.instance.hasSelectedAthlete ||
                          SelectedClubService.instance.hasSelectedClub;
                  final filterByProfile = hasProfileFilter && !_showAllEvents;
                  final hasAnyMatchingResult = filterByProfile &&
                      results.any(_matchesActiveProfileResult);

                  bool matchesProfileFilter(LiveEventProgramItem e) {
                    if (!filterByProfile) return true;
                    if (widget.initialMeet != null && !hasAnyMatchingResult) {
                      return true;
                    }
                    final evRound = e.round?.trim();
                    final hasEvRound = evRound != null && evRound.isNotEmpty;
                    final evKey =
                        hasEvRound ? '${e.eventNo}::$evRound' : e.eventNo;
                    final evResults = hasEvRound
                        ? (resultsByEvent[evKey] ?? const <RaceResult>[])
                        : (resultsByEvent[e.eventNo] ?? const <RaceResult>[]);
                    return evResults.any(_matchesActiveProfileResult);
                  }

                  bool matchesGender(LiveEventProgramItem e) {
                    if (_selectedGender == 'Tümü') return true;
                    final g = (e.gender ?? '').trim().toLowerCase();
                    if (_selectedGender == 'Kadınlar') {
                      return g == 'k' ||
                          g == 'f' ||
                          g.contains('kadın') ||
                          g.contains('bayan');
                    }
                    if (_selectedGender == 'Erkekler') {
                      return g == 'e' || g == 'm' || g.contains('erkek');
                    }
                    return true;
                  }

                  final visibleEvents = events
                      .where((e) => matchesProfileFilter(e) && matchesGender(e))
                      .toList();

                  int roundSessionRank(LiveEventProgramItem e) {
                    final r = (e.round ?? '').trim().toLowerCase();
                    if (r == 'hızlı seri' ||
                        r == 'yarı final' ||
                        r == 'b final' ||
                        r == 'a final' ||
                        r == 'final' ||
                        r == 'swim-off') {
                      return 1;
                    }
                    return 0;
                  }

                  int comparePending(LiveEventProgramItem a, LiveEventProgramItem b) {
                    final dA = (a.day != null && a.day! > 0) ? a.day! : 999;
                    final dB = (b.day != null && b.day! > 0) ? b.day! : 999;
                    if (dA != dB) return dA.compareTo(dB);
                    final sCmp = roundSessionRank(a).compareTo(roundSessionRank(b));
                    if (sCmp != 0) return sCmp;
                    final oCmp = parseEventOrder(a).compareTo(parseEventOrder(b));
                    if (oCmp != 0) return oCmp;
                    return (a.round ?? '').compareTo(b.round ?? '');
                  }

                  int compareCompleted(LiveEventProgramItem a, LiveEventProgramItem b) {
                    final dA = (a.day != null && a.day! > 0) ? a.day! : 0;
                    final dB = (b.day != null && b.day! > 0) ? b.day! : 0;
                    if (dA != dB) return dB.compareTo(dA);
                    final sCmp = roundSessionRank(b).compareTo(roundSessionRank(a));
                    if (sCmp != 0) return sCmp;
                    final oCmp = parseEventOrder(b).compareTo(parseEventOrder(a));
                    if (oCmp != 0) return oCmp;
                    return (a.round ?? '').compareTo(b.round ?? '');
                  }

                  final completedEvents =
                      visibleEvents.where(isEventDone).toList()
                        ..sort(compareCompleted);
                  final pendingEvents =
                      visibleEvents.where((e) => !isEventDone(e)).toList()
                        ..sort(comparePending);

                  List<LiveEventProgramItem> eventsForTab(int tabIndex) {
                    if (tabIndex == 0) {
                      return [
                        if (completedEvents.isNotEmpty) completedEvents.first,
                        if (pendingEvents.isNotEmpty) pendingEvents.first,
                      ];
                    } else if (tabIndex == 1) {
                      return pendingEvents;
                    }
                    return completedEvents;
                  }

                  final tabs = [
                    const TabItemData(title: 'Son & Sıradaki'),
                    TabItemData(title: 'Beklenen (${pendingEvents.length})'),
                    TabItemData(
                      title: 'Sonuçlanan (${completedEvents.length})',
                    ),
                  ];

                  final filterChips = <FilterChipItem>[
                    const FilterChipItem(label: 'Tümü'),
                    const FilterChipItem(label: 'Kadınlar'),
                    const FilterChipItem(label: 'Erkekler'),
                  ];

                  return Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Padding(
                        padding: const EdgeInsets.only(bottom: 8),
                        child: Row(
                          children: [
                            Expanded(
                              child: ModernFilterChipBar(
                                chips: filterChips,
                                selectedChip: _selectedGender,
                                onSelected: (label) {
                                  setState(() => _selectedGender = label);
                                },
                              ),
                            ),
                            if (hasProfileFilter) ...[
                              const SizedBox(width: 8),
                              ModernFilterChip(
                                label: 'Tüm Yarışlar',
                                isSelected: _showAllEvents,
                                onTap: () {
                                  setState(
                                    () => _showAllEvents = !_showAllEvents,
                                  );
                                },
                              ),
                            ],
                          ],
                        ),
                      ),
                      Padding(
                        padding: const EdgeInsets.only(bottom: 8),
                        child: ModernSegmentedTabBar(
                          controller: _feedTabController,
                          tabs: tabs,
                          height: 44,
                        ),
                      ),
                      Expanded(
                        child: TabBarView(
                          controller: _feedTabController,
                          children: [
                            for (var pageIndex = 0; pageIndex < 3; pageIndex++)
                              Builder(
                                builder: (context) {
                                  final tabEvents = eventsForTab(pageIndex);
                                  final emptyMessage = SelectedAthleteService
                                          .instance.hasSelectedAthlete
                                      ? 'Seçili sporcu için bu sekmede yarış bulunmuyor.'
                                      : SelectedClubService
                                              .instance.hasSelectedClub
                                          ? 'Seçili kulüp için bu sekmede yarış bulunmuyor.'
                                          : pageIndex == 1
                                              ? 'Beklenen yarış bulunmuyor.'
                                              : pageIndex == 2
                                                  ? 'Henüz sonuçlanan yarış bulunmuyor.'
                                                  : 'Bu sekmede yarış bulunmuyor.';
                                  final listBottomPadding = 64 +
                                      16 +
                                      MediaQuery.paddingOf(context).bottom;

                                  return RefreshIndicator(
                                    color: palette.primary,
                                    onRefresh: () => _loadSelectedFeed(
                                      meet.id,
                                      forceRefresh: true,
                                    ),
                                    child: tabEvents.isEmpty
                                        ? ListView(
                                            controller: !widget.showBack
                                                ? BottomNavigationReselect.liveFeedScrollControllers[pageIndex]
                                                : null,
                                            physics:
                                                const AlwaysScrollableScrollPhysics(),
                                            padding: EdgeInsets.only(
                                              top: 12,
                                              bottom: listBottomPadding,
                                            ),
                                            children: [
                                              Padding(
                                                padding:
                                                    const EdgeInsets.symmetric(
                                                  horizontal: 8,
                                                  vertical: 16,
                                                ),
                                                child: Column(
                                                  crossAxisAlignment:
                                                      CrossAxisAlignment.start,
                                                  children: [
                                                    Text(
                                                      emptyMessage,
                                                      style: TextStyle(
                                                        fontSize: 13,
                                                        color:
                                                            palette.textMuted,
                                                      ),
                                                    ),
                                                    if (hasProfileFilter &&
                                                        !_showAllEvents) ...[
                                                      const SizedBox(
                                                          height: 10),
                                                      OutlinedButton.icon(
                                                        onPressed: () {
                                                          setState(() =>
                                                              _showAllEvents =
                                                                  true);
                                                        },
                                                        icon: const Icon(
                                                          Icons
                                                              .list_alt_rounded,
                                                          size: 16,
                                                        ),
                                                        label: const Text(
                                                          'Tüm Yarışları Göster',
                                                        ),
                                                      ),
                                                    ],
                                                  ],
                                                ),
                                              ),
                                            ],
                                          )
                                        : Builder(
                                            builder: (context) {
                                              final flatRows =
                                                  _buildGroupedTabRows(
                                                events: tabEvents,
                                                groupByDay: pageIndex != 0,
                                                descendingDays: pageIndex == 2,
                                              );
                                              return ListView.separated(
                                                controller: !widget.showBack
                                                    ? BottomNavigationReselect.liveFeedScrollControllers[pageIndex]
                                                    : null,
                                                physics:
                                                    const AlwaysScrollableScrollPhysics(),
                                                padding: EdgeInsets.only(
                                                  top: 2,
                                                  bottom: listBottomPadding,
                                                ),
                                                itemCount: flatRows.length,
                                                separatorBuilder: (_, __) =>
                                                    const SizedBox(height: 8),
                                                itemBuilder: (_, i) {
                                                  final row = flatRows[i];
                                                  if (row.isHeader) {
                                                    return _buildLiveDayHeader(
                                                      palette,
                                                      row.day,
                                                    );
                                                  }
                                                  final ev = row.event!;
                                                  final evRound = ev.round?.trim();
                                                  final hasEvRound = evRound != null && evRound.isNotEmpty;
                                                  final evKey = hasEvRound
                                                      ? '${ev.eventNo}::$evRound'
                                                      : ev.eventNo;
                                                  return _buildInlineEventFeedCard(
                                                    palette,
                                                    meet,
                                                    ev,
                                                    hasEvRound
                                                        ? (resultsByEvent[evKey] ?? const [])
                                                        : (resultsByEvent[ev.eventNo] ?? const []),
                                                    showDayChip: pageIndex == 0,
                                                    sectionTag: pageIndex == 0
                                                        ? ((ev.isPending &&
                                                                !ev.status
                                                                    .toLowerCase()
                                                                    .contains(
                                                                        'sonu'))
                                                            ? 'Başlayacak İlk Yarış'
                                                            : 'Sonuçlanan Son Yarış')
                                                        : null,
                                                  );
                                                },
                                              );
                                            },
                                          ),
                                  );
                                },
                              ),
                          ],
                        ),
                      ),
                    ],
                  );
                },
              ),
            ),
          ],
        ],
      );
  }

  List<({bool isHeader, int? day, LiveEventProgramItem? event})>
      _buildGroupedTabRows({
    required List<LiveEventProgramItem> events,
    required bool groupByDay,
    required bool descendingDays,
  }) {
    if (!groupByDay) {
      return [
        for (final ev in events) (isHeader: false, day: ev.day, event: ev),
      ];
    }

    final grouped = <int?, List<LiveEventProgramItem>>{};
    for (final ev in events) {
      final key = (ev.day != null && ev.day! > 0) ? ev.day : null;
      grouped.putIfAbsent(key, () => []).add(ev);
    }

    final hasDayHeaders = grouped.keys.any((d) => d != null);
    if (!hasDayHeaders) {
      return [
        for (final ev in events) (isHeader: false, day: ev.day, event: ev),
      ];
    }

    final sortedDays = grouped.keys.toList()
      ..sort((a, b) {
        if (a == null && b == null) return 0;
        if (a == null) return 1;
        if (b == null) return -1;
        return descendingDays ? b.compareTo(a) : a.compareTo(b);
      });

    final rows = <({bool isHeader, int? day, LiveEventProgramItem? event})>[];
    for (final day in sortedDays) {
      rows.add((isHeader: true, day: day, event: null));
      for (final ev in grouped[day]!) {
        rows.add((isHeader: false, day: day, event: ev));
      }
    }
    return rows;
  }

  Widget _buildLiveDayHeader(AppColorPalette palette, int? day) {
    return Container(
      margin: const EdgeInsets.only(top: 6, bottom: 2),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
      decoration: BoxDecoration(
        color: palette.primary.withValues(alpha: palette.isDark ? 0.18 : 0.10),
        borderRadius: BorderRadius.circular(10),
        border: Border.all(
          color: palette.primary.withValues(alpha: 0.28),
          width: 1,
        ),
      ),
      child: Row(
        children: [
          Icon(
            Icons.calendar_today_rounded,
            size: 13,
            color: palette.primary,
          ),
          const SizedBox(width: 7),
          Text(
            day != null ? '$day. Gün' : 'Diğer',
            style: TextStyle(
              fontFamily: AppTextStyles.fontFamily,
              fontSize: 12.5,
              fontWeight: FontWeight.w700,
              color: palette.primary,
            ),
          ),
        ],
      ),
    );
  }

  bool _matchesActiveProfileResult(RaceResult r) {
    final athleteService = SelectedAthleteService.instance;
    if (athleteService.hasSelectedAthlete) {
      final targetId = athleteService.athleteId;
      if (targetId != null && r.athleteId > 0) {
        return r.athleteId == targetId;
      }
      final targetName = athleteService.athleteName;
      if (targetName != null && targetName.trim().isNotEmpty) {
        return r.athleteName.trim().toLowerCase() ==
            targetName.trim().toLowerCase();
      }
      return false;
    }

    final isFavorite = r.athleteId > 0 &&
        FavoriteAthletesService.instance.isFavorite(r.athleteId);

    final clubService = SelectedClubService.instance;
    if (clubService.hasSelectedClub) {
      return clubService.matches(r.clubName, r.clubId) || isFavorite;
    }

    return isFavorite;
  }

  Widget _buildInlineEventFeedCard(
    AppColorPalette palette,
    LiveMeetSummary meet,
    LiveEventProgramItem event,
    List<RaceResult> eventResults, {
    String? sectionTag,
    bool showDayChip = true,
  }) {
    // Seçili sporcu veya kulüp varsa yalnızca eşleşen yarışçıları göster; yoksa favorileri göster.
    final displayedResults = <RaceResult>[];
    final seenKeys = <String>{};
    for (final r in eventResults) {
      if (!_matchesActiveProfileResult(r)) {
        continue;
      }
      final dedupKey = r.athleteId > 0
          ? 'id:${r.athleteId}'
          : 'name:${r.athleteName.trim().toLowerCase()}';
      if (seenKeys.add(dedupKey)) {
        displayedResults.add(r);
      }
    }

    final isDone = !event.isPending ||
        event.status.toLowerCase().contains('sonu');

    return Material(
      color: palette.surface,
      borderRadius: BorderRadius.circular(18),
      child: InkWell(
        borderRadius: BorderRadius.circular(18),
        onTap: () {
          LiveRaceResultsScreen.showSheet(
            context,
            live: meet,
            event: event,
            repository: widget.repository,
            selectedBarajName: _selectedBarajEvent?.title,
            selectedBarajRules: _selectedBarajRules,
          );
        },
        child: Container(
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(18),
            border: sectionTag == 'Başlayacak İlk Yarış'
                ? Border(
                    left: BorderSide(
                      color: palette.statusWarning,
                      width: 3.5,
                    ),
                  )
                : null,
            boxShadow: [
              BoxShadow(
                color: palette.textPrimary.withValues(alpha: 0.05),
                blurRadius: 16,
                offset: const Offset(0, 4),
              ),
            ],
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              if (sectionTag != null) ...[
                Container(
                  margin: const EdgeInsets.only(bottom: 8),
                  padding: const EdgeInsets.symmetric(
                    horizontal: 8,
                    vertical: 3,
                  ),
                  decoration: BoxDecoration(
                    color: (isDone
                            ? palette.statusSuccess
                            : palette.statusWarning)
                        .withValues(alpha: 0.14),
                    borderRadius: BorderRadius.circular(7),
                  ),
                  child: Text(
                    sectionTag,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 10.5,
                      fontWeight: FontWeight.w700,
                      color: isDone
                          ? palette.statusSuccess
                          : palette.statusWarning,
                    ),
                  ),
                ),
              ],
              LiveEventHeader(
                event: event,
                isDoneOverride: isDone,
                showDayChip: showDayChip,
              ),
            if (displayedResults.isNotEmpty) ...[
              const SizedBox(height: 6),
              for (final result in displayedResults)
                _buildInlineResultRow(
                  palette,
                  rankLabel: _formatInlineRankLabel(
                    result,
                    isDone: isDone,
                  ),
                  result: result,
                  isHighlighted: SelectedAthleteService
                          .instance.hasSelectedAthlete ||
                      (result.athleteId > 0 &&
                          FavoriteAthletesService.instance
                              .isFavorite(result.athleteId)),
                  isPending: !isDone,
                  barajMatch: _selectedBarajEvent != null &&
                          _selectedBarajRules.isNotEmpty
                      ? BarajMatcher.evaluate(
                          result,
                          _selectedBarajRules,
                          fallbackDistance: event.distance,
                          fallbackStroke: event.stroke.isNotEmpty
                              ? event.stroke
                              : event.strokeLabel,
                          fallbackGender: event.gender,
                        )
                      : null,
                ),
            ],
          ],
        ),
        ),
      ),
    );
  }

  String _formatInlineRankLabel(
    RaceResult result, {
    required bool isDone,
    int? fallbackIndex,
  }) {
    if (!isDone) {
      final heatMatch = RegExp(r'\d+').firstMatch(result.heat);
      final heat = heatMatch?.group(0) ?? result.heat.trim();
      final lane = result.lane;
      if (heat.isNotEmpty && lane != null) return '$heat/$lane';
      if (heat.isNotEmpty) return heat;
      if (lane != null) return '$lane';
      return '•';
    }
    if (fallbackIndex != null) return '${fallbackIndex + 1}.';
    final rank = result.rank.trim();
    return rank.isNotEmpty ? '$rank.' : '•';
  }

  Widget _buildInlineRankBadge(
    AppColorPalette palette, {
    required String rankLabel,
    required bool isPending,
  }) {
    if (isPending) {
      return Container(
        padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
        decoration: BoxDecoration(
          color: palette.surface,
          borderRadius: BorderRadius.circular(6),
          border: Border.all(
            color: palette.border.withValues(alpha: 0.7),
            width: 1,
          ),
        ),
        child: Text(
          rankLabel,
          style: TextStyle(
            fontFamily: AppTextStyles.fontFamily,
            fontSize: 10.5,
            fontWeight: FontWeight.w700,
            color: palette.accent,
            fontFeatures: const [FontFeature.tabularFigures()],
          ),
        ),
      );
    }

    final cleanRank = rankLabel.replaceAll('.', '').trim();
    final Color badgeColor;
    if (cleanRank == '1') {
      badgeColor = palette.statusWarning;
    } else if (cleanRank == '2') {
      badgeColor = palette.textSecondary;
    } else if (cleanRank == '3') {
      badgeColor = palette.accent;
    } else {
      return Text(
        rankLabel,
        style: TextStyle(
          fontFamily: AppTextStyles.fontFamily,
          fontSize: 11.5,
          fontWeight: FontWeight.w700,
          color: palette.textSecondary,
          fontFeatures: const [FontFeature.tabularFigures()],
        ),
      );
    }

    return Container(
      width: 20,
      height: 20,
      alignment: Alignment.center,
      decoration: BoxDecoration(
        color: badgeColor.withValues(alpha: 0.15),
        borderRadius: BorderRadius.circular(6),
      ),
      child: Text(
        cleanRank,
        style: TextStyle(
          fontFamily: AppTextStyles.fontFamily,
          fontSize: 11,
          fontWeight: FontWeight.w800,
          color: badgeColor,
          fontFeatures: const [FontFeature.tabularFigures()],
        ),
      ),
    );
  }

  Widget _buildInlineResultRow(
    AppColorPalette palette, {
    required String rankLabel,
    required RaceResult result,
    required bool isHighlighted,
    required bool isPending,
    BarajMatchResult? barajMatch,
  }) {
    final seed = result.seedTime?.trim();
    final displayTime = isPending
        ? ((seed != null && seed.isNotEmpty) ? seed : (result.time ?? '–'))
        : (result.time ?? '–');
    final upperTime = displayTime.trim().toUpperCase();
    final isIncompleteStatus = !isPending &&
        (result.resultStatus == 'DNS' ||
            result.resultStatus == 'DQ' ||
            result.resultStatus == 'DNF' ||
            upperTime == 'DNS' ||
            upperTime == 'DQ' ||
            upperTime == 'DNF');

    return Container(
      margin: const EdgeInsets.only(top: 2),
      padding: isHighlighted
          ? const EdgeInsets.symmetric(horizontal: 6, vertical: 3)
          : EdgeInsets.zero,
      decoration: isHighlighted
          ? BoxDecoration(
              color: palette.accent.withValues(alpha: 0.09),
              borderRadius: BorderRadius.circular(7),
            )
          : null,
      child: Row(
        children: [
          SizedBox(
            width: 36,
            child: Align(
              alignment: Alignment.centerRight,
              child: _buildInlineRankBadge(
                palette,
                rankLabel: rankLabel,
                isPending: isPending,
              ),
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: Opacity(
              opacity: isIncompleteStatus ? 0.55 : 1.0,
              child: Text(
                _formatAthleteName(result.athleteName),
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 12,
                  height: 1.2,
                  fontWeight: isHighlighted ? FontWeight.w700 : FontWeight.w500,
                  color: palette.textPrimary,
                ),
              ),
            ),
          ),
          if (isHighlighted) ...[
            const SizedBox(width: 4),
            Icon(
              Icons.star_rounded,
              size: 12,
              color: palette.accent,
            ),
          ],
          if (barajMatch != null) ...[
            const SizedBox(width: 6),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 1.5),
              decoration: BoxDecoration(
                color: (barajMatch.passed
                        ? palette.statusSuccess
                        : palette.statusDanger)
                    .withValues(alpha: 0.14),
                borderRadius: BorderRadius.circular(5),
              ),
              child: Text(
                barajMatch.passed
                    ? '✓ ${barajMatch.formattedSure}'
                    : '${barajMatch.formattedSure} (${SwimTimeFormatter.formatDeltaCs(barajMatch.deltaCs)})',
                maxLines: 1,
                softWrap: false,
                style: TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 10,
                  fontWeight: FontWeight.w700,
                  color: barajMatch.passed
                      ? palette.statusSuccess
                      : palette.statusDanger,
                  fontFeatures: const [FontFeature.tabularFigures()],
                ),
              ),
            ),
          ],
          const SizedBox(width: 8),
          Opacity(
            opacity: isIncompleteStatus ? 0.55 : 1.0,
            child: Text(
              displayTime,
              style: TextStyle(
                fontFamily: AppTextStyles.displayFontFamily,
                fontSize: 12.5,
                fontWeight: FontWeight.w700,
                color: isHighlighted ? palette.accent : palette.textPrimary,
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
            ),
          ),
        ],
      ),
    );
  }

  void _showClubSummarySheet(
    AppColorPalette palette,
    LiveMeetSummary meet,
    LiveFeedResponse feed,
  ) {
    final clubName = StringUtils.toTitleCase(
      SelectedClubService.instance.clubName ?? 'Kulüp',
    );
    final clubResults = feed.results
        .where((r) => SelectedClubService.instance.matches(r.clubName, r.clubId))
        .toList();
    final eventByNo = <String, LiveEventProgramItem>{
      for (final e in feed.events) e.eventNo.trim(): e,
    };

    String eventTitleFor(RaceResult r) {
      final ev = eventByNo[r.eventNo.trim()];
      if (ev != null && ev.name.trim().isNotEmpty) return ev.name;
      if (r.distance != null && r.distance! > 0) {
        return '${r.distance}m ${r.strokeLabel}'.trim();
      }
      return r.strokeLabel.isNotEmpty ? r.strokeLabel : 'Yarış ${r.eventNo}';
    }

    int parseRank(String raw) =>
        int.tryParse(raw.replaceAll('.', '').trim()) ?? 9999;

    var regressionCount = 0;
    var dqCount = 0;
    final medalists = <({int rank, RaceResult result})>[];
    final pbBreakers = <(
        {
          int diffCs,
          int finishCs,
          int baselineCs,
          String baselineLabel,
          bool isSeedFallback,
          RaceResult result,
        })>[];
    final barajPassers = <({String badge, RaceResult result})>[];
    final upcomingRaces = <RaceResult>[];
    final dqDnsDnfList = <RaceResult>[];

    for (final r in clubResults) {
      final status = r.resultStatus.trim().toUpperCase();
      final hasTime = LiveResultRow.hasValidRaceTime(r);
      final isDq = status == 'DQ' || status == 'DNS' || status == 'DNF';
      final ev = eventByNo[r.eventNo.trim()];
      final evDone = ev != null &&
          (!ev.isPending || ev.status.toLowerCase().contains('sonu'));

      if (!hasTime && !isDq && !evDone) {
        upcomingRaces.add(r);
      }

      if (isDq) {
        dqDnsDnfList.add(r);
        if (status == 'DQ' || status == 'DSQ') {
          dqCount++;
        }
      }

      if (hasTime && status == 'OK') {
        final rank = parseRank(r.rank);
        if (rank >= 1 && rank <= 3) {
          medalists.add((rank: rank, result: r));
        }

        final finishCs = (r.timeCs != null && r.timeCs! > 0)
            ? r.timeCs
            : LiveResultRow.parseTimeToCs(r.time);
        final pbCs = (r.pbTimeCs != null && r.pbTimeCs! > 0)
            ? r.pbTimeCs
            : LiveResultRow.parseTimeToCs(r.pbTime);
        final seedCs = (r.seedTimeCs != null && r.seedTimeCs! > 0)
            ? r.seedTimeCs
            : LiveResultRow.parseTimeToCs(r.seedTime);

        if (finishCs != null && finishCs > 0) {
          if (pbCs != null && pbCs > 0 && finishCs <= pbCs) {
            final label = (r.pbTime != null &&
                    r.pbTime!.trim().isNotEmpty &&
                    r.pbTime!.trim() != '-')
                ? r.pbTime!.trim()
                : SwimTimeFormatter.formatCs(pbCs);
            pbBreakers.add((
              diffCs: pbCs - finishCs,
              finishCs: finishCs,
              baselineCs: pbCs,
              baselineLabel: label,
              isSeedFallback: false,
              result: r,
            ));
          } else if (pbCs == null &&
              seedCs != null &&
              seedCs > 0 &&
              finishCs < seedCs) {
            final label = (r.seedTime != null &&
                    r.seedTime!.trim().isNotEmpty &&
                    r.seedTime!.trim() != '-')
                ? r.seedTime!.trim()
                : SwimTimeFormatter.formatCs(seedCs);
            pbBreakers.add((
              diffCs: seedCs - finishCs,
              finishCs: finishCs,
              baselineCs: seedCs,
              baselineLabel: label,
              isSeedFallback: true,
              result: r,
            ));
          } else if ((pbCs != null && pbCs > 0 && finishCs > pbCs) ||
              (pbCs == null &&
                  seedCs != null &&
                  seedCs > 0 &&
                  finishCs > seedCs)) {
            regressionCount++;
          }
        }

        if (_selectedBarajEvent != null && _selectedBarajRules.isNotEmpty) {
          final m = BarajMatcher.evaluate(
            r,
            _selectedBarajRules,
            fallbackDistance: ev?.distance ?? r.distance,
            fallbackStroke: (ev?.stroke ?? r.stroke).isNotEmpty
                ? (ev?.stroke ?? r.stroke)
                : r.strokeLabel,
            fallbackGender: ev?.gender,
          );
          if (m != null && m.passed) {
            final label = m.rule.barajTuru.trim();
            barajPassers.add(
              (badge: label.isNotEmpty ? label : 'BARAJ', result: r),
            );
          }
        } else if (r.qualifyingStandard?.passed == true) {
          final b = r.qualifyingStandard!.badge.trim();
          barajPassers.add((badge: b.isNotEmpty ? b : 'BARAJ', result: r));
        }
      }
    }

    medalists.sort((a, b) => a.rank.compareTo(b.rank));
    pbBreakers.sort((a, b) => b.diffCs.compareTo(a.diffCs));
    upcomingRaces.sort((a, b) {
      final ao =
          int.tryParse(a.eventNo.replaceAll(RegExp(r'[^0-9]'), '')) ?? 9999;
      final bo =
          int.tryParse(b.eventNo.replaceAll(RegExp(r'[^0-9]'), '')) ?? 9999;
      return ao.compareTo(bo);
    });

    final goldCount = medalists.where((m) => m.rank == 1).length;
    final silverCount = medalists.where((m) => m.rank == 2).length;
    final bronzeCount = medalists.where((m) => m.rank == 3).length;

    String athleteGroupKey(RaceResult r) => r.athleteId > 0
        ? 'id:${r.athleteId}'
        : 'name:${r.athleteName.trim().toLowerCase()}';

    final pbGroups = <String, List<({String badge, String title, String? sub, String trailing, RaceResult result})>>{};
    for (final p in pbBreakers) {
      pbGroups.putIfAbsent(athleteGroupKey(p.result), () => []).add((
        badge: p.isSeedFallback ? 'GELİŞİM' : '★ PB',
        title: eventTitleFor(p.result),
        sub: p.diffCs > 0
            ? '${p.isSeedFallback ? 'Katılım' : 'Eski PB'}: ${p.baselineLabel}'
            : null,
        trailing: p.diffCs > 0
            ? '${p.result.time ?? SwimTimeFormatter.formatCs(p.finishCs)} (-${(p.diffCs / 100).toStringAsFixed(2)}s)'
            : (p.result.time ?? SwimTimeFormatter.formatCs(p.finishCs)),
        result: p.result,
      ));
    }

    final barajGroups = <String, List<({String badge, String title, String? sub, String trailing, RaceResult result})>>{};
    for (final b in barajPassers) {
      barajGroups.putIfAbsent(athleteGroupKey(b.result), () => []).add((
        badge: b.badge,
        title: eventTitleFor(b.result),
        sub: null,
        trailing: b.result.time ?? '-',
        result: b.result,
      ));
    }

    AppBottomSheet.show<void>(
      context,
      builder: (ctx) => DraggableScrollableSheet(
        initialChildSize: 0.78,
        minChildSize: 0.4,
        maxChildSize: 0.9,
        expand: false,
        builder: (sheetCtx, scrollController) => AppBottomSheet(
          scrollable: false,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Row(
                children: [
                  Container(
                    width: 40,
                    height: 40,
                    decoration: BoxDecoration(
                      color: palette.accent.withAlpha(28),
                      borderRadius: BorderRadius.circular(12),
                    ),
                    child: Icon(
                      Icons.shield_rounded,
                      color: palette.accent,
                      size: 20,
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          clubName,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: AppTextStyles.raceTitle.copyWith(
                            fontFamily: AppTextStyles.displayFontFamily,
                            fontSize: 16,
                            fontWeight: FontWeight.w700,
                            color: palette.textPrimary,
                          ),
                        ),
                        Text(
                          StringUtils.toTitleCase(meet.name),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: AppTextStyles.clubName.copyWith(
                            color: palette.textSecondary,
                          ),
                        ),
                      ],
                    ),
                  ),
                  IconButton(
                    onPressed: () => Navigator.of(sheetCtx).pop(),
                    icon:
                        Icon(Icons.close_rounded, color: palette.textSecondary),
                    tooltip: 'Kapat',
                  ),
                ],
              ),
              const SizedBox(height: 12),
              Expanded(
                child: clubResults.isEmpty
                    ? const EmptyStateWidget(
                        title: 'Kayıt Bulunamadı',
                        message:
                            'Bu müsabakada seçili kulübe ait yarış kaydı henüz bulunmuyor.',
                        icon: Icons.groups_outlined,
                        compact: true,
                      )
                    : ListView(
                        controller: scrollController,
                        padding: const EdgeInsets.only(bottom: 16),
                        children: [
                          Row(
                            children: [
                              _buildSummaryStatBox(
                                palette,
                                value: '${pbBreakers.length}',
                                label: 'PB / Gelişim',
                                color: palette.statusSuccess,
                              ),
                              const SizedBox(width: 8),
                              _buildSummaryStatBox(
                                palette,
                                value: '$regressionCount',
                                label: 'Gerileme',
                                color: palette.statusWarning,
                              ),
                              const SizedBox(width: 8),
                              _buildSummaryStatBox(
                                palette,
                                value: '$dqCount',
                                label: 'Diskalifiye',
                                color: palette.statusDanger,
                              ),
                            ],
                          ),
                          const SizedBox(height: 16),
                          _buildSummarySection(
                            palette,
                            icon: Icons.emoji_events_rounded,
                            iconColor: palette.gold,
                            title: 'Madalya / İlk 3 Dereceler',
                            trailing:
                                '🥇 $goldCount  🥈 $silverCount  🥉 $bronzeCount',
                            emptyText: 'Bu müsabakada henüz ilk 3 derece yok.',
                            items: [
                              for (final m in medalists)
                                _buildSummaryRow(
                                  sheetCtx,
                                  palette,
                                  result: m.result,
                                  leadingBadge: m.rank == 1
                                      ? '🥇'
                                      : (m.rank == 2 ? '🥈' : '🥉'),
                                  title: StringUtils.formatAthleteName(
                                    m.result.athleteName,
                                  ),
                                  subtitle: eventTitleFor(m.result),
                                  trailingValue: m.result.time ?? '-',
                                  trailingColor: palette.gold,
                                ),
                            ],
                          ),
                          const SizedBox(height: 14),
                          _buildSummarySection(
                            palette,
                            icon: Icons.trending_down_rounded,
                            iconColor: palette.statusSuccess,
                            title: 'PB / Derece Gelişimleri',
                            trailing:
                                '${pbGroups.length} sporcu · ${pbBreakers.length} gelişim',
                            emptyText:
                                'Henüz PB veya katılım derecesini geliştiren sporcu bulunmuyor.',
                            items: [
                              for (final entry in pbGroups.values)
                                _buildGroupedAthleteSummaryCard(
                                  sheetCtx,
                                  palette,
                                  items: entry,
                                  accentColor: palette.statusSuccess,
                                  countUnit: 'gelişim',
                                ),
                            ],
                          ),
                          const SizedBox(height: 14),
                          _buildSummarySection(
                            palette,
                            icon: Icons.flag_rounded,
                            iconColor: palette.primary,
                            title: _selectedBarajEvent != null
                                ? 'Baraj Geçenler (${_selectedBarajEvent!.title})'
                                : 'Baraj Geçenler',
                            trailing:
                                '${barajGroups.length} sporcu · ${barajPassers.length} geçiş',
                            emptyText: 'Henüz baraj geçen sporcu bulunmuyor.',
                            items: [
                              for (final entry in barajGroups.values)
                                _buildGroupedAthleteSummaryCard(
                                  sheetCtx,
                                  palette,
                                  items: entry,
                                  accentColor: palette.primary,
                                  countUnit: 'baraj',
                                ),
                            ],
                          ),
                          const SizedBox(height: 14),
                          _buildSummarySection(
                            palette,
                            icon: Icons.schedule_rounded,
                            iconColor: palette.statusWarning,
                            title: 'Sıradaki Beklenen Yarışlar',
                            trailing: '${upcomingRaces.length} start',
                            emptyText: 'Beklenen kulüp yarışı bulunmuyor.',
                            items: [
                              for (final u in upcomingRaces)
                                _buildSummaryRow(
                                  sheetCtx,
                                  palette,
                                  result: u,
                                  leadingBadge: u.heat.isNotEmpty
                                      ? 'S${u.heat}${u.lane != null ? '/K${u.lane}' : ''}'
                                      : '#${u.eventNo}',
                                  title: StringUtils.formatAthleteName(
                                    u.athleteName,
                                  ),
                                  subtitle: eventTitleFor(u),
                                  trailingValue: (u.estimatedTime ??
                                              eventByNo[u.eventNo.trim()]
                                                  ?.estimatedTime ??
                                              '')
                                          .trim()
                                          .isNotEmpty
                                      ? (u.estimatedTime ??
                                              eventByNo[u.eventNo.trim()]!
                                                  .estimatedTime!)
                                          .trim()
                                      : (u.seedTime ?? 'Bekleniyor'),
                                  trailingColor: palette.statusWarning,
                                ),
                            ],
                          ),
                          const SizedBox(height: 14),
                          _buildSummarySection(
                            palette,
                            icon: Icons.warning_amber_rounded,
                            iconColor: palette.statusDanger,
                            title: 'DQ / DNS / DNF Durumları',
                            trailing: '${dqDnsDnfList.length} kayıt',
                            emptyText: 'DQ, DNS veya DNF kaydı bulunmuyor.',
                            items: [
                              for (final d in dqDnsDnfList)
                                _buildSummaryRow(
                                  sheetCtx,
                                  palette,
                                  result: d,
                                  leadingBadge:
                                      d.resultStatus.trim().toUpperCase(),
                                  title: StringUtils.formatAthleteName(
                                    d.athleteName,
                                  ),
                                  subtitle:
                                      (d.warningNote ?? '').trim().isNotEmpty
                                          ? '${eventTitleFor(d)} · ${d.warningNote!.trim()}'
                                          : eventTitleFor(d),
                                  trailingValue:
                                      d.resultStatus.trim().toUpperCase(),
                                  trailingColor: palette.statusDanger,
                                ),
                            ],
                          ),
                        ],
                      ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildSummaryStatBox(
    AppColorPalette palette, {
    required String value,
    required String label,
    required Color color,
  }) {
    return Expanded(
      child: Container(
        padding: const EdgeInsets.symmetric(vertical: 10, horizontal: 6),
        decoration: BoxDecoration(
          color: color.withAlpha(22),
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: color.withAlpha(60)),
        ),
        child: Column(
          children: [
            Text(
              value,
              style: TextStyle(
                fontFamily: AppTextStyles.displayFontFamily,
                fontSize: 18,
                fontWeight: FontWeight.w800,
                color: color,
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
            ),
            const SizedBox(height: 2),
            Text(
              label,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 11,
                fontWeight: FontWeight.w600,
                color: palette.textSecondary,
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildSummarySection(
    AppColorPalette palette, {
    required IconData icon,
    required Color iconColor,
    required String title,
    required String trailing,
    required String emptyText,
    required List<Widget> items,
  }) {
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: palette.surfaceSecondary,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: palette.divider),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Icon(icon, size: 16, color: iconColor),
              const SizedBox(width: 6),
              Expanded(
                child: Text(
                  title,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontFamily: AppTextStyles.displayFontFamily,
                    fontSize: 13,
                    fontWeight: FontWeight.w700,
                    color: palette.textPrimary,
                  ),
                ),
              ),
              const SizedBox(width: 8),
              Text(
                trailing,
                style: TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 11.5,
                  fontWeight: FontWeight.w600,
                  color: palette.textSecondary,
                  fontFeatures: const [FontFeature.tabularFigures()],
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          if (items.isEmpty)
            Text(
              emptyText,
              style: TextStyle(
                fontFamily: AppTextStyles.fontFamily,
                fontSize: 12,
                color: palette.textMuted,
              ),
            )
          else
            ...items,
        ],
      ),
    );
  }

  Widget _buildGroupedAthleteSummaryCard(
    BuildContext sheetCtx,
    AppColorPalette palette, {
    required List<
            ({
              String badge,
              String title,
              String? sub,
              String trailing,
              RaceResult result,
            })>
        items,
    required Color accentColor,
    required String countUnit,
  }) {
    final first = items.first.result;
    return Container(
      margin: const EdgeInsets.only(bottom: 8),
      padding: const EdgeInsets.fromLTRB(10, 8, 10, 6),
      decoration: BoxDecoration(
        color: palette.surface,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: palette.divider),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          InkWell(
            borderRadius: BorderRadius.circular(6),
            onTap: first.athleteId > 0
                ? () {
                    Navigator.of(sheetCtx).pop();
                    Navigator.of(context).push(
                      MaterialPageRoute(
                        builder: (_) => AthleteProfileScreen(
                          athleteId: first.athleteId,
                          athleteName: first.athleteName,
                          repository: widget.repository,
                        ),
                      ),
                    );
                  }
                : null,
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 2),
              child: Row(
                children: [
                  Expanded(
                    child: Text(
                      StringUtils.formatAthleteName(first.athleteName),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        fontFamily: AppTextStyles.displayFontFamily,
                        fontSize: 13,
                        fontWeight: FontWeight.w700,
                        color: palette.textPrimary,
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Container(
                    padding:
                        const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                    decoration: BoxDecoration(
                      color: accentColor.withAlpha(22),
                      borderRadius: BorderRadius.circular(999),
                    ),
                    child: Text(
                      '${items.length} $countUnit',
                      style: TextStyle(
                        fontFamily: AppTextStyles.fontFamily,
                        fontSize: 10.5,
                        fontWeight: FontWeight.w700,
                        color: accentColor,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 4),
          for (var i = 0; i < items.length; i++) ...[
            if (i > 0)
              Divider(
                height: 6,
                thickness: 0.6,
                color: palette.divider.withAlpha(140),
              ),
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 3),
              child: Row(
                children: [
                  Container(
                    padding:
                        const EdgeInsets.symmetric(horizontal: 5, vertical: 2),
                    decoration: BoxDecoration(
                      color: accentColor.withAlpha(20),
                      borderRadius: BorderRadius.circular(5),
                    ),
                    child: Text(
                      items[i].badge,
                      style: TextStyle(
                        fontFamily: AppTextStyles.fontFamily,
                        fontSize: 10,
                        fontWeight: FontWeight.w700,
                        color: accentColor,
                      ),
                    ),
                  ),
                  const SizedBox(width: 7),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          items[i].title,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            fontFamily: AppTextStyles.fontFamily,
                            fontSize: 12,
                            fontWeight: FontWeight.w600,
                            color: palette.textPrimary,
                          ),
                        ),
                        if (items[i].sub != null)
                          Text(
                            items[i].sub!,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              fontFamily: AppTextStyles.fontFamily,
                              fontSize: 10.5,
                              color: palette.textSecondary,
                            ),
                          ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 8),
                  Text(
                    items[i].trailing,
                    style: TextStyle(
                      fontFamily: AppTextStyles.displayFontFamily,
                      fontSize: 11.5,
                      fontWeight: FontWeight.w700,
                      color: accentColor,
                      fontFeatures: const [FontFeature.tabularFigures()],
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

  Widget _buildSummaryRow(
    BuildContext sheetCtx,
    AppColorPalette palette, {
    required RaceResult result,
    required String leadingBadge,
    required String title,
    required String subtitle,
    required String trailingValue,
    required Color trailingColor,
  }) {
    return InkWell(
      borderRadius: BorderRadius.circular(8),
      onTap: result.athleteId > 0
          ? () {
              Navigator.of(sheetCtx).pop();
              Navigator.of(context).push(
                MaterialPageRoute(
                  builder: (_) => AthleteProfileScreen(
                    athleteId: result.athleteId,
                    athleteName: result.athleteName,
                    repository: widget.repository,
                  ),
                ),
              );
            }
          : null,
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 6, horizontal: 4),
        child: Row(
          children: [
            Container(
              constraints: const BoxConstraints(minWidth: 34),
              padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 3),
              alignment: Alignment.center,
              decoration: BoxDecoration(
                color: trailingColor.withAlpha(24),
                borderRadius: BorderRadius.circular(6),
              ),
              child: Text(
                leadingBadge,
                style: TextStyle(
                  fontFamily: AppTextStyles.fontFamily,
                  fontSize: 11,
                  fontWeight: FontWeight.w700,
                  color: trailingColor,
                ),
              ),
            ),
            const SizedBox(width: 8),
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
                      fontSize: 12.5,
                      fontWeight: FontWeight.w600,
                      color: palette.textPrimary,
                    ),
                  ),
                  Text(
                    subtitle,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontFamily: AppTextStyles.fontFamily,
                      fontSize: 11,
                      color: palette.textSecondary,
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(width: 8),
            Text(
              trailingValue,
              style: TextStyle(
                fontFamily: AppTextStyles.displayFontFamily,
                fontSize: 12,
                fontWeight: FontWeight.w700,
                color: trailingColor,
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _KheloLiveOnTapScale extends StatefulWidget {
  final Widget child;
  final VoidCallback? onTap;

  const _KheloLiveOnTapScale({
    required this.child,
    this.onTap,
  });

  @override
  State<_KheloLiveOnTapScale> createState() => _KheloLiveOnTapScaleState();
}

class _KheloLiveOnTapScaleState extends State<_KheloLiveOnTapScale> {
  bool _pressed = false;

  @override
  Widget build(BuildContext context) {
    final disableMotion =
        MediaQuery.maybeDisableAnimationsOf(context) ?? false;
    return GestureDetector(
      onTapDown: (_) => setState(() => _pressed = true),
      onTapUp: (_) => setState(() => _pressed = false),
      onTapCancel: () => setState(() => _pressed = false),
      onTap: widget.onTap,
      behavior: HitTestBehavior.opaque,
      child: AnimatedScale(
        scale: _pressed ? 0.97 : 1.0,
        duration:
            disableMotion ? Duration.zero : const Duration(milliseconds: 110),
        curve: Curves.easeOutCubic,
        child: widget.child,
      ),
    );
  }
}

