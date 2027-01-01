package com.nuvio.tv.core.perf

import com.nuvio.tv.core.perf.AnomalyRecorder.Kind
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AnomalyRecorderTest {
    private var now = 1_000L
    private val lines = mutableListOf<String>()
    private val recorder = AnomalyRecorder({ now }, { lines += it })

    @Test
    fun `value under the limit writes nothing`() {
        recorder.record(Kind.SLOW_FRAME, 49, "home")
        recorder.record(Kind.LOW_MEMORY, 151, "home")
        assertTrue(lines.isEmpty())
        assertNull(recorder.summary())
    }

    @Test
    fun `repeats are counted in the next line with the worst value`() {
        recorder.record(Kind.SLOW_FRAME, 60, "home", "draw:40")
        now += 1_000
        recorder.record(Kind.SLOW_FRAME, 90, "home", "draw:70")
        recorder.record(Kind.SLOW_FRAME, 70, "home", "draw:50")
        assertEquals(listOf("anomaly kind=slow_frame value=60ms limit=50 place=home detail=draw:40"), lines)
        now += 10_000
        recorder.record(Kind.SLOW_FRAME, 55, "home", "draw:30")
        assertEquals("anomaly kind=slow_frame value=55ms limit=50 place=home detail=draw:30 repeat=2 worst=90", lines.last())
    }

    @Test
    fun `another cause at the same place has its own line`() {
        recorder.record(Kind.SLOW_FRAME, 60, "home", "draw:40")
        recorder.record(Kind.SLOW_FRAME, 60, "home", "gpu:40")
        assertEquals(2, lines.size)
    }

    @Test
    fun `slow frames and lines are capped but still counted`() {
        repeat(AnomalyRecorder.MAX_LINES + 100) {
            now += 20_000
            recorder.record(Kind.SLOW_FRAME, 60, "home")
        }
        assertEquals(AnomalyRecorder.MAX_SLOW_FRAMES, lines.size)
        repeat(AnomalyRecorder.MAX_LINES) {
            now += 20_000
            recorder.record(Kind.REBUFFER, 2_000, "host")
        }
        assertEquals(AnomalyRecorder.MAX_LINES, lines.size)
        assertEquals("anomaly_summary rebuffer=500/2000ms@host slow_frame=600/60ms@home", recorder.summary())
        assertNull(recorder.summary())
    }

    @Test
    fun `server errors need a row of failures and one success resets it`() {
        recorder.request("a.com", false, 10, null)
        recorder.request("a.com", false, 10, 503)
        recorder.request("a.com", false, 10, 200)
        recorder.request("a.com", false, 10, 500)
        recorder.request("a.com", false, 10, 500)
        assertTrue(lines.isEmpty())
        recorder.request("a.com", false, 10, null)
        assertEquals("anomaly kind=server_error value=3x limit=3 place=a.com detail=code:none,ms:10", lines.single())
    }

    @Test
    fun `addon failure is written at once and a 404 is not a failure`() {
        recorder.request("addon.com", true, 20, 404)
        assertTrue(lines.isEmpty())
        recorder.request("addon.com", true, 20, 525)
        recorder.request("slow.com", true, 7_000, 200)
        assertEquals(2, lines.size)
        assertTrue(lines[1].startsWith("anomaly kind=addon_slow value=7000ms"))
    }

    @Test
    fun `host never carries an account label`() {
        assertEquals("abcd~.example.com", AnomalyRecorder.safeHost("abcdefghijklmnopqrstuvwxyz0123456789.Example.com"))
        assertEquals("local", AnomalyRecorder.safeHost("127.0.0.1"))
        assertEquals("unknown", AnomalyRecorder.safeHost(null))
    }

    @Test
    fun `stages put the most expensive first and drop empty ones`() {
        assertEquals("gpu:30,draw:5", AnomalyRecorder.stages(listOf("draw" to 5L, "sync" to 0L, "gpu" to 30L)))
    }
}
