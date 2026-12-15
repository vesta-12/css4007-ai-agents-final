"""Bounded transport retries, independent of the model's tool budget."""
from contextvars import ContextVar
from time import sleep
from openai import APIConnectionError, APIStatusError

event_sink = ContextVar("model_runtime_events", default=None)


class InvalidReply(ValueError):
    pass


def api_failure(exc):
    # A 429 can mean temporary throttling or a hard billing limit. Only
    # machine-readable billing codes are actionable; never expose the body.
    if isinstance(exc, APIStatusError) and exc.status_code in (402, 429):
        body = exc.body if isinstance(exc.body, dict) else {}
        nested = body.get('error')
        codes = [getattr(exc, 'code', None), getattr(exc, 'type', None)]
        for obj in (body, nested):
            if isinstance(obj, dict):
                codes.extend((obj.get('code'), obj.get('type')))
        if any(c in ('credit_balance_exhausted', 'insufficient_quota', 'billing_hard_limit_reached')
               for c in codes):
            return 'balance_exhausted'
    return type(exc).__name__


def completion(client, **kwargs):
    for attempt in range(2):
        try:
            response = client.chat.completions.create(**kwargs)
        except (APIConnectionError, APIStatusError, TimeoutError) as exc:
            sink = event_sink.get()
            if api_failure(exc) == 'balance_exhausted':
                if sink:
                    sink(dict(stage='balance_exhausted'))
                raise
            if attempt or (isinstance(exc, APIStatusError) and
                           exc.status_code not in (408, 409, 429) and exc.status_code < 500):
                raise
            if sink:
                sink(dict(stage="retrying", error=type(exc).__name__, retry=1))
            sleep(0.4)
            continue
        choices = getattr(response, "choices", None)
        if not choices or not getattr(choices[0], "message", None):
            raise InvalidReply("Empty model response")
        return response
