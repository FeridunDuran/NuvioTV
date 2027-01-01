package com.nuvio.tv.core.network

import android.os.SystemClock
import android.util.Log
import com.nuvio.tv.ui.screens.player.PlayerPlaybackNetworking
import java.io.IOException
import java.util.concurrent.TimeUnit
import okhttp3.Call
import okhttp3.Callback
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response

/**
 * Personal build: opens the connection (DNS, TCP, TLS) to the hosts of the first sources while the
 * list is being read, so the chosen one starts without that wait. It asks for "/" only: no source
 * link is opened or resolved, and a failure changes nothing. The player uses the same connection
 * pool, which keeps an idle connection for 3 minutes.
 */
internal class SourcePreconnector(
    private val client: () -> OkHttpClient,
    private val clockMs: () -> Long
) {
    private val recent = LinkedHashMap<String, Long>()

    /** Origins to open now: the first [MAX_HOSTS] different ones, without those opened a moment ago. */
    @Synchronized
    internal fun plan(urls: List<String?>): List<HttpUrl> {
        val now = clockMs()
        recent.values.removeAll { now - it >= REPEAT_MS }
        return urls.asSequence()
            .mapNotNull { it?.toHttpUrlOrNull() }
            .filterNot { it.host == "127.0.0.1" || it.host == "localhost" || it.host == "::1" }
            // Built from scheme, host and port: a user name, path or key in the link is left out.
            .map { HttpUrl.Builder().scheme(it.scheme).host(it.host).port(it.port).build() }
            .distinct()
            .take(MAX_HOSTS)
            .filter { recent.putIfAbsent(it.toString(), now) == null }
            .toList()
    }

    fun preconnect(urls: List<String?>) {
        for (origin in plan(urls)) {
            val startedAtMs = clockMs()
            val request = Request.Builder().url(origin).head().build()
            client().newCall(request).enqueue(object : Callback {
                override fun onFailure(call: Call, e: IOException) = Unit
                override fun onResponse(call: Call, response: Response) {
                    response.close()
                    Log.i("TurboPerf", "event=source_preconnected elapsedMs=${clockMs() - startedAtMs}")
                }
            })
        }
    }

    companion object {
        internal const val MAX_HOSTS = 3
        internal const val REPEAT_MS = 150_000L

        val shared by lazy {
            val http by lazy {
                PlayerPlaybackNetworking.createHttpClient().newBuilder()
                    .apply { interceptors().clear() }
                    .followRedirects(false)
                    .retryOnConnectionFailure(false)
                    .callTimeout(6, TimeUnit.SECONDS)
                    .build()
            }
            SourcePreconnector({ http }, SystemClock::elapsedRealtime)
        }
    }
}
