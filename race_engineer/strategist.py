"""Ask Claude to choose between the calculated plans as the race unfolds.

The app works without this: with no API credentials (or no `anthropic`
package) the second screen shows the calculated plans ranked by estimated
time cost. With credentials, Claude reads the live race summary and returns
a recommended plan, a verdict on each plan and what would change the call.

Calls run on a background thread so the dashboard never waits on the network.
"""
from __future__ import annotations

import json
import sys
import threading
import time

MODEL = "claude-opus-5-5"

# The game is not named: the same prompt serves Le Mans Ultimate, iRacing and the demo race.
SYSTEM = """You are the race engineer for one car in a race in a racing sim. The race may have several classes.
The driver is busy driving and reads your call at a glance on a second screen.

Each request gives you a JSON snapshot of the race and two or three pit plans that the team's software has
already calculated. The lap numbers, litres, tyre changes and stop counts in those plans are correct
arithmetic: do not recompute or alter them. Your job is the judgement the arithmetic cannot make. Weigh track position and the
gaps to the cars ahead and behind in class, whether a yellow flag makes a stop cheap right now, how much
sustained fuel saving is realistic, tyre wear and how many tyre sets are left, how reliable the burn-rate figure is (it is provisional early in a stint),
and how much race is left for a plan to pay back.

Recommend exactly one plan by its id. Write for someone reading at 155 mph: the headline is an instruction
of at most ten words, each plan's reason is one short sentence, and `watch` names the one event that would
make you switch plans. Estimated time costs are rough, so treat differences of a few seconds as a tie and let
race position decide. If the data is too thin to separate the plans, say so in the headline and pick the plan
that keeps the most options open."""

SCHEMA = {
    "type": "object",
    "properties": {
        "recommended": {"type": "string", "enum": ["A", "B", "C"]},
        "headline": {"type": "string"},
        "plans": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "enum": ["A", "B", "C"]},
                    "verdict": {"type": "string", "enum": ["recommended", "viable", "avoid"]},
                    "reason": {"type": "string"},
                },
                "required": ["id", "verdict", "reason"],
                "additionalProperties": False,
            },
        },
        "watch": {"type": "string"},
    },
    "required": ["recommended", "headline", "plans", "watch"],
    "additionalProperties": False,
}


TIE_S = 10.0           # estimates closer than this are a tie (the locked-plan guide uses the same 10 s)
TYRE_GONE_PCT = 5.0    # a plan that runs a set down to this is running it until it fails


def _tyres_gone(plan: dict) -> bool:
    return plan.get("min_tread_pct") is not None and plan["min_tread_pct"] <= TYRE_GONE_PCT


def _no_hurry(plan: dict) -> bool:
    """A "Pit now" that does as well a lap from now: nothing to call the driver in for yet."""
    wait = plan.get("wait_costs_s")
    return plan.get("key") == "now" and wait is not None and wait < TIE_S


def pick(plans: list[dict]) -> dict:
    """The plan to recommend by arithmetic alone.

    Cheapest on estimate, with three riders. The estimates are rough, so plans within
    TIE_S of the cheapest are a tie, and a tie goes to the plan that stops LATEST: it
    keeps the most options open. With nothing locked the voice follows this plan, so
    "Pit now" needs a real reason before the driver hears "box": it is left out while
    waiting a lap would lose nothing (it used to be the call on most laps of a long
    race, for a saving that was still there ten laps later), and comes in when the
    saving is about to go (a yellow, the last lap it works on). And a plan that would
    run a set of tyres until it fails is not recommended while another on offer does not.
    """
    field = [p for p in plans if not _tyres_gone(p)] or plans
    field = [p for p in field if not _no_hurry(p)] or field
    cheapest = min(p["est_time_cost_s"] for p in field)
    close = [p for p in field if p["est_time_cost_s"] <= cheapest + TIE_S]
    # No stop at all is the latest of all; the same lap goes to the cheaper estimate.
    return max(close, key=lambda p: (p["stops"][0]["lap"] if p["stops"] else float("inf"), -p["est_time_cost_s"]))


def fallback_call(plans: list[dict], note: str) -> dict:
    """The call shown when Claude is not available: see pick()."""
    if not plans:
        return {"source": "calculated", "note": note, "recommended": None,
                "headline": "No plans yet: need one clean lap.", "plans": [], "watch": ""}
    best = pick(plans)
    behind = best["est_time_cost_s"] - min(p["est_time_cost_s"] for p in plans)
    quicker = [p for p in plans if p["est_time_cost_s"] < best["est_time_cost_s"] - TIE_S]
    why = ("Lowest estimated time cost" if behind <= 0 else
           "As quick as any on estimate, and it stops latest" if behind <= TIE_S else
           "The quicker plans run a set of tyres until it fails" if all(_tyres_gone(p) for p in quicker) else
           "Pitting now is quicker on estimate, but no quicker than pitting a lap from now")
    # Quickest on paper is not the whole story when the tyres will not last it.
    why += ", but the tyres go past the wear limit." if best.get("tyre_risk") else "."

    def against(p: dict) -> str:
        gap = p["est_time_cost_s"] - best["est_time_cost_s"]
        if _tyres_gone(p) and not _tyres_gone(best):
            return "Runs a set of tyres until it fails."
        if _no_hurry(p) and gap < -TIE_S:
            return f"About {-gap:.0f} s quicker on estimate, and it will be next lap too: no hurry."
        if gap >= 0.5:
            return f"About {gap:.0f} s slower on estimate."
        return "No slower on estimate, but it stops sooner."

    return {
        "source": "calculated", "note": note, "recommended": best["id"],
        "headline": f"Plan {best['id']}: {best['name']}.",
        "plans": [{"id": p["id"],
                   "verdict": "recommended" if p is best else "viable",
                   "reason": why if p is best else against(p)} for p in plans],
        "watch": "",
    }


class Strategist:
    def __init__(self, enabled: bool = True, min_interval_s: float = 20.0, effort: str = "low"):
        self.min_interval_s = min_interval_s
        self.effort = effort
        self.status = "off"
        self._client = None
        self._lock = threading.Lock()
        self._busy = False
        self._last_call = 0.0
        self._last_trigger = None
        self._result: dict | None = None
        self._result_plans_sig = None
        if not enabled:
            self.status = "Claude link switched off"
            return
        try:
            import anthropic
            self._anthropic = anthropic
            self._client = anthropic.Anthropic(timeout=45.0, max_retries=1)
            self.status = "ready"
        except ImportError:
            self.status = ("Claude link not included in this build (calculated plans only)"
                           if getattr(sys, "frozen", False) else "Claude link not installed (pip install anthropic)")
        except Exception as exc:  # no credentials found by the SDK
            self.status = f"Claude link not signed in ({type(exc).__name__})"

    @property
    def available(self) -> bool:
        return self._client is not None

    def current(self, plans: list[dict]) -> dict:
        """Latest call. Falls back to the calculated ranking if Claude's answer is stale."""
        sig = _signature(plans)
        with self._lock:
            res = self._result
            if res and self._result_plans_sig == sig:
                return dict(res, age_s=round(time.monotonic() - res["_at"], 0), thinking=self._busy)
        out = fallback_call(plans, self.status if not self.available else "Waiting for Claude")
        out["thinking"] = self._busy
        return out

    def maybe_ask(self, summary: dict, plans: list[dict], trigger: str | None) -> None:
        """Start a background request if something changed and we are not rate-limited."""
        if not self.available or self._busy or len(plans) < 2:
            return
        sig = _signature(plans)
        now = time.monotonic()
        changed = sig != self._result_plans_sig or trigger != self._last_trigger
        if not changed or now - self._last_call < self.min_interval_s:
            return
        self._busy = True
        self._last_call = now
        self._last_trigger = trigger
        threading.Thread(target=self._ask, args=(summary, plans, sig, trigger), daemon=True).start()

    def _ask(self, summary: dict, plans: list[dict], sig, trigger: str | None) -> None:
        anthropic = self._anthropic
        try:
            payload = json.dumps({"trigger": trigger, "race": summary, "plans": plans}, sort_keys=True)
            # Server-side refusal fallback is on ("default" routing); a refusal that still
            # comes back is handled below by showing the calculated ranking instead.
            response = self._client.beta.messages.create(
                model=MODEL,
                max_tokens=2000,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                system=SYSTEM,
                output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": SCHEMA}},
                messages=[{"role": "user", "content": payload}],
            )
            if response.stop_reason in ("refusal", "max_tokens"):
                raise ValueError(f"no usable answer (stop_reason={response.stop_reason})")
            text = next(b.text for b in response.content if b.type == "text")
            data = json.loads(text)
            ids = {p["id"] for p in plans}
            if data["recommended"] not in ids:
                raise ValueError("recommended a plan that does not exist")
            data["plans"] = [p for p in data["plans"] if p["id"] in ids]
            data.update(source="claude", note="", _at=time.monotonic())
            with self._lock:
                self._result, self._result_plans_sig = data, sig
            self.status = "ready"
        except anthropic.AuthenticationError:
            self.status = "Claude link not signed in"
            self._client = None
        except anthropic.RateLimitError:
            self.status = "Claude rate limited, retrying later"
        except anthropic.APIStatusError as exc:
            self.status = f"Claude error {exc.status_code}"
        except anthropic.APIConnectionError:
            self.status = "Claude unreachable (no internet?)"
        except anthropic.AnthropicError:
            # Raised before any request is sent when the SDK finds no credentials.
            self.status = "Claude link not signed in"
            self._client = None
        except TypeError as exc:
            if "authentication" not in str(exc).lower():
                raise
            # The SDK found no API key or sign-in: stop trying until the app is restarted.
            self.status = "Claude link not signed in"
            self._client = None
        except Exception as exc:
            self.status = f"Claude answer unusable ({type(exc).__name__}: {exc})"[:120]
        finally:
            self._busy = False


def _signature(plans: list[dict]):
    """Plans count as 'the same' while their stops are on the same laps."""
    return tuple((p["key"], tuple(s["lap"] for s in p["stops"]), p["save_pct"]) for p in plans)
