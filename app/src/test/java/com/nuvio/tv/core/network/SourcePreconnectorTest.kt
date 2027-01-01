package com.nuvio.tv.core.network

import okhttp3.OkHttpClient
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class SourcePreconnectorTest {
    private var now = 0L
    private val preconnector = SourcePreconnector({ OkHttpClient() }, { now })

    private fun plan(vararg urls: String?) = preconnector.plan(urls.toList()).map { it.toString() }

    @Test
    fun `only the origin is asked for`() {
        assertEquals(
            listOf("https://a.com/"),
            plan("https://user:pass@a.com/resolve/secret-key/file.mkv?token=1#x")
        )
    }

    @Test
    fun `hosts are limited and not repeated`() {
        assertEquals(
            listOf("https://a.com/", "http://b.com:8080/", "https://c.com/"),
            plan("https://a.com/1", "https://a.com/2", "http://b.com:8080/x", "https://c.com/", "https://d.com/")
        )
    }

    @Test
    fun `local, torrent and missing links are skipped`() {
        assertTrue(plan(null, "", "magnet:?xt=1", "http://127.0.0.1:9000/x", "http://localhost/x").isEmpty())
    }

    @Test
    fun `a host is opened again only after the repeat time`() {
        assertEquals(1, plan("https://a.com/1").size)
        now = SourcePreconnector.REPEAT_MS - 1
        assertTrue(plan("https://a.com/1").isEmpty())
        now = SourcePreconnector.REPEAT_MS
        assertEquals(1, plan("https://a.com/1").size)
    }
}
