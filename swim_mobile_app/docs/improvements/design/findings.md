# Selected Design Findings

**2. Don't let the system navigation bar cover the bottom of scrollable lists**

**Link:** https://flutterpro.design/details/md/safe-area-replacement

The last item of scrollable lists gets obscured by the system navigation bar. Leave space as tall as that bar at the end of the list so the last item has a breathing room against the bar.

**6. Add haptic feedback to key moments**

**Link:** https://flutterpro.design/details/md/haptic-feedback

The app feels flat when taps and results happen in silence. A subtle haptic vibration on a tab switch, a successful submit or an error makes the app feel responsive in the hand.

**7. Give Flutter web links a preview card**

**Link:** https://flutterpro.design/details/md/flutter-web-og-image

Shared in WhatsApp, Slack or X, the app's link shows as a bare URL. It should show a proper preview card with a title, description and image.

**8. Dismiss the keyboard when the user scrolls**

**Link:** https://flutterpro.design/details/md/dismiss-keyboard-on-scroll

The user finishes typing and scrolls to see the rest, but the keyboard stays covering half the screen. Scrolling means they're done with the field, so close it for them.

**9. Scroll to top when the current bottom nav item is tapped again**

**Link:** https://flutterpro.design/details/md/bottom-nav-reselect

Tapping the bottom nav bar item you're already on should scroll that page to the top. It's muscle memory for native app users, so they'll expect it from your apps too.

**11. Don't use mobile page transitions on web and desktop**

**Link:** https://flutterpro.design/details/md/web-page-transitions

Web and desktop are click and open. Mobile slide and zoom transitions between pages look cheap there, so pages should switch with no transition.

**14. Make the whole GestureDetector area tappable**

**Link:** https://flutterpro.design/details/md/gesture-detector-hit-area

By default `GestureDetector` only takes taps on what its child paints, so the padding and the gaps between an icon and a text do nothing. The user taps the row and misses. The whole box should take the tap.

**20. Unfocus the text field before opening a modal**

**Link:** https://flutterpro.design/details/md/unfocus-before-modal

Opening a modal while a text field is focused brings the keyboard back when the modal closes, even though the user was done typing. Unfocus before opening and it stays away.

**21. Show a friendly view when a widget breaks**

**Link:** https://flutterpro.design/details/md/friendly-error-view

When a widget fails to build, users see an empty grey box in release. Show a friendly "Something went wrong" in the app's own colors instead.
