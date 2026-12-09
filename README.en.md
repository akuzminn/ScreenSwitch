# ScreenSwitch for Apple TV 2

[Українська інструкція](README.md) · [Download for Windows](https://github.com/akuzminn/ScreenSwitch/releases)

ScreenSwitch is a free, open-source Windows app that mirrors your main display or sends a separate Windows desktop to a second-generation **Apple TV (A1378)** over your local network. It does not require a Mac, a cloud service, or a ScreenSwitch account. This project is not affiliated with Apple.

## Quick start

1. Download `ScreenSwitch-Windows-x64.zip` from [GitHub Releases](https://github.com/akuzminn/ScreenSwitch/releases) and extract the entire archive to one folder. Open `ScreenSwitch.exe`. The binaries are unsigned, so Windows may show a SmartScreen warning. Check the archive against `SHA256SUMS.txt` or build from source. Do not disable SmartScreen.
2. On the Apple TV, open **Settings → General → Network** and note its local IPv4 address. Enter it in **IP приставки** (Apple TV IP) and click **Перевірити** (Check). This checks the receiver without sharing your screen.
3. Install or extract a [Windows build of FFmpeg](https://ffmpeg.org/download.html#build-windows) with `gdigrab` and `libx264`. Click **Обрати…** (Browse) and select `ffmpeg.exe`, or place `ffmpeg.exe` next to the app. FFmpeg and the virtual display driver are not included in the ZIP.
4. Choose a display and click **Почати показ** (Start streaming), then confirm. A black test image may appear briefly while the Apple TV establishes the session. Click **Зупинити** (Stop) to end the stream. There is no one-minute limit or automatic reconnect.

The current Windows interface is in Ukrainian. To create a desktop shortcut, right-click `ScreenSwitch.exe` and choose **Show more options → Send to → Desktop (create shortcut)**. Keep the app files together in their original folder.

## Mirror or extend

| App option | What appears on the Apple TV |
| --- | --- |
| **Другий екран Windows** (Second Windows display) | Only the non-primary display. Windows must have exactly two active displays in Extend mode. |
| **Дублювати основний екран** (Mirror the main display) | Your whole primary display, including notifications, open windows, and the pointer. |

For an extended desktop, open **Settings → System → Display** in Windows and choose **Extend these displays**. If you do not have a second physical display, you can install [Virtual Display Driver](https://github.com/VirtualDrivers/Virtual-Display-Driver/releases) separately. [Version 25.7.23](https://github.com/VirtualDrivers/Virtual-Display-Driver/releases/tag/25.7.23) was used with the original prototype. ScreenSwitch does not install or change the driver. Use **Identify** in Windows to check which display is which. If the display layout changes, the stream stops; it does not fall back to the main screen.

## Requirements and privacy

- **Windows x64**, .NET Framework 4.8, and FFmpeg. The target receiver is **Apple TV 2 (A1378)**. Other Apple TV models, Miracast, and Chromecast are not supported targets.
- Video is **720p at 30 or 20 fps**. There is no audio streaming, screen recording, automatic receiver discovery, telemetry, or background updating.
- Both devices must be on the same trusted local network. Internet access is not needed during streaming. Guest Wi-Fi may isolate devices. Use your own receiver's private IPv4 address and do not forward ports to the internet.
- The legacy video connection is not guaranteed to be encrypted, and it does not cryptographically verify the receiver's identity. Do not share sensitive content over this connection. **PIN and password authentication are not supported.** ScreenSwitch does not send desktop frames if it detects that authentication is required or cannot establish the session. Keep AirPlay protection enabled; use an AirPlay client that supports authentication or HDMI if needed.
- The receiver address, FFmpeg path, and selected quality profile are saved locally in `%LOCALAPPDATA%\ScreenSwitch\settings.txt`. The app does not run a web server. It uses TCP 7000/7100 and UDP 5353 to reach the selected receiver, and local UDP 7010 for timing.

## Picture quality and calibration

- **Мінімальна затримка · тест** (Minimum delay, experimental) sends completed frames without normally waiting for the next frame and uses less playout lead. If it stutters, switch back to Quick Response or Smooth.

- **Швидка реакція · 30 кадрів/с** (Quick response, 30 fps) uses smaller buffers and faster encoding, replacing stale raw frames before encoding when the sender cannot keep up. Picture detail is lower. Switch back to Smooth if playback stutters. Total latency also depends on the network and receiver.

- **Вища якість · 30 кадрів/с** (Higher quality, 30 fps) increases the encoding budget to 2.5 Mbps and uses lighter scaling than v0.2.0. The output stays at 720p. If Wi-Fi cannot keep up, return to the standard 30 fps profile or try the stable 20 fps profile.
- Use **Вписати** (Fit) to retain the whole source, **Заповнити** (Fill) to crop the edges, or **Розтягнути** (Stretch) to fill the frame at the cost of changing proportions.
- **Рамка на 20 с** (20-second test frame) sends a generated 720p border and four coloured corners, not your desktop. If you see the same bars on the test frame, check your monitor’s HDMI scaling and **Settings → Audio & Video → Adjust for AirPlay Overscan** on Apple TV. [Apple’s instructions](https://support.apple.com/en-us/102202). If the test fills the screen but the desktop does not, copy the diagnostics for both runs.

## Troubleshooting

- **No second display:** Verify that Windows is set to Extend and lists exactly two active displays.
- **Stuttering:** Start with **Плавний · 30 кадрів/с** (Smooth, 30 fps). If the picture stalls, compare it with **Стабільний · 20 кадрів/с** (Stable, 20 fps). If possible, connect the Apple TV to the router over Ethernet. Use HDMI for gaming or precise mouse work.
- **Reporting a problem:** Click **Копіювати діагностику** (Copy diagnostics) and open a [GitHub issue](https://github.com/akuzminn/ScreenSwitch/issues/new). Include your Windows version, Apple TV firmware, display mode, frame-rate profile, virtual display driver version (if used), and what happened. Do not include PINs, local IP addresses, private screenshots, or packet captures. “Max sender lateness” measures timing on the PC, not the total delay from PC to TV.

## Build from source

On Windows x64, install Python 3.11 and use PowerShell with the .NET Framework C# compiler:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\build.ps1 -Python .\.venv\Scripts\python.exe
```

Look for the executables in `dist`. Run the engine tests with `python -m unittest discover -s tests -v`. See the [release notes](https://github.com/akuzminn/ScreenSwitch/releases) for the verification status of each build.

ScreenSwitch is released under the [MIT license](LICENSE). [FFmpeg](https://ffmpeg.org/legal.html) and Virtual Display Driver are separate projects with their own licenses.
