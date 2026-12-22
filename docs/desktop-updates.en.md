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
| **VCC v3** | Use VCC v3 with a standard RVC v2 PTH and RMVPE. Unsupported combinations use the previous pipeline. |
| **RVC Official** | Compare the same voice using the upstream RVC implementation. |

[Prepare models](windows-setup.en.md) · [Compare quality and speed](development/voice-score.en.md) · [Backups](faq.en.md)

### Upgrading from an earlier version

Stop conversion and recording, then [back up your settings, models and recordings](faq.en.md#backup).

- **Beta or RC**　Update Client and Server separately. Stop the service before applying the Server update. Update your engine separately in Components. RC 3 offers Hybrid 1.19.0-rc.1 and VCC 3.0.0. RVC Official stays at 1.2.0.
- **Alpha**　Extract to a fresh folder and migrate settings and models before the first launch.

## Update or roll back an engine

Hybrid updates independently. The updater finds the newest release on your channel that supports your installed Client. It shows the minimum Client version before you confirm the download. On a Server-only PC, check that requirement against the remote Client.

The bottom of Client shows compilation, transfers and warmup. “RVC 2/3” means two stages have loaded and the third is being prepared. You can keep working during background preparation.

In Server, open Components and choose the engine download action. Check the source and version, download the ZIP, stop the service and install it. Updating another installed engine keeps your current selection. Choose Roll back and select an engine to restore its previous installation and settings. Models are retained.

## Update an app

The updater reads local installation details first. Check updates queries the release feed. The moving bar indicates a check or verification. Downloads show a percentage.

About shows the installed version of each app and its release date in your local time zone. Older packages may omit the date. The engine version comes from the connected server.

Updates are manual. The update catalog does not expire, and you can keep using your installed apps without updating.

Open ⓘ in Client or About in Server and select **Check for updates**. Use **Manage apps** to add the other app.

Starting with Beta, the updater verifies the signed catalog and file hashes. Windows checks the EXE publisher separately through code signing.

Alpha is unsigned. Verify the source. SHA-256 detects file corruption but cannot authenticate the publisher. After downloading, close the target app and stop the service if updating Server. Apply the update when convenient. For offline updates, put the individual app ZIP and its matching `desktop.json` in the same folder.

## Update channels and migration

- **Update channel**　Choose Stable for official releases or Preview to include betas and release candidates. Each app remembers its own choice. Switching channels never installs a download or downgrades your app. You can keep using your current version while waiting for the first stable release. If the Stable catalog predates a Preview catalog you already checked, the updater rejects it. Wait for a newer stable release.
- **Import old data**　Extract the new ZIP to a separate folder. Stop the service and close both apps. Before the first launch, open `update.exe` in the new `Client` and `Server` folders in turn. Choose **Import old data** and select the matching folder from your own previous installation.
- **Getting help**　Open the guide in the Client’s About window. In either app, **Copy diagnostics** puts a report on your clipboard for you to review before sharing.

Import copies Client preferences, Server display settings and models. It skips existing settings files and occupied slots. Recordings and runtimes stay in the old folder. Set up the runtime on the new Server and check that you can change your voice before removing the old copy.
