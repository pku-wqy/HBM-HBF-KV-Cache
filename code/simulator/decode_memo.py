"""Share native dense decode Roofline results for identical KV context lengths."""
from functools import wraps


def install():
    from TokenSim.latency.roofline import RooflineLatencyBackend

    original = RooflineLatencyBackend._timebreakdown
    if getattr(original, "_shares_decode_context", False):
        return

    @wraps(original)
    def by_context(self, prompt_len, step, batch_size):
        # In the pinned TransformerRoofline, positive decode steps use the two
        # lengths only through their sum. Keep native equations and cache and
        # leave prefill and stochastic expert placement on their original path.
        if step > 0 and not self.moe_config.enabled:
            prompt_len, step = prompt_len + step - 1, 1
        return original(self, prompt_len, step, batch_size)

    by_context._shares_decode_context = True
    RooflineLatencyBackend._timebreakdown = by_context
