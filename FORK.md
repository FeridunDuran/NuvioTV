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
  with `adb install -r` and `cmd package compile -m speed -f com.nuvio.tv.turbo`.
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
| Diagnostics | `TurboPerf` (opt-in), `BlackBox` log | `core/perf/` (fork-only files) |

Fork-only files never conflict: `core/perf/TurboPerf.kt`, `core/perf/BlackBox.kt`,
`HomeRenderingPolicy.kt`, `LaunchIntentReplay.kt`, `AddonResponseSizeDiagnostics.kt`, `scripts/*.py`.

## New upstream features to check after a merge

Look for new defaults that cost CPU or RAM on this TV (background work at startup, per-focus
network calls, animations, offscreen layers). Audio subtitle sync (`AudioSyncSettings`) is off by
default and needs mpv, which this build excludes.
