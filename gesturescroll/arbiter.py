"""Arbiter: decides which of the gestures' intents become actions.

Arbiter(profile).decide(intents, ctx, t) -> (actions, suppressed)
    actions:    [action string] to execute this frame
    suppressed: [(action string, Italian reason)]
Rules, in order:
1. a disabled gesture (profile.gestures[intent.gesture].enabled False) -> "disattivato";
2. paused: everything except "pause_toggle" -> "pausa";
3. priority control > system > scroll. While the scroll group holds a continuous action,
   system intents -> "scorrimento in corso". A fired system action sets a global refractory
   of REFRACTORY_S for every discrete action of the other gestures -> "attesa";
4. within a group only one owner: a continuous intent owns its group until OWNER_S after its
   last report; another gesture's intents in that group -> "occupato";
5. at most one system action per RATE_S (volume excluded: it has its own cap) -> "troppo presto";
6. dry_run (profile.dry_run, or set on the arbiter): everything is decided as usual, but the
   actions end up in `suppressed` with the reason "prova" instead of being returned
   ("pause_toggle" is still returned: pausing touches nothing outside the app).

Pause state lives here: "pause_toggle" is never blocked (except when the pause gesture is
disabled) and flips `paused` when it passes; pause(), resume() and toggle() are for the
hotkey and the tray. The App reads `paused` after executing "pause_toggle"; it must not flip
it again. `last` (the last action that passed, with its gesture and time) and owner() are for
the overlay.
"""
from __future__ import annotations

import logging

log = logging.getLogger("gesturescroll.arbiter")

REFRACTORY_S = 0.8
OWNER_S = 0.3
RATE_S = 0.8          # = Swipe.REFRACTORY_S: repeated swipes must fit in the held Alt+Tab (1.4 s)
PRIORITY = {"control": 0, "system": 1, "scroll": 2}
UNCAPPED = ("volume",)        # gestures with their own rate cap


class Arbiter:
    def __init__(self, profile=None, dry_run=None):
        if profile is None:
            from .profile import Profile
            profile = Profile()
        self.profile = profile
        self._dry_run = dry_run          # None = follow profile.dry_run
        self._paused = False
        self.reset()

    # --- state -----------------------------------------------------------------------------
    def reset(self):
        """Forget owners and refractories (not the pause state)."""
        self.owners = {}                  # group -> [gesture, last report time]
        self.refractory_until = float("-inf")
        self.refractory_by = None
        self.last_system_t = float("-inf")
        self.last = None                  # {"action", "gesture", "t"} of the last action that passed
        self._last_reason = {}

    @property
    def dry_run(self) -> bool:
        if self._dry_run is not None:
            return bool(self._dry_run)
        return bool(getattr(self.profile, "dry_run", False))

    @dry_run.setter
    def dry_run(self, value):
        self._dry_run = value

    @property
    def paused(self) -> bool:
        return self._paused

    def pause(self):
        if not self._paused:
            self._paused = True
            self.owners.clear()
            log.info("gesti in pausa")

    def resume(self):
        if self._paused:
            self._paused = False
            self.owners.clear()
            log.info("gesti ripresi")

    def toggle(self) -> bool:
        """Flips pause; returns the new state (True = paused)."""
        if self._paused:
            self.resume()
        else:
            self.pause()
        return self._paused

    def owner(self, group, t):
        """The gesture owning `group` at time t (None if free)."""
        o = self.owners.get(group)
        if o is None or t - o[1] > OWNER_S + 1e-9:
            return None
        return o[0]

    # --- the decision ------------------------------------------------------------------------
    def decide(self, intents, ctx=None, t=None):
        if t is None:
            t = getattr(ctx, "t", 0.0)
        if ctx is not None and getattr(ctx, "profile", None) is not None:
            self.profile = ctx.profile
        actions, suppressed = [], []

        def drop(intent, reason):
            suppressed.append((intent.action, reason))
            key = (intent.gesture, intent.action)
            if self._last_reason.get(key) != reason:
                self._last_reason[key] = reason
                log.debug("ignorato (%s): %s", reason, intent.action)

        def accept(intent):
            self._last_reason.pop((intent.gesture, intent.action), None)
            self.last = {"action": intent.action, "gesture": intent.gesture, "t": t}
            if self.dry_run and intent.action != "pause_toggle":   # pausing is ours, not the OS's
                suppressed.append((intent.action, "prova"))
            else:
                actions.append(intent.action)

        ordered = sorted(intents, key=lambda i: PRIORITY.get(i.group, 3))
        system_fired = toggled = False
        for intent in ordered:
            if not self.profile.enabled(intent.gesture):
                drop(intent, "disattivato")
                continue
            if intent.action == "pause_toggle":
                if toggled:
                    drop(intent, "attesa")
                    continue
                toggled = True
                self.toggle()
                accept(intent)
                continue
            if self._paused:
                drop(intent, "pausa")
                continue
            if toggled:
                drop(intent, "attesa")            # the frame of a resume: start clean next frame
                continue

            owner = self.owner(intent.group, t)
            if owner is not None and owner != intent.gesture:
                drop(intent, "occupato")
                continue
            if intent.group == "system" and self.owner("scroll", t) is not None:
                drop(intent, "scorrimento in corso")
                continue
            if intent.continuous:
                if intent.group == "scroll" and system_fired:
                    drop(intent, "attesa")
                    continue
                self.owners[intent.group] = [intent.gesture, t]
                accept(intent)
                continue

            # discrete actions
            if t < self.refractory_until and self.refractory_by != intent.gesture:
                drop(intent, "attesa")
                continue
            if intent.group == "system":
                if intent.gesture not in UNCAPPED and t - self.last_system_t < RATE_S - 1e-9:
                    drop(intent, "troppo presto")
                    continue
                if system_fired:
                    drop(intent, "attesa")
                    continue
                system_fired = True
                self.refractory_until, self.refractory_by = t + REFRACTORY_S, intent.gesture
                if intent.gesture not in UNCAPPED:
                    self.last_system_t = t
            elif intent.group == "scroll" and system_fired:
                drop(intent, "attesa")
                continue
            accept(intent)
        return actions, suppressed
