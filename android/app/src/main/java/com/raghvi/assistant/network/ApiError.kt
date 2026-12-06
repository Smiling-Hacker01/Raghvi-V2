package com.raghvi.assistant.network

import java.io.InterruptedIOException
import java.net.ConnectException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import retrofit2.HttpException

/**
 * Converts any throwable from a network/API call into a short, human, non-technical
 * message that is safe to show a user. Raw exception text, stack traces and server
 * internals are never surfaced — callers pass a context-appropriate [fallback].
 */
fun friendlyError(
    t: Throwable,
    fallback: String = "Something went wrong. Please try again."
): String = when (t) {
    is UnknownHostException, is ConnectException ->
        "No internet connection. Please check your network and try again."
    is SocketTimeoutException, is InterruptedIOException ->
        "This is taking longer than usual. Please try again in a moment."
    is HttpException -> httpMessage(t, fallback)
    else -> fallback
}

private val errorJson = Json { ignoreUnknownKeys = true; isLenient = true }

private fun httpMessage(e: HttpException, fallback: String): String {
    val detail = runCatching {
        val body = e.response()?.errorBody()?.string()
        if (body.isNullOrBlank()) null
        else errorJson.parseToJsonElement(body).jsonObject["detail"]?.jsonPrimitive?.content
    }.getOrNull()?.takeIf {
        // Only trust short, clean server messages — never echo tracebacks or dumps.
        it.isNotBlank() && it.length <= 140 && !it.contains("Traceback", ignoreCase = true)
    }

    return when (e.code()) {
        400, 422 -> detail ?: "Please check the details and try again."
        401 -> "Your session has expired. Please sign in again."
        403 -> "You don't have permission to do that."
        404 -> detail ?: "We couldn't find what you were looking for."
        409 -> detail ?: "That already exists — please try something different."
        413 -> "That file is too large. Please choose a smaller one."
        429 -> "Too many requests. Please wait a moment and try again."
        in 500..599 -> "Raghvi is having a moment. Please try again shortly."
        else -> detail ?: fallback
    }
}
