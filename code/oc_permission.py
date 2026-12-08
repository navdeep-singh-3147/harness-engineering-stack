"""OpenCode v2 permission evaluation, from packages/core/src/permission/policy.ts.

  * a rule is (action, resource, effect) with * and ? wildcards
  * OVERRIDE layers are last-match-wins: defaults -> agent -> session; a later
    layer's match beats an earlier layer's
  * FALLBACK layers (saved approvals) only settle an "ask"; they never change a
    deny or an allow from the base policy
  * no match at all -> ask
  * several resources in one call combine as deny > ask > allow
Contrast: Claude Code evaluates deny, then ask, then allow, regardless of order.
Run: python oc_permission.py
"""
from fnmatch import fnmatchcase as m

def last_match(rules, action, resource):
    for r in reversed(rules):
        if m(action, r[0]) and m(resource, r[1]): return r
    return None

def evaluate(layers, saved, action, resource):
    hit = None
    for rules in reversed(layers):                 # newest override layer first
        hit = last_match(rules, action, resource)
        if hit: break
    if hit is None or hit[2] == "ask":
        s = last_match(saved, action, resource)    # fallback settles only asks
        if s: return s[2], "saved approval"
    return (hit[2], f"rule {hit[:2]}") if hit else ("ask", "no rule matched")

def evaluate_all(layers, saved, action, resources):
    order = {"deny": 2, "ask": 1, "allow": 0}
    return max((evaluate(layers, saved, action, r) for r in resources), key=lambda x: order[x[0]])

if __name__ == "__main__":
    defaults = [("*", "*", "ask"), ("read", "*", "allow"), ("read", "*.env", "ask"), ("read", "*.env.example", "allow")]
    explore = [("*", "*", "deny"), ("read", "*", "allow"), ("read", "*.env", "ask"), ("grep", "*", "allow"), ("shell", "*", "allow")]
    session = [("shell", "rm *", "deny")]
    saved = [("edit", "src/*", "allow"), ("shell", "rm *", "allow")]
    for agent, layers in (("build", [defaults, session]), ("explore", [defaults, explore, session])):
        print(f"-- {agent} agent")
        for a, r in [("read", "src/app.ts"), ("read", ".env"), ("read", ".env.example"), ("edit", "src/app.ts"),
                     ("edit", "README.md"), ("shell", "rm -rf build"), ("shell", "pytest")]:
            eff, why = evaluate(layers, saved, a, r)
            print(f"   {a:<6}{r:<16}-> {eff:<6} ({why})")
    print("-- one call touching three files (build):",
          evaluate_all([defaults, session], saved, "edit", ["src/a.ts", "src/b.ts", "infra/prod.tf"]))
