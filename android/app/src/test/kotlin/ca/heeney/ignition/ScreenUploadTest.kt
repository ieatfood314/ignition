package ca.heeney.ignition

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.io.File

class ScreenUploadTest {
    private fun built(spans: List<Span> = emptyList()) = Built(spans, listOf(100L), 300L, false)
    private val device get() = JSONObject().put("id", "phone-test")

    @Test fun aDestructiveReconstructionIsOneAtomicRequestEvenBeyondTheUsualChunkSize() {
        val spans = (0..8000).map { Span(it * 2000L, it * 2000L + 1000, "reader") }
        val bodies = screenUploadBodies(device, built(spans), spans, JSONObject(), 20L)
        assertEquals(1, bodies.size)
        assertEquals(8001, bodies.single().getJSONArray("spans").length())
        assertEquals(20L, bodies.single().getLong("replace_from"))
        assertTrue(bodies.single().getBoolean("complete"))
    }

    @Test fun oversizedReconstructionFailsBeforeAnyDeletionCanBeSent() {
        try {
            screenUploadBodies(device, built(), List(50_001) { Span(it.toLong(), it + 1L, "a") }, JSONObject(), 20L)
            fail("must not silently let the server truncate a destructive upload")
        } catch (_: IllegalArgumentException) { }
    }

    @Test fun emptyEvidenceNeverSuppliesAReplacementBoundary() {
        assertNull(screenReplacementFrom(emptyList(), 0))
        assertNull(screenReplacementFrom(listOf(Event(20, Ev.RESUMED, "a")), 0))
        assertEquals(50L, screenReplacementFrom(listOf(Event(20, Ev.RESUMED, "a"), Event(50, Ev.SCREEN_OFF)), 0))
        assertNull(screenReplacementFrom(listOf(Event(50, Ev.SCREEN_OFF)), 60))
    }

    @Test fun replacementStartsAtActualRetainedEvidenceNotTheAssumedTenDayReach() {
        val tenDaysAgo = 1_000_000L
        val actualRetained = tenDaysAgo + 8 * 86_400_000L
        assertEquals(actualRetained + 30_000, screenReplacementFrom(listOf(
            Event(actualRetained, Ev.RESUMED, "reader"), Event(actualRetained + 30_000, Ev.SCREEN_OFF)), tenDaysAgo))
    }

    @Test fun replacementCanBeEmptyAfterAProvenBoundaryWithoutBecomingAFirstChunkWipe() {
        val body = screenUploadBodies(device, built(), emptyList(), JSONObject(), 20L).single()
        assertEquals(0, body.getJSONArray("spans").length())
        assertEquals(20L, body.getLong("replace_from"))
        assertTrue(body.getBoolean("complete"))
    }

    @Test fun aFailedMiddleChunkIsRetriedFromFrozenEvidenceWithoutAdvancingTheCheckpoint() {
        val spans = (0..4).map { Span(it * 2000L, it * 2000L + 1000, "reader") }
        val bodies = screenUploadBodies(device, built(spans), spans, JSONObject(), chunkSize = 2)
        val pending = JSONObject().put("url", "server").put("bodies", JSONArray(bodies)).put("next", 0).put("checkpoint", 300L)
        var saved = pending.toString()
        val sent = mutableListOf<String>()
        try {
            sendScreenUpload(pending, { saved = it.toString() }) { _, body ->
                sent += body
                if (sent.size == 2) throw IllegalStateException("network failed")
            }
            fail("expected failure")
        } catch (_: IllegalStateException) { }
        val retry = JSONObject(saved)
        assertEquals(1, retry.getInt("next"))
        assertEquals(300L, retry.getLong("checkpoint"))
        val resent = mutableListOf<String>()
        sendScreenUpload(retry, { }) { _, body -> resent += body }
        assertEquals(sent.last(), resent.first())
        assertEquals(2, resent.size)
        assertTrue(resent.none { JSONObject(it).has("replace_from") })
        assertFalse(JSONObject(sent.first()).getBoolean("complete"))
        assertTrue(JSONObject(resent.last()).getBoolean("complete"))
    }

    @Test fun aLostMigrationResponseReplaysTheExactSameAtomicReplacement() {
        val body = screenUploadBodies(device, built(), emptyList(), JSONObject(), 20L).single()
        val saved = JSONObject().put("url", "server").put("bodies", JSONArray().put(body)).put("next", 0).toString()
        val sent = mutableListOf<String>()
        try { sendScreenUpload(JSONObject(saved), { }) { _, b -> sent += b; error("lost response") } } catch (_: IllegalStateException) { }
        sendScreenUpload(JSONObject(saved), { }) { _, b -> sent += b }
        assertEquals(2, sent.size)
        assertEquals(sent[0], sent[1])
    }

    @Test fun rawEvidenceSurvivesEmptyReadsOfflineAndIsDeduplicated() {
        val file = File.createTempFile("usage-evidence", ".json").also { it.delete() }
        try {
            val journal = UsageJournal(file)
            val events = listOf(Event(10, Ev.SCREEN_OFF), Event(20, Ev.RESUMED, "a"), Event(50, Ev.SCREEN_OFF))
            journal.add(events)
            assertEquals(events, UsageJournal(file).add(emptyList()))
            assertEquals(events, journal.add(events.reversed()))
            journal.prune(30)
            assertEquals(events, journal.read()) // no settled reset newer than 10, so open evidence is retained
            journal.prune(50)
            assertEquals(listOf(events.last()), journal.read())
        } finally { file.delete() }
    }

    @Test fun aCorruptJournalFailsClosedInsteadOfOverwritingTheOnlyEvidence() {
        val file = File.createTempFile("usage-evidence", ".json")
        try {
            file.writeText("broken evidence")
            try { UsageJournal(file).add(listOf(Event(50, Ev.SCREEN_OFF))); fail("must preserve evidence") } catch (_: Exception) { }
            assertEquals("broken evidence", file.readText())
        } finally { file.delete() }
    }

    @Test fun pruningKeepsTheKeyguardAndMaintenanceStateNeededForReplay() {
        val file = File.createTempFile("usage-evidence", ".json").also { it.delete() }
        try {
            val journal = UsageJournal(file)
            val events = listOf(Event(1, Ev.MAINTENANCE_BEGIN, "lease"), Event(10, Ev.KEYGUARD_SHOWN),
                Event(20, Ev.SCREEN_OFF), Event(50, Ev.MAINTENANCE_END, "lease"))
            journal.add(events)
            journal.prune(30)
            assertEquals(events, journal.read())
        } finally { file.delete() }
    }
}
