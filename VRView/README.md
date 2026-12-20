# VR View
Android app prototype for viewing the left half of an SBS (side-by-side) VR display as a flat full-screen view.

## Build
GitHub Actions builds `app-debug.apk` on push or manual dispatch.

## Important limitations
- Android screen capture requires the user to approve MediaProjection each session and allow display-over-other-apps.
- This is a basic SBS left-eye viewer, not a true VR-to-2D reprojection engine. It crops the left half of the captured display.
- Capture/overlay behavior varies by Android version and emulator. Some systems exclude overlays or restrict capture while another app is foregrounded.
- Right-button drag is supported where the emulator forwards secondary mouse-button state to Android. Otherwise mouse drag may be interpreted as touch.
