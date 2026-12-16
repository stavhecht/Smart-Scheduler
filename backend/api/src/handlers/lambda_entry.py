"""
Async-job router — called by main.handler when the Lambda event contains
sfn_action. Used by the off-critical-path AI scoring self-invoke
(_scheduling._dispatch_ai_async): {"sfn_action": "run_ai_scoring", "payload": {...}}
"""


def _run_ai_scoring(payload):
    # Lazy import so cold starts for API traffic don't pull in the AI stack twice.
    from src.handlers.api._scheduling import run_ai_scoring_job
    return run_ai_scoring_job(payload)


_ACTION_MAP = {
    "run_ai_scoring": _run_ai_scoring,
}


def sfn_router(event: dict, context) -> dict:
    action = event.get("sfn_action")
    payload = event.get("payload", event)

    handler_fn = _ACTION_MAP.get(action)
    if not handler_fn:
        raise ValueError(f"Unknown sfn_action: '{action}'")

    return handler_fn(payload)
