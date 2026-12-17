# Packages and updates

[Home](../README.en.md) · [日本語](desktop-updates.md) · [简体中文](desktop-updates.zh-CN.md) · English

For your first try, pick **Desktop**. If another PC already runs Server, you only need **Client** on this one.

Choose a Windows x64 ZIP from [Releases](https://github.com/yomihime/voice-changer/releases). Extract it to a writable folder and keep the directory structure intact.

| Use | Package | Start |
| --- | --- | --- |
| Local conversion | Desktop · `voice-changer-desktop-<version>-windows-x64.zip` | `Start.bat` |
| Connect to an existing server | Client · `voice-changer-native-<version>-windows-x64.zip` | `VoiceChangerNative.exe` |
| Host the service | Server · `voice-changer-server-native-<version>-windows-x64.zip` | `VoiceChangerServer.exe` |

Complete [first-time setup](windows-setup.en.md) on the server. A remote client needs no local Python installation. The updater can download a missing app or locate a copy you already have.

## Choose an engine

Desktop includes both apps. Install engines and dependencies in Server under Components. One engine runs at a time.

| Engine | When to use it |
| --- | --- |
| **Hybrid** | Start here for RVC v2, Beatrice V2 rc.0 or shared RVC sessions over LAN. |
| **VCC Legacy** | Keep the familiar sound and RVC controls of the original VCC. |
| **RVC Official** | Compare the same voice using the upstream RVC implementation. |

[Prepare models](windows-setup.en.md) · [Compare quality and speed](development/voice-score.en.md) · [Backups](faq.en.md)

**Beta 1 builds** need matching Client and Server apps for [Hybrid 1.16 runtime selection](hybrid.en.md#runtime). Alpha 1 doesn’t have this control.

Extract Beta 1 to a fresh folder. Keep your Alpha models and settings in place until the new installation works.

## Update or roll back an engine

In Server, open Components and choose the engine download action. Check the source and version, download the ZIP, stop the service and install it. Updating another installed engine keeps your current selection. Choose Roll back and select an engine to restore its previous installation and settings. Models are retained.

## Update an app

About shows the installed version of each app and its release date in your local time zone. Older packages may omit the date. The engine version comes from the connected server.

Updates are manual. The update catalog does not expire, and you can keep using your installed apps without updating.

Open ⓘ in Client or About in Server and select **Check for updates**. Use **Manage apps** to add the other app.

Alpha is unsigned. Verify the source. SHA-256 detects file corruption but cannot authenticate the publisher. After downloading, close the target app and stop the service if updating Server. Apply the update when convenient. For offline updates, put the individual app ZIP and its matching `desktop.json` in the same folder.
