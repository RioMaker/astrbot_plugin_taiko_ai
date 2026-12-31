"""TaikoLab 3.6.0 SkillCurve and causal chart adjustments from Skill.cs."""

import math

from .ranks import MASTER


def _unit(value):
    return min(1, max(0, value))


class SkillCurve:
    """One performance's ability, independent of the rank presets."""

    def __init__(self, level, form=0):
        self.strength = level / MASTER
        if self.strength in (0, 1):
            return

        def window(start, left, right, end):
            # Ramp up to full weight at left and taper off after right.
            return _unit(
                min((level - start) / (left - start), (end - level) / (end - right))
            )

        strength = self.strength
        self.engagement = 1 - math.exp(-40 * strength)
        self.control = (
            9 * strength - 1.8 + 0.8 * math.log(strength / (1 - strength)) + form
        )
        cost = _unit(1 - form)
        self.miss_cost = 1.15 * cost * window(6.2, 8, 11.5, 13.5)
        self.ease_cost = 0.30 * cost * window(5.5, 9, 12.5, 14)
        self.pace_weight = 0.8 * window(6, 8, 13, 14.5)
        self.precision = (
            0.38 * self.control
            - 0.95
            + math.log(1 + math.exp(self.control - 4.95))
            - 0.95 * cost * window(9, 12, 13, 15)
        )
        self.ease = 0.4 + 2.8 * strength**12
        self.overload = 1.5 / (1 + math.exp(2 * (self.control - 6.5)))

        # Daily form and sensitivity to bursts vary by skill band.
        daily = cost * window(6.3, 9, 13.4, 14.75)
        transition = cost * window(10, 11.1, 11.45, 11.95)
        accuracy_loss = transition * min(1, 1 + 0.55 * form)
        advanced = cost * window(12, 13.8, 13.9, 14.9)
        self.daily_miss = 0.15 * daily + 0.4 * transition + 0.48 * advanced
        self.daily_accuracy = 0.22 * daily + 0.21 * accuracy_loss + 0.42 * advanced
        self.burst_miss = 0.23 * daily + 0.26 * transition + 0.5 * advanced
        self.burst_accuracy = 0.26 * daily + 0.18 * advanced
        self.stream_weight = cost * window(7.6, 11.4, 13, 14.9)

    def chances(self, difficulty, pace_correction=0, stream=0, pressure=0):
        """Return cumulative thresholds for a 良 and for any successful tap."""
        if self.strength in (0, 1):
            return self.strength, self.strength
        spare = max(0, 13 - difficulty)
        excess = max(0, difficulty - 13)
        hit_odds = (
            self.control
            - self.miss_cost
            + 0.9 * spare
            - (1.25 + 0.3 * self.overload) * excess
        )
        penalty = min(0.32 * max(0, self.precision), 0.52 * self.overload * excess)
        good_odds = (
            self.precision
            + self.ease * spare
            - self.ease_cost * min(2.5, spare)
            - 0.65 * excess
            - penalty
        )
        good_odds += self.pace_weight * min(0.5, max(0, pace_correction))
        exposure = _unit((difficulty - 10) / 2)
        miss_loss = (
            exposure
            * (self.daily_miss + self.burst_miss * pressure)
            * (1 - 0.65 * stream)
        )
        hit_odds += 0.25 * self.stream_weight * stream - miss_loss
        good_odds += 0.75 * self.stream_weight * stream - exposure * (
            self.daily_accuracy + self.burst_accuracy * pressure
        )
        hit = self.engagement / (1 + math.exp(-hit_odds))
        return hit / (1 + math.exp(-good_odds)), hit


def challenges(features, scores):
    """Smooth local estimates over all observed taps, including missed notes."""
    sustained_load = adjustment = pace_correction = 0
    previous = regular_run = fast_run = peak = stream = pressure = 0
    for index, (pattern, local) in enumerate(zip(features, scores, strict=True), 1):
        current, log_short, log_long, _, variation, speed, _ = pattern
        burst = math.exp(log_short) / 0.65
        sustained = math.exp(log_long) / 2.4
        load = 0.75 * local + 0.25 * min(17, 6 + sustained)
        # Start with a running mean, then retain 79/80 of the previous estimate.
        count = min(index, 80)
        sustained_load += (load - sustained_load) / count
        surge = burst - sustained
        residual = (
            -2.28254
            + 0.45731 * load
            + 0.22022 * surge * surge
            - 0.64655 * burst
            + 1.04940 * abs(speed)
            + 4.21701 * max(0, current - 1.8)
            - 2.23322 * max(0, current - 2.2)
            - 0.42454 * variation
        )
        adjustment += (residual - adjustment) / count
        pace = (
            -0.92256
            + 0.46640 * current
            - 1.11032 * max(0, current - 1.8)
            - 0.86959 * abs(speed)
            + 0.70542 * max(0, speed)
            + 0.11181 * sustained
        )
        pace_correction += (pace - pace_correction) / count

        # Require two adjacent fast intervals to set a new peak.
        regular_run = (
            min(1, regular_run + 0.125) if abs(current - previous) < 0.85 else 0
        )
        fast_run = min(1, fast_run + 0.125) if current >= 1.6 else 0
        peak = max(min(previous, current), peak - 0.002)
        previous = current
        stamina = (
            1.26656
            + 2.61098 * regular_run
            + 1.86088 * fast_run
            - 1.77347 * peak
            + (1.24742 if current > 2.4 else 0)
        )
        density = (
            -0.00538 + 0.30545 * max(0, burst - 9) + 0.96462 * max(0, current - 2.6)
        )
        stream += (stamina - stream) / count
        pressure += (density - pressure) / count

        # Fade in the dense-chart correction during the first 40 notes.
        weight = min(1, count / 40) * _unit((sustained_load - 9) / 2)
        difficulty = (
            0.8 * sustained_load
            + 0.2 * load
            + weight * min(0.6, max(-0.6, 0.5 * adjustment))
        )
        yield (
            difficulty,
            pace_correction,
            weight * _unit((stream - 0.15) / 0.85),
            weight * _unit(pressure),
        )
