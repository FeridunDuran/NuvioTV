package com.nuvio.tv.data.local

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class PosterPatternTest {

    @Test
    fun `never set and the blank written by the account sync both mean plain posters`() {
        assertTrue(effectivePosterPattern(null).contains("{imdb_id}"))
        assertEquals(effectivePosterPattern(null), effectivePosterPattern(""))
    }

    @Test
    fun `a source cleared by hand stays off and a chosen one is kept`() {
        assertEquals("", effectivePosterPattern("off"))
        assertEquals("https://x.example/{imdb_id}.jpg", effectivePosterPattern("https://x.example/{imdb_id}.jpg"))
    }
}
