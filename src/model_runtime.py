"""Bounded transport retries, independent of the model's tool budget."""
from contextvars import ContextVar
from time import sleep
from openai import APIConnectionError, APIStatusError

event_sink = ContextVar("model_runtime_events", default=None)


class InvalidReply(ValueError):
    pass


def completion(client, **kwargs):
    for attempt in range(2):
        try:
            response = client.chat.completions.create(**kwargs)
        except (APIConnectionError, APIStatusError, TimeoutError) as exc:
            if attempt or (isinstance(exc, APIStatusError) and
                           exc.status_code not in (408, 409, 429) and exc.status_code < 500):
                raise
            sink = event_sink.get()
            if sink:
                sink(dict(stage="retrying", error=type(exc).__name__, retry=1))
            sleep(0.4)
            continue
        choices = getattr(response, "choices", None)
        if not choices or not getattr(choices[0], "message", None):
            raise InvalidReply("Empty model response")
        return response
