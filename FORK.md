# Personal fork: how to take upstream updates

This fork follows `upstream/dev` (NuvioMedia/NuvioTV) and adds a small set of changes for a
low-RAM Android TV (Philips QM163E, 32-bit, 1.3 GB RAM). There is one branch, `main`.

## Taking new upstream work

```
git fetch upstream
git merge upstream/dev
```

- `rerere` is on (`git config rerere.enabled true`, `rerere.autoupdate true`), so a conflict
  resolved once is resolved the same way on the next merge.
- Do not cherry-pick single upstream commits. A full merge keeps the history in step and later
  merges small. Cherry-picks come back as duplicate conflicts.
- After a merge: `./gradlew :app:testFullReleaseUnitTest :app:assembleFullRelease`, then install
  with `adb install -r` and `cmd package compile -m everything -f com.nuvio.tv.turbo`. Not `speed`: it skips very large functions,
  and the Home and detail screens are such functions; they then run uncompiled on every start.
- Rollback tags: `pre-upstream-merge-YYYYMMDD`.

## Where the fork differs (search for `Personal build`)

Every fork-only change in upstream files carries a `Personal build:` comment. In a conflict, keep
the upstream change and re-apply the line under that comment.

| Area | Fork choice | Main files |
|---|---|---|
| Package | `com.nuvio.tv.turbo`, installs beside the store app | `app/build.gradle.kts` |
| Player | ExoPlayer only; mpv native libs excluded, engine switch hidden | `app/build.gradle.kts`, `PlayerRuntimeControllerEngineFailover.kt`, `PlayerScreen.kt` |
| Crash reporting | Sentry not started | `NuvioApplication.kt` |
| Updates | In-app updater off (`full` flavor) | `core/build/AppFeaturePolicy.kt` |
| Torrent | 32 MiB read cache, engine kept 5 min after the player closes | `TorrentEngineConfig.kt`, `TorrentService.kt` |
| Home | No per-focus detail meta prefetch, no card crossfade, ordered eager catalog loading, Hero gradient without offscreen layer on reduced effects | `HomeViewModelPresentationPipeline.kt`, `ModernHomeRows.kt`, `HomeViewModelCatalogPipeline.kt`, `ModernHomeHero.kt`, `ModernHomeContent.kt` |
| Continue Watching | Pipeline fed by the watched list itself | `HomeViewModelContinueWatching.kt` |
| Trailer | SurfaceView, no letterbox readback on constrained devices | `TrailerPlayer.kt` |
| Images | Coil read 10 s / call 20 s | `NuvioApplication.kt` |
| Sources | 1080p > 720p > 4K, promo entries hidden | `StreamProviderGrouping.kt` |
| Posters | Plain posters (no ratings drawn on them) are the default poster source; clearing the setting gives the add-on's own | `LayoutPreferenceDataStore.kt` |
| Trakt | First automatic check 15 s after a cold start | `TraktSyncRepository.kt` |
| Source list | Connects to the first 3 source hosts while the list is read (host only, no link is opened) | `core/network/SourcePreconnector.kt`, `StreamScreenViewModel.kt` |
| Diagnostics | `TurboPerf` (opt-in), `BlackBox` log, `Anomaly` (measures over their limit) | `core/perf/` (fork-only files) |

Fork-only files never conflict: `core/perf/*.kt`, `core/network/SourcePreconnector.kt`, `iptv/`,
`HomeRenderingPolicy.kt`, `LaunchIntentReplay.kt`, `AddonResponseSizeDiagnostics.kt`, `scripts/*.py`.

## Finding slow places

- `python scripts/anomaly_report.py --tv <TV address>:5555` ranks what went over its limit in normal use: late
  playback start, rebuffering, failing add-ons, slow frames with their cause, late key response, low memory. The
  limits are the `Kind` table in `core/perf/Anomaly.kt`. Only screen names and hosts are logged.
- `python scripts/speed_report.py --tv <TV address>:5555` drives Home for about a minute and compares with the
  previous run. It sends nothing while something plays. Open the app on Home first.
- New files in `scripts/` are ignored by `.gitignore`; add them with `git add -f`.
- If Gradle stops with "Unable to establish loopback connection" on Windows, set
  `JAVA_TOOL_OPTIONS=-Djdk.net.unixdomain.tmpdir=<a folder with a short, plain path>`.

## Live TV

`iptv/` is a static add-on served from GitHub. Edit `iptv/kanallar.m3u`, run
`python iptv/build_addon.py --cards --check`, commit and push. Install address:
`https://raw.githubusercontent.com/FeridunDuran/NuvioTV/turbo/iptv/manifest.json`

## New upstream features to check after a merge

Look for new defaults that cost CPU or RAM on this TV (background work at startup, per-focus
network calls, animations, offscreen layers). Audio subtitle sync (`AudioSyncSettings`) is off by
default and needs mpv, which this build excludes.
