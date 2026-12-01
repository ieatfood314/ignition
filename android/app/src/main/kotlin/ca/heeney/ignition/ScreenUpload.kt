package ca.heeney.ignition

import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/** Raw, irreplaceable usage evidence. A successful read is saved before any network request. */
class UsageJournal(private val file: File) {
    @Synchronized fun read(): List<Event> = if (!file.exists()) emptyList() else {
        val rows = JSONArray(file.readText())
        (0 until rows.length()).map { i ->
            rows.getJSONArray(i).let { Event(it.getLong(0), it.getInt(1), it.getString(2), it.getString(3)) }
        }
    }

    @Synchronized fun add(events: List<Event>): List<Event> {
        val all = (read() + events).distinct().sortedBy { it.time }
        if (events.isNotEmpty()) write(all)
        return all
    }

    /** Only acknowledged, settled evidence older than the retained reconstruction horizon can go. */
    @Synchronized fun prune(before: Long) {
        val all = read()
        // A SCREEN_OFF after KEYGUARD_SHOWN is not a self-contained reset: replay must retain the lock
        // until KEYGUARD_HIDDEN. The span builder's checkpoint already obeys that rule.
        val boundary = buildSpans(all.filter { it.time <= before }, before).checkpoint ?: return
        // Maintenance leases can cross that screen boundary; never discard their begin or expiry alone.
        val keep = all.filter { it.time >= boundary || it.type == Ev.MAINTENANCE_BEGIN || it.type == Ev.MAINTENANCE_END }
        if (keep.size != all.size) write(keep)
    }

    private fun write(events: List<Event>) = writeScreenFile(file, JSONArray().also { out ->
        events.forEach { out.put(JSONArray().put(it.time).put(it.type).put(it.pkg).put(it.cls)) }
    }.toString())
}

val SCREEN_BOUNDARIES = setOf(Ev.SCREEN_OFF, Ev.KEYGUARD_SHOWN, Ev.SHUTDOWN, Ev.STARTUP)

/** Do not delete server history before an actual reset boundary in evidence the phone still has. */
fun screenReplacementFrom(events: List<Event>, from: Long): Long? =
    events.asSequence().filter { it.time >= from && it.type in SCREEN_BOUNDARIES }.minOfOrNull { it.time }

/**
 * Freeze an upload until every chunk is acknowledged. Replaying a lost response is an idempotent upsert.
 * A destructive reconstruction must be ONE server transaction: never erase history in chunk one.
 */
fun screenUploadBodies(
    device: JSONObject,
    built: Built,
    spans: List<Span>,
    names: JSONObject,
    replaceFrom: Long? = null,
    chunkSize: Int = 4000,
): List<JSONObject> {
    require(chunkSize in 1..50_000)
    require(spans.all { it.pkg.isNotBlank() && it.end > it.start && it.end - it.start <= 86_400_000L }) {
        "Screen-time spans exceed the server's safe ingest bounds; retained evidence was left unchanged"
    }
    require(replaceFrom == null || spans.size <= 50_000) { "Screen-time reconstruction is too large to replace safely" }
    val chunks = if (replaceFrom != null) listOf(spans) else spans.chunked(chunkSize).ifEmpty { listOf(emptyList()) }
    return chunks.mapIndexed { i, chunk ->
        val final = i == chunks.lastIndex
        JSONObject().put("device", device)
            .put("spans", JSONArray().also { out -> chunk.forEach { out.put(JSONArray().put(it.start).put(it.end).put(it.pkg).put(it.site)) } })
            .put("complete", final).put("active", built.active).also {
                if (final) it.put("pickups", JSONArray(built.pickups)).put("names", names)
                if (replaceFrom != null) it.put("replace_from", replaceFrom)
            }
    }
}

/** Persist progress only after acknowledgement; a failed chunk must not advance any checkpoint. */
fun sendScreenUpload(pending: JSONObject, save: (JSONObject) -> Unit, send: (String, String) -> Unit) {
    val bodies = pending.getJSONArray("bodies")
    for (i in pending.optInt("next", 0) until bodies.length()) {
        send(pending.getString("url"), bodies.getJSONObject(i).toString())
        pending.put("next", i + 1)
        save(pending)
    }
}

/** Atomic rename, leaving the previous evidence intact if a write fails. */
fun writeScreenFile(file: File, text: String) {
    val tmp = File(file.path + ".tmp")
    tmp.outputStream().use { stream ->
        stream.write(text.toByteArray(Charsets.UTF_8))
        stream.fd.sync()
    }
    check(tmp.renameTo(file)) { "Couldn't save ${file.name}" }
}
