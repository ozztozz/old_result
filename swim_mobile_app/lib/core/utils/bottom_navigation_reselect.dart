import 'package:flutter/material.dart';

class BottomNavigationReselect {
  BottomNavigationReselect._();

  static final ScrollController homeScrollController = ScrollController();
  static final ScrollController athleteHomeScrollController = ScrollController();
  static final List<ScrollController> liveFeedScrollControllers = [
    ScrollController(),
    ScrollController(),
    ScrollController(),
  ];
  static final ScrollController favoritesScrollController = ScrollController();

  static final FocusNode favoritesSearchFocusNode = FocusNode();

  static void scrollToTopOrFocusSearch(int index) {
    final List<ScrollController> candidates = switch (index) {
      0 => [homeScrollController, athleteHomeScrollController],
      1 => liveFeedScrollControllers,
      2 => [favoritesScrollController],
      _ => const [],
    };

    var scrolledAny = false;
    for (final scroller in candidates) {
      if (scroller.hasClients && scroller.offset > 0) {
        scroller.animateTo(
          0,
          duration: const Duration(milliseconds: 300),
          curve: Curves.easeOutCubic,
        );
        scrolledAny = true;
      }
    }

    if (scrolledAny) return;

    if (index == 2 && favoritesSearchFocusNode.canRequestFocus) {
      favoritesSearchFocusNode.requestFocus();
    }
  }
}
