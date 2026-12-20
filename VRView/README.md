# VR View

Android prototype for turning a side-by-side (SBS) VR display into a single flat view by cropping the left-eye half. Includes an app picker, MediaProjection consent, a floating viewer, and mouse-drag panning.

## Build
GitHub Actions workflow: `.github/workflows/android-vrview.yml`. Download `VRView-debug` from the workflow run artifacts.

## Limitations
- User consent for screen capture and display-over-apps is required.
- This crops the left half; it does not reconstruct a true 3D scene or convert arbitrary 360-degree content.
- Android/emulator capture policies vary. Overlay exclusion and mouse secondary-button forwarding depend on the host environment.
