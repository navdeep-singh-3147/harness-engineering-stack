"""cache_stats.py - cache hit rate and cost from logged usage. Run: python cache_stats.py
Field names follow the Anthropic Messages API usage object."""
PRICE = {"input": 1.0, "cache_read": 0.10, "cache_write": 1.25}   # relative to the base input price

def step_cost(u):
    return (u.get("input_tokens", 0) * PRICE["input"]
            + u.get("cache_read_input_tokens", 0) * PRICE["cache_read"]
            + u.get("cache_creation_input_tokens", 0) * PRICE["cache_write"])

def report(usages):
    read = sum(u.get("cache_read_input_tokens", 0) for u in usages)
    total = sum(u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0)
                + u.get("cache_creation_input_tokens", 0) for u in usages)
    uncached = total * PRICE["input"]
    cost = sum(map(step_cost, usages))
    return {"hit_rate": read / total if total else 0.0, "cost_units": round(cost), "uncached_units": round(uncached),
            "saving": 1 - cost / uncached if uncached else 0.0}

def simulate(steps=40, start=20_000, growth=2_000, broken_prefix=False):
    usages, window = [], start
    for i in range(steps):
        new = growth
        if broken_prefix or i == 0:            # whole window written to cache again
            usages.append({"input_tokens": 0, "cache_creation_input_tokens": window + new})
        else:                                  # old prefix read, only the new tail written
            usages.append({"input_tokens": 0, "cache_read_input_tokens": window, "cache_creation_input_tokens": new})
        window += new
    return usages

if __name__ == "__main__":
    for name, broken in [("append-only", False), ("timestamp in system prompt", True)]:
        r = report(simulate(broken_prefix=broken))
        print(f"{name:<28} hit rate {r['hit_rate']:.0%}  cost {r['cost_units']:>9,} units  (uncached {r['uncached_units']:,})")
