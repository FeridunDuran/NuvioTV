package com.nuvio.tv.core.perf

import com.nuvio.tv.data.remote.api.AddonApi
import java.io.IOException
import java.util.concurrent.TimeUnit
import okhttp3.Interceptor
import okhttp3.Response
import retrofit2.Invocation

/** Personal build: time to the answer and failures of every API request, for [Anomaly]. Host only. */
internal class AnomalyInterceptor(
    private val report: (host: String, isAddon: Boolean, elapsedMs: Long, code: Int?) -> Unit = Anomaly::request
) : Interceptor {
    override fun intercept(chain: Interceptor.Chain): Response {
        val request = chain.request()
        // A cache-only lookup answers 504 when there is nothing stored: not a server problem.
        if (request.cacheControl.onlyIfCached) return chain.proceed(request)
        val isAddon = request.tag(Invocation::class.java)?.method()?.declaringClass == AddonApi::class.java
        val startedNs = System.nanoTime()
        fun elapsedMs() = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - startedNs)
        val response = try {
            chain.proceed(request)
        } catch (error: IOException) {
            if (!chain.call().isCanceled()) report(request.url.host, isAddon, elapsedMs(), null)
            throw error
        }
        report(request.url.host, isAddon, elapsedMs(), response.code)
        return response
    }
}
