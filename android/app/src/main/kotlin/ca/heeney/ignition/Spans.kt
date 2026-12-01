package ca.heeney.ignition

/**
 * Turns the phone's usage log into spans: unbroken stretches of one app in front of you.
 *
 * Plain Kotlin with no Android in it, so the rules can be tested on a desk.
 */

/** One line of the usage log, reduced to what matters here. Types are UsageEvents.Event's own numbers. */
data class Event(val time: Long, val type: Int, val pkg: String = "", val cls: String = "")

object Ev {
    const val RESUMED = 1
    const val PAUSED = 2
    const val SCREEN_ON = 15
    const val SCREEN_OFF = 16
    const val KEYGUARD_SHOWN = 17
    const val KEYGUARD_HIDDEN = 18
    const val USER_INTERACTION = 7
    const val SHUTDOWN = 26
    const val STARTUP = 27
    /** Local-only, explicit maintenance intervals. Package is the maintenance lease id. */
    const val MAINTENANCE_BEGIN = -1
    const val MAINTENANCE_END = -2
}

/** [site] is the domain a browser showed, or "" for anything else. */
data class Span(val start: Long, val end: Long, val pkg: String, val site: String = "")

class Built(
    val spans: List<Span>,
    /** Each unlock. */
    val pickups: List<Long>,
    /** The last replay-safe screen/lock boundary; earlier evidence is settled. */
    val checkpoint: Long?,
    /** Something was in front when the log ran out, so its span ends at "now" and will grow. */
    val active: Boolean,
)

/** Shorter than this and it was a screen passing by on the way to another. */
const val MIN_SPAN = 1000L

/** One app's screens hand over to each other with a pause and a resume; this close together is one visit. */
const val HANDOVER = 2500L

/**
 * A launcher left in front is not evidence that somebody is using the phone.  This is deliberately not a
 * global inactivity rule: a reader can be open while somebody is reading, and a player can be playing while
 * nobody touches it.  The caller supplies the launcher's package names and the timeout appropriate for this
 * device; all other packages keep the old foreground-session behaviour.
 */
const val DEFAULT_LAUNCHER_IDLE_AFTER = 2 * 60_000L

fun buildSpans(
    events: List<Event>,
    now: Long,
    idlePackages: Set<String> = emptySet(),
    idleAfter: Long = DEFAULT_LAUNCHER_IDLE_AFTER,
): Built {
    val spans = ArrayList<Span>()
    val pickups = ArrayList<Long>()
    var pkg: String? = null
    var cls = ""
    var start = 0L
    var pausedAt = 0L  // 0 while the app is in front
    var last = 0L
    var checkpoint: Long? = null
    var screenOn = true
    var keyguardShown = false
    // An app that came to the front behind a dark screen (an alarm, a blocker): nobody is looking yet.
    var waiting: Event? = null
    // For an idle package, this is the most recent interaction.  A resumed event is only the beginning of
    // the grace period; it must not keep a stay-awake launcher alive forever.
    var lastInteraction = 0L
    var idleFront: Event? = null

    val sorted = events.filter { it.time <= now }.distinct().sortedBy { it.time }

    fun close(at: Long) {
        val p = pkg ?: return
        val end = if (pausedAt > 0) pausedAt else at
        if (end - start >= MIN_SPAN) spans.add(Span(start, end, p))
        pkg = null
        pausedAt = 0
        lastInteraction = 0L
    }

    fun begin(e: Event, interacted: Boolean = false) {
        pkg = e.pkg
        cls = e.cls
        start = e.time
        pausedAt = 0L
        lastInteraction = if (interacted && e.pkg in idlePackages) e.time else 0L
        idleFront = null
    }

    /** Close only the artificial tail of an idle launcher, not a legitimate reader/media session. */
    fun settleIdle(at: Long) {
        val p = pkg ?: return
        if (pausedAt != 0L || p !in idlePackages) return
        val base = if (lastInteraction > 0L) lastInteraction else start
        val deadline = base + idleAfter.coerceAtLeast(0L)
        if (at >= deadline) {
            val front = Event(deadline, Ev.RESUMED, p, cls)
            close(deadline)
            idleFront = front
        }
    }

    fun lightUp(at: Long) {
        screenOn = true
        if (!keyguardShown) {
            waiting?.let {
                close(at)
                begin(it.copy(time = at))
            }
            waiting = null
        }
    }

    for (e in sorted) {
        when (e.type) {
            Ev.RESUMED -> if (!screenOn || keyguardShown) waiting = e else {
                settleIdle(e.time)
                if (pkg == e.pkg && (pausedAt == 0L || e.time - pausedAt <= HANDOVER)) {
                    pausedAt = 0
                } else {
                    close(e.time)
                    begin(e)
                }
                cls = e.cls
            }
            Ev.PAUSED -> if (!screenOn || keyguardShown) {
                if (waiting?.pkg == e.pkg && waiting?.cls == e.cls) waiting = null
            } else {
                settleIdle(e.time)
                if (pkg == e.pkg && cls == e.cls && pausedAt == 0L) pausedAt = e.time
                if (idleFront?.pkg == e.pkg && idleFront?.cls == e.cls) idleFront = null
            }
            Ev.SCREEN_OFF, Ev.SHUTDOWN -> {
                settleIdle(e.time)
                close(e.time)
                // Replaying from SCREEN_OFF must not forget an earlier KEYGUARD_SHOWN that is still in
                // effect. Keep that boundary until unlock, otherwise SCREEN_ON could revive a locked app.
                if (!keyguardShown || e.type == Ev.SHUTDOWN) checkpoint = e.time
                screenOn = false
                waiting = null
                idleFront = null
            }
            Ev.KEYGUARD_SHOWN -> {
                // KEYGUARD_SHOWN is emitted even when the display remains lit.  A foreground app behind the
                // lock screen is not something the user can see, so it is a hard boundary just like SCREEN_OFF.
                settleIdle(e.time)
                close(e.time)
                checkpoint = e.time
                keyguardShown = true
                waiting = null
                idleFront = null
            }
            Ev.SCREEN_ON -> lightUp(e.time)
            // The phone came up without having said it went down: whatever was open ended when the log went quiet.
            Ev.STARTUP -> {
                settleIdle(last)
                close(last)
                checkpoint = e.time
                screenOn = true
                keyguardShown = false
                waiting = null
                idleFront = null
            }
            Ev.KEYGUARD_HIDDEN -> {
                pickups.add(e.time)
                keyguardShown = false
                lightUp(e.time)
            }
            Ev.USER_INTERACTION -> if (screenOn && !keyguardShown && e.pkg.isNotEmpty()) {
                // USER_INTERACTION can also be a notification action for a background package.  It may renew
                // the known foreground package, never pull an unrelated package into the foreground.
                settleIdle(e.time)
                if (pkg == e.pkg && pausedAt == 0L) {
                    if (e.pkg in idlePackages) lastInteraction = e.time
                } else if (idleFront?.pkg == e.pkg) {
                    begin(e.copy(cls = idleFront!!.cls), interacted = true)
                } else if (pkg == e.pkg && pausedAt != 0L && e.time - pausedAt <= HANDOVER) {
                    pausedAt = 0L
                    if (e.pkg in idlePackages) lastInteraction = e.time
                }
            }
        }
        last = e.time
    }

    settleIdle(now)
    val active = pkg != null && pausedAt == 0L
    val open = pkg
    if (open != null) {
        if (pausedAt > 0) close(pausedAt)
        else if (now - start >= MIN_SPAN) spans.add(Span(start, now, open))
    }
    // Maintenance is explicit evidence, not guessed from charging/USB/stayon (people also read plugged in).
    // Cut spans rather than dropping lifecycle events, so a real reader's remaining session is preserved.
    val maintenance = maintenanceIntervals(sorted, now)
    val recorded = spans.flatMap { span ->
        var parts = listOf(span)
        for ((a, b) in maintenance) parts = parts.flatMap { part ->
            if (part.end <= a || part.start >= b) listOf(part) else listOfNotNull(
                part.copy(end = minOf(a, part.end)).takeIf { it.end - it.start >= MIN_SPAN },
                part.copy(start = maxOf(b, part.start)).takeIf { it.end - it.start >= MIN_SPAN },
            )
        }
        parts
    }
    return Built(recorded, pickups.filter { t -> maintenance.none { (a, b) -> t >= a && t < b } }, checkpoint,
        active && maintenance.none { (a, b) -> now >= a && now < b })
}

/** A begin always has a matching expiry, even if the agent disappears without releasing its lease. */
fun maintenanceIntervals(events: List<Event>, now: Long): List<Pair<Long, Long>> {
    val leases = HashMap<String, Long>()
    val intervals = ArrayList<Pair<Long, Long>>()
    for (e in events.sortedBy { it.time }) when (e.type) {
        Ev.MAINTENANCE_BEGIN -> if (e.time <= now) leases.putIfAbsent(e.pkg, e.time)
        Ev.MAINTENANCE_END -> leases.remove(e.pkg)?.let { if (e.time > it) intervals.add(it to e.time) }
    }
    leases.values.forEach { intervals.add(it to Long.MAX_VALUE) }
    return intervals.sortedBy { it.first }
}
