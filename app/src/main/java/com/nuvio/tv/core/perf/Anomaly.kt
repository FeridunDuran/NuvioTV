package com.nuvio.tv.core.perf

import android.app.ActivityManager
import android.content.Context
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import android.view.Choreographer
import android.view.FrameMetrics
import android.view.KeyEvent
import android.view.View
import android.view.Window
import androidx.core.view.doOnPreDraw
import java.util.Locale

/**
 * Personal build: turns a measure that passed its limit into one line of the black box, so a slow
 * place can be found afterwards without having watched the log:
 *
 *   anomaly kind=slow_frame value=87ms limit=50 place=home detail=anim:60,draw:12 repeat=3 worst=120
 *
 * [Kind] is the one table of limits. The same kind at the same place is written again only after
 * its repeat time; what came between is counted in the next line. Only a screen name, a host or a
 * fixed word is ever written: no URL, path, title, add-on name or account data.
 * Read it with scripts/anomaly_report.py.
 */
internal class AnomalyRecorder(
    private val clockMs: () -> Long,
    private val sink: (String) -> Unit
) {
    enum class Kind(val id: String, val unit: String, val limit: Long, val repeatMs: Long, val lowIsBad: Boolean = false) {
        PLAYBACK_START("playback_start", "ms", 8_000, 0),
        PLAYBACK_ABANDONED("playback_abandoned", "ms", 3_000, 0),
        PLAYER_ERROR("player_error", "x", 1, 5_000),
        REBUFFER("rebuffer", "ms", 1_500, 5_000),
        SEEK_WAIT("seek_wait", "ms", 4_000, 5_000),
        ADDON_SLOW("addon_slow", "ms", 6_000, 30_000),
        ADDON_ERROR("addon_error", "x", 1, 30_000),
        SERVER_SLOW("server_slow", "ms", 5_000, 60_000),
        SERVER_ERROR("server_error", "x", 3, 60_000),
        SERVER_REJECT("server_reject", "x", 5, 300_000),
        P2P_SLOW("p2p_slow", "ms", 8_000, 0),
        P2P_ERROR("p2p_error", "x", 1, 0),
        SLOW_FRAME("slow_frame", "ms", 50, 10_000),
        LONG_FRAME("long_frame", "ms", 150, 15_000),
        SCREEN_CHANGE("screen_change", "ms", 300, 10_000),
        KEY_LATENCY("key_latency", "ms", 250, 10_000),
        LOW_MEMORY("low_memory", "mb", 150, 60_000, lowIsBad = true)
    }

    private class Seen(var lastMs: Long, var repeat: Int = 0, var worst: Long = 0)
    private class Total(var count: Int = 0, var worst: Long = 0, var place: String = "-")

    private val seen = HashMap<String, Seen>()
    private val totals = HashMap<Kind, Total>()
    private val hosts = HashMap<String, IntArray>()
    private var written = 0
    private var slowFramesWritten = 0
    private var changed = false

    @Synchronized
    fun record(kind: Kind, value: Long, place: String, detail: String = "") {
        if (if (kind.lowIsBad) value > kind.limit else value < kind.limit) return
        val isWorse = { a: Long, b: Long -> if (kind.lowIsBad) a < b else a > b }
        val total = totals.getOrPut(kind) { Total() }
        if (total.count == 0 || isWorse(value, total.worst)) {
            total.worst = value
            total.place = place
        }
        total.count++
        changed = true

        val now = clockMs()
        val key = "${kind.id}|$place|${detail.substringBefore(':')}"
        val last = seen[key]
        if (last != null && now - last.lastMs < kind.repeatMs) {
            if (last.repeat == 0 || isWorse(value, last.worst)) last.worst = value
            last.repeat++
            return
        }
        // A full session: totals keep counting, the file stays small.
        if (written >= MAX_LINES || (kind == Kind.SLOW_FRAME && slowFramesWritten >= MAX_SLOW_FRAMES)) return
        written++
        if (kind == Kind.SLOW_FRAME) slowFramesWritten++
        val repeat = last?.takeIf { it.repeat > 0 }?.let { " repeat=${it.repeat} worst=${it.worst}" }.orEmpty()
        if (seen.size >= MAX_KEYS) seen.clear()
        seen[key] = Seen(now)
        sink(
            "anomaly kind=${kind.id} value=$value${kind.unit} limit=${kind.limit} place=$place" +
                (if (detail.isEmpty()) "" else " detail=$detail") + repeat
        )
    }

    /** One finished request. [code] null = no answer (refused, timed out, reset). */
    fun request(host: String, isAddon: Boolean, elapsedMs: Long, code: Int?) {
        val failed = code == null || code == 429 || code >= 500
        val rejected = !failed && code != null && code >= 400
        // In a row, per host: [0] failures, [1] rejections.
        val (failures, rejections) = synchronized(this) {
            if (hosts.size >= MAX_KEYS && host !in hosts) hosts.clear()
            val row = hosts.getOrPut(host) { IntArray(2) }
            row[0] = if (failed) row[0] + 1 else 0
            row[1] = if (rejected) row[1] + 1 else 0
            row[0] to row[1]
        }
        val answer = "code:${code ?: "none"}"
        if (isAddon) {
            if (failed) record(Kind.ADDON_ERROR, 1, host, "$answer,ms:$elapsedMs")
            else record(Kind.ADDON_SLOW, elapsedMs, host, answer)
        } else {
            if (failed) record(Kind.SERVER_ERROR, failures.toLong(), host, "$answer,ms:$elapsedMs")
            else record(Kind.SERVER_SLOW, elapsedMs, host, answer)
            if (rejected) record(Kind.SERVER_REJECT, rejections.toLong(), host, answer)
        }
    }

    /** Totals of the session, or null when nothing was added since the last one. */
    @Synchronized
    fun summary(): String? {
        if (!changed) return null
        changed = false
        return totals.entries.sortedBy { it.key.ordinal }.joinToString(" ", prefix = "anomaly_summary ") { (kind, total) ->
            "${kind.id}=${total.count}/${total.worst}${kind.unit}@${total.place}"
        }
    }

    companion object {
        const val MAX_LINES = 500
        const val MAX_SLOW_FRAMES = 200
        private const val MAX_KEYS = 128

        /** Host for a log line. Some services put the account in a long sub-domain: that label is cut. */
        fun safeHost(host: String?): String = when {
            host.isNullOrBlank() -> "unknown"
            host == "127.0.0.1" || host == "localhost" -> "local"
            else -> host.lowercase(Locale.US).split('.').joinToString(".") { if (it.length > 30) it.take(4) + "~" else it }
        }

        /** Most expensive stage first, so equal causes share one repeat counter. */
        fun stages(values: List<Pair<String, Long>>): String = values.filter { it.second >= 1 }
            .sortedByDescending { it.second }.joinToString(",") { "${it.first}:${it.second}" }
    }
}

/** Android side of [AnomalyRecorder]. Costs nothing per frame on the main thread. */
object Anomaly {
    private val recorder = AnomalyRecorder(SystemClock::elapsedRealtime) { BlackBox.log(it) }
    private val worker by lazy { Handler(HandlerThread("Anomaly", Thread.MIN_PRIORITY).apply { start() }.looper) }

    @Volatile
    var screen: String = "start"
        private set

    // ---- frames -------------------------------------------------------------------------------

    private var watchedWindow: Window? = null
    private val frameListener = Window.OnFrameMetricsAvailableListener { _, metrics, _ -> onFrame(metrics) }

    fun startFrames(window: Window) {
        if (watchedWindow != null) return
        watchedWindow = window
        window.addOnFrameMetricsAvailableListener(frameListener, worker)
    }

    fun stopFrames() {
        watchedWindow?.let { runCatching { it.removeOnFrameMetricsAvailableListener(frameListener) } }
        watchedWindow = null
    }

    private fun onFrame(metrics: FrameMetrics) {
        val totalMs = metrics.getMetric(FrameMetrics.TOTAL_DURATION) / 1_000_000
        TurboPerf.onFrameDrawn()
        if (totalMs < TRACE_FRAME_MS) return
        // Compose recomposes in "anim"; "wait" is the main thread being busy before the frame began.
        val stages = AnomalyRecorder.stages(
            listOf(
                "wait" to FrameMetrics.UNKNOWN_DELAY_DURATION,
                "input" to FrameMetrics.INPUT_HANDLING_DURATION,
                "anim" to FrameMetrics.ANIMATION_DURATION,
                "layout" to FrameMetrics.LAYOUT_MEASURE_DURATION,
                "draw" to FrameMetrics.DRAW_DURATION,
                "sync" to FrameMetrics.SYNC_DURATION,
                "gpu" to FrameMetrics.COMMAND_ISSUE_DURATION,
                "swap" to FrameMetrics.SWAP_BUFFERS_DURATION
            ).map { (name, id) -> name to metrics.getMetric(id) / 1_000_000 }
        )
        TurboPerf.onSlowFrame(totalMs, screen, stages)
        recorder.record(AnomalyRecorder.Kind.SLOW_FRAME, totalMs, screen, stages)
        recorder.record(AnomalyRecorder.Kind.LONG_FRAME, totalMs, screen, stages)
    }

    // ---- keys and screens (main thread) -------------------------------------------------------

    private var lastKeyMs = 0L
    private var keyPending = false

    /** Key down -> first frame after it. Held keys are measured one at a time. */
    fun onKey(event: KeyEvent) {
        if (event.action != KeyEvent.ACTION_DOWN) return
        lastKeyMs = event.eventTime
        if (keyPending) return
        keyPending = true
        val queuedMs = SystemClock.uptimeMillis() - event.eventTime
        val place = screen
        Choreographer.getInstance().postFrameCallback {
            keyPending = false
            recorder.record(
                AnomalyRecorder.Kind.KEY_LATENCY,
                SystemClock.uptimeMillis() - event.eventTime, place, "queued:$queuedMs"
            )
        }
    }

    /** [route] is the navigation pattern; its arguments are cut off. */
    fun onScreen(route: String, view: View) {
        val name = route.substringBefore('/').substringBefore('?')
        if (name == screen) return
        val from = screen
        screen = name
        val keyMs = lastKeyMs
        if (SystemClock.uptimeMillis() - keyMs <= SCREEN_KEY_WINDOW_MS) {
            view.doOnPreDraw {
                val elapsedMs = SystemClock.uptimeMillis() - keyMs
                TurboPerf.onScreenChange(from, name, elapsedMs)
                recorder.record(AnomalyRecorder.Kind.SCREEN_CHANGE, elapsedMs, name, "from:$from")
            }
        }
        val context = view.context.applicationContext
        worker.post { checkMemory(context) }
    }

    private fun checkMemory(context: Context) {
        val info = ActivityManager.MemoryInfo()
        (context.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager).getMemoryInfo(info)
        recorder.record(AnomalyRecorder.Kind.LOW_MEMORY, info.availMem shr 20, screen)
    }

    // ---- playback (main thread) ---------------------------------------------------------------

    private var openedAtMs = 0L
    private var seekAtMs = 0L

    fun playerOpened() {
        openedAtMs = SystemClock.elapsedRealtime()
        seekAtMs = 0L
    }

    fun playerFirstFrame(host: String?) {
        if (openedAtMs == 0L) return
        val elapsedMs = SystemClock.elapsedRealtime() - openedAtMs
        openedAtMs = 0L
        recorder.record(AnomalyRecorder.Kind.PLAYBACK_START, elapsedMs, AnomalyRecorder.safeHost(host))
    }

    fun playerClosed() {
        if (openedAtMs == 0L) return
        val elapsedMs = SystemClock.elapsedRealtime() - openedAtMs
        openedAtMs = 0L
        recorder.record(AnomalyRecorder.Kind.PLAYBACK_ABANDONED, elapsedMs, "player")
    }

    fun playerSeek() {
        seekAtMs = SystemClock.elapsedRealtime()
    }

    fun playerRebuffered(durationMs: Long, host: String?) {
        val startedAtMs = SystemClock.elapsedRealtime() - durationMs
        val afterSeek = seekAtMs != 0L && startedAtMs - seekAtMs < SEEK_WINDOW_MS
        val kind = if (afterSeek) AnomalyRecorder.Kind.SEEK_WAIT else AnomalyRecorder.Kind.REBUFFER
        recorder.record(kind, durationMs, AnomalyRecorder.safeHost(host))
    }

    fun playerError(code: String, host: String?) =
        recorder.record(AnomalyRecorder.Kind.PLAYER_ERROR, 1, AnomalyRecorder.safeHost(host), "code:$code")

    // ---- network (any thread) -----------------------------------------------------------------

    fun request(host: String, isAddon: Boolean, elapsedMs: Long, code: Int?) =
        recorder.request(AnomalyRecorder.safeHost(host), isAddon, elapsedMs, code)

    fun p2pStarted(elapsedMs: Long) = recorder.record(AnomalyRecorder.Kind.P2P_SLOW, elapsedMs, "engine")

    fun p2pFailed(error: Throwable) =
        recorder.record(AnomalyRecorder.Kind.P2P_ERROR, 1, "engine", "error:${error.javaClass.simpleName}")

    fun writeSummary() {
        recorder.summary()?.let(BlackBox::log)
    }

    private const val TRACE_FRAME_MS = 25L
    private const val SCREEN_KEY_WINDOW_MS = 3_000L
    private const val SEEK_WINDOW_MS = 2_000L
}
