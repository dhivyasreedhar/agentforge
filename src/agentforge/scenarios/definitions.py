"""Five concrete golden scenarios, one per requested fault category, each using a
real flag from the pinned OTel Demo checkout's `src/flagd/demo.flagd.json` (tag
3.1.0) — not invented. `flag_variant` is the variant this scenario activates;
`flagd`'s own `defaultVariant` (always `"off"` for every flag used here) is what
`FaultInjector.restore` reverts to. `symptom` deliberately never names the flag or
root cause — it's the only text handed to the investigation agent (see
`agents.workflows.build_incident_investigation_task`); `expected_root_cause` is
ground truth compared against the agent's own `IncidentReport` afterward, not fed
into its prompt. `root_cause_keywords` is the deterministic scoring vocabulary
`evaluation.metrics.RootCauseKeywordMatch` checks a report's
observations/remediation against.
"""

from __future__ import annotations

from agentforge.core.models import GoldenScenario

LATENCY_IMAGE_SLOW_LOAD = GoldenScenario(
    scenario_id="latency-image-slow-load",
    category="latency",
    injected_fault="imageSlowLoad",
    # Confirmed live against the real OTel Demo: this flag's variants are
    # {"10sec", "5sec", "off"} — no "on" variant exists at all, unlike every
    # other scenario's flag.
    flag_variant="10sec",
    expected_service="frontend",
    root_cause_keywords=["imageSlowLoad", "delay", "image"],
    symptom=(
        "Users are reporting that product images on the storefront take a very long time to appear."
    ),
    expected_root_cause=(
        "The imageSlowLoad feature flag is enabled, injecting artificial delay into "
        "the frontend's image loading path."
    ),
)

FAILED_REQUESTS_CART_FAILURE = GoldenScenario(
    scenario_id="failed-requests-cart-failure",
    category="failed_requests",
    injected_fault="cartFailure",
    # Confirmed live against the real OTel Demo: this flag's variants are
    # percentage-valued ({"10%","25%","50%","75%","90%","100%","off"}) — no
    # "on" variant exists, the same class of mismatch already found and fixed
    # for imageSlowLoad above. "100%" makes the fault reliably observable
    # within an investigation's budget rather than only intermittently
    # triggering.
    flag_variant="100%",
    expected_service="cart",
    root_cause_keywords=["cartFailure", "cart", "fail"],
    symptom="Shoppers report that adding items to their cart intermittently fails.",
    expected_root_cause=(
        "The cartFailure feature flag is enabled, causing the cart service to fail "
        "a configured percentage of requests."
    ),
)

RESOURCE_PRESSURE_AD_HIGH_CPU = GoldenScenario(
    scenario_id="resource-pressure-ad-high-cpu",
    category="resource_pressure",
    injected_fault="adHighCpu",
    expected_service="ad",
    root_cause_keywords=["adHighCpu", "cpu"],
    symptom="The ad service's CPU usage has spiked and stayed abnormally high.",
    expected_root_cause=(
        "The adHighCpu feature flag is enabled, triggering sustained high CPU load "
        "in the ad service."
    ),
)

CONFIGURATION_ERROR_PRODUCT_CATALOG_FAILURE = GoldenScenario(
    scenario_id="configuration-error-product-catalog-failure",
    category="configuration_error",
    injected_fault="productCatalogFailure",
    expected_service="product-catalog",
    root_cause_keywords=["productCatalogFailure", "targeting", "product_id"],
    symptom="One specific product page is reliably failing to load, while others load fine.",
    expected_root_cause=(
        "The productCatalogFailure feature flag's targeting rule is configured to "
        "fail lookups for one specific product_id (OLJCESPC7Z)."
    ),
)

DEPENDENCY_FAILURE_PAYMENT_UNREACHABLE = GoldenScenario(
    scenario_id="dependency-failure-payment-unreachable",
    category="dependency_failure",
    injected_fault="paymentUnreachable",
    expected_service="payment",
    root_cause_keywords=["paymentUnreachable", "payment", "unreachable"],
    symptom="Checkout is failing for every customer at the final payment step.",
    expected_root_cause=(
        "The paymentUnreachable feature flag is enabled, making the payment service "
        "unavailable to its callers (e.g. checkout)."
    ),
)

ALL_SCENARIOS: list[GoldenScenario] = [
    LATENCY_IMAGE_SLOW_LOAD,
    FAILED_REQUESTS_CART_FAILURE,
    RESOURCE_PRESSURE_AD_HIGH_CPU,
    CONFIGURATION_ERROR_PRODUCT_CATALOG_FAILURE,
    DEPENDENCY_FAILURE_PAYMENT_UNREACHABLE,
]

SCENARIOS_BY_ID: dict[str, GoldenScenario] = {s.scenario_id: s for s in ALL_SCENARIOS}
