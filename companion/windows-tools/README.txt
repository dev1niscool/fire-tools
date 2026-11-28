Fire Tools Windows x64 tools
===========================

1. Extract the ZIP to a folder you own.
2. With Python 3.11 or newer installed, double-click prepare-windows-tools.cmd.
   Review the publisher downloads. Keep the prepared folder together.
3. Open Fire Tools 0.8.0 or newer. In Connection, click Choose Windows tools
   folder and select the folder containing prepare-windows-tools.cmd.

This ZIP includes AAPT and apksigner.jar from Google Android SDK Build-Tools
36.0.0. The helper fetches ADB and its two USB DLLs from Google's Windows
Platform-Tools 37.0.3 and the portable Eclipse Temurin 21 Windows x64 Java
runtime. It verifies the publisher bytes before placing them in this folder.
Fire Tools uses these tools to verify the existing APK signature and install
the reviewed package on your tablet.

Instructions and sources
https://dev1niscool.github.io/fire-tools/setup.html#windows-tools
https://github.com/dev1niscool/fire-tools/blob/v0.8.0/docs/WINDOWS-TOOLS.md

SHA256SUMS covers the files inside this release ZIP. The GitHub release notes
give the ZIP's own checksum. Upstream license and attribution texts are in
licenses/. Temurin includes its own license and notices in the runtime.
