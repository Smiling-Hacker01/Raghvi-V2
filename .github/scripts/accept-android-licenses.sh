#!/usr/bin/env bash
# The runner ships a working Android SDK; we use it directly instead of
# android-actions/setup-android, which stalls reconciling cmdline-tools
# versions. compileSdk 37 is a preview, so its license must also be
# pre-accepted. Writing the published license hashes accepts every license
# non-interactively, so sdkmanager never prompts and AGP can auto-download
# the preview platform and build-tools.
set -euo pipefail
SDK_DIR="${ANDROID_SDK_ROOT:-${ANDROID_HOME:?Android SDK not found on runner}}"
mkdir -p "$SDK_DIR/licenses"
printf '\n%s\n%s\n%s\n' \
  "8933bad161af4178b1185d1a37fbf41ea5269c55" \
  "d56f5187479451eabf01fb78af6dfcb131a6481e" \
  "24333f8a63b6825ea9c5514f83c2829b004d1fee" \
  > "$SDK_DIR/licenses/android-sdk-license"
printf '\n%s\n' "84831b9409646a918e30573bab4c9c91346d8abd" \
  > "$SDK_DIR/licenses/android-sdk-preview-license"
printf '\n%s\n' "859f317696f67ef3d7f30a50a5560e7834b43903" \
  > "$SDK_DIR/licenses/android-sdk-arm-dbt-license"
